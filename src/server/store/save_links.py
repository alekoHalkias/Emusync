"""Shared save groups (#756): games whose save/state timeline, lock and
conflicts live under one root game.

`games.save_owner` is '' for a game with its own timeline, else the root's slug.
Groups are flat: a member always points at the root. The API resolves a slug to
its root (`save_owner`) before calling the unchanged blob/lock/baseline methods,
so clients never know about groups and keep writing their own local save path.
Linking and unlinking copy generations between owners with the blob core's own
push helpers, so history, dedupe and pruning behave as for any push.
"""
from __future__ import annotations

from typing import Optional

_TABLES = ("saves", "states")


class SaveLinkMixin:
    """Operates on `self._conn`; mixed into Store."""

    def _members(self, root: str) -> list[str]:
        return [r["slug"] for r in self._conn.execute(
            "SELECT slug FROM games WHERE save_owner = ? ORDER BY name, slug", (root,)
        ).fetchall()]

    def _copy_current(self, table: str, src: str, dst: str) -> Optional[str]:
        """Push *src*'s current generation onto *dst* (deduped like any push).
        Returns the copied hash, or None if *src* has nothing readable."""
        row = self._newest_row(table, src)
        if not row:
            return None
        path = self._blob_path(table, row["id"])
        if not path.exists():
            return None
        return self._push_blob(table, dst, row["device_id"], path.read_bytes()).hash

    def _copy_baselines(self, src: str, dst: str, replace: bool) -> None:
        verb = "INSERT OR REPLACE" if replace else "INSERT OR IGNORE"
        for table in ("save_sync_baseline", "state_sync_baseline"):
            self._conn.execute(
                f"""{verb} INTO {table} (game_slug, device_id, hash, synced_at)
                    SELECT ?, device_id, hash, synced_at FROM {table} WHERE game_slug = ?""",
                (dst, src),
            )

    def _shared_memcard(self, console: str) -> bool:
        row = self._conn.execute(
            "SELECT shared_memcard FROM console_defs WHERE lower(key) = lower(?) OR lower(abbr) = lower(?)",
            (console, console),
        ).fetchone()
        return bool(row and row["shared_memcard"])

    def link_save(self, slug: str, target: str, keep: str = "self") -> None:
        """Join *slug* to *target*'s save group. When both have a current
        generation, *keep* ("self" / "target") picks which stays current; the
        other remains in the group's history. ValueError on an invalid link."""
        game, other = self.get_game(slug), self.get_game(target)
        if not game or not other:
            raise LookupError("Game not found")
        if keep not in ("self", "target"):
            raise ValueError("keep must be 'self' or 'target'")
        root = self.save_owner(target)
        if root == slug:
            raise ValueError("A game cannot share a save with itself")
        if game.save_owner or self._members(slug):
            raise ValueError("Unlink this game's shared save first")
        if (game.console or "").casefold() != (other.console or "").casefold() or not game.console:
            raise ValueError("Only games on the same console can share a save")
        if self._shared_memcard(game.console):
            raise ValueError("This console already shares one memory card across all games")
        for table in _TABLES:
            prior = self._newest_row(table, root)
            self._copy_current(table, slug, root)
            if keep == "target" and prior:
                self._restore_blob(table, root, prior["id"])
        self._copy_baselines(slug, root, replace=False)
        self._conn.execute("UPDATE games SET save_owner = ? WHERE slug = ?", (root, slug))
        self._conn.commit()

    def unlink_save(self, slug: str) -> None:
        """Give *slug* its own timeline again, starting from the group's current
        save/state. A root that leaves hands the group to its first member.
        ValueError if *slug* is in no group."""
        game = self.get_game(slug)
        if not game:
            raise LookupError("Game not found")
        if game.save_owner:
            src, dst, rest = game.save_owner, slug, []
        else:
            members = self._members(slug)
            if not members:
                raise ValueError("This game does not share a save")
            src, dst, rest = slug, members[0], members[1:]
        for table in _TABLES:
            self._copy_current(table, src, dst)
        self._copy_baselines(src, dst, replace=True)
        self._conn.execute("UPDATE games SET save_owner = '' WHERE slug = ?", (dst,))
        for m in rest:
            self._conn.execute("UPDATE games SET save_owner = ? WHERE slug = ?", (dst, m))
        self._conn.commit()
