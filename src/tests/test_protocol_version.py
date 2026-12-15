"""Server/client protocol version check (#770).

Real SyncClients against a real server. Both run in this process, so a mismatch is
made by changing the version one side uses (`_core` = server, `sync_client` = client).
"""
from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import pytest
from click.testing import CliRunner

import cli.run  # noqa: F401  (loads the module; the name `cli.run` is the command group's)
import server.api._core as core
import server.config as cfg_module
import server.sync_client as sync_client
from cli import cli as cli_group
from server.protocol import PROTOCOL_VERSION
from server.sync_client import GameDeviceConfig, ProtocolMismatch, SyncClient

NEWER = PROTOCOL_VERSION + 1


def _client(server: dict) -> SyncClient:
    return SyncClient(server["host"], server["port"], "", "dev-a", "DeviceA")


@pytest.fixture
def game(live_server, tmp_path, monkeypatch):
    """A game whose server save is b"server copy", plus this device's config file."""
    save = tmp_path / "zelda.srm"
    save.write_bytes(b"server copy")
    client = _client(live_server)
    client.add_game("Zelda")
    client.push_save("zelda", str(save))
    cfg = cfg_module.Config(server_host=live_server["host"], server_port=live_server["port"],
                            device_id="dev-a", device_name="DeviceA", data_dir=str(tmp_path / "data"))
    monkeypatch.setattr(cfg_module, "CONFIG_PATH", tmp_path / "emusync.toml")
    cfg_module.save(cfg)
    return save


def _server_save(live_server, tmp_path) -> bytes:
    out = tmp_path / "check.srm"
    _client(live_server).pull_save("zelda", str(out))
    return out.read_bytes()


def test_matching_versions_sync(live_server, game, tmp_path):
    assert httpx.get(f"http://127.0.0.1:{live_server['port']}/health").json()["protocol"] == PROTOCOL_VERSION
    client = _client(live_server)
    assert client.health() is True
    game.write_bytes(b"new progress")
    client.push_save("zelda", str(game))
    assert _server_save(live_server, tmp_path) == b"new progress"


@pytest.mark.parametrize("newer, side", [(core, "this device"), (sync_client, "the server")])
def test_mismatch_blocks_push_and_pull(live_server, game, tmp_path, newer, side):
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(newer, "PROTOCOL_VERSION", NEWER)
        client = _client(live_server)
        game.write_bytes(b"must stay local")
        for call in (lambda: client.push_save("zelda", str(game)),
                     lambda: client.pull_save("zelda", str(game)),
                     client.health):
            with pytest.raises(ProtocolMismatch, match=f"Update EmuSync on {side}"):
                call()
        assert game.read_bytes() == b"must stay local"
    # The same client works again once the versions match (long-running daemon).
    assert client.health() is True
    assert _server_save(live_server, tmp_path) == b"server copy"


def test_server_rejects_client_that_checked_before_the_update(live_server, game, tmp_path):
    client = _client(live_server)
    assert client.health() is True
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(core, "PROTOCOL_VERSION", NEWER)
        game.write_bytes(b"must stay local")
        with pytest.raises(ProtocolMismatch, match="Update EmuSync on this device"):
            client.push_save("zelda", str(game))
    assert _server_save(live_server, tmp_path) == b"server copy"


def test_client_without_version_counts_as_version_1(live_server, monkeypatch):
    url = f"http://127.0.0.1:{live_server['port']}/games"
    headers = {"X-Device-ID": "old-client"}
    monkeypatch.setattr(core, "PROTOCOL_VERSION", 1)
    assert httpx.get(url, headers=headers).status_code == 200
    monkeypatch.setattr(core, "PROTOCOL_VERSION", 2)
    assert httpx.get(url, headers=headers).status_code == 426


@pytest.fixture
def old_server():
    """A server from before #770: no version in /health, and it ignores ours."""
    requests: list[str] = []

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(f"{self.command} {self.path}")
            body = json.dumps({"status": "ok"} if self.path == "/health" else []).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_POST = do_GET

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield {"host": "127.0.0.1", "port": server.server_port, "requests": requests}
    server.shutdown()
    server.server_close()


def test_server_without_version_counts_as_version_1(old_server, tmp_path, monkeypatch):
    monkeypatch.setattr(sync_client, "PROTOCOL_VERSION", 1)
    client = _client(old_server)
    assert client.health() is True
    assert client.list_games() == []

    monkeypatch.setattr(sync_client, "PROTOCOL_VERSION", 2)
    old_server["requests"].clear()
    save = tmp_path / "s.srm"
    save.write_bytes(b"x")
    with pytest.raises(ProtocolMismatch, match="Update EmuSync on the server"):
        _client(old_server).push_save("zelda", str(save))
    assert old_server["requests"] == ["GET /health"]  # the save was never sent


def test_network_failure_is_not_a_mismatch():
    with HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler) as s:
        port = s.server_port  # free again once closed
    client = _client({"host": "127.0.0.1", "port": port})
    assert client.health() is False
    with pytest.raises(httpx.ConnectError):
        client.list_games()


def test_cli_command_reports_which_side_to_update(live_server, game, monkeypatch):
    monkeypatch.setattr(core, "PROTOCOL_VERSION", NEWER)
    for args in (["game", "list"], ["game", "push-save", "zelda", str(game)], ["console", "list"]):
        result = CliRunner().invoke(cli_group, args)
        assert result.exit_code == 1, args
        assert "Update EmuSync on this device" in result.output, args


def test_run_launches_offline_without_sync_on_mismatch(live_server, game, tmp_path, monkeypatch):
    run_mod = sys.modules["cli.run"]
    notified: list[str] = []
    monkeypatch.setattr(run_mod, "_notify", lambda title, msg: notified.append(msg))
    rom = tmp_path / "zelda.gba"
    rom.write_bytes(b"rom")
    played = tmp_path / "played.py"
    played.write_text(f"open({str(game)!r}, 'ab').write(b' + offline progress')")
    gd = GameDeviceConfig(rom_path=str(rom), save_path=str(game), launch_command=f"{sys.executable} {played}")
    _client(live_server).set_game_device("zelda", gd)
    cfg = cfg_module.load()
    run_mod._cache_game_device(cfg, "zelda", gd)  # as an earlier online launch did

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(core, "PROTOCOL_VERSION", NEWER)
        game.write_bytes(b"local before launch")
        result = CliRunner().invoke(cli_group, ["run", "zelda", "--no-detach"])

    assert result.exit_code == 0, result.output
    assert "Update EmuSync on this device" in result.output and notified
    assert game.read_bytes() == b"local before launch + offline progress"  # launched, nothing pulled
    assert (tmp_path / "data" / "offline_plays.json").exists()
    assert _server_save(live_server, tmp_path) == b"server copy"  # nothing pushed
