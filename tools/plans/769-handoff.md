# Handoff: #769 Add a TypeScript test runner (with #764)

## Metadata
- Issue: #769, #764
- Branch: feature/769-ts-tests-and-rename
- PR: none
- Status: implementing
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
### PR: none
### Server Sync: pending
### Doc Sync: pending

## 11. Fix Attempts
None.

## Documentation notes
TBD

## 12. Log
- 2026-12-15 issue: workflow initialized
- 2026-12-15 plan: 5 steps written, pre-approved (2 and 3)
