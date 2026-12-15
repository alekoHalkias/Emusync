"""Shared save groups (#756): linked games resolve to one save/state timeline,
lock and conflict record on the server; each keeps its own local save path."""
from __future__ import annotations

import hashlib
import sqlite3

import pytest
from click.testing import CliRunner

from server.api._core import _get_store
from tests.conftest import AUTH, _device_auth, tree
from tests.test_manual_transfer_cli import _device_client, _write_cfg

DEV2 = _device_auth("device-two", "second-pc")


def _h(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


async def _game(client, name: str, console: str = "gba") -> str:
    r = await client.post("/games", json={"name": name, "console": console}, headers=AUTH)
    assert r.status_code == 200, r.text
    return r.json()["slug"]


async def _push(client, slug: str, data: bytes, kind: str = "save", headers=AUTH) -> None:
    r = await client.post(f"/games/{slug}/{kind}", content=tree(data), headers=headers)
    assert r.status_code == 200, r.text


async def _link(client, slug: str, target: str, keep: str = "self"):
    return await client.put(f"/games/{slug}/save-link", json={"target": target, "keep": keep}, headers=AUTH)


async def _pair(client, a_save: bytes | None = None, b_save: bytes | None = None, keep: str = "self"):
    a, b = await _game(client, "Emerald"), await _game(client, "Emerald Translated")
    if a_save:
        await _push(client, a, a_save)
    if b_save:
        await _push(client, b, b_save)
    r = await _link(client, b, a, keep)
    assert r.status_code == 200, r.text
    return a, b


async def _current(client, slug: str, kind: str = "save") -> str:
    return (await client.get(f"/games/{slug}/{kind}/meta", headers=AUTH)).json()["hash"]


async def _history(client, slug: str) -> list[str]:
    return [g["hash"] for g in (await client.get(f"/games/{slug}/save/history", headers=AUTH)).json()]


@pytest.mark.asyncio
async def test_link_sets_owner_on_every_payload(client):
    a, b = await _pair(client)
    assert (await client.get(f"/games/{b}", headers=AUTH)).json()["save_owner"] == a
    assert {g["slug"]: g["save_owner"] for g in (await client.get("/games", headers=AUTH)).json()} == {a: "", b: a}
    ov = {g["slug"]: g for g in (await client.get("/games/overview", headers=DEV2)).json()}
    assert ov[b]["save_owner"] == a and ov[a]["save_owner"] == ""


@pytest.mark.asyncio
async def test_push_via_one_pull_via_other(client):
    a, b = await _pair(client)
    await _push(client, a, b"progress", headers=DEV2)
    r = await client.get(f"/games/{b}/save", headers=AUTH)
    assert r.status_code == 200 and r.headers["X-Save-Hash"] == _h(b"progress")
    assert r.content == tree(b"progress")
    base = await client.get(f"/games/{b}/save/sync-baseline", headers=AUTH)
    assert base.json()["hash"] == _h(b"progress")
    chk = await client.get(f"/games/{b}/conflicts/check", params={"local_hash": _h(b"progress")}, headers=AUTH)
    assert chk.json() == {"diverged": False}


@pytest.mark.asyncio
async def test_state_round_trip(client):
    a, b = await _pair(client)
    await _push(client, b, b"state", kind="state")
    assert await _current(client, a, "state") == _h(b"state")


@pytest.mark.asyncio
async def test_history_and_restore_through_member(client):
    a, b = await _pair(client, a_save=b"one")
    await _push(client, a, b"two")
    assert await _history(client, b) == await _history(client, a)
    old = (await client.get(f"/games/{b}/save/history", headers=AUTH)).json()[-1]["id"]
    r = await client.post(f"/games/{b}/save/restore", json={"version_id": old}, headers=AUTH)
    assert r.status_code == 200
    assert await _current(client, a) == _h(b"one")


@pytest.mark.asyncio
async def test_lock_covers_group(client):
    a, b = await _pair(client)
    assert (await client.post(f"/games/{a}/lock", headers=AUTH)).status_code == 200
    assert (await client.post(f"/games/{b}/lock", headers=DEV2)).status_code == 409
    lock = (await client.get(f"/games/{b}/lock", headers=DEV2)).json()
    assert lock["locked"] and lock["device_id"] == AUTH["X-Device-ID"]
    ov = {g["slug"]: g for g in (await client.get("/games/overview", headers=DEV2)).json()}
    assert ov[b]["locked"]
    await client.delete(f"/games/{b}/lock", headers=AUTH)  # release through the member
    assert not (await client.get(f"/games/{a}/lock", headers=AUTH)).json()["locked"]


@pytest.mark.asyncio
@pytest.mark.parametrize("keep,winner,loser", [("self", b"mine", b"theirs"), ("target", b"theirs", b"mine")])
async def test_keep_choice_when_both_have_saves(client, keep, winner, loser):
    a, b = await _pair(client, a_save=b"theirs", b_save=b"mine", keep=keep)
    assert await _current(client, b) == _h(winner)
    assert _h(loser) in await _history(client, a)


@pytest.mark.asyncio
async def test_one_sided_saves(client):
    a, b = await _pair(client, a_save=b"only-target")
    assert await _history(client, a) == [_h(b"only-target")]
    c, d = await _game(client, "Ruby"), await _game(client, "Ruby Hack")
    await _push(client, d, b"only-self")
    assert (await _link(client, d, c)).status_code == 200
    assert await _current(client, c) == _h(b"only-self")


@pytest.mark.asyncio
async def test_unlink_member(client):
    a, b = await _pair(client, a_save=b"shared")
    r = await client.delete(f"/games/{b}/save-link", headers=AUTH)
    assert r.status_code == 200 and r.json()["save_owner"] == ""
    assert await _current(client, b) == _h(b"shared")
    await _push(client, b, b"diverged")
    assert await _current(client, a) == _h(b"shared")


@pytest.mark.asyncio
async def test_unlink_root_promotes_member(client):
    a, b = await _pair(client, a_save=b"shared")
    c = await _game(client, "Emerald Rev1")
    assert (await _link(client, c, b)).status_code == 200  # targeting a member joins its root
    assert _get_store().save_owner(c) == a
    assert (await client.delete(f"/games/{a}/save-link", headers=AUTH)).status_code == 200
    store = _get_store()
    # first member by name ("Emerald Rev1") becomes the root; the other follows it
    assert store.save_owner(c) == c and store.save_owner(b) == c
    assert await _current(client, b) == _h(b"shared") == await _current(client, c)
    assert await _current(client, a) == _h(b"shared")


@pytest.mark.asyncio
async def test_deleting_root_keeps_member_save(client):
    a, b = await _pair(client, a_save=b"shared")
    assert (await client.delete(f"/games/{a}", headers=AUTH)).status_code == 200
    assert await _current(client, b) == _h(b"shared")


@pytest.mark.asyncio
async def test_link_errors(client):
    a, b = await _game(client, "Emerald"), await _game(client, "Emerald Translated")
    snes = await _game(client, "Mario", console="snes")
    _get_store()._conn.execute(
        "INSERT INTO console_defs (key, label, abbr, shared_memcard) VALUES ('ps2', 'PlayStation 2', 'PS2', 1)")
    _get_store()._conn.commit()
    p1, p2 = await _game(client, "GT3", console="PS2"), await _game(client, "GT4", console="ps2")
    assert (await _link(client, b, snes)).status_code == 400
    assert (await _link(client, p1, p2)).status_code == 400
    assert (await _link(client, a, a)).status_code == 400
    assert (await _link(client, b, a, keep="both")).status_code == 400
    assert (await _link(client, b, "nope")).status_code == 404
    assert (await client.put("/games/nope/save-link", json={"target": a}, headers=AUTH)).status_code == 404
    assert (await client.delete(f"/games/{a}/save-link", headers=AUTH)).status_code == 400
    assert (await client.delete("/games/nope/save-link", headers=AUTH)).status_code == 404
    assert (await _link(client, b, a)).status_code == 200
    c = await _game(client, "Emerald Rev1")
    assert (await _link(client, b, c)).status_code == 400  # already linked
    assert (await _link(client, a, c)).status_code == 400  # a root with members


def test_cli_pull_writes_members_own_path(monkeypatch, tmp_path, live_server):
    dev_a = _device_client(live_server, "dev-a", "DeviceA")
    a = dev_a.add_game("Emerald", console="gba")["slug"]
    b = dev_a.add_game("Emerald Translated", console="gba")["slug"]
    dev_a._client.put(dev_a._url(f"/games/{b}/save-link"), json={"target": a}).raise_for_status()
    src = tmp_path / "emerald.srm"
    src.write_bytes(b"real progress")
    dev_a.push_save(a, str(src))

    from cli.game import game_pull_save
    _write_cfg(monkeypatch, tmp_path, live_server, "dev-b", "DeviceB")
    dest = tmp_path / "b" / "emerald-translated.srm"
    dest.parent.mkdir()
    result = CliRunner().invoke(game_pull_save, [b, str(dest)])
    assert result.exit_code == 0, result.output
    assert dest.read_bytes() == b"real progress"


def test_v40_migration_adds_save_owner(tmp_path):
    from server.store import schema

    conn = sqlite3.connect(str(tmp_path / "old.db"))
    conn.row_factory = sqlite3.Row
    conn.execute("""CREATE TABLE games (
        slug TEXT PRIMARY KEY, name TEXT NOT NULL, console TEXT DEFAULT '',
        sgdb_game_id INTEGER, switch_title_id TEXT NOT NULL DEFAULT '',
        favorite INTEGER NOT NULL DEFAULT 0)""")
    conn.execute("INSERT INTO games (slug, name) VALUES ('zelda', 'Zelda')")
    conn.commit()
    schema._migrate(conn, from_version=39)
    assert conn.execute("SELECT save_owner FROM games").fetchone()["save_owner"] == ""
    assert conn.execute("PRAGMA user_version").fetchone()[0] == schema._SCHEMA_VERSION


@pytest.mark.asyncio
async def test_console_change_leaves_group(client):
    a, b = await _pair(client, a_save=b"shared")
    r = await client.put(f"/games/{b}", json={"name": "Emerald Translated", "console": "snes"}, headers=AUTH)
    assert r.status_code == 200 and r.json()["save_owner"] == ""
    assert await _current(client, b) == _h(b"shared")
    r = await client.put(f"/games/{a}", json={"name": "Emerald", "console": "gba"}, headers=AUTH)
    assert r.status_code == 200  # same console, not in a group: plain update


@pytest.mark.parametrize("kind", ["save", "state"])
def test_each_linked_game_keeps_its_own_baseline(live_server, tmp_path, kind):
    """Linked games have separate local files, so progress in one must not make the
    other's old copy look like a local change (#762)."""
    from types import SimpleNamespace

    from cli.run import _reconcile_save, _reconcile_state
    from server.sync_client import SyncClient

    c = SyncClient(live_server["host"], live_server["port"], "", "dev-a", "A")
    push = getattr(c, f"push_{kind}")
    slugs, files = [], []
    for name in ("one", "two"):
        slugs.append(c.add_game(name, "GBA")["slug"])
        files.append(tmp_path / name)
        files[-1].mkdir()
        (files[-1] / "slot").write_bytes(b"old " + name.encode())
        push(slugs[-1], str(files[-1]))
    c._client.put(c._url("/games/two/save-link"), json={"target": "one", "keep": "target"}).raise_for_status()
    cfg = SimpleNamespace(data_dir=str(tmp_path), device_id="dev-a")
    launch = _reconcile_save if kind == "save" else _reconcile_state

    launch(c, cfg, "two", str(files[1]))  # the save chosen when linking wins
    assert (files[1] / "slot").read_bytes() == b"old one"
    (files[0] / "slot").write_bytes(b"progress")
    push("one", str(files[0]))
    launch(c, cfg, "two", str(files[1]))  # and "two" then picks up progress made in "one"
    assert (files[1] / "slot").read_bytes() == b"progress"
