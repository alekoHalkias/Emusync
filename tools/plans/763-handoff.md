# Handoff: #763 Keep games with the same title on different consoles separate

## Metadata
- Issue: #763
- Branch: feature/763-same-title-consoles
- PR: none
- Status: implementing
- Created: 2026-12-15
- Fix attempts: 0

## 1. Issue
See #763. Roadmap part B6 (P4).

## 2. Design
### Scope: backend only (store and route). Plan target: bplan. Difficulty: 4/10. Not breaking: existing slugs keep working and clients are unchanged.

## 6. Testing Plan
### Outline
Backend: choose the slug by title and console; return the stored row; usable slugs for non-Latin titles.
Tests: separate games, joining from a second device, slug confusion, console change, non-Latin titles, blank console.
### Summary
A title on a second console becomes its own game instead of sharing saves with the first.

## 8. Implementation Steps
See tools/plans/763-same-title-consoles.md.

## 12. Log
- 2026-12-15 design, bplan, tplan: written; waiting for approval
- 2026-12-15 implement: steps 1-5 done; step 4 added (client matching across consoles). 889 pytest, 29 vitest pass; new tests fail on the old code
