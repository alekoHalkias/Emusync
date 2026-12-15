# Plan: #778 List the save-safety rules and link each to a test

Issue: #778 (roadmap S1)
Branch: feature/778-save-safety-list
PR: none
Status: implementing
Fix attempts: 0
Difficulty: 3 (initial 4). Needs plan approval.

## Goal
One list of the rules that protect saves, each with a test that fails when the rule is broken. The rewrite is checked against it.

## Difficulty change
Initial 4, now 3. It looked hard because the rules are spread over 13 sections of GOTCHAS.md.
Every issue number in those sections is already mentioned in a test, so most rules should have coverage. No product code changes.
Risk left: a test can mention an issue without proving its rule, so each one has to be read and tried.

## Steps
- [x] 1. `src/docs/SAVE_SAFETY.md`: one row per rule with the rule, what is lost if it breaks, and the test names.
  Source sections in GOTCHAS.md: sync correctness, shared cards, learned save paths, RetroArch, device removal, restore safety, run signals, failed transfers, detached push, Switch profile, sync audit, folder cards, shared save groups. Also the rules from #761, #764, #765, #775.
- [x] 2. For each rule, break it in a scratch copy and confirm a named test fails. Where none does, the rule has no test.
- [x] 3. Write the missing tests in `src/tests/test_save_safety.py`. Real server and SQLite, no mocks.
- [x] 4. A test that reads the document and fails if a named test no longer exists.
- [x] 5. Link the document from CLAUDE.md.

If a rule turns out to be broken, file an issue. It is not fixed here.

## Boundary with #762
Save-state rules change in #762, so they are left out here and added in whichever PR is merged second.

## Checklist
Schema bump: no. New IPC channel: no. New CLI subcommand: no. Config/data file change: no.

## Log
- 2026-12-15 plan written
- 2026-12-15 plan approved by the user
- 2026-12-15 steps 1 to 4 done; step 5 left to the main session
- 2026-12-15 done. Stacked on #762 (PR #779). Broken rules filed as #781, #782, #783; linked games fixed by #780
