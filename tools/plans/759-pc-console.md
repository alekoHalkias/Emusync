# Plan: #759 Add a PC console for standalone PC games and ports

Issue: #759
Branch: feature/759-pc-console
PR: none
Status: planned
Fix attempts: 0

## Goal
PC games (no ROM, executable + per-device save file/folder) can be added, launched via `emusync run` and synced, with no schema change.

## Design Alignment
- **Backend Pattern**: Console definitions stay data-only in `cli/consoles_data.py`, seeded into `console_defs` by `seed_console_defs`. A PC game reuses `game_devices` as-is: `rom_path` = executable, `launch_command` = command (`%ROM%` token), `save_path` = file or folder. Saves use the existing per-game blob path (`SyncClient._push_slot`/`_pull_slot`, `memcard_bytes`/`_write_memcard` already handle folders, format 3). `cli/run.py`'s `rom_path` gate is unchanged and means "executable configured".
- **Recommendations**: Identify PC games by console key `pc` through one helper (`server/api/games.py`); no hardcoded set elsewhere on the backend.

## Steps
- [ ] 1. Add the `pc` console definition: label "PC", abbr "PC", `system_keys: []`, `rom_extensions: []`, `databases: []`, `folder_names: ["pc", "pc games", "windows"]`, `standalones: []`, `suggestions: []`, no shared flags. It seeds into `console_defs` and appears in `emulator:consoles`.
  - Files: src/cli/consoles_data.py
  - Reuses: existing `_IMPORT_CONSOLES` entry shape and `_prepare_console_seed_data` / `Store.seed_console_defs`
  - New: none
- [ ] 2. `PUT /games/{slug}/device` skips `upsert_console_for_game` when the game's console is `pc`, so each PC game's install folder does not become a console row or `device_extra_folders` entry. `game_added` event/activity still logged.
  - Files: src/server/api/games.py
  - Reuses: existing handler; one `game.console.lower() != "pc"` condition on the existing `if game.console and (...)` guard
  - New: none
- [ ] 3. Tests (new `src/tests/test_pc_console.py`, real SQLite, `client` fixture + `AUTH` like test_integration.py):
  - `pc` is present in `GET /console-defs` (or `store.get_console_defs()`) with `shared_memcard` false.
  - Happy: `POST /games` console `pc`, `PUT /games/{slug}/device` with exe `rom_path`, `launch_command`, folder `save_path` returns ok, and no `consoles` row is created for `pc` on that device.
  - Folder save round trip: push a packed folder (`blob_tree.pack_tree`) to `/games/{slug}/save`, pull it back, hash matches the manifest hash.
  - Main error: `PUT /games/{slug}/device` for an unknown slug returns 404.
- [ ] 4. Docs: CLAUDE.md Rules (Saves/sync): one line "PC console (#759): `pc` key, no ROM; `rom_path` = executable, `save_path` manual file/folder; device PUT skips console upsert." ARCHITECTURE.md console list mention.

## Checklist
Schema bump: no. New IPC channel (+ emusync.d.ts): no (backend). New CLI subcommand: no. Config/data file change: no.

## Not in this plan
- GUI (fplan): Add PC game modal, GameConfig hiding, skipping pc in ROM features, console icon.
- Excluding `pc` from the CLI `console import` menu: empty `rom_extensions` means the scan finds nothing; revisit if it confuses.
- Recomp Launcher import (follow-up issue).

## Log
- 2026-12-06 bplan: plan written
