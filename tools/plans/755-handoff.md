# Handoff: #755 Add a favorites section to the game library

## Metadata
- Issue: #755
- Branch: feature/755-favorites
- PR: none
- Status: designed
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
### Scope: backend + ui
### Backend Changes: Schema v39 (free on all branches) adds `games.favorite INTEGER NOT NULL DEFAULT 0` via `if from_version < 39` in `_migrate()`, `_SCHEMA_VERSION = 39`, column in `_SCHEMA`. `Game` dataclass gains `favorite: bool = False`; `list_games`, `get_game`, `games_overview` select it. New `store.set_game_favorite(slug, favorite)`. New `PUT /games/{slug}/favorite` body `{favorite: bool}`, 404 on unknown slug; `_game_dict` returns `favorite`. Decision (user, 2026-12-06): favorites are global, shared by all devices, not per device.
### UI Changes: `api.ts` setFavorite; star toggle on `GameCard` and `GameModal` (optimistic, revert + error on failure); Favorites tile in `ConsoleGrid` only when any favorite exists, opening `GameGrid` with all favorites across consoles; "Favorites" group in `GameFilterButton`; overview type + offline cache in `game-list/useGameList.ts` carry `favorite`. No new IPC channel.
### Plan Target: both
### Sub-issues: none
### Difficulty: 3/10
### Backwards Compatibility: non-breaking. Additive column with default, additive response field, new route. New GUI on old server: favorite undefined = false, toggle errors.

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
- 2026-12-06 design: scope=backend+ui, plan_target=both, difficulty=3/10, breaking=no
