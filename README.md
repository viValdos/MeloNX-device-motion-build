# MeloNX device motion and mod manager test build

This branch builds an unsigned iOS Release IPA from the pinned MeloNX 2.7 source. It adds device motion, updates the mod manager and native patch loader, and includes fixes for controller selection, add-ons, settings and game sessions.

## Add a mod

Open the game's **Mod Manager**. The **+** menu has two file actions. Paste is on the manager screen under **Add a mod**.

- **Import ZIP** installs a single mod directly. The ZIP can contain a named mod or a top-level `romfs` or `exefs`. For a pack, select the mods you want by name and tap **Add**. Leave conflicting variants off.
- **Add Patch File (.pchtxt or .ips)** imports one or more patch files into the game's `exefs` directory.
- **Copied a folder in Files?** In Files, copy the named mod containing `romfs` or `exefs`. Return to MeloNX and tap **Paste**. A single mod installs immediately. Paste requires iOS 16 or newer.

**Show in Files** opens the installed location. You can also copy mods manually to `MeloNX/mods/contents/<title ID>/`. The manager refreshes when the app returns to the foreground. Each named mod gets a switch. Loose patch files under a bare `exefs` get individual switches. The pencil changes a display name while keeping the files in place. Restart the game after changing switches.

The native loader reads `games/<title ID>/mods.json`. This branch adds portable paths and per-file switches. Older versions can ignore these switches. Existing Swift-only `mods/metadata` files are left untouched. Recheck your selections after changing builds.

## Other fixes

- Controller selection respects the eight player slots and preserves manual choices during refreshes, including a keyboard-only selection. Device motion is shared and the routing tests cover controllers with and without motion.
- Patch parsing accepts lowercase build IDs and zero offset shifts. The reader skips malformed hex and checks offsets against the program after accounting for the header.
- Update and DLC imports handle collisions and damaged indexes. Game launch cancellation and file access follow the active session.
- The settings manager handles scalar Codable preferences that cannot be stored as property lists. Tests exercise archived values, JSON, property lists and per-game resets.

## Build and verification

Run **Actions → Build MeloNX device motion → Run workflow** on this branch. The workflow verifies the upstream commit and tree, runs Swift and native tests using temporary data, then builds and checks the unsigned IPA. A separate iPhone Simulator job exercises the real manager sheet with a synthetic local pasteboard item and loose patch. Choose **checks_only** to repeat the checks without packaging. Artifacts expire after seven days.

Back up your app data before testing. The simulator host uses a test ZIP adapter. A separate native test exercises ZIP extraction. Physical sensors, external file providers, signing and gameplay still need device testing.
