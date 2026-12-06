# Handoff: #755 Add a favorites section to the game library

## Metadata
- Issue: #755
- Branch: feature/755-favorites
- PR: #757
- Status: shipped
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
### Conflicts Resolved: docs steps merged into one; API contract (`PUT /games/{slug}/favorite` {favorite}, overview `favorite`) already consistent; ordering backend 1-4 then renderer 5-11.
### Unresolved Conflicts: none
### Plan file: tools/plans/755-favorites.md (fplan file folded in and removed)

## 6. Testing Plan
### Test File: src/tests/test_favorites.py
### Test Cases: default_false, toggle_round_trip, unknown_slug_404, shared_across_devices, delete_resets, store_round_trip, v39_migration
### Edge Cases: body without `favorite` defaults false; rename via `PUT /games/{slug}` keeps favorite; overview row not duplicated
### Integration Points: games_overview query; renderer verified by tsc + lint + manual script (no JS runner)
### Outline:
Backend
- 1 schema v39 `games.favorite` (store/schema.py) [done]
- 2 `Game.favorite`, reads select it, `set_game_favorite` (store/models.py, store/games.py) [done]
- 3 `PUT /games/{slug}/favorite`, `_game_dict` field (api/games.py) [done]
Frontend
- 5 `setFavorite` + overview mapping (api.ts, useGameList.ts) [done]
- 6 `StarIcon` (icons.tsx) [done]
- 7 star button on game card (GameCard.tsx, styles.css) [done]
- 8 grid toggle wiring, favorites as cross-console view (GameGrid.tsx) [done]
- 9 star in game modal header (GameModal.tsx) [done]
- 10 Favorites tile after All games, shown only when any exist (ConsoleGrid.tsx, App.tsx) [done]
- 11 Favorites filter group (GameFilterButton.tsx) [done]
Tests
- 4 test_favorites.py: 7 cases + 3 edge checks, real SQLite [done]
- 12 tsc + lint + manual GUI script [done]
Docs
- 13 ARCHITECTURE.md + CLAUDE.md [done]
### Summary: Adds a server-stored favorite flag per game (shared by all devices) with a star toggle on cards and the game modal, a Favorites tile in the console grid, and a Favorites filter.

## 7. Test Design
### Test Scope: TBD
### Test Types: TBD
### Test Cases: TBD
### Affected Existing Tests: TBD
### Implementation Checklist: TBD

## 8. Implementation Steps
### Steps: see tools/plans/755-favorites.md (merged, 13 steps)
- 1 schema v39 - store/schema.py - reuses `_try` ALTER - new v39 block required by recipe. [done]
- 2 model/reads/`set_game_favorite` - store/models.py, store/games.py - reuses `Game(**dict(r))`, overview dict - new setter, no updater for the column. [done]
- 3 `PUT /games/{slug}/favorite` + `_game_dict` - api/games.py - reuses 404 check, `_game_dict` - new route since `PUT /games/{slug}` needs name. [done]
- 4 tests/test_favorites.py - reuses conftest fixtures. [done]
- 5 api.ts `setFavorite`, useGameList mapping - reuses `_fetch`, `writeCache`. [done]
- 6 icons.tsx `StarIcon` - new, none exists. [done]
- 7 GameCard star + styles.css - reuses `game-card-btn`. [done]
- 8 GameGrid wiring - reuses `bulkMsg`, `onChanged`, `isAll`. [done]
- 9 GameModal star - reuses `onChanged`, modal-header. [done]
- 10 ConsoleGrid tile + App.tsx route - reuses "all" pseudo-console. [done]
- 11 GameFilterButton group - reuses `FilterGroup`. [done]
- 12 tsc/lint + manual verification. [done]
- 13 docs. [done]

## 9. Review
### Findings: 2 nits, both style. (1) GameGrid.tsx:163: if the card star is double-clicked quickly, both clicks send the same value. (2) useGameList.ts:83: the cold-offline fallback rows have no favorite flag (the warm cache keeps it).
### Blocked: no
### Blockers: none

## 10. Ship
### Status: shipped
### PR: #757
### Server Sync: done
### Doc Sync: done

## 11. Fix Attempts
### Attempt 1: none
### Attempt 2: none
### Attempt 3: none

## 12. Log
- 2026-12-06 issue: workflow initialized
- 2026-12-06 design: scope=backend+ui, plan_target=both, difficulty=3/10, breaking=no
- 2026-12-06 bplan: 6 steps written, backend_pattern=additive column + dedicated toggle route
- 2026-12-06 fplan: 9 steps written, visual_pattern=pseudo-console tile + icon toggle
- 2026-12-06 merge: 3 conflicts resolved, 0 unresolved
- 2026-12-06 tplan: test_file=src/tests/test_favorites.py, 7 test cases defined
- 2026-12-06 implement: step 1 done (schema v39 adds games.favorite)
- 2026-12-06 implement: step 2 done (Game.favorite, reads select it, set_game_favorite)
- 2026-12-06 implement: step 3 done (PUT /games/{slug}/favorite and favorite in game dict)
- 2026-12-06 implement: step 4 done (favorites integration tests)
- 2026-12-06 implement: step 5 done (renderer favorite type, setFavorite, overview mapping)
- 2026-12-06 implement: step 6 done (star icons)
- 2026-12-06 implement: step 7 done (star button on game card)
- 2026-12-06 implement: step 8 done (grid favorite toggle, favorites as cross-console view)
- 2026-12-06 implement: step 9 done (star in game modal header)
- 2026-12-06 implement: step 10 done (Favorites tile and route)
- 2026-12-06 implement: step 11 done (Favorites filter group)
- 2026-12-06 implement: step 12 done (frontend verification (tsc, build))
- 2026-12-06 implement: step 13 done (docs for favorites)
- 2026-12-06 implement: all 13 steps done
- 2026-12-06 ship: tests pass (812 passed), PR #757 opened
- 2026-12-06 review: 2 findings, blocked=no
- 2026-12-06 ship: server sync done (health ok)
- 2026-12-06 ship: PR #757 CONFLICTING with main after #754 merged (CLAUDE.md, .claude/testing-guide.md only); stopped before doc sync per ship step 3d
- 2026-12-06 ship: merged origin/main (#754); resolved CLAUDE.md + testing-guide.md by keeping both entries; make test 817 passed
- 2026-12-06 ship: server sync done after merge (health ok)
- 2026-12-06 ship: doc sync updated ARCHITECTURE.md (GameCard, GameModal rows); GOTCHAS.md and CLAUDE.md already current
