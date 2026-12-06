# Plan: #755 Add a favorites section to the game library

Issue: #755
Branch: feature/755-favorites
PR: none
Status: planned
Fix attempts: 0

## Goal
Store one shared favorite flag per game on the server and let the GUI toggle it and browse favorites.

## Design Alignment
- **Backend Pattern**: Additive column on `games` per the schema-evolution recipe (v39, free on all branches); inline SQL column lists extended in every `games` SELECT; one `set_*`-style store method next to `update_game_switch_title_id`; thin route in `api/games.py`. A dedicated `PUT /games/{slug}/favorite` instead of a field on `GameRequest`, because `PUT /games/{slug}` requires `name` and always renames; a toggle should not need the name.
- **Recommendations**: none

## Steps
- [ ] 1. Schema v39: `games.favorite INTEGER NOT NULL DEFAULT 0`. Fresh DB and migrated DB both have the column; `user_version` = 39.
  - Files: src/server/store/schema.py
  - Reuses: `_SCHEMA` games table, `_try(conn, "ALTER TABLE ...")` pattern (v-block for `switch_title_id`), trailing `PRAGMA user_version`.
  - New: `if from_version < 39` block - required by the schema recipe.
- [ ] 2. Model + reads: `Game.favorite: bool = False`; `list_games` and `get_game` select `favorite`; `games_overview` selects `g.favorite` and returns `"favorite": bool(...)`.
  - Files: src/server/store/models.py, src/server/store/games.py
  - Reuses: existing `Game(**dict(r))` construction and overview row dict.
- [ ] 3. Store write: `set_game_favorite(slug, favorite: bool)` (UPDATE ... SET favorite = ?).
  - Files: src/server/store/games.py
  - Reuses: shape of `update_game_switch_title_id`.
  - New: method - no existing updater touches this column.
- [ ] 4. API: `_game_dict` adds `"favorite": bool(g.favorite)`; new `PUT /games/{slug}/favorite` with `FavoriteRequest(favorite: bool = False)`, 404 "Game not found" on unknown slug, returns `_game_dict`.
  - Files: src/server/api/games.py
  - Reuses: `_game_dict`, `update_game`'s 404 check, `_auth`/`_get_store`.
  - New: route + request model - `PUT /games/{slug}` needs `name` and renames.
- [ ] 5. Tests in src/tests/test_favorites.py (real SQLite, `client` fixture, `AUTH`): new game is not favorite in `/games`, `/games/{slug}` and `/games/overview`; PUT true shows true in all three, PUT false clears it; unknown slug 404; favorite visible to a second device (`_device_auth`); deleting and re-adding a game resets it; store-level `set_game_favorite` round trip; migration from a v38 DB adds the column defaulting 0.
- [ ] 6. Docs: src/docs/ARCHITECTURE.md lists `PUT /games/{slug}/favorite` and the `games.favorite` column (schema v39); CLAUDE.md GUI rule line for favorites (global, server-stored).

## Checklist
Schema bump: yes (v39). New IPC channel (+ emusync.d.ts): no. New CLI subcommand: no. Config/data file change: no.

## Not in this plan
- Per-device favorites (user chose global, 2026-12-06).
- Tags/collections.
- Frontend steps: added by fplan/merge.

## Log
- 2026-12-06 bplan: 6 steps written
