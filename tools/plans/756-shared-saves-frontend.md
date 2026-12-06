# Plan: #756 Let multiple games share one save (frontend)

Issue: #756
Branch: feature/756-shared-saves
PR: none
Status: planned
Fix attempts: 0

## Goal
Game settings can link a game's save to another game on the same console and unlink it.

## Design Alignment
- **Visual Pattern**: One `input-group` ("Share save with") in GameConfig's existing Advanced `<details>`, next to Steam. Select + `btn btn-ghost` action, muted 12px helper text, inline status line for errors. Keep-which-save prompt is a `Modal` shaped like `EmulatorSwitchModal` (h3, short text, `modal-actions`). Applied immediately like the favorite star, not on Save, because it is a server-wide change unrelated to this device's form fields.
- **Recommendations**: Lives in its own `game-config/SharedSavePanel.tsx`, since GameConfig.tsx is already 722 lines. Hidden for new games and shared-layout consoles (`sharedLayout` is already computed in GameConfig).

## Steps
- [ ] 1. api.ts: `Game.save_owner?: string` and `GameOverview.save_owner?: string` (absent on older servers); `linkSave(slug, target, keep: "self" | "target")` -> `PUT /games/{slug}/save-link`; `unlinkSave(slug)` -> `DELETE /games/{slug}/save-link`.
  - Files: src/gui/renderer/src/api.ts
  - Reuses: `setFavorite` shape, `_fetch`.
  - New: two wrappers - new routes.
- [ ] 2. `SharedSavePanel` ({ slug, console }): loads `listGames()`; group root = `save_owner || slug`; shows "Shares save with: <names>" plus an Unlink button when this game is in a group (root or member); otherwise a select of same-console games (excluding itself; members shown under their root, linking to any member targets the group) and a Link button. On Link: `getSaveMeta(slug)` and `getSaveMeta(target)`; if both return a hash, open the keep modal (this game's save / the other game's save, the other is kept in history), else `linkSave(slug, target, "self")`. Errors (server 400 text) go in the status line; reloads the list after each action.
  - Files: src/gui/renderer/src/components/game-config/SharedSavePanel.tsx (new)
  - Reuses: `listGames`, `getSaveMeta`, `Modal`, `EmulatorSwitchModal` layout, `input-group` + status-line patterns.
  - New: panel - no existing component edits cross-game links.
- [ ] 3. Render `<SharedSavePanel slug={slug!} console={gameConsole} />` in GameConfig's Advanced section when `!isNew && !sharedLayout && gameConsole`.
  - Files: src/gui/renderer/src/components/GameConfig.tsx
  - Reuses: existing `sharedLayout`, `gameConsole`.
- [ ] 4. Tests: none for the renderer (no renderer test harness in the repo); behavior is covered by the backend route tests. Manual check: link two GBA games, push from one, pull from the other.
- [ ] 5. Docs: CLAUDE.md GUI line for SharedSavePanel; ARCHITECTURE.md components list.
  - Files: CLAUDE.md, src/docs/ARCHITECTURE.md

## Checklist
Schema bump: no. New IPC channel (+ emusync.d.ts): no. New CLI subcommand: no. Config/data file change: no.

## Not in this plan
- Library-card "linked" badge; add if the link is hard to discover.
- SaveHistory / SyncConflictModal changes: none needed, the server resolves the slug.

## Log
- 2026-12-06 fplan: written
