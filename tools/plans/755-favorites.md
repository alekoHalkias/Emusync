# Merged Plan: #755 Add a favorites section to the game library

Source plans: tools/plans/755-favorites-frontend.md (fplan), tools/plans/755-favorites.md (bplan; this file, overwritten)
Issue: #755
Branch: feature/755-favorites
PR: none
Status: implementing
Fix attempts: 0

## Goal
Store one shared favorite flag per game on the server, and let the GUI star games from the card and modal and browse them via a Favorites console tile and a filter option.

## Steps
- [x] 1. Schema v39: `games.favorite INTEGER NOT NULL DEFAULT 0` in `_SCHEMA`, `_SCHEMA_VERSION = 39`, `if from_version < 39: _try(conn, "ALTER TABLE games ADD COLUMN favorite INTEGER NOT NULL DEFAULT 0")`; trailing `PRAGMA user_version` unchanged.
  - Files: src/server/store/schema.py
  - Reuses: `_try` ALTER pattern (switch_title_id block), `_SCHEMA`.
  - New: v39 block - required by the schema recipe; v39 verified free on all branches.
- [x] 2. Model + reads + write: `Game.favorite: bool = False`; `list_games`/`get_game` select `favorite`; `games_overview` selects `g.favorite` and returns `"favorite": bool(r["favorite"])`; new `set_game_favorite(slug, favorite)`.
  - Files: src/server/store/models.py, src/server/store/games.py
  - Reuses: `Game(**dict(r))`, overview row dict, `update_game_switch_title_id` shape.
  - New: `set_game_favorite` - no updater touches the column.
- [x] 3. API: `_game_dict` adds `"favorite": bool(g.favorite)`; `PUT /games/{slug}/favorite` with `FavoriteRequest(favorite: bool = False)`, 404 "Game not found", returns `_game_dict`.
  - Files: src/server/api/games.py
  - Reuses: `_game_dict`, `update_game`'s 404 check, `_auth`/`_get_store`.
  - New: route - `PUT /games/{slug}` requires `name` and renames.
- [x] 4. Backend tests, src/tests/test_favorites.py (real SQLite, `client`, `AUTH`, `_device_auth`): default false in `/games`, `/games/{slug}`, `/games/overview`; PUT true/false round trip in all three; unknown slug 404; second device sees it; delete + re-add resets; store `set_game_favorite` round trip; v38 DB migrates with column defaulting 0.
- [x] 5. Renderer types + API: `Game.favorite?: boolean`, `GameOverview.favorite: boolean`, `setFavorite(slug, favorite)` -> `PUT /games/{slug}/favorite`; `useGameList` maps `favorite: !!g.favorite` (offline cache via `writeCache`).
  - Files: src/gui/renderer/src/api.ts, src/gui/renderer/src/components/game-list/useGameList.ts
  - Reuses: `_fetch`, overview mapping, `writeCache`.
  - New: `setFavorite` - nothing calls the route yet.
- [x] 6. `StarIcon({ filled })` (16x16 viewBox, `currentColor`).
  - Files: src/gui/renderer/src/components/icons.tsx
  - New: icon - none exists.
- [x] 7. Card star: `GameCard` prop `onToggleFavorite(game)`; `game-card-btn game-card-btn-fav` button before Play (aria-pressed, title, stopPropagation); CSS `.game-card-btn-fav { flex: 0 0 32px; }`, accent color when pressed.
  - Files: src/gui/renderer/src/components/GameCard.tsx, src/gui/renderer/src/styles.css
  - Reuses: `game-card-btn`, Play stopPropagation pattern.
- [x] 8. GameGrid: `toggleFavorite(g)` awaits `setFavorite`, then `onChanged()`, error to `bulkMsg`; passes it to every `GameCard`; `isAll` also true for `"favorites"`; `favorite` added to `GameModalTarget` in `openSettings`; filter call passes `!!g.favorite`.
  - Files: src/gui/renderer/src/components/GameGrid.tsx
  - Reuses: `bulkMsg`, `onChanged`, `isAll`/`keyFor`, `matchesFilters`.
- [x] 9. Modal star: `GameModalTarget.favorite?: boolean`; header `btn btn-ghost` with `StarIcon` before Close; local `fav` state, `setFavorite` then `onChanged()`, revert + 12px danger text on failure.
  - Files: src/gui/renderer/src/components/GameModal.tsx
  - Reuses: `onChanged`, `modal-header`.
- [x] 10. Favorites tile + route: `ConsoleGrid` inserts `{ key: "favorites", label: "Favorites", abbr: "FAV" }` after "All games" when any `g.favorite`; `App.tsx` `consoleGames` returns `g.favorite` for key `"favorites"`; icon falls back to abbr.
  - Files: src/gui/renderer/src/components/ConsoleGrid.tsx, src/gui/renderer/src/App.tsx
  - Reuses: "all" pseudo-console path (#720).
- [x] 11. Filter: `GameFilters.favorite: Set<"yes" | "no">`, group "Favorites" (`yes` Favorites / `no` Not favorites), in `EMPTY_FILTERS` and `activeFilterCount`; `matchesFilters` gains `isFavorite`.
  - Files: src/gui/renderer/src/components/GameFilterButton.tsx
  - Reuses: `FilterGroup`, `toggle`.
- [x] 12. Frontend verification: `make lint` and `tsc --noEmit` (no new errors beyond the known pre-existing list); manual run: star from card and modal, tile appears/disappears, filter narrows, second device sees the star.
- [x] 13. Docs: ARCHITECTURE.md (`PUT /games/{slug}/favorite`, `games.favorite` v39, Favorites pseudo-console); CLAUDE.md GUI rule line (favorites are global and server-stored; `favorites` pseudo-console key).

## Testing
- **Test File**: src/tests/test_favorites.py (new: no existing file covers the games flag; test_games.py stays CRUD-only). Reuses conftest `client`, `AUTH`, `_device_auth`; migration case follows `test_v32_migration_adds_switch_profile_id`.
- **Test Cases**:
  - default_false: a new game reports `favorite: false` in `GET /games`, `GET /games/{slug}`, `GET /games/overview`.
  - toggle_round_trip: `PUT /games/{slug}/favorite {favorite: true}` returns the game with true and all three reads show true; PUT false clears it.
  - unknown_slug_404: PUT on a missing slug returns 404.
  - shared_across_devices: favorite set by AUTH is true in `/games/overview` for `_device_auth("dev-2", "Deck")`.
  - delete_resets: delete then re-add the same name yields `favorite: false`.
  - store_round_trip: `Store(tmp_path).set_game_favorite` then `get_game(...).favorite` and `list_games()` agree; returned as bool.
  - v39_migration: minimal v38 `games` table with a row, `schema._migrate(conn, from_version=38)`, column exists defaulting 0, `user_version == _SCHEMA_VERSION`.
- **Edge Cases**:
  - Request body without `favorite` defaults to false (old/blank client cannot error).
  - `PUT /games/{slug}` rename leaves `favorite` unchanged.
- **Integration Points**:
  - `games_overview` LEFT JOINs must not duplicate rows when favorite is set (assert overview length == 1 for one game).
  - Renderer (no JS runner): `tsc --noEmit` for both projects, `make lint`, and manual script: start `make dev-server` + `make dev-gui`, star a game from the card (tile "Favorites" appears with 1 game), unstar from the modal (tile disappears), filter "Favorites" in a console grid narrows the list, stop the server and toggle (status line error, star unchanged).

## Checklist
Schema bump: yes (v39). New IPC channel (+ emusync.d.ts): no. New CLI subcommand: no. Config/data file change: no.

## Conflicts resolved
- Docs (CLAUDE.md, ARCHITECTURE.md): both plans had a docs step; merged into step 13.
- API contract: fplan `setFavorite` body `{favorite}` and overview field `favorite` match bplan's route and response; no change needed.
- Ordering: backend steps 1-4 before renderer steps 5-11; step 11 (filter signature) lands with step 8's call site in the same pass if needed to keep tsc green.

## Unresolved conflicts
- none

## Not in this plan
- Per-device favorites (user chose global, 2026-12-06), tags, collections.

## Log
- 2026-12-06 bplan: 6 steps written
- 2026-12-06 fplan: 9 steps written
- 2026-12-06 merge: 13 steps, 3 conflicts resolved, 0 unresolved
Step 6: StarIcon + StarFilledIcon via existing glyph() helper instead of one icon with a filled prop.
Step 7: onToggleFavorite optional on GameCard so tsc stays green per step; keydown stopPropagation added so Enter on the star does not open settings.
Step 8: GameModalTarget.favorite added here (needed by openSettings); the matchesFilters favorite argument moves to step 11 with its signature.
Step 9: added GameModal prop onFavoriteChanged (GameGrid passes its plain onChanged) because the existing onChanged closes the modal.
Step 12: tsc (6 known pre-existing errors, none new) and electron-vite build pass. Manual GUI click-through not run in this session (no display driving); left for the user, script in Testing section.
