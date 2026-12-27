#!/usr/bin/env python3
"""Exercise the actual mod and update sheets on an available iPhone Simulator.

The host uses the real SwiftUI sheets and stores with synthetic files. The
library probe reads the saved update without running a game. External providers,
signing and emulation are outside this test.
"""
import json
import os
from pathlib import Path
import plistlib
import signal
import shutil
import subprocess
import sys
import tempfile


HOST = r'''
import SwiftUI
import Foundation
import UIKit
import UniformTypeIdentifiers
import Combine

struct GameInfo {
    var titleId: String {
        let arguments = ProcessInfo.processInfo.arguments
        if arguments.contains("--updates") { return "0100abcd1234c000" }
        if arguments.contains("--pack") { return "0100abcd1234d000" }
        return arguments.contains("--paste") ? "0100abcd1234f000" : "0100abcd1234e000"
    }
    let titleName = "Sample"
}
nonisolated struct ZipError: Error { let description: String }
nonisolated enum Zip {
    static func extract(zipPath: String, destination: String, overwrite: Bool) throws {
        throw ZipError(description: "ZIP extraction runs in the separate native loader test.")
    }
}
extension URL {
    func openInFiles(completion: (@MainActor @Sendable (Bool) -> Void)? = nil) { completion?(false) }
}

// The update test switches local fixtures. It never presents an external picker.
struct FileImporterManager {
    static let shared = Self()
    func importFiles(types: [UTType], allowMultiple: Bool, completion: (Result<[URL], Error>) -> Void) {
        preconditionFailure("Unexpected file picker in the update test")
    }
}

final class RyujinxController: ObservableObject {
    @Published var summary = "A.bin / 0"
    private var reloads = 0
    private let store = try! AddonFileStore(documents: .documentsDirectory,
                                           titleID: GameInfo().titleId, kind: .updates)
    init() {
        let files = ["A.bin", "B.bin"]
        try! FileManager.default.createDirectory(at: store.directory, withIntermediateDirectories: true)
        try! FileManager.default.createDirectory(at: store.index.deletingLastPathComponent(), withIntermediateDirectories: true)
        for file in files { try! Data(file.utf8).write(to: store.directory.appendingPathComponent(file)) }
        let paths = files.map { store.relativePath($0) }
        let data = try! JSONSerialization.data(withJSONObject: ["paths": paths, "selected": paths[0]] as [String: Any])
        try! data.write(to: store.index, options: .atomic)
    }
    func loadGames() {
        let data = try! Data(contentsOf: store.index)
        let json = try! JSONSerialization.jsonObject(with: data) as! [String: Any]
        let path = json["selected"] as! String
        reloads += 1
        summary = (path.isEmpty ? "Base" : (path as NSString).lastPathComponent) + " / \(reloads)"
    }
}

struct UpdateDemo: View {
    @StateObject private var library = RyujinxController()
    @State private var editing = false
    var body: some View {
        VStack {
            Text(library.summary)
            Button("Manage Updates") { editing = true }
        }
        .sheet(isPresented: $editing) {
            UpdateManagerSheet(game: GameInfo()).environmentObject(library)
        }
    }
}

@main struct ManagerDemo: App {
    static var shared: URL { FileManager.default.temporaryDirectory.appendingPathComponent("Copied Folder", isDirectory: true) }
    static var pack: URL { FileManager.default.temporaryDirectory.appendingPathComponent("Sample Pack", isDirectory: true) }
    init() {
        let docs = URL.documentsDirectory
        let title = docs.appendingPathComponent("mods/contents/" + GameInfo().titleId)
        let fixtures = [(title, "1.0.1.pchtxt"), (Self.shared, "shared.pchtxt"),
                        (Self.pack.appendingPathComponent("Alpha"), "a.ips"),
                        (Self.pack.appendingPathComponent("Beta"), "b.ips")]
        for (folder, name) in fixtures {
            let payload = folder.appendingPathComponent("exefs", isDirectory: true)
            try! FileManager.default.createDirectory(at: payload, withIntermediateDirectories: true)
            let file = payload.appendingPathComponent(name)
            if !FileManager.default.fileExists(atPath: file.path) {
                try! Data(repeating: 65, count: 330).write(to: file)
            }
        }
    }
    var body: some Scene {
        WindowGroup {
            if ProcessInfo.processInfo.arguments.contains("--updates") {
                UpdateDemo()
            } else {
                modDemo
            }
        }
    }
    private var modDemo: some View {
        ModsManagerSheet(game: GameInfo()).onAppear {
            if ProcessInfo.processInfo.arguments.contains("--paste") {
                let url = ProcessInfo.processInfo.arguments.contains("--pack") ? Self.pack : Self.shared
                let item = NSItemProvider()
                item.suggestedName = url.lastPathComponent
                item.registerFileRepresentation(forTypeIdentifier: UTType.folder.identifier, fileOptions: [], visibility: .all) { reply in
                    reply(url, false, nil)
                    return nil
                }
                item.registerDataRepresentation(forTypeIdentifier: UTType.fileURL.identifier, visibility: .all) { reply in
                    reply(url.dataRepresentation, nil)
                    return nil
                }
                UIPasteboard.general.setItemProviders([item], localOnly: true, expirationDate: Date().addingTimeInterval(180))
            }
        }
    }
}
'''

TESTS = r'''
import XCTest

final class ManagerTests: XCTestCase {
    @MainActor
    private func capture(_ name: String) {
        let shot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        shot.name = name
        shot.lifetime = .keepAlways
        add(shot)
    }

    @MainActor
    private func waitForValue(_ item: XCUIElement, _ value: String) -> Bool {
        let expectation = XCTNSPredicateExpectation(predicate: NSPredicate(format: "value == %@", value), object: item)
        return XCTWaiter.wait(for: [expectation], timeout: 12) == .completed
    }

    @MainActor
    func testUpdateSelectionOnDismissal() {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchArguments = ["--updates"]
        app.launch()
        let open = app.buttons["Manage Updates"].firstMatch
        let row = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "B.bin")).firstMatch
        let done = app.buttons["Done"].firstMatch
        XCTAssertTrue(app.staticTexts["A.bin / 0"].firstMatch.waitForExistence(timeout: 35))
        open.tap()
        XCTAssertTrue(row.waitForExistence(timeout: 12), String(app.debugDescription.prefix(3200)))
        row.tap()
        done.tap()
        XCTAssertTrue(app.staticTexts["B.bin / 1"].firstMatch.waitForExistence(timeout: 12))
        open.tap()
        XCTAssertTrue(row.waitForExistence(timeout: 12))
        row.tap()
        // A swipe confined to the short navigation bar can leave the sheet open.
        // Drag well past the centre of the screen and verify dismissal separately.
        let bar = app.navigationBars["Sample Updates"].firstMatch
        let start = bar.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.45))
        let end = app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.94))
        start.press(forDuration: 0.10, thenDragTo: end)
        XCTAssertTrue(done.waitForNonExistence(timeout: 12), "The gesture did not close the Updates sheet")
        XCTAssertTrue(app.staticTexts["Base / 2"].firstMatch.waitForExistence(timeout: 12),
                      String(app.debugDescription.prefix(3200)))
        open.tap()
        XCTAssertTrue(row.waitForExistence(timeout: 12))
        row.tap()
        row.tap()
        done.tap()
        XCTAssertTrue(done.waitForNonExistence(timeout: 12))
        XCTAssertTrue(app.staticTexts["Base / 2"].firstMatch.waitForExistence(timeout: 12))
        print("PASS  Done and swipe dismissal refresh the saved update once. Reverted selections skip a scan.")
    }

    @MainActor
    func testSwitchAndName() throws {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launch()
        let key = "mod-switch-1.0.1.pchtxt"
        let toggle = app.switches[key].firstMatch
        XCTAssertTrue(toggle.waitForExistence(timeout: 35), "Missing loose patch switch")
        let initial = try XCTUnwrap(toggle.value as? String)
        XCTAssertEqual(initial, "1")
        toggle.coordinate(withNormalizedOffset: CGVector(dx: 0.92, dy: 0.5)).tap()
        XCTAssertTrue(waitForValue(toggle, "0"))
        let edit = app.buttons["mod-name-1.0.1.pchtxt"].firstMatch
        XCTAssertTrue(edit.waitForExistence(timeout: 12))
        edit.tap()
        let field = app.textFields.firstMatch
        XCTAssertTrue(field.waitForExistence(timeout: 12))
        field.coordinate(withNormalizedOffset: CGVector(dx: 0.94, dy: 0.5)).tap()
        field.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: "1.0.1.pchtxt".count))
        field.typeText("Fixture name")
        app.buttons["Save"].firstMatch.tap()
        XCTAssertTrue(edit.waitForExistence(timeout: 12))
        XCTAssertTrue(app.buttons["Name Fixture name"].firstMatch.waitForExistence(timeout: 12) || edit.label == "Name Fixture name")
        app.terminate()
        app.launch()
        XCTAssertTrue(toggle.waitForExistence(timeout: 12))
        XCTAssertEqual(toggle.value as? String, "0")
        XCTAssertEqual(edit.label, "Name Fixture name")
        toggle.coordinate(withNormalizedOffset: CGVector(dx: 0.92, dy: 0.5)).tap()
        XCTAssertTrue(waitForValue(toggle, "1"))
        print("PASS  A loose patch switch and a custom name persist across simulator launches")
    }

    @MainActor
    func testAddMenu() {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launch()
        let zip = app.buttons["Import ZIP"].firstMatch
        let patch = app.buttons["Add Patch File (.pchtxt or .ips)"].firstMatch
        let prompt = app.staticTexts["Copied a folder in Files?"].firstMatch
        let add = app.buttons.matching(NSPredicate(format: "identifier == 'mod-add-menu' OR label == 'Add Mod'")).firstMatch
        XCTAssertTrue(zip.waitForExistence(timeout: 35), String(app.debugDescription.prefix(4800)))
        XCTAssertTrue(patch.exists && prompt.exists && add.exists)
        XCTAssertFalse(app.buttons["Add Mod Folder"].firstMatch.exists)
        XCTAssertFalse(app.buttons["Browse Files"].firstMatch.exists)
        capture("MeloNX-Manager")
        add.tap()
        XCTAssertTrue(zip.waitForExistence(timeout: 8) && patch.exists)
        XCTAssertFalse(app.buttons["Add Mod Folder"].firstMatch.exists)
        XCTAssertFalse(app.buttons["Add Multiple Folders"].firstMatch.exists)
        XCTAssertFalse(app.buttons["Browse Files"].firstMatch.exists)
        capture("MeloNX-Menu")
        print("PASS  ZIP, patch file and the inline paste prompt are available without folder controls")
    }

    @MainActor
    private func tapPaste(_ app: XCUIApplication) {
        let paste = app.descendants(matching: .any).matching(NSPredicate(format: "identifier == 'mod-paste' OR label == 'Paste'")).firstMatch
        XCTAssertTrue(paste.waitForExistence(timeout: 35), String(app.debugDescription.prefix(5000)))
        let ready = XCTNSPredicateExpectation(predicate: NSPredicate(format: "enabled == true"), object: paste)
        XCTAssertEqual(XCTWaiter.wait(for: [ready], timeout: 12), .completed, String(app.debugDescription.prefix(5000)))
        paste.tap()
    }

    @MainActor
    func testPasteFolder() {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchArguments = ["--paste"]
        app.launch()
        tapPaste(app)
        let installed = app.switches["mod-switch-Copied Folder"].firstMatch
        XCTAssertTrue(installed.waitForExistence(timeout: 25), String(app.debugDescription.prefix(5400)))
        XCTAssertEqual(installed.value as? String, "1")
        XCTAssertFalse(app.buttons["mod-add-selected"].firstMatch.exists)
        capture("MeloNX-Paste")
        print("PASS  One copied folder installs directly and gets a named switch")
    }

    @MainActor
    func testPastePack() {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchArguments = ["--paste", "--pack"]
        app.launch()
        tapPaste(app)
        let alpha = app.switches["mod-choice-Alpha"].firstMatch
        let beta = app.switches["mod-choice-Beta"].firstMatch
        let add = app.buttons["mod-add-selected"].firstMatch
        let installed = app.switches["mod-switch-Alpha"].firstMatch
        XCTAssertTrue(alpha.waitForExistence(timeout: 25), String(app.debugDescription.prefix(5000)))
        XCTAssertTrue(beta.exists && add.exists && !add.isEnabled)
        alpha.coordinate(withNormalizedOffset: CGVector(dx: 0.92, dy: 0.5)).tap()
        XCTAssertTrue(waitForValue(alpha, "1") && add.isEnabled)
        app.buttons["Cancel"].firstMatch.tap()
        XCTAssertTrue(app.buttons["Import ZIP"].firstMatch.waitForExistence(timeout: 12))
        XCTAssertFalse(installed.exists)
        tapPaste(app)
        XCTAssertTrue(alpha.waitForExistence(timeout: 25))
        XCTAssertTrue(waitForValue(alpha, "0") && !add.isEnabled)
        alpha.coordinate(withNormalizedOffset: CGVector(dx: 0.92, dy: 0.5)).tap()
        XCTAssertTrue(waitForValue(alpha, "1") && waitForValue(beta, "0"))
        add.tap()
        XCTAssertTrue(installed.waitForExistence(timeout: 25), String(app.debugDescription.prefix(5000)))
        XCTAssertEqual(installed.value as? String, "1")
        XCTAssertFalse(app.switches["mod-switch-Beta"].firstMatch.exists)
        print("PASS  A copied pack can be cancelled and reopened with no selection, then installs only the chosen mod")
    }
}
'''


def project(root, app):
    """Write a disposable two-target project with no packages or signing team."""
    folder = app / "UI/Main/GamesList/AddonManager"
    shutil.copyfile(folder / "ModFolderStore.swift", root / "ModFolderStore.swift")
    shutil.copyfile(folder / "ModsManagerSheet.swift", root / "ModsManagerSheet.swift")
    shutil.copyfile(folder / "AddonFileStore.swift", root / "AddonFileStore.swift")
    shutil.copyfile(folder / "UpdateManagerSheet.swift", root / "UpdateManagerSheet.swift")
    (root / "ManagerDemo.swift").write_text(HOST, encoding="utf-8")
    (root / "ManagerTests.swift").write_text(TESTS, encoding="utf-8")
    objects = {}

    def add(isa, **kwargs):
        key = f"A{len(objects) + 1:023X}"
        objects[key] = dict(isa=isa, **kwargs)
        return key

    def config(settings):
        debug = add("XCBuildConfiguration", name="Debug", buildSettings=settings)
        return add("XCConfigurationList", buildConfigurations=[debug],
                   defaultConfigurationIsVisible="0", defaultConfigurationName="Debug")

    settings = config(dict(SDKROOT="iphoneos", IPHONEOS_DEPLOYMENT_TARGET="17.0", SWIFT_VERSION="5.0",
                           TARGETED_DEVICE_FAMILY="1", CLANG_ENABLE_MODULES="YES",
                           SWIFT_OPTIMIZATION_LEVEL="-Onone", SWIFT_DEFAULT_ACTOR_ISOLATION="MainActor",
                           CODE_SIGN_STYLE="Automatic", ENABLE_USER_SCRIPT_SANDBOXING="YES"))
    srcs, products, targets = [], [], []
    main = add("PBXGroup", children=srcs, sourceTree="<group>")
    prods = add("PBXGroup", name="Products", children=products, sourceTree="<group>")
    srcs.append(prods)
    pbx = add("PBXProject", buildConfigurationList=settings, compatibilityVersion="Xcode 14.0",
              developmentRegion="en", knownRegions=["en", "Base"], mainGroup=main,
              productRefGroup=prods, projectDirPath="", projectRoot="", targets=targets)

    def target(name, files, product, product_type, extension, extra, dependencies):
        builds = []
        for file in files:
            ref = add("PBXFileReference", lastKnownFileType="sourcecode.swift", path=file, sourceTree="<group>")
            srcs.append(ref)
            builds.append(add("PBXBuildFile", fileRef=ref))
        source = add("PBXSourcesBuildPhase", buildActionMask="2147483647", files=builds,
                     runOnlyForDeploymentPostprocessing="0")
        frameworks = add("PBXFrameworksBuildPhase", buildActionMask="2147483647", files=[],
                         runOnlyForDeploymentPostprocessing="0")
        bundle = add("PBXFileReference", explicitFileType=product, includeInIndex="0",
                     path=name + extension, sourceTree="BUILT_PRODUCTS_DIR")
        products.append(bundle)
        build = config(dict(PRODUCT_NAME="$(TARGET_NAME)", PRODUCT_BUNDLE_IDENTIFIER="org.example.melonx." + name,
                            GENERATE_INFOPLIST_FILE="YES", CURRENT_PROJECT_VERSION="1",
                            MARKETING_VERSION="1.0", **extra))
        key = add("PBXNativeTarget", buildConfigurationList=build, buildPhases=[source, frameworks],
                  buildRules=[], dependencies=dependencies, name=name, productName=name,
                  productReference=bundle, productType="com.apple.product-type." + product_type)
        targets.append(key)
        return key

    host = target("ManagerDemo", ["ManagerDemo.swift", "ModFolderStore.swift", "ModsManagerSheet.swift",
                                  "AddonFileStore.swift", "UpdateManagerSheet.swift"],
                  "wrapper.application", "application", ".app",
                  dict(INFOPLIST_KEY_UIApplicationSceneManifest_Generation="YES",
                       INFOPLIST_KEY_UILaunchScreen_Generation="YES", INFOPLIST_KEY_UIFileSharingEnabled="YES",
                       INFOPLIST_KEY_LSSupportsOpeningDocumentsInPlace="YES"), [])
    proxy = add("PBXContainerItemProxy", containerPortal=pbx, proxyType="1", remoteGlobalIDString=host,
                remoteInfo="ManagerDemo")
    dependency = add("PBXTargetDependency", target=host, targetProxy=proxy)
    tests = target("ManagerTests", ["ManagerTests.swift"], "wrapper.cfbundle", "bundle.ui-testing", ".xctest",
                   dict(TEST_TARGET_NAME="ManagerDemo"), [dependency])
    objects[pbx]["attributes"] = {"TargetAttributes": {tests: {"TestTargetID": host}}}
    data = dict(archiveVersion="1", classes={}, objectVersion="56", objects=objects, rootObject=pbx)
    proj = root / "ManagerDemo.xcodeproj"
    schemes = proj / "xcshareddata/xcschemes"
    schemes.mkdir(parents=True)
    (proj / "project.pbxproj").write_bytes(plistlib.dumps(data))
    def ref(key, name, ext):
        return (f'<BuildableReference BuildableIdentifier="primary" BlueprintIdentifier="{key}" '
                f'BuildableName="{name}.{ext}" BlueprintName="{name}" ReferencedContainer="container:ManagerDemo.xcodeproj"/>')
    demo_ref = ref(host, "ManagerDemo", "app")
    test_ref = ref(tests, "ManagerTests", "xctest")
    entries = "".join(f'<BuildActionEntry buildForTesting="YES" buildForRunning="YES" buildForProfiling="NO" '
                      f'buildForArchiving="NO" buildForAnalyzing="NO">{r}</BuildActionEntry>' for r in [demo_ref, test_ref])
    scheme = f'''<?xml version="1.0" encoding="UTF-8"?>
<Scheme LastUpgradeVersion="2700" version="1.7">
<BuildAction parallelizeBuildables="YES" buildImplicitDependencies="YES">
<BuildActionEntries>{entries}</BuildActionEntries></BuildAction>
<TestAction buildConfiguration="Debug" selectedDebuggerIdentifier="Xcode.DebuggerFoundation.Debugger.LLDB"
 selectedLauncherIdentifier="Xcode.DebuggerFoundation.Launcher.LLDB" shouldUseLaunchSchemeArgsEnv="YES">
<Testables><TestableReference skipped="NO" parallelizable="NO">{test_ref}</TestableReference></Testables>
<MacroExpansion>{demo_ref}</MacroExpansion></TestAction>
<LaunchAction buildConfiguration="Debug" selectedDebuggerIdentifier="Xcode.DebuggerFoundation.Debugger.LLDB"
 selectedLauncherIdentifier="Xcode.DebuggerFoundation.Launcher.LLDB" launchStyle="0">
<BuildableProductRunnable runnableDebuggingMode="0">{demo_ref}</BuildableProductRunnable></LaunchAction>
</Scheme>'''
    (schemes / "ManagerDemo.xcscheme").write_text(scheme, encoding="utf-8")
    return proj


def candidates(devices, runtimes, sdk):
    models = ["iPhone 16 Pro", "iPhone 17 Pro", "iPhone 16", "iPhone 17", "iPhone 15 Pro", "iPhone 15"]
    options = []
    for runtime in runtimes:
        key = runtime["identifier"]
        if "iOS-" not in key or not runtime.get("isAvailable"):
            continue
        version = tuple(map(int, runtime["version"].split(".")[:2]))
        if not (17, 0) <= version <= sdk:
            continue
        for phone in devices.get(key, []):
            name = phone["name"]
            if phone["isAvailable"] and name in models:
                # Prefer a released iOS 26 runtime and a conventional phone. A
                # later beta can be listed but incompatible with this Xcode.
                rank = (version[0] == 26, version, -models.index(name))
                options.append((rank, key, name, phone["udid"]))
    used = set()
    for _, key, name, udid in sorted(options, reverse=True):
        if key not in used:
            yield key, name, udid
            used.add(key)


def boot():
    def listing(kind):
        return json.loads(subprocess.check_output(["xcrun", "simctl", "list", kind, "-j"], timeout=45))[kind]

    sdk = subprocess.check_output(["xcrun", "--sdk", "iphonesimulator", "--show-sdk-version"], text=True).strip()
    choices = list(candidates(listing("devices"), listing("runtimes"), tuple(map(int, sdk.split(".")[:2]))))
    print("Simulator SDK", sdk, "Candidates", [(k, n) for k, n, _ in choices], flush=True)
    for key, name, udid in choices[:2]:
        print("Starting", name, key, flush=True)
        try:
            subprocess.run(["xcrun", "simctl", "bootstatus", udid, "-b"], check=True, timeout=150)
            return udid
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            print("Simulator boot failed", error)
            subprocess.run(["xcrun", "simctl", "shutdown", udid], timeout=30)
    sys.exit("No compatible iPhone Simulator finished booting. UI tests did not run.")


def screenshots(result):
    if not (result / "Info.plist").exists():
        return
    directory = result.parent / "attachments"
    try:
        subprocess.run(["xcrun", "xcresulttool", "export", "attachments", "--path", str(result),
                        "--output-path", str(directory)], check=True, timeout=40)
        for case in json.loads((directory / "manifest.json").read_text()):
            for item in case["attachments"]:
                name = item.get("suggestedHumanReadableName", "")
                file = directory / item["exportedFileName"]
                for label in ("MeloNX-Manager", "MeloNX-Menu", "MeloNX-Paste"):
                    if label in name and file.suffix.lower() in (".png", ".jpeg", ".jpg", ".heic"):
                        shutil.copyfile(file, Path.cwd() / (label + file.suffix))
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as error:
        print("Could not export simulator screenshots", error)


def run():
    udid = boot()
    with tempfile.TemporaryDirectory(prefix="manager-ui-") as directory:
        root = Path(directory)
        bundle = root / "Tests.xcresult"
        proj = project(root, Path(sys.argv[1]).resolve() / "src/MeloNX/MeloNX")
        command = ["xcodebuild", "test", "-project", str(proj), "-scheme", "ManagerDemo",
                   "-destination", "platform=iOS Simulator,id=" + udid, "-derivedDataPath", str(root / "Build"),
                   "-parallel-testing-enabled", "NO", "-maximum-test-execution-time-allowance", "240",
                   "-test-timeouts-enabled", "YES", "-resultBundlePath", str(bundle)]
        process = subprocess.Popen(command, cwd=root, start_new_session=True)
        try:
            # A cold launch of the UI runner on a hosted Mac can take seven
            # minutes by itself. Allow time for the assertions and the report.
            status = process.wait(timeout=960)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGTERM)
            process.wait(timeout=15)
            raise
        finally:
            screenshots(bundle)
        if status:
            sys.exit(status)


if __name__ == "__main__":
    run()
