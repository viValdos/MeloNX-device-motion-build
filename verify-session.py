#!/usr/bin/env python3
"""Exercise the actual picker callbacks, scope lifetime and game wait loop.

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
    callbacks = between(sheet, "    private func choose(", "    private func paste(")
    callbacks += between(sheet, "    private nonisolated static func readSelection(", "// MARK: - Folder selection")
    chooser = sheet[sheet.index("    private func browse("):].replace("NSItemProvider", "TestProvider")
    chooser = chooser.replace("private func receive(", "func receive(").replace("private func install()", "func install()")
    importer = between(importer, "class FileImporterManager:", "extension FileImporterManager {")
    for action in ("startAccessing", "stopAccessing"):
        token = action + "SecurityScopedResource()"
        replacement = action + "TestScope()"
        assert token in importer and token in callbacks and token in chooser and token in grants and token in game_access
        chooser = chooser.replace(token, replacement)
        importer = importer.replace(token, replacement)
        callbacks = callbacks.replace(token, replacement)
        grants = grants.replace(token, replacement)
        game_access = game_access.replace(token, replacement)
    declarations = between(sheet, "private enum ModPickerMode:", "struct ModsManagerSheet:")
    state = between(core, "public enum StartedState", "public final class RyujinxController")
    wait = waiting[waiting.index("    private func waitForLaunch()"):]
    return (STUBS.replace("// GAME_ACCESS", game_access) + grants + state + WAITING + wait +
            importer + declarations + MANAGER + callbacks + CHOOSER + chooser + TESTS)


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
        throw ZipError(description: "Invalid ZIP test fixture")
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
    init(_ store: ModFolderStore) { self.store = store }
    func reload() { rows = (try? store.list().rows) ?? [] }
    func begin(_ mode: ModPickerMode) -> ModDocumentPicker {
        choose(mode)
        return ModDocumentPicker(mode: picker!, finish: picked)
    }
    func dismiss() { picker = nil; pickerClosed() }
'''

CHOOSER = '''
private final class ChooserHarness {
    let store: ModFolderStore
    let area = ModFolderStaging()
    var selection = ModFolderStore.Selection()
    var waitingForPicker = false
    var picker: ModPickerMode?
    var status: String?
    var notice: String?
    var installing = false
    var done = false
    var failed = false
    var busy: Bool { status != nil || picker != nil }
    var reader: ModFolderReader { ModFolderReader(store: store, area: area) }
    init(_ store: ModFolderStore) { self.store = store }
    func begin(_ mode: ModPickerMode) -> ModDocumentPicker {
        browse(mode)
        return ModDocumentPicker(mode: picker!) { self.picked($0, mode: mode) }
    }
    func dismiss() { picker = nil; pickerClosed() }
    func finish(_ messages: [String], _ failed: Bool) { done = true; self.failed = failed }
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
        let chooser = ChooserHarness(library)
        let selection = chooser.begin(.folders)
        let delegate = selection.makeCoordinator()
        let picker = selection.makeUIViewController(context: .init(coordinator: delegate))
        check(picker.types == [.folder] && !picker.copied && picker.allowsMultipleSelection,
              "Browse Files requests directories in place on copy-mode installs")
        delegate.documentPicker(picker, didPickDocumentsAt: [source])
        delegate.documentPickerWasCancelled(picker)
        chooser.dismiss()
        try await until { !chooser.busy }
        check(chooser.selection.rows.map(\.name) == [source.lastPathComponent] && chooser.notice == nil,
              "Successful picker callback survives late cancel and dismissal")
        check(scope.active == 0 && scope.total == 1, "The folder scope is balanced after copying")
        check(try library.list().rows.isEmpty && chooser.selection.checked.isEmpty, "A callback previews without installing")
        chooser.install()
        check(!chooser.installing, "Add is inactive for an empty selection")
        chooser.selection.toggleAll()
        chooser.install()
        try await until { chooser.done }
        check(try !chooser.failed && library.list().rows.map(\.name) == [source.lastPathComponent],
              "Confirming a checked row creates the named mod")
        let installed = try library.directory().appendingPathComponent("Sample 21'9 Mod/exefs/1.0.1.pchtxt")
        check(try Data(contentsOf: installed) == data, "Coordinator copied the entire named folder")
        let next = ChooserHarness(library)
        let noURL = next.begin(.folders)
        let multiple = noURL.makeCoordinator()
        let many = noURL.makeUIViewController(context: .init(coordinator: multiple))
        check(many.allowsMultipleSelection && many.types == [.folder], "Multi-folder picker keeps directory type")
        multiple.documentPicker(many, didPickDocumentsAt: [])
        next.dismiss()
        check(next.notice?.contains("empty selection") == true, "Empty selection reports a specific result")
        let cancelledPicker = next.begin(.folders).makeCoordinator()
        cancelledPicker.documentPickerWasCancelled(picker)
        next.dismiss()
        check(next.notice == nil && !next.busy && next.selection.rows.isEmpty, "Cancel returns to the chooser without writing")
        _ = next.begin(.folders)
        next.dismiss()
        check(next.notice?.contains("returned no folders") == true, "Dismissal with no delegate is visible")
        next.receive([TestProvider(url: source, suggestedName: "From Copy", mode: .copy),
                      TestProvider(url: nil, suggestedName: nil, mode: .inPlace),
                      TestProvider(url: source, suggestedName: "From Drop", mode: .inPlace),
                      TestProvider(url: source, suggestedName: "From URL", mode: .fileURL),
                      TestProvider(url: source, suggestedName: "From Fallback", mode: .fallback)])
        try await until { !next.busy }
        check(next.selection.rows.map(\.name) == ["From Copy", "From Drop", "From URL", "From Fallback"],
              "Every valid provider is processed, including file URL fallback")
        check(next.notice != nil && next.selection.selected.isEmpty && scope.active == 0,
              "An empty provider reports an error without checking rows or leaking access")
        let another = next.begin(.folders).makeCoordinator()
        another.documentPicker(picker, didPickDocumentsAt: [source, base.appendingPathComponent("Missing")])
        next.dismiss()
        try await until { !next.busy }
        check(next.selection.rows.count == 5 && next.notice?.contains("Missing") == true && scope.active == 0,
              "Multiple folder URLs preserve successful rows and release all access after errors")
        let fileInput = sheet.begin(.patches)
        let fileDelegate = fileInput.makeCoordinator()
        let files = fileInput.makeUIViewController(context: .init(coordinator: fileDelegate))
        check(files.copied && files.types == [.item] && files.allowsMultipleSelection, "Patch files request copy access")
        let copied = base.appendingPathComponent("copy.ips")
        try data.write(to: copied)
        fileDelegate.documentPicker(files, didPickDocumentsAt: [copied])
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
        print("Completed \(count) session and picker checks.")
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
