# Handoff: P1 bug fixes (#761, #766, #765, #767)

## Metadata
- Issue: #761 (lead), #766, #765, #767
- Base: rework-testing
- Branch: feature/761-watcher-stale-save
- PR: none
- Status: implementing
- Created: 2026-12-15
- Fix attempts: 0

## 1. Issue
### Summary
The background save watcher can push an out-of-date local save over a newer save on the server.

### Motivation
A stale push replaces another device's newer progress as the current save.

### Proposed Behavior / Steps to Reproduce
1. Devices A and B both sync a game, so both share the same baseline.
2. With B's sync daemon stopped, play on A and push a new save.
3. Start B's sync daemon with `watch_saves` enabled.


Expected: B has not changed its save since it last synced, so the watcher leaves the server's save alone. It pushes only when the local save moved past this device's sync baseline and the server's did not. When both moved, it does not overwrite the server; the existing conflict handling decides.


Actual: `check_save` compares the local hash only with the server's current hash. Any difference is treated as a local change, so B's old save is pushed and becomes current. A's save remains only in history.

### Affected Area
- `src/cli/watch.py` (`SaveWatcher.check_save`)
- Existing baseline lookup: `SyncClient.get_save_sync_baseline`

### Acceptance Criteria
- [ ] A local save equal to the device's baseline is never pushed by the watcher
- [ ] A local save changed since the baseline, with the server unchanged, is still pushed
- [ ] When both sides changed, the watcher does not push and logs the reason
- [ ] A failed baseline or save-metadata request results in no push
- [ ] Regression tests cover each case against a real SQLite store


## 2. Design
### Scope: backend only
### Backend Changes: baseline check and fail-safe request handling in `SaveWatcher.check_save`
### UI Changes: none
### Plan Target: bplan
### Sub-issues: none
### Difficulty: 2/10
### Backwards Compatibility: not breaking; no schema, API, config or IPC change

## 3. Frontend Plan
### Design Alignment: TBD
### Visual Pattern: TBD
### Recommendations: TBD

## 4. Backend Plan
### Design Alignment: uses the existing sync baseline rule (#460) and failed-request rule (#717)
### Backend Pattern: client-side check through `SyncClient.get_save_sync_baseline`
### Recommendations: none

## 5. Merged Plan
### Conflicts Resolved: none
### Unresolved Conflicts: none

## 6. Testing Plan
### Test File: src/tests/test_save_watcher.py
### Test Cases: stale, local change only, both changed, no baseline, recovery after pull
### Edge Cases: failed metadata request, failed baseline request
### Integration Points: baseline recorded by push and pull in src/server/api/blobs.py
### Outline
Backend:
- Check the sync baseline before pushing a save
- Do not push when a metadata or baseline request fails
- Log each skipped push once
Tests:
- Two-device cases against a real server, plus the two failed-request cases
### Summary
The watcher pushes a save only when the server has none or still has the one this device last synced.

## 7. Test Design
### Test Scope: TBD
### Test Types: TBD
### Test Cases: TBD
### Affected Existing Tests: TBD
### Implementation Checklist: TBD

## 8. Implementation Steps
Executable plan: tools/plans/761-watcher-stale-save.md
1. Baseline check - src/cli/watch.py; reuses get_save_sync_baseline; no new code path
2. Failed requests do not push - src/cli/watch.py; follows _locked_by_other
3. Log once - src/cli/watch.py; new dict because _last_pushed suppresses pushes
4. Tests - src/tests/test_save_watcher.py; reuses live_server and SyncClient
5. Docs - src/cli/watch.py docstring
6-8. #766 - src/cli/common.py, src/cli/console.py, emulator/launchCommand.ts, emulator/scan.ts
9-10. #765 - src/cli/transfer.py
11-13. #767 - src/server/api/transfers.py, src/cli/transfer.py
14. Full test run and documentation notes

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
- 2026-12-15 issue: workflow initialized
- 2026-12-15 design: scope=backend, plan_target=bplan, difficulty=2/10, breaking=no
- 2026-12-15 bplan: 5 steps written, backend_pattern=existing sync baseline rule
- 2026-12-15 tplan: test_file=src/tests/test_save_watcher.py, 7 test cases defined
- 2026-12-15 plan: combined P1 plan; ratings #761 2, #766 2, #765 2, #767 3; automatically approved
