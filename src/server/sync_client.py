from __future__ import annotations

import os
import shutil
import tarfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Iterator

import httpx

from server.protocol import PROTOCOL_VERSION, UNVERSIONED, mismatch_message

# Whole-blob save/state/memcard/mod transfers: short connect, generous read/write
# so big saves on slow links don't fail at 30s (#699). Health/lock stay short.
_TRANSFER_TIMEOUT = httpx.Timeout(10, read=600, write=600)
# The event stream sends a keepalive every 30 s; three missed ones mean the
# connection died without closing (suspend, Wi-Fi loss) (#775).
_STREAM_TIMEOUT = httpx.Timeout(10.0, read=90.0)


# ── transfer envelope (#478) / manifest format (#739) ──────────────────────────
# Every blob carries a declared-format header; since #739 the only format clients
# read or write is 3 (manifest tar), implemented in server/blob_tree.py. Formats
# 0-2 survive only for the server's one-time conversions (v36 sniffing, v38).
from server.blob_tree import (  # noqa: E402,F401  (re-exported for callers/tests)
    _ENVELOPE_HEADER_LEN, _ENVELOPE_MAGIC, _FMT_RAW, _FMT_TAR, _FMT_TARGZ, _FMT_TREE,
    _FILE_MEMBER, _extract_tar_to_tmp, _pack_envelope, _safe_extract_tar, _unpack_envelope,
    blob_kind, content_hash, extract_tree, local_manifest, manifest_hash, manifest_size, pack_tree,
)


def _open_blob(data: bytes, parent: Path) -> tuple[str, Path, Optional[bytes]]:
    """Verify and extract a pulled blob (#739) next to its target. Returns
    (kind, tmp_dir, file_bytes): file_bytes is the content for a ``file`` blob,
    None for a ``dir`` (whose tree is tmp_dir). The caller removes tmp_dir. Raises
    ValueError for an old or corrupt blob (update the server first)."""
    kind, tmp = extract_tree(data, parent)
    if kind == "dir":
        return kind, tmp, None
    try:
        return kind, tmp, (tmp / _FILE_MEMBER).read_bytes()
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def _legacy_format(f, states: bool) -> int:
    """Envelope format for a pre-#478 un-enveloped blob read from seekable binary
    file *f*, sniffed once (#738). Server-side only (v36 conversion and old-client
    uploads); clients never sniff. Mirrors the retired client fallbacks: states
    were tar.gz or a raw file; saves/cards/mods a tar (any compression) or raw. A
    raw save that happens to parse as a tar is a tar, as the old fallback had it.
    Streams: tar headers are read from *f*, never the whole blob into memory."""
    f.seek(0)
    gz = f.read(2) == b"\x1f\x8b"
    f.seek(0)
    try:
        with tarfile.open(fileobj=f, mode="r:gz" if states else "r:*") as tar:
            tar.getmembers()
    except (tarfile.TarError, EOFError, OSError):
        return _FMT_RAW
    finally:
        f.seek(0)
    return _FMT_TARGZ if gz else _FMT_TAR


def name_prefix_filter(prefix: Optional[str]):
    """`include` for pack_tree/local_manifest: names starting with *prefix*, None = all."""
    return None if prefix is None else (lambda rel: rel.rsplit("/", 1)[-1].startswith(prefix))


def _extract_state_folder(content: bytes, folder: Path) -> None:
    """Overwrite a states folder with a tar.gz archive, keeping a one-generation
    ``.bak`` backup of every file it replaces.

    State pulls must not be destructive: the previous code renamed existing files
    to ``.bak`` and then *deleted* those backups on success, so an overwrite was
    unrecoverable (saves, by contrast, retain a ``.bak``). Here the backups are
    retained. ``os.replace`` overwrites any prior ``.bak`` so only one generation
    is kept and it works on Windows (where ``Path.rename`` errors if the target
    exists). ``.bak`` files are skipped when backing up so they don't recurse.
    """
    folder.mkdir(parents=True, exist_ok=True)
    kind, tmp, raw = _open_blob(content, folder.parent)
    try:
        _backup_state_files(folder)
        if raw is not None:
            (folder / f"{folder.name}.state").write_bytes(raw)
            return
        for src in tmp.rglob("*"):  # file-wise: a subdir may already exist in folder
            if src.is_file():
                dest = folder / src.relative_to(tmp)
                dest.parent.mkdir(parents=True, exist_ok=True)
                os.replace(str(src), str(dest))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _backup_state_files(folder: Path) -> None:
    for existing in list(folder.rglob("*")):  # nested states get a .bak too (#734)
        if existing.is_file() and not existing.name.endswith(".bak"):
            os.replace(str(existing), str(existing) + ".bak")


def _merge_extract_state_folder(content: bytes, folder: Path) -> None:
    """Extract a state tar.gz into *folder*, backing up only the files the archive
    overwrites and leaving every other file untouched.

    Unlike `_extract_state_folder` (which `.bak`s every file first), this is for a
    SHARED states directory — PCSX2's `sstates/`, which holds every PS2 game's
    states — so a pull for one game must not disturb other games' state files
    (issue #294)."""
    if blob_kind(content) == "file":
        # A shared folder has no single canonical filename, so a single-file blob
        # can't be placed safely - ignore it (PS2 states are always folders).
        return
    folder.mkdir(parents=True, exist_ok=True)
    _, tmp, _ = _open_blob(content, folder.parent)
    try:
        for src in tmp.rglob("*"):
            if not src.is_file():
                continue
            dest = folder / src.relative_to(tmp)
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists():  # back up exactly the file being overwritten
                os.replace(str(dest), str(dest) + ".bak")
            os.replace(str(src), str(dest))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@dataclass
class GameDeviceConfig:
    rom_path: str = ""
    save_path: str = ""
    launch_command: str = ""
    state_path: str = ""
    rom_folder_path: str = ""
    # Network-ROM source fields (issue #255); default keeps pre-#255 behaviour.
    rom_source: str = "local"
    rom_rel_path: str = ""
    local_rom_path: str = ""
    rom_sha256: str = ""
    # ROM file size (#731); None = leave the server's stored value alone.
    rom_size: Optional[int] = None
    # Console-level network/local folder config; transient — populates the console row.
    device_network_folder: str = ""
    device_local_folder: str = ""


def memcard_bytes(card_path: Path) -> bytes:
    """A save file or folder (memcard, Switch save, mod, rom folder) as a format-3
    blob (#739). Its hash is ``content_hash(card_path)``; never hash these bytes."""
    return pack_tree(card_path)


def _write_memcard_tar_bytes(card: Path, tar_bytes: bytes) -> None:
    """Extract a tar archive into *card* (a folder-based memcard), backing up
    whatever was there before. Preserves the tar's relative subfolder
    structure — PCSX2 nests each game's saves under its own subfolder (e.g.
    ``GAME1/GAME1``, ``GAME1/icon.sys``), so backing up by basename alone
    collides with the subfolder itself (a directory, not a file) and
    crashes. Extraction goes through ``_safe_extract_tar`` so a member can't
    escape *card* the same way a state archive can't. Raises
    ``tarfile.TarError`` (before any of the above happens) if *tar_bytes*
    isn't actually a tar.
    """
    _swap_folder(card, _extract_tar_to_tmp(tar_bytes, "r:*", card.parent))


def _swap_folder(card: Path, tmp: Path) -> None:
    """Make the extracted folder *tmp* (a sibling temp dir) the card at *card*,
    keeping the previous card (folder or file) as ``<card>.bak``."""
    try:
        bak = card.parent / (card.name + ".bak")
        if card.is_dir():
            if bak.exists():
                shutil.rmtree(bak)
            os.replace(str(card), str(bak))
        elif card.is_file():
            shutil.copy2(card, bak)
            card.unlink()
        os.replace(str(tmp), str(card))
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


class CardFormatMismatch(ValueError):
    """The local save/card is a folder but the server copy is a single file (#718)."""


def _write_memcard_raw_bytes(card: Path, raw: bytes) -> None:
    """Write *raw* to *card* (a file-based memcard), backing up whatever was there.

    Written to a sibling ``.part`` then ``os.replace``d, so a crash mid-write never
    truncates the real save (#734). A directory at *card* raises CardFormatMismatch
    (never a silent no-op reported as a successful pull, #718); `emusync run`
    resolves it as local wins via _reconcile_save."""
    if card.is_dir():
        raise CardFormatMismatch(
            f"local save at {card} is a folder but the server copy is a single file"
        )
    if card.is_file():
        shutil.copy2(card, card.parent / (card.name + ".bak"))
    card.parent.mkdir(parents=True, exist_ok=True)
    part = card.with_name(card.name + ".part")
    try:
        part.write_bytes(raw)
        os.replace(part, card)
    except BaseException:
        part.unlink(missing_ok=True)
        raise


def _write_memcard(card: Path, data: bytes) -> None:
    """Write received memcard bytes to disk — folder-based or file-based,
    dispatched on the blob manifest's kind (#739). The blob is verified before
    anything on disk changes."""
    if blob_kind(data) == "file" and card.is_dir():
        # Checked before extracting: never a silent no-op reported as a pull (#718).
        raise CardFormatMismatch(f"local save at {card} is a folder but the server copy is a single file")
    _, tmp, raw = _open_blob(data, card.parent)
    if raw is None:
        _swap_folder(card, tmp)
        return
    try:
        _write_memcard_raw_bytes(card, raw)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class ProtocolMismatch(httpx.HTTPError):
    """Server and client speak different protocol versions (#770); the message says
    which side to update. An HTTPError so `emusync run`'s offline fallback covers it."""


class SyncClient:
    def __init__(self, host: str, port: int, pin: str, device_id: str, device_name: str) -> None:
        self._base = f"http://{host}:{port}"
        self._headers = {
            **({"Authorization": f"Bearer {pin}"} if pin else {}),
            "X-Device-ID": device_id,
            "X-Device-Name": device_name,
            "X-EmuSync-Protocol": str(PROTOCOL_VERSION),
        }
        self._protocol_ok = False
        # Hooks, so no request from any caller can skip the version check (#770).
        self._client = httpx.Client(headers=self._headers, event_hooks={
            "request": [self._before_request], "response": [self._after_response],
        })

    def close(self) -> None:
        self._client.close()

    def _url(self, path: str) -> str:
        return f"{self._base}{path}"

    def _before_request(self, request: httpx.Request) -> None:
        if not self._protocol_ok and request.url.path != "/health":
            self._check_protocol()

    def _after_response(self, response: httpx.Response) -> None:
        if response.status_code == 426:  # server updated since our check
            self._protocol_ok = False
            response.read()
            raise ProtocolMismatch(response.json()["detail"])

    def _check_protocol(self) -> None:
        """Ask the server for its version; raise ProtocolMismatch if it isn't ours.
        A server that can't be reached raises the plain httpx error instead. Only a
        match is remembered, so a running daemon recovers after an update."""
        r = self._client.get(self._url("/health"), timeout=5)
        r.raise_for_status()
        try:
            version = r.json().get("protocol", UNVERSIONED)
        except (ValueError, AttributeError):  # not a JSON object: no version reported
            version = UNVERSIONED
        if version != PROTOCOL_VERSION:
            raise ProtocolMismatch(mismatch_message(version, PROTOCOL_VERSION))
        self._protocol_ok = True

    def health(self, retries: int = 0, retry_delay: float = 1.5) -> bool:
        """True if the server answers /health; raises ProtocolMismatch if it answers
        with another protocol version (#770).

        *retries* defaults to 0 (single attempt, existing behavior) since most
        callers already loop or just want a quick reachability check. `emusync
        run` passes retries=2: a single missed 5s window there (server briefly
        busy, a wifi blip) used to send the whole play session down the
        offline-only path — no reconcile, no push, no sync until the *next*
        launch — for what's often a one-off hiccup rather than an actually-down
        server (issue #458).
        """
        for attempt in range(retries + 1):
            try:
                self._check_protocol()
                return True
            except ProtocolMismatch:
                raise
            except Exception:
                pass
            if attempt < retries:
                time.sleep(retry_delay)
        return False

    def list_devices(self) -> list[dict]:
        r = self._client.get(self._url("/devices"), timeout=10)
        r.raise_for_status()
        return r.json()

    def games_overview(self) -> list[dict]:
        """Every game with its lock holder and this device's config, in one request."""
        r = self._client.get(self._url("/games/overview"), timeout=10)
        r.raise_for_status()
        return r.json()

    def list_games(self) -> list[dict]:
        r = self._client.get(self._url("/games"), timeout=10)
        r.raise_for_status()
        return r.json()

    def add_game(self, name: str, console: str = "", switch_title_id: str = "",
                 rom_filename: str = "", rom_size: int = 0) -> dict:
        """Create a game, or get back an existing one with the same ROM (#731):
        the result carries ``matched`` (True = existing slug returned)."""
        r = self._client.post(
            self._url("/games"),
            json={"name": name, "console": console, "switch_title_id": switch_title_id,
                  "rom_filename": rom_filename, "rom_size": rom_size},
            timeout=10,
        )
        r.raise_for_status()
        return r.json()

    def get_game(self, slug: str) -> Optional[dict]:
        r = self._client.get(self._url(f"/games/{slug}"), timeout=10)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()

    def update_game(self, slug: str, name: str, switch_title_id: str = "") -> None:
        r = self._client.put(
            self._url(f"/games/{slug}"), json={"name": name, "switch_title_id": switch_title_id}, timeout=10
        )
        r.raise_for_status()

    def remove_game(self, slug: str) -> None:
        r = self._client.delete(self._url(f"/games/{slug}"), timeout=10)
        r.raise_for_status()

    def remove_game_device(self, slug: str) -> None:
        """Unlink a game from this device only (issue #343) — the game itself,
        its saves/states, and every other device's config are untouched."""
        r = self._client.delete(self._url(f"/games/{slug}/device"), timeout=10)
        r.raise_for_status()

    def list_game_devices(self, slug: str) -> list[dict]:
        r = self._client.get(self._url(f"/games/{slug}/devices"), timeout=10)
        r.raise_for_status()
        return r.json()

    def get_game_device(self, slug: str) -> Optional[GameDeviceConfig]:
        r = self._client.get(self._url(f"/games/{slug}/device"), timeout=10)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        d = r.json()
        return GameDeviceConfig(
            rom_path=d.get("rom_path", ""),
            save_path=d.get("save_path", ""),
            launch_command=d.get("launch_command", ""),
            state_path=d.get("state_path", ""),
            rom_folder_path=d.get("rom_folder_path", ""),
            rom_source=d.get("rom_source", "local"),
            rom_rel_path=d.get("rom_rel_path", ""),
            local_rom_path=d.get("local_rom_path", ""),
            rom_sha256=d.get("rom_sha256", ""),
            rom_size=d.get("rom_size", 0),
        )

    def set_game_device(self, slug: str, cfg: GameDeviceConfig) -> None:
        r = self._client.put(
            self._url(f"/games/{slug}/device"),
            json={"rom_path": cfg.rom_path, "save_path": cfg.save_path, "launch_command": cfg.launch_command,
                  "state_path": cfg.state_path, "rom_folder_path": cfg.rom_folder_path,
                  "rom_source": cfg.rom_source, "rom_rel_path": cfg.rom_rel_path,
                  "local_rom_path": cfg.local_rom_path, "rom_sha256": cfg.rom_sha256,
                  "device_network_folder": cfg.device_network_folder,
                  "device_local_folder": cfg.device_local_folder,
                  **({"rom_size": cfg.rom_size} if cfg.rom_size is not None else {})},
            timeout=10,
        )
        r.raise_for_status()

    def list_my_game_devices(self) -> list[dict]:
        """Return all games configured for this device (slug, name, console, rom_path, …)."""
        r = self._client.get(self._url("/game-devices"), timeout=10)
        r.raise_for_status()
        return r.json()

    def get_device_consoles(self, device_id: str) -> list[dict]:
        """Return console configs for a specific device (to find its ROM folders)."""
        r = self._client.get(self._url(f"/devices/{device_id}/consoles"), timeout=10)
        r.raise_for_status()
        return r.json()

    def update_device_console(self, device_id: str, console: dict) -> None:
        """PUT one of this device's console rows back. The route replaces every
        folder field, so pass the full row as read from get_device_consoles (#727)."""
        body = {k: v for k, v in console.items() if k not in ("id", "console_name")}
        r = self._client.put(self._url(f"/devices/{device_id}/consoles/{console['id']}"), json=body, timeout=10)
        r.raise_for_status()

    def create_rom_transfer(
        self, slug: str, to_device_id: str, destination_path: str, rom_path: str, kind: str = "rom"
    ) -> dict:
        """Upload a ROM (or, with kind='rom-folder', a tar of the game's whole
        containing folder — base ROM + any update/DLC files alongside it,
        #441) to the server and queue it for delivery to target device.
        `rom_path` is the local file actually being streamed (the tar itself
        for 'rom-folder')."""
        path = Path(rom_path)
        file_size = path.stat().st_size
        mb_total = file_size / (1024 * 1024)
        transferred = [0]

        def _stream():
            chunk_size = 64 * 1024
            with open(rom_path, "rb") as f:
                while chunk := f.read(chunk_size):
                    transferred[0] += len(chunk)
                    pct = transferred[0] * 100 // file_size
                    mb = transferred[0] / (1024 * 1024)
                    print(f"\r  {mb:.1f} / {mb_total:.1f} MB ({pct}%)", end="", flush=True)
                    yield chunk
            print(flush=True)

        r = self._client.post(
            self._url(f"/games/{slug}/rom-transfer"),
            content=_stream(),
            headers={
                "Content-Type": "application/octet-stream",
                "X-To-Device-ID": to_device_id,
                "X-Destination-Path": destination_path,
                "X-Filename": path.name,
                "X-Transfer-Kind": kind,
            },
            timeout=httpx.Timeout(None),
        )
        r.raise_for_status()
        return r.json()

    def list_pending_transfers(self) -> list[dict]:
        """Return transfers queued for this device that haven't been delivered yet."""
        r = self._client.get(self._url("/rom-transfers/pending"), timeout=10)
        r.raise_for_status()
        return r.json()

    def download_transfer(self, transfer_id: str, destination_path: str, expected_hash: Optional[str] = None) -> None:
        """Stream a staged ROM file to disk at the given destination path.

        Verifies the download against the server-recorded SHA256 (passed in or read
        from the ``X-Rom-Hash`` response header). On mismatch the partial file is
        deleted and ValueError is raised, so a corrupt transfer over flaky Wi-Fi is
        caught instead of landing an unplayable ROM (issue #214).
        """
        import hashlib as _hashlib

        path = Path(destination_path)
        if path.is_dir():
            raise ValueError(
                f"destination_path must be a full file path, not a directory: {destination_path}"
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        # Stream into a sibling .part and only replace the real file once the
        # hash checks out, so a failed transfer never touches an existing ROM (#715).
        part = path.with_name(path.name + ".part")
        hasher = _hashlib.sha256()
        try:
            with self._client.stream(
                "GET",
                self._url(f"/rom-transfers/{transfer_id}/file"),
                timeout=httpx.Timeout(None),
            ) as r:
                r.raise_for_status()
                expected = expected_hash or r.headers.get("X-Rom-Hash")
                total = int(r.headers.get("content-length", 0))
                received = 0
                with open(part, "wb") as f:
                    for chunk in r.iter_bytes(chunk_size=64 * 1024):
                        f.write(chunk)
                        hasher.update(chunk)
                        received += len(chunk)
                        if total:
                            pct = received * 100 // total
                            mb = received / (1024 * 1024)
                            print(f"\r  {mb:.1f} / {total/(1024*1024):.1f} MB ({pct}%)", end="", flush=True)
                print(flush=True)
            if expected and hasher.hexdigest() != expected:
                raise ValueError(
                    f"ROM transfer integrity check failed (expected {expected[:12]}…, got {hasher.hexdigest()[:12]}…)"
                )
            os.replace(part, path)
        except BaseException:
            part.unlink(missing_ok=True)
            raise

    def complete_transfer(self, transfer_id: str, status: str = "completed") -> None:
        r = self._client.put(
            self._url(f"/rom-transfers/{transfer_id}"),
            json={"status": status},
            timeout=10,
        )
        r.raise_for_status()

    def stream_events(self):
        """Generator that yields parsed SSE event dicts. Blocks until disconnected,
        or raises httpx.ReadTimeout when the server goes silent (#775)."""
        import json as _json
        with self._client.stream(
            "GET",
            self._url("/events/stream"),
            timeout=_STREAM_TIMEOUT,
        ) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if line.startswith("data: "):
                    try:
                        yield _json.loads(line[6:])
                    except (ValueError, KeyError):
                        pass

    def pull_save(self, slug: str, save_path: str) -> tuple[bool, Optional[str]]:
        """Write server save to disk. Returns (pulled, server_hash). pulled=False if no save exists.

        Folder-based saves (Dolphin GC/Wii, PPSSPP, PCSX2 memcards) arrive as a
        plain tar archive; file-based saves arrive as raw bytes. _write_memcard
        detects which and handles both (#431)."""
        return self._pull_slot(f"/games/{slug}/save", save_path)

    def push_save(self, slug: str, save_path: str) -> str:
        return self._push_slot(f"/games/{slug}/save", save_path)

    # Save "slot" helpers (#737): a game's save and a console's shared card are the
    # same blob API under a different path prefix (/games/{slug}/save vs
    # /consoles/{key}/memcard), so one implementation serves both.

    def _pull_slot(self, path: str, dest: str) -> tuple[bool, Optional[str]]:
        r = self._client.get(self._url(path), timeout=_TRANSFER_TIMEOUT)
        if r.status_code == 204:
            return False, None
        r.raise_for_status()
        _write_memcard(Path(dest), r.content)
        return True, r.headers.get("X-Save-Hash")

    def _push_slot(self, path: str, src: str, extra_headers: Optional[dict] = None) -> str:
        r = self._client.post(
            self._url(path),
            content=memcard_bytes(Path(src)),
            headers={"Content-Type": "application/octet-stream", **(extra_headers or {})},
            timeout=_TRANSFER_TIMEOUT,
        )
        r.raise_for_status()
        return r.json()["hash"]

    def _get_json_or_none(self, path: str) -> Optional[dict]:
        r = self._client.get(self._url(path), timeout=10)
        if r.status_code == 204:
            return None
        r.raise_for_status()
        return r.json()

    # ── console-scoped shared memory card (issue #295) ──────────────────────────
    # PS2's single card, shared across all the console's games. Mirrors the save
    # methods but keyed by console_key so _reconcile_save works against it. Thin
    # wrappers over the shared slot helpers above (#737).

    def get_console_memcard_meta(self, console_key: str) -> Optional[dict]:
        return self._get_json_or_none(f"/consoles/{console_key}/memcard/meta")

    def pull_console_memcard(self, console_key: str, card_path: str) -> tuple[bool, Optional[str]]:
        """Write the server's shared card to disk (backing up any existing one).
        Folder cards arrive as a tar, file cards as raw bytes; _write_memcard
        handles both."""
        return self._pull_slot(f"/consoles/{console_key}/memcard", card_path)

    def push_console_memcard(self, console_key: str, card_path: str, card_format: str = "") -> str:
        return self._push_slot(f"/consoles/{console_key}/memcard", card_path, {"X-Card-Format": card_format})

    def get_console_save_sync_baseline(self, console_key: str) -> Optional[dict]:
        """The shared-card hash this device last agreed with the server on for
        CONSOLE_KEY, or None if it never has (issue #481)."""
        return self._get_json_or_none(f"/consoles/{console_key}/memcard/sync-baseline")

    # ── communal Switch mod pool (issue #444) ────────────────────────────────────
    # Keyed by title ID, not game slug — shared across every device with the game.

    def list_switch_mods(self, title_id: str) -> list[dict]:
        r = self._client.get(self._url(f"/switch/{title_id}/mods"), timeout=10)
        r.raise_for_status()
        return r.json()

    def push_switch_mod(self, title_id: str, mod_name: str, mod_folder: str) -> bool:
        data = memcard_bytes(Path(mod_folder))
        r = self._client.post(
            self._url(f"/switch/{title_id}/mods/{mod_name}"),
            content=data,
            headers={"Content-Type": "application/octet-stream"},
            timeout=_TRANSFER_TIMEOUT,
        )
        r.raise_for_status()
        return r.json()["added"]

    def pull_switch_mod(self, title_id: str, mod_name: str, dest_folder: str) -> bool:
        r = self._client.get(self._url(f"/switch/{title_id}/mods/{mod_name}"), timeout=_TRANSFER_TIMEOUT)
        if r.status_code == 204:
            return False
        r.raise_for_status()
        _write_memcard(Path(dest_folder), r.content)
        return True

    def pull_state(self, slug: str, state_path: str) -> tuple[bool, Optional[str]]:
        """Write server state to disk. Returns (pulled, server_hash). pulled=False if no state exists."""
        r = self._client.get(self._url(f"/games/{slug}/state"), timeout=_TRANSFER_TIMEOUT)
        if r.status_code == 204:
            return False, None
        r.raise_for_status()
        p = Path(state_path)
        if p.is_dir() or not p.suffix:
            # state_path is the states FOLDER — extract the tar.gz, retaining a
            # .bak of every file it overwrites (non-destructive).
            _extract_state_folder(r.content, p)
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            _, tmp, raw = _open_blob(r.content, p.parent)
            try:
                if raw is None:
                    raise CardFormatMismatch(f"local state at {p} is a file but the server copy is a folder")
                if p.exists():
                    shutil.copy2(p, p.with_suffix(p.suffix + ".bak"))
                p.write_bytes(raw)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        return True, r.headers.get("X-State-Hash")

    def pull_state_merge(self, slug: str, state_path: str) -> tuple[bool, Optional[str]]:
        """Pull state into a SHARED states folder, overwriting only this game's
        files (PCSX2 sstates/, issue #294). Returns (pulled, server_hash)."""
        r = self._client.get(self._url(f"/games/{slug}/state"), timeout=_TRANSFER_TIMEOUT)
        if r.status_code == 204:
            return False, None
        r.raise_for_status()
        _merge_extract_state_folder(r.content, Path(state_path))
        return True, r.headers.get("X-State-Hash")

    def push_state(self, slug: str, state_path: str, name_prefix: Optional[str] = None) -> str:
        # A SHARED states dir (PCSX2 sstates/) packs only files whose name starts
        # with name_prefix, i.e. this game's serial (#294). Subfolders sync too
        # (#734); .bak backups never do.
        data = pack_tree(Path(state_path), name_prefix_filter(name_prefix))
        r = self._client.post(
            self._url(f"/games/{slug}/state"),
            content=data,
            headers={"Content-Type": "application/octet-stream"},
            timeout=_TRANSFER_TIMEOUT,
        )
        r.raise_for_status()
        return r.json()["hash"]

    def acquire_lock(self, slug: str) -> None:
        r = self._client.post(self._url(f"/games/{slug}/lock"), timeout=10)
        if r.status_code == 409:
            raise ValueError(r.json().get("detail", "Game is locked by another device"))
        r.raise_for_status()

    def release_lock(self, slug: str) -> None:
        r = self._client.delete(self._url(f"/games/{slug}/lock"), timeout=10)
        r.raise_for_status()

    def get_lock(self, slug: str) -> dict:
        r = self._client.get(self._url(f"/games/{slug}/lock"), timeout=10)
        r.raise_for_status()
        return r.json()

    def list_device_games(self, device_id: str) -> list[dict]:
        """Return all games configured for a specific device."""
        r = self._client.get(self._url(f"/devices/{device_id}/game-devices"), timeout=10)
        r.raise_for_status()
        return r.json()

    def create_pull_request(self, slug: str, from_device_id: str, destination_path: str, kind: str = "rom") -> dict:
        """Request the source device to push a ROM (or, with kind='rom-folder',
        the game's whole containing folder, #441) to this device via the server."""
        r = self._client.post(
            self._url(f"/games/{slug}/rom-pull-request"),
            json={"from_device_id": from_device_id, "destination_path": destination_path, "kind": kind},
            timeout=10,
        )
        r.raise_for_status()
        return r.json()

    def list_pending_pull_requests(self) -> list[dict]:
        """Return pull requests pending for this device to fulfill (as the source)."""
        r = self._client.get(self._url("/rom-pull-requests/pending"), timeout=10)
        r.raise_for_status()
        return r.json()

    def complete_pull_request(self, pull_request_id: str, status: str = "fulfilled") -> None:
        r = self._client.put(
            self._url(f"/rom-pull-requests/{pull_request_id}"),
            json={"status": status},
            timeout=10,
        )
        r.raise_for_status()

    def get_save_meta(self, slug: str) -> Optional[dict]:
        return self._get_json_or_none(f"/games/{slug}/save/meta")

    def get_save_sync_baseline(self, slug: str) -> Optional[dict]:
        """The save hash this device last agreed with the server on for *slug*,
        or None if it never has (issue #460)."""
        return self._get_json_or_none(f"/games/{slug}/save/sync-baseline")

    def _list_history(self, kind: str, slug: str) -> list[dict]:
        """Return every retained generation of `kind` ('save'/'state') for a game."""
        r = self._client.get(self._url(f"/games/{slug}/{kind}/history"), timeout=10)
        r.raise_for_status()
        return r.json()

    def _restore(self, kind: str, slug: str, version_id: str) -> dict:
        """Make a past generation of `kind` the current one on the server."""
        r = self._client.post(self._url(f"/games/{slug}/{kind}/restore"), json={"version_id": version_id}, timeout=10)
        r.raise_for_status()
        return r.json()

    def report_conflict(self, slug: str, winner_device_id: str, loser_device_id: str,
                        winner_hash: str, loser_hash: str) -> dict:
        """Record an auto-resolved save divergence on the server (issue #243)."""
        return self._post_conflict(f"/games/{slug}/conflicts", winner_device_id, loser_device_id,
                                   winner_hash, loser_hash)

    def report_console_conflict(self, console_key: str, winner_device_id: str, loser_device_id: str,
                                winner_hash: str, loser_hash: str) -> dict:
        """Console-key equivalent of report_conflict for a shared-memcard
        console's card (issue #482)."""
        return self._post_conflict(f"/consoles/{console_key}/conflicts", winner_device_id, loser_device_id,
                                   winner_hash, loser_hash)

    def _post_conflict(self, path: str, winner_device_id: str, loser_device_id: str,
                       winner_hash: str, loser_hash: str) -> dict:
        r = self._client.post(
            self._url(path),
            json={
                "winner_device_id": winner_device_id,
                "loser_device_id": loser_device_id,
                "winner_hash": winner_hash or "",
                "loser_hash": loser_hash or "",
            },
            timeout=10,
        )
        r.raise_for_status()
        return r.json()

    def list_save_history(self, slug: str) -> list[dict]:
        return self._list_history("save", slug)

    def restore_save(self, slug: str, version_id: str) -> dict:
        return self._restore("save", slug, version_id)

    def get_state_meta(self, slug: str) -> Optional[dict]:
        return self._get_json_or_none(f"/games/{slug}/state/meta")

    def get_state_sync_baseline(self, slug: str) -> Optional[dict]:
        """The state hash this device last agreed with the server on (#762)."""
        return self._get_json_or_none(f"/games/{slug}/state/sync-baseline")

    def list_state_history(self, slug: str) -> list[dict]:
        return self._list_history("state", slug)

    def restore_state(self, slug: str, version_id: str) -> dict:
        return self._restore("state", slug, version_id)

    def get_console_defs(self) -> list[dict]:
        """Return all console definitions from server."""
        r = self._client.get(self._url("/console-defs"), timeout=10)
        r.raise_for_status()
        return r.json()

    def get_system_defs(self) -> dict:
        """Return all system definitions from server."""
        r = self._client.get(self._url("/system-defs"), timeout=10)
        r.raise_for_status()
        return r.json()

    def get_console_folder_names(self) -> dict:
        """Return console key → folder name patterns from server."""
        r = self._client.get(self._url("/console-folder-names"), timeout=10)
        r.raise_for_status()
        return r.json()

    def get_standalones(self, console_key: str) -> list[dict]:
        """Return standalone emulators for a console from server."""
        r = self._client.get(self._url(f"/standalones/{console_key}"), timeout=10)
        r.raise_for_status()
        return r.json()
