# Merged Plan: #759 Add a PC console for standalone PC games and ports

Source plans: tools/plans/759-pc-console.md (bplan, commit 4cb203cf), tools/plans/759-pc-console-frontend.md (fplan, commit 10844f68)
Branch: feature/759-pc-console
PR: none
Status: implemented
Fix attempts: 0

## Goal
PC games (no ROM; executable + per-device save file or folder) can be added from the GUI, launched via `emusync run` from their own folder, and synced, with ROM-only UI hidden and no schema change.

## Steps
- [x] 1. `pc` console definition: label "PC", abbr "PC", `system_keys: []`, `rom_extensions: []`, `databases: []`, `folder_names: ["pc"]`, `standalones: []`, `suggestions: []`, no shared flags.
  - Files: src/cli/consoles_data.py
  - Reuses: `_IMPORT_CONSOLES` entry shape, `_prepare_console_seed_data`, `Store.seed_console_defs`
  - New: none
- [x] 2. `PUT /games/{slug}/device` skips `upsert_console_for_game` when `game.console.lower() == "pc"` (no console row, no `device_extra_folders` growth). The event and activity log stay.
  - Files: src/server/api/games.py
  - Reuses: existing `if game.console and (...)` guard
  - New: none
- [x] 3. Launch working directory: `_launch_and_wait(command, game_pid_file, cwd=None)` passes `cwd` to `Popen`. Both call sites (run.py online, run_offline.py offline) pass `_launch_cwd(gd.rom_path, launch_argv)`, which returns `dirname(rom_path)` when `argv[0]` is the ROM path or the ROM path ends in `.exe` (Proton/umu), else None. Console-agnostic, so it works offline from the cached config. Emulator launches are unchanged (an emulator's argv[0] is never the ROM, and ROMs never end in `.exe`).
  - Files: src/cli/run_offline.py, src/cli/run.py
  - Reuses: existing `_launch_and_wait`, cached `gd`
  - New: `_launch_cwd` (3 lines) - nothing sets a launch cwd today
  - Affected tests: the 9 `_launch_and_wait` stubs in src/tests/test_run_reconcile.py and src/tests/test_switch_profile.py (`lambda argv, pid_file: 0`, `_fake_launch`) gain a `cwd=None` parameter in the same step, or they fail with TypeError.
- [x] 4. Renderer helper `isPcConsole(consoleKeyOrAbbr)` (case-insensitive `"pc"`).
  - Files: src/gui/renderer/src/components/console-import/helpers.ts
  - Reuses: sits beside `usesSharedSaveLayout`
  - New: helper - no ROM-less console check exists
- [x] 5. Keep `pc` out of the ROM import wizards: filter it from the console options in `useConsoleImport.ts` and `LibraryImport.tsx`; skip `def.key === "pc"` in `electron/emulator/library.ts`'s `aliasToKey` loop.
  - Files: src/gui/renderer/src/components/console-import/useConsoleImport.ts, src/gui/renderer/src/components/LibraryImport.tsx, src/gui/electron/emulator/library.ts
  - Reuses: existing lists, alias loop
  - New: none
- [x] 6. `PcGameModal` + ImportWizard third choice "Add PC game". Fields: name (prefilled from the executable's folder name), executable (`dialog.openFile`), launch command (default `%ROM%`; on Linux with a `.exe`, a "Run with Proton (umu-run)" checkbox switches it to `umu-run %ROM%`; the text stays editable for arguments), save location with file and folder browse buttons. Add = `addGame(name, "PC", { filename, size })` (size from `files.size`), then `setGameDevice(slug, { rom_path, launch_command, save_path, rom_size })`, then `onImported`. Name, executable and save path are required.
  - Files: src/gui/renderer/src/components/PcGameModal.tsx (new), src/gui/renderer/src/components/ImportWizard.tsx
  - Reuses: `Modal`, `api.ts` `addGame`/`setGameDevice`, `dialog.openFile/openFolder`, `files.size`, icons
  - New: PcGameModal - ConsoleImport is built around emulator detection and ROM scanning
- [x] 7. GameConfig PC mode (`isPcConsole(gameConsole)`): no EmulatorPicker (blank `consoleKey` in `useGameEmulator` for pc, so the existing raw launch-command branch renders; placeholder `%ROM%`); "Executable" label and browse title; hide `MoveLocalRomPanel`, `NetworkRomPanel` and States folder; "Save location" with an extra folder-browse button.
  - Files: src/gui/renderer/src/components/GameConfig.tsx, src/gui/renderer/src/components/game-config/useGameEmulator.ts
  - Reuses: `showPicker` raw-input branch, `pickFile`
  - New: none
- [x] 8. `GameDeviceModal`: hide the copy-ROM-from-another-device path for PC games.
  - Files: src/gui/renderer/src/components/game-list/GameDeviceModal.tsx
  - Reuses: `isPcConsole`
  - New: none
- [x] 9. Tests (extend existing files, real SQLite, no mocks):
  - src/tests/test_defs_api.py (`seeded_client`): `pc` is in the seeded console defs with `shared_memcard` false, and `pc` in `/console-folder-names`.
  - src/tests/test_devices.py (after the #539/#629 console-row tests): `POST /games` console `PC` + `PUT /games/{slug}/device` with exe `rom_path`, `%ROM%` command and folder `save_path` returns ok; `GET /devices/{id}/consoles` has no PC row. Control: the same PUT for a `GBA` game still creates its row (existing behavior, one assert).
  - src/tests/test_run_reconcile.py: `_launch_cwd` units (exe as argv[0] gives its folder; `umu-run` + `.exe` gives its folder; `retroarch -L core.so rom.gba` gives None; blank rom_path gives None).
  - Renderer: manual script in the Testing section, noted in the PR.
- [x] 10. Docs: CLAUDE.md Rules line for the PC console (#759: `pc` key, `rom_path` = executable, manual save file/folder, device PUT skips console upsert, launch cwd rule); ARCHITECTURE.md: console list, `PcGameModal`, ImportWizard third mode.

## Testing
- **Test File**: src/tests/test_defs_api.py, src/tests/test_devices.py, src/tests/test_run_reconcile.py (extended; no new test file)
- **Test Cases**:
  - pc seeded: console def present, not shared_memcard, folder name `pc`.
  - pc device PUT: ok, no console row created; GBA control still creates one.
  - `_launch_cwd`: native exe, umu-run + .exe, emulator command, blank rom_path.
- **Edge Cases**:
  - Paths with spaces (`~/Games/Recomp Library/...`): `%ROM%` resolution already quotes (#702); `_launch_cwd` gets the unquoted `gd.rom_path`, so the test uses a folder name with a space.
  - Offline launch: `_launch_cwd` uses the cached `gd`, no console lookup.
- **Integration Points**:
  - Existing `_launch_and_wait` stubs (9) updated for the new `cwd` parameter.
  - Folder save sync reuses the per-game save path already covered by test_memcard_folder_sync.py; no new round-trip test.
- **Manual script (renderer)**: dev server + GUI; Add games > Add PC game with a temp folder holding a script executable and a save folder; check the PC tile (abbr fallback); Play launches it from its folder; GameConfig shows Executable and Save location with no emulator picker, network panels or states; push/pull the save folder; Add to Steam; Add console / Import library do not list PC.

## Review fixes
- [x] R1. GameConfig: skip the #289 on-disk rename for PC games (`nameChanged && finalRom && !isPc`).
  - Files: src/gui/renderer/src/components/GameConfig.tsx
- [x] R2. PcGameModal: `addGame(name.trim(), "PC")` without rom identity, so generic executable names never merge games; keep `rom_size` on the device PUT.
  - Files: src/gui/renderer/src/components/PcGameModal.tsx

## Fix attempt 1
Failure: src/tests/test_core_detection.py::test_every_console_def_declares_databases - "pc has no databases"
Cause: the test requires libretro databases for info-file matching, which only applies to emulated consoles; `pc` has no ROMs (no rom_extensions, no system_keys).
- [x] F1.1 Exempt ROM-less consoles (no `rom_extensions` and no `system_keys`) in that test, with a comment citing #759.
  - Files: src/tests/test_core_detection.py

## Checklist
Schema bump: no. New IPC channel (+ emusync.d.ts): no. New CLI subcommand: no. Config/data file change: no.

## Conflicts resolved
- No file is touched by both plans.
- Launch cwd (step 3) was found during fplan research; added as a backend step ahead of the UI.
- `folder_names` cut from `["pc", "pc games", "windows"]` to `["pc"]`: the library matcher skips `pc` (step 5), so extra aliases do nothing.
- Ordering: backend (1-3) before renderer (4-8); the helper (4) comes before its users.

## Unresolved conflicts
- none

## Not in this plan
- Console artwork for `pc` (the abbr fallback tile is used).
- Refresh locations / scanNewRoms / network auto-link: unaffected, because a PC game has no console row and no `rom_rel_path`.
- Excluding `pc` from the CLI `console import` menu (its empty `rom_extensions` scan finds nothing).
- Recomp Launcher import (follow-up issue).

## Log
- 2026-12-06 merge: reconciled bplan + fplan
Step 9: control case reuses test_devices.py:_seed_console (SNES) instead of a new GBA game.
