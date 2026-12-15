"""Launch-command parsing: spaced/Windows emulator paths, spaced ROM paths (#702)
and Flatpak emulators (#766)."""
import json
import os
import shlex
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

import cli.console as console_module
from cli.common import split_launch_command
from cli.consoles_data import _IMPORT_CONSOLES
from cli.run import _resolve_launch_command
from tests.test_manual_transfer_cli import _device_client, _write_cfg
from tests.test_move_saves import _node_ok

GUI_MODULE = Path(__file__).resolve().parents[1] / "gui" / "electron" / "emulator" / "launchCommand.ts"


def _exe(d, name="My Emu/emu"):
    p = os.path.join(d, name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w").close()
    return p


def test_quoted_spaced_exec_is_one_arg():
    with tempfile.TemporaryDirectory() as d:
        exe = _exe(d)
        assert split_launch_command(f'"{exe}" "/roms/a b.gba"') == [exe, "/roms/a b.gba"]


def test_legacy_unquoted_spaced_exec_is_rejoined():
    with tempfile.TemporaryDirectory() as d:
        exe = _exe(d)
        assert split_launch_command(f'{exe} -L "/c/core.so" "/roms/a.gba"') == [exe, "-L", "/c/core.so", "/roms/a.gba"]


def test_windows_keeps_backslashes_and_strips_quotes():
    cmd = r'"C:\Program Files\Emu\emu.exe" "D:\roms\a b.iso"'
    assert split_launch_command(cmd, windows=True) == [r"C:\Program Files\Emu\emu.exe", r"D:\roms\a b.iso"]


def test_plain_and_unknown_commands_unchanged():
    assert split_launch_command("true --flag") == ["true", "--flag"]
    assert split_launch_command("no-such-emu-xyz a b") == ["no-such-emu-xyz", "a", "b"]


def test_bare_and_single_quoted_rom_token_with_spaces_is_one_arg():
    for tok in ("%ROM%", "'%ROM%'", '"%ROM%"'):
        gd = SimpleNamespace(launch_command=f"emu {tok}", rom_source="local",
                             rom_path="/roms/my game.gba", local_rom_path="")
        assert split_launch_command(_resolve_launch_command(gd)) == ["emu", "/roms/my game.gba"]


# ── Flatpak emulators (#766) ─────────────────────────────────────────────────

PCSX2 = ["flatpak", "run", "net.pcsx2.PCSX2"]
RETROARCH = ["flatpak", "run", "org.libretro.RetroArch"]


@pytest.mark.parametrize("windows", [False, True])
def test_stored_quoted_flatpak_command_is_split(windows):
    assert split_launch_command('"flatpak run net.pcsx2.PCSX2" -batch "/roms/a b.iso"', windows=windows) \
        == [*PCSX2, "-batch", "/roms/a b.iso"]
    assert split_launch_command('"flatpak run org.libretro.RetroArch" -L "/my cores/c.so" "/roms/a.gba"', windows=windows) \
        == [*RETROARCH, "-L", "/my cores/c.so", "/roms/a.gba"]


def test_unquoted_flatpak_command_is_unchanged():
    assert split_launch_command('flatpak run net.pcsx2.PCSX2 -batch "/roms/a b.iso"') == [*PCSX2, "-batch", "/roms/a b.iso"]


def test_real_file_named_like_a_flatpak_command_stays_one_arg(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "flatpak run emu").touch()
    assert split_launch_command('"flatpak run emu" x') == ["flatpak run emu", "x"]


def test_cli_import_stores_a_launchable_flatpak_command(tmp_path, monkeypatch, live_server):
    roms = tmp_path / "roms"
    roms.mkdir()
    (roms / "My Game.gba").write_bytes(b"ROM")
    _write_cfg(monkeypatch, tmp_path, live_server, "dev-a", "A")
    monkeypatch.setattr(console_module, "_detect_emulators_for_console", lambda _def: [{
        "label": "mGBA (Flatpak)", "exec_path": "flatpak run io.mgba.mGBA", "save_dir": str(tmp_path / "saves"),
    }])
    number = [c["key"] for c in _IMPORT_CONSOLES].index("gba") + 1
    res = CliRunner().invoke(console_module.console_import, input=f"{number}\n1\n{roms}\n\ny\n")
    gd = _device_client(live_server, "dev-a", "A").get_game_device("my-game")
    assert gd is not None, res.output
    assert gd.launch_command == 'flatpak run io.mgba.mGBA "%ROM%"'
    assert split_launch_command(_resolve_launch_command(gd)) == ["flatpak", "run", "io.mgba.mGBA", gd.rom_path]


@pytest.mark.skipif(not _node_ok(), reason="needs node >= 22.18")
@pytest.mark.parametrize("option, argv", [
    ({"execPath": "flatpak run net.pcsx2.PCSX2", "launchArgs": ["-batch", "-fullscreen"]},
     [*PCSX2, "-batch", "-fullscreen", "%ROM%"]),
    ({"execPath": "flatpak run org.libretro.RetroArch", "corePath": "/my cores/c.so"},
     [*RETROARCH, "-L", "/my cores/c.so", "%ROM%"]),
    ({"execPath": "/My Emu/emu"}, ["/My Emu/emu", "%ROM%"]),
])
def test_gui_command_splits_into_argv(option, argv):
    driver = (f"const m = await import({json.dumps(GUI_MODULE.as_uri())});"
              "process.stdout.write(m.buildLaunchCommand(JSON.parse(process.argv[1])));")
    cmd = subprocess.run(["node", "--no-warnings", "--input-type=module", "-e", driver, json.dumps(option)],
                         capture_output=True, text=True, check=True).stdout
    assert shlex.split(cmd) == argv  # correct as written, without split_launch_command's repair
    assert split_launch_command(cmd) == argv
