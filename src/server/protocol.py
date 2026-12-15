"""Sync protocol version (#770): one integer, sent by both sides and compared for equality.

Bump `src/shared/protocol.json` (also read by the GUI) when the sync protocol changes
incompatibly; the server and every client must then be updated together."""
from __future__ import annotations

import json
from pathlib import Path

PROTOCOL_VERSION: int = json.loads(
    (Path(__file__).resolve().parent.parent / "shared" / "protocol.json").read_text(encoding="utf-8")
)["version"]

# What a peer that reports no version speaks (everything released before #770).
UNVERSIONED = 1


def mismatch_message(server: int, client: int) -> str:
    side = "the server" if server < client else "this device"
    return (f"EmuSync versions do not match (server protocol {server}, this device {client}). "
            f"Update EmuSync on {side}. Nothing is synced until then.")
