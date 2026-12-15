# Plan: #770 Check that server and client versions are compatible

Issue: #770
Branch: feature/770-version-check
PR: none
Status: implemented
Fix attempts: 0
Difficulty: 3 (initial 3)

## Goal
A server and client with different protocol versions never push or pull, and the user is told which side to update.

## Design Alignment
- **Backend Pattern**: one integer, compared for equality. No semver, negotiation or setting.
- **Definition**: `src/shared/protocol.json`, read by Python and TypeScript (same approach as `retroarch_paths.json`), so the sides cannot drift.
- **New client, old server**: an httpx request hook in `SyncClient` checks `/health` before the client's first other request. Every caller is covered (run, daemon, watcher, manual push/pull, mods, ROMs), including those that never call `health()`. Only a match is remembered, so a long-running daemon recovers once the other side is updated.
- **Old client, new server**: clients send `X-EmuSync-Protocol`; `_auth` answers 426 when it differs. This covers long-lived clients and the GUI too.
- **No version** (from either side) means version 1.
- **Network failure**: stays a plain connection error, or `health() == False`; never a mismatch.
- `ProtocolMismatch` subclasses `httpx.HTTPError`, so the #717 offline fallback in `run` also catches it.

## Steps
- [x] 1. Version constant, `/health` field and the 426 check
  - Files: src/shared/protocol.json, src/server/protocol.py, src/server/api/_core.py
  - Reuses: `_auth`, the header pattern there
  - New: `server/protocol.py` (constant and message) - needed by both the API and the client
- [x] 2. Client check in `SyncClient`, shown by the CLI
  - Files: src/server/sync_client.py, src/cli/root.py, src/cli/run.py, src/cli/run_offline.py, CLAUDE.md
  - Reuses: `health()`, `_run_offline`, `_notify`
  - New: `ProtocolMismatch` - callers must tell it apart from an unreachable server; one handler in the root group turns it into a normal CLI error
- [x] 3. GUI: send the header, show the mismatch in the existing status button and connect errors
  - Files: src/gui/renderer/src/api.ts, ServerStatusButton.tsx, Setup.tsx, electron/config-store.ts, electron/emulator/console-defs.ts, tsconfig.web.json
  - Reuses: the status label/dot and existing error texts; `loadServerCfg().authHeaders`
- [x] 4. Tests: src/tests/test_protocol_version.py with `live_server` and real `SyncClient`s: match, newer server, newer client, missing version both ways, network failure, offline launch with no push or pull. No mocks.
- [x] 5. Docs: one CLAUDE.md rule; the rest is listed in the handoff.

## Checklist
Schema bump: no. New IPC channel (+ emusync.d.ts): no. New CLI subcommand: no. Config/data file change: no.

## Not in this plan
- Automatic updating, supporting more than one version at a time.
- A game never launched online on this device has no cached config, so it cannot launch offline (existing limit).

## Log
Step 4: test_auth.py::test_health asserted the exact `/health` body, updated for the new field. Each check was disabled in turn to confirm the new tests fail without it.
