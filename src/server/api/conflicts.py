"""Save-conflict records for the GUI Conflicts panel (issue #243).

`emusync run` reports an auto-resolved divergence here; the renderer lists open
conflicts and dismisses them once handled. Recovery itself reuses the existing
save history/restore routes — these endpoints only track that a conflict happened.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from ._core import _auth, _get_store, _print_activity, _device_label, _game_label

router = APIRouter()


class ConflictReport(BaseModel):
    winner_device_id: str = ""
    loser_device_id: str = ""
    winner_hash: str = ""
    loser_hash: str = ""


@router.post("/games/{slug}/conflicts")
def report_conflict(slug: str, req: ConflictReport, device_id: str = Depends(_auth)) -> dict:
    store = _get_store()
    if not store.get_game(slug):
        raise HTTPException(status_code=404, detail="Game not found")
    rec = store.add_conflict(
        store.save_owner(slug), req.winner_device_id, req.loser_device_id, req.winner_hash, req.loser_hash,
    )
    _print_activity(f"save conflict on {_game_label(slug)} resolved (reported by {_device_label(device_id)})")
    return {"id": rec["id"], "resolved_at": rec["resolved_at"]}


@router.post("/consoles/{console_key}/conflicts")
def report_console_conflict(console_key: str, req: ConflictReport, device_id: str = Depends(_auth)) -> dict:
    """Console-key equivalent of report_conflict for a shared-memcard console's
    card (#482) — no game row to check, console_key is just a string."""
    rec = _get_store().add_console_conflict(
        console_key, req.winner_device_id, req.loser_device_id, req.winner_hash, req.loser_hash,
    )
    _print_activity(f"save conflict on {console_key} memory card resolved (reported by {_device_label(device_id)})")
    return {"id": rec["id"], "resolved_at": rec["resolved_at"]}


@router.get("/conflicts")
def list_conflicts(device_id: str = Depends(_auth)) -> list[dict]:
    """All open (un-dismissed) conflicts across games AND shared-memcard
    consoles, newest first (#482)."""
    return _get_store().list_open_conflicts()


@router.post("/conflicts/{conflict_id}/dismiss")
def dismiss_conflict(conflict_id: str, device_id: str = Depends(_auth)) -> dict:
    if not _get_store().dismiss_conflict(conflict_id):
        raise HTTPException(status_code=404, detail="Conflict not found or already dismissed")
    return {"ok": True}


def _check_conflict(kind: str, slug: str, local_hash: str, device_id: str) -> dict:
    """Divergence info the GUI uses for a side-by-side conflict modal (#579).

    A true divergence = BOTH sides moved past this device's sync baseline and
    differ (same logic as ``cli/run_reconcile.py``). *kind* is "save" or "state"."""
    store = _get_store()
    if not store.get_game(slug):
        raise HTTPException(status_code=404, detail="Game not found")
    owner = store.save_owner(slug)  # shared save group (#756)
    meta = getattr(store, f"get_{kind}_meta")(owner)
    baseline = getattr(store, f"get_{kind}_sync_baseline")(owner, device_id) or {}
    base = baseline.get("hash")
    if not meta or local_hash in (base, meta.hash) or meta.hash == base:
        return {"diverged": False}
    return {
        "diverged": True,
        "local_hash": local_hash,
        "server_hash": meta.hash,
        "server_pushed_at": meta.pushed_at,
        "baseline_hash": base,
        "baseline_synced_at": baseline.get("synced_at"),
    }


@router.get("/games/{slug}/conflicts/check")
def check_save_conflict(slug: str, local_hash: str = Query(), device_id: str = Depends(_auth)) -> dict:
    """Whether the local save hash diverges from the server's (#579)."""
    return _check_conflict("save", slug, local_hash, device_id)


@router.get("/games/{slug}/state/conflicts/check")
def check_state_conflict(slug: str, local_hash: str = Query(), device_id: str = Depends(_auth)) -> dict:
    """Same for states (#762)."""
    return _check_conflict("state", slug, local_hash, device_id)
