# Handoff: #770 Check that server and client versions are compatible

## Metadata
- Issue: #770
- Branch: feature/770-version-check
- PR: #773
- Status: shipped
- Created: 2026-12-15
- Fix attempts: 0

## 1. Issue
### Summary
Detect a server and client that are too far apart in version to work together safely.
### Motivation
The rework changes the sync protocol; a mismatched pair must refuse to sync rather than risk saves.
### Proposed Behavior
The server reports a protocol version. A client that does not support it does not push or pull and says which side to update. Launching still works offline.
### Affected Area
`src/server/api/_core.py`, `src/server/sync_client.py`, `src/cli/`, GUI `api.ts`
### Acceptance Criteria
See the issue.

## 2. Design
### Scope: both, small UI part
### Plan Target: single plan, 770-version-check.md
### Sub-issues: none
### Difficulty: 3
### Backwards Compatibility: a missing version means 1, so deployed servers and clients keep working with this one

## 3. Frontend Plan
### Visual Pattern: existing server status button and connect error text

## 4. Backend Plan
### Backend Pattern: check in `SyncClient` request hook plus `_auth`

## 5. Merged Plan
### Conflicts Resolved: none
### Unresolved Conflicts: none

## 6. Testing Plan
### Test File: src/tests/test_protocol_version.py

## 7. Test Design
### Affected Existing Tests: test_auth.py::test_health (exact body)

## 8. Implementation Steps
### Steps: see the plan file

## Documentation notes
- `src/docs/ARCHITECTURE.md`, auth section: the `X-EmuSync-Protocol` header, the 426 response, and `protocol` in `/health`; add `server/protocol.py` and `src/shared/protocol.json` to the module list.
- `src/docs/GOTCHAS.md`: optional write-up of the two directions (client request hook for an older server, `_auth` 426 for an older client), why only a match is remembered, and that a missing version means 1. When the rewrite changes the protocol, bump `src/shared/protocol.json`.
- `.claude/testing-guide.md`: simulate a mismatch by patching `PROTOCOL_VERSION` in `server.api._core` (server side) or `server.sync_client` (client side).
- CLAUDE.md: rule line already added (commit hook).

## 9. Review
### Findings: none blocking; diff read and suite rerun by the main session

## 10. Ship
### Status: pending
### PR: #773
### Server Sync: deferred to merge (REWORK.md)
### Doc Sync: done

## 11. Fix Attempts
### Attempt 1: none

## 12. Log
- 2026-12-15 issue: workflow initialized
- 2026-12-15 bplan: 5 steps written, difficulty 3, approved automatically
- 2026-12-15 implement: steps 1-5 done, full test suite, lint and type checks run
- 2026-12-15 ship: documentation applied, PR opened
