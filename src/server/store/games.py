"""Game CRUD (`games`) and per-device game configuration (`game_devices`)."""
from __future__ import annotations

import hashlib
import re
from typing import Optional

from server.store.locks import _lock_cutoff
from server.store.models import Game, GameDevice


def rom_basename(path: str) -> str:
    """Casefolded last path segment, splitting on both / and \\ (#731)."""
    return path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1].casefold()


def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def title_slug(name: str) -> str:
    """Slug for a title; one without Latin letters or digits gets a stable hash (#763)."""
    return _slugify(name) or "game-" + hashlib.sha256(name.casefold().encode()).hexdigest()[:8]


def _game(row) -> Game:
    """Row to Game; SQLite stores `favorite` as 0/1."""
    return Game(**{**dict(row), "favorite": bool(row["favorite"])})


class GameMixin:
    """Operates on `self._conn`; mixed into Store."""

    def add_game(self, slug: str, name: str, console: str = "", switch_title_id: str = "") -> Game:
        """Create a game, or return the one already stored for this title and console.

        *slug* is the title's (`title_slug`). A title already used on another console
        gets `<slug>--<console>`, then `-2`, `-3`... A title never yields a double
        hyphen, so these can't be mistaken for another title's slug (#763). Without a
        console the plain slug decides, whatever its console."""
        own = f"{slug}--{_slugify(console) or 'other'}"
        candidates = [slug] if not console else [slug, own]
        # An existing match first: the plain slug may have become free since.
        for candidate in candidates:
            game = self.get_game(candidate)
            if game and (not console or game.console.casefold() == console.casefold()):
                return game
        n = 1
        while True:
            cur = self._conn.execute(
                "INSERT OR IGNORE INTO games (slug, name, console, switch_title_id) VALUES (?, ?, ?, ?)",
                (candidates[0], name, console, switch_title_id),
            )
            self._conn.commit()
            game = self.get_game(candidates[0])
            if game and (cur.rowcount or not console or game.console.casefold() == console.casefold()):
                return game
            if len(candidates) > 1:
                candidates.pop(0)
            else:
                n += 1
                candidates = [f"{own}-{n}"]

    def update_game_name(self, slug: str, name: str) -> None:
        """Rename a game without touching its saves, locks, or device config."""
        self._conn.execute(
            "UPDATE games SET name = ? WHERE slug = ?", (name, slug)
        )
        self._conn.commit()

    def update_game_console(self, slug: str, console: str) -> None:
        """Update the console type for a game."""
        self._conn.execute(
            "UPDATE games SET console = ? WHERE slug = ?", (console, slug)
        )
        self._conn.commit()

    def update_game_sgdb_id(self, slug: str, sgdb_game_id: Optional[int]) -> None:
        """Remember a manually-picked SteamGridDB game match (issue #325), shared
        across every device via this same server-side row."""
        self._conn.execute(
            "UPDATE games SET sgdb_game_id = ? WHERE slug = ?", (sgdb_game_id, slug)
        )
        self._conn.commit()

    def update_game_switch_title_id(self, slug: str, switch_title_id: str) -> None:
        """Backfill a Switch game's title ID (issue #443) — e.g. a game imported
        before this field existed, or on a device whose ROM filename didn't
        carry the bracketed tag at import time. Shared across every device via
        this same server-side row, like sgdb_game_id above."""
        self._conn.execute(
            "UPDATE games SET switch_title_id = ? WHERE slug = ?", (switch_title_id, slug)
        )
        self._conn.commit()

    def set_game_favorite(self, slug: str, favorite: bool) -> None:
        """Star or unstar a game; one flag shared by every device (#755)."""
        self._conn.execute(
            "UPDATE games SET favorite = ? WHERE slug = ?", (1 if favorite else 0, slug)
        )
        self._conn.commit()

    def remove_game(self, slug: str) -> None:
        # A group root hands its shared save to a member first, or the members'
        # save rows would cascade away with it (#756).
        if self._conn.execute("SELECT 1 FROM games WHERE save_owner = ?", (slug,)).fetchone():
            self.unlink_save(slug)
        # Drop on-disk save/state blobs first; the rows go via FK cascade, but the
        # files would otherwise be orphaned (issue #239).
        self.delete_blobs_for_game(slug)
        self._conn.execute("DELETE FROM games WHERE slug = ?", (slug,))
        self._conn.commit()

    def list_games(self) -> list[Game]:
        rows = self._conn.execute(
            "SELECT slug, name, console, sgdb_game_id, switch_title_id, favorite, save_owner FROM games"
        ).fetchall()
        return [_game(r) for r in rows]

    def save_owner(self, slug: str) -> str:
        """The slug whose save/state timeline, lock and conflicts *slug* uses:
        its group root when linked, else itself (#756). Groups are flat."""
        row = self._conn.execute("SELECT save_owner FROM games WHERE slug = ?", (slug,)).fetchone()
        return (row["save_owner"] if row else "") or slug

    def get_game(self, slug: str) -> Optional[Game]:
        row = self._conn.execute(
            "SELECT slug, name, console, sgdb_game_id, switch_title_id, favorite, save_owner FROM games WHERE slug = ?", (slug,)
        ).fetchone()
        return _game(row) if row else None


class GameDeviceMixin:
    """Operates on `self._conn`; mixed into Store."""

    def set_game_device(self, gd: GameDevice) -> None:
        self._conn.execute(
            """INSERT OR REPLACE INTO game_devices
               (game_slug, device_id, rom_path, save_path, launch_command, state_path, rom_folder_path,
                rom_source, rom_rel_path, local_rom_path, rom_sha256, rom_size)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (gd.game_slug, gd.device_id, gd.rom_path, gd.save_path, gd.launch_command,
             gd.state_path, gd.rom_folder_path, gd.rom_source, gd.rom_rel_path,
             gd.local_rom_path, gd.rom_sha256, gd.rom_size),
        )
        self._conn.commit()

    def get_game_device(self, game_slug: str, device_id: str) -> Optional[GameDevice]:
        row = self._conn.execute(
            """SELECT game_slug, device_id, rom_path, save_path, launch_command, state_path,
                      rom_folder_path, rom_source, rom_rel_path, local_rom_path, rom_sha256, rom_size
               FROM game_devices WHERE game_slug = ? AND device_id = ?""",
            (game_slug, device_id),
        ).fetchone()
        return GameDevice(**dict(row)) if row else None

    def remove_game_device(self, game_slug: str, device_id: str) -> None:
        """Unlink a game from one device only (issue #343) — the game itself,
        its saves/states, and every other device's config are untouched."""
        self._conn.execute(
            "DELETE FROM game_devices WHERE game_slug = ? AND device_id = ?",
            (game_slug, device_id),
        )
        self._conn.commit()

    def list_devices_for_game(self, game_slug: str) -> list[dict]:
        rows = self._conn.execute(
            """SELECT d.id, d.name, gd.rom_path, gd.save_path, gd.state_path, gd.rom_folder_path
               FROM game_devices gd
               JOIN devices d ON d.id = gd.device_id
               WHERE gd.game_slug = ?
               ORDER BY d.name""",
            (game_slug,),
        ).fetchall()
        return [
            {
                "id": row["id"],
                "name": row["name"],
                "rom_path": row["rom_path"],
                "save_path": row["save_path"],
                "state_path": row["state_path"],
                "rom_folder_path": row["rom_folder_path"],
            }
            for row in rows
        ]

    def get_network_source_for_game(self, game_slug: str) -> Optional[dict]:
        """A network-sourced config for *game_slug* on any device (issue #270).

        Lets a device that doesn't have the game set up reach the same NAS: it
        joins the returned ``rom_rel_path`` to its own mount root. Returns the
        most recently-updated network row's portable bits (rel-path, console,
        a launch-command template + the source device's rom/save/state paths so
        the receiver can rewrite them, and ``share_id``: the source console's
        network share ID (#644, #660), blank when unregistered), or None if no device has it on a share.
        """
        row = self._conn.execute(
            """SELECT g.console, gd.device_id, d.name AS device_name,
                      gd.rom_path, gd.rom_rel_path, gd.launch_command,
                      gd.save_path, gd.state_path, gd.rom_folder_path,
                      COALESCE((SELECT MAX(c.network_share_id) FROM consoles c
                                 WHERE c.device_id = gd.device_id AND c.console_name = g.console), '') AS share_id
               FROM game_devices gd
               JOIN games g   ON g.slug = gd.game_slug
               JOIN devices d ON d.id = gd.device_id
               WHERE gd.game_slug = ? AND gd.rom_source = 'network'
                     AND gd.rom_rel_path != ''
               ORDER BY gd.rowid DESC LIMIT 1""",
            (game_slug,),
        ).fetchone()
        return dict(row) if row else None

    def find_game_by_rom(self, console: str, filename: str, size: int) -> Optional[str]:
        """Slug of an existing game on *console* whose ROM on any device has the
        same casefolded basename and size (#731), or None. Size 0 never matches.
        Among several (pre-existing duplicates) the oldest game wins."""
        if not filename or not size or size <= 0:
            return None
        want = rom_basename(filename)
        rows = self._conn.execute(
            """SELECT g.slug, gd.rom_path, gd.rom_rel_path, gd.local_rom_path
               FROM game_devices gd JOIN games g ON g.slug = gd.game_slug
               WHERE g.console = ? AND gd.rom_size = ?
               ORDER BY g.rowid""",
            (console, size),
        ).fetchall()
        for r in rows:
            if want in {rom_basename(r[k]) for k in ("rom_path", "rom_rel_path", "local_rom_path") if r[k]}:
                return r["slug"]
        return None

    def network_link_candidates(self, device_id: str) -> list[dict]:
        """Network-drive games *device_id* can link itself (issue #729).

        A game qualifies when another device has it network-sourced with a
        ``rom_rel_path``, that device's console for the game carries the same
        non-blank ``network_share_id`` as one of *device_id*'s consoles (which
        has a ``device_network_folder``), and *device_id* has no config for it.
        ``mount_root`` is *device_id*'s own network folder for that share. One
        row per game, from the most recently written source row (SQLite takes
        the bare columns from the MAX(gd.rowid) row).
        """
        rows = self._conn.execute(
            """SELECT g.slug, g.console, gd.rom_path, gd.rom_rel_path, gd.launch_command,
                      gd.save_path, gd.state_path, src.network_share_id AS share_id,
                      mine.device_network_folder AS mount_root, gd.rom_size, MAX(gd.rowid) AS _r
               FROM game_devices gd
               JOIN games g       ON g.slug = gd.game_slug
               JOIN consoles src  ON src.device_id = gd.device_id AND src.console_name = g.console
                                 AND src.network_share_id != ''
               JOIN consoles mine ON mine.device_id = ? AND mine.console_name = g.console
                                 AND mine.network_share_id = src.network_share_id
                                 AND mine.device_network_folder != ''
               WHERE gd.rom_source = 'network' AND gd.rom_rel_path != '' AND gd.device_id != ?
                     AND NOT EXISTS (SELECT 1 FROM game_devices x
                                      WHERE x.game_slug = g.slug AND x.device_id = ?)
               GROUP BY g.slug
               ORDER BY g.slug""",
            (device_id, device_id, device_id),
        ).fetchall()
        exact = [{**{k: r[k] for k in r.keys() if k != "_r"}, "match": "exact"} for r in rows]
        # Fuzzy (#731): the share ID doesn't prove it's the same drive, but the
        # client can look for the same filename + size under its own mount and
        # ask the user. Needs a known size; never auto-linked.
        fuzzy = self._conn.execute(
            """SELECT g.slug, g.console, gd.rom_path, gd.rom_rel_path, gd.launch_command,
                      gd.save_path, gd.state_path, '' AS share_id,
                      mine.device_network_folder AS mount_root, gd.rom_size, MAX(gd.rowid) AS _r
               FROM game_devices gd
               JOIN games g       ON g.slug = gd.game_slug
               JOIN consoles mine ON mine.device_id = ? AND mine.console_name = g.console
                                 AND mine.device_network_folder != ''
               WHERE gd.rom_source = 'network' AND gd.rom_rel_path != '' AND gd.rom_size > 0
                     AND gd.device_id != ?
                     AND NOT EXISTS (SELECT 1 FROM game_devices x
                                      WHERE x.game_slug = g.slug AND x.device_id = ?)
               GROUP BY g.slug
               ORDER BY g.slug""",
            (device_id, device_id, device_id),
        ).fetchall()
        seen = {c["slug"] for c in exact}
        exact += [{**{k: r[k] for k in r.keys() if k != "_r"}, "match": "fuzzy"}
                  for r in fuzzy if r["slug"] not in seen]
        for c in exact:
            c["filename"] = c["rom_rel_path"].replace("\\", "/").rsplit("/", 1)[-1]
        return exact

    def games_overview(self, device_id: str) -> list[dict]:
        """Everything the game list needs for one device, in a single query.

        Collapses the renderer's old per-game fan-out (getSaveMeta + getLock +
        getGameDevice for every game) into one round-trip. `locks` (PK game_slug)
        and `game_devices` (PK (slug, device_id), filtered to this device) each
        match at most one row per game, so those LEFT JOINs never fan out. `saves`
        does NOT — it keeps history (many generations per game, issue #7), so
        joining it would emit one row per generation and duplicate the game in the
        list once a game has been played more than once (issue #249). The only
        column needed from it is `last_push`, so it's a correlated subquery picking
        the newest generation (rowid DESC = the current blob, matching blobs.py).
        """
        rows = self._conn.execute(
            """SELECT g.slug, g.name, g.console, g.favorite, g.save_owner,
                      l.device_id      AS lock_device_id,
                      (SELECT s.pushed_at FROM saves s
                         WHERE s.game_slug = COALESCE(NULLIF(g.save_owner, ''), g.slug)
                         ORDER BY s.rowid DESC LIMIT 1) AS last_push,
                      gd.rom_path, gd.save_path, gd.state_path,
                      gd.launch_command, gd.rom_folder_path,
                      gd.rom_source, gd.rom_rel_path, gd.local_rom_path, gd.rom_size,
                      (gd.game_slug IS NOT NULL) AS is_local
               FROM games g
               LEFT JOIN locks l        ON l.game_slug = COALESCE(NULLIF(g.save_owner, ''), g.slug) AND l.acquired_at >= ?
               LEFT JOIN game_devices gd ON gd.game_slug = g.slug AND gd.device_id = ?
               ORDER BY g.name""",
            (_lock_cutoff(), device_id),
        ).fetchall()
        result = []
        for r in rows:
            result.append({
                "slug": r["slug"],
                "name": r["name"],
                "console": r["console"],
                "favorite": bool(r["favorite"]),
                "save_owner": r["save_owner"],
                "locked": r["lock_device_id"] is not None,
                "lock_device_id": r["lock_device_id"],
                "last_push": r["last_push"],
                "is_local": bool(r["is_local"]),
                "rom_path": r["rom_path"] or "",
                "save_path": r["save_path"] or "",
                "state_path": r["state_path"] or "",
                "launch_command": r["launch_command"] or "",
                "rom_folder_path": r["rom_folder_path"] or "",
                "rom_source": r["rom_source"] or "local",
                "rom_rel_path": r["rom_rel_path"] or "",
                "local_rom_path": r["local_rom_path"] or "",
                "rom_size": r["rom_size"] or 0,
            })
        return result

    def list_game_devices_for_device(self, device_id: str) -> list[dict]:
        rows = self._conn.execute(
            """SELECT g.slug, g.name, g.console, gd.rom_path, gd.save_path,
                      gd.launch_command, gd.state_path, gd.rom_folder_path,
                      gd.rom_source, gd.rom_rel_path, gd.local_rom_path, gd.rom_size
               FROM game_devices gd
               JOIN games g ON g.slug = gd.game_slug
               WHERE gd.device_id = ?
               ORDER BY g.name""",
            (device_id,),
        ).fetchall()
        return [dict(r) for r in rows]
