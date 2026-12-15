"""ROM transfers, ROM pull requests, and the SSE event stream that notifies
devices about both."""
from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path, PurePosixPath
from typing import Any

import asyncio

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse

from ._core import (
    _auth,
    _get_store,
    _print_activity,
    _device_label,
    _game_label,
    get_data_dir,
    _remove_staging_dir,
    _online_devices,
    _presence_lock,
    _device_event_queues,
)

router = APIRouter()

# ponytail: fixed ceiling, make it a Config field if users hit it
_MAX_UPLOAD_BYTES = 64 * 1024**3


# ── rom transfers ─────────────────────────────────────────────────────────────

@router.post("/games/{slug}/rom-transfer")
async def create_rom_transfer(
    slug: str,
    request: Request,
    x_to_device_id: str = Header(None),
    x_destination_path: str = Header(None),
    x_filename: str = Header("rom"),
    x_transfer_kind: str = Header("rom"),
    device_id: str = Depends(_auth),
) -> dict:
    store = _get_store()
    game = store.get_game(slug)
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    if not x_to_device_id:
        raise HTTPException(status_code=400, detail="Missing X-To-Device-ID header")
    data_dir = get_data_dir()
    if not data_dir:
        raise HTTPException(status_code=500, detail="Server data directory not configured")

    devices = store.list_devices()
    if not any(d.id == x_to_device_id for d in devices):
        raise HTTPException(status_code=404, detail="Target device not found")

    transfer_id = str(uuid.uuid4())
    # Reduce the client-supplied name to a basename so it can't escape the staging dir (#691).
    filename = PurePosixPath((x_filename or "rom").replace("\\", "/")).name
    if filename in ("", ".", ".."):
        raise HTTPException(status_code=400, detail="Invalid X-Filename header")
    transfer_subdir = Path(data_dir) / "rom_staging" / transfer_id
    transfer_subdir.mkdir(parents=True, exist_ok=True)
    staged_path = transfer_subdir / filename

    loop = asyncio.get_running_loop()
    hasher = hashlib.sha256()
    size = 0
    try:
        with open(staged_path, "wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > _MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="Upload too large")
                hasher.update(chunk)
                await loop.run_in_executor(None, f.write, chunk)
    except BaseException:
        _remove_staging_dir(str(staged_path))
        raise
    sha256 = hasher.hexdigest()

    store.create_rom_transfer(
        id=transfer_id,
        slug=slug,
        from_device_id=device_id,
        to_device_id=x_to_device_id,
        destination_path=x_destination_path or "",
        staged_file=str(staged_path),
        sha256=sha256,
        kind=x_transfer_kind or "rom",
    )

    target_name = next((d.name for d in devices if d.id == x_to_device_id), x_to_device_id)
    with _presence_lock:
        is_online = x_to_device_id in _online_devices

    # Notify target device via SSE if it has a stream open
    if x_to_device_id in _device_event_queues:
        await _device_event_queues[x_to_device_id].put({
            "type": "rom_transfer_queued",
            "transfer_id": transfer_id,
            "slug": slug,
            "game_name": game.name,
            "console": game.console,
            "destination_path": x_destination_path or "",
            "sha256": sha256,
            "kind": x_transfer_kind or "rom",
        })

    store.log_event("rom_transfer_queued", slug, device_id)
    _print_activity(
        f"ROM pushed: {game.name} from {_device_label(device_id)} → {target_name} (queued)"
    )

    return {"transfer_id": transfer_id, "status": "pending", "target_online": is_online}


# ── rom transfer delivery ─────────────────────────────────────────────────────

@router.get("/rom-transfers/pending")
def list_pending_transfers(device_id: str = Depends(_auth)) -> list[dict]:
    """Return all pending ROM transfers queued for the calling device."""
    store = _get_store()
    transfers = store.list_pending_transfers_for_device(device_id)
    result = []
    for t in transfers:
        game = store.get_game(t.slug)
        result.append({
            "id": t.id,
            "slug": t.slug,
            "destination_path": t.destination_path,
            "queued_at": t.queued_at,
            "console": game.console if game else "",
            "game_name": game.name if game else t.slug,
            "sha256": t.sha256,
            "kind": t.kind,
        })
    return result


@router.get("/rom-transfers/{transfer_id}/file")
def download_transfer_file(transfer_id: str, device_id: str = Depends(_auth)) -> FileResponse:
    """Stream the staged ROM file for a pending transfer."""
    transfer = _get_store().get_rom_transfer(transfer_id)
    if not transfer:
        raise HTTPException(status_code=404, detail="Transfer not found")
    if transfer.to_device_id != device_id:
        raise HTTPException(status_code=403, detail="Not authorized")
    staged = Path(transfer.staged_file)
    if not staged.exists():
        raise HTTPException(status_code=410, detail="Staged file no longer exists")
    _print_activity(f"ROM pulled: {_game_label(transfer.slug)} by {_device_label(device_id)}")
    headers = {"X-Rom-Hash": transfer.sha256} if transfer.sha256 else None
    return FileResponse(str(staged), filename=staged.name, media_type="application/octet-stream", headers=headers)


@router.put("/rom-transfers/{transfer_id}")
def update_transfer(transfer_id: str, request_body: dict, device_id: str = Depends(_auth)) -> dict:
    """Mark a transfer as completed or failed."""
    transfer = _get_store().get_rom_transfer(transfer_id)
    if not transfer:
        raise HTTPException(status_code=404, detail="Transfer not found")
    if transfer.to_device_id != device_id:
        raise HTTPException(status_code=403, detail="Not authorized")
    status = request_body.get("status", "completed")
    if status not in ("completed", "failed"):
        raise HTTPException(status_code=400, detail="status must be 'completed' or 'failed'")
    _get_store().update_transfer_status(transfer_id, status)
    # Transfer is delivered (or dead) — reclaim its staged file.
    _remove_staging_dir(transfer.staged_file)
    return {"ok": True}


# ── rom pull requests ─────────────────────────────────────────────────────────

@router.post("/games/{slug}/rom-pull-request")
async def create_pull_request(
    slug: str,
    request_body: Any = Body(...),
    device_id: str = Depends(_auth),
) -> dict:
    """Request a ROM from another device. The source device uploads it when online."""
    if not isinstance(request_body, dict):
        raise HTTPException(status_code=400, detail="Body must be a JSON object")
    if request_body.get("kind", "rom") not in ("rom", "rom-folder", "network-upload"):
        raise HTTPException(status_code=400, detail="Invalid kind")
    store = _get_store()
    game = store.get_game(slug)
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")

    from_device_id = request_body.get("from_device_id")
    destination_path = request_body.get("destination_path", "")
    if not from_device_id:
        raise HTTPException(status_code=400, detail="Missing from_device_id")

    devices = store.list_devices()
    if not any(d.id == from_device_id for d in devices):
        raise HTTPException(status_code=404, detail="Source device not found")

    kind = request_body.get("kind", "rom")
    if kind == "network-upload":
        # Ask the owner to copy its local-only ROM onto the console's network drive (#660).
        if store.get_network_source_for_game(slug):
            raise HTTPException(status_code=409, detail="This game is already on a network drive")
        gd = store.get_game_device(slug, from_device_id)
        if not gd or gd.rom_source != "local" or not gd.rom_path:
            raise HTTPException(status_code=400, detail="That device has no local ROM for this game")
        existing = store.find_pending_pull_request(slug, from_device_id, kind)
        if existing:
            return {"pull_request_id": existing.id, "status": "pending",
                    "source_online": from_device_id in _online_devices}
    pull_request_id = str(uuid.uuid4())
    store.create_pull_request(
        id=pull_request_id,
        slug=slug,
        from_device_id=from_device_id,
        to_device_id=device_id,
        destination_path=destination_path,
        kind=kind,
    )

    with _presence_lock:
        source_online = from_device_id in _online_devices

    # Notify source device via SSE if it has a stream open
    if from_device_id in _device_event_queues:
        await _device_event_queues[from_device_id].put({
            "type": "rom_pull_requested",
            "pull_request_id": pull_request_id,
            "slug": slug,
            "game_name": game.name,
            "console": game.console,
            "to_device_id": device_id,
            "destination_path": destination_path,
            "kind": kind,
        })

    source_name = next((d.name for d in devices if d.id == from_device_id), from_device_id)
    _print_activity(f"ROM pull requested: {game.name} ← {source_name}")

    return {"pull_request_id": pull_request_id, "status": "pending", "source_online": source_online}


@router.get("/rom-pull-requests/pending")
def list_pending_pull_requests(device_id: str = Depends(_auth)) -> list[dict]:
    """Return pending pull requests where the calling device is the source."""
    store = _get_store()
    requests = store.list_pending_pull_requests_for_device(device_id)
    result = []
    for pr in requests:
        game = store.get_game(pr.slug)
        result.append({
            "id": pr.id,
            "slug": pr.slug,
            "to_device_id": pr.to_device_id,
            "destination_path": pr.destination_path,
            "requested_at": pr.requested_at,
            "console": game.console if game else "",
            "game_name": game.name if game else pr.slug,
            "kind": pr.kind,
        })
    return result


@router.get("/rom-pull-requests/outgoing")
def list_outgoing_pull_requests(device_id: str = Depends(_auth)) -> list[dict]:
    """Requests the calling device made, with their status (#660)."""
    store = _get_store()
    result = []
    for pr in store.list_pull_requests_by_requester(device_id):
        game = store.get_game(pr.slug)
        result.append({
            "id": pr.id, "slug": pr.slug, "game_name": game.name if game else pr.slug,
            "kind": pr.kind, "status": pr.status, "from_device_id": pr.from_device_id,
            "requested_at": pr.requested_at,
        })
    return result


@router.put("/rom-pull-requests/{pull_request_id}")
def update_pull_request(pull_request_id: str, request_body: dict, device_id: str = Depends(_auth)) -> dict:
    """Mark a pull request as fulfilled or failed. Only the source device can update it."""
    pr = _get_store().get_pull_request(pull_request_id)
    if not pr:
        raise HTTPException(status_code=404, detail="Pull request not found")
    if pr.from_device_id != device_id:
        raise HTTPException(status_code=403, detail="Not authorized")
    status = request_body.get("status", "fulfilled")
    if status not in ("fulfilled", "failed"):
        raise HTTPException(status_code=400, detail="status must be 'fulfilled' or 'failed'")
    _get_store().update_pull_request_status(pull_request_id, status)
    return {"ok": True}


# ── SSE event stream ──────────────────────────────────────────────────────────

@router.get("/events/stream")
async def stream_events_sse(device_id: str = Depends(_auth)) -> StreamingResponse:
    """Server-Sent Events stream — delivers real-time notifications to a device."""
    queue: asyncio.Queue = asyncio.Queue()
    old = _device_event_queues.get(device_id)
    if old is not None:
        old.put_nowait(None)  # close the superseded stream (#700)
    _device_event_queues[device_id] = queue
    # First event: nothing queued from here on is missed, so the device fetches
    # whatever is still pending now (#767).
    queue.put_nowait({"type": "connected"})

    async def generator():
        try:
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=30.0)
                    if event is None:
                        return
                    yield f"data: {json.dumps(event)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                except asyncio.CancelledError:
                    return  # server shutting down — close the stream cleanly
        except GeneratorExit:
            pass
        finally:
            if _device_event_queues.get(device_id) is queue:  # not a newer stream's queue (#700)
                del _device_event_queues[device_id]

    return StreamingResponse(generator(), media_type="text/event-stream")
