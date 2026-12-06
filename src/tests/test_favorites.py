"""Shared per-game favorite flag (#755)."""
from __future__ import annotations

import sqlite3

import pytest

from server.store import Store
from tests.conftest import AUTH, _device_auth


async def _fav_everywhere(client, slug: str, headers=AUTH) -> list[bool]:
    listed = next(g for g in (await client.get("/games", headers=headers)).json() if g["slug"] == slug)
    single = (await client.get(f"/games/{slug}", headers=headers)).json()
    over = [g for g in (await client.get("/games/overview", headers=headers)).json() if g["slug"] == slug]
    assert len(over) == 1  # overview joins never duplicate the row
    return [listed["favorite"], single["favorite"], over[0]["favorite"]]


@pytest.mark.asyncio
async def test_new_game_not_favorite(client):
    await client.post("/games", json={"name": "Metroid"}, headers=AUTH)
    assert await _fav_everywhere(client, "metroid") == [False, False, False]


@pytest.mark.asyncio
async def test_toggle_round_trip(client):
    await client.post("/games", json={"name": "Metroid"}, headers=AUTH)
    r = await client.put("/games/metroid/favorite", json={"favorite": True}, headers=AUTH)
    assert r.status_code == 200 and r.json()["favorite"] is True
    assert await _fav_everywhere(client, "metroid") == [True, True, True]

    r = await client.put("/games/metroid/favorite", json={"favorite": False}, headers=AUTH)
    assert r.json()["favorite"] is False
    assert await _fav_everywhere(client, "metroid") == [False, False, False]


@pytest.mark.asyncio
async def test_missing_field_means_not_favorite(client):
    await client.post("/games", json={"name": "Metroid"}, headers=AUTH)
    await client.put("/games/metroid/favorite", json={"favorite": True}, headers=AUTH)
    r = await client.put("/games/metroid/favorite", json={}, headers=AUTH)
    assert r.status_code == 200 and r.json()["favorite"] is False


@pytest.mark.asyncio
async def test_unknown_slug_404(client):
    r = await client.put("/games/nope/favorite", json={"favorite": True}, headers=AUTH)
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_shared_across_devices(client):
    await client.post("/games", json={"name": "Metroid"}, headers=AUTH)
    await client.put("/games/metroid/favorite", json={"favorite": True}, headers=AUTH)
    deck = _device_auth("dev-deck", "Deck")
    assert await _fav_everywhere(client, "metroid", deck) == [True, True, True]


@pytest.mark.asyncio
async def test_rename_keeps_favorite(client):
    await client.post("/games", json={"name": "Metroid"}, headers=AUTH)
    await client.put("/games/metroid/favorite", json={"favorite": True}, headers=AUTH)
    await client.put("/games/metroid", json={"name": "Super Metroid"}, headers=AUTH)
    assert (await client.get("/games/metroid", headers=AUTH)).json()["favorite"] is True


@pytest.mark.asyncio
async def test_delete_resets_favorite(client):
    await client.post("/games", json={"name": "Metroid"}, headers=AUTH)
    await client.put("/games/metroid/favorite", json={"favorite": True}, headers=AUTH)
    await client.delete("/games/metroid", headers=AUTH)
    await client.post("/games", json={"name": "Metroid"}, headers=AUTH)
    assert await _fav_everywhere(client, "metroid") == [False, False, False]


def test_store_round_trip(tmp_path):
    store = Store(str(tmp_path))
    store.add_game("zelda", "Zelda")
    store.set_game_favorite("zelda", True)
    assert store.get_game("zelda").favorite is True
    assert [g.favorite for g in store.list_games()] == [True]
    store.set_game_favorite("zelda", False)
    assert store.get_game("zelda").favorite is False


def test_v39_migration_adds_favorite(tmp_path):
    from server.store import schema

    conn = sqlite3.connect(str(tmp_path / "old.db"))
    conn.row_factory = sqlite3.Row
    conn.execute("""CREATE TABLE games (
        slug TEXT PRIMARY KEY, name TEXT NOT NULL, console TEXT DEFAULT '',
        sgdb_game_id INTEGER, switch_title_id TEXT NOT NULL DEFAULT '')""")
    conn.execute("INSERT INTO games (slug, name) VALUES ('zelda', 'Zelda')")
    conn.execute("PRAGMA user_version = 38")
    conn.commit()
    schema._migrate(conn, from_version=38)
    assert conn.execute("SELECT favorite FROM games").fetchone()["favorite"] == 0
    assert conn.execute("PRAGMA user_version").fetchone()[0] == schema._SCHEMA_VERSION
