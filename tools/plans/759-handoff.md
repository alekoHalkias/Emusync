# Handoff: #759 Add a PC console for standalone PC games and ports

## Metadata
- Issue: #759
- Branch: feature/759-pc-console
- PR: #760
- Status: shipped
- Created: 2026-12-06
- Fix attempts: 0

## 1. Issue
### Summary
Add a `pc` pseudo-console so standalone PC games and PC ports (non-emulated, no ROM) can be added, launched and have their saves synced like any other EmuSync game.
### Motivation
Native PC ports / standalone builds (Metal Arms, SMB1R, DBZ Budokai 3 HD, Melee PC under `~/Games/Recomp Library/`) have no ROM, launch an executable (native or Proton), and save to a per-device file/folder. EmuSync requires a ROM and an emulator console. First step toward Recomp Launcher integration.
### Proposed Behavior / Steps to Reproduce
- `pc` console definition (no emulator/cores, not shared-memcard).
- PC game: no ROM; launches from per-device `launch_command` (native or Proton, optional args).
- Per-device `save_path` (file or folder) set manually; synced via existing format 3 blobs; reconcile/push/history/conflicts/manual push-pull unchanged.
- ROM-only features skip PC games (ROM size matching, network drive/play, Refresh locations broken-ROM, Move to console folder, ROM transfer).
- GUI: "Add PC game" flow (exe, Proton toggle, args, save file/folder) and PC console tile with mono icon.
### Affected Area
`src/cli/consoles_data.py`, `src/cli/run.py` (~278 rom_path guard), `src/server/api/` + `src/server/store/` (ROM-less game validation), renderer game settings / GameGrid / `useBrokenRoms.ts` / `scanNewRoms.ts` / add-game flow / `getConsoleIcon`, electron Steam shortcut + launch paths.
### Acceptance Criteria
- [ ] `pc` console defined and shown as a tile with icon
- [ ] PC game addable from GUI (exe, Proton toggle, args, save file/folder)
- [ ] `emusync run <slug>` launches a PC game with no `rom_path`, reconciles and pushes save
- [ ] Folder saves push/pull/restore via format 3
- [ ] Refresh locations, broken-ROM, Move to console folder, network drive, ROM matching ignore PC games
- [ ] Add to Steam works for PC games
- [ ] Tests: run without ROM; API add/configure PC game (happy + main error)

Out of scope (follow-up): Recomp Launcher import, recomp runners + #756 save groups, save file-name mapping.

## 2. Design
### Scope: backend + ui
### Backend Changes:
- `src/cli/consoles_data.py`: add `pc` console (folder_names, no cores/standalones/suggestions, shared_memcard/shared_state false).
- No schema change. PC game stores executable in `game_devices.rom_path`, command in `launch_command` (`%ROM%` token), manual `save_path` (file or folder). `cli/run.py` rom_path gate unchanged (means "executable configured").
- `server/api/games.py:257` device PUT: skip `upsert_console_for_game` for `pc` (avoid `device_extra_folders` growth).
- Folder saves already supported (format 3).
### UI Changes:
- New "Add PC game" modal: name, executable, launch command prefilled (umu/Proton option for `.exe` on Linux), save file/folder; reuses `api.ts` `addGame` + `setGameDevice`.
- `GameConfig.tsx` for `pc`: hide emulator picker, network/ROM sections, Move to console folder; relabel ROM -> Executable.
- Skip `pc` in `scanNewRoms.ts`, network auto-link/upload (`netplay.ts`, `NetworkPlaySetup`), `LocalToNetworkModal` candidates (`useBrokenRoms.refresh`), `GameDeviceModal` ROM copy. Keep broken-path badge/relink.
- `electron/art.ts` `CONSOLE_LOGO`: `pc` icon (or local fallback).
### Plan Target: both
### Sub-issues: none (Recomp Launcher import = separate follow-up)
### Difficulty: 4/10
### Backwards Compatibility: non-breaking; additive console entry, no schema/API/IPC/config removals.

## 3. Frontend Plan
### Design Alignment: fits; third ImportWizard choice card, PcGameModal in settings-form modal style, GameConfig reuses its no-console-key branch.
### Visual Pattern: Modal + input-group/input-row + modal-actions; abbr fallback tile.
### Recommendations: single isPcConsole() helper beside usesSharedSaveLayout.

## 4. Backend Plan
### Design Alignment: fits; console stays data-only in consoles_data.py; PC game reuses game_devices (rom_path = executable) and the existing per-game blob path, which already supports folders.
### Backend Pattern: data-only console def + one guard in device PUT; no schema/API/IPC change.
### Recommendations: identify PC by console key `pc` in a single condition in server/api/games.py.

## 5. Merged Plan
### Conflicts Resolved: no shared files; launch-cwd backend step added (found in fplan); folder_names reduced to ["pc"]; backend steps ordered before UI.
### Unresolved Conflicts: none

## 6. Testing Plan
### Test File: src/tests/test_defs_api.py, src/tests/test_devices.py, src/tests/test_run_reconcile.py (extended)
### Test Cases: pc seeded in console defs; pc device PUT creates no console row (GBA control); _launch_cwd units (exe, umu+.exe, emulator, blank).
### Edge Cases: paths with spaces; offline launch uses cached gd.
### Integration Points: 9 existing _launch_and_wait stubs gain cwd=None; folder save sync already covered (test_memcard_folder_sync.py).
### Outline:
Backend
- 1. `pc` console def in consoles_data.py (folder_names ["pc"], no emulator).
- 2. Device PUT skips console upsert for PC games.
- 3. Launch from the executable's folder (`_launch_cwd`, online + offline), update 9 test stubs.
Frontend
- 4. `isPcConsole()` helper.
- 5. PC hidden from Add console / Import library.
- 6. "Add PC game" choice + PcGameModal (exe, %ROM% / umu-run, save file or folder).
- 7. GameConfig PC mode (Executable, raw launch command, no network/move/states panels).
- 8. GameDeviceModal hides ROM copy for PC.
Tests
- 9. Extend test_defs_api, test_devices, test_run_reconcile; manual renderer script.
- 10. Docs: CLAUDE.md rule line, ARCHITECTURE.md.
### Summary: Adds a ROM-less `pc` console: PC games store their executable as rom_path, launch from its folder, and sync a manually chosen save file or folder through the existing save pipeline, with no schema change.

## 7. Test Design
### Test Scope: TBD
### Test Types: TBD
### Test Cases: TBD
### Affected Existing Tests: TBD
### Implementation Checklist: TBD

## 8. Implementation Steps
### Steps (merged, tools/plans/759-pc-console.md)
1. [done] pc console def - src/cli/consoles_data.py - reuses _IMPORT_CONSOLES/seed_console_defs.
2. [done] device PUT skips console upsert for pc - src/server/api/games.py - reuses existing guard.
3. [done] launch cwd for executables - cli/run_offline.py, cli/run.py - reuses _launch_and_wait; new _launch_cwd (nothing sets cwd today).
4. [done] isPcConsole helper - console-import/helpers.ts - new (no ROM-less check exists).
5. [done] filter pc from import wizards - useConsoleImport.ts, LibraryImport.tsx, electron/emulator/library.ts.
6. [done] PcGameModal + ImportWizard choice - new modal (ConsoleImport is emulator/ROM-scan specific); reuses addGame/setGameDevice/dialogs.
7. [done] GameConfig pc mode - GameConfig.tsx, useGameEmulator.ts - reuses raw-input branch.
8. [done] GameDeviceModal hides ROM copy for pc.
9. [done] Tests - src/tests/test_pc_console.py (new; no ROM-less coverage exists).
10. [done] Docs - CLAUDE.md, ARCHITECTURE.md.

## 9. Review
### Findings:
1. important/correctness GameConfig.tsx:302 - renaming a PC game runs renameGameFiles and renames the executable and save on disk. Fix: skip the rename for isPc.
2. important/correctness PcGameModal.tsx:51 - addGame with rom identity can merge different PC games sharing a generic exe name+size (AppRun). Fix: call addGame(name, "PC") without rom identity.
### Blocked: no (fixed in R1-R2)
### Blockers: findings 1-2

## 10. Ship
### Status: shipped
### PR: #760
### Server Sync: done
### Doc Sync: done

## 11. Fix Attempts
### Attempt 1: test_every_console_def_declares_databases failed (pc has no databases); exempt ROM-less consoles in the test
### Attempt 2: none
### Attempt 3: none

## 12. Log
- 2026-12-06 issue: workflow initialized
- 2026-12-06 design: scope=backend+ui, plan_target=both, difficulty=4/10, breaking=no
- 2026-12-06 bplan: 4 steps written, backend_pattern=data-only console def + device PUT guard, no schema
- 2026-12-06 fplan: 7 steps written, visual_pattern=ImportWizard choice card + settings-form modal, GameConfig reuse
- 2026-12-06 merge: 4 conflicts resolved, 0 unresolved
- 2026-12-06 tplan: test_file=test_defs_api/test_devices/test_run_reconcile (extended), 4 test cases defined
- 2026-12-06 implement: plan approved, implementing
- 2026-12-06 implement: step 1 done (add pc console definition)
- 2026-12-06 implement: step 2 done (skip console upsert for pc games)
- 2026-12-06 implement: step 3 done (launch pc executables from their own folder)
- 2026-12-06 implement: step 4 done (isPcConsole helper)
- 2026-12-06 implement: step 5 done (keep pc out of ROM import wizards)
- 2026-12-06 implement: step 6 done (Add PC game modal and ImportWizard choice)
- 2026-12-06 implement: step 7 done (GameConfig PC mode)
- 2026-12-06 implement: step 8 done (no ROM push/pull for PC games)
- 2026-12-06 implement: step 9 done (tests for pc console, device PUT and launch cwd)
- 2026-12-06 implement: step 10 done (docs for pc console)
- 2026-12-06 implement: all steps done
- 2026-12-06 review: 2 findings, blocked=yes
- 2026-12-06 implement: R1 R2 done (no on-disk rename for PC games; no ROM identity dedup for PC games)
- 2026-12-06 ship: make test failed (1), fix attempt 1 planned
- 2026-12-06 implement: F1.1 done; make test 836 passed
- 2026-12-06 ship: PR #760 opened, mergeable
- 2026-12-06 ship: server sync done
- 2026-12-06 ship: doc sync updated CLAUDE.md (rename/dedup notes); ARCHITECTURE.md updated in step 10; GOTCHAS.md not needed
