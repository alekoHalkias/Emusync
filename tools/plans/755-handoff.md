# Handoff: #755 Add a favorites section to the game library

## Metadata
- Issue: #755
- Branch: feature/755-favorites
- PR: none
- Status: created
- Created: 2026-12-06
- Fix attempts: 0

## 1. Issue
### Summary
Mark games as favorites and browse them from a dedicated Favorites section in the GUI library.
### Motivation
No way to pin frequently played games; users drill into consoles or search each time. No favorites/tags/collections exist.
### Proposed Behavior / Steps to Reproduce
Star toggle on GameCard and GameModal; Favorites entry in ConsoleGrid (hidden when empty) listing favorites across consoles; Favorites option in GameFilterButton; stored server-side so it syncs (open question: global vs per device); offline toggle errors instead of dropping.
### Affected Area
Server: store/schema.py, store/games.py, api/games.py (/games/overview). GUI: GameCard, GameModal, ConsoleGrid, GameGrid, GameFilterButton, game-list/useGameList.ts, api.ts.
### Acceptance Criteria
See issue #755: toggle from card/modal; Favorites section across consoles hidden when empty; filter option; persists and syncs across devices; deleted game drops favorite; integration tests for store method + API route.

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
