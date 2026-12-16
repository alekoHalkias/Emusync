# EmuSync — gotchas

One-line rules live in CLAUDE.md; this is the "why". Read the entry for the area you're touching. History: `git log`/`git blame` and the issue numbers.

## Sync correctness

**Conflict = both sides moved past this device's baseline (#460, #481).** A plain local≠server hash is also true for routine catch-up (A pushes, B's untouched copy differs). `save_sync_baseline` / `console_save_sync_baseline` store the hash each device last agreed on; conflict requires `local != baseline AND server != baseline`. No baseline → old always-check behavior. Baselines are written server-side by the push/pull handlers in `server/api/blobs.py` (saves + memcards, never states), so every caller gets them. Separate table, not a `game_devices` column, because `set_game_device` does `INSERT OR REPLACE` and would wipe it. `_reconcile_save` is generic over its client — `_MemcardClient` just supplies real baseline data.

**Blob format (#478, #738, #739).** Every save/state/memcard/mod/rom-folder blob = `b"ES1\0"` + format byte + payload. Since #739 the only format written or read by clients and the upload routes is `3`: an uncompressed tar whose first member `.emusync-manifest.json` lists `path`, `size`, `sha256` per file (`kind: "file"` = one unnamed entry stored as `.emusync-file`; `kind: "dir"` = relative POSIX paths). All of it lives in `server/blob_tree.py`; every reader (`_walk`) checks each member against the manifest and rejects links, unsafe paths, extra or missing members. Never add a byte-sniffer. **Hash rule**: a single file hashes to its plain sha256 (as before #739, so GUI `files:getFileHash` and every single-file baseline stayed valid); a folder hashes to sha256 of the compact JSON `[[path,size,sha256],...]`, independent of tar framing and mtimes. Never hash blob bytes: hashing the wire framing once changed every stored hash and turned #460 into a false-conflict storm on every game. Generation `size` is content bytes (`manifest_size`): tar pads small saves to 10 KB, which would trip the #213/#285 shrink guards if file size were compared. Uncompressed on purpose (rom folders are incompressible and gzip on GBs is slow); states take more disk than the old tar.gz. Empty subfolders are not recorded. Formats `0` raw / `1` tar / `2` tar.gz survive only for the one-time conversions: v36 (#738) enveloped pre-#478 files using the only sniffer, `sync_client._legacy_format`; v38 (`store/tree_migration.py`) rewrites every blob as format 3, backs up the DB to `emusync.db.pre-v38`, copies each original to `blobs/.pre-v38/<table>/` before replacing it, rewrites folder rows' hashes and remaps baselines and conflicts holding the old hash for the same owner (otherwise every device's first reconcile is a conflict). Neither backup is deleted automatically; remove them by hand once all devices sync. Server first: an old client's upload gets 400, its pull raises. A bare `rom-folder` tar from GUI `rom:push` (`tar -cf`) is extracted as a tar by kind in `cli/transfer.py`, never sniffed. `CardFormatMismatch` stays (#718): a folder card against a `file` blob is a layout difference no format removes.

**GUI manual push/pull shells out to the CLI (#479).** `gui/electron/sync/{save,state,memcard}.ts` spawn `emusync game push-save|pull-save|push-state|pull-state <slug> <path>` / `emusync console push-memcard|pull-memcard <key> <path>`; exit `0` ok, `2` nothing on server (`pulled:false`, not an error), else error. No TS tar/envelope logic — extend a CLI subcommand instead. Memcard goes through `_MemcardClient` so GC gets the card-format check (#428).

**Post-game push safety.** `_save_is_safe_to_push` refuses a 0-byte save or one that shrank below 50% of the server copy. Integrity sweep uses the same `_SHRINK_FLOOR`. The same guard runs before a launch (#781): the broken save used to be refused after the game and then pushed by the next launch. Now the server's save is pulled and the broken one kept as `.bak`; a save made smaller on purpose needs a manual push. If the server's size can't be read after a game, nothing is pushed, since an unknown size would switch the guard off.

**IGDB metadata endpoint.** `GET /games/{slug}/metadata` fetches and caches metadata from IGDB. Auto‑fetch is enabled by default and can be disabled via `auto_fetch_metadata` config. The endpoint returns cached data if present or fetches from IGDB if allowed.

**Manual override.** The client can request a fresh fetch by including `force=true` query parameter; the server will ignore the cache and store the new result. This is useful when the cached data is stale or incorrect.


**Health retries are opt-in (#458).** One missed `/health` used to send the whole session down the silent offline path. `health(retries=N)` defaults to 0; only `cli/run.py`'s pre-launch check passes `retries=2` (and warns if it still goes offline). Don't add retries to one-shot callers — latency only.

**Lock heartbeat ≤120s (#458).** A headless `emusync run` (Steam Deck Gaming Mode, no GUI `/whoami` pings) is only "online" via its lock re-acquire. `_HEARTBEAT_INTERVAL_SECONDS` is capped at 120s, under `OFFLINE_TIMEOUT_SECONDS` (5 min) plus the monitor's 30s poll; otherwise the lock gets force-released mid-game and another device races in. `tests/test_lock_heartbeat_interval.py` asserts it — change both together.

**Duplicate-launch guard.** If the lock is already held, `_show_game_running_popup` exits; fallback chain `notify-send` → `zenity` → `kdialog` → `xmessage` → tkinter.

## Shared-save-layout consoles (PS2 / DC / GC / PSP / 3DS)

**Single source of truth is `shared_memcard`/`shared_state` on each console dict in `cli/consoles_data.py` (#490).** Seeds `console_defs` columns, served via `/console-defs` as `sharedMemcard`/`sharedState`. Consumers: `run_ps2.py` derives its sets from `consoles_data.py` at import (no network); `scan.ts` reads `rt.cachedConsoleDefs`; `console-import/helpers.ts` reads a cache `App.tsx` fills from `emulator.consoles()`. The three old hardcoded copies had drifted (`"gc"` vs `"gamecube"`). New shared console = one flag.

**Never treat these saves as per-game.** Sync as one console card via `/consoles/{key}/memcard` + `_MemcardClient`. Card paths (first existing candidate): PS2 `memcards/Mcd001.ps2`; DC `saves/vmu_save_A1.bin` (A1 only); GC Dolphin `User/GC`; PSP `PPSSPP/PSP/SAVEDATA`; 3DS (Azahar) `sdmc/Nintendo 3DS/<ID0>/<ID1>/title` (probe existing hash dirs, else all-zeros). **States are separate:** only PS2 shares states (serial-named `sstates/`, filtered by `_ps2_state_serial_prefix`); others are per-game; 3DS states not synced (#418).

**Shared code, parallel tables (#737).** The card's current copy is the newest `console_save_history` row (#480); `console_saves` is retired: nothing writes it, v35 (`schema._backfill_console_cards`) copies any pre-#480 card that only lived there into history (idempotent, skips a missing blob file), and the table/file are left in place. Push, pull, prune, restore, integrity (`integrity_for_console`, not part of `sweep_integrity`, which is keyed by game slug), baselines and conflict dedupe all go through the same helpers as per-game saves with `owner_col="console_key"`; restore re-pushes a past generation (history only grows) and keeps its `card_format`. Conflicts still go in `console_save_conflicts` (#482) because `save_conflicts.game_slug` FKs `games`; `list_open_conflicts` is a `UNION ALL` (console rows have `console_key`, null `game_slug`); `dismiss_conflict` tries both (UUID ids). GUI: `SaveHistory`'s `consoleKey` prop is the console **abbr** (`"PS2"`, `"GC"`), not `GameModalTarget.consoleKey` (lowercase, for art) — the wrong one silently matches nothing. `ConflictsButton` branches on `!!c.console_key` and finds the card path via `listMyGameDevices()`.

**PCSX2 nests saves one level down.** `memcard_bytes` walks the whole tree (`rglob`), deterministic tar (sorted, mtime=0). A top-level walk drops every game. `_write_memcard` backs up the whole card as `<card>.bak` and extracts through `_safe_extract_tar`.

**Dolphin GC card format comes from `Dolphin.ini` (#428).** `MemoryCard` file vs `GCIFolder` tree is per-device (`[Core] SlotA/SlotB`). Pulls extract on top without clearing, so mismatched devices silently pile up both formats. `_dolphin_card_format` reads the ini (native + flatpak paths), never guesses from disk. Pushes send `X-Card-Format` (stored in `console_saves.card_format`); a pull with a known, differing format skips extraction and reports via stderr, a notification and `card_format_mismatch.json`. `emusync run` then doesn't push the card either, before or after the game (`_MemcardClient.format_mismatch`, #782); only a manual push replaces the server's card, which is how all devices move to another format. `"unknown"` never blocks. No conversion — that's Dolphin's "Convert File".

## Learned save paths (Switch / Wii / PS3)

Import leaves `save_path` blank; it's adopted after a session from whichever single folder was written (more than one written = ambiguous → skip + warn). A filename-derived guess is actively wrong for these.

**A rename never moves these folders (#764).** `electron/renameGameFiles.ts:isEmulatorOwnedSave` decides from the path, because the IPC call does not carry the console: an existing directory, a missing path without an extension, or anything inside a Wii `title/0001xxxx`, PS3 `dev_hdd0` or Switch `nand/user/save` tree keeps its save path unchanged.

**Rename targets (#775).** A refused rename returns `ok: false` with the paths unchanged: game settings shows the error, import keeps the original file names. A flat save (`saves/Old.srm`) is renamed in place because the emulator was already reading that folder. The path alone cannot tell a saves root from a core folder, so a folder named `saves`, `save` or `savefiles` is taken as the root; any other unknown layout is also renamed in place.

**Wii (#431):** `Wii/title/00010000/<hex-game-id>/data/`. Never touch `content/` or `00000001/*` (system titles). No title-ID guessing — wrong guess seeds the wrong NAND folder.

**PS3 (#422):** `dev_hdd0/home/00000001/savedata/<TITLE_ID>/` (native/flatpak/EmuDeck roots). Only `.iso`/`.pkg` scan; `PS3_GAME/` folders don't. Layout from RPCS3 docs, not verified on a real install.

**Switch (#443, #448, #456):**
- Saves are matched by `games.switch_title_id` (shared across devices). Sources, in order: bracketed 16-hex tag in the ROM filename (`_switch_title_id_from_rom`); exact-name match against blawar/titledb in `switchtitledb.ts` (cached `<cache dir>/switch_titledb.json`; **no fuzzy match** — wrong ID seeds the wrong folder); self-heal from the adopted Eden folder's basename (many dumps have no tag).
- Pre-reconcile: `_find_local_switch_save` looks for a non-empty `<profile>/<title-id>` in every Eden profile and adopts it. No local save + server has one → `_seed_switch_save` seeds every profile with mtime before `launch_start`, so post-launch detection still finds exactly one.
- `emusync game ensure-switch-save-folder` creates empty placeholders (inert; excluded from the "has data" check).
- GUI sync panel shows for Switch with blank `save_path`; Pull → `emusync game pull-switch-save` (seeds and persists `save_path` immediately).
- **Eden roots:** `~/.local/share/eden/` **and** EmuDeck's `~/Emulation/storage/eden/` (`_SWITCH_NAND_ROOTS`, `_SWITCH_LOAD_ROOTS`). A missing root looks exactly like "saves don't sync", with no error — check for a third convention before blaming sync logic.
- Eden has no save states; `SaveHistory` `hideStates` for Switch.

**Switch ROM = whole folder (#441).** Push/pull tars the ROM's containing folder (base + update/DLC) as `kind="rom-folder"`. Eden can't install updates headlessly and its NAND content store is shared, so folder-as-unit is the design. Don't add a separate update-management tool.

**Switch mods = communal name-keyed pool (#444).** `load/<title-id>/<mod>/`, can be GBs. `switch_mods` keyed `(title_id, mod_name)`: first push wins, no history, no delete propagation. `_sync_switch_mods` runs a name-only diff each launch (never re-hashes); failures never block launch. GUI "Sync now" shells out to `emusync mod sync`.

## RetroArch

- Config paths use `~` → `parseRetroArchCfg` expands it; never use a raw cfg value as a path. `rgui_browser_directory = "default"` means unset — filtered.
- Per-core saves always `saves/<CoreName>/`; scan still checks root for pre-per-core saves.
- "Sort by content directory": `state_path` is a **folder** (`statesRoot/GameName/`), synced as tar.gz. State pulls are non-destructive (overwritten files kept as `.bak`); pushes exclude `.bak`.
- Content name ≠ ROM filename when launched from a playlist → `_resolve_written_save/_state` adopt what was actually written this session; a working config is never switched away from. Saves from non-wrapped sessions are only seen by the opt-in `watch_saves` watcher.

## Config / paths / DB

**XDG dirs, never hardcode (#564).** Use `server/paths.py` / `gui/electron/paths.ts` (`tests/test_paths.py` checks they agree; `paths.ts` reads `data_dir` from TOML). `paths.migrate_legacy()` (via `emusync migrate`, `config.load()`, Electron `migrate.ts`, imported first in `main.ts`) moves `~/.emusync`: never overwrites, refuses if an old server is running or the target has `emusync.db`, leaves `MOVED_TO_XDG.txt`. **Any `EMUSYNC_*_DIR` override disables migration**; `tests/conftest.py` sets them so tests never touch real files. Update every device — an old build recreates an empty `~/.emusync`.

**GUI-only settings → `display.json` (#499).** `config.save()` rebuilds TOML from the dataclass, dropping unknown keys. `display.ts` owns `{scale, fullscreen, autoUpdateEnabled}`; leftover keys from older versions (`bigPicture`, `theme`) are ignored on load.

**Config writes atomic + 0600; corrupt ≠ missing (#535).** A parse error used to look like "no config" → Setup re-ran and overwrote `device_id`/PIN. Corrupt file → renamed `emusync.toml.corrupt-<ms>`. All writers write `.tmp` 0600 + rename; never a bare `writeFileSync(CONFIG_PATH, …)`. `config:load` returns `null` for missing or corrupt.

**Schema migrations.** `PRAGMA user_version`: add `if from_version < N` to `_migrate()`, bump `_SCHEMA_VERSION`, add to `_SCHEMA`. Fresh DBs are stamped with `_SCHEMA_VERSION` — keep the stamp or every install replays the chain. `no such column` → delete `<data dir>/emusync.db`.

**One SQLite connection per thread** (`_ThreadLocalConnection`): uvicorn workers and the presence-monitor thread both hit the store. `PRAGMA foreign_keys` is per-connection, set in the factory.

**`store.add_game` is INSERT OR IGNORE**; rename with `update_game_name`.

**`upsert_console_for_game` fills blanks only (#539)** so `ConsoleFoldersModal` edits stick; stale folders no longer self-correct. A console is one primary row; a game folder it does not cover is appended to `device_extra_folders` (#629) rather than creating a second row (never a folder inside `device_network_folder`, which `sourceFor` would misclassify as local). Older multi-row consoles keep their rows and show read-only in the modal.

**`%ROM%` in `launch_command` (#518).** `emusync run` shlex-splits and runs it; `_resolve_launch_command` substitutes the ROM in use (local, network master, or offline copy). `GameConfig` converts legacy literal paths on load; literal-path rewrites remain only for legacy commands.

## Server / Electron

- **Orphaned server:** `pkill -9 -f "emusync.py server start"`. SIGKILL skips `finally`, so `.server_pid`/`.server_token` can survive — the stop handler deletes them. `server start` detects a running one and exits.
- **systemd user service dies on logout without linger (#468):** looks like random offline until someone SSHes in. `sudo loginctl enable-linger $USER`; `make install-service` warns.
- **Token prints before uvicorn binds** — poll `/health`. Blank PIN prints `"Pairing token: "` → regex `Pairing token: (\S*)`.
- **`server:start` failures (#534):** keeps a ~1.5KB stdout/stderr tail, returns `{ok:false,error}` on non-zero exit before ready (exit 0 = already running). `Setup.tsx` reverts `is_server` if `/health` never answers. The 5s "assume ready" fallback stays; the renderer's health poll is the real check. Ready-line match is `.includes("EmuSync server ready")` — keep that substring.
- **Preflight (#536):** `install.sh` fails early on Python <3.10 or missing `venv`/`ensurepip` (Debian: `python3-venv`), skips GUI on Node <18. `server:preflight` IPC test-imports server deps; `PYTHON` is `.cache/.venv/Scripts/python.exe` on Windows.
- **mDNS** runs in a daemon thread so the token prints immediately; `finally` joins (2s) before unregistering.
- **`server_host` is `""` on server devices** → fall back to localhost; use `!cfg.server_port` as the "not configured" check.
- **Main process HTTP:** use `fetch` (`sync.ts`, `steamgriddb.ts`, `sync/rom.ts`); `http.ts`'s `httpGetJSON` is a legacy Node-http helper.
- **New IPC channel** → handler in its module's `register*Ipc()`, entry in `preload.ts`, signature in `gui/renderer/src/emusync.d.ts` (`EmusyncBridge`), or call sites aren't type-checked.
- **WSL2:** `--no-sandbox` (in `npm run dev`) + `DISPLAY=:0`; dbus errors harmless. `--ozone-platform-hint=auto` picks Wayland when present (#439).
- **Fresh `npm install` in `gui/`:** npm's install-scripts gate can skip electron/esbuild postinstall (`Error: Electron uninstall`). `allowScripts` in `package.json` pre-approves; otherwise `npm install-scripts approve electron esbuild && npm rebuild electron esbuild`.

## GUI

- **Offline modal data (#464):** `useGameList` falls back to `game_cache/`; `GameConfig` uses `game:offlineDeviceConfig`. Other per-game tabs doing live-only fetches (Devices/History/Artwork/Mods) have no fallback — wire one per tab if needed.
- **Library import (#462)** reuses `ConsoleImport` verbatim per `{folder, consoleKey}` queue item (advances on `onClose`; no batch cancel). Folder matching depends on `console_folder_names` — a new console in `consoles_data.py` needs a realistic `folder_names` list (`ps1`, `megadrive`…; key/abbr/label already match).
- **Bulk Steam button (#516):** adds the not-yet-added ones; only an all-added selection flips to Remove (shortcut only; art/collection left inert).
- **Timestamps are UTC;** a tz-less ISO string parses as local in JS → use `parseUtc()` in `time.tsx`.

## Game metadata (#578)

- Manual rows (`source='manual'`) are protected in `Store.set_metadata` itself, not in the route, so no caller can clobber them. DELETE is the only way back to auto-fetch.
- Wikipedia is a fuzzy keyless match (`"<name> video game"`, first hit). It yields synopsis and thumbnail only; there is no release date, so that field is manual-only. Wrong match: PUT the right text.
- Fetch never raises and retries once (1s) on 429/5xx. `WIKI_BASE` is a module constant so tests can point it at a local stub server.
- `auto_fetch_metadata` is written to `emusync.toml` only when false (default true).

## Device MAC dedupe (#656)

- The MAC comes from the server's ARP table, so it only exists for clients on the server's subnet. VPN (Tailscale), routed and loopback clients yield none and keep UUID-only identity; duplicates can still occur for them.
- Merge direction is old UUID into the requesting UUID (the one in the client's config). On collisions (`UPDATE OR IGNORE`) the surviving device's rows win. A new table with a device column must be added to `_DEVICE_REFS` in `store/devices.py` or its rows are orphaned on merge.
- Only a device idle for 5+ minutes (`_MERGE_MIN_IDLE_SECONDS`) is merged away, so two live instances on one machine (e.g. a dev server with an isolated config) are not merged back and forth; the merge happens on the first touch after the old row goes idle.
- Clients sharing one source MAC (Docker bridge, NAT) are merged into one device.
- `device_id` backup (`<data_dir>/device_id`) is best-effort; on Windows config and data share a folder, so it only covers toml loss.

## Device removal and orphaned blobs (#750)

- Pre-#750 `remove_device`/`clear_devices` ran `DELETE FROM saves/states WHERE device_id = ?` without unlinking files, leaking 45 save files (10.8 GB) and 18 state files on the server PC, and dropped every generation the removed device pushed (possibly a game's current save). Pruning and `remove_game` were checked and never leaked: both unlink.
- Now: per-device rows (`_DEVICE_ONLY_REFS`) are deleted, then `merge_devices(id, REMOVED_DEVICE_ID)` re-keys the rest of `_DEVICE_REFS` to the hidden placeholder (`saves.device_id` etc. are NOT NULL FKs), then `_prune_removed_generations` keeps only the placeholder's newest generation per game / console and unlinks the others after commit (#704). A second removed device for the same game therefore leaves one placeholder generation, not two. `clear_devices` is `remove_device` per device, so it no longer wipes server saves.
- `REMOVED_DEVICE_ID` is excluded from `list_devices` and rejected by `_auth` (400). A new device-only table goes in `_DEVICE_ONLY_REFS` as well as `_DEVICE_REFS`.
- Schema v37 moved files with no row into `blobs/.orphaned/<table>/` (never deleted; `.part` and `.uploads` skipped). A table whose row query fails is skipped, never quarantined wholesale. Delete `.orphaned` by hand once nothing in it is wanted.

## Network upload requests (#660)

- Reuses `rom_pull_requests` with `kind="network-upload"`; a decline or failure is stored as `failed` (no new status). Repeat requests for the same game/owner return the existing pending id.
- The daemon leaves a request `pending` when the ROM is over `network_upload_auto_max_mb`; only the GUI banner (or `rom fulfill-network-upload`) completes it. With no GUI ever opened on the owner, large requests stay pending.
- `upload_to_network` refuses unless `<network folder>/.emusync-share-id` equals the console's registered `network_share_id`, and never overwrites an existing master (reuses `upload_to_master`). An unreachable share or missing marker raises `ShareUnavailable` and leaves the request pending (retried next start); a marker that exists but mismatches marks it `failed`. The route checks "already on a network drive" (409) before "owner has no local ROM" (400).
- Requests are only picked up when the sync-daemon or GUI starts, not on every CLI command (e.g. `emusync run`). Switch whole-folder ROMs are not handled.

## AppImage runtime (#677)

- The AppImage mounts read-only at a random `/tmp/.mount_*` path that vanishes on exit, so nothing persistent (Steam shortcuts, systemd units) may reference it. #675/#676 first stopped writing that path; #677 provisions a stable copy.
- The runtime dir has the same layout as a checkout (`src/` + `.cache/.venv`) on purpose: the `src/emusync` wrapper, the `PYTHON` venv lookup and the `pkill -f "src/emusync.py server start"` pattern work unchanged. Do not add a second layout.
- It lives in `cacheDir()`, so a cache cleaner can remove it; the next app launch re-provisions (a Steam shortcut fails until then).
- First run needs system python3 with the venv module and network access for pip. Failures write no stamp, so the next call retries; errors surface through Setup `preflightError` and the `steam:addGame` result.
- System Python upgrades (#741): the venv's `bin/python` symlinks to system python3, so a minor upgrade (SteamOS 3.13 -> 3.14) orphans `lib/python3.13/site-packages` and every import fails. `ensureRuntime()` probes the venv with `PY_DEPS_PROBE` (`runtime.ts`, the full server import list) and the `src/emusync` launcher with `import click` only (the full list costs ~235 ms on every Steam launch); either rebuilds it from scratch on failure (the launcher from `requirements-dev.txt` in a checkout, else `requirements.txt`); the launcher matters because Steam shortcuts never run Electron. A venv that exists but cannot be rebuilt is a hard error, never a silent fallback to venv-less python3 (that hid the cause).
- Adding a new top-level Python package under `src/` requires listing it in `build.extraResources`; `test_bundle.py` enforces this.
- `requirements.txt` is what the packaged app installs: keep test packages in `requirements-dev.txt`.
- Not covered: Windows (system python, no bootstrap) and a bundled interpreter. Swap the interpreter in `runtimeSetup.ts` (venv creation) and `runtime.ts` (`PYTHON`) if that is added.


## Hardening and restore safety (#692)

- CORS uses `allow_origin_regex` (Origin `null` for the Electron `file://` renderer, plus `localhost`/`127.0.0.1` for the dev server), not `*`. A mandatory PIN was rejected because a blank PIN is the supported default. Residual: sandboxed iframes also send `null`, so the PIN stays the real control on exposed servers. Non-browser clients ignore CORS.
- The PIN is compared with `hmac.compare_digest` on encoded bytes.
- Archive restores (`_write_memcard_tar_bytes`, `_extract_state_folder`, `_merge_extract_state_folder`) extract into a `.emusync-*` temp dir next to the target via `_extract_tar_to_tmp` and only then back up and `os.replace` into place; a bad archive leaves the target untouched. Merge backs up `folder/<member relative path>`, matching where the member is written.
- `window.ts` only passes http(s) URLs to `shell.openExternal` and cancels `will-navigate` away from the app page.

## Trust boundaries (#705)

- Receiving a ROM transfer: `cli/transfer.py:_receive_transfer` only writes to a `destination_path` inside this device's configured folders (console game/local/network/extra folders, plus known game `rom_folder_path`s), checked with `_destination_allowed` (realpath, so `..` and symlinks cannot escape). `rom-folder` transfers must land strictly inside a console root, never on it (extraction backs up and replaces the target folder). A transfer for a console not set up on the receiver fails with a log line and is marked failed; set up the console folders first. The interactive `push`/`pull` prompts can still offer an arbitrary folder, but the receiver will refuse it.
- CORS keeps Origin `null` (`server/api/_core.py`): the packaged Electron renderer loads from `file://`, which sends `null`, and moving it to a custom protocol would break the `file://` artwork URLs in `gui/electron/art.ts`. Consequence: with a blank PIN, any sandboxed iframe or `data:` page on the same machine can read the local API. Set a PIN if that matters; the blank-PIN-means-open design is unchanged.

## Protocol version (#770)

- Two checks because either side can be the old one. A new client asks `/health` before its first other request (`SyncClient._before_request`), which covers a server that predates the check. A new server rejects other versions with 426 in `_auth`, which covers old clients and clients that connected before the server was updated.
- The client remembers only a match, so a running daemon recovers after an update. A failed `/health` request stays a connection error, never a mismatch.
- Bump `src/shared/protocol.json` only when the sync protocol changes incompatibly. The server and every client must then be updated together.

## Run signals, tar filter, transfer timeouts (#699)

- `cli/run.py` routes SIGHUP/SIGINT through `_interrupt_handler`: with an emulator running it kills the child like SIGTERM (no `sys.exit`, #472) so the push and lock release still run; before launch it raises `KeyboardInterrupt` so Ctrl+C is not swallowed. `stop_heartbeat` is created before the main `try` and set in its `finally`.
- `_safe_extract_tar` uses `filter="data"` when `tarfile.data_filter` exists; otherwise it rejects non-regular/non-dir members and clears setuid/setgid/sticky bits.
- Whole-blob transfers use `sync_client._TRANSFER_TIMEOUT` (connect 10s, read/write 600s); health, lock and metadata calls keep their short timeouts and #458 retries are untouched.

## Failed or empty transfers (#715)

- `SyncClient.download_transfer` streams into `<dest>.part` and `os.replace`s it after the SHA-256 check; any failure removes the `.part` and leaves an existing ROM untouched. Extensionless destinations are valid (only directories are refused).
- `pull_save`/`pull_console_memcard` record the device's sync baseline via a `BackgroundTask` on the `FileResponse`, which runs after the body is sent. An aborted download therefore records nothing. Residual: a client querying the baseline in the instant after the last byte can briefly see the old value.
- `_stage_upload` rejects zero-byte bodies (400), so an empty blob can never become the newest save/state/memcard generation. Its disk writes run in an executor.

## Detached post-game push and title-ID backfill (#725)

- `emusync run` (CLI, `--detach` default) forks right after the emulator exits via `run_offline._detach_after_game`: the parent `os._exit`s with the emulator's code (skipping `finally`, so it never releases the lock), and the child `setsid`s, ignores SIGHUP, sends stdio to `<data_dir>/launch.log` (append) and runs the existing detection, push and `_release()`. Steam sees the game closed at once and can't cut the push short. The function default is `detach=False`, so tests calling `run_game.callback(...)` never fork. No `os.fork` (Windows) means inline as before. Limits: the lock heartbeat is already stopped, so a very long push relies on the lock TTL; a relaunch during the push is blocked by the still-held lock; `setsid` alone does not survive a cgroup-wide kill, so the child also calls `run_offline._escape_steam_scope` (#742): `busctl --user` `StartTransientUnit` moves its own pid into an `emusync-push-<pid>.scope`, so Steam ending the game's cgroup/process tree no longer kills the push. Best effort: no busctl/user bus/systemd (and Windows) falls back to setsid only. Stopping a game (#742): the emulator must get exactly one SIGTERM. RetroArch's handler starts a clean shutdown (SRAM + auto state) on the first and calls `_exit(1)` with no save on the second; SIGKILL saves nothing either, so the push uploaded stale data and the next launch pulled it back. Steam's "Exit game" SIGTERMs the whole process tree, emulator included, and `game:stop-external` SIGTERMs the emulator pid directly, so `_sigterm_handler` never sends SIGTERM itself: it only arms a once-per-child daemon timer that SIGKILLs a still-running emulator after `_STOP_GRACE_SECONDS` (10s). Limit: something that signals only `emusync run` (not the emulator) gets a SIGKILL after the grace, with no save.
- Switch: a device whose `save_path` is already a learned Eden title folder but whose server `switch_title_id` is blank (learned before #443) now publishes the folder name as the ID before reconcile (`_switch_title_id_from_save_path`). Without it the other device had no ID to match or seed, so the saves never linked. A wrong non-blank stored ID is not corrected.
- Switch `.bak` folders (#725): `_switch_profile_dirs`/`_switch_title_save_dirs` skip any folder ending `.bak` (a `<profile>.bak` copy on the Deck was adopted as the live save, so it synced a folder Eden never reads). `run_game` drops a stored Switch `save_path` with a `.bak` component (`_is_backup_path`) so the title-ID match re-picks and persists the live profile folder.

## Switch device profile (#727)

- Each device has one Eden profile, `consoles.switch_profile_id` (schema v33) on its Switch console row; Switch saves live only in `<nand root>/<profile>/<title id>` and only the title folder contents travel between devices.
- Detection: Eden's `nand/system/save/8000000000000010/su/avators/profiles.dat` = 0x10 header + 0xC8-byte user entries; the first 16 bytes of an entry reversed, as upper hex, is the save folder (Arch `B64DB997096B19C19A95F548840FFFB6`). Eden installs also carry a stray `<last 9 bytes of that>0000000000000000` folder Eden never reads; adopting it sent the Deck's Z-A pulls into a dead folder.
- `run_switch._resolve_switch_profile` runs at every Switch `emusync run`, `ensure-switch-save-folder` and `pull-switch-save`: stored value wins, else the first profiles.dat user is stored once (fill-only-blank via `SyncClient.update_device_console`, which must PUT the full row). It sets the module-level `_device_profile` that `_switch_profile_dirs` restricts to; `src/tests/conftest.py` resets it per test.
- `run_game` drops a stored Switch `save_path` whose parent is not the device profile (alongside the #725 `.bak` drop), so the title-ID match or seed re-places it. Data in stray profile folders is left untouched.

## Network game auto-link (#729)

- Play is disabled for games not on this device (`GameCard.tsx`, `disabled={game.locked || !game.isLocal}`), so `GameGrid.handlePlay`'s non-local branch and `NetworkPlaySetup` never ran from the grid; cross-device network linking therefore happens proactively: `GameGrid` calls IPC `rom:autoLinkNetworkGames` on mount and on Refresh locations.
- The server picks candidates (`store.network_link_candidates`): another device's `rom_source='network'` row with a non-blank `rom_rel_path`, whose console `network_share_id` equals a non-blank ID on one of this device's same-name consoles that has a `device_network_folder`, and no `game_devices` row for this device. Blank share IDs (unverified shares) never match, and an existing config is never overwritten.
- `rom_rel_path` is relative to the console network folder (the folder holding `.emusync-share-id`) in every writer (`useConsoleImport`, `resolveRomPaths`, `localToNetwork`), so `mount_root` + `rom_rel_path` is the same file on any device. `linkNetworkGame` (`gui/electron/sync/netplay.ts`) rejects `..`/drive-qualified rel paths and skips the game silently when the file is missing.
- `NetworkPlaySetup.tryAutoImport` used to scan the whole mount and link `scanResult.roms[0]`, which could be a different game; it now calls `rom:setupNetworkPlay`. Never link by taking the first scanned ROM.

## ROM identity matching (#731)

- Same ROM = same console + casefolded basename (`/` and `\` both separators) + equal `game_devices.rom_size` (schema v34). Size is reported by the client that can see the file (`files:size`, `os.path.getsize`); the server never stats paths.
- `rom_size = 0` means unknown (pre-#731 rows, folder ROMs such as PS3/Switch dirs) and never matches. Refresh locations backfills sizes for ROMs it can see; until then old games are matched only by the exact share-ID path.
- A filename + size hit is evidence, not proof (two dumps can share both), so it is never saved without the user: `rom:autoLinkNetworkGames` and `useBrokenRoms.refresh` return proposals for `MatchConfirmModal`, and CLI `run` uses a hit for that one launch (`_relocated_gd`) without writing the config. More than one hit is "no match"; never take the first.
- Duplicate prevention is in `POST /games` because every client (GUI wizard, CLI `console import`) creates the slug there before the device PUT. Name-equal games already collapsed via `INSERT OR IGNORE`; this catches renamed ones. Merging duplicates created earlier is #732.
- Searches are bounded: `emulator/scan.ts:findRomByNameSize` caches each root's walk for 10s so one auto-link/Refresh pass reads a share once (it runs synchronously in the main process), and `cli/netrom.py:find_rom_by_name_size` drops roots failing `path_is_reachable(root, is_dir=True)` so a dead NFS mount cannot hang `emusync run`.
- `rom_size` is `Optional[int] = None` on the device PUT and in `GameDeviceConfig`: callers that PUT the whole row without it (older clients, `run.py` post-launch updates) keep the stored value instead of zeroing it.

## Pending transfers after a reconnect (#767)

- Events are not handled directly: one can repeat an item that was already fetched, and receiving it again would mark a completed transfer as failed. The pending list drops an item once it is handled, so a late event does nothing.
- The daemon fetches the list before opening the stream (for servers that send no `connected` event) and again on `connected`, so an item queued in between is not missed.
- A network-upload request that stays pending (GUI approval, or share not mounted) is tried once per daemon run, not on every reconnect.

## Save states before a launch (#762)

`run` used to pull the server's states before every launch without looking at the local ones, so states made offline were replaced and only a `.bak` was left. States now have a sync baseline per device (`state_sync_baseline`, schema v41, recorded on push and pull like saves) and `_reconcile_state` applies `_decide_save_action`.

- The table starts empty on upgrade. It is not filled from past pushes: a device whose newest push is an older version that was later restored would see its own newer local states as "only I changed" and push over the restore. Until a device has synced once, a difference goes to the newer copy and is reported as a conflict, with both versions kept.
- When the server's states win a conflict, the local set is pushed first and the server's version is then restored, so both are in the history. If that stops halfway, the local set is current and still on disk.
- A folder is one unit: slots from two devices are not merged. An empty or missing folder counts as "no states", so it pulls and never pushes.
- The post-game push is unconditional. The server ignores identical content, and the push records the baseline even when nothing changed.
- PS2 (`sstates/` holds every game): only files starting with this game's serial are compared, pushed or replaced. The serial comes from `ps2_serials.json`; offline launches record it too. While it is unknown, the old merge pull is used. After a merge pull the folder can hold extra slots of this game, which the next launch pushes.
- Not covered: the manual state push and pull in the app. `files:getFileHash` only hashes single files, so folders get no warning there.

## Sync audit fixes (#734)

- Server-side blob hashes are envelope-free everywhere. `_stage_upload` always recorded `sha256(payload)` (no `ES1\0`+format header), but `_classify_blob`, `_last_good_version`, `_push_blob` (restore path) and `restore_console_save` hashed the full file, so every post-#478 save was reported `damaged`/`hash_mismatch` and restored generations got hashes no client could match. All of them used `_payload_sha256`; since #739 they use the manifest hash (`blob_tree.verify_blob`). Generations restored before the fix keep their old hash; clients converge after one re-push.
- Pre-launch push/pull (`_decide_save_action`) uses the sync baseline when there is one: only the server moved -> pull, only local moved -> push. Local mtime vs server `pushed_at` is only the tie-break for a true divergence or a missing baseline, because comparing two different clocks let a skewed device push a stale save over newer progress with no conflict warning.
- Locks: `store.get_lock` and the games overview treat a lock older than `LOCK_TTL_HOURS` as absent. `GET /lock` used to report expired locks, and `run.py`'s duplicate-launch pre-check refused to launch indefinitely after a SIGKILLed run while the device stayed online (the offline reap never fires). `acquire_lock` is one `INSERT ... ON CONFLICT DO UPDATE ... WHERE` so two devices can't both take a free lock.
- A failed state pull in `run_game` warns and launches anyway, and skips the post-game state push for that session (the server state was not read, so pushing local could clobber it). It uses a `state_pull_failed` flag, not a blank `state_path`, so the post-game path-adoption PUT never blanks the stored state path.
- State folders push and back up recursively (`rglob`, relative arcnames), matching extraction. Raw save writes go through `<card>.part` + `os.replace`. A raw blob arriving for a directory card raises `CardFormatMismatch` (#718, see below).
- Console memcards: history files pruned on push are unlinked after commit (#704 ordering), and `pull_console_save_path` streams the newest `console_save_history` file (written once, never replaced) so a concurrent push can't swap bytes under a `FileResponse`. There is no live-slot fallback after #737; a card with no history row pulls as 204.

## Two devices on one shared memory card (#782)

Locks are per game, a shared-memcard console has one card, so two devices can play different games on the same card at once. The second one is allowed, but its card changes are not kept (user decision; locking the whole console was rejected). `cli/run_second_game.py`:

- "Second" = another device holds a lock on any game of this console (`GET /games/overview`) just before this launch takes its own lock. It is decided once, because the dialog already told the player. If the check fails, or both start at the same moment, or the first device's lock was released after it went offline, both play normally and the later push is reported as a conflict (both cards stay in history).
- Not pushing is not enough: the changed card would be uploaded by the next launch. So the card is copied to `<data_dir>/held-cards/<console>/` before the game and put back after it; the session's card is kept as `<card>.bak`.
- Before the copy, the server's card is pulled only if the local one equals this device's baseline. Progress not synced yet stays in place and syncs at a later launch.
- A copy left by a crash is put back at the start of the next `run_game`, offline or not. `owner.json` is written last, so a half-made copy is dropped; a copy whose session is still running is left alone (checked through `/proc`, so not on Windows).
- Save states are per game and locked per game, so they sync as usual.

After any session, a save or card that another device changed meanwhile is still replaced by this device's, but reported through `_warn_save_conflict`.

## Folder card vs raw server copy (#718)

`_write_memcard_raw_bytes` used to skip a directory target silently, so `pull_save` reported `(True, hash)` with nothing written and the mismatch was never surfaced. It now raises `sync_client.CardFormatMismatch` (a `ValueError`). In `emusync run`, `run_reconcile._reconcile_save` catches it on the pre-launch pull and resolves it as local wins: it pushes the local folder (the server's old single-file copy stays in save history), then reports through `_warn_save_conflict` with a format-mismatch message (stderr, notification, `save_conflicts.json`, server conflict record). This keeps the old folder-migration behaviour but makes it visible. Manual pull (`game pull-save`, `console pull-memcard`), sync restore and Switch seeding already catch exceptions, so they report a failed pull. The server still records the pull baseline once the body is sent (#715); the local-wins push supersedes it straight away.

## Same title on several consoles (#763)

The slug used to come from the title alone, so adding Tetris for the NES joined the GB game and the two overwrote each other's save. `store.add_game` now looks at the console. The first game keeps the plain slug (`tetris`), so no existing slug changed; a later one on another console gets `tetris--nes`. A title never produces a double hyphen, so "Tetris GB" (`tetris-gb`) can't collide with "Tetris" on GB (`tetris--gb`). If that slug is held by a game that was since moved to another console, a number is added.

- A game without a console is its own game: adding the same title with a console creates a second one. A duplicate can be deleted, mixed saves can't be separated.
- An add without a console matches the plain slug, whatever its console.
- A title without Latin letters or digits gets `game-<hash of the title>`; it used to get an empty slug, which made the game unreachable.
- The import wizard, Refresh locations and CLI `console import` must compare titles and file names only with games of the console being imported, otherwise the ROM is skipped or linked before the server sees it. An identical ROM path counts as imported whatever the console.
- Games merged before #763 stay merged: the server can't tell which past save belongs to which console.

## Shared save groups (#756)

Linked games resolve to one root slug on the server only (`games.save_owner`, `store.save_owner`, applied in `api/blobs.py:_resolve`, `api/locks.py`, `api/conflicts.py` and the `games_overview` joins). Clients were deliberately left unaware: `emusync run`, manual push/pull and the GUI keep calling their own slug and writing their own `save_path`, so old clients join a group with no update. Consequences:
- Groups are flat (members point at the root, never at another member), so resolution is one column read; linking to a member joins its root, and a game in a group must unlink before linking elsewhere.
- `save_owner` has no FK: an `ON DELETE SET NULL` would silently detach members from the rows that cascade away with a deleted root. `remove_game` instead calls `unlink_save` on a root first, which copies the current save/state to the first member by name and repoints the rest.
- Link copies the joining game's current generation onto the root through `_push_blob` (and `_restore_blob` for `keep="target"`), so the unkept save stays in history and dedupe/prune behave as for any push.
- Sync baselines are per game, not per group (#762). Every linked game has its own local file, so after progress in one, the other's old file must read as "only the server changed". A shared baseline made it look like a local change: the old file was pushed over the newer progress, and the save dropped when linking replaced the chosen one. Schema v41 deleted the baselines groups had shared.
- A group never spans consoles: `link_save` rejects it (shared-memcard consoles too, matched against `console_defs.key` or `abbr`, since `games.console` holds either), and `PUT /games/{slug}` unlinks a game whose console changes.
- The library-wide integrity sweep stays keyed by the root, so members show no badge there; `GET /games/{slug}/integrity` resolves.
