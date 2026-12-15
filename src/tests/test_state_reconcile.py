"""Save states are reconciled before a launch like saves (#762). Real server, real SQLite."""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

import cli.run_conflicts as run_conflicts
from cli import cli as cli_group
from cli.run import _has_states, _known_ps2_state_prefix, _reconcile_state
from server import config as cfg_module
from server.blob_tree import content_hash
from server.store import Store, schema
from server.sync_client import GameDeviceConfig, SyncClient


@pytest.fixture(autouse=True)
def notified(monkeypatch):
    out: list[str] = []
    monkeypatch.setattr(run_conflicts, "_notify", lambda title, msg: out.append(msg))
    return out


def _device(live_server, dev: str) -> SyncClient:
    return SyncClient(live_server["host"], live_server["port"], "", dev, dev)


def _write(folder: Path, files: dict[str, bytes], age: float = 0) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (folder / name).write_bytes(data)
        t = time.time() - age
        os.utime(folder / name, (t, t))


def _read(folder: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(folder.iterdir()) if not p.name.endswith(".bak")}


@pytest.fixture
def two(live_server, tmp_path):
    """Devices A and B agree on slot "v1" of game g."""
    a, b = _device(live_server, "dev-a"), _device(live_server, "dev-b")
    a.add_game("g")
    fa, fb = tmp_path / "a", tmp_path / "b"
    _write(fa, {"g.state": b"v1"}, age=100)
    a.push_state("g", str(fa))
    b.pull_state("g", str(fb))
    return SimpleNamespace(a=a, b=b, fa=fa, fb=fb, cfg=SimpleNamespace(data_dir=str(tmp_path), device_id="dev-b"))


def _history(client) -> set[str]:
    return {v["hash"] for v in client.list_state_history("g")}


def test_state_changed_only_here_is_pushed(two, notified):
    _write(two.fb, {"g.state": b"offline"}, age=10_000)  # an old clock must not matter
    _reconcile_state(two.b, two.cfg, "g", str(two.fb))
    assert _read(two.fb) == {"g.state": b"offline"}
    assert two.a.get_state_meta("g")["hash"] == content_hash(two.fb)
    assert not notified


def test_state_changed_only_on_server_is_pulled(two, notified):
    _write(two.fa, {"g.state": b"v2", "g.state1": b"slot1"})
    two.a.push_state("g", str(two.fa))
    _reconcile_state(two.b, two.cfg, "g", str(two.fb))
    assert _read(two.fb) == {"g.state": b"v2", "g.state1": b"slot1"}
    assert not notified


@pytest.mark.parametrize("local_age,winner", [(-1000, b"local"), (1000, b"server")])
def test_both_changed_newer_wins_and_both_stay_in_history(two, notified, local_age, winner):
    _write(two.fa, {"g.state": b"server"})
    two.a.push_state("g", str(two.fa))
    _write(two.fb, {"g.state": b"local"}, age=local_age)
    both = {content_hash(two.fa), content_hash(two.fb)}

    _reconcile_state(two.b, two.cfg, "g", str(two.fb))

    assert _read(two.fb) == {"g.state": winner}
    assert two.a.get_state_meta("g")["hash"] == content_hash(two.fb)
    assert both <= _history(two.a)
    assert len(notified) == 1
    log = json.loads((Path(two.cfg.data_dir) / "save_conflicts.json").read_text())
    assert [e["kind"] for e in log] == ["state"]
    # Settled: the next launch does nothing and stays quiet.
    _reconcile_state(two.b, two.cfg, "g", str(two.fb))
    assert len(notified) == 1


def test_interrupted_conflict_keeps_both_copies(two, monkeypatch):
    _write(two.fa, {"g.state": b"server"})
    two.a.push_state("g", str(two.fa))
    _write(two.fb, {"g.state": b"local"}, age=1000)
    both = {content_hash(two.fa), content_hash(two.fb)}

    def _fail(*_):
        raise ConnectionError("lost")

    monkeypatch.setattr(two.b, "restore_state", _fail)
    with pytest.raises(ConnectionError):
        _reconcile_state(two.b, two.cfg, "g", str(two.fb))
    assert _read(two.fb) == {"g.state": b"local"}
    assert both <= _history(two.a)


@pytest.mark.parametrize("exists", [True, False])
def test_empty_folder_pulls_and_is_never_a_push(two, exists):
    before = two.a.get_state_meta("g")["hash"]
    for f in list(two.fb.iterdir()):
        f.unlink()
    if not exists:
        two.fb.rmdir()
    assert not _has_states(str(two.fb))
    _reconcile_state(two.b, two.cfg, "g", str(two.fb))
    assert _read(two.fb) == {"g.state": b"v1"}
    assert two.a.get_state_meta("g")["hash"] == before


def test_backups_do_not_count_as_a_change(two):
    (two.fb / "g.state.bak").write_bytes(b"old")
    _reconcile_state(two.b, two.cfg, "g", str(two.fb))
    assert len(_history(two.a)) == 1


# ── PS2: one folder for every game ────────────────────────────────────────────

def test_ps2_only_touches_the_launched_games_files(live_server, tmp_path):
    a, b = _device(live_server, "dev-a"), _device(live_server, "dev-b")
    a.add_game("g")
    prefix, mine, other = "SLUS-1 (", "SLUS-1 (AA).00.p2s", "SLUS-2 (BB).00.p2s"
    fa, fb = tmp_path / "a", tmp_path / "b"
    cfg = SimpleNamespace(data_dir=str(tmp_path), device_id="dev-b")
    _write(fa, {mine: b"v1"})
    a.push_state("g", str(fa), name_prefix=prefix)
    _write(fb, {other: b"other game"})

    _reconcile_state(b, cfg, "g", str(fb), prefix)  # nothing of this game here yet: pull
    assert _read(fb) == {mine: b"v1", other: b"other game"}

    _write(fb, {mine: b"offline", other: b"other game 2"})
    _reconcile_state(b, cfg, "g", str(fb), prefix)
    _write(fa, {mine: b"x"})
    a.pull_state_merge("g", str(fa))
    assert _read(fa) == {mine: b"offline"}  # the other game never travelled
    assert not (fb / (other + ".bak")).exists()


def test_ps2_prefix_comes_from_the_learned_serial(tmp_path):
    cfg = SimpleNamespace(data_dir=str(tmp_path))
    assert _known_ps2_state_prefix(cfg, "g") is None
    (tmp_path / "ps2_serials.json").write_text('{"g": "SLUS-1"}')
    assert _known_ps2_state_prefix(cfg, "g") == "SLUS-1 ("
    assert _known_ps2_state_prefix(cfg, "h") is None
    (tmp_path / "ps2_serials.json").write_text("[]")
    assert _known_ps2_state_prefix(cfg, "g") is None


# ── the whole launch ──────────────────────────────────────────────────────────

@pytest.fixture
def launch(live_server, tmp_path, monkeypatch, two):
    """`emusync run g` on device B; the "emulator" appends to slot 0."""
    monkeypatch.setattr(cfg_module, "CONFIG_PATH", tmp_path / "emusync.toml")
    cfg_module.save(cfg_module.Config(server_host=live_server["host"], server_port=live_server["port"],
                                      device_id="dev-b", device_name="B", data_dir=str(tmp_path / "data")))
    rom = tmp_path / "g.gba"
    rom.write_bytes(b"rom")
    play = tmp_path / "play.py"
    play.write_text(f"open({str(two.fb / 'g.state')!r}, 'ab').write(b'+played')")
    two.b.set_game_device("g", GameDeviceConfig(
        rom_path=str(rom), save_path="", state_path=str(two.fb), launch_command=f"{sys.executable} {play}"))

    def _run():
        result = CliRunner().invoke(cli_group, ["run", "g", "--no-detach"])
        assert result.exit_code == 0, result.output
        return result.output
    return _run


def test_offline_state_survives_the_next_online_launch(two, launch):
    _write(two.fb, {"g.state": b"offline"})
    launch()
    assert _read(two.fb) == {"g.state": b"offline+played"}
    assert two.a.get_state_meta("g")["hash"] == content_hash(two.fb)


def test_failed_state_request_launches_without_state_sync(two, launch, monkeypatch):
    before = two.a.get_state_meta("g")["hash"]
    _write(two.fb, {"g.state": b"offline"})

    def _fail(self, slug):
        raise ConnectionError("lost")

    with monkeypatch.context() as m:
        m.setattr(SyncClient, "get_state_meta", _fail)
        assert "without state sync" in launch()
    assert _read(two.fb) == {"g.state": b"offline+played"}
    assert two.a.get_state_meta("g")["hash"] == before


# ── baseline storage ──────────────────────────────────────────────────────────

def test_v40_database_gains_the_baseline_table(tmp_path):
    Store(str(tmp_path))
    conn = sqlite3.connect(next(tmp_path.rglob("*.db")))
    conn.row_factory = sqlite3.Row
    conn.execute("DROP TABLE state_sync_baseline")
    schema._migrate(conn, from_version=40)
    assert conn.execute("SELECT COUNT(*) FROM state_sync_baseline").fetchone()[0] == 0
    assert conn.execute("PRAGMA user_version").fetchone()[0] == schema._SCHEMA_VERSION


def test_upgrade_forgets_the_baselines_linked_games_shared(tmp_path):
    s = Store(str(tmp_path))
    for slug in ("red", "blue", "solo"):
        s.add_game(slug, slug, "GB")
        s.set_save_sync_baseline(slug, "A", "h", "t")
    s.link_save("red", "blue")
    schema._migrate(s._conn, from_version=40)
    assert [s.get_save_sync_baseline(g, "A") is None for g in ("red", "blue", "solo")] == [True, True, False]


def test_baseline_follows_device_merge_and_removal(tmp_path):
    s = Store(str(tmp_path))
    for d in ("A", "B"):
        s.ensure_device(d, d)
    s.add_game("red", "red", "GB")
    s.set_state_sync_baseline("red", "A", "h", "t")
    s.merge_devices("A", "B")
    assert s.get_state_sync_baseline("red", "B")["hash"] == "h"
    s.remove_device("B")
    assert s.get_state_sync_baseline("red", "B") is None
