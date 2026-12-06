# Handoff: #759 Add a PC console for standalone PC games and ports

## Metadata
- Issue: #759
- Branch: feature/759-pc-console
- PR: none
- Status: planned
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
### Conflicts Resolved: none
### Unresolved Conflicts: none

## 6. Testing Plan
### Test File: TBD
### Test Cases: TBD
### Edge Cases: TBD
### Integration Points: TBD
### Outline: TBD
### Summary: TBD

## 7. Test Design
### Test Scope: TBD
### Test Types: TBD
### Test Cases: TBD
### Affected Existing Tests: TBD
### Implementation Checklist: TBD

## 8. Implementation Steps
### Steps (backend, tools/plans/759-pc-console.md)
- B1 `pc` console def. Files: src/cli/consoles_data.py. Reuses: _IMPORT_CONSOLES shape, seed_console_defs. New: none.
- B2 device PUT skips upsert_console_for_game for pc. Files: src/server/api/games.py. Reuses: existing guard. New: none.
- B3 Tests. Files: src/tests/test_pc_console.py. Reuses: client fixture/AUTH, blob_tree.pack_tree. New: test file - no existing test covers a ROM-less console.
- B4 Docs. Files: CLAUDE.md, src/docs/ARCHITECTURE.md.

### Steps (frontend, tools/plans/759-pc-console-frontend.md)
- F1 isPcConsole helper. Files: console-import/helpers.ts. Reuses: beside usesSharedSaveLayout. New: helper - no ROM-less console check exists.
- F2 filter pc from import wizards. Files: useConsoleImport.ts, LibraryImport.tsx, electron/emulator/library.ts. Reuses: existing lists/alias loop.
- F3 PcGameModal + ImportWizard choice. Files: PcGameModal.tsx (new), ImportWizard.tsx. Reuses: Modal, addGame, setGameDevice, dialog.openFile/openFolder, files.size. New: modal - ConsoleImport is emulator/ROM-scan specific.
- F4 GameConfig pc mode. Files: GameConfig.tsx, useGameEmulator.ts. Reuses: showPicker raw-input branch, pickFile.
- F5 GameDeviceModal hides ROM copy for pc. Files: GameDeviceModal.tsx. Reuses: isPcConsole.
- F6 Tests: manual (no renderer harness). F7 Docs: ARCHITECTURE.md.

## 9. Review
### Findings: TBD
### Blocked: TBD
### Blockers: TBD

## 10. Ship
### Status: pending
### PR: none
### Server Sync: pending
### Doc Sync: pending

## 11. Fix Attempts
### Attempt 1: none
### Attempt 2: none
### Attempt 3: none

## 12. Log
- 2026-12-06 issue: workflow initialized
- 2026-12-06 design: scope=backend+ui, plan_target=both, difficulty=4/10, breaking=no
- 2026-12-06 bplan: 4 steps written, backend_pattern=data-only console def + device PUT guard, no schema
- 2026-12-06 fplan: 7 steps written, visual_pattern=ImportWizard choice card + settings-form modal, GameConfig reuse
