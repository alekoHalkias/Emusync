"""A second game on a shared memory card (#782).

Locks are per game, but a shared-memcard console keeps one card for all its games, so
two devices can each change their own copy of it. The second game is allowed, but its
card changes are not kept: the card is copied before the launch and put back after it,
and the session's version stays next to it as `.bak`. Otherwise the next launch would
upload the changed card after all.

The copy lives in `<data_dir>/held-cards/<console>/`; one left by a crash is put back at
the next launch (`restore_leftover_cards`)."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Optional

import click
import httpx

from cli.common import _get_device_name, _show_popup
from cli.run_conflicts import _notify
from server.sync_client import CardFormatMismatch, _swap_folder, content_hash


def other_game_on_card(client, cfg, console: str) -> Optional[dict]:
    """The game another device is playing on this console's shared card, if any."""
    try:
        return next((g for g in client.games_overview() if g["console"] == console
                     and g["locked"] and g["lock_device_id"] != cfg.device_id), None)
    except Exception:
        return None  # unknown: play normally, a changed card is reported after the game


def warn_second_game(client, other: dict) -> None:
    device = _get_device_name(client, other["lock_device_id"])
    msg = (f"{other['name']} is running on {device} and uses the same {other['console']} memory card.\n"
           "This is the second game on that card, so any save changes you make in this session "
           "will NOT be saved.")
    click.echo(f"⚠ {msg}", err=True)
    _show_popup(msg)


def pull_for_second_game(save_client, console: str, card: str) -> None:
    """Start from the server's card, unless this device has progress of its own to sync
    later. Never pushes: the other device is using the server's card."""
    try:
        local = content_hash(card) if Path(card).exists() else None
        if local:
            baseline = save_client.get_save_sync_baseline(console)
            if not baseline or local != baseline["hash"]:
                return
        meta = save_client.get_save_meta(console)
        if meta and meta["hash"] != local:
            save_client.pull_save(console, card)
    except (httpx.HTTPError, CardFormatMismatch) as exc:
        click.echo(f"Warning: couldn't get the newest memory card ({exc}).", err=True)


def _copy(src: Path, dest: Path) -> None:
    (shutil.copytree if src.is_dir() else shutil.copy2)(src, dest)


def _remove(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def hold_card(cfg, console: str, card: str) -> Path:
    """Copy the card aside. `owner.json` is written last, so a half-made copy is never used."""
    held = Path(cfg.data_dir) / "held-cards" / console
    _remove(held)
    held.mkdir(parents=True)
    if Path(card).exists():
        _copy(Path(card), held / "card")
    (held / "owner.json").write_text(json.dumps({"card": card, "pid": os.getpid()}))
    return held


def restore_card(held: Path) -> None:
    """Put the held card back; the session's version is kept as `<card>.bak`."""
    card, copy = Path(json.loads((held / "owner.json").read_text())["card"]), held / "card"
    had_card = copy.exists()
    if card.exists() and not (had_card and content_hash(card) == content_hash(copy)):
        bak = card.with_name(card.name + ".bak")
        if had_card:
            tmp = card.with_name(card.name + ".held")
            _remove(tmp)
            _copy(copy, tmp)
            _swap_folder(card, tmp)
        else:
            _remove(bak)
            os.replace(card, bak)
        msg = (f"The {held.name} memory card was put back as it was before this session, because "
               f"another device was using it. This session's card is kept at {bak}.")
        click.echo(msg, err=True)
        _notify("EmuSync: save changes not kept", msg)
    elif had_card and not card.exists():
        _copy(copy, card)
    _remove(held)


def _session_alive(pid: int) -> bool:
    """Whether *pid* is still an `emusync run`, not a reused number after a reboot."""
    try:
        return b"emusync" in Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return False  # ponytail: no /proc on Windows, so a live session there is not recognised


def restore_leftover_cards(cfg) -> None:
    """Finish what a crashed session left behind, before anything reads the card."""
    for held in (Path(cfg.data_dir) / "held-cards").glob("*"):
        try:
            owner = held / "owner.json"
            if not owner.exists():
                _remove(held)  # the copy was never finished, so that game never started
            elif not _session_alive(json.loads(owner.read_text())["pid"]):
                restore_card(held)
        except Exception as exc:
            click.echo(f"Warning: couldn't put back the {held.name} memory card ({exc}).", err=True)
