# Plan: #755 Add a favorites section to the game library (frontend)

Issue: #755
Branch: feature/755-favorites
PR: none
Status: planned
Fix attempts: 0

## Goal
Let users star games from the card and modal, and browse them via a Favorites console tile and a filter option.

## Design Alignment
- **Visual Pattern**: Favorites is a second pseudo-console next to "All games" (#720): same `console-card`, same `GameGrid` cross-console mode (`isAll`). The card star is a small icon button in `game-card-actions` beside Play (fixed width, not `flex: 1`); the modal star is a `btn btn-ghost` in `modal-header` before Close. The filter is one more `FilterGroup`. Errors use GameGrid's existing inline status line (`bulkMsg`).
- **Recommendations**: No optimistic update: toggle awaits the PUT then calls the existing silent `onChanged()` reload (overview is one request), so there is no local override state to reconcile. Offline: the PUT fails and the status line shows the error. Guide gains a "pseudo-consoles" line.

## Steps
- [ ] F1. Types + API: `Game.favorite?: boolean`, `GameOverview.favorite: boolean`, `setFavorite(slug, favorite)` -> `PUT /games/{slug}/favorite`; `useGameList` maps `favorite: !!g.favorite` into `GameRow` (offline cache picks it up via `writeCache`).
  - Files: src/gui/renderer/src/api.ts, src/gui/renderer/src/components/game-list/useGameList.ts
  - Reuses: `_fetch`, existing overview mapping, `writeCache`.
  - New: `setFavorite` - no existing call targets the route.
- [ ] F2. `StarIcon({ filled })` in icons.tsx (16x16, `currentColor`, outline vs fill).
  - Files: src/gui/renderer/src/components/icons.tsx
  - New: icon - none exists.
- [ ] F3. Card star: `GameCard` prop `onToggleFavorite(game)`; button `game-card-btn game-card-btn-fav` (aria-pressed, title "Add to favorites"/"Remove from favorites", stopPropagation) before Play. CSS: `.game-card-btn-fav { flex: 0 0 32px; }`, filled color `var(--accent)` when `aria-pressed="true"`.
  - Files: src/gui/renderer/src/components/GameCard.tsx, src/gui/renderer/src/styles.css
  - Reuses: `game-card-btn` styling, Play button's stopPropagation pattern.
- [ ] F4. GameGrid wiring: `toggleFavorite(g)` awaits `setFavorite(g.slug, !g.favorite)`, then `onChanged()`; on error `setBulkMsg({ text: "Couldn't update favorite: ...", isError: true })`. Pass to every `GameCard`. Treat `consoleKey === "favorites"` like `"all"` (`isAll`). Add `favorite` to `GameModalTarget` in `openSettings`.
  - Files: src/gui/renderer/src/components/GameGrid.tsx
  - Reuses: `bulkMsg` status line, `onChanged`, `isAll`/`keyFor`.
- [ ] F5. Modal star: `GameModalTarget.favorite?: boolean`; header `btn btn-ghost` with `StarIcon` before Close, local `fav` state seeded from target, calls `setFavorite` then `onChanged()`, reverts and shows inline 12px danger text on failure.
  - Files: src/gui/renderer/src/components/GameModal.tsx
  - Reuses: `onChanged`, modal-header layout.
- [ ] F6. Favorites tile + route: `ConsoleGrid` inserts `{ key: "favorites", label: "Favorites", abbr: "FAV" }` after "All games" only when any `g.favorite`; `App.tsx` `consoleGames` returns `g.favorite` for key `"favorites"`. `ConsoleIcon` for "favorites" renders the abbr fallback (no retroarch logo; skip the `getConsoleIcon` call for pseudo keys if it errors noisily).
  - Files: src/gui/renderer/src/components/ConsoleGrid.tsx, src/gui/renderer/src/App.tsx
  - Reuses: "all" pseudo-console code path (#720).
- [ ] F7. Filter: `GameFilters.favorite: Set<"yes" | "no">` with group "Favorites" (`[["yes","Favorites"],["no","Not favorites"]]`), counted in `activeFilterCount`, `EMPTY_FILTERS`; `matchesFilters` gains `isFavorite` param; GameGrid passes `!!g.favorite`.
  - Files: src/gui/renderer/src/components/GameFilterButton.tsx, src/gui/renderer/src/components/GameGrid.tsx
  - Reuses: `FilterGroup`, `toggle`, OR/AND semantics.
- [ ] F8. Tests: no renderer test framework exists; verify with `make lint` / `tsc --noEmit` (no new errors beyond the known pre-existing list) and a manual run: star from card and modal, tile appears/disappears, filter narrows, second device sees the star.
- [ ] F9. Docs: CLAUDE.md GUI rule (Favorites pseudo-console, global flag); ARCHITECTURE.md component notes. No new IPC channel.

## Checklist
Schema bump: no (backend plan owns v39). New IPC channel (+ emusync.d.ts): no. New CLI subcommand: no. Config/data file change: no.

## Not in this plan
- Per-device favorites, tags, collections.
- Backend: see tools/plans/755-favorites.md.

## Log
- 2026-12-06 fplan: 9 steps written
