"""Save-safety rules that no other test proved (#778). The full list of rules and their
tests is src/docs/SAVE_SAFETY.md.

`emusync run` is exercised whole: real server, real SQLite, and a real child process as
the emulator. The strict xfail tests at the end reproduce rules that are broken today."""
from __future__ import annotations

import hashlib
import importlib
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import uvicorn

import cli.run as run_mod
import server.config as cfg_module
from cli.run import _reconcile_save, _resolve_written_save
from cli.watch import SaveWatcher
from server import api as api_module
from server.store import Store
from server.store.devices import _DEVICE_REFS
from server.sync_client import GameDeviceConfig, SyncClient, content_hash
from tests.conftest import tree
from tests.test_manual_transfer_cli import _device_client, _write_cfg

SRC = Path(__file__).resolve().parents[1]


def _h(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class _Device:
    """One real device: its config, its client, and `emusync run` with a Python
    one-liner as the emulator."""

    def __init__(self, monkeypatch, tmp_path: Path, live: dict, name: str = "dev-a") -> None:
        # No notify-send/zenity and no display: a blocked launch must not open a dialog.
        monkeypatch.setenv("PATH", str(tmp_path / "no-bin"))
        for var in ("DISPLAY", "WAYLAND_DISPLAY"):
            monkeypatch.delenv(var, raising=False)
        self.dir = tmp_path / name
        self.dir.mkdir()
        cfg = _write_cfg(monkeypatch, tmp_path, live, name, name)
        cfg.data_dir = str(self.dir / "data")
        Path(cfg.data_dir).mkdir()
        cfg_module.save(cfg)
        self.client = _device_client(live, name, name)

    def game(self, name: str, save: Path, console: str = "GBA") -> str:
        slug = self.client.add_game(name, console)["slug"]
        rom = self.dir / "game.rom"
        rom.write_bytes(b"ROM")
        self.client.set_game_device(slug, GameDeviceConfig(
            rom_path=str(rom), save_path=str(save), launch_command="unused"))
        return slug

    def play(self, slug: str, emulator: str = "pass") -> int:
        with pytest.raises(SystemExit) as exc:
            run_mod.run_game.callback(slug, (sys.executable, "-c", emulator))
        return exc.value.code


@pytest.fixture
def device(monkeypatch, tmp_path, live_server):
    return _Device(monkeypatch, tmp_path, live_server)


# ── the list itself ───────────────────────────────────────────────────────────

def test_every_test_named_in_save_safety_md_exists():
    text = (SRC / "docs" / "SAVE_SAFETY.md").read_text()
    files = {p.name: p for d in (SRC / "tests", SRC / "gui") for ext in ("test_*.py", "*.test.ts")
             for p in d.rglob(ext) if "node_modules" not in p.parts}
    named = re.findall(r"`([\w.]+)::([^`]+)`", text)
    assert len(named) > 50  # the pattern still matches the table
    missing = []
    for file, test in named:
        body = files[file].read_text() if file in files else ""
        found = (re.search(rf"^\s*(async )?def {re.escape(test)}\(", body, re.M) if file.endswith(".py")
                 else f'"{test}"' in body)
        if not found:
            missing.append(f"{file}::{test}")
    assert not missing, f"SAVE_SAFETY.md names tests that do not exist: {missing}"
    rows = [line for line in text.splitlines() if re.match(r"\| \d+ \|", line)]
    bare = [line for line in rows if "::" not in line and "Not tested:" not in line]
    assert rows and not bare, f"rules without a test or a reason: {bare}"


# ── one whole `emusync run` session ───────────────────────────────────────────

def test_session_pulls_newer_save_then_pushes_progress_and_unlocks(device, live_server):
    save = device.dir / "g.srm"
    save.write_bytes(b"old")
    slug = device.game("Zelda", save)
    device.client.push_save(slug, str(save))
    other = _device_client(live_server, "dev-b", "B")
    newer = device.dir / "b.srm"
    newer.write_bytes(b"newer")
    other.push_save(slug, str(newer))

    seen = device.dir / "seen"
    assert device.play(slug, f"""
from pathlib import Path
Path({str(seen)!r}).write_bytes(Path({str(save)!r}).read_bytes())
Path({str(save)!r}).write_bytes(b"progress")
""") == 0

    assert seen.read_bytes() == b"newer"  # the game started from the newest save
    assert save.with_name("g.srm.bak").read_bytes() == b"old"
    assert other.get_save_meta(slug)["hash"] == _h(b"progress")
    assert not other.get_lock(slug)["locked"]


def test_lock_is_held_while_the_game_runs(device, live_server):
    save = device.dir / "g.srm"
    save.write_bytes(b"save")
    slug = device.game("Zelda", save)
    result = device.dir / "result"
    device.play(slug, f"""
import sys; sys.path.insert(0, {str(SRC)!r})
from pathlib import Path
from server.sync_client import SyncClient
try:
    SyncClient({live_server["host"]!r}, {live_server["port"]}, "", "dev-b", "B").acquire_lock({slug!r})
    Path({str(result)!r}).write_text("stolen")
except ValueError:
    Path({str(result)!r}).write_text("refused")
""")
    assert result.read_text() == "refused"


@pytest.mark.parametrize("holder", ["dev-b", "dev-a"])  # dev-a: already running on this device
def test_locked_game_is_not_launched(device, live_server, holder):
    save = device.dir / "g.srm"
    save.write_bytes(b"stale")
    slug = device.game("Zelda", save)
    _device_client(live_server, holder, holder).acquire_lock(slug)
    started = device.dir / "started"
    device.play(slug, f"open({str(started)!r}, 'w')")
    assert not started.exists()
    assert device.client.get_save_meta(slug) is None  # nothing synced under the other session's lock
    assert device.client.get_lock(slug)["device_id"] == holder


def test_lock_is_released_only_by_its_holder(device, live_server):
    slug = device.game("Zelda", device.dir / "g.srm")
    device.client.acquire_lock(slug)
    _device_client(live_server, "dev-b", "B").release_lock(slug)
    assert device.client.get_lock(slug)["locked"]


def test_heartbeat_refreshes_the_lock(device, monkeypatch):
    monkeypatch.setattr(run_mod, "_HEARTBEAT_INTERVAL_SECONDS", 0.05)
    slug = device.game("Zelda", device.dir / "g.srm")
    device.client.acquire_lock(slug)
    first = device.client.get_lock(slug)["acquired_at"]
    stop = threading.Event()
    thread = run_mod._start_lock_heartbeat(device.client, slug, stop)
    try:
        deadline = time.monotonic() + 5
        while device.client.get_lock(slug)["acquired_at"] == first and time.monotonic() < deadline:
            time.sleep(0.05)
        assert device.client.get_lock(slug)["acquired_at"] > first
    finally:
        stop.set()
        thread.join(timeout=5)


@pytest.mark.skipif(not hasattr(signal, "SIGHUP"), reason="POSIX signals")
@pytest.mark.parametrize("name", ["SIGTERM", "SIGINT", "SIGHUP"])
def test_stopping_the_game_still_pushes_and_unlocks(device, name):
    save = device.dir / "g.srm"
    save.write_bytes(b"old")
    slug = device.game("Zelda", save)
    try:
        device.play(slug, f"""
import os, signal, time
os.kill(os.getppid(), signal.{name})
time.sleep(0.2)
open({str(save)!r}, "w").write("progress")
""")
    except KeyboardInterrupt:
        pytest.fail("the signal skipped the push")
    assert device.client.get_save_meta(slug)["hash"] == _h(b"progress")
    assert not device.client.get_lock(slug)["locked"]


@pytest.mark.skipif(not hasattr(os, "fork"), reason="POSIX only; Windows pushes inline")
def test_detached_push_keeps_the_lock_until_it_is_done(device, live_server, tmp_path):
    save = device.dir / "g.srm"
    save.write_bytes(b"old")
    slug = device.game("Zelda", save)
    device.client.push_save(slug, str(save))
    conf = tmp_path / "conf"
    conf.mkdir()
    (tmp_path / "dev-a.toml").rename(conf / "emusync.toml")
    env = {**os.environ, "EMUSYNC_CONFIG_DIR": str(conf), "EMUSYNC_DATA_DIR": str(device.dir / "data")}
    proc = subprocess.run([sys.executable, str(SRC / "emusync.py"), "run", slug, "--", sys.executable, "-c",
                           f"open({str(save)!r}, 'w').write('progress'); raise SystemExit(3)"],
                          env=env, capture_output=True, timeout=30)
    assert proc.returncode == 3, proc.stderr

    def events() -> list[str]:
        rows = device.client._client.get(device.client._url("/events")).json()
        return [e["type"] for e in rows if e["game_slug"] == slug]
    deadline = time.monotonic() + 15
    while "game_stopped" not in events() and time.monotonic() < deadline:
        time.sleep(0.05)
    time.sleep(0.2)  # a second release would show up here
    # Newest first. One release, by the background child, after its push.
    assert events()[:3] == ["game_stopped", "save_synced", "game_started"]
    assert device.client.get_save_meta(slug)["hash"] == _h(b"progress")
    assert "Pushed save" in (device.dir / "data" / "launch.log").read_text()


@pytest.mark.skipif(not hasattr(os, "fork"), reason="POSIX only; Windows pushes inline")
def test_detached_push_leaves_the_launchers_session(tmp_path):
    out = tmp_path / "out"
    script = f"""
import os, signal, sys, time
sys.path.insert(0, {str(SRC)!r})
from pathlib import Path
cgroup = lambda: Path("/proc/self/cgroup").read_text() if os.path.exists("/proc/self/cgroup") else ""
before = cgroup()
from cli.run_offline import _detach_after_game
_detach_after_game(0, Path({str(tmp_path / "launch.log")!r}))
ignored = signal.getsignal(signal.SIGHUP) == signal.SIG_IGN
time.sleep(0.3)  # systemd moves the process shortly after the call
Path({str(out)!r} + ".part").write_text(f"{{os.getsid(0) == os.getpid()}} {{ignored}} {{before != cgroup()}}")
os.replace({str(out)!r} + ".part", {str(out)!r})
"""
    subprocess.run([sys.executable, "-c", script], timeout=10, check=True)
    deadline = time.monotonic() + 10
    while not out.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    own_session, hangup_ignored, own_scope = out.read_text().split()
    assert (own_session, hangup_ignored) == ("True", "True")
    if shutil.which("busctl") and subprocess.run(["busctl", "--user", "status"], capture_output=True).returncode == 0:
        assert own_scope == "True"


def test_shared_card_is_synced_for_the_console_not_the_game(device):
    card = device.dir / "Mcd001.ps2"
    card.write_bytes(b"card")
    slug = device.game("GT3", card, "PS2")
    device.play(slug)
    assert device.client.get_console_memcard_meta("PS2")["hash"] == _h(b"card")
    assert device.client.get_save_meta(slug) is None


def test_save_written_under_another_name_is_adopted_and_pushed(device):
    saves = device.dir / "saves"
    configured, written = saves / "rom" / "rom.srm", saves / "Label" / "Label.srm"
    for p in (configured, written):
        p.parent.mkdir(parents=True)
    slug = device.game("Zelda", configured)
    device.play(slug, f"open({str(written)!r}, 'w').write('progress')")
    assert device.client.get_save_meta(slug)["hash"] == _h(b"progress")
    assert device.client.get_game_device(slug).save_path == str(written)


def test_configured_save_is_kept_when_another_save_is_newer(tmp_path):
    mine, other = tmp_path / "Mine" / "Mine.srm", tmp_path / "Other" / "Other.srm"
    for p in (mine, other):
        p.parent.mkdir()
        p.write_bytes(b"x")
    now = time.time()
    os.utime(other, (now + 60, now + 60))
    assert _resolve_written_save(str(mine), now - 60) == str(mine)


@pytest.mark.parametrize("module,attr,resolve,rel", [
    ("cli.run_wii", "_WII_NAND_ROOTS", "_resolve_written_wii_save", "title/00010000/{}/data"),
    ("cli.run_ps3", "_PS3_SAVE_ROOTS", "_resolve_written_ps3_save", "{}"),
    ("cli.run_switch", "_SWITCH_NAND_ROOTS", "_resolve_written_switch_save", "PROFILE/{}"),
])
def test_only_the_title_written_this_session_is_learned(monkeypatch, tmp_path, module, attr, resolve, rel):
    mod = importlib.import_module(module)
    monkeypatch.setattr(mod, attr, (tmp_path,))
    played, untouched = tmp_path / rel.format("AAAA"), tmp_path / rel.format("BBBB")
    for d in (played, untouched):
        d.mkdir(parents=True)
        (d / "save.bin").write_bytes(b"x")
    old = time.time() - 3600
    os.utime(untouched / "save.bin", (old, old))
    assert getattr(mod, resolve)(old + 60) == str(played)


@pytest.mark.parametrize("bad", [b"", b"x" * 100])
def test_truncated_save_is_not_pushed_after_a_session(device, bad):
    save = device.dir / "g.srm"
    save.write_bytes(b"G" * 1000)
    slug = device.game("Zelda", save)
    device.client.push_save(slug, str(save))
    device.play(slug, f"open({str(save)!r}, 'wb').write({bad!r})")
    assert device.client.get_save_meta(slug)["hash"] == _h(b"G" * 1000)


def test_server_missing_one_health_check_still_syncs(monkeypatch, tmp_path):
    """The server starts answering only after the first check has failed."""
    store = Store(str(tmp_path / "server"))
    api_module.init(store, "", str(tmp_path / "server"))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    device = _Device(monkeypatch, tmp_path, {"host": "127.0.0.1", "port": port})
    save, rom = device.dir / "g.srm", device.dir / "game.rom"
    save.write_bytes(b"save")
    rom.write_bytes(b"ROM")
    store.ensure_device("dev-a", "dev-a")
    store.add_game("zelda", "Zelda", "GBA")
    store.set_game_device(_game_device_row("zelda", rom, save))
    server = uvicorn.Server(uvicorn.Config(api_module.app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=lambda: (time.sleep(0.5), server.run()), daemon=True)
    thread.start()
    try:
        device.play("zelda")
        assert device.client.get_save_meta("zelda")["hash"] == _h(b"save")
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def _game_device_row(slug: str, rom: Path, save: Path):
    from server.store.models import GameDevice
    return GameDevice(game_slug=slug, device_id="dev-a", rom_path=str(rom), save_path=str(save),
                      launch_command="unused")


# ── reconcile and storage ─────────────────────────────────────────────────────

def test_progress_nested_in_a_folder_card_counts_as_newer(device, live_server):
    """No baseline, so mtimes decide; only a file one level down is newer (#402)."""
    other = _device_client(live_server, "dev-b", "B")
    theirs, mine = device.dir / "theirs", device.dir / "mine"
    for root, data in ((theirs, b"other"), (mine, b"progress")):
        (root / "GAME1").mkdir(parents=True)
        (root / "GAME1" / "data").write_bytes(data)
        (root / "top").write_bytes(b"same")
    slug = device.game("Zelda", mine)
    other.push_save(slug, str(theirs))
    now = time.time()
    os.utime(mine / "GAME1" / "data", (now + 3600, now + 3600))
    for p in (mine / "top", mine / "GAME1", mine):
        os.utime(p, (now - 3600, now - 3600))
    cfg = SimpleNamespace(data_dir=str(device.dir / "data"), device_id="dev-a")
    _reconcile_save(device.client, cfg, slug, str(mine))
    assert (mine / "GAME1" / "data").read_bytes() == b"progress"
    assert device.client.get_save_meta(slug)["device_id"] == "dev-a"


def test_folder_hash_sees_a_same_size_change_but_not_a_touch(tmp_path):
    (tmp_path / "save.bin").write_bytes(b"level 1")
    first = content_hash(tmp_path)
    os.utime(tmp_path / "save.bin", (1, 1))
    assert content_hash(tmp_path) == first
    (tmp_path / "save.bin").write_bytes(b"level 2")
    assert content_hash(tmp_path) != first


def test_pulled_save_replaces_the_file_in_one_step(device):
    """A hard link keeps the old file visible: writing into it would show here."""
    new, save, link = (device.dir / n for n in ("new.srm", "g.srm", "link"))
    new.write_bytes(b"new")
    save.write_bytes(b"old")
    os.link(save, link)
    slug = device.game("Zelda", save)
    device.client.push_save(slug, str(new))
    device.client.pull_save(slug, str(save))
    assert save.read_bytes() == b"new" and link.read_bytes() == b"old"


def test_pull_with_nothing_on_the_server_keeps_the_local_save(device):
    save = device.dir / "g.srm"
    save.write_bytes(b"mine")
    slug = device.game("Zelda", save)
    assert device.client.pull_save(slug, str(save)) == (False, None)
    assert save.read_bytes() == b"mine"


def test_save_and_card_transfers_get_the_long_timeout(device):
    save = device.dir / "g.srm"
    save.write_bytes(b"save")
    slug = device.game("Zelda", save)
    read: list[float] = []
    device.client._client.event_hooks["request"].append(
        lambda request: read.append(request.extensions["timeout"]["read"]))
    device.client.push_save(slug, str(save))
    device.client.pull_save(slug, str(save))
    device.client.push_console_memcard("PS2", str(save))
    device.client.pull_console_memcard("PS2", str(save))
    assert len(read) == 4 and min(read) >= 300


def test_watcher_does_not_push_when_the_lock_check_fails(device, live_server):
    class _LockFails(SyncClient):
        def get_lock(self, slug):
            raise httpx.ReadTimeout("slow")

    save = device.dir / "g.srm"
    save.write_bytes(b"save")
    slug = device.game("Zelda", save)
    client = _LockFails(live_server["host"], live_server["port"], "", "dev-a", "dev-a")
    assert SaveWatcher(client, "dev-a").check_save(slug, "Zelda", str(save), now=time.time() + 60) is False
    assert device.client.get_save_meta(slug) is None


def test_every_device_column_is_moved_when_devices_merge(tmp_path):
    conn = Store(str(tmp_path))._conn
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    columns = {(t, c[1]) for t in tables for c in conn.execute(f"PRAGMA table_info({t})")
               if c[1].endswith("device_id") or c[1] == "pushed_by"}
    assert columns == set(_DEVICE_REFS)


def test_pruned_files_are_still_there_when_the_rows_are_committed(tmp_path):
    store = Store(str(tmp_path))
    store.ensure_device("d", "D")
    store.add_game("g", "G")
    for i in range(5):
        store.push_save("g", "d", tree(b"v%d" % i))
    staged = store.new_upload_path()
    staged.write_bytes(tree(b"v5"))
    folder = tmp_path / "blobs" / "saves"
    at_commit: list[int] = []
    store._conn.set_trace_callback(
        lambda sql: at_commit.append(len(list(folder.iterdir()))) if sql.startswith("COMMIT") else None)
    store.push_save_file("g", "d", staged, _h(b"v5"), 2)
    store._conn.set_trace_callback(None)
    assert at_commit == [6] and len(list(folder.iterdir())) == 5


# ── rules that are broken today (details in tools/plans/778-handoff.md) ────────

def _broken(why: str):
    return pytest.mark.xfail(strict=True, raises=AssertionError, reason=why)


@pytest.mark.parametrize("bad", [b"", b"x" * 100])
def test_truncated_save_is_not_pushed_by_the_next_launch(device, bad):
    save = device.dir / "g.srm"
    save.write_bytes(b"G" * 1000)
    slug = device.game("Zelda", save)
    device.client.push_save(slug, str(save))
    save.write_bytes(bad)  # what a crashed session leaves behind
    device.play(slug)
    assert device.client.get_save_meta(slug)["hash"] == _h(b"G" * 1000)
    assert save.read_bytes() == b"G" * 1000  # the good save is back, the broken one kept
    assert save.with_name("g.srm.bak").read_bytes() == bad


def test_empty_save_is_not_pushed_when_the_server_has_none(device):
    save = device.dir / "g.srm"
    save.write_bytes(b"")
    slug = device.game("Zelda", save)
    device.play(slug)
    assert device.client.get_save_meta(slug) is None


class _MetaFailsInSession(SyncClient):
    """The real client, with the save metadata request timing out once *marker* exists."""
    marker: Path

    def get_save_meta(self, slug):
        if self.marker.exists():
            raise httpx.ReadTimeout("slow")
        return super().get_save_meta(slug)


def test_truncated_save_is_not_pushed_when_the_size_check_fails(device, live_server, monkeypatch):
    save = device.dir / "g.srm"
    save.write_bytes(b"G" * 1000)
    slug = device.game("Zelda", save)
    device.client.push_save(slug, str(save))
    flaky = _MetaFailsInSession(live_server["host"], live_server["port"], "", "dev-a", "dev-a")
    flaky.marker = device.dir / "played"
    real = run_mod._client
    monkeypatch.setattr(run_mod, "_client", lambda cfg: flaky)
    device.play(slug, f"open({str(save)!r}, 'w').write('x'); open({str(flaky.marker)!r}, 'w')")
    assert flaky.marker.exists()
    assert device.client.get_save_meta(slug)["hash"] == _h(b"G" * 1000)

    # A good save skipped the same way reaches the server at the next launch.
    save.write_bytes(b"H" * 1000)
    monkeypatch.setattr(run_mod, "_client", real)
    device.play(slug)
    assert device.client.get_save_meta(slug)["hash"] == _h(b"H" * 1000)


@_broken("run.py:run_game pushes after the game without checking that the server moved")
def test_save_changed_on_both_sides_during_a_session_is_reported(device, live_server):
    """Two devices play two different PS2 games at once: locks are per game, the card is shared."""
    card, theirs = device.dir / "Mcd001.ps2", device.dir / "theirs.ps2"
    card.write_bytes(b"base")
    theirs.write_bytes(b"from-b")
    slug = device.game("GT3", card, "PS2")
    device.client.push_console_memcard("PS2", str(card))
    device.play(slug, f"""
import sys; sys.path.insert(0, {str(SRC)!r})
from server.sync_client import SyncClient
b = SyncClient({live_server["host"]!r}, {live_server["port"]}, "", "dev-b", "B")
b.push_console_memcard("PS2", {str(theirs)!r})
open({str(card)!r}, "w").write("from-a")
""")
    assert _h(b"from-b") in {g["hash"] for g in device.client._client.get(
        device.client._url("/consoles/PS2/memcard/history")).json()}
    assert device.client._client.get(device.client._url("/conflicts")).json()


@_broken("run.py:run_game pushes the card right after the format mismatch skipped the pull")
def test_mismatched_gc_card_is_not_replaced_after_the_game(device, live_server, monkeypatch, tmp_path):
    ini = tmp_path / "Dolphin.ini"
    ini.write_text("[Core]\nSlotA = GCIFolder\n")
    monkeypatch.setattr("cli.detect._DOLPHIN_INI", {"native": str(ini), "flatpak": str(ini)})
    mine, theirs = device.dir / "GC", device.dir / "theirs"
    for root, name, data in ((mine, "a.gci", b"mine"), (theirs, "MemoryCardA.raw", b"them")):
        root.mkdir()
        (root / name).write_bytes(data)
    slug = device.game("Melee", mine, "GC")
    device.client.push_console_memcard("GC", str(mine), "GCIFolder")
    _device_client(live_server, "dev-b", "B").push_console_memcard("GC", str(theirs), "MemoryCard")
    device.play(slug)
    assert device.client.get_console_memcard_meta("GC")["card_format"] == "MemoryCard"


def _linked_pair(device, a_save: bytes, b_save: bytes, keep: str = "self") -> tuple[str, str, Path, Path]:
    """Two games on one device, each with its own save file, sharing one save group.
    Callers use saves of equal size, so the shrink guard never decides the outcome."""
    a, b = device.dir / "a.srm", device.dir / "b.srm"
    a.write_bytes(a_save)
    b.write_bytes(b_save)
    root, member = device.game("Emerald", a), device.game("Emerald Translated", b)
    device.client.push_save(root, str(a))
    device.client.push_save(member, str(b))
    device.client._client.put(device.client._url(f"/games/{member}/save-link"),
                              json={"target": root, "keep": keep}).raise_for_status()
    return root, member, a, b



def test_linked_game_starts_from_the_progress_of_the_other_game(device):
    root, member, a, b = _linked_pair(device, b"level 1", b"level 1")
    device.play(root, f"open({str(a)!r}, 'w').write('level 2')")
    device.play(member)
    assert device.client.get_save_meta(root)["hash"] == _h(b"level 2")


def test_watcher_does_not_push_a_linked_games_old_save(device):
    root, member, a, b = _linked_pair(device, b"level 1", b"level 1")
    a.write_bytes(b"level 2")
    device.client.push_save(root, str(a))
    SaveWatcher(device.client, "dev-a").check_save(member, "member", str(b), now=time.time() + 60)
    assert device.client.get_save_meta(root)["hash"] == _h(b"level 2")


def test_save_chosen_when_linking_survives_the_next_launch(device):
    root, member, a, b = _linked_pair(device, b"chosen", b"unkept", keep="target")
    assert device.client.get_save_meta(root)["hash"] == _h(b"chosen")
    device.play(member)
    assert device.client.get_save_meta(root)["hash"] == _h(b"chosen")


def test_failed_restore_keeps_the_current_save(tmp_path):
    store = Store(str(tmp_path))
    store.ensure_device("d", "D")
    store.add_game("g", "G")
    store.push_save("g", "d", tree(b"one"))
    store.push_save("g", "d", tree(b"two"))
    folder = tmp_path / "blobs" / "saves"
    folder.chmod(0o555)  # the write fails, as on a full disk
    try:
        with pytest.raises(OSError):
            store.restore_save("g", store.list_save_history("g")[-1]["id"])
    finally:
        folder.chmod(0o755)
    store.log_event("any later commit", "g", "d")
    assert store.pull_save("g")[0] == tree(b"two")
    assert not list((tmp_path / "blobs" / ".uploads").iterdir())
