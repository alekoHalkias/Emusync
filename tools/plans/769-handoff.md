# Handoff: #769 Add a TypeScript test runner (with #764)

## Metadata
- Issue: #769, #764
- Branch: feature/769-ts-tests-and-rename
- PR: #772
- Status: shipped
- Created: 2026-12-15
- Fix attempts: 0

## 1. Issue
### Summary
#769: no test runner for the Electron and React code. #764: renaming a Switch, Wii or PS3 game moves the emulator's save folder.
### Motivation
The rework moves most GUI data handling and needs automatic regression checks. After the #764 rename the emulator starts with no save.
### Proposed Behavior / Steps to Reproduce
#769: one command and a CI step. #764: configure a save path `<nand root>/<profile>/<title id>`, rename the game, save.
### Affected Area
src/gui/package.json, Makefile, .github/workflows/, src/gui/electron/files.ts
### Acceptance Criteria
See both issues.

## 2. Design
### Scope: Electron main, tooling, CI
### Backend Changes: none
### UI Changes: none
### Plan Target: one plan, tools/plans/769-ts-tests-and-rename.md
### Sub-issues: none
### Difficulty: #769 2, #764 3
### Backwards Compatibility: IPC channel and result shape unchanged

## 3. Frontend Plan
See the plan file.

## 4. Backend Plan
None.

## 5. Merged Plan
### Conflicts Resolved: none
### Unresolved Conflicts: none

## 6. Testing Plan
See Tests in the plan file.

## 7. Test Design
### Affected Existing Tests: none

## 8. Implementation Steps
See the plan file.

## 9. Review
### Findings: TBD

## 10. Ship
### Status: pending
### PR: #772
### Server Sync: pending
### Doc Sync: pending

## 11. Fix Attempts
None.

## Documentation notes
- `.claude/testing-guide.md`: two passages say there is no JS test runner ("Console rows (#629)" and "Electron main / renderer-only changes").
  Replace with: vitest via `make test-gui`, `*.test.ts(x)` next to the module, real temporary files. "Electron main data-loss helpers (#753)":
  new helpers are tested with vitest instead of a pytest Node driver.
- `.claude/skills/implement/SKILL.md` step 3b and the `ship`/`review` skills: add `make test-gui` for TypeScript changes. `make test-changed` runs only pytest.
- `src/docs/GOTCHAS.md`, "Learned save paths (Switch / Wii / PS3)": a rename never moves these folders. `electron/renameGameFiles.ts:isEmulatorOwnedSave`
  decides from the path: an existing directory, a missing path without an extension, or anything inside a Wii `title/0001xxxx`,
  PS3 `dev_hdd0` or Switch `nand/user/save` tree (#764).
- `src/docs/ARCHITECTURE.md`: if it lists the Electron modules, add `renameGameFiles.ts` (logic behind `files:rename-game-files`).

## 12. Log
- 2026-12-15 issue: workflow initialized
- 2026-12-15 plan: 5 steps written, pre-approved (2 and 3)
- 2026-12-15 implement: steps 1 to 5 done; vitest 17 passed, pytest 836 passed and 3 skipped, no new type errors, build passes
- 2026-12-15 review: no blocking findings; diff read and all suites rerun by the main session
- 2026-12-15 ship: documentation notes applied; server sync deferred to merge (REWORK.md)
