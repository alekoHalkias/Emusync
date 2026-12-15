# Rework mode

Applies to every part listed in `tools/plans/rewrite-roadmap.md`. Where this file and a skill disagree, this file wins.
It ends when the roadmap's cutover (R4) is merged to `main`.

## Branches and PRs
- Work on `feature/<N>-<slug>` branches. The commit hook rejects commits made directly on `rework-testing`.
- The base branch is `rework-testing`, not `main`: branch from it, diff against it, and open PRs with `--base rework-testing`.
- Only S4 (checkpoint) and R4 (cutover) go to `main`, each as a PR from `rework-testing`. The user decides when.
- The user merges every PR. Never merge one without being told to.
- `Closes #N` does nothing for a PR that is not aimed at `main`. Keep the line, leave the issue open, and repeat every
  `Closes #N` in the next PR to `main`. `/cleanup` may run once the PR into `rework-testing` is merged.

## Combined PRs
- Parts share a PR when the roadmap groups them. Otherwise combine only if they are small, ready together, and no open
  branch touches the same files.
- One branch and one plan file, named after the lead issue, with a section per issue. At least one commit per issue, so each
  can be reverted alone. The PR body has a `Closes #N` line for each.
- A combined PR takes the approval level of its hardest part.

## Approval
The initial difficulty is the roadmap rating. The plan states its own rating after reading the code.

| Initial | Plan | What happens |
|---|---|---|
| 1 to 3 | 1 to 3 | Approved automatically. `tplan` continues to `implement` without stopping |
| 1 to 3 | 4 or more | Stop. Explain what was harder than expected and wait for approval |
| 4 | any | Stop for plan approval |
| 5 or more | 4 or more | Stop for plan approval |
| 5 or more | 1 to 3 | Stop for plan approval, with a breakdown of why it is easier (below) |

For 7 or more, also settle the open design choices with the user before writing the plan.

Breakdown for a lowered rating, shown to the user and saved in the plan under `## Difficulty change`:
initial and new rating; what made it look hard; what the code showed instead, with file references; what risk is left.
A lower rating never removes the approval stop.

## Parallel agents
- Only for PRs where every part is rated 1 to 3 and automatically approved.
- Each agent works in its own git worktree on its own branch from `rework-testing`. No two running agents edit the same file.
- Agents commit locally. They do not push, open PRs, file issues, contact the server PC, or edit CLAUDE.md, `src/docs/` or the
  `.claude` guides. They list needed documentation changes in the handoff file.
  Exception: when the commit hook requires CLAUDE.md, add the one accurate line it is asking for. Never use `--no-verify`.
- The main session reviews each diff, runs the full test suite, applies documentation changes, then pushes and opens the PR.

## Server PC
- Do not sync the server PC to individual rework branches. It holds real saves and parallel branches would replace each other.
- Sync it to `rework-testing` after the user merges a PR, except for a PR that changes the database or stored files. For those,
  ask first and back up the data folder.
