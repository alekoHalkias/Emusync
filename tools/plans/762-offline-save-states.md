# Plan: #762 Keep save states made offline

Issue: #762
Branch: feature/762-offline-save-states
PR: #779
Status: shipped
Fix attempts: 0
Difficulty: 5 (initial 6). Needs plan approval.

## Goal
Before a launch, states are compared with the server the way saves are, instead of always being replaced by the server's copy.

## Design Alignment
- **Backend Pattern**: states get the per-device sync baseline that saves and cards already have. The decision logic stays in one place (`cli/run_reconcile.py`).
- **Recommendations**: none

## What happens before a launch
| Local states | Server states | Result |
|---|---|---|
| Unchanged since last sync | Changed | Pull, as today |
| Changed | Unchanged | Push the local states. Today they are overwritten |
| Changed | Changed | The newer set wins and a warning is shown. Both sets stay in the server's state history |
| None | Any | Pull |
| Any | Request failed | Launch without state sync, as today |

When the server's set wins a conflict, the local set is uploaded first, then the server's version is made current again and pulled.
If that is interrupted, the local set is current and the server's is still in the history, so nothing is lost.

A folder of states is one unit, as today. A slot deleted on one device is deleted by the next push; older versions keep it.

## Steps
- [x] 1. Table `state_sync_baseline` (same shape as `save_sync_baseline`), schema v41. Starts empty (changed while implementing: filling it from past pushes could let a device push over a restored older state).
  - Files: src/server/store/schema.py, store/blobs.py, store/devices.py (`_DEVICE_REFS`, `_DEVICE_ONLY_REFS`), store/save_links.py
  - Reuses: `_set_baseline`, `_get_baseline`. The v38 conversion runs earlier in the same migration, so the copied hashes are already the converted ones
- [x] 2. State push and pull record the baseline. `GET /games/{slug}/state/sync-baseline`. The state conflict check uses the baseline through one helper shared with saves.
  - Files: src/server/api/blobs.py (set `baseline` on `_STATE`, one route), src/server/api/conflicts.py
  - Reuses: `_sync_baseline`, `_pull`, `_push` unchanged
- [x] 3. Client calls `get_state_meta` and `get_state_sync_baseline`.
  - Files: src/server/sync_client.py
- [x] 4. `_reconcile_save` also handles states, through a small adapter like `_MemcardClient`. It ignores `.bak` files and treats an empty folder as no states. `run` calls it instead of `pull_state`. The post-game push stays unconditional, but never uploads an empty folder.
  - Files: src/cli/run_reconcile.py, src/cli/run.py, src/cli/run_conflicts.py (wording, and no save-conflict record for states)
- [x] 5. PS2: compare and push only files with the game's serial, taken from `ps2_serials.json`, which `run` already writes. An offline PS2 launch now records the serial too. If the serial is unknown, the merge pull stays as today.
  - Files: src/cli/run_ps2.py, src/cli/run.py, src/cli/run_offline.py
- [x] 6. Watcher: a state follows the save rule from #761, through one shared check. It is pushed only when the server has none or still has this device's baseline.
  - Files: src/cli/watch.py
- [x] 7. Tests, then docs (CLAUDE.md, GOTCHAS, ARCHITECTURE).

- [x] 8. Added while implementing (#780): one sync baseline per game instead of per save group, for saves and states. Found by #778's tests. `_copy_baselines` is removed, and v41 deletes the baselines that groups had shared.
  - Files: src/server/api/blobs.py, api/conflicts.py, store/save_links.py, store/schema.py

## Testing
- **Test File**: src/tests/test_state_reconcile.py (new), plus test_save_watcher.py, test_conflict_check.py, test_save_links.py, test_device_removal.py. Real server and SQLite.
- **Test Cases**:
  - Offline state, then online launch: it survives and reaches the server
  - Only the server changed: pulled
  - Both changed, local newer and server newer: the right set is on disk and both are in the history
  - Server-wins path interrupted after the upload: both sets are still on the server
  - Empty or missing local folder: pulled, and never pushed over the server's states
  - Failed metadata request: launch goes ahead and nothing is pushed or pulled
  - No baseline: newer wins
  - PS2: another game's files in the shared folder are never packed, replaced or backed up; unknown serial behaves as today
  - Watcher: out-of-date state is not pushed; changed state is; both changed is skipped
  - v40 to v41 upgrade adds the empty table; a fresh database has the table; removing or merging a device keeps it correct

## Checklist
Schema bump: yes, v41 (additive). New IPC channel: no. New CLI subcommand: no. Config/data file change: no.
Protocol version: unchanged. Old clients keep working; a new client on an old server falls back to "newer wins".

## Rollout
The server database changes. Before the server PC is synced: ask the user, stop the service, and back up its data folder.

## Decision (approved by the user 2026-12-15: the recommended option)
1. Where a state conflict is shown.
   - Recommended: terminal and desktop notification. Both versions can be restored from the game's state history.
   - Alternative: also in the app's Conflicts panel. That needs a "kind" column and changes to the panel's recovery code, about one more point of difficulty.

## Not in this plan
- Merging two sets of states slot by slot.
- A warning before a manual state push or pull in the app. The check there only works for single files, and states are usually folders.

## Log
- 2026-12-15 plan written
- 2026-12-15 plan approved by the user
- 2026-12-15 implement: done. 899 pytest pass; breaking each new rule fails a named test
- 2026-12-15 reopened before merge to add #780; 902 pytest pass
