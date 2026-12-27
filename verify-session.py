#!/usr/bin/env python3
"""Exercise the picker callbacks, preference storage, scope lifetime and game wait loop.

The document picker, permissions and device readiness are test doubles.
The filesystem, Swift tasks, cancellation and app code run for real.
On macOS this uses Foundation's NSFileCoordinator for the directory read.
"""
from pathlib import Path
import subprocess
import sys
import tempfile


def fixture(app):
    def read(path):
        return (app / path).read_text(encoding="utf-8")

    def between(s, start, end):
        i = s.index(start)
        return s[i:s.index(end, i)]

    core = read("Core/RyujinxController.swift")
    waiting = read("UI/Main/NoJITView.swift")
    content = read("UI/Main/ContentView.swift")
    assert ".task(id: game.id)" in waiting and "Task.detached" not in waiting
    assert "NoJITView(game: game, handlesLaunch: false)" in content
    assert content.count("isRunning.isEntitlement()") == 2
    importer = read("Common/FileImporter.swift")
    folders = read("Common/ROMFolders/RomFolderManager.swift")
    grants = between(folders, "struct LibraryDirectoryAccess {", "class ROMFolderManager:")
    game_access = between(core, "    private var openGameScope:", "    @Published public var isRunning:")
    assert "updateGameAccess()" in core and "ROMFolderManager.shared.libraryFolders()" in core
    assert "loadBookmarks()" not in core and "updated[index] = fresh" in folders
    sheet = read("UI/Main/GamesList/AddonManager/ModsManagerSheet.swift")
    assert all(term not in sheet for term in ["Add Mod Folder", "Browse Files", "ModFolderChooser", ".onDrop(", "Mod Imports"])
    assert all(term in sheet for term in ["Import ZIP", "Add Patch File", "Copied a folder in Files?", "PasteButton"])
    callbacks = sheet[sheet.index("    private func choose("):].replace("NSItemProvider", "TestProvider")
    importer = between(importer, "class FileImporterManager:", "extension FileImporterManager {")
    for action in ("startAccessing", "stopAccessing"):
        token = action + "SecurityScopedResource()"
        replacement = action + "TestScope()"
        assert token in importer and token in callbacks and token in grants and token in game_access
        importer = importer.replace(token, replacement)
        callbacks = callbacks.replace(token, replacement)
        grants = grants.replace(token, replacement)
        game_access = game_access.replace(token, replacement)
    declarations = between(sheet, "private enum ModPickerMode:", "struct ModsManagerSheet:")
    state = between(core, "public enum StartedState", "public final class RyujinxController")
    wait = waiting[waiting.index("    private func waitForLaunch()"):]
    # Run the real settings storage in a throwaway suite. Omit only the UI publisher.
    settings = read("UI/Main/Settings/NativeSettingsManager.swift")
    settings = settings[settings.index("infix operator ?="):]
    settings = settings.replace(between(settings, "        NotificationCenter.default.publisher", "    }\n    \n    static func setShared"), "")
    settings = settings.replace("    private var cancellables = Set<AnyCancellable>()",
                                "    let objectWillChange = TestChangePublisher()")
    settings = settings.replace("UserDefaults.standard", "PreferenceTest.defaults")
    assert "UserDefaults." not in settings
    return (STUBS.replace("// GAME_ACCESS", game_access) + grants + state + WAITING + wait +
            importer + declarations + MANAGER + callbacks + PREFERENCES + settings + TESTS)


STUBS = r'''
import Foundation

public struct GameInfo {
    let id: String
    var fileURL: URL { URL(fileURLWithPath: id + ".demo") }
}
class RyujinxController {
    // GAME_ACCESS
    var emulationThreadActive = false
    func sync() { updateGameAccess() }
    var isRunning: RunningState = .stopped
    var isJITEnabled = false
    var launched = [String]()
    func startGame(_ game: GameInfo) { launched.append(game.id) }
}
enum JITProvider { case disabled }
struct Settings {
    let value = JITProvider.disabled
    func jitProvider(_ provider: JITProvider) -> Settings { self }
}
enum EnableJIT {
    static var requests = 0
    static func enableJIT(_ provider: JITProvider) { requests += 1 }
}
enum Animation { case spring(response: Double, dampingFraction: Double) }
func withAnimation(_ animation: Animation, changes: () -> Void) { changes() }

enum UTType: String {
    case item, folder, zip, fileURL
    var identifier: String { rawValue }
}
struct TestProvider {
    let url: URL?
    let suggestedName: String?
    enum Mode { case inPlace, copy, fileURL, fallback }
    let mode: Mode
    func hasItemConformingToTypeIdentifier(_ id: String) -> Bool {
        mode == .fallback || (mode == .fileURL ? id == "fileURL" : id == "folder")
    }
    func loadInPlaceFileRepresentation(forTypeIdentifier: String, completion: (URL?, Bool, Error?) -> Void) {
        completion(mode == .inPlace ? url : nil, true, nil)
    }
    func loadFileRepresentation(forTypeIdentifier: String, completion: (URL?, Error?) -> Void) {
        completion(mode == .copy ? url : nil, nil)
    }
    func loadDataRepresentation(forTypeIdentifier: String, completion: (Data?, Error?) -> Void) {
        completion(url?.dataRepresentation, nil)
    }
}
protocol UIDocumentPickerDelegate: AnyObject {}
protocol UIAdaptivePresentationControllerDelegate: AnyObject {}
protocol ObservableObject {}
struct PickerContext<T> { let coordinator: T }
protocol UIViewControllerRepresentable {
    associatedtype Coordinator
    func makeCoordinator() -> Coordinator
}
extension UIViewControllerRepresentable {
    typealias Context = PickerContext<Coordinator>
}
class UIViewController {
    var viewIfLoaded: UIViewController? { self }
    var window: Int? = 1
    var last: UIDocumentPickerViewController?
    func present(_ picker: UIDocumentPickerViewController, animated: Bool) { last = picker }
}
class UIPresentationController {
    let presentedViewController: UIViewController
    init(_ picker: UIViewController) { presentedViewController = picker }
    weak var delegate: UIAdaptivePresentationControllerDelegate?
}
class UIDocumentPickerViewController: UIViewController {
    enum Style { case formSheet }
    var modalPresentationStyle = Style.formSheet
    weak var delegate: UIDocumentPickerDelegate?
    var allowsMultipleSelection = false
    let types: [UTType]
    let copied: Bool
    var presentationController: UIPresentationController? { nil }
    init(forOpeningContentTypes types: [UTType], asCopy copy: Bool) {
        self.types = types
        self.copied = copy
    }
}
enum AppAlerts {
    static var presenter: UIViewController? = UIViewController()
    static func topViewController() -> UIViewController? { presenter }
}
class AppEnvironment {
    static let shared = AppEnvironment()
    var needsAsCopy = true
}
nonisolated final class ScopeCounter: @unchecked Sendable {
    static let shared = ScopeCounter()
    private let lock = NSLock()
    private var entries = 0
    private var acquired = 0
    func change(_ n: Int) {
        lock.lock()
        defer { lock.unlock() }
        entries += n
        if n == 1 { acquired += 1 }
        precondition(entries >= 0)
    }
    var active: Int { lock.lock(); defer { lock.unlock() }; return entries }
    var total: Int { lock.lock(); defer { lock.unlock() }; return acquired }
}
extension URL {
    nonisolated func startAccessingTestScope() -> Bool {
        guard lastPathComponent != "copy.ips" else { return false }
        ScopeCounter.shared.change(1)
        return true
    }
    nonisolated func stopAccessingTestScope() { ScopeCounter.shared.change(-1) }
}
#if os(Windows)
nonisolated struct NSFileCoordinator {
    func coordinate(readingItemAt url: URL, options: [Int], error: inout NSError?, byAccessor read: (URL) -> Void) { read(url) }
}
#endif
nonisolated struct ZipError: Error { let description: String }
nonisolated enum Zip {
    static func extract(zipPath: String, destination: String, overwrite: Bool) throws {
        let name = URL(fileURLWithPath: zipPath).lastPathComponent
        guard name == "one.zip" || name == "pack.zip" else { throw ZipError(description: "Invalid ZIP test fixture") }
        precondition(!overwrite)
        for mod in (name == "pack.zip" ? ["Alpha", "Beta"] : ["Only Mod"]) {
            let folder = URL(fileURLWithPath: destination).appendingPathComponent(mod + "/romfs")
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            try Data(mod.utf8).write(to: folder.appendingPathComponent("payload.txt"))
        }
    }
}
'''

WAITING = '''
struct Waiting {
    let game: GameInfo
    let ryujinxController: RyujinxController
    var handlesLaunch = true
    let nativeSettingsManager = Settings()
    func run() async { await waitForLaunch() }
'''

MANAGER = '''
private final class Manager {
    let store: ModFolderStore
    var busy: Bool { progress != nil }
    var progress: String?
    var resultText: String?
    var importFailed = false
    var pendingPicker = false
    var picker: ModPickerMode?
    var rows: [ModFolderStore.Row] = []
    var pendingMods: ModImportReader.Batch?
    var selection = ModFolderStore.Selection(rows: [])
    func copied(_ items: [TestProvider]) { paste(items) }
    func confirm() { addSelected() }
    func cancel() { cancelPack() }
    init(_ store: ModFolderStore) { self.store = store }
    func reload() { rows = (try? store.list().rows) ?? [] }
    func begin(_ mode: ModPickerMode) -> ModDocumentPicker {
        choose(mode)
        return ModDocumentPicker(mode: picker!) { self.picked($0, archive: mode == .archive) }
    }
    func dismiss() { picker = nil; pickerClosed() }
'''

PREFERENCES = r'''
struct Binding<T> {
    let get: () -> T
    let set: (T) -> Void
}
struct TestChangePublisher { func send() {} }
struct PreferenceTest {
    static let suite = "MeloNX-Tests-" + UUID().uuidString
    static let defaults = UserDefaults(suiteName: suite)!
    struct Scalar: Codable {
        let count: Int
        init(_ number: Int) { count = number }
        init(from decoder: Decoder) throws { count = try decoder.singleValueContainer().decode(Int.self) }
        func encode(to encoder: Encoder) throws {
            var container = encoder.singleValueContainer()
            try container.encode(count)
        }
    }
    struct Record: Codable { let amount: Int }
    static func run() throws {
        defer { defaults.removePersistentDomain(forName: suite) }
        let global = NativeSettingsManager()
        let number: Setting<Double> = global.number
        Checks.check(number.value == 0.0, "A floating point preference without a value starts at zero")
        let explicit = Setting<Double>(name: "number", defaultAny: 2, parent: global)
        let implicit = Setting<Double>(name: "number", defaultAny: nil, parent: global)
        Checks.check(Set([explicit, implicit]).count == 1, "Equal settings hash alike with different defaults")
        let value = global.scalar(Scalar(0))
        value.value = Scalar(70)
        Checks.check(NativeSettingsManager().scalar(Scalar(1)).value.count == 70,
                     "A single-value Codable preference survives a new settings manager")
        let record = global.record(Record(amount: 2))
        record.value = Record(amount: 33)
        Checks.check(record.value.amount == 33, "Read a saved structured preference")
        defaults.set(try JSONEncoder().encode(Record(amount: 19)), forKey: "record")
        Checks.check(record.value.amount == 19, "Read an existing JSON preference")
        defaults.set(try PropertyListEncoder().encode(Record(amount: 11)), forKey: "record")
        Checks.check(record.value.amount == 11, "Read an existing binary property list")
        let archive = try NSKeyedArchiver.archivedData(withRootObject: NSString(string: "label"), requiringSecureCoding: false)
        defaults.set(archive, forKey: "legacy")
        Checks.check(global.legacy("default").value == "label", "Read an archived Foundation preference")
        defaults.set(Data([0xFF, 0xFE, 1]), forKey: "record")
        Checks.check(record.value.amount == 2, "Damaged preference uses its fallback")
        let local = NativeSettingsManager("0100abcd1234e000", true)
        let game = local.scalar(Scalar(0))
        Checks.check(game.value.count == 70, "An unset override uses the global preference")
        game.value = Scalar(20)
        Checks.check(game.value.count == 20 && value.value.count == 70 && NativeSettingsManager.exists(local.titleId),
                     "Changing a per-game value leaves the global preference untouched")
        local.reset()
        Checks.check(game.value.count == 70 && !NativeSettingsManager.exists(local.titleId),
                     "Resetting overrides restores the global preference")
    }
}
'''

TESTS = r'''
@main struct Checks {
    static var count = 0
    static func check(_ ok: Bool, _ message: String) {
        guard ok else { print("FAIL  " + message); exit(1) }
        count += 1
        print("PASS  " + message)
    }
    static func until(_ ready: () -> Bool) async throws {
        for _ in 0..<500 {
            if ready() { return }
            try await Task.sleep(nanoseconds: 10_000_000)
        }
        throw ModFolderStore.Problem("Timed out waiting for a test callback.")
    }
    static func main() async throws {
        try PreferenceTest.run()
        let game = GameInfo(id: "A")
        let other = GameInfo(id: "B")
        let controller = RyujinxController()
        let view = Waiting(game: game, ryujinxController: controller)
        let mirror = Waiting(game: game, ryujinxController: controller, handlesLaunch: false)
        for state: StartedState in [.entitlement, .extendedEntitlement, .usersList, .noJIT, .none] {
            let running = RunningState.started(game: game, state: state)
            check(running.isEntitlement() == (state == .entitlement || state == .extendedEntitlement),
                  "Correct entitlement alert for \(state)")
        }
        check(!RunningState.stopped.isEntitlement() && !RunningState.crashed(result:"").isEntitlement(),
              "Stopped and crashed states never present a permission alert")
        controller.isRunning = .started(game: game, state: .noJIT)
        await mirror.run()
        check(EnableJIT.requests == 0, "AirPlay mirror does not launch a second task")
        let cancelled = Task { await view.run() }
        try await until { EnableJIT.requests == 1 }
        cancelled.cancel()
        await cancelled.value
        check(controller.launched.isEmpty, "A cancelled waiting screen stops polling")
        let stopped = Task { await view.run() }
        try await until { EnableJIT.requests == 2 }
        controller.isRunning = .stopped
        controller.isJITEnabled = true
        await stopped.value
        check(controller.launched.isEmpty, "Go Back prevents a delayed launch")
        controller.isJITEnabled = false
        controller.isRunning = .started(game: game, state: .noJIT)
        let replaced = Task { await view.run() }
        try await until { EnableJIT.requests == 3 }
        controller.isRunning = .started(game: other, state: .noJIT)
        controller.isJITEnabled = true
        await replaced.value
        check(controller.launched.isEmpty, "Changing the pending game invalidates the old launch")
        controller.isRunning = .started(game: game, state: .noJIT)
        await view.run()
        check(controller.launched == ["A"], "A matching pending game starts once when ready")

        let fm = FileManager.default
        let base = fm.temporaryDirectory.appendingPathComponent("picker-\(UUID().uuidString)", isDirectory: true)
        try fm.createDirectory(at: base, withIntermediateDirectories: true)
        defer { try? fm.removeItem(at: base) }
        let docs = base.appendingPathComponent("Documents", isDirectory: true)
        try fm.createDirectory(at: docs, withIntermediateDirectories: true)
        let source = base.appendingPathComponent("Sample 21'9 Mod", isDirectory: true)
        let payload = source.appendingPathComponent("exefs", isDirectory: true)
        try fm.createDirectory(at: payload, withIntermediateDirectories: true)
        let patch = payload.appendingPathComponent("1.0.1.pchtxt")
        let data = Data(repeating: 49, count: 330)
        try data.write(to: patch)
        let library = ModFolderStore(documents: docs, titleID: "0100abcd1234e000")
        let sheet = Manager(library)
        let scope = ScopeCounter.shared
        sheet.copied([TestProvider(url: source, suggestedName: source.lastPathComponent, mode: .inPlace)])
        try await until { !sheet.busy }
        check(sheet.pendingMods == nil && sheet.rows.map(\.name) == [source.lastPathComponent] && !sheet.importFailed,
              "Paste imports one copied mod directly without a folder screen")
        check(scope.active == 0 && scope.total == 1, "The paste access scope is balanced after copying")
        let installed = try library.directory().appendingPathComponent("Sample 21'9 Mod/exefs/1.0.1.pchtxt")
        check(try Data(contentsOf: installed) == data, "The copied payload is byte-for-byte identical")
        sheet.copied([TestProvider(url: source, suggestedName: "From Copy", mode: .copy),
                      TestProvider(url: nil, suggestedName: nil, mode: .inPlace),
                      TestProvider(url: source, suggestedName: "From Files", mode: .inPlace),
                      TestProvider(url: source, suggestedName: "From URL", mode: .fileURL),
                      TestProvider(url: source, suggestedName: "From Fallback", mode: .fallback)])
        try await until { !sheet.busy }
        check(sheet.selection.rows.map(\.name) == ["From Copy", "From Files", "From URL", "From Fallback"],
              "All available paste representations work, including file URL fallback")
        check(sheet.pendingMods?.errors.count == 1 && sheet.selection.selected.isEmpty && scope.active == 0,
              "An empty provider reports an error without checking mods or leaking access")
        sheet.confirm()
        check(!sheet.busy && sheet.pendingMods != nil, "Empty pack selections cannot be installed")
        sheet.cancel()
        check(try sheet.pendingMods == nil && library.list().rows.count == 1, "Cancelling a pack leaves installed mods alone")
        let noURL = sheet.begin(.patches)
        let multiple = noURL.makeCoordinator()
        let many = noURL.makeUIViewController(context: .init(coordinator: multiple))
        multiple.documentPicker(many, didPickDocumentsAt: [])
        sheet.dismiss()
        check(sheet.resultText?.contains("empty selection") == true, "Empty selection reports a specific result")
        let cancelPicker = sheet.begin(.archive).makeCoordinator()
        cancelPicker.documentPickerWasCancelled(many)
        sheet.dismiss()
        check(sheet.resultText == nil && !sheet.busy && sheet.rows.count == 1, "Cancel returns to the manager without an error")
        _ = sheet.begin(.archive)
        sheet.dismiss()
        check(sheet.resultText?.contains("without returning") == true, "Dismissal with no delegate is visible")
        let fileInput = sheet.begin(.patches)
        let fileDelegate = fileInput.makeCoordinator()
        let files = fileInput.makeUIViewController(context: .init(coordinator: fileDelegate))
        check(files.copied && files.types == [.item] && files.allowsMultipleSelection, "Patch files request copy access")
        let copied = base.appendingPathComponent("copy.ips")
        try data.write(to: copied)
        fileDelegate.documentPicker(files, didPickDocumentsAt: [copied])
        fileDelegate.documentPickerWasCancelled(files)
        sheet.dismiss()
        try await until { !sheet.busy }
        check(sheet.rows.count == 2 && !sheet.importFailed && scope.active == 0, "Readable temporary copy works without a security scope")
        let zip = sheet.begin(.archive)
        let zipDelegate = zip.makeCoordinator()
        let archive = zip.makeUIViewController(context: .init(coordinator: zipDelegate))
        check(archive.copied && archive.types == [.zip], "ZIP picker requests a copied archive")
        let broken = base.appendingPathComponent("bad.zip")
        try data.write(to: broken)
        zipDelegate.documentPicker(archive, didPickDocumentsAt: [broken])
        sheet.dismiss()
        try await until { !sheet.busy }
        check(sheet.importFailed && sheet.resultText?.contains("Invalid ZIP test fixture") == true &&
              sheet.rows.count == 2 && scope.active == 0, "A failed archive reports the cause and preserves the list")

        let dirInput = sheet.begin(.patches).makeCoordinator()
        dirInput.documentPicker(files, didPickDocumentsAt: [source])
        sheet.dismiss()
        try await until { !sheet.busy }
        check(sheet.importFailed && sheet.rows.count == 2 && scope.active == 0,
              "A directory cannot be imported through the patch-file action")
        func sendZIP(_ name: String) async throws {
            let item = base.appendingPathComponent(name)
            try data.write(to: item)
            let delegate = sheet.begin(.archive).makeCoordinator()
            delegate.documentPicker(archive, didPickDocumentsAt: [item])
            delegate.documentPickerWasCancelled(archive)
            sheet.dismiss()
            try await until { !sheet.busy }
        }
        try await sendZIP("one.zip")
        check(sheet.pendingMods == nil && sheet.rows.contains { $0.name == "Only Mod" && $0.enabled == true },
              "A single-mod ZIP installs directly even after late cancellation")
        try await sendZIP("pack.zip")
        check(sheet.selection.rows.map(\.name) == ["Alpha", "Beta"] && sheet.selection.checked.isEmpty,
              "ZIP variants are listed by name without enabling both")
        let alpha = sheet.selection.rows[0]
        sheet.selection.set(alpha, selected: true)
        sheet.confirm()
        try await until { !sheet.busy }
        check(sheet.pendingMods == nil && sheet.rows.contains { $0.name == "Alpha" } && !sheet.rows.contains { $0.name == "Beta" },
              "Adding one variant installs exactly that mod")
        check(scope.active == 0 && !sheet.importFailed, "File access is balanced after ZIP and patch operations")
        let manager = FileImporterManager.shared
        let presenter = AppAlerts.presenter!
        var completions = 0
        var issue = 0
        func report(_ result: Result<[URL], Error>) {
            if case .failure(let error) = result { issue = (error as NSError).code }
            completions += 1
        }
        let before = scope.total
        manager.importFiles(types: [.zip, .folder], securityScoped: false, completion: report)
        let first = presenter.last!
        check(first.types == [.zip] && first.copied, "Mixed file picker retains copy mode")
        manager.importFiles(types: [.folder], completion: report)
        check(issue == 4 && presenter.last === first, "A busy picker preserves its first completion")
        manager.documentPicker(first, didPickDocumentsAt: [source])
        try await until { completions == 2 }
        check(scope.total == before, "Asynchronous consumer opens only its own scope")
        var activity = -1
        manager.importFiles(types: [.folder]) { result in
            activity = scope.active
            report(result)
        }
        let second = presenter.last!
        check(second.types == [.folder] && !second.copied, "Bookmark picker keeps directory type")
        manager.documentPickerWasCancelled(first)
        manager.documentPicker(second, didPickDocumentsAt: [source, copied])
        try await until { completions == 3 }
        check(activity == 1 && scope.active == 0 && scope.total == before + 1, "Only acquired URLs are released, after the correct callback")
        manager.importFiles(types: [.item], completion: report)
        let last = presenter.last!
        manager.presentationControllerDidDismiss(UIPresentationController(last))
        manager.documentPickerWasCancelled(last)
        try await until { completions == 4 }
        check(issue == 2 && completions == 4 && scope.active == 0, "Swipe cancellation completes once and releases the picker")
        AppAlerts.presenter = nil
        manager.importFiles(types: [.item], completion: report)
        check(issue == 1 && completions == 5, "Missing presentation window returns an error")

        var access = LibraryDirectoryAccess()
        let opened = scope.total
        for _ in 0..<100 {
            let folders = access.update([docs, source, docs])
            precondition(folders == [docs, source])
        }
        check(scope.total == opened + 2 && scope.active == 2, "100 library scans acquire each distinct folder once")
        _ = access.update([source])
        check(scope.active == 1, "Removing a bookmark releases only its directory")
        _ = access.update([])
        check(scope.active == 0, "Empty library releases all grants")
        controller.isRunning = .started(game: game, state: .noJIT)
        controller.sync()
        controller.isRunning = .started(game: game)
        controller.sync()
        check(scope.active == 1 && scope.total == opened + 3, "The same game keeps one grant through wait and launch")
        controller.emulationThreadActive = true
        controller.isRunning = .stopped
        controller.sync()
        check(scope.active == 1, "An early exit leaves the grant open until the native thread ends")
        controller.emulationThreadActive = false
        controller.sync()
        check(scope.active == 0, "Finishing emulation releases the selected file")
        controller.isRunning = .started(game: other, state: .noJIT)
        controller.sync()
        controller.isRunning = .stopped
        controller.sync()
        check(scope.active == 0 && scope.total == opened + 4, "Going back from the wait releases the selected file")
        print("Completed \(count) session, settings and picker checks.")
    }
}
'''

if __name__ == "__main__":
    app = Path(sys.argv[1]).resolve() / "src/MeloNX/MeloNX"
    with tempfile.TemporaryDirectory(prefix="melonx-session-") as directory:
        root = Path(directory)
        probe = root / "Check.swift"
        probe.write_text(fixture(app), encoding="utf-8")
        store = app / "UI/Main/GamesList/AddonManager/ModFolderStore.swift"
        subprocess.run(["xcrun", "swiftc", "-swift-version", "5", "-default-isolation", "MainActor",
                        "-parse-as-library", str(store), str(probe), "-o", str(root / "checks")], check=True)
        subprocess.run([str(root / "checks")], check=True, timeout=40)
