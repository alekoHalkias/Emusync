# Merged Plan: #756 Let multiple games share one save

Source plans: tools/plans/756-shared-saves-frontend.md (removed after merge), tools/plans/756-shared-saves.md (bplan)
Issue: #756
Branch: feature/756-shared-saves
PR: #758
Status: implementing
Fix attempts: 0

## Goal
Linked games on the same console resolve to one server save/state timeline, lock and conflict record while each keeps its own local save path, and game settings can link and unlink them.

## Design Alignment
- **Backend Pattern**: API-layer owner resolution (`games.save_owner`, `store.save_owner`) over unchanged store blob/lock/baseline/conflict methods; CLI unchanged; flat groups.
- **Visual Pattern**: one input-group in GameConfig's Advanced section (`game-config/SharedSavePanel.tsx`), applied immediately like the favorite star; keep-which-save Modal shaped like EmulatorSwitchModal.

## Steps
- [x] 1. Schema v40: `games.save_owner TEXT NOT NULL DEFAULT ''` ('' = own timeline; otherwise the root slug). Plain column, no FK (root deletion is handled in step 4, an FK SET NULL would silently orphan members' saves).
  - Files: src/server/store/schema.py, src/server/store/models.py, src/server/store/games.py
  - Reuses: v39 favorite pattern (`_try(conn, "ALTER TABLE games ADD COLUMN ...")`, `Game.favorite` default, `list_games`/`get_game` SELECT literals + `_game`), api/games.py `_game_dict` gains `save_owner`.
  - New: none beyond the column.
- [x] 2. Store `save_owner(slug) -> str`: the root slug, or `slug` when unlinked/unknown. `games_overview` joins `locks` and the `last_push` subquery on `COALESCE(NULLIF(g.save_owner,''), g.slug)` and returns `save_owner`.
  - Files: src/server/store/games.py
  - Reuses: existing `games_overview` query.
  - New: `save_owner` - one-column read used by every resolving route; no existing lookup returns it.
- [x] 3. Resolve in the API. `api/blobs.py`: in `_pull`, `_push`, `_meta`, `_sync_baseline`, `_history`, `_restore` replace `slug` with `store.save_owner(slug)` when `not kind.console` (keep the 404 check on the requested slug). `get_game_integrity` resolves too; `list_integrity`/`_damaged_summary` stay keyed by the root (members just show no badge - see Not in this plan). `api/locks.py` acquire/release/get and `api/conflicts.py` report/check routes pass the resolved slug to the store; event-log and activity labels keep the requested slug.
  - Files: src/server/api/blobs.py, src/server/api/locks.py, src/server/api/conflicts.py
  - Reuses: all existing `_BlobKind` handlers and store methods unchanged.
  - New: none.
- [x] 4. Store `link_save(slug, target, keep)` and `unlink_save(slug)` in a new mixin module `store/save_links.py` (games.py is near the 300-line limit), mixed into `Store`.
  - link: ValueError (API 400) if slug == target, consoles differ, the console's `console_defs.shared_memcard` is set (match `console_defs.key` against `games.console`; verify which form `games.console` holds), or `slug` already has a `save_owner` or members. root = `save_owner(target)`. For each of `saves`, `states`: if slug has a current generation, copy it onto root (`_push_blob(table, root, row.device_id, path.read_bytes())`, the same move `_restore_blob` makes); if `keep == "target"` and root had a current generation before, re-push that one after (`_restore_blob(table, root, prior_id)`) so it stays newest and the slug's save sits in history. Copy slug's `save_sync_baseline` rows to root with INSERT OR IGNORE (a device whose local file matches its old baseline then pulls the kept save instead of seeing a false conflict). Set `save_owner = root`. One commit.
  - unlink, slug is a member: copy root's current save/state generation onto slug's own history (`_push_blob`), copy root's baseline rows to slug (INSERT OR REPLACE: hash equals the copied current), clear `save_owner`.
  - unlink, slug is a root with members: new root = first member by name; copy slug's current generations + baselines onto it as above, point the remaining members at it, clear its `save_owner`. The old root keeps its full history.
  - `remove_game` calls `unlink_save(slug)` first when the game is a root, so deleting a root never strands members.
  - Files: src/server/store/save_links.py (new), src/server/store/__init__.py, src/server/store/games.py (`remove_game`)
  - Reuses: blobs.py `_newest_row`, `_blob_path`, `_push_blob`, `_restore_blob`, `_set_baseline`; locks/conflicts untouched.
  - New: `link_save`/`unlink_save` - no existing method moves generations between owners.
- [x] 5. Routes in api/games.py: `PUT /games/{slug}/save-link` body `SaveLinkRequest(target: str = "", keep: str = "self")` -> 404 unknown slug/target, 400 on ValueError or `keep` not in self/target, returns updated `_game_dict`; `DELETE /games/{slug}/save-link` -> 404 unknown, 400 if not linked and no members, returns `_game_dict`. Activity log line for each.
  - Files: src/server/api/games.py
  - Reuses: `set_favorite` route shape, `_game_dict`, `_print_activity`.
  - New: two routes - linking has no existing endpoint (`PUT /games/{slug}` requires name and renames).
- [x] 6. Tests (see ## Testing; new src/tests/test_save_links.py, real SQLite, `client` fixture + `AUTH` as in test_integration.py): link happy path; 400 cross-console, shared-memcard console, self-link, already-linked; 404 unknown target; push via member A then pull via member B returns the same hash and B's baseline is set on the root; history/restore through a member hit the root; lock acquired via A makes B report locked (and 409 on acquire from another device); keep=self and keep=target with both sides saved (current hash + the other in history); unlink of a member and of a root leave both with a current save; deleting a root keeps members' save; overview `locked`/`last_push`/`save_owner` for members.
  - Files: src/tests/test_save_links.py
- [x] 7. api.ts: `Game.save_owner?: string` and `GameOverview.save_owner?: string` (absent on older servers); `linkSave(slug, target, keep: "self" | "target")` -> `PUT /games/{slug}/save-link`; `unlinkSave(slug)` -> `DELETE /games/{slug}/save-link`.
  - Files: src/gui/renderer/src/api.ts
  - Reuses: `setFavorite` shape, `_fetch`.
  - New: two wrappers - new routes.
- [x] 8. `SharedSavePanel` ({ slug, console }): loads `listGames()`; group root = `save_owner || slug`; shows "Shares save with: <names>" plus an Unlink button when this game is in a group (root or member); otherwise a select of same-console games (excluding itself; members shown under their root, linking to any member targets the group) and a Link button. On Link: `getSaveMeta(slug)` and `getSaveMeta(target)`; if both return a hash, open the keep modal (this game's save / the other game's save, the other is kept in history), else `linkSave(slug, target, "self")`. Errors (server 400 text) go in the status line; reloads the list after each action.
  - Files: src/gui/renderer/src/components/game-config/SharedSavePanel.tsx (new)
  - Reuses: `listGames`, `getSaveMeta`, `Modal`, `EmulatorSwitchModal` layout, `input-group` + status-line patterns.
  - New: panel - no existing component edits cross-game links.
- [x] 9. Render `<SharedSavePanel slug={slug!} console={gameConsole} />` in GameConfig's Advanced section when `!isNew && !sharedLayout && gameConsole`.
  - Files: src/gui/renderer/src/components/GameConfig.tsx
  - Reuses: existing `sharedLayout`, `gameConsole`.
- [x] 10. Docs: CLAUDE.md (Saves/sync rule: `games.save_owner` v40, resolve only in the API via `store.save_owner`, flat groups, never on shared-memcard consoles; GUI line for SharedSavePanel), src/docs/ARCHITECTURE.md (save-link routes, SharedSavePanel), backend-design-guide already updated.
  - Files: CLAUDE.md, src/docs/ARCHITECTURE.md

## Review fixes
Findings: review of #758 (2 correctness nits).
- [ ] R1. `PUT /games/{slug}`: when `req.console` differs from the stored console and the game is in a save group (member or root), call `store.unlink_save(slug)` before `update_game_console`, so a group never spans consoles. Test in test_save_links.py.
  - Files: src/server/api/games.py, src/tests/test_save_links.py
  - Reuses: `unlink_save`.
- [ ] R2. `api.ts` `_fetch` takes an optional `timeoutMs` (default 5000); `linkSave`/`unlinkSave` pass 120000 because the server copies the current save/state blobs.
  - Files: src/gui/renderer/src/api.ts
  - Reuses: `_fetch`.

## Testing
- **Test File**: src/tests/test_save_links.py (new; distinct area). Helpers reused: conftest `client`, `AUTH`, `_device_auth`, `tree`; `live_server` + `_device_client`/`_write_cfg` pattern from test_manual_transfer_cli.py; v39 migration test shape from test_favorites.py. Existing suites test_saves, test_state_sync, test_locks, test_conflict_check, test_games, test_favorites must pass unchanged (regression net for the resolution change).
- **Test Cases**:
  - link happy path: `PUT /games/b/save-link {target: a}` -> 200, `save_owner == "a"` on GET game, list, overview, and from a second device.
  - round trip: push via a, `GET /games/b/save` returns the same bytes/hash; b's device baseline is set (conflict check via b reports no conflict).
  - states: push state via b, pull state via a.
  - history/restore via member: `GET /games/b/save/history` equals a's; restore through b changes a's current.
  - group lock: device 1 locks a; device 2 `POST /games/b/lock` -> 409, `GET /games/b/lock` shows device 1; overview marks b locked.
  - keep=self / keep=target with both saved: current hash is the chosen one, the other hash is in the group history.
  - unlink member: b gets its own current equal to the shared one, a keeps its timeline; later pushes diverge.
  - unlink root: a member becomes root and keeps the current save; the remaining member follows it.
  - delete root game: member still pulls its save.
  - CLI: `game pull-save b <path>` against live_server after a push via a writes a's bytes to b's own path.
  - migration: `schema._migrate(conn, from_version=39)` adds `save_owner` default ''.
- **Edge Cases**:
  - 400: different consoles, shared-memcard console (seeded console_defs), self-link, slug already linked, `keep` not self/target; unlink of an unlinked game.
  - 404: unknown slug or target on link/unlink.
  - link where only the target has a save (no copy, no extra generation) and where only the slug has one (copied onto the root).
  - target is itself a member: link resolves to its root (flat groups).
- **Integration Points**:
  - `api/blobs.py` `_BlobKind` handlers, `api/locks.py`, `api/conflicts.py` resolving through `store.save_owner`.
  - `games_overview` COALESCE joins (locked, last_push).
  - `remove_game` promoting a member before deletion.

## Checklist
Schema bump: yes (v40). New IPC channel (+ emusync.d.ts): no. New CLI subcommand: no. Config/data file change: no.

## Conflicts resolved
- CLAUDE.md, src/docs/ARCHITECTURE.md: both plans had a docs step; merged into step 10.
- API contract: frontend `linkSave`/`unlinkSave`/`save_owner` match bplan routes (`PUT`/`DELETE /games/{slug}/save-link`, body `target`, `keep` self/target); no change needed.
- Ordering: backend steps 1-6 (schema, store, API, tests) before frontend steps 7-9.

## Unresolved conflicts
- none

## Not in this plan
- Integrity badge for members in the library-wide sweep (root only).
- Linking groups to groups (unlink first).
- Library-card "linked" badge.
- Renderer tests (no harness); behavior covered by backend route tests.

## Log
- 2026-12-06 bplan + fplan written, merged
