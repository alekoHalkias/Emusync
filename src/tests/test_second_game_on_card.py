"""Two devices playing different games that share one memory card, and GameCube cards in
different formats (#782). Whole `emusync run` sessions against a real server."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import server.config as cfg_module
from cli.run_second_game import hold_card, restore_leftover_cards
from tests.test_manual_transfer_cli import _device_client
from tests.test_save_safety import _Device, _h, device  # noqa: F401 (fixture)


@pytest.fixture
def ps2(device, live_server):
    """This device with a synced PS2 card, and device B playing another PS2 game."""
    card = device.dir / "Mcd001.ps2"
    card.write_bytes(b"base")
    slug = device.game("GT3", card, "PS2")
    device.client.push_console_memcard("PS2", str(card))
    b = _device_client(live_server, "dev-b", "B")
    b.acquire_lock(b.add_game("Ico", "PS2")["slug"])
    return device, card, slug, b


def _push_from_b(device, b, data: bytes) -> None:
    theirs = device.dir / "theirs.ps2"
    theirs.write_bytes(data)
    b.push_console_memcard("PS2", str(theirs))


def _server_hash(device) -> str:
    return device.client.get_console_memcard_meta("PS2")["hash"]


def test_second_game_warns_and_its_changes_are_not_kept(ps2, capsys):
    device, card, slug, b = ps2
    _push_from_b(device, b, b"b-01")
    seen = device.dir / "seen"
    assert device.play(slug, f"""
from pathlib import Path
Path({str(seen)!r}).write_bytes(Path({str(card)!r}).read_bytes())
Path({str(card)!r}).write_bytes(b"mine")
""") == 0
    err = capsys.readouterr().err
    assert "Ico is running on B" in err and "will NOT be saved" in err
    assert seen.read_bytes() == b"b-01"  # it still starts from the newest card
    assert _server_hash(device) == _h(b"b-01")
    assert card.read_bytes() == b"b-01"
    assert card.with_name("Mcd001.ps2.bak").read_bytes() == b"mine"

    # B saves and quits; the next launch here gets B's card, with no conflict.
    _push_from_b(device, b, b"b-02")
    b.release_lock("ico")
    device.play(slug)
    assert card.read_bytes() == b"b-02"
    assert not device.client._client.get(device.client._url("/conflicts")).json()


def test_unsynced_progress_from_before_the_second_game_survives(ps2):
    device, card, slug, b = ps2
    card.write_bytes(b"offline progress")
    device.play(slug, f"open({str(card)!r}, 'w').write('mine')")
    assert card.read_bytes() == b"offline progress"
    assert _server_hash(device) == _h(b"base")
    b.release_lock("ico")
    device.play(slug)
    assert _server_hash(device) == _h(b"offline progress")


def test_second_game_without_a_card_leaves_none_behind(device, live_server):
    card = device.dir / "Mcd001.ps2"
    slug = device.game("GT3", card, "PS2")
    b = _device_client(live_server, "dev-b", "B")
    b.acquire_lock(b.add_game("Ico", "PS2")["slug"])
    device.play(slug, f"open({str(card)!r}, 'w').write('mine')")
    assert not card.exists()
    assert card.with_name("Mcd001.ps2.bak").read_bytes() == b"mine"
    assert device.client.get_console_memcard_meta("PS2") is None


def test_folder_card_is_put_back(device, live_server):
    card = device.dir / "SAVEDATA"
    (card / "GAME1").mkdir(parents=True)
    (card / "GAME1" / "a").write_bytes(b"base")
    slug = device.game("Patapon", card, "PSP")
    device.client.push_console_memcard("PSP", str(card))
    b = _device_client(live_server, "dev-b", "B")
    b.acquire_lock(b.add_game("Lumines", "PSP")["slug"])
    device.play(slug, f"open({str(card / 'GAME1' / 'a')!r}, 'w').write('mine')")
    assert (card / "GAME1" / "a").read_bytes() == b"base"
    assert (device.dir / "SAVEDATA.bak" / "GAME1" / "a").read_bytes() == b"mine"
    assert sorted(p.name for p in device.dir.glob("SAVEDATA*")) == ["SAVEDATA", "SAVEDATA.bak"]


@pytest.mark.parametrize("holder, console", [("dev-a", "PS2"), ("dev-b", "PSP")])
def test_other_locks_do_not_make_it_the_second_game(device, live_server, holder, console):
    card = device.dir / "Mcd001.ps2"
    card.write_bytes(b"base")
    slug = device.game("GT3", card, "PS2")
    other = _device_client(live_server, holder, holder)
    other.acquire_lock(other.add_game("Ico", console)["slug"])
    device.play(slug, f"open({str(card)!r}, 'w').write('mine')")
    assert _server_hash(device) == _h(b"mine")


def test_card_left_by_a_crash_is_put_back_at_the_next_launch(ps2):
    device, card, slug, b = ps2
    cfg = cfg_module.load()
    held = hold_card(cfg, "PS2", str(card))
    card.write_bytes(b"mine")

    running = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "emusync"])
    try:
        (held / "owner.json").write_text(json.dumps({"card": str(card), "pid": running.pid}))
        restore_leftover_cards(cfg)
        assert card.read_bytes() == b"mine"  # that session is still playing
    finally:
        running.kill()
        running.wait()

    b.release_lock("ico")
    device.play(slug)
    assert card.read_bytes() == b"base"
    assert _server_hash(device) == _h(b"base")
    assert not held.exists()


def test_unfinished_copy_is_dropped(ps2):
    device, card, slug, b = ps2
    b.release_lock("ico")
    held = device.dir / "data" / "held-cards" / "PS2"
    held.mkdir(parents=True)
    (held / "card").write_bytes(b"ba")
    device.play(slug)
    assert card.read_bytes() == b"base" and not held.exists()


def test_own_watcher_push_during_a_session_is_not_a_conflict(device, live_server):
    save = device.dir / "g.srm"
    save.write_bytes(b"base")
    slug = device.game("Zelda", save)
    device.client.push_save(slug, str(save))
    src = str(Path(__file__).resolve().parents[1])
    device.play(slug, f"""
import sys; sys.path.insert(0, {src!r})
from server.sync_client import SyncClient
open({str(save)!r}, "w").write("mid1")
SyncClient({live_server["host"]!r}, {live_server["port"]}, "", "dev-a", "dev-a").push_save({slug!r}, {str(save)!r})
open({str(save)!r}, "w").write("end1")
""")
    assert device.client.get_save_meta(slug)["hash"] == _h(b"end1")
    assert not device.client._client.get(device.client._url("/conflicts")).json()


def test_newer_card_in_another_format_is_not_pushed_before_the_game(device, live_server, monkeypatch, tmp_path):
    ini = tmp_path / "Dolphin.ini"
    ini.write_text("[Core]\nSlotA = GCIFolder\n")
    monkeypatch.setattr("cli.detect._DOLPHIN_INI", {"native": str(ini), "flatpak": str(ini)})
    mine, theirs = device.dir / "GC", device.dir / "theirs"
    for root, name, data in ((mine, "a.gci", b"mine"), (theirs, "MemoryCardA.raw", b"them")):
        root.mkdir()
        (root / name).write_bytes(data)
    slug = device.game("Melee", mine, "GC")
    _device_client(live_server, "dev-b", "B").push_console_memcard("GC", str(theirs), "MemoryCard")
    os.utime(mine / "a.gci", (4e9, 4e9))  # local is newer, which used to push it
    device.play(slug)
    assert device.client.get_console_memcard_meta("GC")["card_format"] == "MemoryCard"
    assert (mine / "a.gci").read_bytes() == b"mine"

    # Pushing by hand moves every device to this format; launches then sync again.
    device.client.push_console_memcard("GC", str(mine), "GCIFolder")
    device.play(slug, f"open({str(mine / 'a.gci')!r}, 'w').write('next')")
    meta = device.client.get_console_memcard_meta("GC")
    assert meta["card_format"] == "GCIFolder" and (mine / "a.gci").read_bytes() == b"next"
