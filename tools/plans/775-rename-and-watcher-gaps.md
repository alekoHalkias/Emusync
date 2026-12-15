# Plan: #775 Fix rename overwrites, flat saves, shared card uploads and dead event streams

Issue: #775
Branch: feature/775-rename-and-watcher-gaps
PR: none
Status: shipped
Fix attempts: 0
Difficulty: 3 (automatically approved, REWORK.md). Initial estimate 3.

## Goal
A rename never replaces or misplaces a file, shared cards are never uploaded per game, and the daemon notices a dead connection.

## Design Alignment
- **Pattern**: fixes stay in the shared functions, so every caller is covered. No schema, IPC, API or config change.
- **Recommendations**: none

## Steps
- [x] 1. Rename refuses before touching anything when the ROM, its second copy, the save or a state would replace a different existing file. Files found by the legacy search are moved only into a free place. A case-only rename on a case-insensitive disk is still allowed.
  - Files: src/gui/electron/renameGameFiles.ts
  - Reuses: the existing `ok: false` result. Game settings shows it as an error; import keeps the original names
  - New: one helper that compares file identity; nothing existing does
- [x] 2. A save directly in the saves root is renamed in place. The emulator was reading that folder, so it keeps finding the save.
  - Files: src/gui/electron/renameGameFiles.ts
- [x] 3. The watcher skips saves of shared card consoles and states of shared state consoles.
  - Files: src/cli/watch.py
  - Reuses: cli/run_ps2.py:_SHARED_MEMCARD_CONSOLES, _SHARED_STATE_CONSOLES
- [x] 4. `stream_events` gets a read timeout of three missed keepalives (90 s), so a silent connection raises and the daemon reconnects.
  - Files: src/server/sync_client.py
  - Reuses: the server's 30 s keepalive and the daemon's reconnect loop
- [x] 5. Tests: renameGameFiles.test.ts, test_save_watcher.py, test_daemon_reconnect.py. Real files, server and SQLite.
- [x] 6. Docs: CLAUDE.md and GOTCHAS.md.

## Checklist
Schema bump: no. New IPC channel: no. New CLI subcommand: no. Config/data file change: no.

## Not in this plan
- A save in a core folder (`saves/mGBA/Old.srm`) still moves to `saves/New/`, as today. The right place depends on RetroArch's sort settings, which belongs to the scanner rewrite (A3).
- Automatic upload of shared cards by the watcher: it never worked for them, and A6 covers it.

## Log
- 2026-12-15 plan written
- 2026-12-15 all steps done; each regression test fails without its fix
