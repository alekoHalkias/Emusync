"""Save/state paths registered for a received ROM (#765): derived from another game
on the console only when that game's path is named after its ROM. Real server."""
from __future__ import annotations

import os

import pytest

from cli.consoles_data import _IMPORT_CONSOLES
from cli.transfer import _derive_game_path, _receive_transfer
from server.blob_tree import pack_tree
from server.sync_client import GameDeviceConfig
from tests.test_manual_transfer_cli import _device_client

ABBR = {c["key"]: c["abbr"] for c in _IMPORT_CONSOLES}


def _receive(live_server, tmp_path, console, ref_rom, new_rom, save, state=""):
    """Device B has "Old" on *console*; A sends it "New". Returns B's config for New."""
    roms = tmp_path / "roms"
    roms.mkdir()
    a, b = (_device_client(live_server, i, i) for i in ("dev-a", "dev-b"))
    b.add_game("Old", console)
    b.set_game_device("old", GameDeviceConfig(
        rom_path=str(roms / ref_rom), save_path=save, state_path=state, launch_command='emu "%ROM%"',
        rom_folder_path=str(roms), device_local_folder=str(roms),
    ))
    b.add_game("New", console)
    src = tmp_path / new_rom
    src.write_bytes(b"ROM")
    a.create_rom_transfer("new", "dev-b", str(roms / new_rom), str(src))
    [t] = b.list_pending_transfers()
    log: list[str] = []
    assert _receive_transfer(b, t["id"], t["destination_path"], "new", console, "New", log.append), log
    gd = b.get_game_device("new")
    assert gd.launch_command == 'emu "%ROM%"'
    assert gd.rom_path == str(roms / os.path.splitext(new_rom)[0] / new_rom)
    return gd


def test_title_id_save_is_left_blank(live_server, tmp_path):
    gd = _receive(live_server, tmp_path, ABBR["wii"], "Old.wbfs", "New.wbfs",
                  save="/wii/title/00010000/524d4350/data", state="/states/shared")
    assert (gd.save_path, gd.state_path) == ("", "")


def test_filename_based_paths_are_derived(live_server, tmp_path):
    gd = _receive(live_server, tmp_path, ABBR["gba"], "Old.gba", "New.gba",
                  save="/saves/Old/Old.srm", state="/states/Old")
    assert (gd.save_path, gd.state_path) == ("/saves/New/New.srm", "/states/New")


@pytest.mark.parametrize("key, state, expected_state", [
    ("ps2", "/pcsx2/sstates", "/pcsx2/sstates"),  # shared card and shared states
    ("gamecube", "/states/Old", "/states/New"),   # shared card, per-game states
])
def test_shared_folders_are_kept(live_server, tmp_path, key, state, expected_state):
    gd = _receive(live_server, tmp_path, ABBR[key], "Old.iso", "New.iso", save="/Old/shared/card", state=state)
    assert (gd.save_path, gd.state_path) == ("/Old/shared/card", expected_state)


@pytest.mark.parametrize("path, old, new, expected", [
    ("/home/Wii/title/524d4350/data", "Wii", "New", ""),                # stem is an unrelated folder
    ("/home/mario/title/524d4350/data", "mario", "New", ""),
    ("/home/Old/saves/Old.srm", "Old", "New", "/home/Old/saves/New.srm"),  # only the file name
    ("/saves/Older/Older.srm", "Old", "New", ""),                       # stem is only a prefix
    ("/saves/Old (USA).srm", "Old", "New", ""),
    ("/states/Old.state.auto", "Old", "New", "/states/New.state.auto"),
    ("/saves/Dr. Old.srm", "Dr. Old", "St. New", "/saves/St. New.srm"),
    ("/saves/Old.srm", "Old", "Old", ""),                               # same stem: the other game's file
    ("", "Old", "New", ""),
])
def test_derive_game_path(path, old, new, expected):
    assert _derive_game_path(path, old, new) == expected


@pytest.mark.parametrize("kind", ["rom", "rom-folder"])
def test_receiving_a_configured_game_again_keeps_its_own_paths(live_server, tmp_path, kind):
    roms = tmp_path / "roms"
    roms.mkdir()
    a, b = (_device_client(live_server, i, i) for i in ("dev-a", "dev-b"))
    b.add_game("New", "Wii")
    b.set_game_device("new", GameDeviceConfig(
        rom_path=str(roms / "New.wbfs"), save_path="/wii/title/00010000/aaaa/data", state_path="/states/mine",
        launch_command='emu "%ROM%"', rom_folder_path=str(roms), device_local_folder=str(roms),
    ))
    src = tmp_path / "New.wbfs"
    if kind == "rom":
        src.write_bytes(b"ROM")
        dest = roms / "New.wbfs"
    else:
        folder = tmp_path / "pack"
        folder.mkdir()
        (folder / "New.wbfs").write_bytes(b"ROM")
        src.write_bytes(pack_tree(folder))
        dest = roms / "New" / "New.wbfs"
    a.create_rom_transfer("new", "dev-b", str(dest), str(src), kind=kind)
    [t] = b.list_pending_transfers()
    log: list[str] = []
    assert _receive_transfer(b, t["id"], t["destination_path"], "new", "Wii", "New", log.append, kind=kind), log
    gd = b.get_game_device("new")
    assert (gd.save_path, gd.state_path) == ("/wii/title/00010000/aaaa/data", "/states/mine")
