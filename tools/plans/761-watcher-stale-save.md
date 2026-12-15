# Plan: #761 Stop the save watcher pushing an old save over a newer one

Issue: #761
Branch: feature/761-watcher-stale-save
PR: none
Status: planned
Fix attempts: 0

## Goal
The watcher pushes a save only when the server has none, or the server's save is still the one this device last synced.

## Design Alignment
- **Backend Pattern**: follows the existing rule that a conflict means both sides moved past `save_sync_baseline` (#460), and that a failed metadata request never means "no save on the server" (#717).
- **Recommendations**: none. No new pattern, so the design and testing guides are unchanged.

## Steps
- [ ] 1. Add the baseline check to `SaveWatcher.check_save`, after the "already current on the server" check and before the size guard. If the server has a save and its hash differs from this device's baseline hash, do not push. This covers a local save that is only behind, both sides changed, and a device with no baseline.
  - Files: src/cli/watch.py
  - Reuses: src/server/sync_client.py:SyncClient.get_save_sync_baseline
  - New: none
- [ ] 2. Treat a failed metadata or baseline request as "do not push". `_save_meta` currently returns None on failure, which `check_save` reads as "no save on the server". Remove the helper and make both requests in one try block that returns False on failure. The next poll retries.
  - Files: src/cli/watch.py
  - Reuses: the fail-safe approach of `_locked_by_other`
  - New: none
- [ ] 3. Log a skipped push once per local and server hash pair, not on every 10 second poll. Stay silent when the local save equals the baseline (the device is only behind). Otherwise log that both copies changed or that the device has not synced this save, and that the next launch or a manual sync resolves it.
  - Files: src/cli/watch.py
  - Reuses: `self.log`
  - New: one dict of the last logged pair per game; `_last_pushed` cannot hold it because an entry there suppresses later pushes
- [ ] 4. Tests: src/tests/test_save_watcher.py, cases listed under Testing. Real server and SQLite through `live_server`.
- [ ] 5. Docs: one line in CLAUDE.md (Saves / sync) and the watcher module docstring.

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

## Log
- 2026-12-15 plan written
