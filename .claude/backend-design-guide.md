# Backend design guide

Patterns the Python side actually uses (server/, cli/, emusync.py). Compress past 100 lines by merging, never by dropping a rule.

## Layout and ownership
- `src/server/api/*.py` = one `APIRouter` per domain; `_core.py` holds shared deps (`_auth`, `_get_store`, `_print_activity`). Routes stay thin: authenticate, call a Store method, return dicts.
- `src/server/store/*.py` = one mixin per table-group, mixed into `Store`, operating on `self._conn`. Shared helpers (e.g. `upsert_console_for_game`, `saves_path_to_states`) live in the mixin module and are re-exported by `src/server/store/__init__.py`.
- `src/server/store/models.py` = row-shaped dataclasses, one field per column, defaults for everything added after the original table.
- `src/cli/*.py` = Click, one module per command group. A CLI command that shows server state goes through the HTTP client (`_client()`), never a local Store - the local DB is not the server's on a paired device.

## Store conventions
- SQL is written inline with the full column list in both `INSERT` and `SELECT`; there is no generated-SQL helper. Adding a column means editing every one of those literals for that table (`set_*`, `get_*`, `list_*`).
- Insert-or-ignore for records, explicit `update_*` for renames. Fill-only-blank semantics for inferred fields so a later save/state update cannot blank a hand-edited value.
- List/dict payloads in SQLite use a JSON TEXT column with a `NOT NULL DEFAULT` and `json.dumps`/`json.loads` at the boundary (`standalone_emulators.dirs_json`). Never a comma-joined string.
- Only PS2/DC/GC/PSP/3DS use the shared memcard tables; that set is DB-backed `console_defs`, never hardcoded.

## Schema evolution
1. add the table/column to `_SCHEMA` (fresh DB), 2. bump `_SCHEMA_VERSION`, 3. add an `if from_version < N:` block with `_try(conn, "ALTER TABLE ...")`, 4. keep the trailing `PRAGMA user_version = _SCHEMA_VERSION`. Never rename or drop a column; `no such column` means delete `emusync.db`. Never reuse a schema number a deployed (even closed or unmerged) branch may have stamped: a database already at N skips an `if from_version < N` block, so rebase onto the next free number (#647).

## API conventions
- Request bodies are pydantic `BaseModel`s with every field defaulted, so an old client still validates. A PUT that edits a record replaces the whole field set; fields that must survive a blank request are handled explicitly (preserve-if-empty), and the docstring says which behavior applies. New list fields on such a PUT are `Optional[list[str]] = None` and `None` means preserve (`model_dump(exclude_none=True)`), so an older client cannot blank them. Scalars that an old client would reset follow the same rule (`rom_size: Optional[int] = None`, #731).
- Errors are `HTTPException` with a short human sentence. Auth for "this device only" edits compares `target_device_id != device_id`.

## Backwards compatibility
Additive is allowed (new column with default, new defaulted request field, new optional key). Renames/removals are breaking: +2 difficulty, transitional path required. Old servers ignore unknown request keys, so new fields must be harmless when dropped.

## Tests
`src/tests/test_integration.py` style: real SQLite, no mocks, `client` fixture, `AUTH` headers (`Bearer <pin>`, `X-Device-ID`, `X-Device-Name`), `EMUSYNC_CONFIG_DIR` isolation, blank PIN means `init(Store(tmpdir), "")`. New API route gets happy path plus its main error; new Store method and every bug fix get a regression test.

## Cross-device requests
Device-to-device asks reuse `rom_pull_requests` (server-brokered, `kind` column picks the behavior, status `pending/fulfilled/failed`) instead of new tables. Fulfilment logic lives in one Python function called by the sync-daemon drain and by a CLI command for GUI-approved cases.
- Archive extraction: always via sync_client._safe_extract_tar (never raw extractall). Upload filenames: reduce to basename, 400 on empty/./..
- Post-delivery side effects (e.g. recording a pull baseline): attach a `BackgroundTask` to the `FileResponse` so it runs only after the body is fully sent; never before the response (#715). Whole-file downloads go to `<dest>.part` then `os.replace`.
- ROM identity across devices (#731): casefolded basename + `game_devices.rom_size`, same console; size 0 never matches, >1 hit never matches. Dedup happens in `POST /games` (the single creation choke point); fuzzy matches are proposed, never auto-persisted.
- Blob format (#739): one codec, `server/blob_tree.py` (envelope format 3, tar with a leading JSON manifest). Hashes come from the manifest (`verify_blob`/`content_hash`; single file = its sha256, folder = manifest hash), never `hashlib.sha256(file_bytes)` on a stored blob (#734). One-time stored-blob rewrites are schema-gated, keep originals aside and back up the DB first.
- Blob store core (#737): helpers in `store/blobs.py` (`_newest_row`, `_push_blob_file`, `_prune_history`, `_list_blob_history`, `_restore_blob`, `_classify_blob`) take an `owner_col` (`game_slug` default, `console_key` for `console_save_history`); baselines (`_set_baseline`/`_get_baseline`) and conflicts (`_add_conflict`) likewise. API routes for a new blob family are a `_BlobKind` in `api/blobs.py`, not new handlers; `SyncClient` save paths go through `_pull_slot`/`_push_slot`.
- Shared save groups (#756): `games.save_owner` ('' = own); routes resolve `store.save_owner(slug)` before calling unchanged blob/lock/baseline/conflict store methods. Clients never resolve. Groups are flat (members point at the root).
- PC console (#759): a ROM-less console reuses `game_devices` (`rom_path` = executable, `save_path` file/folder); the device PUT skips `upsert_console_for_game` for it. No new tables for non-emulated games.
