# Plan: P1 bug fixes: #761, #766, #765, #767

Issue: #761 (lead), #766, #765, #767
Base: rework-testing
Difficulty after reading the code: #761 2, #766 2, #765 2, #767 3. All automatically approved.
Branch: feature/761-watcher-stale-save
PR: none
Status: implemented
Fix attempts: 0

# Part 1: #761 save watcher (difficulty 2)

## Goal
The watcher pushes a save only when the server has none, or the server's save is still the one this device last synced.

## Design Alignment
- **Backend Pattern**: follows the existing rule that a conflict means both sides moved past `save_sync_baseline` (#460), and that a failed metadata request never means "no save on the server" (#717).
- **Recommendations**: none. No new pattern, so the design and testing guides are unchanged.

## Steps
- [x] 1. Add the baseline check to `SaveWatcher.check_save`, after the "already current on the server" check and before the size guard. If the server has a save and its hash differs from this device's baseline hash, do not push. This covers a local save that is only behind, both sides changed, and a device with no baseline.
  - Files: src/cli/watch.py
  - Reuses: src/server/sync_client.py:SyncClient.get_save_sync_baseline
  - New: none
- [x] 2. Treat a failed metadata or baseline request as "do not push". `_save_meta` currently returns None on failure, which `check_save` reads as "no save on the server". Remove the helper and make both requests in one try block that returns False on failure. The next poll retries.
  - Files: src/cli/watch.py
  - Reuses: the fail-safe approach of `_locked_by_other`
  - New: none
- [x] 3. Log a skipped push once per local and server hash pair, not on every 10 second poll. Stay silent when the local save equals the baseline (the device is only behind). Otherwise log that both copies changed or that the device has not synced this save, and that the next launch or a manual sync resolves it.
  - Files: src/cli/watch.py
  - Reuses: `self.log`
  - New: one dict of the last logged pair per game; `_last_pushed` cannot hold it because an entry there suppresses later pushes
- [x] 4. Tests: src/tests/test_save_watcher.py, cases listed under Testing. Real server and SQLite through `live_server`.
- [x] 5. Docs: the watcher module docstring. The CLAUDE.md line goes to the handoff file's Documentation notes (REWORK.md).

## Testing
- **Test File**: src/tests/test_save_watcher.py
- **Test Cases** (two `SyncClient` devices on `live_server`):
  - Stale: A and B agree, A pushes v2, B's watcher does not push and the server keeps v2
  - Local change only: B edits after the last sync, the watcher pushes
  - Both changed: no push, server keeps A's save, logged once over two polls
  - No baseline: B has a different local save it has never synced, no push
  - Recovery: after B pulls and edits again, the watcher pushes
- **Edge Cases**:
  - Failed metadata request: no push
  - Failed baseline request: no push
- **Existing tests**: `_FakeClient` gains `get_save_sync_baseline`. The truncated and zero-byte cases return a baseline matching the server, so they still exercise the size guard.
- **Integration Points**: push and pull record the baseline on the server (`src/server/api/blobs.py`)

## Checklist
Schema bump: no. New IPC channel (+ emusync.d.ts): no. New CLI subcommand: no. Config/data file change: no.

## Not in this plan
- The watcher's state pushes (`check_state`): states have no baseline yet, handled in #762.
- Another device pushing between the check and the upload: needs the server to check the version on push.

# Part 2: #766 Flatpak launches (difficulty 2)

Finding: `split_launch_command` is the only place a stored command becomes argv (`run.py`, `run_offline.py`). Every other consumer does a literal path replacement or a substring test. `matchOption` tests `cmd.includes(execPath)`, which holds for the quoted and the unquoted form, so it needs no change. Only detection produces a Flatpak exec path, always `flatpak run <id>`.

- [x] 6. `split_launch_command`: when argv[0] starts with `flatpak run ` and is not a real file, split it into its words. Repairs stored commands, online and offline.
  - Files: src/cli/common.py. Reuses: the existing argv repair step for #702.
- [x] 7. Stop generating the quoted form: leave a `flatpak run <id>` exec path unquoted, quote everything else as before.
  - Files: src/cli/common.py (`quote_exec`), src/cli/console.py, src/gui/electron/emulator/launchCommand.ts (new), src/gui/electron/emulator/scan.ts
  - New: `launchCommand.ts` holds the command line already built in `scan.ts`, moved because `scan.ts` imports Electron and cannot be run by a test (same reason as `moveSaves.ts`).
- [x] 8. Tests in src/tests/test_launch_command_split.py: stored broken form, RetroArch form with a core, new form, real path with spaces, an existing file whose name starts with `flatpak run `, CLI and GUI generated commands.

# Part 3: #765 received ROM save path (difficulty 2)

- [x] 9. In `_receive_transfer`, derive a path only when its last component is the reference ROM's stem, or the stem plus an extension. Replace it there and in the direct parent folder if that is exactly the stem; leave the rest of the path alone. Otherwise, or if both ROMs have the same stem, leave it blank. Shared card and shared state folders are copied unchanged.
  - Files: src/cli/transfer.py
  - Reuses: `_SHARED_MEMCARD_CONSOLES` / `_SHARED_STATE_CONSOLES` (cli/run_ps2.py), derived from the same flags that seed `console_defs`
- [x] 10. Tests in src/tests/test_receive_save_path.py on `live_server`: Wii path blank, filename-based path derived, stem inside an unrelated folder name, same stem, PS2 shared card and states, GameCube shared card with per-game states.

# Part 4: #767 transfers queued during a reconnect (difficulty 3)

Finding: `SyncClient.stream_events` yields only data events, so the daemon cannot tell when the stream is open. The server registers the event queue before it answers, so an event sent first on the stream marks a point after which nothing is missed. An event can also describe an item the daemon already fetched; handling it again would mark a completed transfer as failed. The server's pending list is written before the event is sent, so it is the reliable source.

- [x] 11. Server: `/events/stream` sends `{"type": "connected"}` first. Older clients ignore unknown types.
  - Files: src/server/api/transfers.py
- [x] 12. Daemon: move the two startup fetches into `_drain_pending` and run it before opening the stream (covers servers without the new event), on `connected`, and on each queued event. Items come only from the pending list, so a finished one is never handled twice.
  - A network-upload request left pending (waiting for GUI approval or an unmounted share) is remembered and not retried until the daemon restarts, as today.
  - A stream that ends cleanly waits before reconnecting, like a failed one.
  - A failed connection during a fetch goes to the same reconnect path; an HTTP error status is logged and the stream still opens.
  - Files: src/cli/transfer.py
- [x] 13. Tests in src/tests/test_daemon_reconnect.py on `live_server`: item queued while disconnected, item queued between the fetch and the stream opening, live event, item in both the list and an event handled once, clean stream end, oversize network upload handled once. Update test_sse_reconnect_700.py for the first event.

# Finish

- [x] 14. Full test suite, `make lint`, documentation notes in the handoff file.

## Log
- 2026-12-15 plan written
- 2026-12-15 extended to the combined P1 plan
- 2026-12-15 implemented. Step 8: the CLI command is checked through the real import wizard. Step 12: both fetches also stay before the stream opens, for servers without the `connected` event.
- 2026-12-15 full suite 869 passed, 3 skipped; `make lint` passes
