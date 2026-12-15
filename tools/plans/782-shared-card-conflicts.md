# Plan: #782 Warn when a shared memory card would be replaced

Issue: #782
Branch: feature/782-shared-card-conflicts (built on #781)
PR: none
Status: planned
Fix attempts: 0
Difficulty: 3 (initial 4). Needs plan approval.

## Difficulty change
Initial 4, now 3. It looked hard because shared cards have their own sync path. The code showed that cards and saves
use the same push after a game, which already asks the server for the current version (`cli/run.py`), and that the
conflict warning and Conflicts panel already support cards (#482).
Risk left: the GameCube rule stops an automatic push, so its message must say how to continue.

## Steps
- [ ] 1. After a game, if another device changed the save or card on the server during the session, push as today and report a conflict: notification, log and Conflicts panel. Both versions stay in the history.
  - Files: src/cli/run.py
  - Reuses: the version request already made there, `_warn_save_conflict`
- [ ] 2. GameCube: if this device's card format differs from the server's, `emusync run` neither pulls nor pushes the card, before or after the game. The message says what to do: use the same setting on all devices, or push this device's card by hand.
  - Files: src/cli/run_ps2.py, src/cli/run.py
  - Manual push keeps working. It is the way to move all devices to the other format.
- [ ] 3. Tests: remove the two expected-failure marks. Docs: SAVE_SAFETY rules 5 and 46, GOTCHAS, CLAUDE.md.

## Testing
- Another device pushes the card during a session: conflict recorded, both versions in the history
- A push by this device's own save watcher during a session: no conflict
- GameCube formats differ, local card older and newer than the server's: server card unchanged after a session
- Manual push with a different format still works; the next session then syncs

## Checklist
Schema bump: no. New IPC channel: no. New CLI subcommand: no. Config/data file change: no.

## Open decision
1. Two devices play different games of one shared-card console at the same time.
   - Recommended: allow it and report the conflict. The later card wins, the other can be restored. A memory card cannot be merged.
   - Alternative: lock the whole console while one device plays. Nothing can be replaced, but a second device cannot start any PS2, Dreamcast, GameCube, PSP or 3DS game until the first one stops. Needs server changes, difficulty 5.

## Log
- 2026-12-15 plan written
