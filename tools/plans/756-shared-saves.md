# Plan: #756 Let multiple games share one save

Issue: #756
Branch: feature/756-shared-saves
PR: none
Status: planned
Fix attempts: 0

## Goal
Linked games on the same console resolve to one server save/state timeline, lock and conflict record, while each game keeps its own local save path.

## Design Alignment
- **Backend Pattern**: Server-side owner resolution, like the `owner_col` blob core (#737): every existing store blob/lock/baseline/conflict method keeps taking an owner value; the API passes the group root instead of the requested slug. No CLI or SyncClient change: clients keep calling their own slug and writing their own `save_path`.
- **Recommendations**: Flat groups only (a member always points at the root, never at another member), so resolution is one column read. A game already in a group must unlink before linking elsewhere (400), which keeps link/unlink free of merge logic.

## Steps
- [ ] 1. Schema v40: nullable `games.save_owner TEXT NOT NULL DEFAULT ''` ('' = own timeline; otherwise the root slug). Plain column, no FK (root deletion is handled in step 4, an FK SET NULL would silently orphan members' saves).
  - Files: src/server/store/schema.py, src/server/store/models.py, src/server/store/games.py
  - Reuses: v39 favorite pattern (`_try(conn, "ALTER TABLE games ADD COLUMN ...")`, `Game.favorite` default, `list_games`/`get_game` SELECT literals + `_game`), api/games.py `_game_dict` gains `save_owner`.
  - New: none beyond the column.
- [ ] 2. Store `save_owner(slug) -> str`: the root slug, or `slug` when unlinked/unknown. `games_overview` joins `locks` and the `last_push` subquery on `COALESCE(NULLIF(g.save_owner,''), g.slug)` and returns `save_owner`.
  - Files: src/server/store/games.py
  - Reuses: existing `games_overview` query.
  - New: `save_owner` - one-column read used by every resolving route; no existing lookup returns it.
- [ ] 3. Resolve in the API. `api/blobs.py`: in `_pull`, `_push`, `_meta`, `_sync_baseline`, `_history`, `_restore` replace `slug` with `store.save_owner(slug)` when `not kind.console` (keep the 404 check on the requested slug). `get_game_integrity` resolves too; `list_integrity`/`_damaged_summary` stay keyed by the root (members just show no badge - see Not in this plan). `api/locks.py` acquire/release/get and `api/conflicts.py` report/check routes pass the resolved slug to the store; event-log and activity labels keep the requested slug.
  - Files: src/server/api/blobs.py, src/server/api/locks.py, src/server/api/conflicts.py
  - Reuses: all existing `_BlobKind` handlers and store methods unchanged.
  - New: none.
- [ ] 4. Store `link_save(slug, target, keep)` and `unlink_save(slug)` in a new mixin module `store/save_links.py` (games.py is near the 300-line limit), mixed into `Store`.
  - link: ValueError (API 400) if slug == target, consoles differ, the console's `console_defs.shared_memcard` is set (match `console_defs.key` against `games.console`; verify which form `games.console` holds), or `slug` already has a `save_owner` or members. root = `save_owner(target)`. For each of `saves`, `states`: if slug has a current generation, copy it onto root (`_push_blob(table, root, row.device_id, path.read_bytes())`, the same move `_restore_blob` makes); if `keep == "target"` and root had a current generation before, re-push that one after (`_restore_blob(table, root, prior_id)`) so it stays newest and the slug's save sits in history. Copy slug's `save_sync_baseline` rows to root with INSERT OR IGNORE (a device whose local file matches its old baseline then pulls the kept save instead of seeing a false conflict). Set `save_owner = root`. One commit.
  - unlink, slug is a member: copy root's current save/state generation onto slug's own history (`_push_blob`), copy root's baseline rows to slug (INSERT OR REPLACE: hash equals the copied current), clear `save_owner`.
  - unlink, slug is a root with members: new root = first member by name; copy slug's current generations + baselines onto it as above, point the remaining members at it, clear its `save_owner`. The old root keeps its full history.
  - `remove_game` calls `unlink_save(slug)` first when the game is a root, so deleting a root never strands members.
  - Files: src/server/store/save_links.py (new), src/server/store/__init__.py, src/server/store/games.py (`remove_game`)
  - Reuses: blobs.py `_newest_row`, `_blob_path`, `_push_blob`, `_restore_blob`, `_set_baseline`; locks/conflicts untouched.
  - New: `link_save`/`unlink_save` - no existing method moves generations between owners.
- [ ] 5. Routes in api/games.py: `PUT /games/{slug}/save-link` body `SaveLinkRequest(target: str = "", keep: str = "self")` -> 404 unknown slug/target, 400 on ValueError or `keep` not in self/target, returns updated `_game_dict`; `DELETE /games/{slug}/save-link` -> 404 unknown, 400 if not linked and no members, returns `_game_dict`. Activity log line for each.
  - Files: src/server/api/games.py
  - Reuses: `set_favorite` route shape, `_game_dict`, `_print_activity`.
  - New: two routes - linking has no existing endpoint (`PUT /games/{slug}` requires name and renames).
- [ ] 6. Tests (new src/tests/test_save_links.py, real SQLite, `client` fixture + `AUTH` as in test_integration.py): link happy path; 400 cross-console, shared-memcard console, self-link, already-linked; 404 unknown target; push via member A then pull via member B returns the same hash and B's baseline is set on the root; history/restore through a member hit the root; lock acquired via A makes B report locked (and 409 on acquire from another device); keep=self and keep=target with both sides saved (current hash + the other in history); unlink of a member and of a root leave both with a current save; deleting a root keeps members' save; overview `locked`/`last_push`/`save_owner` for members.
  - Files: src/tests/test_save_links.py
- [ ] 7. Docs: CLAUDE.md Saves/sync rule (one line: `games.save_owner` v40, resolve via `store.save_owner` in API only, flat groups, never on shared-memcard consoles); ARCHITECTURE.md new routes; backend-design-guide owner-resolution note.
  - Files: CLAUDE.md, src/docs/ARCHITECTURE.md, .claude/backend-design-guide.md

## Checklist
Schema bump: yes (v40). New IPC channel (+ emusync.d.ts): no. New CLI subcommand: no. Config/data file change: no.

## Not in this plan
- GUI (fplan): link picker in GameConfig, api.ts calls.
- Integrity badge for members in the library-wide sweep (root only); add if users notice.
- Linking groups to groups (unlink first).

## Log
- 2026-12-06 bplan: written
