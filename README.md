# MeloNX device motion and mod manager test build

This branch builds an unsigned MeloNX 2.7 IPA for personal signing and testing. It applies the original motion patch, then the mod manager, loader, add-on, controller and session fixes. The workflow accepts only the pinned upstream commit and tree.

## Try the mod manager

Open a game's **Mod Manager** and choose **+**. Use **Add Mod Folder** for the folder containing `exefs` or `romfs`. On iOS you may need to enter that folder and press **Open**. If the picker closes without providing the folder, the manager reports the outcome and offers two file-copy routes.

- **Import ZIP** accepts one mod with a named outer folder or a top-level `romfs` or `exefs`.
- **Add Patch File** copies one or more `.pchtxt` or `.ips` files directly into the game's `exefs` folder. This also works for an existing download without creating a ZIP.
- **Paste** on iOS 16 or newer accepts a copied folder when the Files provider offers a folder representation.

Files copied manually under `MeloNX/mods/contents/<title ID>/` are rescanned on return to the app. A named folder with a direct `romfs` or `exefs` payload gets a folder switch. Individual patch files under a bare `exefs` get separate switches. Use the pencil to label a mod without renaming it on disk. Restart the game after changing switches.

The loader reads `games/<title ID>/mods.json`. This branch adds per-file patch switches and portable paths for app updates. Older builds can ignore the new switches. Old Swift-only `mods/metadata` files are left untouched. Recheck your selections after changing builds.

## Build and verification

Run **Actions → Build MeloNX device motion → Run workflow** on this branch. Automated checks exercise the motion code with simulated sensors, the Swift folder store with temporary files, native loader discovery with Swift-generated settings, ZIP extraction, and update and DLC handling with synthetic inputs. The workflow builds the iOS Release target and verifies the app bundle before packaging. Artifacts expire after seven days.

The session tests exercise launch cancellation, repeated scans, folder access and picker callbacks using test doubles. After packaging, a temporary iPhone Simulator app runs the actual mod sheet against synthetic folders when the runner has an iPhone runtime. The simulator app only sets the picker's starting folder. Its separate test log identifies unavailable Files providers and skipped checks.

Back up app data before testing. The build is unsigned. Picker behavior with your signing setup, motion hardware and in-game results need verification on a signed device.
