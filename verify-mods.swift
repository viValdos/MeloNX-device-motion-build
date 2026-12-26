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
    try rejects("Ambiguous ID spellings are rejected before writes") {
        _ = try ModFolderStore.match(game, in: [root, contents.appendingPathComponent(game)])
    }
    try check(try ModFolderStore.match("contents", in: [docs.appendingPathComponent("Contents")])?.lastPathComponent == "Contents",
              "Case-insensitive contents lookup keeps original spelling")
    try check(try store.list().rows.count == 1 && !fm.fileExists(atPath: metadata.path), "Repeat scan does not append rows or write JSON")
    try mkdir(metadata.deletingLastPathComponent())
    try Data(#"{"extra":42,"mods":[{"name":"Other","path":"other","enabled":false}]}"#.utf8).write(to: metadata)
    try store.setEnabled(false, for: one.rows[0])
    let switched = try store.list()
    try check(switched.rows.first?.enabled == false, "Disabled state survives rescan")
    let data = try Data(contentsOf: metadata)
    let json = try JSONSerialization.jsonObject(with: data) as? [String:Any]
    let saved = json?["mods"] as? [[String:Any]]
    try check(json?["extra"] as? Int == 42 && saved?.first?["path"] as? String == "other", "Unrelated metadata retained")
    try check(saved?.contains(where: { $0["path"] as? String == ocean.path && $0["enabled"] as? Bool == false }) == true, "Native metadata keys and absolute parent path")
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
    if !fm.fileExists(atPath: contents.appendingPathComponent(game).path) {
        try mkdir(contents.appendingPathComponent(game))
        try rejects("Two case variants are ambiguous and cannot be silently merged") { _ = try store.directory() }
    } else {
        print("SKIP  Two simultaneous ID spellings require a case-sensitive filesystem")
    }
    print("Completed \(count) checks.")
}

do {
    try verify()
} catch {
    print("FAILED", error)
    exit(1)
}
