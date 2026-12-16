# EmuSync roadmap: bug fixes and core rewrite

Written 2026-12-15. Status: in progress on the `rework-testing` branch.
Workflow rules: `.claude/skills/REWORK.md`.

Difficulty is 1 to 10 and includes the risk of losing saves, not only the amount of code.
"Needs" lists the parts that must be finished first.

## Order

One row is one PR into `rework-testing`, unless noted. PRs in the same wave can be worked on in parallel.
"Auto" means the plan needs no approval. You merge every PR.

| PR | Wave | Parts | Approval | What you do besides merging |
|---|---|---|---|---|
| P1 | 1 | B1, B2, B3, B4 | Auto | Launch one Flatpak game |
| P2 | 1 | S2, B5 | Auto | Rename one Switch or Wii game and check its save still loads |
| P3 | 1 | S3 | Auto | - |
| P4 | 1 | B6 | Plan | Approve the plan |
| P5 | 2 | B7 | Plan | Approve the plan. Back up the server before it is synced (database change) |
| P6 | 2 | S1 | Plan | Approve the plan |
| P6a | 2 | B8, B9 | Auto | - |
| P6b | 2 | B10 | Plan | Approve the plan |
| P7 | 3 | S4 | You decide | Merge the bug fixes into `main` and release them |
| P8 | 4 | D1 | Auto | - |
| P9 | 4 | D2, D5 | Plan | Approve the plan |
| P10 | 4 | D3 | Plan | Approve the plan |
| P11 | 5 | D4 | Design and plan | Decide how conflicts, locks and restores behave |
| P12 | 5 | D6 | Plan | Approve the plan |
| P13 | 5 | A1 | Design and plan | Agree on the adapter boundaries |
| P14 | 6 | D7 | Design and plan | Provide a copy of the real server data. Decide what happens to duplicate games |
| P15 | 6 | A2 | Plan | Approve the plan |
| P16 | 6 | A3 | Design and plan | Confirm the emulators found on your devices |
| P17 | 6 | A4 | Design and plan | Agree on when sync asks you and when it decides alone |
| P18 | 7 | A5 | Design and plan | Play through Steam, offline, and with a forced stop |
| P19 | 7 | A7 | Plan | Try a ROM transfer and the network drive |
| P20 | 7 | G1 | Plan | Approve the plan |
| P21 | 8 | A6, A8 | Plan | Approve the plan |
| P22 | 8 | G2, G5 | Plan | Click through the screens |
| P23 | 8 | G3 | Plan | Click through the screens |
| P24 | 9 | G4 | Plan | Click through the screens |
| P25 | 8 | G6 | Plan | Click through the screens |
| P26 | 8 | G7 | Plan | Click through the screens |
| P27 | 8 | R1 | Plan | Provide a fresh copy of the real saves |
| P28 | 10 | G8 | Plan | Approve the plan |
| P29 | 11 | R2 | Plan | Install and roll back once on Linux and Windows |
| P30 | 12 | R3 | You lead | Test every console type on your devices (no PR) |
| P31 | 13 | R4 | You lead | Merge into `main`, update the server and all devices together |
| P32 | 14 | R5 | Auto | Say when the old code can go |

P24 follows P23 because both change the shared emulator picker.

## Step 1: bug fixes

| Part | Work | Main files | Needs | Difficulty |
|---|---|---|---|---|
| B1 | #761 Watcher pushes an old save over a newer one (planned) | cli/watch.py | - | 2 |
| B2 | #766 Flatpak launches fail | cli/common.py, cli/console.py, emulator/scan.ts | - | 2 |
| B3 | #765 Received ROM gets another game's save path | cli/transfer.py | - | 2 |
| B4 | #767 ROMs queued during a reconnect are missed | cli/transfer.py | B3 | 3 |
| B5 | #764 Rename moves Switch and Wii save folders | files.ts, GameConfig.tsx, resolveRomPaths.ts | - | 3 |
| B6 | #763 Same title on two consoles becomes one game | server/api/games.py, server/store/games.py | - | 4 |
| B7 | #762 Offline save states are overwritten | cli/run.py, cli/watch.py, server/api/blobs.py, schema.py | B1 | 6 |

B4 waits for B3 only because both edit the same file.

## Safety net, before the rewrite

| Part | Work | Needs | Difficulty |
|---|---|---|---|
| S1 | Protection checklist: list every save-safety rule in GOTCHAS.md, link each to a test, write the missing tests | B1, B6 | 4 |
| B8 | #781 A broken save can replace the good one at the next launch (found by S1) | cli/run_reconcile.py, cli/run.py | B7, S1 | 3 |
| B9 | #783 A failed restore loses track of the current save (found by S1) | server/store/blobs.py | S1 | 2 |
| B10 | #782 A shared memory card can be replaced without a warning (found by S1) | cli/run.py, cli/run_ps2.py | B8 | 4 |
| S2 | #769 Add a TypeScript test runner and run it in CI | - | 2 |
| S3 | #770 Version check between server and client. None exists today, so an old client could talk to a new server. | - | 3 |
| S4 | Checkpoint: PR from `rework-testing` to `main` with the bug fixes and version check, before any rewrite code lands | B1 to B10, S1, S2, S3 | 1 |

## Step 2: database, server, sync rule, importer

| Part | Work | Needs | Difficulty |
|---|---|---|---|
| D1 | Console definitions as one shipped file, read by Python and TypeScript. Replaces five tables | S4 | 3 |
| D2 | New nine-table schema and store layer: devices, games, slots, versions, synced, installs, device_consoles, rom_jobs, events | S4 | 5 |
| D3 | File storage by content hash: upload only missing files, verify every file, clean up unused ones safely | S4 | 6 |
| D4 | The single sync rule: each push names the version it started from, an out-of-date push is kept as a conflict. Also restore, locks, shared save groups, and the blank and shrunken save guards | D2, D3 | 7 |
| D5 | Server routes for games, devices, installs, consoles and metadata, including a single request that returns everything a launch needs | D2 | 4 |
| D6 | ROM jobs, plus a live event stream that resends whatever a device missed | D2 | 5 |
| D7 | Importer: reads a copy of the old database and blobs, never changes the original, checks every hash, can be rerun | D1, D4, D5, D6 | 7 |

## Step 3: agent and launch flow

| Part | Work | Needs | Difficulty |
|---|---|---|---|
| A1 | Console adapters: one per type (RetroArch, shared card, Switch, Wii, PS3, PC), replacing about 40 scattered checks | D1 | 7 |
| A2 | Agent process: config, start and stop, optional server role, local API protected by a token because it can launch programs | D5, D6 | 5 |
| A3 | One emulator detection and scanning module, replacing the Python and TypeScript copies. Launch commands become argument lists | A1 | 7 |
| A4 | Client sync engine: one decision path for launch, manual sync, import and watcher | D4, A1 | 7 |
| A5 | Launch flow: offline play, crash recovery, Steam stop handling, background push, learned save folders. `emusync run` keeps working so Steam shortcuts survive | A2, A4 | 8 |
| A6 | Save watcher on top of the sync engine | A2, A4 | 3 |
| A7 | ROM transfers, network drive uploads and matching in the agent | A2, A3 | 5 |
| A8 | Move the remaining CLI commands onto the agent | A4, A7 | 4 |

## Step 4: GUI

| Part | Work | Needs | Difficulty |
|---|---|---|---|
| G1 | New data layer: talks to the agent and uses live events instead of polling. Tested with S2 | A2 | 5 |
| G2 | Library screens: grid, cards, favorites, filters, play and stop | G1, A5 | 4 |
| G3 | Game settings: emulator picker, rename, move saves, shared saves | G1, A3, A4 | 6 |
| G4 | Import wizard, refresh, ignored games, match confirmation | G1, A3, G3 | 6 |
| G5 | Save history, conflicts, manual sync, memory cards, mods | G1, A4 | 4 |
| G6 | Setup, pairing, settings, devices | G1 | 5 |
| G7 | Network play, uploads and transfer progress | G1, A7 | 4 |
| G8 | Delete the old Electron scan, sync and server code. Keep windows, dialogs, updater, artwork and Steam | A8, G2, G3, G4, G5, G6, G7 | 4 |

G4 comes after G3 because both change the emulator picker components.

## Step 5: trial and cutover

| Part | Work | Needs | Difficulty |
|---|---|---|---|
| R1 | Comparison tool: run old and new on copies of real saves, report any difference in hash, current version or history | D7, A5 | 6 |
| R2 | Packaging and upgrade: AppImage, Windows installer, systemd service, automatic backup, tested way back to the old version | G8 | 6 |
| R3 | Real device testing: every console type, offline, Steam, Windows, network drive. Needs you and your devices | R1, R2 | 7 |
| R4 | Cutover: update the server and every device together, import, confirm | R3 | 5 |
| R5 | Delete the old code and update the docs. Keep the old data until you choose to remove it | R4 | 3 |

## Where you step in

- **Every PR:** you merge it into `rework-testing`.
- **Plan approval:** every part rated 4 or more.
- **Design choices first:** D4, D7, A1, A3, A4, A5.
- **Checkpoint (P7):** the bug fixes reach `main` and your normal installs only when you merge this. Do it before rewrite code
  lands on `rework-testing`, because after that the fixes can no longer be released on their own from that branch.
- **Real hardware:** P1, P2, P18, P19, P29 and P30.
- **Cutover (P31):** the server and every device update together.

## Stopping points

- Through P7: safe. The fixes are useful without the rewrite.
- P8 to P30: stopping leaves `main` unchanged but the new work unused.
- After P31: going back means restoring the backup, and saves made since cutover must be copied over by hand.

## Where each inefficiency is fixed

| Problem | Part |
|---|---|
| Scanning exists twice | A3 |
| Four different rules for which save wins | D4, A4 |
| About 10 requests for a launch with nothing to sync | D5, A5 |
| GUI polling every 3 to 5 seconds | G1 |
| A new Python process for many GUI actions | A2, G8 |
| Whole folder uploaded for one changed file | D3 |
