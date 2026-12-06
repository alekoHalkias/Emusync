# Plan: #759 Add a PC console for standalone PC games and ports (frontend)

Issue: #759
Branch: feature/759-pc-console
PR: none
Status: planned
Fix attempts: 0

## Goal
Add, configure and launch PC games from the GUI, with ROM-only UI hidden for them.

## Design Alignment
- **Visual Pattern**: The "Add PC game" choice is a third card in `ImportWizard`'s choice list (same `btn btn-ghost` block). `PcGameModal` follows the settings-form modal pattern (`Modal`, `<h3>`, `input-group` + `input-row` with browse `btn-icon`, `modal-actions` Cancel/Add). GameConfig reuses its own fields with PC-specific labels. The console tile uses the existing abbr fallback ("PC"), so no artwork is needed.
- **Recommendations**: A one-line `isPcConsole()` next to `usesSharedSaveLayout` in `console-import/helpers.ts` is the only place that knows the key.

## Steps
- [ ] 1. `isPcConsole(consoleKeyOrAbbr)` helper (case-insensitive `"pc"`).
  - Files: src/gui/renderer/src/components/console-import/helpers.ts
  - Reuses: sits beside `usesSharedSaveLayout`
  - New: helper - no console-kind lookup exists for a ROM-less console
- [ ] 2. Keep `pc` out of the ROM import wizards: filter it from the console options in `useConsoleImport.ts` and `LibraryImport.tsx`, and skip `def.key === "pc"` when building `aliasToKey` in `electron/emulator/library.ts`, so a "pc" library folder is not matched.
  - Files: console-import/useConsoleImport.ts, LibraryImport.tsx, src/gui/electron/emulator/library.ts
  - Reuses: existing `emulator.consoles()` results, existing alias loop
  - New: none
- [ ] 3. `PcGameModal`: name (prefilled from the executable's folder name), executable (`dialog.openFile`), launch command (default `%ROM%`; a "Run with Proton (umu-run)" checkbox, shown on Linux for `.exe`, switches it to `umu-run %ROM%`; editable text field for arguments), save location with both "file" and "folder" browse buttons (`dialog.openFile` / `dialog.openFolder`). Add = `addGame(name, "PC", { filename, size })` (size via `files.size`), then `setGameDevice(slug, { rom_path, launch_command, save_path, rom_size })`, then `onImported`. Validation: name, executable and save path are required; errors use the existing `error-msg` style.
  - Files: src/gui/renderer/src/components/PcGameModal.tsx (new), ImportWizard.tsx (third choice card + `mode === "pc"`)
  - Reuses: `Modal`, `api.ts` `addGame`/`setGameDevice`, `window.emusync.dialog.openFile/openFolder`, `files.size`, `FolderIcon`/`CloseIcon`
  - New: PcGameModal - ConsoleImport is built around emulator detection and ROM scanning; none of it applies
- [ ] 4. GameConfig for PC games (`isPcConsole(gameConsole)`): no EmulatorPicker (show the raw launch command input, placeholder `%ROM%`); label "Executable" instead of "ROM file" (browse title "Select executable"); hide `MoveLocalRomPanel`, `NetworkRomPanel` and the States folder field; the save field gets a second browse button for a folder; "Save file location" becomes "Save location".
  - Files: src/gui/renderer/src/components/GameConfig.tsx, game-config/useGameEmulator.ts (no detection for pc: blank `consoleKey`)
  - Reuses: existing `showPicker` branch (already renders the raw input when no console key), `pickFile`
  - New: none
- [ ] 5. `GameDeviceModal`: hide the "copy ROM from another device" path for PC games (an executable without its install folder is useless); the user adds the game per device through the modal from step 3 instead.
  - Files: src/gui/renderer/src/components/game-list/GameDeviceModal.tsx
  - Reuses: `isPcConsole`
  - New: none
- [ ] 6. Tests: renderer logic has no unit harness; covered by backend tests plus a manual run (add a PC game, launch, push/pull a folder save, Add to Steam). Note in PR.
- [ ] 7. Docs: ARCHITECTURE.md components list (`PcGameModal`, ImportWizard third mode).

## Checklist
Schema bump: no. New IPC channel (+ emusync.d.ts): no. New CLI subcommand: no. Config/data file change: no.

## Not in this plan
- Console artwork for `pc` (abbr fallback is enough).
- Refresh locations / scanNewRoms / network auto-link need no change: the device PUT skips the console upsert, so a PC game has no console row (`c` is undefined, scanNewRoms returns `nofolders`), and it never has `rom_rel_path`.

## Log
- 2026-12-06 fplan: plan written
