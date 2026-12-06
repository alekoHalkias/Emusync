# Handoff: #756 Let multiple games share one save

## Metadata
- Issue: #756
- Branch: feature/756-shared-saves
- PR: #758
- Status: shipped
- Created: 2026-12-06
- Fix attempts: 0

## 1. Issue
### Summary
Allow two or more games (ROM hacks, regional releases, revisions, translations) to share one save timeline.
### Motivation
Saves are keyed by game_slug, so variants of the same game cannot continue the same playthrough; manual copying conflicts on next sync.
### Proposed Behavior / Steps to Reproduce
'Share save with' in game settings links same-console games into a group with one server save/state timeline. run, manual push/pull, history, restore, locks, conflicts resolve to the group. Each game keeps its own local save path. Linking two games with saves asks which to keep (other kept in history). Unlink copies the current shared save. Same console only; shared-memcard consoles excluded.
### Affected Area
Server: store/schema.py, store/blobs.py, store/conflicts.py, store/locks.py, api/blobs.py, api/games.py. CLI: run.py, run_reconcile.py, game.py, sync_client.py. GUI: GameConfig.tsx, SaveHistory.tsx, SyncConflictModal.tsx.
### Acceptance Criteria
See issue #756: link/unlink in settings; push from one pulled by the other at its own path; history/restore/conflicts on shared timeline; group-wide lock; link with two saves keeps chosen one current; unlink leaves usable saves; cross-console or shared-memcard link rejected 400; integration tests incl. push/pull round trip.

## 2. Design
### Scope: backend + ui
### Backend Changes: Schema v40 adds nullable `games.save_owner` (group root slug, flat, no chains). Store helper `save_owner(slug)` -> root or slug. Resolve through it in `api/blobs.py` save/state handlers (pull/push/meta/baseline/history/restore), `api/locks.py`, `api/conflicts.py`, and the overview lock join in `store/games.py`. Existing store blob/lock/conflict methods unchanged. New store methods `link_save(slug, target, keep)` / `unlink_save(slug)` and routes `PUT /games/{slug}/save-link` {target, keep} and `DELETE /games/{slug}/save-link`. Link: 400 on different console or shared-memcard console (console_defs.shared_memcard), 404 unknown game; if both have saves, the losing current generation is inserted into the group history before the kept one becomes newest. Unlink: copy current shared generation + per-device baselines to the game's own slug; if the root leaves, promote another member to root. CLI unchanged (own slug, own local save path).
### UI Changes: `GameConfig.tsx` "Share save with" select of same-console games (hidden on shared-memcard consoles), keep-which-save prompt when both have saves, unlink button; `api.ts` linkSave/unlinkSave; game/overview payload exposes `save_owner`. SaveHistory/SyncConflictModal unchanged.
### Plan Target: both
### Sub-issues: none
### Difficulty: 6/10
### Backwards Compatibility: non-breaking. Additive nullable column at next free version (v40; v39 = favorites), new routes only; old clients get the shared save transparently.

## 3. Frontend Plan
### Design Alignment: Fits the settings-form pattern: one input-group in GameConfig's Advanced section, applied immediately like the favorite star.
### Visual Pattern: select + btn-ghost action, muted helper text, inline status line; keep-which-save Modal shaped like EmulatorSwitchModal.
### Recommendations: New game-config/SharedSavePanel.tsx (GameConfig.tsx is 722 lines); hidden on new games and shared-layout consoles.

## 4. Backend Plan
### Design Alignment: Owner resolution at the API layer (mirrors the #737 owner_col core); store blob/lock/baseline/conflict methods unchanged; CLI unchanged.
### Backend Pattern: `games.save_owner` (v40, '' = own), `store.save_owner(slug)`, flat groups, link/unlink in new mixin `store/save_links.py`.
### Recommendations: Flat groups; a game in a group must unlink before relinking. No FK on save_owner; root deletion promotes a member.

## 5. Merged Plan
### Conflicts Resolved: CLAUDE.md + ARCHITECTURE.md docs steps merged into step 10; API contract checked consistent; backend steps ordered before frontend.
### Unresolved Conflicts: none

## 6. Testing Plan
### Test File: src/tests/test_save_links.py
### Test Cases: link happy path (all payloads + second device); push/pull save round trip a->b incl. baseline; state round trip; history/restore via member; group lock 409; keep=self/target; unlink member; unlink root (promotion); delete root keeps member save; CLI pull-save writes b's own path (live_server); v40 migration.
### Edge Cases: 400 cross-console / shared-memcard / self / already linked / bad keep / unlink unlinked; 404 unknown slug/target; one-sided saves; target is a member (resolves to root).
### Integration Points: api/blobs.py handlers, locks, conflicts via store.save_owner; games_overview joins; remove_game promotion. Existing test_saves/test_state_sync/test_locks/test_conflict_check/test_games/test_favorites pass unchanged.
### Outline:
Backend
- [done] 1 Schema v40 `games.save_owner` ('' = own timeline) in models, list/get game, `_game_dict`.
- [done] 2 `store.save_owner(slug)`; overview lock and last_push join on the group root, payload carries `save_owner`.
- [done] 3 Save/state/lock/conflict/integrity routes pass the resolved root to unchanged store methods (CLI untouched).
- [done] 4 `store/save_links.py`: `link_save(slug, target, keep)` (same console, not shared-memcard, flat groups; losing save kept in history; baselines carried) and `unlink_save(slug)` (copy current + baselines, promote a new root when the root leaves); `remove_game` unlinks a root first.
- [done] 5 `PUT` / `DELETE /games/{slug}/save-link`.
Frontend
- [done] 7 api.ts `save_owner`, `linkSave`, `unlinkSave`.
- [done] 8 `game-config/SharedSavePanel.tsx`: "Share save with" select, keep-which-save modal when both have saves, Unlink.
- [done] 9 Rendered in GameConfig Advanced (hidden on new games and shared-layout consoles).
Tests
- [done] 6 `src/tests/test_save_links.py`: 11 cases + edge cases above; existing sync suites as regression net.
Docs
- [done] 10 CLAUDE.md and ARCHITECTURE.md.
### Summary: Linked games on one console share a single server save/state timeline, lock and conflict record, resolved server-side, while each game keeps writing its own local save file.

## 7. Test Design
### Test Scope: TBD
### Test Types: TBD
### Test Cases: TBD
### Affected Existing Tests: TBD
### Implementation Checklist: TBD

## 8. Implementation Steps
### Steps (merged, tools/plans/756-shared-saves.md)
- 1 schema v40 `games.save_owner` - schema.py, models.py, games.py; reuses v39 favorite pattern.
- 2 `store.save_owner` + overview COALESCE joins - games.py; new one-column lookup, nothing existing returns it.
- 3 API resolution - api/blobs.py, locks.py, conflicts.py; reuses all `_BlobKind` handlers and store methods unchanged.
- 4 `link_save`/`unlink_save` - store/save_links.py (new, games.py near 300 lines); reuses `_push_blob`, `_restore_blob`, `_newest_row`, `_set_baseline`; nothing existing moves generations between owners.
- 5 `PUT/DELETE /games/{slug}/save-link` - api/games.py; reuses `set_favorite` shape; no existing linking endpoint.
- 6 tests - src/tests/test_save_links.py.
- 7 api.ts save_owner + linkSave/unlinkSave - reuses setFavorite shape.
- 8 SharedSavePanel.tsx (new) - reuses listGames, getSaveMeta, Modal; no existing component edits cross-game links.
- 9 render in GameConfig Advanced - reuses sharedLayout/gameConsole.
- 10 docs - CLAUDE.md, ARCHITECTURE.md.

## 9. Review
### Findings: 2 nits. (1) src/server/api/games.py:109 PUT /games/{slug} console change does not unlink a linked game (group can span consoles). (2) SharedSavePanel link/unlink use _fetch's 5 s timeout while the server copies blobs in memory; a very large state may show a false timeout error (link still applied).
### Blocked: no (both nits fixed in R1/R2)
### Blockers: none

## 10. Ship
### Status: shipped
### PR: #758
### Server Sync: done
### Doc Sync: done

## 11. Fix Attempts
### Attempt 1: none
### Attempt 2: none
### Attempt 3: none

## 12. Log
- 2026-12-06 issue: workflow initialized
- 2026-12-06 design: scope=backend+ui, plan_target=both, difficulty=6/10, breaking=no
- 2026-12-06 bplan: 7 steps written, backend_pattern=API-layer owner resolution via games.save_owner
- 2026-12-06 fplan: 5 steps written, visual_pattern=input-group in GameConfig Advanced + EmulatorSwitchModal-style keep modal
- 2026-12-06 merge: 3 conflicts resolved, 0 unresolved

- 2026-12-06 tplan: test_file=src/tests/test_save_links.py, 11 test cases defined
- 2026-12-06 implement: step 1 done (schema v40 games.save_owner)
- 2026-12-06 implement: step 2 done (store.save_owner + overview group joins)
- 2026-12-06 implement: step 3 done (API routes resolve the group root)
- 2026-12-06 implement: step 4 done (link_save/unlink_save mixin, root removal promotes a member)
- 2026-12-06 implement: step 5 done (PUT/DELETE /games/{slug}/save-link)
- 2026-12-06 implement: step 6 done (test_save_links.py, 14 cases)
- 2026-12-06 implement: step 7 done (api.ts save_owner, linkSave, unlinkSave)
- 2026-12-06 implement: step 8 done (SharedSavePanel)
- 2026-12-06 implement: step 9 done (panel in GameConfig Advanced)
- 2026-12-06 implement: step 10 done (docs)

- 2026-12-06 review: 2 findings, blocked=no
- 2026-12-06 ship: tests pass (831), PR #758, server sync done; review correctness nits block, fix steps R1-R2 added
- 2026-12-06 implement: step R1 done (console change unlinks a grouped game)
- 2026-12-06 implement: step R2 done (120 s timeout for save-link calls)
- 2026-12-06 ship: 832 passed, fixes pushed to PR #758, server sync done
- 2026-12-06 ship: doc sync updated GOTCHAS.md, CLAUDE.md (ARCHITECTURE.md done in step 10)
