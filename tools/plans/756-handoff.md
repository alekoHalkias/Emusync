# Handoff: #756 Let multiple games share one save

## Metadata
- Issue: #756
- Branch: feature/756-shared-saves
- PR: none
- Status: created
- Created: 2026-12-06
- Fix attempts: 0

## 1. Issue
### Summary
Allow two or more games (ROM hacks, regional releases, revisions, translations) to share one save timeline.
### Motivation
Saves are keyed by game_slug, so variants of the same game cannot continue the same playthrough; manual copying conflicts on next sync.
### Proposed Behavior / Steps to Reproduce
'Share save with' in game settings links same-console games into a group with one server save/state timeline. run, manual push/pull, history, restore, locks, conflicts resolve to the group. Each game keeps its own local save path. Linking two games with saves asks which to keep (other kept in history). Unlink copies the current shared save. Same console only; shared-memcard consoles excluded.
### Affected Area
Server: store/schema.py, store/blobs.py, store/conflicts.py, store/locks.py, api/blobs.py, api/games.py. CLI: run.py, run_reconcile.py, game.py, sync_client.py. GUI: GameConfig.tsx, SaveHistory.tsx, SyncConflictModal.tsx.
### Acceptance Criteria
See issue #756: link/unlink in settings; push from one pulled by the other at its own path; history/restore/conflicts on shared timeline; group-wide lock; link with two saves keeps chosen one current; unlink leaves usable saves; cross-console or shared-memcard link rejected 400; integration tests incl. push/pull round trip.

## 2. Design
### Scope: TBD
### Backend Changes: TBD
### UI Changes: TBD
### Plan Target: TBD (bplan / fplan / both)
### Sub-issues: TBD
### Difficulty: TBD
### Backwards Compatibility: TBD

## 3. Frontend Plan
### Design Alignment: TBD
### Visual Pattern: TBD
### Recommendations: TBD

## 4. Backend Plan
### Design Alignment: TBD
### Backend Pattern: TBD
### Recommendations: TBD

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
### Steps: TBD (written by /plan skills)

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
