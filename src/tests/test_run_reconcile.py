"""Unit tests for the `emusync run` wrapper's save-reconciliation policy,
offline-play logging, and local game-device cache (issue #5).

These cover the pure decision logic and the on-disk helpers — no server needed.
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from cli.common import _parse_iso_utc as _parse_iso
from cli.run import (
    _cache_game_device,
    _decide_save_action,
    _load_cached_game_device,
    _log_offline_play,
    _log_save_conflict,
    _reconcile_save,
    _resolve_written_save,
    _resolve_written_state,
    _run_offline,
    _save_is_safe_to_push,
    _sigterm_handler,
)
from server.sync_client import GameDeviceConfig

NOW = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
EARLIER = NOW - timedelta(hours=2)
LATER = NOW + timedelta(hours=2)


def _meta(hash_: str, pushed_at: datetime) -> dict:
    return {"hash": hash_, "pushed_at": pushed_at.isoformat()}


# ── _decide_save_action ────────────────────────────────────────────────────────

def test_no_local_no_server_is_noop():
    assert _decide_save_action(None, None, None) == "noop"


def test_no_local_but_server_pulls():
    assert _decide_save_action(None, None, _meta("abc", NOW)) == "pull"


def test_local_but_no_server_pushes():
    assert _decide_save_action("abc", NOW, None) == "push"


def test_identical_hashes_noop():
    assert _decide_save_action("same", NOW, _meta("same", EARLIER)) == "noop"


def test_divergence_local_newer_pushes():
    # local changed more recently than the server's pushed_at → local wins
    assert _decide_save_action("local", LATER, _meta("server", NOW)) == "push"


def test_divergence_server_newer_pulls():
    assert _decide_save_action("local", EARLIER, _meta("server", NOW)) == "pull"


def test_divergence_unparseable_server_time_defaults_to_push():
    assert _decide_save_action("local", NOW, {"hash": "server", "pushed_at": "garbage"}) == "push"


def test_divergence_missing_local_mtime_pulls():
    # local hash present but mtime unknown → don't risk clobbering server
    assert _decide_save_action("local", None, _meta("server", NOW)) == "pull"


# ── _save_is_safe_to_push (truncated/zero-byte guard, issue #213) ────────────────

def test_zero_byte_save_is_never_safe():
    # A 0-byte save (crashed emulator) must never overwrite the server copy.
    assert _save_is_safe_to_push(0, 32768) is False


def test_zero_byte_save_unsafe_even_with_no_server_copy():
    assert _save_is_safe_to_push(0, None) is False


def test_first_nonempty_save_is_safe_when_server_has_none():
    assert _save_is_safe_to_push(32768, None) is True
    assert _save_is_safe_to_push(32768, 0) is True


def test_same_size_save_is_safe():
    assert _save_is_safe_to_push(32768, 32768) is True


def test_grown_save_is_safe():
    assert _save_is_safe_to_push(65536, 32768) is True


def test_drastically_shrunk_save_is_unsafe():
    # Shrunk below the 50% floor — looks truncated.
    assert _save_is_safe_to_push(1000, 32768) is False


def test_mild_shrink_within_floor_is_safe():
    # Exactly at the floor is allowed; just above stays allowed.
    assert _save_is_safe_to_push(16384, 32768) is True
    assert _save_is_safe_to_push(20000, 32768) is True


# ── _notify (auto-dismissing desktop toast, issue #218) ──────────────────────────

def test_notify_sends_expiring_non_critical_toast(monkeypatch):
    import cli.run_conflicts as conflicts_module

    captured = {}

    def fake_popen(cmd, **kwargs):
        captured["cmd"] = cmd
        return SimpleNamespace()

    monkeypatch.setattr(conflicts_module.subprocess, "Popen", fake_popen)
    conflicts_module._notify("title", "message")

    cmd = captured["cmd"]
    # 3-second expiry so the toast auto-hides, and NOT critical (which would
    # make compositors keep it on screen forever).
    assert "-t" in cmd and cmd[cmd.index("-t") + 1] == "3000"
    assert "--urgency=critical" not in cmd


# ── _parse_iso ──────────────────────────────────────────────────────────────────

def test_parse_iso_handles_naive_and_aware_and_bad():
    assert _parse_iso(NOW.isoformat()) == NOW
    naive = _parse_iso("2026-06-01T12:00:00")
    assert naive is not None and naive.tzinfo is timezone.utc
    assert _parse_iso("nope") is None
    assert _parse_iso(None) is None


# ── game-device cache ───────────────────────────────────────────────────────────

def test_game_device_cache_round_trip(tmp_path):
    cfg = SimpleNamespace(data_dir=str(tmp_path))
    gd = GameDeviceConfig(
        rom_path="/roms/x.gba", save_path="/saves/x.srm",
        launch_command="ra x.gba", state_path="/states/X", rom_folder_path="/roms",
    )
    assert _load_cached_game_device(cfg, "x") is None
    _cache_game_device(cfg, "x", gd)
    loaded = _load_cached_game_device(cfg, "x")
    assert loaded is not None
    assert loaded.save_path == "/saves/x.srm"
    assert loaded.state_path == "/states/X"
    assert loaded.launch_command == "ra x.gba"


def test_game_device_cache_updates_offline_index(tmp_path):
    """Caching a game with a name/console updates the sibling offline index
    (issue #383) the GUI reads to build a fallback list when the server is
    unreachable — without breaking `_load_cached_game_device`'s GameDeviceConfig
    round-trip, since that file must not carry extra keys."""
    cfg = SimpleNamespace(data_dir=str(tmp_path))
    gd = GameDeviceConfig(rom_path="/roms/x.gba", save_path="/saves/x.srm")
    _cache_game_device(cfg, "x", gd, game_name="X Game", console="GBA")

    index_path = Path(tmp_path) / "game_cache" / "_offline_index.json"
    assert index_path.exists()
    index = json.loads(index_path.read_text())
    assert index == {"x": {"name": "X Game", "console": "GBA"}}

    # A later cache for a different slug is additive, not a wipe.
    gd2 = GameDeviceConfig(rom_path="/roms/y.gba", save_path="/saves/y.srm")
    _cache_game_device(cfg, "y", gd2, game_name="Y Game", console="GBA")
    index = json.loads(index_path.read_text())
    assert set(index.keys()) == {"x", "y"}

    # The per-slug cache file is unaffected — still loads as a clean GameDeviceConfig.
    loaded = _load_cached_game_device(cfg, "x")
    assert loaded is not None
    assert loaded.save_path == "/saves/x.srm"

    # No name/console passed (e.g. `client.get_game` failed) — index untouched.
    gd3 = GameDeviceConfig(rom_path="/roms/z.gba", save_path="/saves/z.srm")
    _cache_game_device(cfg, "z", gd3)
    index = json.loads(index_path.read_text())
    assert "z" not in index


# ── offline play log ────────────────────────────────────────────────────────────

# ── conflict warning + log (#5) ─────────────────────────────────────────────────

class _FakeClient:
    """Minimal stand-in for SyncClient — records which sync action ran.
    (Not a DB mock; the project's no-mocks rule is about SQLite.)"""

    def __init__(self, meta, server_hash="server-hash", baseline=None):
        self._meta = meta
        self._server_hash = server_hash
        self._baseline = baseline
        self.pushed = False
        self.pulled = False
        self.reported_conflict = None

    def get_save_meta(self, slug):
        if isinstance(self._meta, Exception):
            raise self._meta  # simulate a failed request (#717)
        return self._meta

    def get_save_sync_baseline(self, slug):
        return self._baseline

    def push_save(self, slug, path):
        self.pushed = True
        return "local-hash"

    def pull_save(self, slug, path):
        self.pulled = True
        return True, self._server_hash

    def report_conflict(self, slug, winner_device_id, loser_device_id, winner_hash, loser_hash):
        self.reported_conflict = {
            "slug": slug, "winner_device_id": winner_device_id, "loser_device_id": loser_device_id,
            "winner_hash": winner_hash, "loser_hash": loser_hash,
        }
        return {"id": "c1", "resolved_at": NOW.isoformat()}


def _write_save(path: Path, data: bytes, mtime: datetime) -> None:
    path.write_bytes(data)
    os.utime(path, (mtime.timestamp(), mtime.timestamp()))


def test_reconcile_local_newer_conflict_pushes_warns_and_logs(tmp_path):
    save = tmp_path / "s.srm"
    _write_save(save, b"LOCAL-NEW", NOW)  # local edited "now"
    server_meta = {"hash": "server-old", "pushed_at": EARLIER.isoformat(), "device_id": "dev-server"}
    cfg = SimpleNamespace(data_dir=str(tmp_path), device_id="dev-local")
    client = _FakeClient(server_meta)

    _reconcile_save(client, cfg, "metroid", str(save))

    assert client.pushed and not client.pulled
    conflicts = json.loads((tmp_path / "save_conflicts.json").read_text())
    assert len(conflicts) == 1
    assert conflicts[0]["winner"] == "local"
    assert conflicts[0]["server_hash"] == "server-old"
    # The conflict is also reported to the server (this device won) — issue #243.
    assert client.reported_conflict is not None
    assert client.reported_conflict["winner_device_id"] == "dev-local"
    assert client.reported_conflict["loser_device_id"] == "dev-server"


def test_reconcile_server_newer_conflict_pulls_warns_and_logs(tmp_path):
    save = tmp_path / "s.srm"
    _write_save(save, b"LOCAL-OLD", EARLIER)
    server_meta = {"hash": "server-new", "pushed_at": NOW.isoformat(), "device_id": "dev-server"}
    cfg = SimpleNamespace(data_dir=str(tmp_path), device_id="dev-local")
    client = _FakeClient(server_meta)

    _reconcile_save(client, cfg, "zelda", str(save))

    assert client.pulled and not client.pushed
    conflicts = json.loads((tmp_path / "save_conflicts.json").read_text())
    assert conflicts[0]["winner"] == "server"
    # Server won → it's the winner; this device's overwritten copy is the loser (#243).
    assert client.reported_conflict["winner_device_id"] == "dev-server"
    assert client.reported_conflict["loser_device_id"] == "dev-local"


def test_reconcile_no_conflict_logged_when_not_diverged(tmp_path):
    # Server has no save → push, but this is not a divergence, so no conflict log.
    save = tmp_path / "s.srm"
    _write_save(save, b"DATA", NOW)
    cfg = SimpleNamespace(data_dir=str(tmp_path))
    client = _FakeClient(None)

    _reconcile_save(client, cfg, "g", str(save))

    assert client.pushed
    assert not (tmp_path / "save_conflicts.json").exists()


def test_reconcile_stale_local_untouched_since_baseline_is_not_a_conflict(tmp_path):
    """Regression (#460): pull-to-A -> play -> push -> pull-to-B, where B has an
    old local save it hasn't touched since it last actually synced. B's stored
    hash differs from the server's current hash (A moved it), but B's local
    file is exactly what B last agreed on — not a real divergence, just B
    catching up. Must pull quietly: no conflict log, no server report."""
    save = tmp_path / "s.srm"
    old_data = b"OLD-UNTOUCHED-BY-B"
    _write_save(save, old_data, EARLIER)
    old_hash = hashlib.sha256(old_data).hexdigest()
    server_meta = {"hash": "server-new-from-A", "pushed_at": NOW.isoformat(), "device_id": "dev-a"}
    cfg = SimpleNamespace(data_dir=str(tmp_path), device_id="dev-b")
    client = _FakeClient(server_meta, baseline={"hash": old_hash, "synced_at": EARLIER.isoformat()})

    _reconcile_save(client, cfg, "metroid", str(save))

    assert client.pulled and not client.pushed
    assert not (tmp_path / "save_conflicts.json").exists()
    assert client.reported_conflict is None


def test_reconcile_both_sides_moved_past_baseline_is_a_real_conflict(tmp_path):
    """Both this device and the server changed since the last point they
    actually agreed on (the baseline) — a genuine divergence, still auto-
    resolved and warned about exactly as before (#460)."""
    save = tmp_path / "s.srm"
    _write_save(save, b"LOCAL-CHANGED-SINCE-BASELINE", NOW)  # newer than server
    server_meta = {"hash": "server-changed-too", "pushed_at": EARLIER.isoformat(), "device_id": "dev-server"}
    cfg = SimpleNamespace(data_dir=str(tmp_path), device_id="dev-local")
    client = _FakeClient(server_meta, baseline={"hash": "common-ancestor-hash", "synced_at": "2026-01-01T00:00:00+00:00"})

    _reconcile_save(client, cfg, "metroid", str(save))

    assert client.pushed and not client.pulled
    conflicts = json.loads((tmp_path / "save_conflicts.json").read_text())
    assert len(conflicts) == 1
    assert conflicts[0]["winner"] == "local"
    assert client.reported_conflict is not None


def test_reconcile_shared_memcard_stale_local_untouched_is_not_a_conflict(tmp_path, live_server):
    """End-to-end proof for #481: the same #460 false-conflict scenario, but
    through a real _MemcardClient/SyncClient pair against a live server —
    _MemcardClient.get_save_sync_baseline used to hardcode None, so shared-
    memcard consoles never got #460's fix and kept flagging routine catch-up
    pulls as conflicts."""
    from cli.run_ps2 import _MemcardClient
    from server.sync_client import SyncClient

    client_a = SyncClient(live_server["host"], live_server["port"], "", "dev-a", "DeviceA")
    client_b = SyncClient(live_server["host"], live_server["port"], "", "dev-b", "DeviceB")

    card_a = tmp_path / "a" / "Mcd001.ps2"
    card_a.parent.mkdir(parents=True)
    card_a.write_bytes(b"OLD-UNTOUCHED-BY-B")
    client_a.push_console_memcard("PS2", str(card_a))

    # B pulls once — this is what establishes B's own baseline server-side.
    card_b = tmp_path / "b" / "Mcd001.ps2"
    card_b.parent.mkdir(parents=True)
    mc_b = _MemcardClient(client_b, "PS2", cfg=None)
    mc_b.pull_save("PS2", str(card_b))

    # A pushes something new; B hasn't touched its own copy since its last sync.
    card_a.write_bytes(b"NEW-FROM-A")
    client_a.push_console_memcard("PS2", str(card_a))

    cfg = SimpleNamespace(data_dir=str(tmp_path), device_id="dev-b")
    _reconcile_save(mc_b, cfg, "PS2", str(card_b))

    assert card_b.read_bytes() == b"NEW-FROM-A"  # pulled quietly
    assert not (tmp_path / "save_conflicts.json").exists()


def test_reconcile_detects_dirty_nested_gci_folder_card(tmp_path):
    """Dolphin's GCI-folder card nests changes two levels down
    (region/slot/game/*.gci) — the mtime-dirty rglob must reach that depth,
    not just PCSX2's one-level nesting, to decide push vs. pull correctly (#426)."""
    card = tmp_path / "GC"
    game_dir = card / "USA" / "Card A" / "GALE01"
    game_dir.mkdir(parents=True)
    _write_save(game_dir / "01-GALE-ZeldaWW.gci", b"LOCAL-NEW-GCI", NOW)
    server_meta = {"hash": "server-old", "pushed_at": EARLIER.isoformat(), "device_id": "dev-server"}
    cfg = SimpleNamespace(data_dir=str(tmp_path), device_id="dev-local")
    client = _FakeClient(server_meta)

    _reconcile_save(client, cfg, "gc-zelda", str(card))

    assert client.pushed and not client.pulled
    conflicts = json.loads((tmp_path / "save_conflicts.json").read_text())
    assert conflicts[0]["winner"] == "local"


def test_reconcile_blank_save_path_never_touches_cwd(tmp_path, monkeypatch):
    """Regression (#441): Switch's save path is intentionally blank before the
    game's first launch (cli/console.py's _switch_save_match). Path("") resolves
    to the cwd, which must never be hashed/pushed as if it were a save file —
    reconcile must no-op (no push, no pull) and just report the server's hash."""
    server_meta = {"hash": "server-hash", "pushed_at": NOW.isoformat(), "device_id": "dev-server"}
    cfg = SimpleNamespace(data_dir=str(tmp_path), device_id="dev-local")
    client = _FakeClient(server_meta)
    # If the empty path were resolved to the cwd, a stray file here would get
    # hashed/tarred as the "local save" — assert it never runs that far.
    monkeypatch.chdir(tmp_path)
    (tmp_path / "not_a_save.txt").write_text("decoy")

    result = _reconcile_save(client, cfg, "switch-game", "")

    assert result == "server-hash"
    assert not client.pushed and not client.pulled


def test_reconcile_blank_save_path_no_server_save_either(tmp_path):
    cfg = SimpleNamespace(data_dir=str(tmp_path), device_id="dev-local")
    client = _FakeClient(None)

    result = _reconcile_save(client, cfg, "switch-game", "")

    assert result is None
    assert not client.pushed and not client.pulled


def test_offline_play_log_appends_and_records_save(tmp_path):
    cfg = SimpleNamespace(data_dir=str(tmp_path))
    save = tmp_path / "save.srm"
    save.write_bytes(b"offline-progress")

    _log_offline_play(cfg, "metroid", NOW.isoformat(), LATER.isoformat(), str(save))
    _log_offline_play(cfg, "zelda", NOW.isoformat(), LATER.isoformat(), "")

    log = json.loads((tmp_path / "offline_plays.json").read_text())
    assert len(log) == 2
    first = log[0]
    assert first["slug"] == "metroid"
    assert first["offline"] is True
    assert first["started_at"] == NOW.isoformat()
    assert "save_hash" in first and "save_mtime" in first
    # second entry had no save file — no hash recorded, but still logged
    assert log[1]["slug"] == "zelda"
    assert "save_hash" not in log[1]


# ── offline launch derives its command from the cached config (#207) ─────────────

def test_run_offline_errors_without_cached_command(tmp_path):
    # No cached config at all → can't know how to launch, so exit non-zero.
    cfg = SimpleNamespace(data_dir=str(tmp_path))
    with pytest.raises(SystemExit) as exc:
        _run_offline(cfg, "never-played", tmp_path / ".game_pid")
    assert exc.value.code == 1


def test_run_offline_launches_using_cached_launch_command(tmp_path):
    # A game played online at least once has its launch_command cached; offline
    # launch parses it (via shlex) and runs it without any command being passed.
    cfg = SimpleNamespace(data_dir=str(tmp_path))
    save = tmp_path / "save.srm"
    save.write_bytes(b"progress")
    gd = GameDeviceConfig(
        rom_path="/roms/x.gba", save_path=str(save),
        launch_command="true", state_path="", rom_folder_path="/roms",
    )
    _cache_game_device(cfg, "x", gd)

    with pytest.raises(SystemExit) as exc:
        _run_offline(cfg, "x", tmp_path / ".game_pid")
    assert exc.value.code == 0  # `true` exits 0

    # The play was logged for later reconciliation.
    log = json.loads((tmp_path / "offline_plays.json").read_text())
    assert log[-1]["slug"] == "x"


def test_run_offline_explicit_command_overrides_cached(tmp_path):
    # Old-method fallback: an explicit command wins over the cached launch_command.
    cfg = SimpleNamespace(data_dir=str(tmp_path))
    save = tmp_path / "save.srm"
    save.write_bytes(b"progress")
    gd = GameDeviceConfig(
        rom_path="/roms/x.gba", save_path=str(save),
        launch_command="false", state_path="", rom_folder_path="/roms",  # cached cmd fails
    )
    _cache_game_device(cfg, "x", gd)

    with pytest.raises(SystemExit) as exc:
        _run_offline(cfg, "x", tmp_path / ".game_pid", command=("true",))
    assert exc.value.code == 0  # ran the override `true`, not the cached `false`


# ── old-method fallback gates on the game being imported (#207) ───────────────────

def test_run_refuses_external_command_for_unimported_game(monkeypatch, tmp_path):
    # A passed-in command for a game EmuSync doesn't know about → refuse to launch.
    import cli.run as run_mod

    cfg = SimpleNamespace(data_dir=str(tmp_path), device_id="d", device_name="pc")
    monkeypatch.setattr(run_mod.cfg_module, "load", lambda: cfg)

    class _C:
        def health(self, retries=0, retry_delay=1.5):
            return True

        def get_game_device(self, slug):
            return None  # not imported on this device

    monkeypatch.setattr(run_mod, "_client", lambda c: _C())

    with pytest.raises(SystemExit) as exc:
        run_mod.run_game.callback(game_slug="ghost", command=("retroarch", "ghost.gba"))
    assert exc.value.code == 1


def test_run_switch_never_pushes_cwd_when_save_path_still_blank(monkeypatch, tmp_path):
    """Regression (#441): if the post-launch write-detection finds nothing/is
    ambiguous, save_path stays "". Path("") resolves to the cwd — the
    post-launch push step must never treat that as the save (mirrors the
    identical guard already in _reconcile_save)."""
    import cli.run as run_mod

    monkeypatch.chdir(tmp_path)
    (tmp_path / "not_a_save.txt").write_text("decoy")  # would get swept up if the guard regresses

    cfg = SimpleNamespace(data_dir=str(tmp_path), device_id="dev-local", device_name="deck")
    monkeypatch.setattr(run_mod.cfg_module, "load", lambda: cfg)

    gd = GameDeviceConfig(
        rom_path=str(tmp_path / "game.nsp"), save_path="",
        launch_command="eden game.nsp", state_path="", rom_folder_path=str(tmp_path),
    )
    (tmp_path / "game.nsp").write_bytes(b"ROM")

    pushed_paths = []

    class _C:
        def health(self, retries=0, retry_delay=1.5):
            return True

        def get_game_device(self, slug):
            return gd

        def get_game(self, slug):
            return {"name": "Test Game", "console": "Switch"}

        def get_lock(self, slug):
            return {"locked": False}

        def acquire_lock(self, slug):
            pass

        def release_lock(self, slug):
            pass

        def get_save_meta(self, slug):
            return None

        def push_save(self, slug, path):
            pushed_paths.append(path)  # not raised — the real code catches Exception here

        def set_game_device(self, slug, updated_gd):
            pass

    monkeypatch.setattr(run_mod, "_client", lambda c: _C())
    monkeypatch.setattr(run_mod, "_launch_and_wait", lambda argv, pid_file, cwd=None: 0)
    # Nothing found this session — the exact trigger: save_path stays blank,
    # but the unguarded code used to fall through to Path("").exists() anyway.
    monkeypatch.setattr(run_mod, "_resolve_written_switch_save", lambda since: None)

    with pytest.raises(SystemExit) as exc:
        run_mod.run_game.callback(game_slug="test-game", command=())
    assert exc.value.code == 0
    assert pushed_paths == []  # blank save_path must never be pushed (Path("") == cwd)


def test_run_seeds_existing_save_before_first_switch_launch(monkeypatch, tmp_path):
    """Feature (#443): a device's first-ever session for a learned-save-path
    game plays blind, since the destination folder isn't known until after
    the session. If the server already has real progress, it must be
    pre-seeded into every existing Eden profile folder BEFORE the emulator
    launches, so whichever profile the player picks already has it loaded."""
    import cli.run as run_mod

    nand_root = tmp_path / "nand"
    profile_dir = nand_root / "profile-a"
    profile_dir.mkdir(parents=True)
    monkeypatch.setattr("cli.run_switch._SWITCH_NAND_ROOTS", (nand_root,))

    cfg = SimpleNamespace(data_dir=str(tmp_path), device_id="dev-local", device_name="deck")
    monkeypatch.setattr(run_mod.cfg_module, "load", lambda: cfg)

    rom_path = str(tmp_path / "Pokemon Legends Arceus [0100000011D90000][v0].nsp")
    Path(rom_path).write_bytes(b"ROM")
    gd = GameDeviceConfig(
        rom_path=rom_path, save_path="",
        launch_command="eden", state_path="", rom_folder_path=str(tmp_path),
    )

    events = []
    seeded_dest = str(profile_dir / "0100000011D90000")

    class _C:
        def health(self, retries=0, retry_delay=1.5):
            return True

        def get_game_device(self, slug):
            return gd

        def get_game(self, slug):
            return {"name": "Test Game", "console": "Switch"}

        def get_lock(self, slug):
            return {"locked": False}

        def acquire_lock(self, slug):
            pass

        def release_lock(self, slug):
            pass

        def get_save_meta(self, slug):
            return {"hash": "server-hash", "pushed_at": None}

        def pull_save(self, slug, path):
            events.append(("pull_save", path))
            Path(path).mkdir(parents=True, exist_ok=True)
            return True, "server-hash"

        def push_save(self, slug, path):
            events.append(("push_save", path))

        def set_game_device(self, slug, updated_gd):
            pass

    def _fake_launch(argv, pid_file, cwd=None):
        events.append(("launch", None))
        return 0

    monkeypatch.setattr(run_mod, "_client", lambda c: _C())
    monkeypatch.setattr(run_mod, "_launch_and_wait", _fake_launch)
    # The player picked the seeded profile and kept playing it — the write
    # detector finds the same folder we just seeded.
    monkeypatch.setattr(run_mod, "_resolve_written_switch_save", lambda since: seeded_dest)

    with pytest.raises(SystemExit) as exc:
        run_mod.run_game.callback(game_slug="test-game", command=())
    assert exc.value.code == 0

    assert ("pull_save", seeded_dest) in events
    # Seeding must happen BEFORE launch — that's the whole point (#443): the
    # player's first session should already have the synced save loaded.
    assert events.index(("pull_save", seeded_dest)) < events.index(("launch", None))


def test_run_matches_existing_local_save_by_stored_title_id(monkeypatch, tmp_path):
    """Feature (#443): a device that has already played this Switch game once
    finds its own save deterministically by title ID on every subsequent
    launch — save_path adopted and persisted BEFORE reconcile, rather than
    only reconciling against a blank path (the meta-only no-op branch)."""
    import cli.run as run_mod

    nand_root = tmp_path / "nand"
    title_dir = nand_root / "profile-a" / "0100000011D90000"
    title_dir.mkdir(parents=True)
    (title_dir / "save_data.bin").write_bytes(b"progress")
    monkeypatch.setattr("cli.run_switch._SWITCH_NAND_ROOTS", (nand_root,))

    cfg = SimpleNamespace(data_dir=str(tmp_path), device_id="dev-local", device_name="deck")
    monkeypatch.setattr(run_mod.cfg_module, "load", lambda: cfg)

    rom_path = str(tmp_path / "game.nsp")  # no bracketed tag — must fall back to the stored ID
    Path(rom_path).write_bytes(b"ROM")
    gd = GameDeviceConfig(
        rom_path=rom_path, save_path="",
        launch_command="eden", state_path="", rom_folder_path=str(tmp_path),
    )

    events = []
    persisted_paths = []

    class _C:
        def health(self, retries=0, retry_delay=1.5):
            return True

        def get_game_device(self, slug):
            return gd

        def get_game(self, slug):
            return {"name": "Test Game", "console": "Switch", "switch_title_id": "0100000011D90000"}

        def get_lock(self, slug):
            return {"locked": False}

        def acquire_lock(self, slug):
            pass

        def release_lock(self, slug):
            pass

        def get_save_meta(self, slug):
            return {"hash": "server-hash", "pushed_at": None}

        def pull_save(self, slug, path):
            events.append(("pull_save", path))
            return True, "server-hash"

        def push_save(self, slug, path):
            events.append(("push_save", path))
            return "local-hash"

        def set_game_device(self, slug, updated_gd):
            persisted_paths.append(updated_gd.save_path)

    monkeypatch.setattr(run_mod, "_client", lambda c: _C())
    monkeypatch.setattr(run_mod, "_launch_and_wait", lambda argv, pid_file, cwd=None: 0)
    monkeypatch.setattr(run_mod, "_resolve_written_switch_save", lambda since: None)

    with pytest.raises(SystemExit) as exc:
        run_mod.run_game.callback(game_slug="test-game", command=())
    assert exc.value.code == 0

    assert persisted_paths == [str(title_dir)]  # matched + persisted before reconcile ran
    # Reconciled against the real local save (not the blank-path no-op branch):
    # local content differs from "server-hash", so it pushed.
    assert ("push_save", str(title_dir)) in events


def test_run_backfills_switch_title_id_from_post_launch_discovery(monkeypatch, tmp_path):
    """Regression (#443): a ROM whose filename never carried the bracketed
    scene tag (real-world case — neither Arch's nor deck's copy of "Pokemon
    Legends Arceus.nsp" had one) can't derive a title ID from any device's
    filename, and the server never had one stored either. Once ANY device
    discovers the real folder post-launch (via mtime detection), its name IS
    the real title ID — must be backfilled to the server so every other
    device can match/seed by ID afterward, without depending on a filename
    convention that may not exist anywhere."""
    import cli.run as run_mod

    nand_root = tmp_path / "nand"
    monkeypatch.setattr("cli.run_switch._SWITCH_NAND_ROOTS", (nand_root,))

    cfg = SimpleNamespace(data_dir=str(tmp_path), device_id="dev-local", device_name="Arch")
    monkeypatch.setattr(run_mod.cfg_module, "load", lambda: cfg)

    rom_path = str(tmp_path / "Pokemon Legends Arceus.nsp")  # no bracketed tag
    Path(rom_path).write_bytes(b"ROM")
    gd = GameDeviceConfig(
        rom_path=rom_path, save_path="",
        launch_command="eden", state_path="", rom_folder_path=str(tmp_path),
    )
    discovered_dir = nand_root / "profile-a" / "01001F5010DFA000"

    update_calls = []

    class _C:
        def health(self, retries=0, retry_delay=1.5):
            return True

        def get_game_device(self, slug):
            return gd

        def get_game(self, slug):
            return {"name": "Pokemon Legends Arceus", "console": "Switch", "switch_title_id": ""}

        def get_lock(self, slug):
            return {"locked": False}

        def acquire_lock(self, slug):
            pass

        def release_lock(self, slug):
            pass

        def get_save_meta(self, slug):
            return None

        def push_save(self, slug, path):
            return "local-hash"

        def set_game_device(self, slug, updated_gd):
            pass

        def update_game(self, slug, name, switch_title_id=""):
            update_calls.append((slug, name, switch_title_id))

    monkeypatch.setattr(run_mod, "_client", lambda c: _C())
    monkeypatch.setattr(run_mod, "_launch_and_wait", lambda argv, pid_file, cwd=None: 0)
    monkeypatch.setattr(run_mod, "_resolve_written_switch_save", lambda since: str(discovered_dir))

    with pytest.raises(SystemExit) as exc:
        run_mod.run_game.callback(game_slug="pokemon-legends-arceus", command=())
    assert exc.value.code == 0

    assert update_calls == [("pokemon-legends-arceus", "Pokemon Legends Arceus", "01001F5010DFA000")]


def test_run_syncs_switch_mods_with_resolved_title_id_before_launch(monkeypatch, tmp_path):
    """Feature (#444): a Switch launch triggers the lightweight mod sync using
    whichever title ID was resolved (stored server-side here), and does so
    before the emulator launches — mirrors the save-seeding ordering check."""
    import cli.run as run_mod

    cfg = SimpleNamespace(data_dir=str(tmp_path), device_id="dev-local", device_name="Arch")
    monkeypatch.setattr(run_mod.cfg_module, "load", lambda: cfg)

    rom_path = str(tmp_path / "game.nsp")
    Path(rom_path).write_bytes(b"ROM")
    save_dir = tmp_path / "save"
    save_dir.mkdir()
    (save_dir / "main").write_bytes(b"progress")
    gd = GameDeviceConfig(
        rom_path=rom_path, save_path=str(save_dir),
        launch_command="eden", state_path="", rom_folder_path=str(tmp_path),
    )

    events = []

    class _C:
        def health(self, retries=0, retry_delay=1.5):
            return True

        def get_game_device(self, slug):
            return gd

        def get_game(self, slug):
            return {"name": "Test Game", "console": "Switch", "switch_title_id": "01001F5010DFA000"}

        def get_lock(self, slug):
            return {"locked": False}

        def acquire_lock(self, slug):
            pass

        def release_lock(self, slug):
            pass

        def get_save_meta(self, slug):
            return {"hash": "server-hash", "pushed_at": None}

        def push_save(self, slug, path):
            return "local-hash"

        def set_game_device(self, slug, updated_gd):
            pass

    def _fake_sync_mods(client, title_id):
        events.append(("sync_mods", title_id))
        return [], []

    monkeypatch.setattr(run_mod, "_client", lambda c: _C())
    monkeypatch.setattr(run_mod, "_sync_switch_mods", _fake_sync_mods)
    monkeypatch.setattr(run_mod, "_launch_and_wait", lambda argv, pid_file, cwd=None: events.append(("launch", None)) or 0)
    monkeypatch.setattr(run_mod, "_resolve_written_switch_save", lambda since: None)

    with pytest.raises(SystemExit) as exc:
        run_mod.run_game.callback(game_slug="test-game", command=())
    assert exc.value.code == 0

    assert ("sync_mods", "01001F5010DFA000") in events
    assert events.index(("sync_mods", "01001F5010DFA000")) < events.index(("launch", None))


# ── RetroArch content-name detection: filename vs database-label folder (#210) ────

SINCE = 1_000_000.0  # arbitrary epoch baseline for "launch start"


def _touch(path: Path, mtime: float, data: bytes = b"x") -> None:
    """Write *path* (creating parents) and stamp its mtime."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.utime(path, (mtime, mtime))


def test_resolve_save_keeps_configured_when_written_this_session(tmp_path):
    cfg_save = tmp_path / "saves" / "Rom_Name" / "Rom_Name.srm"
    _touch(cfg_save, SINCE + 10)
    assert _resolve_written_save(str(cfg_save), SINCE) == str(cfg_save)


def test_resolve_save_adopts_db_label_folder_when_configured_untouched(tmp_path):
    # Configured (filename) folder exists but is stale; RetroArch wrote the
    # database-label folder this session → adopt it.
    cfg_save = tmp_path / "saves" / "Rom_Name" / "Rom_Name.srm"
    _touch(cfg_save, SINCE - 500)
    db_save = tmp_path / "saves" / "Pokémon Pinball_ Ruby & Sapphire [2003]" / "Pokémon Pinball_ Ruby & Sapphire [2003].srm"
    _touch(db_save, SINCE + 10)
    assert _resolve_written_save(str(cfg_save), SINCE) == str(db_save)


def test_resolve_save_adopts_different_extension_same_folder(tmp_path):
    # Configured .sav never appears; RetroArch wrote .srm in the same folder.
    cfg_save = tmp_path / "saves" / "Rom_Name" / "Rom_Name.sav"
    real = tmp_path / "saves" / "Rom_Name" / "Rom_Name.srm"
    _touch(real, SINCE + 10)
    assert _resolve_written_save(str(cfg_save), SINCE) == str(real)


def test_resolve_save_none_when_nothing_written(tmp_path):
    cfg_save = tmp_path / "saves" / "Rom_Name" / "Rom_Name.srm"
    _touch(cfg_save, SINCE - 500)  # stale only
    assert _resolve_written_save(str(cfg_save), SINCE) is None


def test_resolve_save_ignores_bak_files(tmp_path):
    cfg_save = tmp_path / "saves" / "Rom_Name" / "Rom_Name.srm"
    _touch(cfg_save, SINCE - 500)
    # A fresh .bak (e.g. from a pull) must not be mistaken for the live save.
    _touch(tmp_path / "saves" / "Rom_Name" / "Rom_Name.srm.bak", SINCE + 10)
    assert _resolve_written_save(str(cfg_save), SINCE) is None


def test_resolve_state_keeps_configured_folder_when_written(tmp_path):
    cfg_folder = tmp_path / "states" / "Rom_Name"
    _touch(cfg_folder / "Rom_Name.state", SINCE + 10)
    assert _resolve_written_state(str(cfg_folder), SINCE) == str(cfg_folder)


def test_resolve_state_adopts_db_label_folder(tmp_path):
    cfg_folder = tmp_path / "states" / "Rom_Name"
    cfg_folder.mkdir(parents=True)  # exists but empty/stale
    db_folder = tmp_path / "states" / "Pokémon Pinball_ Ruby & Sapphire [2003]"
    _touch(db_folder / "Pokémon Pinball_ Ruby & Sapphire [2003].state1", SINCE + 10)
    assert _resolve_written_state(str(cfg_folder), SINCE) == str(db_folder)


def test_resolve_state_none_when_nothing_written(tmp_path):
    cfg_folder = tmp_path / "states" / "Rom_Name"
    _touch(cfg_folder / "Rom_Name.state", SINCE - 500)  # stale only
    assert _resolve_written_state(str(cfg_folder), SINCE) is None


# ── best-effort writers log instead of swallowing failures (issue #241) ─────────

def test_log_save_conflict_warns_on_write_failure(tmp_path, caplog):
    """A failed save_conflicts.json write is logged, not silently dropped."""
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory")  # data_dir under a file → mkdir/write fails
    cfg = SimpleNamespace(data_dir=str(blocker / "nested"))

    with caplog.at_level("WARNING", logger="emusync.run"):
        _log_save_conflict(cfg, "zelda", "local", "abc123", None)

    assert any("save conflict log" in r.getMessage() for r in caplog.records)


def test_cache_game_device_warns_on_write_failure(tmp_path, caplog):
    """A failed game-config cache write is logged, not silently dropped."""
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory")
    cfg = SimpleNamespace(data_dir=str(blocker / "nested"))
    gd = GameDeviceConfig(
        rom_path="/roms/z.gba", save_path="/saves/z.srm",
        launch_command="retroarch", state_path="", rom_folder_path="/roms",
    )

    with caplog.at_level("WARNING", logger="emusync.run"):
        _cache_game_device(cfg, "zelda", gd)

    assert any("cache game config" in r.getMessage() for r in caplog.records)


def test_sigterm_handler_kills_child_without_exiting(monkeypatch):
    """Regression (#472): Steam Gaming Mode sends SIGTERM to `emusync run` when
    a game is closed from its UI. The old handler killed the child then called
    sys.exit(0) — SystemExit isn't an Exception, so it skipped past run_game's
    `except Exception` straight to the outer `finally`, meaning the whole
    post-launch save/state-push block never ran for a game closed this way.

    The handler must kill the child and return normally (no exit) so the
    interrupted child.wait() call retries (PEP 475) and control flows back
    into run_game's normal post-launch push path, same as any other exit."""
    import cli.run as run_mod
    import cli.run_offline as run_offline_mod

    class _FakeChild:
        def __init__(self):
            self.killed = False

        def poll(self):
            return None  # still running

        def terminate(self):  # never: the stopper already sent SIGTERM (#742)
            raise AssertionError("handler must not re-send SIGTERM")

        def kill(self):  # fallback after the grace
            self.killed = True

    fake_child = _FakeChild()
    monkeypatch.setattr(run_offline_mod, "_child_proc", fake_child)
    monkeypatch.setattr(run_mod, "_STOP_GRACE_SECONDS", 0)

    run_mod._sigterm_handler()  # must not raise SystemExit

    import time
    deadline = time.monotonic() + 2  # the SIGKILL fallback runs on a timer
    while not fake_child.killed and time.monotonic() < deadline:
        time.sleep(0.01)
    assert fake_child.killed


def test_launcher_wrapper_finds_a_python():
    """Regression (#671): Steam runs src/emusync, which must locate the venv."""
    import subprocess
    from pathlib import Path
    wrapper = Path(__file__).resolve().parent.parent / "emusync"
    r = subprocess.run([str(wrapper), "run", "--help"], capture_output=True, text=True)
    assert r.returncode == 0 and "GAME_SLUG" in r.stdout, r.stderr


# ── failed save-meta lookup is not "no server save" (#717) ──────────────────────

@pytest.mark.parametrize("with_path", [True, False])
def test_reconcile_meta_failure_propagates_and_syncs_nothing(tmp_path, with_path):
    import httpx

    save = tmp_path / "s.srm"
    _write_save(save, b"LOCAL", NOW)
    cfg = SimpleNamespace(data_dir=str(tmp_path), device_id="dev-local")
    client = _FakeClient(httpx.ReadTimeout("slow"))

    with pytest.raises(httpx.HTTPError):
        _reconcile_save(client, cfg, "g", str(save) if with_path else "")

    assert not client.pushed and not client.pulled


def test_reconcile_meta_failure_leaves_real_server_save_untouched(live_server, tmp_path):
    import httpx
    from server.sync_client import SyncClient

    class _Flaky(SyncClient):
        fail = False

        def get_save_meta(self, slug):
            if self.fail:
                raise httpx.ReadTimeout("slow")
            return super().get_save_meta(slug)

    client = _Flaky(live_server["host"], live_server["port"], "", "dev-a", "A")
    client.add_game("Zelda", "SNES")
    slug = client.list_games()[0]["slug"]
    server_save = tmp_path / "server.srm"
    server_save.write_bytes(b"SERVER-PROGRESS")
    client.push_save(slug, str(server_save))
    before = client.get_save_meta(slug)["hash"]

    local = tmp_path / "local.srm"
    _write_save(local, b"STALE-LOCAL", NOW + timedelta(days=1))  # would win newest-wins
    client.fail = True
    cfg = SimpleNamespace(data_dir=str(tmp_path), device_id="dev-a")
    with pytest.raises(httpx.HTTPError):
        _reconcile_save(client, cfg, slug, str(local))

    client.fail = False
    assert client.get_save_meta(slug)["hash"] == before


def test_run_game_falls_back_offline_when_save_state_unreadable(monkeypatch, tmp_path):
    import httpx
    import cli.run as run_mod

    cfg = SimpleNamespace(data_dir=str(tmp_path), device_id="dev-local", device_name="deck")
    monkeypatch.setattr(run_mod.cfg_module, "load", lambda: cfg)
    rom = tmp_path / "g.sfc"
    rom.write_bytes(b"ROM")
    gd = GameDeviceConfig(rom_path=str(rom), save_path=str(tmp_path / "g.srm"), launch_command="emu",
                          state_path="", rom_folder_path=str(tmp_path))
    released, pushed = [], []

    class _C:
        def health(self, retries=0, retry_delay=1.5):
            return True

        def get_game_device(self, slug):
            return gd

        def get_game(self, slug):
            return {"name": "G", "console": "SNES"}

        def get_lock(self, slug):
            return {"locked": False}

        def acquire_lock(self, slug):
            pass

        def release_lock(self, slug):
            released.append(slug)

        def push_save(self, slug, path):
            pushed.append(path)

    def _boom(*a, **k):
        raise httpx.ReadTimeout("slow")

    offline_calls = []

    def _fake_offline(cfg_, slug, pid_file, command):
        offline_calls.append(slug)
        raise SystemExit(0)

    monkeypatch.setattr(run_mod, "_client", lambda c: _C())
    monkeypatch.setattr(run_mod, "_reconcile_save", _boom)
    monkeypatch.setattr(run_mod, "_run_offline", _fake_offline)

    with pytest.raises(SystemExit):
        run_mod.run_game.callback(game_slug="g", command=())
    assert offline_calls == ["g"]
    assert pushed == []
    assert released == ["g"]


def _switch_backfill_run(monkeypatch, tmp_path, stored_id, save_dir_name):
    """Run a Switch launch whose device already knows its save folder (#725)."""
    import cli.run as run_mod

    cfg = SimpleNamespace(data_dir=str(tmp_path), device_id="dev-local", device_name="Deck")
    monkeypatch.setattr(run_mod.cfg_module, "load", lambda: cfg)
    save_dir = tmp_path / "nand" / "profile-a" / save_dir_name
    save_dir.mkdir(parents=True)
    (save_dir / "main").write_bytes(b"progress")
    gd = GameDeviceConfig(
        rom_path=str(tmp_path / "Pokemon Legends Z-A.nsp"), save_path=str(save_dir),
        launch_command="eden", state_path="", rom_folder_path=str(tmp_path),
    )
    update_calls = []

    class _C:
        def health(self, retries=0, retry_delay=1.5): return True
        def get_game_device(self, slug): return gd
        def get_game(self, slug):
            return {"name": "Pokemon Legends Z-A", "console": "Switch", "switch_title_id": stored_id}
        def get_lock(self, slug): return {"locked": False}
        def acquire_lock(self, slug): pass
        def release_lock(self, slug): pass
        def get_save_meta(self, slug): return None
        def push_save(self, slug, path): return "h"
        def set_game_device(self, slug, updated_gd): pass
        def list_switch_mods(self, title_id): return []
        def update_game(self, slug, name, switch_title_id=""):
            update_calls.append(switch_title_id)

    monkeypatch.setattr(run_mod, "_client", lambda c: _C())
    monkeypatch.setattr(run_mod, "_launch_and_wait", lambda argv, pid_file, cwd=None: 0)
    monkeypatch.setattr(run_mod, "_resolve_written_switch_save", lambda since: None)
    with pytest.raises(SystemExit):
        run_mod.run_game.callback(game_slug="pokemon-legends-z-a", command=())
    return update_calls


def test_switch_known_save_path_backfills_blank_title_id(monkeypatch, tmp_path):
    """Regression (#725): a device with a learned save folder but no server title
    ID never published it, so the other device could not link the save."""
    assert _switch_backfill_run(monkeypatch, tmp_path, "", "0100F43008C44000") == ["0100F43008C44000"]


def test_switch_known_save_path_keeps_stored_title_id(monkeypatch, tmp_path):
    assert _switch_backfill_run(monkeypatch, tmp_path, "0100F43008C44000", "0100F43008C44000") == []


def test_switch_non_hex_save_folder_stores_nothing(monkeypatch, tmp_path):
    assert _switch_backfill_run(monkeypatch, tmp_path, "", "my-save") == []


def test_switch_stored_bak_save_path_is_rematched_to_live_profile(monkeypatch, tmp_path):
    """Regression (#725): a stored save_path inside a `.bak` profile copy is
    dropped and replaced by the live profile's folder for the same title ID."""
    import cli.run as run_mod

    nand_root = tmp_path / "nand"
    monkeypatch.setattr("cli.run_switch._SWITCH_NAND_ROOTS", (nand_root,))
    cfg = SimpleNamespace(data_dir=str(tmp_path), device_id="dev-local", device_name="Deck")
    monkeypatch.setattr(run_mod.cfg_module, "load", lambda: cfg)
    bak = nand_root / "PROFILE.bak" / "0100F43008C44000"
    live = nand_root / "PROFILE" / "0100F43008C44000"
    for d in (bak, live):
        d.mkdir(parents=True)
        (d / "main").write_bytes(b"progress")
    gd = GameDeviceConfig(
        rom_path=str(tmp_path / "z-a.nsp"), save_path=str(bak),
        launch_command="eden", state_path="", rom_folder_path=str(tmp_path),
    )
    stored = []

    class _C:
        def health(self, retries=0, retry_delay=1.5): return True
        def get_game_device(self, slug): return gd
        def get_game(self, slug):
            return {"name": "Pokemon Legends Z-A", "console": "Switch", "switch_title_id": "0100F43008C44000"}
        def get_lock(self, slug): return {"locked": False}
        def acquire_lock(self, slug): pass
        def release_lock(self, slug): pass
        def get_save_meta(self, slug): return None
        def get_save_sync_baseline(self, slug): return None
        def push_save(self, slug, path): return "h"
        def set_game_device(self, slug, updated_gd): stored.append(updated_gd.save_path)
        def list_switch_mods(self, title_id): return []
        def update_game(self, slug, name, switch_title_id=""): pass

    monkeypatch.setattr(run_mod, "_client", lambda c: _C())
    monkeypatch.setattr(run_mod, "_launch_and_wait", lambda argv, pid_file, cwd=None: 0)
    monkeypatch.setattr(run_mod, "_resolve_written_switch_save", lambda since: None)
    with pytest.raises(SystemExit):
        run_mod.run_game.callback(game_slug="pokemon-legends-z-a", command=())
    assert stored and stored[0] == str(live)


# ── baseline decides direction (#734) ──────────────────────────────────────────

def test_baseline_pulls_when_only_server_changed_despite_newer_local_mtime():
    # Local untouched since the last sync, clock ahead of the server: still pull.
    assert _decide_save_action("base", LATER, _meta("server-new", NOW), "base") == "pull"


def test_baseline_pushes_when_only_local_changed_despite_older_local_mtime():
    assert _decide_save_action("local-new", EARLIER, _meta("base", NOW), "base") == "push"


def test_baseline_divergence_falls_back_to_mtime():
    assert _decide_save_action("local-new", LATER, _meta("server-new", NOW), "base") == "push"
    assert _decide_save_action("local-new", EARLIER, _meta("server-new", NOW), "base") == "pull"


def test_reconcile_folder_card_vs_raw_server_copy_local_wins(tmp_path, live_server):
    """#718: a single-file server copy pulled onto a folder save used to write
    nothing yet report success. Now local wins: the folder is pushed, kept
    untouched, and the mismatch is logged as a conflict."""
    from server.sync_client import SyncClient, content_hash

    client_a = SyncClient(live_server["host"], live_server["port"], "", "dev-a", "DeviceA")
    client_b = SyncClient(live_server["host"], live_server["port"], "", "dev-b", "DeviceB")

    slug = client_a.add_game("Fmt Game")["slug"]
    save_b = tmp_path / "b" / "SAVEDATA"
    (save_b / "GAME").mkdir(parents=True)
    _write_save(save_b / "GAME" / "data.bin", b"FOLDER-PROGRESS", EARLIER)  # older -> decision is pull

    save_a = tmp_path / "a" / "game.sav"
    save_a.parent.mkdir(parents=True)
    save_a.write_bytes(b"SINGLE-FILE")
    client_a.push_save(slug, str(save_a))

    cfg = SimpleNamespace(data_dir=str(tmp_path), device_id="dev-b")
    returned = _reconcile_save(client_b, cfg, slug, str(save_b))

    folder_hash = content_hash(save_b)
    assert returned == folder_hash
    assert client_b.get_save_meta(slug)["hash"] == folder_hash
    assert (save_b / "GAME" / "data.bin").read_bytes() == b"FOLDER-PROGRESS"
    conflicts = json.loads((tmp_path / "save_conflicts.json").read_text())
    assert conflicts[0]["winner"] == "local"


# ── launch working directory (#759) ───────────────────────────────────────────

def test_launch_cwd_runs_pc_executables_from_their_folder():
    from cli.run_offline import _launch_cwd
    exe = "/home/u/Games/Recomp Library/smb1r/SMB1R.x86_64"
    assert _launch_cwd(exe, (exe, "--fullscreen")) == "/home/u/Games/Recomp Library/smb1r"
    win = "/home/u/Games/Recomp Library/metal-arms/ma_win.exe"
    assert _launch_cwd(win, ("umu-run", win)) == "/home/u/Games/Recomp Library/metal-arms"


def test_launch_cwd_leaves_emulators_alone():
    from cli.run_offline import _launch_cwd
    rom = "/roms/gba/zelda.gba"
    assert _launch_cwd(rom, ("retroarch", "-L", "mgba.so", rom)) is None
    assert _launch_cwd("", ("retroarch",)) is None
