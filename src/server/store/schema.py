"""Database schema, version, and incremental migrations.

When adding a migration: (1) add a new `if from_version < N:` block in `_migrate`,
(2) bump `_SCHEMA_VERSION` to N, (3) add the new table/column to `_SCHEMA` so fresh
DBs get it without running migrations. Do not add bare try/except ALTERs outside
`_migrate` — warm-start DBs skip `_migrate` entirely via the version check.
"""
from __future__ import annotations

import sqlite3

# Bump whenever a new migration block is added below.
_SCHEMA_VERSION = 41

# Full current schema — used for fresh databases only.  Columns added via
# ALTER TABLE migrations are included here so new installs never run migrations.
_SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
    id           TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    last_ip      TEXT,
    last_seen_at TEXT,
    mac          TEXT
);
CREATE TABLE IF NOT EXISTS games (
    slug             TEXT PRIMARY KEY,
    name             TEXT NOT NULL,
    console          TEXT DEFAULT '',
    sgdb_game_id     INTEGER,
    switch_title_id  TEXT NOT NULL DEFAULT '',
    favorite         INTEGER NOT NULL DEFAULT 0,
    save_owner       TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS consoles (
    id                    TEXT PRIMARY KEY,
    device_id             TEXT NOT NULL REFERENCES devices(id),
    console_name          TEXT NOT NULL,
    shortform_name        TEXT NOT NULL,
    device_game_folder    TEXT NOT NULL DEFAULT '',
    device_save_folder    TEXT NOT NULL DEFAULT '',
    device_state_folder   TEXT NOT NULL DEFAULT '',
    device_emulator       TEXT NOT NULL DEFAULT '',
    device_network_folder TEXT NOT NULL DEFAULT '',
    device_local_folder   TEXT NOT NULL DEFAULT '',
    device_extra_folders  TEXT NOT NULL DEFAULT '[]',
    network_share_id      TEXT NOT NULL DEFAULT '',
    switch_profile_id     TEXT NOT NULL DEFAULT '',
    UNIQUE(device_id, console_name, device_game_folder)
);
CREATE TABLE IF NOT EXISTS game_devices (
    game_slug       TEXT NOT NULL REFERENCES games(slug) ON DELETE CASCADE,
    device_id       TEXT NOT NULL REFERENCES devices(id),
    rom_path        TEXT NOT NULL DEFAULT '',
    save_path       TEXT NOT NULL DEFAULT '',
    launch_command  TEXT NOT NULL DEFAULT '',
    state_path      TEXT NOT NULL DEFAULT '',
    rom_folder_path TEXT NOT NULL DEFAULT '',
    rom_source      TEXT NOT NULL DEFAULT 'local',
    rom_rel_path    TEXT NOT NULL DEFAULT '',
    local_rom_path  TEXT NOT NULL DEFAULT '',
    rom_sha256      TEXT NOT NULL DEFAULT '',
    rom_size        INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (game_slug, device_id)
);
CREATE TABLE IF NOT EXISTS saves (
    id         TEXT PRIMARY KEY,
    game_slug  TEXT NOT NULL REFERENCES games(slug) ON DELETE CASCADE,
    device_id  TEXT NOT NULL REFERENCES devices(id),
    hash       TEXT NOT NULL,
    pushed_at  TEXT NOT NULL,
    size       INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS states (
    id         TEXT PRIMARY KEY,
    game_slug  TEXT NOT NULL REFERENCES games(slug) ON DELETE CASCADE,
    device_id  TEXT NOT NULL REFERENCES devices(id),
    hash       TEXT NOT NULL,
    pushed_at  TEXT NOT NULL,
    size       INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS locks (
    game_slug   TEXT PRIMARY KEY REFERENCES games(slug) ON DELETE CASCADE,
    device_id   TEXT NOT NULL REFERENCES devices(id),
    acquired_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    type        TEXT NOT NULL,
    game_slug   TEXT,
    device_id   TEXT,
    device_name TEXT,
    rom_path    TEXT,
    occurred_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rom_transfers (
    id               TEXT PRIMARY KEY,
    slug             TEXT NOT NULL REFERENCES games(slug) ON DELETE CASCADE,
    from_device_id   TEXT NOT NULL REFERENCES devices(id),
    to_device_id     TEXT NOT NULL REFERENCES devices(id),
    destination_path TEXT NOT NULL DEFAULT '',
    staged_file      TEXT NOT NULL DEFAULT '',
    status           TEXT NOT NULL DEFAULT 'pending',
    queued_at        TEXT NOT NULL,
    completed_at     TEXT,
    sha256           TEXT,
    kind             TEXT NOT NULL DEFAULT 'rom'
);
CREATE TABLE IF NOT EXISTS rom_pull_requests (
    id               TEXT PRIMARY KEY,
    slug             TEXT NOT NULL REFERENCES games(slug) ON DELETE CASCADE,
    from_device_id   TEXT NOT NULL REFERENCES devices(id),
    to_device_id     TEXT NOT NULL REFERENCES devices(id),
    destination_path TEXT NOT NULL DEFAULT '',
    status           TEXT NOT NULL DEFAULT 'pending',
    requested_at     TEXT NOT NULL,
    fulfilled_at     TEXT,
    kind             TEXT NOT NULL DEFAULT 'rom'
);
CREATE TABLE IF NOT EXISTS console_defs (
    key              TEXT PRIMARY KEY,
    label            TEXT NOT NULL,
    abbr             TEXT NOT NULL,
    suggestions      TEXT NOT NULL DEFAULT '',
    rom_extensions   TEXT NOT NULL DEFAULT '',
    databases        TEXT NOT NULL DEFAULT '',
    shared_memcard   INTEGER NOT NULL DEFAULT 0,
    shared_state     INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS system_defs (
    extension        TEXT PRIMARY KEY,
    name             TEXT NOT NULL,
    save_exts        TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS core_defs (
    id               TEXT PRIMARY KEY,
    console_key      TEXT NOT NULL REFERENCES console_defs(key),
    system_extension TEXT NOT NULL REFERENCES system_defs(extension),
    lib_name         TEXT NOT NULL,
    folder_name      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS save_conflicts (
    id                TEXT PRIMARY KEY,
    game_slug         TEXT NOT NULL REFERENCES games(slug) ON DELETE CASCADE,
    winner_device_id  TEXT NOT NULL DEFAULT '',
    loser_device_id   TEXT NOT NULL DEFAULT '',
    winner_hash       TEXT NOT NULL DEFAULT '',
    loser_hash        TEXT NOT NULL DEFAULT '',
    resolved_at       TEXT NOT NULL,
    status            TEXT NOT NULL DEFAULT 'open'
);
CREATE TABLE IF NOT EXISTS console_folder_names (
    console_key      TEXT NOT NULL REFERENCES console_defs(key),
    folder_name      TEXT NOT NULL,
    PRIMARY KEY (console_key, folder_name)
);
CREATE TABLE IF NOT EXISTS standalone_emulators (
    id               TEXT PRIMARY KEY,
    console_key      TEXT NOT NULL REFERENCES console_defs(key),
    label            TEXT NOT NULL,
    native_bins      TEXT NOT NULL DEFAULT '',
    flatpak_id       TEXT,
    flatpak_exec     TEXT,
    save_dir_template TEXT NOT NULL,
    dirs_json        TEXT NOT NULL DEFAULT '{}',
    launch_args      TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS console_saves (
    console_key      TEXT PRIMARY KEY,
    device_id        TEXT NOT NULL,
    hash             TEXT NOT NULL,
    pushed_at        TEXT NOT NULL,
    size             INTEGER NOT NULL,
    card_format      TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS server_settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS switch_mods (
    title_id   TEXT NOT NULL,
    mod_name   TEXT NOT NULL,
    size       INTEGER NOT NULL DEFAULT 0,
    pushed_by  TEXT NOT NULL REFERENCES devices(id),
    pushed_at  TEXT NOT NULL,
    PRIMARY KEY (title_id, mod_name)
);
CREATE TABLE IF NOT EXISTS save_sync_baseline (
    game_slug  TEXT NOT NULL,
    device_id  TEXT NOT NULL,
    hash       TEXT NOT NULL,
    synced_at  TEXT NOT NULL,
    PRIMARY KEY (game_slug, device_id)
);
CREATE TABLE IF NOT EXISTS state_sync_baseline (
    game_slug  TEXT NOT NULL,
    device_id  TEXT NOT NULL,
    hash       TEXT NOT NULL,
    synced_at  TEXT NOT NULL,
    PRIMARY KEY (game_slug, device_id)
);
CREATE TABLE IF NOT EXISTS console_save_history (
    id           TEXT PRIMARY KEY,
    console_key  TEXT NOT NULL,
    device_id    TEXT NOT NULL,
    hash         TEXT NOT NULL,
    pushed_at    TEXT NOT NULL,
    size         INTEGER NOT NULL DEFAULT 0,
    card_format  TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS console_save_sync_baseline (
    console_key  TEXT NOT NULL,
    device_id    TEXT NOT NULL,
    hash         TEXT NOT NULL,
    synced_at    TEXT NOT NULL,
    PRIMARY KEY (console_key, device_id)
);
CREATE TABLE IF NOT EXISTS console_save_conflicts (
    id                TEXT PRIMARY KEY,
    console_key       TEXT NOT NULL,
    winner_device_id  TEXT NOT NULL DEFAULT '',
    loser_device_id   TEXT NOT NULL DEFAULT '',
    winner_hash       TEXT NOT NULL DEFAULT '',
    loser_hash        TEXT NOT NULL DEFAULT '',
    resolved_at       TEXT NOT NULL,
    status            TEXT NOT NULL DEFAULT 'open'
);
CREATE TABLE IF NOT EXISTS game_metadata (
    slug         TEXT PRIMARY KEY REFERENCES games(slug) ON DELETE CASCADE,
    synopsis     TEXT NOT NULL DEFAULT '',
    release_date TEXT NOT NULL DEFAULT '',
    cover_url    TEXT NOT NULL DEFAULT '',
    source       TEXT NOT NULL,
    fetched_at   TEXT NOT NULL
);
"""


_HARMLESS_MIGRATION_MSGS = (
    "duplicate column name",
    "table",  # "table X already exists"
    "no such column",  # DROP COLUMN on already-removed column
    "column",  # catch-all for other column-already-exists variants
)


def _try(conn: sqlite3.Connection, sql: str) -> None:
    """Execute a DDL statement, suppressing only known-harmless OperationalErrors.

    Harmless: duplicate column, table already exists, column not found.
    Any other OperationalError (e.g., SQL syntax) propagates so it isn't hidden.
    """
    try:
        conn.execute(sql)
    except sqlite3.OperationalError as exc:
        msg = str(exc).lower()
        if not any(token in msg for token in _HARMLESS_MIGRATION_MSGS):
            raise


def _migrate_blobs_to_disk(conn: sqlite3.Connection, table: str, blob_dir) -> None:
    """Move every BLOB in *table* out of SQLite into a file under blob_dir/<table>.

    Each row's bytes are written to ``blob_dir/<table>/<row id>`` and its ``size``
    column is populated, so the ``data`` column can be dropped afterwards. Rows are
    read one at a time so a large DB isn't loaded into memory all at once.
    """
    from pathlib import Path

    tdir = Path(blob_dir) / table
    tdir.mkdir(parents=True, exist_ok=True)
    ids = [r["id"] for r in conn.execute(f"SELECT id FROM {table}").fetchall()]
    for blob_id in ids:
        row = conn.execute(f"SELECT data FROM {table} WHERE id = ?", (blob_id,)).fetchone()
        data = bytes(row["data"]) if row and row["data"] is not None else b""
        (tdir / blob_id).write_bytes(data)
        conn.execute(f"UPDATE {table} SET size = ? WHERE id = ?", (len(data), blob_id))


def _migrate(conn: sqlite3.Connection, from_version: int, blob_dir=None) -> None:
    """Apply incremental migrations for databases older than _SCHEMA_VERSION.

    `blob_dir` is the on-disk blob root (``<data_dir>/blobs``); required for the v8
    migration that moves save/state BLOBs out of SQLite onto disk (issue #239).
    """
    if from_version < 1:
        # Add columns that may not exist on pre-versioned databases
        _try(conn, "ALTER TABLE game_devices ADD COLUMN state_path TEXT NOT NULL DEFAULT ''")
        _try(conn, "ALTER TABLE game_devices ADD COLUMN rom_folder_path TEXT NOT NULL DEFAULT ''")
        _try(conn, "ALTER TABLE games ADD COLUMN console TEXT DEFAULT ''")
        _try(conn, "ALTER TABLE devices ADD COLUMN last_ip TEXT")
        _try(conn, "ALTER TABLE devices ADD COLUMN last_seen_at TEXT")
        # Drop the per-device UUID token — auth is now PIN-based (see api.py _auth).
        # SQLite 3.35+ supports DROP COLUMN; the constraint is on 'token' not 'id' so FKs are safe.
        _try(conn, "ALTER TABLE devices DROP COLUMN token")
    if from_version < 2:
        _try(conn, "ALTER TABLE events ADD COLUMN rom_path TEXT")
    if from_version < 3:
        _try(conn, """CREATE TABLE IF NOT EXISTS rom_transfers (
            id               TEXT PRIMARY KEY,
            slug             TEXT NOT NULL REFERENCES games(slug) ON DELETE CASCADE,
            from_device_id   TEXT NOT NULL REFERENCES devices(id),
            to_device_id     TEXT NOT NULL REFERENCES devices(id),
            destination_path TEXT NOT NULL DEFAULT '',
            staged_file      TEXT NOT NULL DEFAULT '',
            status           TEXT NOT NULL DEFAULT 'pending',
            queued_at        TEXT NOT NULL,
            completed_at     TEXT
        )""")
    if from_version < 4:
        _try(conn, """CREATE TABLE IF NOT EXISTS rom_pull_requests (
            id               TEXT PRIMARY KEY,
            slug             TEXT NOT NULL REFERENCES games(slug) ON DELETE CASCADE,
            from_device_id   TEXT NOT NULL REFERENCES devices(id),
            to_device_id     TEXT NOT NULL REFERENCES devices(id),
            destination_path TEXT NOT NULL DEFAULT '',
            status           TEXT NOT NULL DEFAULT 'pending',
            requested_at     TEXT NOT NULL,
            fulfilled_at     TEXT
        )""")
    if from_version < 5:
        _try(conn, """CREATE TABLE IF NOT EXISTS console_defs (
            key              TEXT PRIMARY KEY,
            label            TEXT NOT NULL,
            abbr             TEXT NOT NULL,
            suggestions      TEXT NOT NULL DEFAULT ''
        )""")
        _try(conn, """CREATE TABLE IF NOT EXISTS system_defs (
            extension        TEXT PRIMARY KEY,
            name             TEXT NOT NULL,
            save_exts        TEXT NOT NULL
        )""")
        _try(conn, """CREATE TABLE IF NOT EXISTS core_defs (
            id               TEXT PRIMARY KEY,
            console_key      TEXT NOT NULL REFERENCES console_defs(key),
            system_extension TEXT NOT NULL REFERENCES system_defs(extension),
            lib_name         TEXT NOT NULL,
            folder_name      TEXT NOT NULL
        )""")
        _try(conn, """CREATE TABLE IF NOT EXISTS console_folder_names (
            console_key      TEXT NOT NULL REFERENCES console_defs(key),
            folder_name      TEXT NOT NULL,
            PRIMARY KEY (console_key, folder_name)
        )""")
        _try(conn, """CREATE TABLE IF NOT EXISTS standalone_emulators (
            id               TEXT PRIMARY KEY,
            console_key      TEXT NOT NULL REFERENCES console_defs(key),
            label            TEXT NOT NULL,
            native_bins      TEXT NOT NULL DEFAULT '',
            flatpak_id       TEXT,
            flatpak_exec     TEXT,
            save_dir_template TEXT NOT NULL
        )""")
    if from_version < 6:
        # Add console_key column to core_defs if it doesn't exist
        try:
            conn.execute("SELECT console_key FROM core_defs LIMIT 1")
        except sqlite3.OperationalError:
            # Column doesn't exist, add it
            _try(conn, "ALTER TABLE core_defs ADD COLUMN console_key TEXT REFERENCES console_defs(key)")
            # Clear old core_defs rows without console_key so they'll be re-seeded
            conn.execute("DELETE FROM core_defs WHERE console_key IS NULL")
    if from_version < 7:
        # Record each staged ROM's SHA256 so the receiver can verify its download (issue #214).
        _try(conn, "ALTER TABLE rom_transfers ADD COLUMN sha256 TEXT")
    if from_version < 8:
        # Move save/state BLOBs out of SQLite onto disk to keep the DB small (#239).
        _try(conn, "ALTER TABLE saves ADD COLUMN size INTEGER NOT NULL DEFAULT 0")
        _try(conn, "ALTER TABLE states ADD COLUMN size INTEGER NOT NULL DEFAULT 0")
        if blob_dir is not None:
            for table in ("saves", "states"):
                _migrate_blobs_to_disk(conn, table, blob_dir)
            _try(conn, "ALTER TABLE saves DROP COLUMN data")
            _try(conn, "ALTER TABLE states DROP COLUMN data")
    if from_version < 9:
        # Central record of auto-resolved save divergences for the GUI Conflicts
        # panel (issue #243).
        _try(conn, """CREATE TABLE IF NOT EXISTS save_conflicts (
            id                TEXT PRIMARY KEY,
            game_slug         TEXT NOT NULL REFERENCES games(slug) ON DELETE CASCADE,
            winner_device_id  TEXT NOT NULL DEFAULT '',
            loser_device_id   TEXT NOT NULL DEFAULT '',
            winner_hash       TEXT NOT NULL DEFAULT '',
            loser_hash        TEXT NOT NULL DEFAULT '',
            resolved_at       TEXT NOT NULL,
            status            TEXT NOT NULL DEFAULT 'open'
        )""")
    if from_version < 10:
        # Network-drive ROM source + on-demand local copies (issue #255).
        # Per-console network/local roots (this device's NAS mount + local copy dest).
        _try(conn, "ALTER TABLE consoles ADD COLUMN device_network_folder TEXT NOT NULL DEFAULT ''")
        _try(conn, "ALTER TABLE consoles ADD COLUMN device_local_folder TEXT NOT NULL DEFAULT ''")
        # Per-game source + portable rel-path + localized copy + master hash.
        # Existing rows default to rom_source='local' so current launches are unaffected.
        _try(conn, "ALTER TABLE game_devices ADD COLUMN rom_source TEXT NOT NULL DEFAULT 'local'")
        _try(conn, "ALTER TABLE game_devices ADD COLUMN rom_rel_path TEXT NOT NULL DEFAULT ''")
        _try(conn, "ALTER TABLE game_devices ADD COLUMN local_rom_path TEXT NOT NULL DEFAULT ''")
        _try(conn, "ALTER TABLE game_devices ADD COLUMN rom_sha256 TEXT NOT NULL DEFAULT ''")
    if from_version < 11:
        # Standalone emulators gain an extensible per-emulator dir-template blob
        # (native/flatpak → save/state/memcard templates) so PCSX2 etc. can carry
        # their state + memory-card dirs without further migrations (issue #292).
        _try(conn, "ALTER TABLE standalone_emulators ADD COLUMN dirs_json TEXT NOT NULL DEFAULT '{}'")
    if from_version < 12:
        # PS2/PCSX2 (issue #293): a console's scannable ROM extensions, decoupled
        # from core-derived system_keys, so a standalone-only console (no libretro
        # core, e.g. PS2) still scans the right extensions; and per-emulator launch
        # args so PCSX2 boots with `-batch -fullscreen`.
        _try(conn, "ALTER TABLE console_defs ADD COLUMN rom_extensions TEXT NOT NULL DEFAULT ''")
        _try(conn, "ALTER TABLE standalone_emulators ADD COLUMN launch_args TEXT NOT NULL DEFAULT ''")
    if from_version < 13:
        # Console-scoped shared save: one memory card per console (PS2), shared
        # across every game on that console, reconciled around any launch (#295).
        _try(conn, """CREATE TABLE IF NOT EXISTS console_saves (
            console_key      TEXT PRIMARY KEY,
            device_id        TEXT NOT NULL,
            hash             TEXT NOT NULL,
            pushed_at        TEXT NOT NULL,
            size             INTEGER NOT NULL
        )""")
    if from_version < 14:
        # Generic single-value server-wide settings (issue #322) — currently
        # used for the shared SteamGridDB API key (entered once on the server
        # device, fetched by every connected device), but kept generic so a
        # future single server-wide setting doesn't need its own migration.
        _try(conn, """CREATE TABLE IF NOT EXISTS server_settings (
            key   TEXT PRIMARY KEY,
            value TEXT
        )""")
    if from_version < 15:
        # A manually-picked SteamGridDB game match, remembered per game so
        # every device sees the same pinned artwork source instead of each
        # re-searching independently (issue #325).
        _try(conn, "ALTER TABLE games ADD COLUMN sgdb_game_id INTEGER")
    if from_version < 16:
        # Libretro database names per console (';'-joined, e.g. "Sony -
        # PlayStation"), matched against each installed core's .info `database`
        # field so ANY core for a supported console is recognized without being
        # hardcoded in a core list (issue #400).
        _try(conn, "ALTER TABLE console_defs ADD COLUMN databases TEXT NOT NULL DEFAULT ''")
    if from_version < 17:
        # Dolphin's GC memory card can be either a flat file or a nested
        # GCI-folder tree, user-configured independently per device; a mismatch
        # doesn't crash but silently stops saves from actually propagating
        # between devices (issue #428). Tag each push with the pushing device's
        # configured format so a pulling device can detect a mismatch before
        # merging incompatible card layouts together.
        _try(conn, "ALTER TABLE console_saves ADD COLUMN card_format TEXT NOT NULL DEFAULT ''")
    if from_version < 18:
        # Distinguishes a plain single-file ROM push from a Switch
        # whole-folder push ('rom-folder', issue #441) — the receiving side
        # tars the whole game folder (base ROM + any update/DLC files sitting
        # alongside it) into a new per-game folder instead of writing one
        # file. Existing rows default to 'rom', preserving current behavior.
        _try(conn, "ALTER TABLE rom_transfers ADD COLUMN kind TEXT NOT NULL DEFAULT 'rom'")
    if from_version < 20:
        # Mirrors rom_transfers.kind (migration 18) on the pull-request side —
        # a Switch pull request tags kind='rom-folder' so the fulfilling
        # device tars up the whole game folder instead of uploading just the
        # ROM file (issue #441). Deliberately NOT migration 19: an earlier,
        # since-reverted iteration of this branch used 19 for a different
        # column (game_devices.update_paths) — a dev DB that already ran that
        # one has its user_version stuck at 19, which would make `from_version
        # < 19` false forever and permanently skip this ALTER. Bumping to a
        # fresh number is the only safe fix once any DB has advanced past a
        # version number, even a pre-release one.
        _try(conn, "ALTER TABLE rom_pull_requests ADD COLUMN kind TEXT NOT NULL DEFAULT 'rom'")
    if from_version < 21:
        # The Switch NAND save path is keyed by a 16-hex title ID that's
        # stable per game and derivable from the scene's bracketed-tag ROM
        # filename convention (_SWITCH_TITLE_ID_RE) — stored once, server-side
        # and shared across every device, instead of re-derived from each
        # device's own local filename on every launch (which silently breaks
        # if a device's copy was renamed and lost the tag). Lets a device
        # match/pre-seed its save deterministically by ID rather than only
        # ever guessing from post-launch write detection (issue #443).
        _try(conn, "ALTER TABLE games ADD COLUMN switch_title_id TEXT NOT NULL DEFAULT ''")
    if from_version < 22:
        # A communal pool of Switch mod folders (Eden's load/<title-id>/<mod-
        # name>/, issue #444), keyed by title ID rather than per-device — any
        # device can push a mod it has locally, and every other device with
        # the same game can pull it down. Purely additive: no history/
        # versioning like saves have, and nothing here ever deletes a pool
        # entry when a device removes its own local copy.
        _try(conn, """CREATE TABLE IF NOT EXISTS switch_mods (
            title_id   TEXT NOT NULL,
            mod_name   TEXT NOT NULL,
            size       INTEGER NOT NULL DEFAULT 0,
            pushed_by  TEXT NOT NULL REFERENCES devices(id),
            pushed_at  TEXT NOT NULL,
            PRIMARY KEY (title_id, mod_name)
        )""")
    if from_version < 23:
        # Per-device save-sync baseline (issue #460): the hash each device last
        # successfully pushed or pulled for a game's save, recorded automatically
        # by the push/pull API handlers. A separate table rather than columns on
        # `game_devices` — that table's `set_game_device` does INSERT OR REPLACE,
        # so an unrelated update (save-path adoption, title-ID backfill) would
        # silently wipe a baseline column back to blank if it lived there.
        # Lets `_reconcile_save` tell "this device's own copy hasn't changed
        # since it last agreed with the server" (routine catch-up pull, not a
        # conflict) apart from "both sides changed independently since we last
        # agreed" (a genuine divergence) — previously any hash mismatch between
        # local and server was flagged as a conflict, which fired on every
        # ordinary cross-device pull.
        _try(conn, """CREATE TABLE IF NOT EXISTS save_sync_baseline (
            game_slug  TEXT NOT NULL,
            device_id  TEXT NOT NULL,
            hash       TEXT NOT NULL,
            synced_at  TEXT NOT NULL,
            PRIMARY KEY (game_slug, device_id)
        )""")
    if from_version < 24:
        # Generation history for a shared console memcard (PS2/DC/GC/PSP/3DS,
        # issue #480) — `console_saves` only ever kept the single current copy,
        # so those 5 consoles had no equivalent of the per-game `saves`/`states`
        # tables' 20-generation rollback (SaveHistory/restore silently did
        # nothing for them). Same shape as saves/states plus `card_format`, so a
        # restored GC generation carries its format tag forward for the
        # push-time mismatch check (#428) instead of losing it on rollback.
        _try(conn, """CREATE TABLE IF NOT EXISTS console_save_history (
            id           TEXT PRIMARY KEY,
            console_key  TEXT NOT NULL,
            device_id    TEXT NOT NULL,
            hash         TEXT NOT NULL,
            pushed_at    TEXT NOT NULL,
            size         INTEGER NOT NULL DEFAULT 0,
            card_format  TEXT NOT NULL DEFAULT ''
        )""")
    if from_version < 25:
        # Console-scoped equivalent of save_sync_baseline (#460) for the shared-
        # memcard consoles (PS2/DC/GC/PSP/3DS, issue #481) — those 5 consoles
        # were the one place #460's fix never reached: _MemcardClient.
        # get_save_sync_baseline hardcoded None, so they kept the old, noisier
        # "any hash mismatch = conflict" behavior every other console stopped
        # seeing months ago. Same shape as save_sync_baseline, keyed by
        # console_key instead of game_slug.
        _try(conn, """CREATE TABLE IF NOT EXISTS console_save_sync_baseline (
            console_key  TEXT NOT NULL,
            device_id    TEXT NOT NULL,
            hash         TEXT NOT NULL,
            synced_at    TEXT NOT NULL,
            PRIMARY KEY (console_key, device_id)
        )""")
    if from_version < 26:
        # Console-scoped equivalent of save_conflicts (#243) for shared-memcard
        # consoles (PS2/DC/GC/PSP/3DS, issue #482) — save_conflicts.game_slug is
        # a hard FK to games(slug), so a divergence on a console-wide card (no
        # game row backs it) had nowhere to go; _MemcardClient.report_conflict
        # was a hardcoded no-op. Same shape as save_conflicts minus the games FK,
        # keyed by console_key instead. A separate table rather than making
        # game_slug nullable on save_conflicts — keeps that table's existing FK
        # cascade-on-game-delete behavior intact for the per-game rows.
        _try(conn, """CREATE TABLE IF NOT EXISTS console_save_conflicts (
            id                TEXT PRIMARY KEY,
            console_key       TEXT NOT NULL,
            winner_device_id  TEXT NOT NULL DEFAULT '',
            loser_device_id   TEXT NOT NULL DEFAULT '',
            winner_hash       TEXT NOT NULL DEFAULT '',
            loser_hash        TEXT NOT NULL DEFAULT '',
            resolved_at       TEXT NOT NULL,
            status            TEXT NOT NULL DEFAULT 'open'
        )""")
    if from_version < 27:
        # Which consoles share a single memcard/state layout across every game
        # used to be three independently hardcoded literals (run_ps2.py's
        # _SHARED_MEMCARD_CONSOLES/_SHARED_STATE_CONSOLES plus two separate TS
        # copies in scan.ts and console-import/helpers.ts, the latter two
        # already drifted out of sync with each other) — issue #490. Now a
        # DB-backed flag on console_defs itself, seeded from
        # cli/consoles_data.py, so the GUI reads it off the /console-defs API
        # response it already fetches instead of maintaining its own copy.
        _try(conn, "ALTER TABLE console_defs ADD COLUMN shared_memcard INTEGER NOT NULL DEFAULT 0")
        _try(conn, "ALTER TABLE console_defs ADD COLUMN shared_state INTEGER NOT NULL DEFAULT 0")
    if from_version < 28:
        # Per-game metadata cache + manual overrides (issue #578).
        _try(conn, """CREATE TABLE IF NOT EXISTS game_metadata (
    slug         TEXT PRIMARY KEY REFERENCES games(slug) ON DELETE CASCADE,
    synopsis     TEXT NOT NULL DEFAULT '',
    release_date TEXT NOT NULL DEFAULT '',
    cover_url    TEXT NOT NULL DEFAULT '',
    source       TEXT NOT NULL,
    fetched_at   TEXT NOT NULL
)""")
    if from_version < 29:
        # Additional ROM folders per console, a JSON list (issue #629).
        _try(conn, "ALTER TABLE consoles ADD COLUMN device_extra_folders TEXT NOT NULL DEFAULT '[]'")
    # v30 is intentionally empty: the closed #642 branch stamped some databases
    # v30 with its own columns, so a v30 block here would be skipped for them (#647).
    if from_version < 31:
        # Marker-file UUID of the share behind device_network_folder; equal IDs on
        # different devices mean the same remote location (#644).
        _try(conn, "ALTER TABLE consoles ADD COLUMN network_share_id TEXT NOT NULL DEFAULT ''")
    if from_version < 32:
        # Server-resolved (ARP) MAC of the device's NIC; devices sharing one are
        # the same machine under a regenerated UUID and get merged (#656).
        _try(conn, "ALTER TABLE devices ADD COLUMN mac TEXT")
    if from_version < 33:
        # This device's Eden profile folder; Switch saves live only in
        # <nand root>/<profile>/<title id> on each device (#727).
        _try(conn, "ALTER TABLE consoles ADD COLUMN switch_profile_id TEXT NOT NULL DEFAULT ''")
    if from_version < 34:
        # This device's ROM file size; with the basename it identifies the same
        # ROM across devices for network matching and duplicate prevention (#731).
        _try(conn, "ALTER TABLE game_devices ADD COLUMN rom_size INTEGER NOT NULL DEFAULT 0")
    if from_version < 35:
        # Console memory cards now live only in console_save_history (#737); give any
        # card that only existed in the retired console_saves table a history row.
        if blob_dir is not None:
            _backfill_console_cards(conn, blob_dir)
    if from_version < 36:
        # Every stored blob gets the #478 envelope so clients never sniff (#738).
        # Runs after v35 so backfilled console cards are converted too.
        if blob_dir is not None:
            _envelope_legacy_blobs(blob_dir)
    if from_version < 37:
        # Files no row references (leaked by pre-#750 device removal) move aside once.
        if blob_dir is not None:
            _quarantine_orphan_blobs(conn, blob_dir)
    if from_version < 38:
        # Every stored blob becomes the manifest format (#739); runs after v36
        # (envelopes) and v37 (orphans moved aside, so only referenced files convert).
        if blob_dir is not None:
            from server.store.tree_migration import convert_blobs_to_tree
            convert_blobs_to_tree(conn, blob_dir)
    if from_version < 39:
        # One favorite flag per game, shared by every device (#755).
        _try(conn, "ALTER TABLE games ADD COLUMN favorite INTEGER NOT NULL DEFAULT 0")
    if from_version < 40:
        # Shared save groups (#756): '' = own timeline, else the group root's slug.
        _try(conn, "ALTER TABLE games ADD COLUMN save_owner TEXT NOT NULL DEFAULT ''")
    if from_version < 41:
        # Per-device baseline for states, like save_sync_baseline (#762). Starts empty:
        # guessing it from past pushes could let a device push over a restored state.
        _try(conn, """CREATE TABLE IF NOT EXISTS state_sync_baseline (
            game_slug  TEXT NOT NULL,
            device_id  TEXT NOT NULL,
            hash       TEXT NOT NULL,
            synced_at  TEXT NOT NULL,
            PRIMARY KEY (game_slug, device_id)
        )""")
        # Linked games used to share the root's save baseline, which made one game's old
        # file look like a local change. Forget those; the next sync records one per game.
        _try(conn, """DELETE FROM save_sync_baseline WHERE game_slug IN (
            SELECT slug FROM games WHERE save_owner <> ''
            UNION SELECT save_owner FROM games WHERE save_owner <> '')""")
    conn.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")


def _quarantine_orphan_blobs(conn: sqlite3.Connection, blob_dir) -> None:
    """Move blob files with no matching row to ``blob_dir/.orphaned/<table>/`` (#750).

    Nothing is deleted: they may hold a save a past device removal dropped. Skips
    ``.part`` files and anything outside the five blob tables (``.uploads``
    staging). Idempotent; a missing table/dir or a failed move is skipped."""
    import os
    import sys
    from pathlib import Path

    def names(sql: str):
        try:
            return {r[0] for r in conn.execute(sql)}
        except sqlite3.OperationalError:
            return None  # table absent/unreadable: skip it, never treat all files as orphans

    known = {
        "saves": names("SELECT id FROM saves"),
        "states": names("SELECT id FROM states"),
        "console_save_history": names("SELECT id FROM console_save_history"),
        "console_saves": names("SELECT console_key FROM console_saves"),
        # same layout as SwitchModMixin._mod_blob_path
        "switch_mods": names("SELECT title_id || '/' || mod_name || '.tar' FROM switch_mods"),
    }
    root = Path(blob_dir)
    moved = size = 0
    for table, keep in known.items():
        d = root / table
        if keep is None or not d.is_dir():
            continue
        for f in sorted(d.rglob("*")):
            rel = f.relative_to(d).as_posix()
            if not f.is_file() or rel in keep or f.name.endswith(".part"):
                continue
            dest = root / ".orphaned" / table / rel
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                n = f.stat().st_size
                os.replace(f, dest)
            except OSError as e:
                print(f"emusync: v37 could not quarantine {f}: {e}", file=sys.stderr)
                continue
            moved += 1
            size += n
    if moved:
        print(f"emusync: v37 moved {moved} orphaned blob file(s), {size / 1e9:.2f} GB, to {root / '.orphaned'}",
              file=sys.stderr)


def _envelope_legacy_blobs(blob_dir) -> None:
    """Wrap each un-enveloped blob file once (#738). Idempotent (enveloped files
    are skipped), crash-safe (``.part`` + ``os.replace``), DB rows untouched since
    hashes are envelope-free. A missing dir or unreadable file is skipped, never
    failing startup."""
    import sys
    from pathlib import Path
    from server.store.blobs import _envelope_file_in_place

    tables = {"saves": False, "console_save_history": False, "console_saves": False,
              "switch_mods": False, "states": True}
    for table, states in tables.items():
        d = Path(blob_dir) / table
        if not d.is_dir():
            continue
        for f in sorted(d.rglob("*")):
            if not f.is_file() or f.name.endswith(".part"):
                continue
            try:
                _envelope_file_in_place(f, states)
            except OSError as e:
                print(f"emusync: v36 could not convert {f}: {e}", file=sys.stderr)


def _backfill_console_cards(conn: sqlite3.Connection, blob_dir) -> None:
    """Copy each console_saves card with no matching console_save_history
    generation into history (#737). Idempotent: a card whose hash already has a
    history row is skipped, and the console_saves row/file are left untouched
    (the table is retired, never dropped). A card whose blob file is gone is
    skipped rather than failing startup."""
    import shutil
    import uuid
    from pathlib import Path

    have = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name IN ('console_saves', 'console_save_history')"
    )}
    if have != {"console_saves", "console_save_history"}:
        return  # nothing to backfill (partial/synthetic DB)
    hist_dir = Path(blob_dir) / "console_save_history"
    for card in conn.execute(
        "SELECT console_key, device_id, hash, pushed_at, size, card_format FROM console_saves"
    ).fetchall():
        if conn.execute(
            "SELECT 1 FROM console_save_history WHERE console_key = ? AND hash = ?",
            (card["console_key"], card["hash"]),
        ).fetchone():
            continue
        src = Path(blob_dir) / "console_saves" / card["console_key"]
        if not src.is_file():
            continue
        blob_id = str(uuid.uuid4())
        hist_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, hist_dir / blob_id)
        conn.execute(
            "INSERT INTO console_save_history (id, console_key, device_id, hash, pushed_at, size, card_format) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (blob_id, card["console_key"], card["device_id"], card["hash"], card["pushed_at"],
             card["size"], card["card_format"] or ""),
        )
    conn.commit()
