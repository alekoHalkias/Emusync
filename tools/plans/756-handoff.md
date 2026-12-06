# Handoff: #756 Let multiple games share one save

## Metadata
- Issue: #756
- Branch: feature/756-shared-saves
- PR: none
- Status: planned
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
### Conflicts Resolved: none
### Unresolved Conflicts: none

## 6. Testing Plan
### Test File: TBD
### Test Cases: TBD
### Edge Cases: TBD
### Integration Points: TBD
### Outline: TBD
### Summary: TBD

## 7. Test Design
### Test Scope: TBD
### Test Types: TBD
### Test Cases: TBD
### Affected Existing Tests: TBD
### Implementation Checklist: TBD

## 8. Implementation Steps
### Steps (backend, tools/plans/756-shared-saves.md)
- B1 schema v40 `games.save_owner` - schema.py, models.py, games.py; reuses v39 favorite pattern.
- B2 `store.save_owner` + overview COALESCE joins - games.py; new one-column lookup, nothing existing returns it.
- B3 API resolution - api/blobs.py, locks.py, conflicts.py; reuses all `_BlobKind` handlers and store methods unchanged.
- B4 `link_save`/`unlink_save` - store/save_links.py (new, games.py near 300 lines); reuses `_push_blob`, `_restore_blob`, `_newest_row`, `_set_baseline`; nothing existing moves generations between owners.
- B5 `PUT/DELETE /games/{slug}/save-link` - api/games.py; reuses `set_favorite` route shape; no existing linking endpoint.
- B6 tests - src/tests/test_save_links.py.
- B7 docs - CLAUDE.md, ARCHITECTURE.md, backend-design-guide.
### Steps (frontend, tools/plans/756-shared-saves-frontend.md)
- F1 api.ts save_owner + linkSave/unlinkSave - reuses setFavorite shape; new wrappers for new routes.
- F2 SharedSavePanel.tsx (new) - reuses listGames, getSaveMeta, Modal, EmulatorSwitchModal layout; no existing component edits cross-game links.
- F3 render in GameConfig Advanced - reuses sharedLayout/gameConsole.
- F4 tests: backend routes cover behavior; no renderer harness.
- F5 docs - CLAUDE.md, ARCHITECTURE.md.

## 9. Review
### Findings: TBD
### Blocked: TBD
### Blockers: TBD

## 10. Ship
### Status: pending
### PR: none
### Server Sync: pending
### Doc Sync: pending

## 11. Fix Attempts
### Attempt 1: none
### Attempt 2: none
### Attempt 3: none

## 12. Log
- 2026-12-06 issue: workflow initialized
- 2026-12-06 design: scope=backend+ui, plan_target=both, difficulty=6/10, breaking=no
- 2026-12-06 bplan: 7 steps written, backend_pattern=API-layer owner resolution via games.save_owner
- 2026-12-06 fplan: 5 steps written, visual_pattern=input-group in GameConfig Advanced + EmulatorSwitchModal-style keep modal
