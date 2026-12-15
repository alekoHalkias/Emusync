"""Game CRUD, the batched overview, per-game device config, and game lists."""
from __future__ import annotations

import re

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..store import GameDevice, upsert_console_for_game
from ._core import _auth, _get_store, _print_activity, _device_names

router = APIRouter()


class GameRequest(BaseModel):
    name: str
    console: str = ""
    # A manually-picked SteamGridDB game match (issue #325), shared across
    # devices. Omitted/None on a plain rename leaves the existing value alone —
    # see update_game below.
    sgdb_game_id: Optional[int] = None
    # The Switch NAND save folder's title ID (issue #443), derived from the
    # ROM's bracketed filename tag at import time. Empty leaves the existing
    # value alone on update, same as sgdb_game_id.
    switch_title_id: str = ""
    # The importing device's ROM (#731): when both are set and an existing game
    # on the same console has a ROM with this basename and size, POST /games
    # returns that game instead of creating a duplicate under another name.
    rom_filename: str = ""
    rom_size: int = 0


class GameDeviceRequest(BaseModel):
    rom_path: str = ""
    save_path: str = ""
    launch_command: str = ""
    state_path: str = ""
    rom_folder_path: str = ""
    # Network-ROM source fields (issue #255).
    rom_source: str = "local"
    rom_rel_path: str = ""
    local_rom_path: str = ""
    rom_sha256: str = ""
    # ROM file size on this device (#731). None keeps the stored value, so a
    # client that predates the field cannot zero it on its whole-row PUT.
    rom_size: Optional[int] = None
    # Transient: populate the console row's per-console network/local folders.
    device_network_folder: str = ""
    device_local_folder: str = ""


def _game_dict(g) -> dict:
    return {
        "slug": g.slug, "name": g.name, "console": g.console,
        "sgdb_game_id": g.sgdb_game_id, "switch_title_id": g.switch_title_id,
        "favorite": bool(g.favorite), "save_owner": g.save_owner,
    }


@router.get("/games")
def list_games(device_id: str = Depends(_auth)) -> list[dict]:
    return [_game_dict(g) for g in _get_store().list_games()]


@router.post("/games")
def add_game(req: GameRequest, device_id: str = Depends(_auth)) -> dict:
    store = _get_store()
    existing = store.find_game_by_rom(req.console, req.rom_filename, req.rom_size) if req.console else None
    if existing:
        return {**_game_dict(store.get_game(existing)), "matched": True}
    slug = re.sub(r"[^a-z0-9]+", "-", req.name.lower()).strip("-")
    game = store.add_game(slug, req.name, req.console, req.switch_title_id)
    return {**_game_dict(game), "matched": False}


@router.get("/games/overview")
def games_overview(device_id: str = Depends(_auth)) -> list[dict]:
    """Per-device snapshot of every game (lock + last save + this device's config)
    in one response, so the GUI doesn't fan out 3 requests per game on a timer.

    Registered before /games/{slug} so "overview" isn't matched as a slug."""
    return _get_store().games_overview(device_id)


@router.get("/games/network-link-candidates")
def network_link_candidates(device_id: str = Depends(_auth)) -> list[dict]:
    """Network-drive games the caller can link from its own mount of the same
    share (issue #729). Registered before /games/{slug}."""
    return _get_store().network_link_candidates(device_id)


@router.get("/games/{slug}")
def get_game(slug: str, device_id: str = Depends(_auth)) -> dict:
    game = _get_store().get_game(slug)
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    return _game_dict(game)


@router.put("/games/{slug}")
def update_game(slug: str, req: GameRequest, device_id: str = Depends(_auth)) -> dict:
    store = _get_store()
    game = store.get_game(slug)
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    store.update_game_name(slug, req.name)
    if req.console and req.console.casefold() != (game.console or "").casefold():
        # A save group never spans consoles (#756): leave it before moving.
        try:
            store.unlink_save(slug)
        except ValueError:
            pass  # not in a group
        store.update_game_console(slug, req.console)
    if req.sgdb_game_id:
        store.update_game_sgdb_id(slug, req.sgdb_game_id)
    if req.switch_title_id:
        store.update_game_switch_title_id(slug, req.switch_title_id)
    game = store.get_game(slug)
    return _game_dict(game)


class FavoriteRequest(BaseModel):
    favorite: bool = False


@router.put("/games/{slug}/favorite")
def set_favorite(slug: str, req: FavoriteRequest, device_id: str = Depends(_auth)) -> dict:
    """Star or unstar a game for every device (#755). Separate from
    PUT /games/{slug}, which requires `name` and always renames."""
    store = _get_store()
    if not store.get_game(slug):
        raise HTTPException(status_code=404, detail="Game not found")
    store.set_game_favorite(slug, req.favorite)
    return _game_dict(store.get_game(slug))


class SaveLinkRequest(BaseModel):
    target: str = ""
    keep: str = "self"  # which current save survives when both have one: "self" / "target"


@router.put("/games/{slug}/save-link")
def link_save(slug: str, req: SaveLinkRequest, device_id: str = Depends(_auth)) -> dict:
    """Share *slug*'s save/state timeline with *target*'s group (#756)."""
    store = _get_store()
    try:
        store.link_save(slug, req.target, req.keep)
    except LookupError:
        raise HTTPException(status_code=404, detail="Game not found")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    _print_activity(f"{slug} now shares its save with {req.target}")
    return _game_dict(store.get_game(slug))


@router.delete("/games/{slug}/save-link")
def unlink_save(slug: str, device_id: str = Depends(_auth)) -> dict:
    """Give *slug* its own save timeline again, starting from the shared one (#756)."""
    store = _get_store()
    try:
        store.unlink_save(slug)
    except LookupError:
        raise HTTPException(status_code=404, detail="Game not found")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    _print_activity(f"{slug} no longer shares its save")
    return _game_dict(store.get_game(slug))


@router.delete("/games/{slug}")
def delete_game(slug: str, device_id: str = Depends(_auth)) -> dict:
    if not _get_store().get_game(slug):
        raise HTTPException(status_code=404, detail="Game not found")
    _get_store().remove_game(slug)
    return {"ok": True}


# ── game_devices ──────────────────────────────────────────────────────────────

@router.get("/games/{slug}/device")
def get_game_device(slug: str, device_id: str = Depends(_auth)) -> dict:
    gd = _get_store().get_game_device(slug, device_id)
    if not gd:
        raise HTTPException(status_code=404, detail="No device config for this game")
    return {"rom_path": gd.rom_path, "save_path": gd.save_path, "launch_command": gd.launch_command,
            "state_path": gd.state_path, "rom_folder_path": gd.rom_folder_path,
            "rom_source": gd.rom_source, "rom_rel_path": gd.rom_rel_path,
            "local_rom_path": gd.local_rom_path, "rom_sha256": gd.rom_sha256,
            "rom_size": gd.rom_size}


@router.delete("/games/{slug}/device")
def remove_game_device(slug: str, device_id: str = Depends(_auth)) -> dict:
    """Unlink a game from the calling device only (issue #343) — the game
    itself, its saves/states, and every other device's config are untouched.
    Idempotent: a device with no config for this game just gets {"ok": True}."""
    if not _get_store().get_game(slug):
        raise HTTPException(status_code=404, detail="Game not found")
    _get_store().remove_game_device(slug, device_id)
    return {"ok": True}


@router.get("/games/{slug}/network-source")
def get_game_network_source(slug: str, device_id: str = Depends(_auth)) -> dict:
    """A network-drive config for this game on any device (issue #270).

    Lets a device that doesn't have the game configured locally reach the same
    shared drive: it joins the returned ``rom_rel_path`` to its own mount root.
    404 when no device has the game on a network share.
    """
    if not _get_store().get_game(slug):
        raise HTTPException(status_code=404, detail="Game not found")
    src = _get_store().get_network_source_for_game(slug)
    if not src:
        raise HTTPException(status_code=404, detail="No network-sourced config for this game")
    return src


@router.get("/games/{slug}/devices")
def list_game_devices(slug: str, device_id: str = Depends(_auth)) -> list[dict]:
    if not _get_store().get_game(slug):
        raise HTTPException(status_code=404, detail="Game not found")
    return _get_store().list_devices_for_game(slug)


@router.put("/games/{slug}/device")
def set_game_device(slug: str, req: GameDeviceRequest, device_id: str = Depends(_auth)) -> dict:
    store = _get_store()
    game = store.get_game(slug)
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    rom_size = req.rom_size
    if rom_size is None:
        prev = store.get_game_device(slug, device_id)
        rom_size = prev.rom_size if prev else 0
    store.set_game_device(
        GameDevice(
            game_slug=slug,
            device_id=device_id,
            rom_path=req.rom_path,
            save_path=req.save_path,
            launch_command=req.launch_command,
            state_path=req.state_path,
            rom_folder_path=req.rom_folder_path,
            rom_source=req.rom_source or "local",
            rom_rel_path=req.rom_rel_path,
            local_rom_path=req.local_rom_path,
            rom_sha256=req.rom_sha256,
            rom_size=rom_size,
        )
    )

    # Auto-configure console if game has console and paths. PC games (#759) live
    # in their own install folders, so they never get a console row.
    if game.console and game.console.lower() != "pc" and (req.rom_path or req.save_path):
        upsert_console_for_game(
            store, device_id, game.console,
            req.rom_path, req.save_path, req.rom_folder_path,
            network_folder=req.device_network_folder,
            local_folder=req.device_local_folder,
        )

    if req.rom_path:
        store.log_event("game_added", slug, device_id, rom_path=req.rom_path)
        device_name = _device_names.get(device_id, device_id)
        _print_activity(f"new {game.console} game added: {game.name} to {device_name} at the local path {req.rom_path}")
    return {"ok": True}


# ── game-devices (current device) ────────────────────────────────────────────

@router.get("/game-devices")
def list_my_game_devices(device_id: str = Depends(_auth)) -> list[dict]:
    """Return all games configured for the calling device."""
    return _get_store().list_game_devices_for_device(device_id)
