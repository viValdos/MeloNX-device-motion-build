# MeloNX device motion and mod manager test build

This branch builds an unsigned MeloNX 2.7 IPA for personal signing and testing. It applies the original motion patch, then the mod manager, loader, add-on, controller and session fixes. The workflow accepts only the pinned upstream commit and tree.

## Try the mod manager

Open a game's **Mod Manager → + → Add Mod Folder**. Tap the gray circle or the folder name in MeloNX to select it. A blue checkmark shows which folders will be installed. **Add** imports only checked folders. **Cancel** discards temporary copies. Choose the outer folder containing `exefs` or `romfs`.

- In Files, touch and hold one or more mod folders and choose **Copy**. Tap **Paste** in MeloNX on iOS 16 or newer. You can also drag folders into the list.
- For a local inbox, tap **Open Mod Imports in Files**. Copy your folders into `MeloNX/Mod Imports`, then switch back to MeloNX. The list refreshes when the app returns to the foreground. Pull down to refresh again.
- **Browse Files** can add a folder from a provider that supports directory access. If the system picker only opens folders or its Open button does nothing, cancel it and use Paste, the local inbox or **Choose from ZIP**. Only iOS controls what appears in the system picker.
- **Choose from ZIP** lets you select individual mods in a ZIP. Keep the mod folders at the same level inside the pack.

The manager also has two direct file actions.

- **Import ZIP** accepts one mod with a named outer folder or a top-level `romfs` or `exefs`.
- **Add Patch File** copies one or more `.pchtxt` or `.ips` files directly into the game's `exefs` folder. This also works for an existing download without creating a ZIP.

Files copied manually under `MeloNX/mods/contents/<title ID>/` are rescanned on return to the app. A named folder with a direct `romfs` or `exefs` payload gets a folder switch. Individual patch files under a bare `exefs` get separate switches. Use the pencil to label a mod without renaming it on disk. Restart the game after changing switches.

The loader reads `games/<title ID>/mods.json`. This branch adds per-file patch switches and portable paths for app updates. Older builds can ignore the new switches. Old Swift-only `mods/metadata` files are left untouched. Recheck your selections after changing builds.

The native patch reader accepts lowercase build IDs and zero offset shifts. It skips malformed hex rows and checks NSO offsets after accounting for the header. Tests load Swift-generated settings and verify the resulting bytes in a small synthetic buffer.

## Build and verification

Run **Actions → Build MeloNX device motion → Run workflow** on this branch. Automated checks exercise the motion code with simulated sensors, the Swift folder store with temporary files, native loader discovery with Swift-generated settings, ZIP extraction, and update and DLC handling with synthetic inputs. The workflow builds the iOS Release target and verifies the app bundle before packaging. Artifacts expire after seven days.

The session tests exercise launch cancellation, repeated scans, folder access and picker callbacks using test doubles. A temporary iPhone Simulator app runs the actual mod sheet against synthetic folders and a local pasteboard item. The simulator tests cover cancel, multi-selection, selective installation, paste, a switch and renaming. The checks-only workflow option skips packaging when repeating tests.

Back up app data before testing. The build is unsigned. Picker behavior with your signing setup, motion hardware and in-game results need verification on a signed device.
