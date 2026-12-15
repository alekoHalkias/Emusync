"""Background save/state watcher (issue #242).

Exercises SaveWatcher's per-target decision logic with a fake client (not a DB
mock — the no-mocks rule is about SQLite; here we stand in for the HTTP client).
The sync baseline cases run two real devices against a real server.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

import httpx
import pytest

from cli.watch import SaveWatcher, _build_targets, _state_token
from server.sync_client import GameDeviceConfig, SyncClient


class _FakeClient:
    def __init__(self, save_meta=None, lock=None, baseline=None):
        self._save_meta = save_meta  # dict {hash, size} or None
        self._baseline = baseline  # dict {hash} or None
        self._lock = lock or {"locked": False}
        self.pushed_saves: list[str] = []
        self.pushed_states: list[str] = []

    def get_lock(self, slug):
        return self._lock

    def get_save_meta(self, slug):
        return self._save_meta

    def get_save_sync_baseline(self, slug):
        return self._baseline

    def get_state_meta(self, slug):
        return None

    def push_save(self, slug, path):
        self.pushed_saves.append(path)
        return "pushed-hash"

    def push_state(self, slug, path):
        self.pushed_states.append(path)
        return "pushed-hash"


def _write(path: Path, data: bytes, age_seconds: float = 0.0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    if age_seconds:
        past = path.stat().st_mtime - age_seconds
        os.utime(path, (past, past))


# ── settle gate ────────────────────────────────────────────────────────────────

def test_unsettled_save_is_not_pushed(tmp_path):
    save = tmp_path / "g.srm"
    _write(save, b"x" * 1000)  # mtime == now → not settled
    client = _FakeClient()
    w = SaveWatcher(client, "dev-1", settle_seconds=5)
    assert w.check_save("g", "Game", str(save)) is False
    assert client.pushed_saves == []


def test_settled_changed_save_is_pushed(tmp_path):
    save = tmp_path / "g.srm"
    _write(save, b"x" * 1000, age_seconds=30)  # settled
    client = _FakeClient(save_meta=None)  # server has no save yet
    w = SaveWatcher(client, "dev-1", settle_seconds=5)
    assert w.check_save("g", "Game", str(save)) is True
    assert client.pushed_saves == [str(save)]


# ── dedupe ──────────────────────────────────────────────────────────────────────

def test_unchanged_save_not_pushed_twice(tmp_path):
    save = tmp_path / "g.srm"
    _write(save, b"x" * 1000, age_seconds=30)
    client = _FakeClient(save_meta=None)
    w = SaveWatcher(client, "dev-1", settle_seconds=5)
    assert w.check_save("g", "Game", str(save)) is True
    # Second pass: same content → no second push.
    assert w.check_save("g", "Game", str(save)) is False
    assert len(client.pushed_saves) == 1


def test_save_already_current_on_server_is_not_pushed(tmp_path):
    save = tmp_path / "g.srm"
    _write(save, b"abc" * 100, age_seconds=30)
    h = hashlib.sha256((b"abc" * 100)).hexdigest()
    client = _FakeClient(save_meta={"hash": h, "size": 300})
    w = SaveWatcher(client, "dev-1", settle_seconds=5)
    assert w.check_save("g", "Game", str(save)) is False
    assert client.pushed_saves == []


# ── lock + safety gates ──────────────────────────────────────────────────────────

def test_save_locked_by_other_device_is_skipped(tmp_path):
    save = tmp_path / "g.srm"
    _write(save, b"x" * 1000, age_seconds=30)
    client = _FakeClient(save_meta=None, lock={"locked": True, "device_id": "other"})
    w = SaveWatcher(client, "dev-1", settle_seconds=5)
    assert w.check_save("g", "Game", str(save)) is False
    assert client.pushed_saves == []


def test_save_locked_by_self_still_pushes(tmp_path):
    save = tmp_path / "g.srm"
    _write(save, b"x" * 1000, age_seconds=30)
    client = _FakeClient(save_meta=None, lock={"locked": True, "device_id": "dev-1"})
    w = SaveWatcher(client, "dev-1", settle_seconds=5)
    assert w.check_save("g", "Game", str(save)) is True
    assert client.pushed_saves == [str(save)]


def test_truncated_save_is_refused(tmp_path):
    save = tmp_path / "g.srm"
    _write(save, b"x" * 100, age_seconds=30)  # shrunk far below server's 32768
    client = _FakeClient(save_meta={"hash": "old", "size": 32768}, baseline={"hash": "old"})
    w = SaveWatcher(client, "dev-1", settle_seconds=5)
    assert w.check_save("g", "Game", str(save)) is False
    assert client.pushed_saves == []


def test_zero_byte_save_is_refused(tmp_path):
    save = tmp_path / "g.srm"
    _write(save, b"", age_seconds=30)
    client = _FakeClient(save_meta={"hash": "old", "size": 32768}, baseline={"hash": "old"})
    w = SaveWatcher(client, "dev-1", settle_seconds=5)
    assert w.check_save("g", "Game", str(save)) is False
    assert client.pushed_saves == []


def test_missing_save_file_is_noop(tmp_path):
    client = _FakeClient()
    w = SaveWatcher(client, "dev-1", settle_seconds=5)
    assert w.check_save("g", "Game", str(tmp_path / "nope.srm")) is False


# ── sync baseline (#761): two real devices against a real server ──────────────

def _devices(live_server, tmp_path):
    """Devices A and B agree on v1. Returns (a, b, b's save path, b's watcher, log)."""
    a = SyncClient(live_server["host"], live_server["port"], "", "dev-a", "A")
    b = SyncClient(live_server["host"], live_server["port"], "", "dev-b", "B")
    a.add_game("g")
    _write(tmp_path / "a.srm", b"v1" * 100)
    a.push_save("g", str(tmp_path / "a.srm"))
    save = tmp_path / "b.srm"
    b.pull_save("g", str(save))
    log: list[str] = []
    return a, b, save, SaveWatcher(b, "dev-b", log.append, settle_seconds=5), log


def _push_from_a(a, tmp_path, data):
    _write(tmp_path / "a.srm", data)
    return a.push_save("g", str(tmp_path / "a.srm"))


def test_stale_save_is_not_pushed_over_newer_server_save(tmp_path, live_server):
    a, b, save, w, log = _devices(live_server, tmp_path)
    newer = _push_from_a(a, tmp_path, b"v2" * 100)
    _write(save, b"v1" * 100, age_seconds=30)
    assert w.check_save("g", "Game", str(save)) is False
    assert a.get_save_meta("g")["hash"] == newer
    assert log == []  # merely behind, nothing to report


def test_local_change_with_unchanged_server_is_pushed(tmp_path, live_server):
    a, b, save, w, _ = _devices(live_server, tmp_path)
    _write(save, b"v2" * 100, age_seconds=30)
    assert w.check_save("g", "Game", str(save)) is True
    assert a.get_save_meta("g")["hash"] == hashlib.sha256(b"v2" * 100).hexdigest()


def test_both_changed_is_not_pushed_and_logged_once(tmp_path, live_server):
    a, b, save, w, log = _devices(live_server, tmp_path)
    newer = _push_from_a(a, tmp_path, b"v2" * 100)
    _write(save, b"v3" * 100, age_seconds=30)
    assert w.check_save("g", "Game", str(save)) is False
    assert w.check_save("g", "Game", str(save)) is False
    assert a.get_save_meta("g")["hash"] == newer
    assert len(log) == 1 and "both copies changed" in log[0]
    # Once B has caught up, its next change is pushed again.
    b.pull_save("g", str(save))
    _write(save, b"v4" * 100, age_seconds=30)
    assert w.check_save("g", "Game", str(save)) is True


def test_never_synced_save_is_not_pushed(tmp_path, live_server):
    a, _, _, _, _ = _devices(live_server, tmp_path)
    before = a.get_save_meta("g")["hash"]
    c = SyncClient(live_server["host"], live_server["port"], "", "dev-c", "C")
    save = tmp_path / "c.srm"
    _write(save, b"v9" * 100, age_seconds=30)
    log: list[str] = []
    assert SaveWatcher(c, "dev-c", log.append).check_save("g", "Game", str(save)) is False
    assert a.get_save_meta("g")["hash"] == before
    assert len(log) == 1 and "never synced" in log[0]


@pytest.mark.parametrize("method", ["get_save_meta", "get_save_sync_baseline"])
def test_failed_request_is_not_pushed(tmp_path, live_server, monkeypatch, method):
    a, b, save, w, _ = _devices(live_server, tmp_path)
    before = a.get_save_meta("g")["hash"]
    _write(save, b"v2" * 100, age_seconds=30)

    def _fail(slug):
        raise httpx.ConnectError("server unreachable")

    with monkeypatch.context() as m:
        m.setattr(b, method, _fail)
        assert w.check_save("g", "Game", str(save)) is False
    assert a.get_save_meta("g")["hash"] == before
    assert w.check_save("g", "Game", str(save)) is True  # the next poll retries


# ── states ───────────────────────────────────────────────────────────────────────

def test_state_folder_pushed_when_changed_and_settled(tmp_path):
    folder = tmp_path / "states" / "Game"
    _write(folder / "Game.state", b"slot0", age_seconds=30)
    _write(folder / "Game.state1", b"slot1", age_seconds=30)
    client = _FakeClient()
    w = SaveWatcher(client, "dev-1", settle_seconds=5)
    assert w.check_state("g", "Game", str(folder)) is True
    assert client.pushed_states == [str(folder)]
    # Unchanged on the next pass → no re-push.
    assert w.check_state("g", "Game", str(folder)) is False
    assert len(client.pushed_states) == 1


def test_state_is_pushed_only_from_the_synced_baseline(tmp_path, live_server):
    """#762: an out-of-date or diverged state is left for the next launch."""
    a = SyncClient(live_server["host"], live_server["port"], "", "dev-a", "A")
    b = SyncClient(live_server["host"], live_server["port"], "", "dev-b", "B")
    a.add_game("g")
    fa, fb, log = tmp_path / "a", tmp_path / "b", []
    _write(fa / "g.state", b"v1")
    a.push_state("g", str(fa))
    b.pull_state("g", str(fb))
    w = SaveWatcher(b, "dev-b", log.append, settle_seconds=5)

    _write(fa / "g.state", b"v2")
    v2 = a.push_state("g", str(fa))
    _write(fb / "g.state", b"v1", age_seconds=30)  # merely behind
    assert w.check_state("g", "Game", str(fb)) is False and log == []
    _write(fb / "g.state", b"v3!", age_seconds=30)  # both changed
    assert w.check_state("g", "Game", str(fb)) is False
    assert w.check_state("g", "Game", str(fb)) is False
    assert a.get_state_meta("g")["hash"] == v2
    assert len(log) == 1 and "both copies changed" in log[0]

    b.pull_state("g", str(fb))
    _write(fb / "g.state", b"v4!!", age_seconds=30)  # only this device changed
    assert w.check_state("g", "Game", str(fb)) is True
    assert a.get_state_meta("g")["hash"] != v2


def test_state_token_ignores_bak_files(tmp_path):
    folder = tmp_path / "states" / "Game"
    _write(folder / "Game.state", b"slot0", age_seconds=30)
    token_before, _ = _state_token(folder)
    _write(folder / "Game.state.bak", b"old-backup", age_seconds=30)
    token_after, _ = _state_token(folder)
    assert token_before == token_after  # .bak doesn't change the token


def test_state_locked_by_other_is_skipped(tmp_path):
    folder = tmp_path / "states" / "Game"
    _write(folder / "Game.state", b"slot0", age_seconds=30)
    client = _FakeClient(lock={"locked": True, "device_id": "other"})
    w = SaveWatcher(client, "dev-1", settle_seconds=5)
    assert w.check_state("g", "Game", str(folder)) is False
    assert client.pushed_states == []


# ── shared cards (#775) ──────────────────────────────────────────────────────

def test_shared_cards_and_states_are_never_watched_per_game(live_server):
    c = SyncClient(live_server["host"], live_server["port"], "", "dev-1", "PC")
    for name, console in (("ps2game", "PS2"), ("gcgame", "GC"), ("gbagame", "GBA")):
        c.add_game(name, console)
        c.set_game_device(name, GameDeviceConfig(rom_path=f"/roms/{name}", save_path=f"/saves/{name}", state_path=f"/states/{name}"))
    assert {(slug, kind) for slug, _, kind, _ in _build_targets(c)} == {
        ("gcgame", "state"),  # shared card, but per-game states
        ("gbagame", "save"), ("gbagame", "state"),
    }
