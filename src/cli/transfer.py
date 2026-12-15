"""ROM transfer commands (`push`, `pull`) and the `sync-daemon` that fulfills
transfers automatically over SSE."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import click
import httpx

import server.config as cfg_module
from server.sync_client import (
    _ENVELOPE_MAGIC, GameDeviceConfig, SyncClient, _write_memcard, _write_memcard_tar_bytes, memcard_bytes,
)

from cli import netrom
from cli.common import _client
from cli.root import cli
from cli.run_ps2 import _SHARED_MEMCARD_CONSOLES, _SHARED_STATE_CONSOLES


def _parse_selection(raw: str, max_idx: int) -> list[int]:
    """Parse '1,3' or '1-3' or '2' into sorted 0-based indices."""
    indices: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if "-" in part:
            try:
                lo, hi = part.split("-", 1)
                for i in range(int(lo), int(hi) + 1):
                    if 1 <= i <= max_idx:
                        indices.add(i - 1)
            except ValueError:
                pass
        else:
            try:
                i = int(part)
                if 1 <= i <= max_idx:
                    indices.add(i - 1)
            except ValueError:
                pass
    return sorted(indices)


def _find_target_rom_folder(
    client: "SyncClient", slug: str, console: str, target_id: str
) -> str | None:
    """Return the ROM folder the target device uses for this console, if known."""
    # Check if target already has this specific game configured
    try:
        game_devices = client.list_game_devices(slug)
        for gd in game_devices:
            if gd["id"] == target_id and gd.get("rom_folder_path"):
                return gd["rom_folder_path"]
    except Exception:
        pass

    # Fall back to the target device's console config
    if console:
        try:
            consoles = client.get_device_consoles(target_id)
            for c in consoles:
                if c["console_name"] == console and c.get("device_game_folder"):
                    return c["device_game_folder"]
        except Exception:
            pass

    return None


def _find_local_rom_folder(client: "SyncClient", console: str) -> str | None:
    """Return the local ROM folder this device uses for a given console, if known."""
    if not console:
        return None
    try:
        my_games = client.list_my_game_devices()
        for g in my_games:
            if g.get("console") == console and g.get("rom_folder_path"):
                return g["rom_folder_path"]
    except Exception:
        pass
    return None


@cli.command("pull")
def pull_rom() -> None:
    """Pull a ROM file from another device to this one via the server."""
    cfg = cfg_module.load()
    if not cfg.server_host and not cfg.is_server:
        click.echo("EmuSync is not configured. Run 'emusync device connect' first.", err=True)
        sys.exit(1)

    client = _client(cfg)

    if not client.health():
        click.echo("Cannot reach EmuSync server. Is it running?", err=True)
        sys.exit(1)

    # Step 1: list other paired devices
    try:
        devices = client.list_devices()
    except Exception as e:
        click.echo(f"Failed to fetch devices: {e}", err=True)
        sys.exit(1)

    others = [d for d in devices if d["id"] != cfg.device_id]
    if not others:
        click.echo("No other devices paired. Connect another device first.")
        return

    click.echo("\nAvailable devices:")
    for i, d in enumerate(others, 1):
        status = " (online)" if d.get("is_online") else " (offline)"
        click.echo(f"  {i}. {d['name']}{status}")

    source_idx = click.prompt("Select source device", type=int) - 1
    if not (0 <= source_idx < len(others)):
        click.echo("Invalid selection.", err=True)
        sys.exit(1)

    source = others[source_idx]

    # Step 2: list games on source device that have a ROM configured
    try:
        source_games = client.list_device_games(source["id"])
    except Exception as e:
        click.echo(f"Failed to fetch games from {source['name']}: {e}", err=True)
        sys.exit(1)

    pullable = [g for g in source_games if g.get("rom_path")]
    if not pullable:
        click.echo(f"{source['name']} has no games with a ROM path configured.")
        return

    click.echo(f"\nGames available to pull from {source['name']}:")
    for i, g in enumerate(pullable, 1):
        rom_name = os.path.basename(g["rom_path"])
        console_str = f" ({g['console']})" if g.get("console") else ""
        click.echo(f"  {i:>3}. {g['name']}{console_str}  —  {rom_name}")

    raw = click.prompt("\nSelect games to pull (e.g. 1  or  1,3  or  1-4)")
    selected = _parse_selection(raw, len(pullable))
    if not selected:
        click.echo("No valid selection.", err=True)
        sys.exit(1)
    selected_games = [pullable[i] for i in selected]

    # Step 3: for each game, confirm local destination and send pull request
    for game in selected_games:
        slug = game["slug"]
        console = game.get("console", "")
        game_name = game["name"]
        rom_filename = os.path.basename(game["rom_path"])

        click.echo(f"\n── {game_name} ──")

        # Find suggested local destination
        suggested_folder = _find_local_rom_folder(client, console)
        if suggested_folder:
            console_label = console if console else "ROM folder"
            if click.confirm(
                f"  {console_label} found locally — place '{rom_filename}' in {suggested_folder}?",
                default=True,
            ):
                dest_folder = suggested_folder
            else:
                dest_folder = click.prompt("  Which local folder should the ROM go in?")
        else:
            label = console if console else "Console"
            click.echo(f"  {label} not yet set up on this device.")
            dest_folder = click.prompt("  Which local folder should the ROM go in?")

        # Switch games live one-per-folder — the local suggested/chosen
        # folder is the shared console ROM root (matching every other
        # console), not a per-game folder, so an extra path segment (the
        # source's own game-folder name) is needed here or the whole folder's
        # contents would land loose in that shared root instead of their own
        # subfolder (#441).
        is_switch_folder = console == "Switch"
        if is_switch_folder:
            game_folder_name = os.path.basename(os.path.dirname(game["rom_path"]))
            destination_path = os.path.join(dest_folder.rstrip("/\\"), game_folder_name, rom_filename)
        else:
            destination_path = os.path.join(dest_folder.rstrip("/\\"), rom_filename)

        # Send pull request to server
        click.echo(f"  Requesting '{rom_filename}' from {source['name']}...")
        try:
            result = client.create_pull_request(
                slug, source["id"], destination_path,
                kind="rom-folder" if is_switch_folder else "rom",
            )
        except Exception as e:
            click.echo(f"  Failed: {e}", err=True)
            continue

        if result.get("source_online"):
            click.echo(f"  {game_name} pulled from {source['name']} and will be available on this device shortly.")
        else:
            click.echo(f"  Warning: {source['name']} is offline — {game_name} will be sent when it comes online.")


@cli.command("push")
def push_rom() -> None:
    """Push a ROM file to another device via the server."""
    cfg = cfg_module.load()
    if not cfg.server_host and not cfg.is_server:
        click.echo("EmuSync is not configured. Run 'emusync device connect' first.", err=True)
        sys.exit(1)

    client = _client(cfg)

    if not client.health():
        click.echo("Cannot reach EmuSync server. Is it running?", err=True)
        sys.exit(1)

    # Step 1: list games this device has with a ROM configured
    try:
        my_games = client.list_my_game_devices()
    except Exception as e:
        click.echo(f"Failed to fetch games: {e}", err=True)
        sys.exit(1)

    pushable = [g for g in my_games if g.get("rom_path")]
    if not pushable:
        click.echo("No games with a ROM path configured on this device.")
        return

    click.echo("\nGames available to push:")
    for i, g in enumerate(pushable, 1):
        rom_name = os.path.basename(g["rom_path"])
        console_str = f" ({g['console']})" if g.get("console") else ""
        click.echo(f"  {i:>3}. {g['name']}{console_str}  —  {rom_name}")

    raw = click.prompt("\nSelect games to push (e.g. 1  or  1,3  or  1-4)")
    selected = _parse_selection(raw, len(pushable))
    if not selected:
        click.echo("No valid selection.", err=True)
        sys.exit(1)
    selected_games = [pushable[i] for i in selected]

    # Step 2: list other devices
    try:
        devices = client.list_devices()
    except Exception as e:
        click.echo(f"Failed to fetch devices: {e}", err=True)
        sys.exit(1)

    others = [d for d in devices if d["id"] != cfg.device_id]
    if not others:
        click.echo("No other devices paired. Connect another device first.")
        return

    click.echo("\nAvailable devices:")
    for i, d in enumerate(others, 1):
        status = " (online)" if d.get("is_online") else " (offline)"
        click.echo(f"  {i}. {d['name']}{status}")

    target_idx = click.prompt("Select target device", type=int) - 1
    if not (0 <= target_idx < len(others)):
        click.echo("Invalid selection.", err=True)
        sys.exit(1)

    target = others[target_idx]

    # Step 3: for each selected game, confirm destination and upload
    for game in selected_games:
        slug = game["slug"]
        rom_path = game["rom_path"]
        console = game.get("console", "")
        game_name = game["name"]
        rom_filename = os.path.basename(rom_path)

        click.echo(f"\n── {game_name} ──")

        if not netrom.path_is_reachable(rom_path):
            click.echo(f"  ROM file not reachable: {rom_path}", err=True)
            continue

        # Find suggested destination on target
        suggested_folder = _find_target_rom_folder(client, slug, console, target["id"])
        if suggested_folder:
            console_label = console if console else "ROM folder"
            if click.confirm(
                f"  {console_label} found on {target['name']} — place '{rom_filename}' in {suggested_folder}?",
                default=True,
            ):
                dest_folder = suggested_folder
            else:
                dest_folder = click.prompt("  Which folder should the ROM go in?")
        else:
            label = console if console else "Console"
            click.echo(f"  {label} not yet set up on {target['name']}.")
            dest_folder = click.prompt("  Which folder should the ROM go in?")

        # Switch games live one-per-folder — the target's suggested/chosen
        # folder is its shared console ROM root (matching every other
        # console), not a per-game folder, so an extra path segment (the
        # source's own game-folder name) is needed here or the whole folder's
        # contents would land loose in that shared root instead of their own
        # subfolder (#441).
        is_switch_folder = console == "Switch"
        if is_switch_folder:
            game_folder_name = os.path.basename(os.path.dirname(rom_path))
            destination_path = os.path.join(dest_folder.rstrip("/\\"), game_folder_name, rom_filename)
        else:
            destination_path = os.path.join(dest_folder.rstrip("/\\"), rom_filename)

        # Sync the whole folder (base ROM + any update/DLC files sitting
        # alongside it) as one tar archive rather than just the ROM file,
        # reusing the same folder-tar machinery already used for Wii/PS2
        # folder saves (#441). destination_path (above) already points at the
        # ROM's own eventual path inside its own subfolder — the receiving
        # side just extracts into that directory instead of copying one file.
        upload_path = rom_path
        tmp_tar_path: str | None = None
        if is_switch_folder:
            # dir=parent-of-the-game-folder: keeps the temp file on the same
            # filesystem as the ROM library — the system temp dir (the
            # tempfile default) can be a much smaller partition than game
            # storage (e.g. Steam Deck's root vs. its games drive/SD card),
            # and a multi-GB game folder can exhaust it even with plenty of
            # room where it actually needs to end up. Must NOT be placed
            # inside the game folder itself — memcard_bytes would archive the
            # still-being-written tar into itself.
            game_folder = os.path.dirname(rom_path)
            # Walking + tar-packing a multi-GB folder in memory takes real
            # time with no progress of its own — say so, or it looks hung
            # between the destination prompt and the upload progress bar.
            click.echo(f"  Packing {os.path.basename(game_folder)}...")
            tmp = tempfile.NamedTemporaryFile(suffix=".tar", delete=False, dir=os.path.dirname(game_folder))
            tmp.write(memcard_bytes(Path(game_folder)))
            tmp.close()
            tmp_tar_path = upload_path = tmp.name

        # Upload
        file_mb = os.path.getsize(upload_path) / (1024 * 1024)
        folder_note = " (whole folder)" if is_switch_folder else ""
        click.echo(f"  Uploading {rom_filename}{folder_note} ({file_mb:.1f} MB)...")
        try:
            result = client.create_rom_transfer(
                slug, target["id"], destination_path, upload_path,
                kind="rom-folder" if is_switch_folder else "rom",
            )
        except Exception as e:
            click.echo(f"  Failed: {e}", err=True)
            continue
        finally:
            if tmp_tar_path:
                os.unlink(tmp_tar_path)

        if result.get("target_online"):
            click.echo(f"  {game_name} pushed to {target['name']} and will be available on it shortly.")
        else:
            click.echo(f"  Warning: {target['name']} is offline — {game_name} will be delivered when it comes online.")


def _allowed_roots(client: "SyncClient", device_id: str) -> list[tuple[str, bool]]:
    """ROM folders this device accepts incoming transfers into (#705).

    Each entry is (path, is_game_folder): console-level folders (game/local/
    network/extra) are shared roots a transfer must land strictly inside;
    a game's own rom_folder_path may itself be the target of a folder re-sync."""
    roots: list[tuple[str, bool]] = []
    for c in client.get_device_consoles(device_id):
        for key in ("device_game_folder", "device_local_folder", "device_network_folder"):
            if c.get(key):
                roots.append((c[key], False))
        roots += [(f, False) for f in c.get("device_extra_folders") or [] if f]
    roots += [(g["rom_folder_path"], True) for g in client.list_my_game_devices() if g.get("rom_folder_path")]
    return roots


def _destination_allowed(dest: str, roots: list[tuple[str, bool]], folder: bool = False) -> bool:
    """True if *dest* (a ROM file, or for ``folder`` the directory holding it) is
    inside one of *roots* after resolving ``..`` and symlinks. A console root itself
    never qualifies, and the basename must be a plain filename."""
    if not dest or not os.path.isabs(dest) or os.path.basename(dest) in ("", ".", ".."):
        return False
    target = os.path.realpath(os.path.dirname(dest) if folder else dest)
    for root, is_game in roots:
        r = os.path.realpath(root)
        try:
            if os.path.commonpath([os.path.normcase(r), os.path.normcase(target)]) != os.path.normcase(r):
                continue
        except ValueError:  # different drives
            continue
        if target != r or (folder and is_game):
            return True
    return False


def _derive_game_path(path: str, old_stem: str, new_stem: str) -> str:
    """Another game's save file or state folder *path* with its ROM name replaced, or
    "" when the path isn't named after that ROM (a title-ID folder, say) and so belongs
    to the other game (#765). Only the last component and its per-game parent folder
    (saves/Game/Game.srm) are replaced, so a stem matching a folder further up is left alone."""
    p = Path(path)
    if old_stem == new_stem or not (p.name == old_stem or p.name.startswith(old_stem + ".")):
        return ""
    parent = p.parent.with_name(new_stem) if p.parent.name == old_stem else p.parent
    return str(parent / (new_stem + p.name[len(old_stem):]))


def _receive_transfer(
    client: "SyncClient",
    transfer_id: str,
    destination_path: str,
    slug: str,
    console: str,
    game_name: str,
    log=click.echo,
    sha256: str | None = None,
    kind: str = "rom",
) -> bool:
    """Download one pending transfer, save it, register the game. Returns True
    on success. kind='rom-folder' (#441): destination_path is still the ROM's
    own eventual path (same convention as a single-file push), but the
    downloaded bytes are a tar of the game's whole folder — base ROM plus any
    update/DLC files sitting alongside it — extracted into that folder rather
    than written as one file, reusing the same folder-tar machinery already
    used for Wii/PS2 folder saves."""
    try:
        log(f"  Receiving {game_name}...")
        # Never write where the sender says unless it is one of our ROM folders (#705).
        if not _destination_allowed(
            destination_path, _allowed_roots(client, client._headers["X-Device-ID"]), kind == "rom-folder"
        ):
            raise ValueError(
                f"destination {destination_path!r} is not inside a ROM folder configured on this device; "
                "set up the console's folders in EmuSync first"
            )
        if kind == "rom-folder":
            folder = os.path.dirname(destination_path)
            # Only the PARENT (the shared console root) needs to exist ahead
            # of time, for the tempfile below — _write_memcard creates
            # `folder` itself. Pre-creating `folder` here would make it look
            # like an existing (empty) folder on a first-ever sync, so
            # _write_memcard's own backup-before-extract step would back up
            # nothing into a useless <folder>.bak every single time.
            os.makedirs(os.path.dirname(folder), exist_ok=True)
            # dir=parent-of-folder: same filesystem as the actual game
            # library (not the system temp dir, which can be a much smaller
            # partition — e.g. Steam Deck's root vs. its games drive), and
            # outside `folder` itself so it's never swept into _write_memcard's
            # own backup-then-extract of that folder.
            tmp = tempfile.NamedTemporaryFile(suffix=".tar", delete=False, dir=os.path.dirname(folder))
            tmp.close()
            try:
                client.download_transfer(transfer_id, tmp.name, expected_hash=sha256)
                log(f"  Extracting into {folder}...")
                data = Path(tmp.name).read_bytes()
                if data.startswith(_ENVELOPE_MAGIC):
                    _write_memcard(Path(folder), data)  # CLI send: manifest blob (#739)
                else:
                    # GUI rom:push sends a bare `tar -cf`; rom-folder is a tar by
                    # contract, so it is extracted as one, never sniffed (#738).
                    _write_memcard_tar_bytes(Path(folder), data)
            finally:
                os.unlink(tmp.name)
        else:
            client.download_transfer(transfer_id, destination_path, expected_hash=sha256)
        client.complete_transfer(transfer_id)
        log(f"  Saved to {destination_path}")
    except Exception as e:
        log(f"  Failed to receive {game_name}: {e}")
        try:
            client.complete_transfer(transfer_id, status="failed")
        except Exception:
            pass
        return False

    # Organise ROM into a per-game subfolder if it sits directly in the
    # destination folder.  Convention: roms/GameName/GameName.gba
    # Skipped for kind='rom-folder' — the folder is already organized (it's
    # exactly the folder the sender had), and a single .nsp among update/DLC
    # siblings would make an unrelated file its own subfolder incorrectly.
    scan_root = os.path.dirname(destination_path)
    if kind != "rom-folder":
        rom_stem = os.path.splitext(os.path.basename(destination_path))[0]
        if os.path.basename(scan_root) != rom_stem:
            subfolder = os.path.join(scan_root, rom_stem)
            os.makedirs(subfolder, exist_ok=True)
            new_path = os.path.join(subfolder, os.path.basename(destination_path))
            os.rename(destination_path, new_path)
            destination_path = new_path
            scan_root = subfolder
            log(f"  Organised into {subfolder}/")

    # Auto-register the game on this device
    try:
        save_path = ""
        launch_command = ""
        state_path = ""

        # Copy save/launch/state patterns from another game of the same console on this device
        my_games = client.list_my_game_devices()
        if console:
            ref = next(
                (g for g in my_games if g.get("console") == console and g.get("rom_path") and g["slug"] != slug),
                None,
            )
            if ref and ref.get("launch_command"):
                launch_command = ref["launch_command"].replace(ref["rom_path"], destination_path)
            # A folder transfer (Switch) has no filename-based saves: left blank,
            # the next play on this device learns this game's own folder (#441).
            if ref and kind != "rom-folder":
                old_stem = os.path.splitext(os.path.basename(ref["rom_path"]))[0]
                new_stem = os.path.splitext(os.path.basename(destination_path))[0]
                # A shared card/state folder belongs to the whole console, so it is
                # copied as it is; anything else must name the other game's ROM (#765).
                ref_save, ref_state = ref.get("save_path") or "", ref.get("state_path") or ""
                save_path = (ref_save if console in _SHARED_MEMCARD_CONSOLES
                             else _derive_game_path(ref_save, old_stem, new_stem))
                state_path = (ref_state if console in _SHARED_STATE_CONSOLES
                              else _derive_game_path(ref_state, old_stem, new_stem))

        # Received again for a game already set up here: its own paths win (#765).
        own = next((g for g in my_games if g["slug"] == slug), {})
        save_path = own.get("save_path") or save_path
        state_path = own.get("state_path") or state_path

        client.set_game_device(slug, GameDeviceConfig(
            rom_path=destination_path,
            save_path=save_path,
            launch_command=launch_command,
            state_path=state_path,
            rom_folder_path=scan_root,
        ))
        log(f"  Registered '{game_name}' in game list")
    except Exception as e:
        log(f"  Warning: could not register game: {e}")

    return True


def _handle_network_upload(client: "SyncClient", pull_request_id: str, slug: str, game_name: str, log=click.echo) -> bool:
    """Fulfill a network-upload request (#660): copy this device's local ROM to its
    console's network drive. ROMs over ``network_upload_auto_max_mb`` stay pending so
    the GUI can ask the user (their prompt calls ``rom fulfill-network-upload``)."""
    cfg = cfg_module.load()
    try:
        gd = client.get_game_device(slug)
        if gd and gd.rom_path and os.path.getsize(gd.rom_path) > cfg.network_upload_auto_max_mb * 1024 * 1024:
            log(f"  '{game_name}' is over {cfg.network_upload_auto_max_mb} MB; waiting for approval in the GUI")
            return False
        log(f"  Uploading '{game_name}' to the network drive...")
        netrom.upload_to_network(client, cfg.device_id, slug)
        client.complete_pull_request(pull_request_id, status="fulfilled")
        return True
    except netrom.ShareUnavailable as e:
        log(f"  Network drive not available for '{game_name}' ({e}); will retry next start")
        return False
    except Exception as e:
        log(f"  Failed to upload '{game_name}' to the network drive: {e}")
        try:
            client.complete_pull_request(pull_request_id, status="failed")
        except Exception:
            pass
        return False


def _handle_pull_request(
    client: "SyncClient",
    pull_request_id: str,
    slug: str,
    to_device_id: str,
    destination_path: str,
    game_name: str,
    log=click.echo,
    kind: str = "rom",
) -> bool:
    """Fulfill a pull request: upload local ROM to server staging for the
    requester. kind='rom-folder' (#441): tar up this device's whole game
    folder instead of uploading just the ROM file — symmetric with the
    push-side folder-sync in cli/transfer.py's push_rom."""
    tmp_tar_path: str | None = None
    if kind == "network-upload":
        return _handle_network_upload(client, pull_request_id, slug, game_name, log)
    try:
        my_games = client.list_my_game_devices()
        game_cfg = next((g for g in my_games if g["slug"] == slug and g.get("rom_path")), None)
        if not game_cfg:
            log(f"  Cannot fulfill pull for '{game_name}': no ROM configured on this device")
            client.complete_pull_request(pull_request_id, status="failed")
            return False

        rom_path = game_cfg["rom_path"]
        # path_is_reachable (not os.path.isfile) so a hung NAS mount can't freeze
        # the sync-daemon thread fulfilling this pull request (issue #255).
        if not netrom.path_is_reachable(rom_path):
            log(f"  Cannot fulfill pull for '{game_name}': ROM file not reachable at {rom_path}")
            client.complete_pull_request(pull_request_id, status="failed")
            return False

        log(f"  Fulfilling pull request for '{game_name}'...")
        upload_path = rom_path
        if kind == "rom-folder":
            # See push_rom's identical comment: dir=parent-of-the-game-folder
            # keeps this on the same filesystem as game storage (not a
            # possibly much smaller system temp partition), and outside the
            # game folder itself so memcard_bytes doesn't archive the tar
            # into itself while it's still being written.
            game_folder = os.path.dirname(rom_path)
            log(f"  Packing {os.path.basename(game_folder)}...")
            tmp = tempfile.NamedTemporaryFile(suffix=".tar", delete=False, dir=os.path.dirname(game_folder))
            tmp.write(memcard_bytes(Path(game_folder)))
            tmp.close()
            tmp_tar_path = upload_path = tmp.name
        client.create_rom_transfer(slug, to_device_id, destination_path, upload_path, kind=kind)
        client.complete_pull_request(pull_request_id, status="fulfilled")
        log(f"  Sent '{game_name}' to requesting device")
        return True
    except Exception as e:
        log(f"  Failed to fulfill pull for '{game_name}': {e}")
        try:
            client.complete_pull_request(pull_request_id, status="failed")
        except Exception:
            pass
        return False
    finally:
        if tmp_tar_path:
            os.unlink(tmp_tar_path)


_RECONNECT_SECONDS = 5


def _drain_pending(client: "SyncClient", log, stopping, left_pending: set[str]) -> None:
    """Handle every transfer and pull request the server lists as pending for this device.

    Stream events only trigger this; the items always come from the server's list,
    which drops an item once it is handled, so an event for an item that was already
    fetched does nothing (#767). *left_pending* holds network-upload requests that
    stay pending after one attempt (waiting for approval in the GUI, or the share is
    not mounted); they are not tried again until the daemon restarts."""
    try:
        pending = client.list_pending_transfers()
        if pending:
            log(f"Picking up {len(pending)} queued transfer(s)...")
        for t in pending:
            if stopping():
                return
            _receive_transfer(client, t["id"], t["destination_path"],
                              t["slug"], t.get("console", ""), t.get("game_name", t["slug"]), log,
                              sha256=t.get("sha256"), kind=t.get("kind", "rom"))
    except httpx.HTTPStatusError as e:  # a lost connection goes to the caller's reconnect
        log(f"Warning: could not check pending transfers: {e}")

    try:
        pull_requests = [pr for pr in client.list_pending_pull_requests() if pr["id"] not in left_pending]
        if pull_requests:
            log(f"Fulfilling {len(pull_requests)} queued pull request(s)...")
        for pr in pull_requests:
            if stopping():
                return
            done = _handle_pull_request(client, pr["id"], pr["slug"], pr["to_device_id"],
                                        pr["destination_path"], pr.get("game_name", pr["slug"]), log,
                                        kind=pr.get("kind", "rom"))
            if not done and pr.get("kind") == "network-upload":
                left_pending.add(pr["id"])
    except httpx.HTTPStatusError as e:
        log(f"Warning: could not check pending pull requests: {e}")


def _run_transfer_daemon(client: "SyncClient", device_name: str, log=click.echo,
                         shutdown_event=None, watch_cfg=None) -> None:
    """Core daemon loop: hold the SSE connection open and drain pending
    transfers/pull-requests on every (re)connect and queued event.

    If `watch_cfg` is a config with `watch_saves=True`, a background save/state
    watcher thread is started alongside the transfer loop (issue #242).
    """
    import threading
    import time

    def _stopping() -> bool:
        return shutdown_event is not None and shutdown_event.is_set()

    if watch_cfg is not None and getattr(watch_cfg, "watch_saves", False):
        from cli.watch import run_save_watcher
        threading.Thread(
            target=run_save_watcher,
            args=(client, watch_cfg),
            kwargs={"log": log, "shutdown_event": shutdown_event},
            daemon=True,
        ).start()

    log(f"Listening for ROM transfers on {device_name}...")

    left_pending: set[str] = set()
    while not _stopping():
        try:
            # Also before the stream opens: an older server sends no "connected" event.
            _drain_pending(client, log, _stopping, left_pending)
            for event in client.stream_events():
                if _stopping():
                    return
                if event.get("type") in ("connected", "rom_transfer_queued", "rom_pull_requested"):
                    _drain_pending(client, log, _stopping, left_pending)
            reason = "stream closed"
        except KeyboardInterrupt:
            raise
        except Exception as e:
            reason = str(e)
        if _stopping():
            return
        log(f"Connection lost ({reason}). Reconnecting in {_RECONNECT_SECONDS}s...")
        time.sleep(_RECONNECT_SECONDS)


@cli.command("sync-daemon")
def sync_daemon() -> None:
    """Listen for incoming ROM transfers and receive them automatically."""
    cfg = cfg_module.load()
    if not cfg.server_host and not cfg.is_server:
        click.echo("EmuSync is not configured. Run 'emusync device connect' first.", err=True)
        sys.exit(1)

    client = _client(cfg)
    if not client.health():
        click.echo("Cannot reach EmuSync server. Is it running?", err=True)
        sys.exit(1)

    try:
        _run_transfer_daemon(client, cfg.device_name, watch_cfg=cfg)
    except KeyboardInterrupt:
        click.echo("\nStopped.")
