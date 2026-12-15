# Plan: #769 TypeScript test runner, #764 emulator-owned save folders on rename

Issue: #769, #764
Branch: feature/769-ts-tests-and-rename (base rework-testing)
PR: none
Status: implemented
Fix attempts: 0

## Goal
One command and a CI step run TypeScript tests, and renaming a game never moves a save folder that the emulator names itself.

## Difficulty
- #769: 2 (roadmap 2). One dev dependency, one config file, one script; no product code.
- #764: 3 (roadmap 3). Small guard, but it decides whether a user's save is moved. Both are pre-approved.

## Design Alignment
- **Pattern**: file-moving helper in its own `node:*`-only module, like `electron/emulator/moveSaves.ts` (#753).
- **Runner choice**: vitest. `node --test` was tried first: it loads only modules without relative imports (`sync/netplay.ts`,
  `emulatorSwitch.ts` and `useBrokenRoms.ts` fail with ERR_MODULE_NOT_FOUND, `DeviceContext.tsx` with ERR_UNKNOWN_FILE_EXTENSION),
  so it would need a hand-written loader for imports, the `@/` alias and JSX. Vitest is one dev dependency on the Vite 8 already installed and does all three.
- **Trustworthy signal (#764)**: the path, not the console, because the handler does not know the console and both callers
  would have to pass it. A save is emulator-owned when any of these holds:
  1. it exists and is a directory (every per-game save the app scans or registers is a file; shared folder cards are already excluded);
  2. it does not exist and has no extension (registered per-game saves always have one; title folders never do);
  3. it lies inside a Wii `title/0001xxxx/`, PS3 `dev_hdd0/` or Switch `nand/user/save/` tree. Needed because the
     Browse button in game settings picks files, so a stored path can be a file inside the title folder.
  Such a path is returned unchanged before any folder is created or the legacy search runs.

## Steps
### #769
- [x] 1. Add vitest, `vitest.config.mts` (`@` alias, test globs), `npm test`, `make test-gui`, a first renderer test, and the CLAUDE.md line.
  - Files: src/gui/package.json, src/gui/package-lock.json, src/gui/vitest.config.mts, src/gui/tsconfig.node.json, src/gui/renderer/src/components/console-import/helpers.test.ts, Makefile, CLAUDE.md
  - Reuses: alias from electron.vite.config.ts
  - New: vitest - see Runner choice
- [x] 2. CI and release test jobs run it on Node 22. Triggers unchanged.
  - Files: .github/workflows/ci.yml, .github/workflows/release.yml
  - Reuses: the Set up Node block in release.yml
### #764
- [x] 3. Move the `files:rename-game-files` body unchanged into `electron/renameGameFiles.ts`; the IPC handler calls it. Add regression tests and confirm the emulator-owned ones fail.
  - Files: src/gui/electron/files.ts, src/gui/electron/renameGameFiles.ts, src/gui/electron/renameGameFiles.test.ts
  - Reuses: the existing code as is
- [x] 4. Add the `isEmulatorOwnedSave` guard in front of the save block; the tests pass.
  - Files: src/gui/electron/renameGameFiles.ts
  - New: `isEmulatorOwnedSave` - no existing check tells a title folder from a per-game save
- [x] 5. Docs: none here beyond the CLAUDE.md line; the rest is listed in the handoff file.

## Tests
Real temporary files, no mocks. Switch, Wii and PS3 folder: untouched, path unchanged, ROM still renamed. Title folder not created
yet: path unchanged, nothing created, a same-named file elsewhere under the root not moved. File inside a title folder: untouched.
Per-game file, legacy flat file, legacy core folder, state files: renamed as before.

## Checklist
Schema bump: no. New IPC channel: no. New CLI subcommand: no. Config/data file change: no.

## Not in this plan
- Wii before its first play stores a guessed file path (`<root>/<rom>/<rom>.srm`). It is not an emulator folder and cannot be
  told apart from any other console's path, so it is renamed as before.
- The handler's other behaviour, such as replacing an existing file at the target.

## Log
Steps 3 and 4: one commit, so no commit has failing tests. Before the guard, the 10 emulator-owned tests failed and the 7 others passed; after it, all 17 pass.
