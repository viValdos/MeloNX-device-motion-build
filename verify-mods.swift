// Standalone filesystem tests for ModFolderStore. Run with the same Swift compiler as the app.
import Foundation

let fm = FileManager.default
let base = fm.temporaryDirectory.appendingPathComponent("mod-store-\(UUID().uuidString)", isDirectory: true)
let docs = base.appendingPathComponent("Documents", isDirectory: true)
let incoming = base.appendingPathComponent("Downloads", isDirectory: true)
let game = "0100abcd1234e000"
let store = ModFolderStore(documents: docs, titleID: game)
let contents = docs.appendingPathComponent("mods/contents")
let root = contents.appendingPathComponent(game.uppercased())
let metadata = docs.appendingPathComponent("games/\(game)/mods.json")
let ocean = root.appendingPathComponent("Ocean", isDirectory: true)
let outside = incoming.appendingPathComponent("Ocean", isDirectory: true)
let file = ocean.appendingPathComponent("romfs/file.txt")
let fixture = Data("retain me".utf8)
let old = docs.appendingPathComponent("mods/metadata/\(game).json")
var count = 0

func check(_ value: Bool, _ label: String) throws {
    if !value { throw ModFolderStore.Problem("FAIL  \(label)") }
    count += 1
    print("PASS  \(label)")
}
func rejects(_ label: String, _ operation: () throws -> Void) throws {
    do { try operation() } catch {
        try check(true, label)
        return
    }
    throw ModFolderStore.Problem("FAIL  \(label)")
}
func mkdir(_ folder: URL) throws {
    try fm.createDirectory(at: folder, withIntermediateDirectories: true)
}

func verifyLoosePatches() throws {
    let root = base.appendingPathComponent("Second/Documents", isDirectory: true)
    let library = ModFolderStore(documents: root, titleID: game)
    let title = root.appendingPathComponent("mods/contents/\(game)", isDirectory: true)
    let exefs = title.appendingPathComponent("exefs", isDirectory: true)
    let patch = exefs.appendingPathComponent("1.0.1.pchtxt")
    let config = root.appendingPathComponent("games/\(game)/mods.json")
    let patchData = Data(repeating: 65, count: 330)
    try mkdir(exefs)
    try patchData.write(to: patch)
    let initial = try library.list()
    let relativeKey = "./mods/contents/\(game)/exefs/1.0.1.pchtxt"
    let privateAlias = URL(fileURLWithPath: "/private/var/mobile/Containers/Old/Documents/" + String(relativeKey.dropFirst(2)))
    let newAlias = URL(fileURLWithPath: "/var/mobile/Containers/New/Documents/" + String(relativeKey.dropFirst(2)))
    try check(ModFolderStore.portablePath(for: privateAlias) == relativeKey &&
              ModFolderStore.portablePath(for: newAlias) == relativeKey, "iOS container aliases give the same portable file key")
    try check(initial.rows.map(\.name) == ["1.0.1.pchtxt"] && initial.rows.first?.enabled == true,
              "Direct exefs/version.pchtxt is an enabled file row, no wrapper required")
    try check(!fm.fileExists(atPath: config.path), "Discovery leaves the manual installation untouched")
    let first = initial.rows[0]
    try rejects("The loose patch cannot move the whole ExeFS folder") { try library.moveOut(first) }
    try library.setEnabled(false, for: first)
    try check(try library.list().rows.first?.enabled == false, "Loose patch switch persists through a refresh")
    let original = incoming.appendingPathComponent("Wide 21'9 Mod", isDirectory: true)
    try mkdir(original.appendingPathComponent("exefs"))
    try patchData.write(to: original.appendingPathComponent("exefs/1.0.1.pchtxt"))
    func importItem(_ item: URL) throws -> String {
        if ["ips", "pchtxt"].contains(item.pathExtension.lowercased()) { return try library.installPatchFile(item) }
        let area = ModFolderStaging()
        defer { withExtendedLifetime(area) {} }
        let choices = try area.copy(item, suggestedName: nil, origin: "Paste", store: library)
        let result = library.installChoices(choices)
        guard !result.failed, let message = result.messages.first else { throw ModFolderStore.Problem("Import failed") }
        return message
    }
    func installZIP(_ item: URL, extract: (URL, URL) throws -> Void) throws {
        let session = ModFolderStaging()
        defer { withExtendedLifetime(session) {} }
        let choices = try session.unpack(item, store: library, extract: extract)
        let result = library.installChoices(choices)
        guard !result.failed else { throw ModFolderStore.Problem(result.messages.joined()) }
    }
    let message = try importItem(original)
    let recovered = try library.list()
    try check(message.contains("Already installed") && recovered.rows.count == 1 && recovered.rows[0].name == "Wide 21'9 Mod" &&
              recovered.rows[0].enabled == false, "Named folder import recovers a matching loose patch name and retains its state")
    try check(!fm.fileExists(atPath: title.appendingPathComponent("Wide 21'9 Mod").path),
              "No second copy activated after a manual install")
    try library.setName("My widescreen mod", for: recovered.rows[0])
    try check(try library.list().rows.first?.name == "My widescreen mod", "Custom display name survives a scan")
    let staging = ModFolderStaging()
    let choices = try staging.copy(original, suggestedName: original.lastPathComponent, origin: "Files", store: library)
    let again = library.installChoices(choices)
    let retained = try library.list()
    try check(!again.failed && again.messages.first?.contains("Already installed") == true && retained.rows.count == 1 &&
              retained.rows[0].name == "My widescreen mod" && retained.rows[0].enabled == false,
              "Checking an existing patch's original folder retains the disabled switch and custom name")
    try rejects("Blank display name rejected") { try library.setName("  ", for: first) }
    let neighbor = incoming.appendingPathComponent("Neighbor.ips")
    try fixture.write(to: neighbor)
    _ = try importItem(neighbor)
    _ = try importItem(neighbor)
    let nearby = try library.list()
    try check(nearby.rows.count == 2 && nearby.rows.first(where: { $0.name == "Neighbor.ips" })?.enabled == true,
              "A second patch imports once and stays enabled independently")
    try check(try Data(contentsOf: patch) == patchData && Data(contentsOf: neighbor) == fixture,
              "Switches and names leave both files byte-for-byte unchanged")
    let collision = incoming.appendingPathComponent("1.0.1.pchtxt")
    try fixture.write(to: collision)
    try rejects("Different content with the same loose filename must not overwrite data") { _ = try importItem(collision) }
    try check(try Data(contentsOf: patch) == patchData, "Colliding file leaves the original intact")
    let originalData = try Data(contentsOf: config)
    let json = try JSONSerialization.jsonObject(with: originalData) as? [String:Any]
    let records = json?["mods"] as? [[String:Any]]
    try check(records?.contains(where: { $0["path"] as? String == relativeKey && $0["enabled"] as? Bool == false &&
                                     $0["name"] as? String == "My widescreen mod" }) == true,
              "Portable setting is present for the exact loose patch")
    if let sink = ProcessInfo.processInfo.environment["MELONX_TEST_EXPORT"] {
        try originalData.write(to: URL(fileURLWithPath: sink).appendingPathComponent("loose.json"))
    }
    let moved = base.appendingPathComponent("Moved/Documents", isDirectory: true)
    try mkdir(moved.deletingLastPathComponent())
    try fm.copyItem(at: root, to: moved)
    let relocated = ModFolderStore(documents: moved, titleID: game)
    try check(try Data(contentsOf: moved.appendingPathComponent("games/\(game)/mods.json")) == originalData,
              "Metadata copied to the moved app container")
    let movedList = try relocated.list()
    if movedList.warning != nil || movedList.rows.first(where: { $0.url.lastPathComponent == "1.0.1.pchtxt" })?.enabled != false {
        print("Fixture status", movedList.warning ?? "readable", movedList.rows.map {
            [ModFolderStore.portablePath(for: $0.url) ?? "missing key", $0.name, String(describing: $0.enabled)]
        })
    }
    try check(movedList.rows.contains { $0.name == "My widescreen mod" && $0.enabled == false },
              "A changed app container path preserves the patch name and disabled state")
    try library.setEnabled(true, for: first)
    try check(try library.list().rows.first(where: { $0.name == "My widescreen mod" })?.enabled == true,
              "Re-enabling with an older row keeps the current display name")
    try mkdir(title.appendingPathComponent("romfs"))
    let rom = try library.list().rows.first { $0.kind == .payload }!
    try library.setEnabled(false, for: rom)
    try check(try library.list().rows.filter { $0.kind == .patch }.allSatisfy { $0.enabled == true },
              "Loose RomFS does not toggle the loose ExeFS patches")
    let zip = incoming.appendingPathComponent("Pack.zip")
    try fixture.write(to: zip)
    try installZIP(zip) { _, staging in
        let payload = staging.appendingPathComponent("Wider Mod/exefs")
        try mkdir(payload)
        try mkdir(staging.appendingPathComponent("__MACOSX"))
        try fixture.write(to: payload.appendingPathComponent("Demo.pchtxt"))
    }
    try check(try library.list().rows.contains { $0.name == "Wider Mod" && $0.kind == .named },
              "ZIP with one named folder preserves its name after extraction")
    try installZIP(zip) { _, staging in try mkdir(staging.appendingPathComponent("romfs")) }
    try check(try library.list().rows.contains { $0.name == "Pack" && $0.enabled == true },
              "ZIP with root payload takes the archive name")
    try rejects("ZIP extraction failure is reported") {
        try installZIP(zip) { _, _ in throw CocoaError(.fileReadCorruptFile) }
    }
    try check(try fm.contentsOfDirectory(atPath: root.path).allSatisfy { !$0.hasPrefix(".mod-") },
              "Temporary ZIP and file imports are cleaned up")
    let nested = incoming.appendingPathComponent("Bundle/Wrapper/Unique/exefs")
    try mkdir(nested)
    try fixture.write(to: nested.appendingPathComponent("Unique.ips"))
    _ = try importItem(incoming.appendingPathComponent("Bundle"))
    try check(try library.list().rows.contains { $0.name == "Unique" && $0.enabled == true },
              "Single wrapper folders resolve to the actual named mod")
    let otherTitle = incoming.appendingPathComponent("Collection/0100abcd1234f000/Wrong/romfs")
    try mkdir(otherTitle)
    try rejects("Wrapper belonging to a different title is rejected") {
        _ = try importItem(incoming.appendingPathComponent("Collection"))
    }
}

func verifyChoices() throws {
    let home = base.appendingPathComponent("Picker/Documents", isDirectory: true)
    let library = ModFolderStore(documents: home, titleID: game)
    try mkdir(home)
    try mkdir(home.appendingPathComponent("mods/contents/\(game)/Existing/romfs"))
    let installed = home.appendingPathComponent("mods/contents/\(game)")
    try rejects("The patch-file action rejects a directory") { _ = try library.installPatchFile(installed) }
    let fake = incoming.appendingPathComponent("fake.ips")
    try mkdir(fake)
    try rejects("The patch-file action rejects a directory with a patch extension") { _ = try library.installPatchFile(fake) }
    let text = incoming.appendingPathComponent("not a patch.txt")
    try fixture.write(to: text)
    try rejects("Unrelated files cannot enter through Add Patch File") { _ = try library.installPatchFile(text) }
    try check(!fm.fileExists(atPath: home.appendingPathComponent("Mod Imports").path), "No import inbox is created")
    let pack = incoming.appendingPathComponent("Pack/contents/\(game)")
    try mkdir(pack.appendingPathComponent("One/exefs"))
    try fixture.write(to: pack.appendingPathComponent("One/exefs/one.ips"))
    try mkdir(pack.appendingPathComponent("Two/romfs"))
    try fixture.write(to: pack.appendingPathComponent("Two/romfs/two.txt"))
    try mkdir(pack.appendingPathComponent("__MACOSX"))
    try mkdir(pack.appendingPathComponent("Extras"))
    let tempURL: URL
    do {
        let session = ModFolderStaging()
        tempURL = session.root
        let offered = try session.copy(incoming.appendingPathComponent("Pack"), suggestedName: nil, origin: "Files", store: library)
        try check(offered.map(\.name) == ["One", "Two"], "A shared title pack expands into separate named candidate folders")
        try check(try library.list().rows.map(\.name) == ["Existing"], "Preview is outside the loader search path")
    }
    try check(!fm.fileExists(atPath: tempURL.path) && fm.fileExists(atPath: pack.path),
              "Cancelling releases only the staged copies")
    let stage = ModFolderStaging()
    let shared = try stage.copy(pack, suggestedName: nil, origin: "Files", store: library)
    var picker = ModFolderStore.Selection(rows: shared)
    try check(picker.checked.isEmpty, "A multi-mod pack starts with no variants selected")
    picker.set(shared[0], selected: true)
    picker.set(shared[0], selected: true)
    try check(picker.checked.map(\.name) == ["One"], "Repeated enable events do not invert the selected mod")
    picker.set(shared[0], selected: false)
    try check(picker.checked.isEmpty, "Clearing one mod leaves nothing to install")
    picker.toggleAll()
    try check(picker.checked.count == 2 && picker.allSelected, "Select All checks every named mod")
    picker.toggleAll()
    try check(picker.selected.isEmpty, "Clear All removes every selection")
    picker.set(shared[1], selected: true)
    try fm.removeItem(at: pack)
    let result = library.installChoices(picker.checked)
    let rows = try library.list().rows
    try check(!result.failed && rows.map(\.name) == ["Existing", "Two"] && rows[1].enabled == true,
              "Add installs just the checked mod even after a provider reclaims the original")
    try check(try Data(contentsOf: rows[1].url.appendingPathComponent("romfs/two.txt")) == fixture,
              "Selected files survive the provider lifetime")
    let partial = library.installChoices([shared[1], shared[0]])
    try check(partial.failed && partial.messages.count == 2 && partial.messages[0].contains("already installed") &&
              partial.messages[1].contains("Installed One") && (try library.list().rows.count) == 3,
              "A collision reports an error without blocking a second valid selection")
    let foreign = incoming.appendingPathComponent("0100abcd1234f000")
    try mkdir(foreign.appendingPathComponent("exefs"))
    try rejects("A foreign title ID cannot be imported as a named folder") {
        _ = try stage.copy(foreign, suggestedName: "Mod", origin: "Files", store: library)
    }
    try rejects("A foreign title ID is rejected in a ZIP as well") {
        _ = try library.offeredFolders(foreign, origin: "ZIP")
    }
    try rejects("An unreadable selection cannot install a partial directory") {
        _ = try stage.copy(pack, suggestedName: "Gone", origin: "Files", store: library)
    }
    let temporary = incoming.appendingPathComponent("temporary-name")
    try mkdir(temporary.appendingPathComponent("romfs"))
    let original = try stage.copy(temporary, suggestedName: "Łąka 21'9", origin: "Paste", store: library)
    try check(original.map(\.name) == ["Łąka 21'9"] && !library.installChoices(original).failed,
              "A temporary item provider keeps a Unicode name and apostrophe")
    let single = incoming.appendingPathComponent("Leaf.zip")
    let bare = try stage.unpack(single, store: library) { _, directory in
        try fixture.write(to: directory.appendingPathComponent("leaf.ips"))
    }
    let leaf = library.installChoices(bare)
    try check(try !leaf.failed && library.list().rows.contains { $0.name == "leaf.ips" && $0.enabled == true },
              "A ZIP with a single loose IPS keeps its filename and receives a switch")
    let fresh = ModFolderStore(documents: base.appendingPathComponent("Fresh/Documents"), titleID: game)
    try check(!fresh.installChoices(bare).failed && (try fresh.list().rows.first?.name) == "leaf.ips",
              "A first patch import can create a missing documents directory")
    let archive = incoming.appendingPathComponent("Theme.zip")
    let expanded = try stage.unpack(archive, store: library) { _, directory in
        try mkdir(directory.appendingPathComponent("Theme A/exefs"))
        try mkdir(directory.appendingPathComponent("Theme B/romfs"))
    }
    let freshPack = ModFolderStore(documents: base.appendingPathComponent("Restored/Documents"), titleID: game)
    try check(!freshPack.installChoices(expanded).failed && (try freshPack.list().rows.count) == 2,
              "A first named import can create a missing documents directory")
    try check(expanded.map(\.name) == ["Theme A", "Theme B"], "A ZIP can supply multiple independent folder choices")
    let plain = try stage.unpack(archive, store: library) { _, directory in
        try mkdir(directory.appendingPathComponent("romfs"))
    }
    try check(plain.map(\.name) == ["Theme"], "A bare ZIP payload takes its original filename")
    try rejects("Only local file URLs may supply folders") {
        _ = try stage.copy(URL(string: "https://example.invalid/mod")!, suggestedName: nil, origin: "Paste", store: library)
    }
}

func verify() throws {
    try mkdir(docs)
    defer { try? fm.removeItem(at: base) }
    let empty = try store.list()
    try check(empty.rows.isEmpty && empty.items == nil && !fm.fileExists(atPath: metadata.path), "Missing folder is a read-only scan")
    try mkdir(root)
    try check(try store.list().items == 0, "Empty folder is distinguishable from a missing folder")
    try mkdir(ocean.appendingPathComponent("romfs"))
    try mkdir(ocean.appendingPathComponent("exefs"))
    try fixture.write(to: file)
    try mkdir(old.deletingLastPathComponent())
    try fixture.write(to: old)
    let one = try store.list()
    try check(one.rows.count == 1 && one.rows[0].name == "Ocean" && one.rows[0].enabled == true, "Files import with uppercase ID, single mod row")
    try check(try store.directory().lastPathComponent == game.uppercased(), "Uses actual spelling of existing title directory")
    let decimalStore = ModFolderStore(documents: docs, titleID: "72246491300028416")
    try check(try decimalStore.list().rows.map(\.name) == ["Ocean"], "Decimal SaveDataOwnerId fallback finds the same hex folder")
    let numericID = "0100000000001000"
    try check(try ModFolderStore(documents: docs, titleID: numericID).directory().lastPathComponent == numericID,
              "Numeric-only 16-digit hex IDs keep leading zeros")
    for badID in ["0000000000000000", "00000000000000001", "18446744073709551616", "0100abcd1234e00Z", "../somewhere"] {
        try rejects("Reject malformed title ID \(badID)") {
            _ = try ModFolderStore(documents: docs, titleID: badID).directory()
        }
    }
    try rejects("Ambiguous ID spellings are rejected before writes") {
        _ = try ModFolderStore.match(game, in: [root, contents.appendingPathComponent(game)])
    }
    try check(try ModFolderStore.match("contents", in: [docs.appendingPathComponent("Contents")])?.lastPathComponent == "Contents",
              "Case-insensitive contents lookup keeps original spelling")
    try check(try store.list().rows.count == 1 && !fm.fileExists(atPath: metadata.path), "Repeat scan does not append rows or write JSON")
    try mkdir(metadata.deletingLastPathComponent())
    let legacy: [String: Any] = ["path": ocean.path, "name": "Legacy", "enabled": false]
    let moved: [String: Any] = ["path": "./mods/contents/\(game.uppercased())/Ocean", "name": "Moved", "enabled": true]
    let duplicate: [String: Any] = ["path": ocean.path, "name": "Later", "enabled": true]
    let olderFirst = try JSONSerialization.data(withJSONObject: ["mods": [legacy, duplicate, moved]])
    try olderFirst.write(to: metadata)
    let olderRows = try store.list().rows
    try check(olderRows.first?.name == "Legacy" && olderRows.first?.enabled == false,
              "First absolute record wins over a duplicate and a later portable alias")
    let movedFirst = try JSONSerialization.data(withJSONObject: ["mods": [moved, legacy, duplicate]])
    try movedFirst.write(to: metadata)
    let movedRows = try store.list().rows
    try check(movedRows.first?.name == "Moved" && movedRows.first?.enabled == true,
              "First portable record wins over later absolute aliases")
    try check(try Data(contentsOf: metadata) == movedFirst, "Indexing records does not rewrite the settings file")
    try Data(#"{"extra":42,"mods":[{"name":"Other","path":"other","enabled":false}]}"#.utf8).write(to: metadata)
    try store.setEnabled(false, for: one.rows[0])
    let switched = try store.list()
    try check(switched.rows.first?.enabled == false, "Disabled state survives rescan")
    try check(try decimalStore.list().rows.first?.enabled == false, "Decimal fallback also reads the native hex settings")
    let data = try Data(contentsOf: metadata)
    let json = try JSONSerialization.jsonObject(with: data) as? [String:Any]
    let saved = json?["mods"] as? [[String:Any]]
    try check(json?["extra"] as? Int == 42 && saved?.first?["path"] as? String == "other", "Unrelated metadata retained")
    try check(saved?.contains(where: { $0["path"] as? String == ocean.path && $0["enabled"] as? Bool == false }) == true, "Native metadata keys and absolute parent path")
    try check(saved?.contains(where: { $0["path"] as? String == "./mods/contents/\(game.uppercased())/Ocean" &&
                             $0["enabled"] as? Bool == false }) == true, "Portable named folder key preserves title ID spelling")
    try check(try Data(contentsOf: old) == fixture, "Original Swift-only settings left untouched")
    if let sink = ProcessInfo.processInfo.environment["MELONX_TEST_EXPORT"] {
        let out = URL(fileURLWithPath: sink, isDirectory: true)
        try fm.createDirectory(at: out, withIntermediateDirectories: false)
        try data.write(to: out.appendingPathComponent("mods.json"))
        try Data(ocean.path.utf8).write(to: out.appendingPathComponent("path.txt"))
    }
    try store.setEnabled(true, for: one.rows[0])
    try check(try store.list().rows[0].enabled == true, "Switch can be re-enabled")
    try rejects("Selecting installed folder leaves it in place") { try store.install(from: ocean, name: "Ocean") }
    try mkdir(outside.appendingPathComponent("romfs"))
    try rejects("External name collision refused") { try store.install(from: outside, name: "Ocean") }
    try rejects("Case-only name collision refused") { try store.install(from: outside, name: "ocean") }
    try check(try Data(contentsOf: file) == fixture, "Existing mod data preserved through all collisions")
    try rejects("Plain file rejected") { try store.install(from: file, name: "Wrong") }
    try rejects("Payload alone rejected") { try store.install(from: outside.appendingPathComponent("romfs"), name: "romfs") }
    try rejects("Missing source reported") { try store.install(from: incoming.appendingPathComponent("missing"), name: "Missing") }
    try rejects("Invalid game ID cannot target the contents root") {
        _ = try ModFolderStore(documents: docs, titleID: "").directory()
    }
    let sky = incoming.appendingPathComponent("Sky")
    try mkdir(sky.appendingPathComponent("exefs"))
    try fixture.write(to: sky.appendingPathComponent("exefs/test"))
    try rejects("An interrupted copy is surfaced to the caller") {
        try store.install(from: sky, name: "Sky") { source, staging in
            try mkdir(staging)
            try Data("partial".utf8).write(to: staging.appendingPathComponent("partial"))
            throw CocoaError(.fileWriteOutOfSpace)
        }
    }
    try check(!fm.fileExists(atPath: root.appendingPathComponent("Sky").path) &&
              (try Data(contentsOf: sky.appendingPathComponent("exefs/test"))) == fixture,
              "Failed copy publishes nothing and keeps the selected source")
    try store.install(from: sky, name: "Sky")
    let two = try store.list()
    try check(two.rows.map(\.name) == ["Ocean","Sky"] && two.rows.allSatisfy { $0.enabled == true }, "New exefs mod installed and displayed once")
    try check(try Data(contentsOf: root.appendingPathComponent("Sky/exefs/test")) == fixture, "Copied payload intact")
    try check(try fm.contentsOfDirectory(atPath: docs.path).allSatisfy { !$0.hasPrefix(".mod-import-") }, "No staging debris")
    try store.moveOut(two.rows[1])
    try check(try store.list().rows.count == 1 && fm.fileExists(atPath: docs.appendingPathComponent("Removed Mods").path), "Removal moves to a recoverable location")
    try mkdir(root.appendingPathComponent("cheats"))
    try mkdir(root.appendingPathComponent("Pack/Inner/romfs"))
    try Data().write(to: root.appendingPathComponent("notes.txt"))
    let other = try store.list()
    try check(other.items == 4 && other.rows.count == 3 && other.rows.filter { $0.enabled == nil }.count == 2, "Special and nested folders have no misleading switch, stray files ignored")
    let broken = Data("{bad".utf8)
    try broken.write(to: metadata)
    let damaged = try store.list()
    try check(damaged.rows.count == 3 && damaged.warning != nil && damaged.rows.allSatisfy { $0.enabled == nil }, "Bad JSON does not hide folders")
    try rejects("Bad JSON cannot be overwritten by a stale switch") { try store.setEnabled(true, for: one.rows[0]) }
    try check(try Data(contentsOf: metadata) == broken, "Bad JSON preserved for recovery")
    let numericFlag = Data(#"{"mods":[{"path":"other","enabled":1}]}"#.utf8)
    try numericFlag.write(to: metadata)
    try check(try store.list().warning != nil, "Numeric flags rejected by the native loader are reported")
    try rejects("Numeric flags cannot be overwritten by a stale switch") { try store.setEnabled(true, for: one.rows[0]) }
    try check(try Data(contentsOf: metadata) == numericFlag, "Invalid numeric flag preserved")
    if !fm.fileExists(atPath: contents.appendingPathComponent(game).path) {
        try mkdir(contents.appendingPathComponent(game))
        try rejects("Two case variants are ambiguous and cannot be silently merged") { _ = try store.directory() }
    } else {
        print("SKIP  Two simultaneous ID spellings require a case-sensitive filesystem")
    }
    try verifyLoosePatches()
    try verifyChoices()
    print("Completed \(count) checks.")
}

do {
    try verify()
} catch {
    print("FAILED", error)
    exit(1)
}
