# Handoff: #762 Offline save states are overwritten at the next online launch

## Metadata
- Issue: #762
- Base: rework-testing
- Branch: feature/762-offline-save-states
- PR: none
- Status: implementing
- Created: 2026-12-15
- Fix attempts: 0

## 1. Issue
See #762 for the steps and acceptance criteria.

## 2. Design
- Backend: state sync baseline (schema v41), one new route, shared reconcile for states, watcher check
- UI: none
- Plan target: bplan
- Sub-issues: none
- Difficulty: 5/10 (initial 6)
- Breaking: no

## 8. Implementation Steps
See `762-offline-save-states.md`.

## 12. Log
- 2026-12-15 design: scope=backend, plan_target=bplan, difficulty=5/10, breaking=no
- 2026-12-15 plan: awaiting approval
- 2026-12-15 plan approved by the user
- 2026-12-15 implement: done. 899 pytest pass; breaking each new rule fails a named test
