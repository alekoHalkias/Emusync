# EmuSync Testing Guide

## Test Philosophy
- No mocks, real SQLite only. Use `tmp_path` for filesystem operations.
- Unit tests for pure functions (detect.py helpers, store methods).
- Integration tests for API routes (client fixture, real FastAPI app).
- CLI-level tests that need sockets use the `live_server` fixture.

## Fixtures (conftest.py)
- `client`: fresh Store + FastAPI app + AsyncClient (default PIN="test-master-pin")
- `make_client`: factory for custom data_dir or blank PIN
- `live_server`: real uvicorn server on free port, blank PIN

## Patterns

### Unit tests (pure functions, filesystem helpers)
```python
from cli.detect import _some_helper
def test_some_helper(tmp_path):
    (tmp_path / "sub/file.txt").write_text("data")
    assert _some_helper(str(tmp_path)) == expected
```
Use `tmp_path` for file/directory setup. Use `monkeypatch` to replace environment-dependent calls (Path.home, subprocess, os.path.exists).

### Integration tests (API routes)
```python
@pytest.mark.asyncio
async def test_route(client):
    r = await client.post("/route", json={"key": "val"}, headers=AUTH)
    assert r.status_code == 200
```

### CLI tests needing real sockets
```python
def test_cli_command(live_server):
    # Uses real HTTP client against live_server["host"]:live_server["port"]
```

## Test File Naming
`test_<module>_<feature>.py` — mirrors the module under test. One file per logical area.

## Reuse Strategy
Extend existing test files when the test touches code already covered there. Create new files only when the coverage area is distinct (e.g., scanner logic gets its own file since no existing test covers detect.py scanning).

## Console rows (#629)
Console/extra-folder API cases go in `test_devices.py` after the #539 tests and drive `PUT /games/{slug}/device` -> `GET /devices/{id}/consoles` via `_seed_console`. Migration cases build a minimal old-shaped table and call `schema._migrate(conn, from_version=N)` (see `test_v9_to_v10_migration`). GUI logic: `make test-gui`, plus a manual run for anything visual.

## Electron main / renderer-only changes
Logic is tested with vitest (`make test-gui`, #769): `*.test.ts(x)` next to the module, real temporary files. Keep logic that touches user files in a module importing only `node:*`. There is no harness for a running main process; such changes are also verified by both `tsc` projects, `make lint`, and a written manual script in the plan's Testing section (real files in a temp folder, a dev server, no mocks). Put server-visible behavior in a Python integration test whenever the logic can live server-side.

### Multi-device API tests
Use `_device_auth(device_id, name)` from conftest.py as a second paired identity against the same `client`; assert per-device views (e.g. cross-device lookups exclude the caller).

### Network-dependent lookups (#656)
Give the module a path constant for the OS source (e.g. `server.arp._ARP_PATH`) and monkeypatch it to a tmp file of real-format sample text; real parsing and real SQLite run, no mocks. Platform-specific subprocess fallbacks are noted in the PR, not tested.

### Fake network share
Share-dependent code (marker file, ROM copy) is tested against a `tmp_path` directory holding `.emusync-share-id`; no mount mocking. Daemon/CLI fulfilment functions run against `live_server` with a real `SyncClient`.
- Client-side download failure paths (no mocks): serve bytes from a stdlib `http.server` thread and point a real `SyncClient` at it; call route helpers like `_pull` directly to assert state before/after `resp.background()` (#715).

### ROM identity / file-search helpers (#731)
Write real files of controlled size in `tmp_path` (`write_bytes(b"\0" * n)`) and assert unique-hit / ambiguous / size-mismatch / size-0 cases. CLI fallbacks that need server data take the fetched row as an argument (pure helper) so they are tested like `_resolve_launch_command` with a `SimpleNamespace` gd. When a route's response shape grows, update any exact key-set assertion in the same PR.

### Blob-core refactors (#737)
When a store core is generalized (owner column), the existing per-feature suites (`test_saves`, `test_console_memcard`, `test_state_sync`) are the regression net: they must pass unchanged, and tests that assert retired internals (e.g. a live-slot file path) are rewritten, not deleted. Backfill migrations are tested by building the old-shaped row plus blob file under `tmp_path`, calling `schema._migrate(conn, from_version=N, blob_dir)` twice (idempotence), and comparing pulled bytes and hash before and after.

### Shell launcher (#741)
`src/emusync` is tested by copying it into a `tmp_path` checkout layout and running it with `bash` under a PATH whose `python3` (and the venv's `bin/python`) are small sh stubs that exec `sys.executable` or fail on cue. Assert exit code, stdout marker from a stub `emusync.py`, and stderr text. Skip on Windows.

### Blob format changes (#739)
Tests build wire blobs through the real codec, never hand-written bytes: `conftest.tree(data)` gives a single-file blob and `raw_env` returns the same, so a format change touches one helper. Packing must be deterministic (mtime/uid 0) so pulled bytes compare equal. Conversion migrations follow the #737 backfill pattern plus: originals kept aside, DB backup present, hashes remapped in rows, baselines and conflicts together.

### Electron main data-loss helpers (#753)
New helpers use vitest (#769). The existing pytest Node driver below stays for `moveSaves.ts`.
A main-process helper that moves user files lives in its own module importing only `node:*` builtins, so pytest can run it with `node` (type stripping, skip below Node 22.18) on real `tmp_path` files via a short inline ESM driver; assert bytes, source removal and never-overwrite. Everything else main/renderer stays tsc + lint + manual script.

### Additive response fields (#755)
A new field on an existing payload is asserted on every route that returns it (list, get, overview) plus a second-device read when the value is meant to be shared; check no exact key-set assertion covers that payload before adding it.

### Server-side resolution (#756)
When routes start resolving a slug to another owner, the existing per-route suites must pass unchanged; new tests drive each resolved route through the alias slug and assert against the owner slug, plus one CLI `live_server` case proving the client writes its own local path.

## Launch helper stubs (#759)
Tests stub `run_mod._launch_and_wait` with lambdas; when its signature grows, update every stub (grep `_launch_and_wait` in src/tests) in the same step. Pure launch helpers (`_launch_cwd`) get plain unit tests in test_run_reconcile.py.

### Protocol mismatch (#770)
Both sides run in one test process, so patch `PROTOCOL_VERSION` in `server.api._core` (server) or `server.sync_client` (client) to simulate a mismatch.
