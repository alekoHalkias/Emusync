"""`run` command — pull save → launch emulator → push save. Used as a Steam/launch wrapper.

Also owns the SIGTERM handler that kills the emulator child before exiting; the
handler is registered at import time so it is active for the running process.

Split (issue #368) into: cli.run_reconcile (save/state reconcile + written-path
detection), cli.run_ps2 (PS2/PCSX2 shared-memcard/state adapter),
cli.run_conflicts (save-safety checks + conflict logging/notification),
cli.run_offline (offline fallback + game-device cache). Everything moved is
re-exported here so `from cli.run import X` keeps working for existing callers
and tests.
"""
from __future__ import annotations

import copy
import os
import signal
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import click
import httpx

import server.config as cfg_module
from server.store import LOCK_TTL_HOURS
from server.sync_client import GameDeviceConfig, ProtocolMismatch, local_manifest, manifest_hash, manifest_size

from cli.common import _client, _get_device_name, _show_game_running_popup, split_launch_command
from cli.netrom import find_rom_by_name_size, resolve_rom_path
from cli.root import cli

from cli import run_offline as _run_offline_mod
from cli.run_conflicts import (  # noqa: F401 — re-exported for existing callers/tests
    _log_save_conflict,
    _notify,
    _report_conflict_to_server,
    _save_is_safe_to_push,
    _warn_save_conflict,
    _warn_unsafe_save,
    _SAVE_SHRINK_FLOOR,
)
from cli.run_offline import (  # noqa: F401 — re-exported for existing callers/tests
    _cache_game_device,
    _launch_and_wait,
    _launch_cwd,
    _load_cached_game_device,
    _log_offline_play,
    _run_offline,
)
from cli.run_ps2 import (  # noqa: F401 — re-exported for existing callers/tests
    _MemcardClient,
    _known_ps2_state_prefix,
    _learn_ps2_serial,
    _ps2_state_serial_prefix,
    _read_pcsx2_playtime,
    _SHARED_MEMCARD_CONSOLES,
    _SHARED_STATE_CONSOLES,
)
from cli.common import _mtime, _newest_matching
from cli.run_reconcile import (  # noqa: F401 — re-exported for existing callers/tests
    _decide_save_action,
    _reconcile_save,
    _resolve_written_save,
    _has_states,
    _reconcile_state,
    _resolve_written_state,
    _saves_root,
    _SAVE_EXTS,
    _STATE_RE,
)
from cli.run_ps3 import _resolve_written_ps3_save  # noqa: F401
from cli.run_second_game import (
    hold_card, other_game_on_card, pull_for_second_game, restore_card, restore_leftover_cards, warn_second_game,
)
from cli.run_wii import _resolve_written_wii_save  # noqa: F401 — re-exported for existing callers/tests
from cli.run_switch import (  # noqa: F401 — re-exported for existing callers/tests
    _find_local_switch_save,
    _is_backup_path,
    _resolve_switch_profile,
    _resolve_written_switch_save,
    _seed_switch_save,
    _switch_title_id_from_rom,
    _switch_title_id_from_save_path,
    _sync_switch_mods,
)


ROM_TOKEN = "%ROM%"


def _resolve_launch_command(gd) -> Optional[str]:
    """Return *gd*'s launch command pointed at an available ROM copy, or None.

    Local games are returned unchanged. For network-sourced games, prefer the
    live NAS master; if it's unreachable, fall back to a localized copy and
    rewrite the command to point at it. None means no ROM copy is currently
    available (mount down + no local copy) so the caller should refuse.
    """
    cmd = gd.launch_command
    network = getattr(gd, "rom_source", "local") == "network"
    effective = (
        resolve_rom_path(gd.rom_source, gd.rom_path, gd.local_rom_path)
        if network else gd.rom_path
    )
    if network and not effective:
        return None
    # `%ROM%` (#518) always follows the ROM actually in use, so renames, moves
    # and offline copies never need the stored command rewritten.
    if cmd and ROM_TOKEN in cmd:
        if not effective:
            return None
        # Quote the substitution so a ROM path with spaces stays one argument (#702).
        for quoted in (f'"{ROM_TOKEN}"', f"'{ROM_TOKEN}'"):
            cmd = cmd.replace(quoted, f'"{effective}"')
        return cmd.replace(ROM_TOKEN, f'"{effective}"')
    # Legacy commands with the literal path baked in.
    if network and effective != gd.rom_path and gd.rom_path and cmd:
        cmd = cmd.replace(gd.rom_path, effective)
    return cmd


def _rom_missing(gd) -> bool:
    """True when the ROM copy a launch would use is not on disk (#731)."""
    network = getattr(gd, "rom_source", "local") == "network"
    path = resolve_rom_path(gd.rom_source, gd.rom_path, gd.local_rom_path) if network else gd.rom_path
    return not path or not os.path.exists(path)


def _relocated_gd(gd, consoles: list[dict], console_name: str):
    """A copy of *gd* pointed at its ROM found elsewhere in this device's console
    folders by filename + size (#731), or None. Only used for this launch: a
    fuzzy match is never written back to the server config."""
    if not getattr(gd, "rom_size", 0) or not gd.rom_path or not _rom_missing(gd):
        return None
    keys = ("device_network_folder", "device_local_folder", "device_game_folder")
    roots: list[str] = []
    for c in consoles:
        if (c.get("console_name") or "").lower() != (console_name or "").lower():
            continue
        roots += [c.get(k) or "" for k in keys] + list(c.get("device_extra_folders") or [])
    hit = find_rom_by_name_size(roots, gd.rom_path, gd.rom_size)
    if not hit:
        return None
    moved = copy.copy(gd)
    moved.rom_source, moved.rom_path, moved.local_rom_path = "local", hit, ""
    moved.launch_command = gd.launch_command.replace(gd.rom_path, hit) if gd.launch_command else ""
    return moved


# Grace before an emulator that ignored SIGTERM is SIGKILLed (#742).
_STOP_GRACE_SECONDS = 10


def _sigterm_handler(*_) -> None:
    """On SIGTERM (Steam "Exit game", GUI stop) let the emulator finish its own
    shutdown, and SIGKILL it only if it is still running after
    _STOP_GRACE_SECONDS (#742).

    Never sends the emulator SIGTERM: whoever stops the game (Steam signals the
    whole process tree; game:stop-external signals the emulator pid) already
    did, and RetroArch _exit()s without writing SRAM/auto state on a second
    SIGTERM. Repeat signals don't arm another timer.

    Deliberately does NOT sys.exit() here: SystemExit isn't an Exception, so
    it would skip straight past run_game's `except Exception` and land in its
    outer `finally`, meaning the entire post-launch save/state push block
    would never run for a game closed this way (issue #472). Returning
    normally instead lets the interrupted `child.wait()` call in
    _launch_and_wait retry (PEP 475) — it completes as soon as the emulator
    exits, and control flows back into run_game exactly as it would on a
    normal, non-signaled exit: push runs, lock releases.
    """
    child = _run_offline_mod._child_proc
    if child is None or child.poll() is not None or getattr(child, "_emusync_stopping", False):
        return
    child._emusync_stopping = True
    timer = threading.Timer(_STOP_GRACE_SECONDS, lambda: child.poll() is None and child.kill())
    timer.daemon = True
    timer.start()


signal.signal(signal.SIGTERM, _sigterm_handler)
def _interrupt_handler(*args) -> None:
    """SIGHUP/SIGINT (#699): with an emulator running, same graceful path as
    SIGTERM so the post-game push and lock release still run. With no child yet
    (still reconciling), raise so Ctrl+C isn't swallowed; the outer `finally`
    releases the lock."""
    if _run_offline_mod._child_proc is None:
        raise KeyboardInterrupt
    _sigterm_handler(*args)


# SIGHUP doesn't exist on Windows.
for _sig in (getattr(signal, "SIGHUP", None), signal.SIGINT):
    if _sig is not None:
        signal.signal(_sig, _interrupt_handler)


# Refresh the lock well inside the TTL so a play session longer than the TTL
# never lets another device steal the lock mid-game (issue #238). A re-acquire by
# the same holder just bumps `acquired_at`, so it's a cheap keep-alive.
#
# Also capped well under the server's presence OFFLINE_TIMEOUT_SECONDS (5 min,
# server/api/_core.py) — every acquire_lock call is an authenticated request,
# which is what marks this device "online" server-side. A GUI session gets
# extra presence pings for free from its own /whoami heartbeat (#450), but a
# headless `emusync run` (Steam Deck Gaming Mode, no GUI running) has *only*
# this heartbeat keeping presence alive for the whole session. The old
# quarter-of-4-hour-TTL cadence (1 hour) was far longer than that 5-minute
# window, so any Gaming Mode session past 5 minutes got silently marked
# offline mid-game and had its lock force-released — and, unaware, kept
# playing until close, at which point the normal post-close push still ran,
# but a second device could already have raced in on the "abandoned" lock
# (issue #458 follow-up).
_HEARTBEAT_INTERVAL_SECONDS = min(120, max(60, int(LOCK_TTL_HOURS * 3600) // 4))


def _start_lock_heartbeat(client, game_slug: str, stop: threading.Event) -> threading.Thread:
    """Periodically re-acquire the lock while the game runs to keep it fresh.

    Runs until *stop* is set (i.e. the emulator exits). A failed beat is ignored —
    it's transient, and the next beat or the server-side TTL/offline reap covers it.
    """
    def _beat() -> None:
        while not stop.wait(_HEARTBEAT_INTERVAL_SECONDS):
            try:
                client.acquire_lock(game_slug)
            except Exception:
                pass
    t = threading.Thread(target=_beat, daemon=True)
    t.start()
    return t


@cli.command("run")
@click.argument("game_slug")
@click.argument("command", nargs=-1)
@click.option("--detach/--no-detach", default=True, show_default=True,
              help="Run the post-game push in a background process so the launcher exits at once (#725).")
def run_game(game_slug: str, command: tuple[str, ...], detach: bool = False) -> None:
    """Reconcile save, launch the emulator, push save.

    GAME_SLUG is the game's slug (from 'emusync game list'). Normally that's all
    you need — the emulator command is taken from the game's saved launch_command:

        emusync run zelda

    As a fallback for the old method, you may pass an explicit command (e.g. from
    a Steam shortcut that wraps RetroArch's own launcher via '%command%'):

        emusync run zelda -- retroarch -L mgba.so /roms/zelda.gba

    EmuSync then links that launch to the imported game and still syncs the save —
    but only if the game has been imported. If it hasn't, EmuSync refuses to launch
    it (it can't sync a game it doesn't know about).
    """
    cfg = cfg_module.load()
    client = _client(cfg)
    game_pid_file = Path(cfg.data_dir) / ".game_pid"
    restore_leftover_cards(cfg)

    # Server unreachable → launch offline and record the play window instead of
    # bailing out, so the game is still playable away from the LAN (issue #5).
    try:
        online = client.health(retries=2)
    except ProtocolMismatch as exc:
        # Reachable, but not safe to sync with (#770): same offline path.
        click.echo(f"Warning: {exc} Launching '{game_slug}' offline.", err=True)
        _notify("EmuSync: update needed", str(exc))
        _run_offline(cfg, game_slug, game_pid_file, command)
        return  # _run_offline exits
    if not online:
        click.echo(
            f"Warning: couldn't reach the EmuSync server after retrying — "
            f"launching '{game_slug}' offline. The save will sync automatically "
            f"next time this device is online (issue #458).",
            err=True,
        )
        _run_offline(cfg, game_slug, game_pid_file, command)
        return  # _run_offline exits

    gd = client.get_game_device(game_slug)

    # A game is "imported" on this device when it has a ROM path configured.
    # Not save_path: Switch's real save path is a NAND folder that can't be
    # guessed at import time and is only learned after this game's first
    # launch (cli/run_switch.py, #441) — save_path is intentionally blank
    # until then, so gating launch on it would make that first launch
    # impossible.
    if not gd or not gd.rom_path:
        if command:
            # Fallback path: an external launcher tried to run a game EmuSync
            # doesn't know about — refuse, since we can't sync its save.
            click.echo(
                f"'{game_slug}' is not imported into EmuSync, so it won't be launched. "
                f"Import it first (Add Console / 'emusync console import').",
                err=True,
            )
        else:
            click.echo(
                f"'{game_slug}' isn't imported into EmuSync on this device. "
                f"Import it first (Add Console / 'emusync console import').",
                err=True,
            )
        sys.exit(1)

    launch_gd = gd
    if command:
        # Fallback (old method): honor the externally supplied command — e.g.
        # RetroArch's own launch file via a Steam '%command%' wrapper — while still
        # wrapping it in the EmuSync sync/lock flow.
        launch_argv = command
    else:
        if not gd.launch_command:
            click.echo(
                f"No launch command configured for '{game_slug}'. "
                f"Re-import the console or set it with 'emusync game edit'.",
                err=True,
            )
            sys.exit(1)
        # The emulator invocation lives in the game config — parse it into argv.
        # For a network-sourced ROM this prefers the live NAS master, falls back
        # to a localized copy, or refuses if neither is reachable.
        if getattr(gd, "rom_size", 0) and _rom_missing(gd):
            try:
                console_name = (client.get_game(game_slug) or {}).get("console", "")
                moved = _relocated_gd(gd, client.get_device_consoles(cfg.device_id), console_name)
            except Exception:
                moved = None
            if moved:
                click.echo(f"ROM for '{game_slug}' is missing at {gd.rom_path}; launching the "
                           f"same file found at {moved.rom_path}. Use Refresh locations in "
                           f"the GUI to save the new location.", err=True)
                launch_gd = moved
        launch_command = _resolve_launch_command(launch_gd)
        if launch_command is None:
            click.echo(
                f"ROM for '{game_slug}' is unavailable: the network share is "
                f"unreachable and there's no local copy. Run "
                f"'emusync rom localize {game_slug}' while on the network.",
                err=True,
            )
            sys.exit(1)
        launch_argv = tuple(split_launch_command(launch_command))

    # Shared-memory-card consoles (PS2): the per-game "save" is actually one card
    # shared across the whole console, so route save reconciliation to the
    # console-scoped endpoints (keyed by console abbr) instead of this game's slug
    # (issue #295). Everything downstream uses save_client/save_key so the existing
    # newest-wins/.bak reconcile logic is reused unchanged.
    game_name = ""
    console_abbr = ""
    switch_title_id = ""
    try:
        _g = client.get_game(game_slug)
        game_name = (_g or {}).get("name", "") or ""
        console_abbr = (_g or {}).get("console", "") or ""
        switch_title_id = (_g or {}).get("switch_title_id", "") or ""
    except Exception:
        game_name = ""
        console_abbr = ""
        switch_title_id = ""
    # Resolved once here (not just inside the save-matching block below) so it's
    # available for mod sync even on a launch where save_path is already known.
    # Kept separate from switch_title_id itself, which must stay "what's
    # actually stored server-side" for the backfill checks below to work.
    resolved_title_id = switch_title_id or (
        _switch_title_id_from_rom(gd.rom_path) if console_abbr == "Switch" else ""
    )

    # Cache the config so a future offline launch knows the paths + command, and
    # so the GUI can show this game while the server is unreachable (issue #383).
    _cache_game_device(cfg, game_slug, gd, game_name=game_name, console=console_abbr)

    save_path = gd.save_path
    # Backfill (#725): this device already learned its Eden save folder (e.g.
    # before #443 existed) but the server has no title ID, so the other
    # devices can never match or seed this save. Publish it now.
    if console_abbr == "Switch" and save_path and not switch_title_id:
        backfill_id = _switch_title_id_from_save_path(save_path)
        if backfill_id:
            try:
                client.update_game(game_slug, game_name, switch_title_id=backfill_id)
                switch_title_id = resolved_title_id = backfill_id
            except Exception as exc:
                click.echo(f"Warning: failed to store the Switch title ID: {exc}", err=True)
    # Self-heal (#725): a save adopted from a `.bak` profile copy is a folder
    # Eden never reads. Drop it so the title-ID match below re-picks (and
    # persists) the live profile's folder.
    if console_abbr == "Switch" and save_path and _is_backup_path(save_path):
        click.echo(f"Ignoring stored save path inside a .bak backup folder: {save_path}", err=True)
        save_path = ""
    # #727: saves live only in this device's own Eden profile. A stored path in
    # any other profile folder is dropped the same way, so the title-ID match
    # or seed below places the save in <root>/<device profile>/<title id>.
    if console_abbr == "Switch":
        profile = _resolve_switch_profile(client, cfg.device_id)
        if profile and save_path and Path(save_path).parent.name != profile:
            click.echo(f"Ignoring stored save path outside Eden profile {profile}: {save_path}", err=True)
            save_path = ""
    shared_memcard =console_abbr in _SHARED_MEMCARD_CONSOLES
    save_client = _MemcardClient(client, console_abbr, cfg) if shared_memcard else client
    save_key = console_abbr if shared_memcard else game_slug
    # Whether save states live in a shared, serial-named folder (PS2 sstates/) and
    # so must be synced filtered by serial rather than as a whole folder (#294).
    shared_state = console_abbr in _SHARED_STATE_CONSOLES

    # Block duplicate launches before attempting to acquire the lock
    try:
        lock_info = client.get_lock(game_slug)
        if lock_info.get("locked"):
            game_data = client.get_game(game_slug)
            name = game_data["name"] if game_data else game_slug
            locking_device = lock_info.get("device_id", "")
            if locking_device == cfg.device_id:
                device_name = cfg.device_name
            else:
                device_name = _get_device_name(client, locking_device)
            _show_game_running_popup(name, device_name)
            sys.exit(0)
    except Exception:
        pass  # can't reach server yet; let acquire_lock report the real error

    # Checked before taking our own lock, and not again: what the dialog said stays true
    # for the whole session, even if the first game ends meanwhile (#782).
    other = other_game_on_card(client, cfg, console_abbr) if shared_memcard and save_path else None
    if other:
        warn_second_game(client, other)
    held_card: Optional[Path] = None
    sync_card = not other

    try:
        client.acquire_lock(game_slug)
    except ValueError:
        # Lock was acquired by another device between our check and the acquire attempt
        try:
            lock_info = client.get_lock(game_slug)
            game_data = client.get_game(game_slug)
            name = game_data["name"] if game_data else game_slug
            locking_device = lock_info.get("device_id", "")
            device_name = cfg.device_name if locking_device == cfg.device_id else _get_device_name(client, locking_device)
            _show_game_running_popup(name, device_name)
        except Exception:
            pass
        sys.exit(1)

    lock_released = False

    def _release() -> None:
        nonlocal lock_released
        if lock_released:
            return
        for attempt in (1, 2):
            try:
                client.release_lock(game_slug)
                lock_released = True
                return
            except Exception as exc:
                if attempt == 2:
                    click.echo(f"Warning: failed to release lock: {exc}", err=True)

    exit_code = 0
    stop_heartbeat = threading.Event()  # set in the finally so no pre-launch failure leaks it (#699)
    game_pid_file.write_text(str(os.getpid()))
    try:
        # A learned-save-path game (Switch) whose destination isn't known yet
        # on this device: match it by title ID against every existing Eden
        # profile folder BEFORE reconciling, rather than only ever guessing
        # from post-launch write detection. A device that has already played
        # this game once then finds its own save deterministically on every
        # subsequent launch, and gets full newest-wins reconciliation from the
        # first matched launch onward instead of a one-off blind seed (#443).
        if console_abbr == "Switch" and not save_path:
            title_id = resolved_title_id
            local_match = _find_local_switch_save(title_id) if title_id else None
            if local_match:
                save_path = local_match
                try:
                    client.set_game_device(game_slug, GameDeviceConfig(
                        rom_path=gd.rom_path, save_path=save_path, launch_command=gd.launch_command,
                        state_path=gd.state_path, rom_folder_path=gd.rom_folder_path,
                        rom_source=gd.rom_source, rom_rel_path=gd.rom_rel_path,
                        local_rom_path=gd.local_rom_path, rom_sha256=gd.rom_sha256,
                    ))
                    click.echo(f"Found an existing local save for {game_slug} (matched by title ID).")
                except Exception as exc:
                    click.echo(f"Warning: failed to update save path: {exc}", err=True)
                # Backfill (#443): title_id was only derivable via this
                # device's own filename fallback — persist it so every other
                # device can match/seed by ID too, without depending on their
                # own filename carrying the tag.
                if not switch_title_id:
                    try:
                        client.update_game(game_slug, game_name, switch_title_id=title_id)
                    except Exception as exc:
                        click.echo(f"Warning: failed to store the Switch title ID: {exc}", err=True)

        # Reconcile the save before launch: push if the local save is newer than
        # the server's, pull if the server's is newer (newest wins; loser kept
        # as .bak). server_hash = what's authoritative on the server afterwards.
        # For a shared-memcard console this reconciles the console card (#295).
        try:
            server_hash = None
            if other:
                pull_for_second_game(save_client, save_key, save_path)
                try:
                    held_card = hold_card(cfg, save_key, save_path)
                except OSError as exc:
                    click.echo(f"Warning: couldn't set the memory card aside ({exc}); changes to it "
                               f"may be synced at the next launch.", err=True)
            elif shared_memcard and save_client.get_save_meta(save_key) and save_client.format_mismatch(save_path):
                sync_card = False
            else:
                server_hash = _reconcile_save(save_client, cfg, save_key, save_path)
        except httpx.HTTPError as exc:
            # Server state couldn't be read: never guess "no save" (#717). Launch
            # offline with no push/pull; the next online run reconciles.
            click.echo(
                f"Warning: couldn't read the server's save state ({exc}) — "
                f"launching '{game_slug}' offline.",
                err=True,
            )
            stop_heartbeat.set()
            _release()
            _run_offline(cfg, game_slug, game_pid_file, command)
            return  # _run_offline exits

        # Still no local match (device has never played this game): if the
        # server already has real progress, pre-seed it into every existing
        # Eden profile folder now, so whichever profile the player picks
        # already has it loaded instead of starting fresh and clobbering
        # synced progress (#443).
        if console_abbr == "Switch" and not save_path and server_hash:
            seeded = _seed_switch_save(save_client, save_key, resolved_title_id)
            if seeded:
                click.echo(f"Seeded existing save into {len(seeded)} profile folder(s) before launch.")

        # Lightweight, name-only mod sync (#444): push any local-only mod up
        # to the communal pool, pull any pool-only mod down, before launch —
        # never re-verifies mods that already exist by name on both sides
        # (they can be gigabytes), and never blocks launch on failure.
        if console_abbr == "Switch" and resolved_title_id:
            mods_pushed, mods_pulled = _sync_switch_mods(client, resolved_title_id)
            if mods_pushed:
                click.echo(f"Pushed {len(mods_pushed)} mod(s) to the shared pool: {', '.join(mods_pushed)}")
            if mods_pulled:
                click.echo(f"Pulled {len(mods_pulled)} mod(s) from the shared pool: {', '.join(mods_pulled)}")

        # Reconcile states like saves (#762). For a shared sstates folder (PS2) use the
        # merge pull so other games' states in the folder aren't disturbed (#294).
        state_path = gd.state_path
        state_pull_failed = False
        if state_path:
            try:
                prefix = _known_ps2_state_prefix(cfg, game_slug) if shared_state else None
                if shared_state and prefix is None:
                    # Which files are this game's is unknown, so local states can't be compared.
                    if client.pull_state_merge(game_slug, state_path)[0]:
                        click.echo(f"Pulled state for {game_slug}.")
                else:
                    _reconcile_state(client, cfg, game_slug, state_path, prefix)
            except Exception as exc:
                # A failed state pull must not block the launch (#734). Skip the
                # post-game state push too: the server's state wasn't read, so
                # pushing local over it could clobber newer progress.
                click.echo(f"Warning: couldn't sync state for {game_slug} ({exc}); "
                           f"launching without state sync this session.", err=True)
                state_pull_failed = True

        # Keep the lock fresh for the whole session so a long play can't have its
        # lock stolen at the TTL by another device (issue #238).
        heartbeat = _start_lock_heartbeat(client, game_slug, stop_heartbeat)

        # Mark the moment before launch (minus a small epsilon for mtime
        # granularity) so we can tell which save/state files were written *this*
        # session when reconciling RetroArch's content-name folder afterwards.
        launch_start = datetime.now(timezone.utc).timestamp() - 1.0
        try:
            exit_code = _launch_and_wait(launch_argv, game_pid_file, _launch_cwd(launch_gd.rom_path, launch_argv))
        except Exception as exc:
            stop_heartbeat.set()
            click.echo(f"Emulator error: {exc}", err=True)
            _release()
            sys.exit(1)
        stop_heartbeat.set()
        # Python default is False so in-process callers (tests) never fork.
        if detach:
            # A beat mid-request at fork time would leave the child holding a
            # copied, never-released httpx pool lock; wait it out (lock calls
            # time out in 10s).
            heartbeat.join(timeout=15)
            _run_offline_mod._detach_after_game(exit_code, Path(cfg.data_dir) / "launch.log")

        # Detect where RetroArch actually wrote the save/state this session — it
        # may differ in folder and/or extension from what we configured (content
        # name = ROM filename vs database label) — and adopt that path. Skipped for
        # a shared-memcard console: the card lives at a fixed path, and this
        # RetroArch content-name heuristic doesn't apply to PCSX2 (issue #295).
        # Wii and Switch instead adopt whichever NAND/title save folder was
        # actually written, since the save location isn't knowable until a
        # game has been played at least once (#431, #419).
        if shared_memcard:
            actual_save_path = None
            actual_state_path = None
        elif console_abbr == "Wii":
            actual_save_path = _resolve_written_wii_save(launch_start)
            actual_state_path = None
        elif console_abbr == "PS3":
            actual_save_path = _resolve_written_ps3_save(launch_start)
            actual_state_path = None
        elif console_abbr == "Switch":
            actual_save_path = _resolve_written_switch_save(launch_start)
            actual_state_path = None
        else:
            actual_save_path = _resolve_written_save(save_path, launch_start)
            actual_state_path = _resolve_written_state(state_path, launch_start) if state_path else None

        if (actual_save_path and actual_save_path != save_path) or (actual_state_path and actual_state_path != state_path):
            try:
                updated_gd = GameDeviceConfig(
                    rom_path=gd.rom_path,
                    save_path=actual_save_path or save_path,
                    launch_command=gd.launch_command,
                    state_path=actual_state_path or state_path,
                    rom_folder_path=gd.rom_folder_path,
                    # Preserve network-ROM source fields — adopting a written
                    # save/state path must not reset rom_source to 'local' (#255).
                    rom_source=gd.rom_source,
                    rom_rel_path=gd.rom_rel_path,
                    local_rom_path=gd.local_rom_path,
                    rom_sha256=gd.rom_sha256,
                )
                client.set_game_device(game_slug, updated_gd)
                if actual_save_path and actual_save_path != save_path:
                    save_path = actual_save_path
                    click.echo(f"Updated save path to {save_path}")
                if actual_state_path and actual_state_path != state_path:
                    state_path = actual_state_path
                    click.echo(f"Updated state path to {state_path}")
                # Self-heal (#443): the folder Eden actually wrote IS the real
                # title ID (its own name), regardless of whether the ROM
                # filename ever carried the scene's bracketed tag. Backfilling
                # it here means every other device can match/seed by ID from
                # now on, even for games where no device's filename has the
                # tag at all.
                if console_abbr == "Switch" and actual_save_path and not switch_title_id:
                    try:
                        client.update_game(game_slug, game_name, switch_title_id=Path(actual_save_path).name)
                    except Exception as exc:
                        click.echo(f"Warning: failed to store the Switch title ID: {exc}", err=True)
            except Exception as exc:
                click.echo(f"Warning: failed to update save/state paths: {exc}", err=True)

        # save_path can still be blank here — Switch's real save path is only
        # learned if this session's write was unambiguous (#441); Path("")
        # resolves to the cwd, which must never be treated as a save (mirrors
        # the identical guard in _reconcile_save).
        if sync_card and save_path and Path(save_path).exists():
            local_m = local_manifest(Path(save_path))
            local_hash = manifest_hash(local_m)
            if local_hash != server_hash:
                # Guard against pushing a truncated/zero-byte save from a crashed
                # emulator over the good server copy (issue #213). For a shared-
                # memcard console this pushes the console card (issue #295).
                size_known, server_size, sm = True, None, None
                try:
                    sm = save_client.get_save_meta(save_key)
                    server_size = sm.get("size") if sm else None
                except Exception as exc:
                    size_known = False  # not "no save on the server": the guard can't decide (#781)
                    click.echo(f"Warning: couldn't check the server's save ({exc}); "
                               f"{save_key} will sync at the next launch.", err=True)
                if shared_memcard and sm and save_client.format_mismatch(save_path):
                    pass  # another device changed the card's format during the session; already warned
                elif size_known and _save_is_safe_to_push(manifest_size(local_m), server_size):
                    try:
                        save_client.push_save(save_key, save_path)
                        click.echo(f"Pushed save for {save_key}.")
                        if sm and sm["hash"] not in (server_hash, local_hash) and sm["device_id"] != cfg.device_id:
                            _warn_save_conflict(save_client, cfg, save_key, "local", local_hash, sm, msg=(
                                f"Save conflict for '{save_key}': another device changed the save while you "
                                "were playing. This device's save was kept; the other one can be restored "
                                "from the save history."))
                    except Exception as exc:
                        click.echo(f"Warning: failed to push save: {exc}", err=True)
                elif size_known:
                    _warn_unsafe_save(save_key, manifest_size(local_m), server_size)

        # Push state if configured
        if state_path and not state_pull_failed and _has_states(state_path):
            if shared_state:
                # Shared sstates folder (PS2): push only THIS game's serial files,
                # and only when a state was written this session (#294).
                prefix = _ps2_state_serial_prefix(state_path, launch_start)
                if prefix:
                    try:
                        client.push_state(game_slug, state_path, name_prefix=prefix)
                        click.echo(f"Pushed state for {game_slug}.")
                    except Exception as exc:
                        click.echo(f"Warning: failed to push state: {exc}", err=True)
            else:
                # Always push: the server dedupes, and it records this device's baseline.
                try:
                    client.push_state(game_slug, state_path)
                    click.echo(f"Pushed state for {game_slug}.")
                except Exception as exc:
                    click.echo(f"Warning: failed to push state: {exc}", err=True)

        # Learn this PS2 game's serial from PCSX2's freshly-updated playtime.dat so
        # the GUI can show a real per-game last-played despite the shared card (#301).
        if shared_memcard:
            _learn_ps2_serial(cfg, game_slug, launch_start)
    finally:
        stop_heartbeat.set()
        if held_card:
            try:
                restore_card(held_card)
            except Exception as exc:  # the copy stays; the next launch tries again
                click.echo(f"Warning: couldn't put the memory card back ({exc}).", err=True)
        _release()
        game_pid_file.unlink(missing_ok=True)

    sys.exit(exit_code)
