# Plan: #781, #783 Keep broken saves and failed restores from replacing good ones

Issue: #781 (lead), #783
Branch: feature/781-broken-save-guards (built on #778)
PR: none
Status: implementing
Fix attempts: 0
Difficulty: 3 (#781), 2 (#783). Approved automatically.

## Steps
- [ ] 1. #783: `_push_blob` writes a staged file and calls `_push_blob_file`, which already undoes a failed write. Files: src/server/store/blobs.py
- [ ] 2. #781: before a launch, an empty or cut-off local save is not pushed. The server's save is pulled and the local one kept as `.bak`. Without a server save nothing happens. Files: src/cli/run_reconcile.py, src/cli/run_conflicts.py
- [ ] 3. #781: after a game, a failed size request means no push. The next launch syncs it. Files: src/cli/run.py
- [ ] 4. Tests: remove the three xfail marks, add the cases below. Docs: SAVE_SAFETY rules 14, 15, 36, GOTCHAS, CLAUDE.md.

## Testing
- Empty and cut-off saves at the next launch: server unchanged, local restored, broken file in `.bak`
- Empty local save with nothing on the server: nothing pushed
- Failed size request, then a normal launch: a good save still reaches the server
- Failed restore: current save unchanged, no files left behind

## Behavior to know
A save that was made much smaller on purpose is replaced at the next launch too. It stays in `.bak`, and a manual push keeps it. The message says so.

## Log
- 2026-12-15 plan written, approved automatically
