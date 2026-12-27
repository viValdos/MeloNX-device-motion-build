#!/usr/bin/env python3
"""Exercise the actual iOS update and DLC list methods on disposable fixtures.
Replace SwiftUI state with a reference type, document URLs with a temporary
directory, and the DLC reader with a deterministic fake. No game files needed.
"""
from pathlib import Path
import subprocess
import tempfile
import sys

src = Path(sys.argv[1]).resolve() / "src/MeloNX/MeloNX"
addon=src/'UI/Main/GamesList/AddonManager'
def srcText(p):
    return p.read_text(encoding="utf-8")
code=r'''
import Foundation
struct GameInfo { let titleId:String }
let fm = FileManager.default
let sandbox=fm.temporaryDirectory.appendingPathComponent("melonx-probe-" + UUID().uuidString,isDirectory:true)
try fm.createDirectory(at: sandbox, withIntermediateDirectories: false)
defer { try? fm.removeItem(at:sandbox) }
var scopes=0
extension URL {
    func startAccessingSecurityScopedResource() -> Bool { scopes += 1; return true }
    func stopAccessingSecurityScopedResource() { scopes -= 1 }
    static var documentsDirectory: URL { sandbox }
}
final class Controller {
    private(set) var reloads = 0
    private(set) var selected: String?
    func loadGames() {
        reloads += 1
        let url = sandbox.appendingPathComponent("games/0100abcd1234e000/updates.json")
        guard let data = try? Data(contentsOf: url),
              let json = try? JSONSerialization.jsonObject(with: data) as? [String:Any] else {
            fatalError("Library refresh happened before updates.json was readable")
        }
        selected = json["selected"] as? String
    }
}
enum Ryujinx {
    static func getDlcNcaList(titleId: String, path: String) -> [DownloadableContentNca] {
        path.contains("Invalid") ? [] : [.init(fullPath:"0000.nca",titleId:1,enabled:true)]
    }
}
''' + srcText(src/'Core/Models/DownloadableContentNca.swift')+'\n'
code+=srcText(addon/'ModFolderStore.swift')+'\n'+srcText(addon/'AddonFileStore.swift')+'\n'
for whichSheet in ['DLC','Update']:
    text=srcText(addon/(whichSheet+'ManagerSheet.swift'))
    if whichSheet == 'Update':
        assert '.onAppear { beginEditing() }' in text and '.onDisappear { refreshLibraryIfNeeded() }' in text
    sheet = text[text.index('struct '+whichSheet+'ManagerSheet'):text.index('    var body:')]
    sheet += text[text.index('    private func loadData'):]
    sheet=sheet.replace('struct '+whichSheet+'ManagerSheet: View','final class '+whichSheet+'ManagerSheet')
    sheet=sheet.replace('@EnvironmentObject var ryujinxController: RyujinxController','let ryujinxController = Controller()')
    sheet=sheet.replace(r'@Environment(\.dismiss) var dismiss','')
    code+=sheet.replace('@State private ','').replace('private func','func').replace('private var jsonURL','var jsonURL')+'\n'
code+=r'''
let title="0100abcd1234e000"
let game=GameInfo(titleId:title)
func fixture(_ path:String, _ payload:String="keep") throws -> URL {
    let url=sandbox.appendingPathComponent(path)
    try fm.createDirectory(at: url.deletingLastPathComponent(),withIntermediateDirectories:true)
    try Data(payload.utf8).write(to:url)
    return url
}
func contents(_ url:URL) -> String {
    (try? String(contentsOf:url,encoding:.utf8)) ?? "(missing)"
}
var count=0
func check(_ ok: Bool,_ msg: String) {
    if !ok {print("FAIL \(msg)"); exit(1)}
    count += 1
    print("PASS  \(msg)")
}
let u=UpdateManagerSheet()
let d=DLCManagerSheet()
u.game=game
d.game=game
u.beginEditing()
d.loadData()
let upd=try fixture("updates/\(title)/Example.bin")
let dlc=try fixture("dlc/\(title)/Example.bin")
u.handleFileImport(result:.success([upd]))
d.handleFileImport(result:.success([dlc]))
'''
code+=r'''
check(contents(upd)=="keep" && u.updates.count==1, "Update indexes an unlisted in-place file without deleting it")
check(contents(dlc)=="keep" && d.dlcs.count==1, "DLC indexes an unlisted in-place file without deleting it")
let source=try fixture("Downloads/Same.bin","one")
let source2=try fixture("Downloads2/Same.bin","two")
u.handleFileImport(result:.success([source,source2]))
d.handleFileImport(result:.success([source,source2]))
check(u.updates.count==2 && contents(u.updates[1].url)=="one" && u.issue != nil, "Update batch rejects a duplicate and retains the first file")
check(d.dlcs.count==2 && contents(d.dlcs[1].url)=="one" && d.issue != nil, "DLC batch rejects a duplicate and retains the first file")
let oldU=try fixture("updates/\(title)/Prior.bin","existing update")
let oldD=try fixture("dlc/\(title)/Prior.bin","existing dlc")
let prior=try fixture("Downloads/Prior.bin","new")
let invalid=try fixture("Downloads/Invalid.bin","invalid")
let extra=try fixture("Downloads/Extra.bin","more")
u.handleFileImport(result:.success([prior,extra]))
d.handleFileImport(result:.success([prior,invalid,extra]))
check(contents(oldU)=="existing update" && u.updates.count==3 && contents(u.updates[2].url)=="more","Update collision keeps prior data and processes next item")
check(contents(oldD)=="existing dlc" && d.dlcs.count==3 && contents(d.dlcs[2].url)=="more","DLC errors keep prior data and process next item")
check(!fm.fileExists(atPath:sandbox.appendingPathComponent("dlc/\(title)/Invalid.bin").path) && contents(invalid)=="invalid","Invalid DLC staging is discarded without touching the original")
check(contents(source)=="one" && contents(source2)=="two", "Both selected files preserved")
let library=u.ryujinxController
check(library.reloads==1 && library.selected==u.updates[0].relativePath,"Only the initial auto-selected update changes library metadata")
u.refreshLibraryIfNeeded()
u.beginEditing()
u.refreshLibraryIfNeeded()
check(library.reloads==1,"Opening and closing the manager without changes avoids a scan")
let second=u.updates[1]
u.toggleSelection(second)
u.toggleSelection(second)
check(u.updates.allSatisfy{ !$0.isSelected },"Repeated taps use current state, even before a row re-renders")
u.toggleSelection(u.updates[0])
u.refreshLibraryIfNeeded()
check(library.reloads==1,"Returning to the original choice avoids a scan")
u.beginEditing()
u.toggleSelection(second)
check(u.updates[0].isSelected,"A stale event from an earlier list cannot deselect the current version")
u.toggleSelection(u.updates[2])
u.toggleSelection(u.updates[1])
check(library.reloads==1,"Switching updates does not rescan the library on each tap")
u.refreshLibraryIfNeeded()
u.refreshLibraryIfNeeded()
check(library.reloads==2 && library.selected==u.updates[1].relativePath,"Dismissal refreshes once and reads the final saved choice")
u.beginEditing()
u.toggleSelection(u.updates[1])
u.refreshLibraryIfNeeded()
check(library.reloads==3 && library.selected=="","Disabling the last update restores base metadata")
u.beginEditing()
u.toggleSelection(u.updates[1])
u.refreshLibraryIfNeeded()
check(library.reloads==4 && library.selected==u.updates[1].relativePath,"Selecting an update from the base version refreshes on dismissal")
d.toggleDLC(d.dlcs[1])
u.loadData()
d.loadData()
check(u.updates.filter(\.isSelected).map(\.filename)==["Same.bin"],"Update selection persists and is exclusive")
check(d.dlcs.filter(\.isEnabled).map(\.filename)==["Example.bin","Same.bin"],"DLC choices persist independently")
u.removeUpdates(at: IndexSet([0,2]))
d.removeDLCs(at: IndexSet([0,2]))
check(u.updates.count==1 && contents(u.updates[0].url)=="one", "Update batch removes the requested indexes in descending order")
check(library.reloads==4,"Removing inactive updates avoids an unnecessary scan")
check(d.dlcs.count==1 && contents(d.dlcs[0].url)=="one", "DLC batch removes the requested indexes in descending order")
do {
    try u.storage!.remove(source)
    check(false,"Unexpected removal outside updates")
} catch { check(contents(source)=="one","Ineligible removal cannot affect an external file") }
let folder=sandbox.appendingPathComponent("dlc/\(title)/Folder")
try fm.createDirectory(at:folder,withIntermediateDirectories:true)
do {
    try d.storage!.remove(folder)
    check(false,"Folder deletion should fail")
} catch { check(fm.fileExists(atPath:folder.path),"Only regular files can be removed") }
let uj=u.jsonURL!
let dj=d.jsonURL!
u.beginEditing()
let beforeFailure=try Data(contentsOf:uj)
try fm.removeItem(at:uj)
try fm.createDirectory(at:uj,withIntermediateDirectories:false)
u.toggleSelection(u.updates[0])
u.refreshLibraryIfNeeded()
check(u.issue != nil && library.reloads==4,"A failed save cannot publish an unsaved version to the library")
try fm.removeItem(at:uj)
try beforeFailure.write(to:uj)
u.beginEditing()
u.removeUpdates(at: IndexSet(integer:0))
u.refreshLibraryIfNeeded()
check(library.reloads==5 && library.selected=="","Removing the active update refreshes once")
try Data("bad".utf8).write(to:uj)
try Data("bad".utf8).write(to:dj)
u.loadData()
d.loadData()
u.handleFileImport(result:.success([source]))
d.handleFileImport(result:.success([source]))
check(u.storage==nil && u.issue != nil && contents(uj)=="bad","Damaged update index is preserved through opening and importing")
u.refreshLibraryIfNeeded()
check(library.reloads==5,"A corrupt update index cannot trigger a new scan")
check(d.storage==nil && d.issue != nil && contents(dj)=="bad","Damaged DLC index is preserved through opening and importing")
let left = try fm.contentsOfDirectory(atPath:folder.deletingLastPathComponent().path).filter{$0.hasPrefix(".import-")}
check(left.isEmpty,"No DLC staging folders left behind")

check(scopes==0,"Scope acquire/release balanced")
print("Completed \(count) add-on checks.")
'''

# Use distinct names even on hosts that already implement security-scoped URLs.
code = code.replace("documentsDirectory", "fixtureDocuments")
code = code.replace("startAccessingSecurityScopedResource", "startFixtureScope")
code = code.replace("stopAccessingSecurityScopedResource", "stopFixtureScope")
if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="melonx-addons-") as directory:
        main = Path(directory) / "main.swift"
        binary = Path(directory) / "test-addons"
        main.write_text(code, encoding="utf-8")
        subprocess.run(["xcrun", "swiftc", "-swift-version", "5", "-default-isolation", "MainActor",
                        str(main), "-o", str(binary)], check=True)
        subprocess.run([str(binary)], check=True)
