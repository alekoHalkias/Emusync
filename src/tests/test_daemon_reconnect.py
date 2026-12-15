"""The sync daemon picks up ROM transfers and pull requests queued while its event
stream was down (#767). Real server and SQLite; only the stream's timing is scripted."""
from __future__ import annotations

import threading
import time

import httpx
import pytest

import server.sync_client as sync_client
from cli import transfer
from server.api import _core
from server.sync_client import GameDeviceConfig, SyncClient
from tests.test_manual_transfer_cli import _device_client
from tests.test_network_upload_requests import _cfg, _owner, _request


class _Client(SyncClient):
    """A real client that runs hooks around opening its event stream."""

    def __init__(self, server, device_id, before_open=None, on_connected=None):
        super().__init__(server["host"], server["port"], "", device_id, device_id)
        self.before_open, self.on_connected = before_open, on_connected
        self.opens, self.downloads = 0, []

    def stream_events(self):
        self.opens += 1
        if self.before_open and self.before_open(self.opens) == "closed":
            return
        for event in super().stream_events():
            if event["type"] == "connected" and self.on_connected:
                self.on_connected()
            yield event

    def download_transfer(self, transfer_id, *args, **kwargs):
        self.downloads.append(transfer_id)
        return super().download_transfer(transfer_id, *args, **kwargs)


def _wait(cond):
    deadline = time.time() + 10
    while not cond():
        assert time.time() < deadline, "timed out"
        time.sleep(0.02)


@pytest.fixture
def daemon(monkeypatch, live_server):
    """Start the daemon loop for a client; stops it when the test ends."""
    monkeypatch.setattr(transfer, "_RECONNECT_SECONDS", 0.05, raising=False)
    stop, running = threading.Event(), []

    def _start(client):
        log: list[str] = []
        t = threading.Thread(target=transfer._run_transfer_daemon, args=(client, "B", log.append),
                             kwargs={"shutdown_event": stop}, daemon=True)
        t.start()
        running.append((client, t))
        return log

    yield _start
    stop.set()
    for client, t in running:
        # A newer stream for the same device closes the daemon's one, which then sees `stop`.
        with client._client.stream("GET", client._url("/events/stream"), timeout=5):
            t.join(timeout=5)
        assert not t.is_alive()


@pytest.fixture
def send(live_server, tmp_path):
    """send(name): device A queues a GBA ROM for dev-b. Returns the transfer ID."""
    roms = tmp_path / "roms"
    roms.mkdir()
    a, b = _device_client(live_server, "dev-a", "A"), _device_client(live_server, "dev-b", "B")
    b.add_game("Seed", "GBA")
    b.set_game_device("seed", GameDeviceConfig(rom_path=str(roms / "seed.gba"), device_local_folder=str(roms)))

    def _send(name):
        a.add_game(name, "GBA")
        src = tmp_path / f"{name}.gba"
        src.write_bytes(name.encode())
        return a.create_rom_transfer(name, "dev-b", str(roms / src.name), str(src))["transfer_id"]

    return _send


def _status(transfer_id):
    return _core._get_store().get_rom_transfer(transfer_id).status


@pytest.mark.parametrize("end", ["lost", "closed"])
def test_transfer_queued_while_disconnected_is_received(live_server, daemon, send, end):
    sent = []

    def _first_stream_fails(opens):
        if opens == 1:
            sent.append(send("one"))  # no stream is open, so no event is sent
            if end == "lost":
                raise httpx.ReadError("connection lost")
            return "closed"

    client = _Client(live_server, "dev-b", before_open=_first_stream_fails)
    daemon(client)
    _wait(lambda: sent and _status(sent[0]) == "completed")
    _wait(lambda: client.opens == 2)
    assert client.downloads == sent


def test_transfer_queued_between_fetch_and_stream_open_is_received(live_server, daemon, send):
    sent = []
    client = _Client(live_server, "dev-b", before_open=lambda _n: sent.append(send("one")))
    daemon(client)
    _wait(lambda: sent and _status(sent[0]) == "completed")
    assert client.opens == 1 and client.downloads == sent


def test_transfer_both_listed_and_announced_is_handled_once(live_server, daemon, send):
    # Queued with the stream open but before the fetch: the list and an event both have it.
    sent = []
    client = _Client(live_server, "dev-b", on_connected=lambda: sent.append(send("one")))
    daemon(client)
    _wait(lambda: sent and _status(sent[0]) == "completed")
    sent.append(send("two"))  # arrives after the event for "one"
    _wait(lambda: _status(sent[1]) == "completed")
    assert client.downloads == sent
    assert _status(sent[0]) == "completed"


def test_pull_request_queued_while_disconnected_is_fulfilled(live_server, daemon, tmp_path):
    rom = tmp_path / "g.gba"
    rom.write_bytes(b"ROM")
    a = _device_client(live_server, "dev-a", "A")
    a.add_game("g", "GBA")
    b = _device_client(live_server, "dev-b", "B")
    b.set_game_device("g", GameDeviceConfig(rom_path=str(rom)))

    def _lose_first(opens):
        if opens == 1:
            a.create_pull_request("g", "dev-b", "/roms/g.gba")
            raise httpx.ReadError("connection lost")

    daemon(_Client(live_server, "dev-b", before_open=_lose_first))
    _wait(a.list_pending_transfers)
    _wait(lambda: not b.list_pending_pull_requests())
    assert len(a.list_pending_transfers()) == 1


def test_upload_waiting_for_approval_is_not_repeated_on_reconnect(monkeypatch, live_server, daemon, tmp_path):
    owner, _, _ = _owner(live_server, tmp_path)
    _cfg(monkeypatch, tmp_path, live_server, 0)  # every ROM needs approval
    _request(live_server)

    def _lose_three(opens):
        if opens <= 3:
            raise httpx.ReadError("connection lost")

    client = _Client(live_server, "dev-a", before_open=_lose_three)
    connected = threading.Event()
    client.on_connected = connected.set
    log = daemon(client)
    assert connected.wait(10)
    assert sum("waiting for approval" in m for m in log) == 1
    assert sum("queued pull request" in m for m in log) == 1
    assert len(owner.list_pending_pull_requests()) == 1  # still there for the GUI


def test_silent_connection_is_noticed_and_reconnected(live_server, daemon, send, monkeypatch):
    # The server's next keepalive is 30 s away, so the open stream is silent like a dead one.
    monkeypatch.setattr(sync_client, "_STREAM_TIMEOUT", httpx.Timeout(5.0, read=0.3))
    client = _Client(live_server, "dev-b")
    log = daemon(client)
    _wait(lambda: client.opens >= 2)
    assert any("Connection lost" in line for line in log)
    transfer_id = send("late")
    _wait(lambda: _status(transfer_id) == "completed")


def test_stream_timeout_allows_missed_keepalives():
    assert sync_client._STREAM_TIMEOUT.read >= 60  # the server sends one every 30 s
