# Plan: #763 Keep games with the same title on different consoles separate

Issue: #763
Branch: feature/763-same-title-consoles
PR: none
Status: implementing
Fix attempts: 0
Difficulty: 4 (initial 4). Needs plan approval.

## Goal
A title on a second console becomes its own game, with its own saves, states, lock and settings.

## Design Alignment
- **Backend Pattern**: `POST /games` stays the only way to create a game (#731), so the GUI, the CLI and imports are all covered. No client change.
- **Recommendations**: none

## How a game is chosen when one is added
1. Same ROM on the same console (#731): unchanged.
2. A game with this title on this console: returned, as today, so a second device joins it.
3. Otherwise a new game. It gets the plain slug (`tetris`) if free, else the slug with its console (`tetris--gb`).
   A title can never produce a double hyphen, so "Tetris GB" and "Tetris" on GB cannot be confused.
4. No console given: matches the plain slug, as today.

## Steps
- [ ] 1. `add_game` looks for this title on this console before inserting, and returns the stored row instead of echoing the request. Insert is retried under the next slug if another device takes it first.
  - Files: src/server/store/games.py
  - Reuses: `get_game`; the existing INSERT OR IGNORE and its row count
  - New: slug selection; nothing existing looks at the console
- [ ] 2. The route passes the title to the store and returns the stored row. A title without Latin letters or digits gets `game-<hash of the title>` instead of an empty slug.
  - Files: src/server/api/games.py
- [ ] 3. Tests: src/tests/test_games.py, cases below. Real server and SQLite.
- [ ] 4. Docs: CLAUDE.md and src/docs/GOTCHAS.md.

## Testing
- **Test File**: src/tests/test_games.py
- **Test Cases**:
  - Same title on GB and NES: two games; a save pushed to one does not appear on the other
  - Same title and console from a second device: the same game, for both the plain and the console slug
  - The response shows the stored name and console
  - "Tetris GB" and "Tetris", both on GB, stay separate while `tetris` is an NES game
  - A game moved to another console does not capture the next game added on its old console
  - Two titles without Latin letters: two usable games
  - A game with no console is not taken over by an add that names one (decision 1)
- **Integration Points**: ROM matching (#731) and save groups (#756) suites pass unchanged

## Checklist
Schema bump: no. New IPC channel (+ emusync.d.ts): no. New CLI subcommand: no. Config/data file change: no.
Existing slugs do not change.

## Decision (approved by the user 2026-12-15)
1. An existing game has no console, and the same title is added with one. A separate game is created. A duplicate can be removed; mixed saves cannot be undone easily.

## Not in this plan
- Splitting games that were already merged. The server cannot tell which past save belongs to which console.
- Two versions of a game with the same title on the same console. They still share one game, as today.

## Log
- 2026-12-15 plan written
