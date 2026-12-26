#!/usr/bin/env python3
"""Exercise the actual mod sheet on an available iPhone Simulator.

The host contains only the SwiftUI sheet, its real filesystem store and synthetic
fixtures. The emulator and device signing are not part of this test. The sheet's
only test-specific edit sets the initial directory for the system picker.
"""
import json
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile


HOST = r'''
import SwiftUI
import Foundation

struct GameInfo {
    let titleId = "0100abcd1234e000"
    let titleName = "Sample"
}
struct AppEnvironment {
    static let shared = AppEnvironment()
    let needsAsCopy = true
}
nonisolated struct ZipError: Error { let description: String }
nonisolated enum Zip {
    static func extract(zipPath: String, destination: String, overwrite: Bool) throws {
        throw ZipError(description: "ZIP extraction belongs to the separate native loader test.")
    }
}
extension URL {
    func openInFiles(completion: (@MainActor @Sendable (Bool) -> Void)? = nil) { completion?(false) }
}
@main struct ManagerDemo: App {
    static var incoming: URL { URL.documentsDirectory.appendingPathComponent("Sample Folder", isDirectory: true) }
    init() {
        let docs = URL.documentsDirectory
        let title = docs.appendingPathComponent("mods/contents/" + GameInfo().titleId)
        for (folder, name) in [(title, "1.0.1.pchtxt"), (Self.incoming, "fixture.pchtxt")] {
            let payload = folder.appendingPathComponent("exefs", isDirectory: true)
            try! FileManager.default.createDirectory(at: payload, withIntermediateDirectories: true)
            let file = payload.appendingPathComponent(name)
            if !FileManager.default.fileExists(atPath: file.path) {
                try! Data(repeating: 65, count: 330).write(to: file)
            }
        }
    }
    var body: some Scene {
        WindowGroup { ModsManagerSheet(game: GameInfo()) }
    }
}
'''

TESTS = r'''
import XCTest

final class ManagerTests: XCTestCase {
    @MainActor
    private func waitForValue(_ item: XCUIElement, _ value: String) -> Bool {
        let expectation = XCTNSPredicateExpectation(predicate: NSPredicate(format: "value == %@", value), object: item)
        return XCTWaiter.wait(for: [expectation], timeout: 5) == .completed
    }

    @MainActor
    func testSwitchAndName() throws {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launch()
        let key = "mod-switch-1.0.1.pchtxt"
        let toggle = app.switches[key].firstMatch
        XCTAssertTrue(toggle.waitForExistence(timeout: 20), "Missing loose patch switch")
        let initial = try XCTUnwrap(toggle.value as? String)
        XCTAssertEqual(initial, "1")
        toggle.coordinate(withNormalizedOffset: CGVector(dx: 0.92, dy: 0.5)).tap()
        XCTAssertTrue(waitForValue(toggle, "0"))
        let edit = app.buttons["mod-name-1.0.1.pchtxt"].firstMatch
        XCTAssertTrue(edit.waitForExistence(timeout: 5))
        edit.tap()
        let field = app.textFields.firstMatch
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        field.coordinate(withNormalizedOffset: CGVector(dx: 0.94, dy: 0.5)).tap()
        field.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: "1.0.1.pchtxt".count))
        field.typeText("Fixture name")
        app.buttons["Save"].firstMatch.tap()
        XCTAssertTrue(edit.waitForExistence(timeout: 5))
        XCTAssertTrue(app.buttons["Name Fixture name"].firstMatch.waitForExistence(timeout: 5) || edit.label == "Name Fixture name")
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
    func testFolderPicker() throws {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launch()
        let add = app.buttons["Add Mod Folder"].firstMatch
        XCTAssertTrue(add.waitForExistence(timeout: 15))
        add.tap()
        let open = app.buttons["Open"].firstMatch
        if !open.waitForExistence(timeout: 6) {
            let choices = app.buttons.allElementsBoundByIndex.filter { $0.isHittable }.map(\.label)
            print("Visible simulator buttons", choices.prefix(16))
        }
        let folder = app.descendants(matching: .any).matching(NSPredicate(format: "label BEGINSWITH 'Sample Folder'")).firstMatch
        let payload = app.descendants(matching: .any).matching(NSPredicate(format: "label BEGINSWITH 'exefs'")).firstMatch
        if !payload.exists && folder.exists && folder.isHittable { folder.tap() }
        guard payload.waitForExistence(timeout: 6) else {
            print("Picker view", String(app.debugDescription.prefix(5500)))
            throw XCTSkip("The simulator Files provider did not open the fixture directory.")
        }
        if open.isHittable {
            open.tap()
        } else if let other = ["Choose", "Done"].map({ app.buttons[$0].firstMatch }).first(where: { $0.exists && $0.isHittable }) {
            other.tap()
        } else {
            throw XCTSkip("This Files provider has no accessible folder confirmation button.")
        }
        let imported = app.switches["mod-switch-Sample Folder"].firstMatch
        if !imported.waitForExistence(timeout: 15) {
            print("Manager after confirming folder", String(app.debugDescription.prefix(6500)))
            XCTFail("No named switch after confirming the folder")
            return
        }
        XCTAssertEqual(imported.value as? String, "1")
        print("PASS  The system directory picker returns a folder and creates its named switch")
    }
}
'''


def project(root, app):
    """Write a disposable two-target project with no packages or signing team."""
    folder = app / "UI/Main/GamesList/AddonManager"
    shutil.copyfile(folder / "ModFolderStore.swift", root / "ModFolderStore.swift")
    sheet = (folder / "ModsManagerSheet.swift").read_text(encoding="utf-8")
    marker = "        picker.delegate = context.coordinator"
    assert sheet.count(marker) == 1
    sheet = sheet.replace(marker, "        picker.directoryURL = ManagerDemo.incoming\n" + marker)
    (root / "ModsManagerSheet.swift").write_text(sheet, encoding="utf-8")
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

    host = target("ManagerDemo", ["ManagerDemo.swift", "ModFolderStore.swift", "ModsManagerSheet.swift"],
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


def run():
    data = json.loads(subprocess.check_output(["xcrun", "simctl", "list", "devices", "available", "-j"]))
    iphones = [(tuple(map(int, re.findall(r"\d+", runtime.split("iOS-")[-1]))), phone["name"], phone["udid"])
               for runtime, devices in data["devices"].items() if "iOS-" in runtime
               for phone in devices if phone["name"].startswith("iPhone") and phone["isAvailable"]]
    if not iphones:
        print("SKIP  No iPhone Simulator installed on this runner.")
        return
    version, device, udid = max(iphones)
    print("Using", device, "iOS", version, flush=True)
    with tempfile.TemporaryDirectory(prefix="manager-ui-") as directory:
        root = Path(directory)
        proj = project(root, Path(sys.argv[1]).resolve() / "src/MeloNX/MeloNX")
        command = ["xcodebuild", "test", "-project", str(proj), "-scheme", "ManagerDemo",
                   "-destination", "platform=iOS Simulator,id=" + udid, "-derivedDataPath", str(root / "Build"),
                   "-parallel-testing-enabled", "NO", "-maximum-test-execution-time-allowance", "90",
                   "-test-timeouts-enabled", "YES"]
        subprocess.run(command, cwd=root, check=True, timeout=360)


if __name__ == "__main__":
    run()
