# Handoff: #755 Add a favorites section to the game library

## Metadata
- Issue: #755
- Branch: feature/755-favorites
- PR: none
- Status: planned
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
### Design Alignment: Favorites = second pseudo-console beside "All games" (#720), reusing GameGrid's cross-console `isAll` mode; card star = fixed-width `game-card-btn` beside Play; modal star = `btn btn-ghost` in `modal-header`; filter = one more `FilterGroup`; errors via GameGrid `bulkMsg`.
### Visual Pattern: pseudo-console tile + icon toggle button; no new modal or layout.
### Recommendations: no optimistic state in the grid (await PUT, then silent `onChanged()` reload); modal keeps local `fav` and reverts on failure. Plan file: tools/plans/755-favorites-frontend.md (to be merged).

## 4. Backend Plan
### Design Alignment: fits schema-evolution recipe (v39 additive column), inline SQL column lists, thin route + one store method.
### Backend Pattern: dedicated `PUT /games/{slug}/favorite` rather than a field on `GameRequest` (that PUT requires `name` and always renames).
### Recommendations: none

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
### Steps: see tools/plans/755-favorites.md
- B1 schema v39 `games.favorite` - files: store/schema.py - reuses `_try` ALTER pattern, `_SCHEMA` - new v39 block required by recipe.
- B2 model + reads - files: store/models.py, store/games.py - reuses `Game(**dict(r))`, overview row dict - no new code beyond column.
- B3 `set_game_favorite` - files: store/games.py - reuses `update_game_switch_title_id` shape - new because no updater touches the column.
- B4 `PUT /games/{slug}/favorite` + `_game_dict` field - files: api/games.py - reuses `_game_dict`, 404 check - new route because `PUT /games/{slug}` requires name and renames.
- B5 tests src/tests/test_favorites.py - reuses conftest `client`, `AUTH`, `_device_auth`.
- B6 docs ARCHITECTURE.md + CLAUDE.md.
- F1 types + `setFavorite` + overview mapping - files: api.ts, game-list/useGameList.ts - reuses `_fetch`, `writeCache` - new `setFavorite` because nothing calls the route.
- F2 `StarIcon` - files: icons.tsx - new, no star icon exists.
- F3 card star - files: GameCard.tsx, styles.css - reuses `game-card-btn`, Play stopPropagation pattern.
- F4 grid wiring - files: GameGrid.tsx - reuses `bulkMsg`, `onChanged`, `isAll`.
- F5 modal star - files: GameModal.tsx - reuses `onChanged`, modal-header.
- F6 Favorites tile + route - files: ConsoleGrid.tsx, App.tsx - reuses "all" pseudo-console path.
- F7 filter group - files: GameFilterButton.tsx, GameGrid.tsx - reuses `FilterGroup`, `toggle`.
- F8 verification: tsc/lint + manual (no renderer test framework).
- F9 docs.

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
- 2026-12-06 bplan: 6 steps written, backend_pattern=additive column + dedicated toggle route
- 2026-12-06 fplan: 9 steps written, visual_pattern=pseudo-console tile + icon toggle
