# Handoff: #778 List the save-safety rules and link each to a test

## Metadata
- Issue: #778
- Base: rework-testing
- Branch: feature/778-save-safety-list
- PR: none
- Status: implemented, step 5 left to the main session
- Created: 2026-12-15
- Fix attempts: 0

## 2. Design
- Backend: tests and documentation only
- UI: none
- Plan target: bplan
- Difficulty: 3/10 (initial 4)
- Breaking: no

## 8. Implementation Steps
See `778-save-safety-list.md`.

## 9. Implementation result
- `src/docs/SAVE_SAFETY.md`: 63 rules. `src/tests/test_save_safety.py`: the missing tests and the check of the document.
- No test at all before: rules 5, 11, 14, 15, 26, 28, 36, 46, 63. Part of the rule untested: 9, 10, 12, 13, 16, 17, 19, 21, 23, 35, 42, 44, 47, 51, 57.
- Not testable: 22 (Windows pushes before exiting; the tests run on Linux).
- Not tried: copying baselines when games are linked or unlinked (#762 changes it). Save states are left out (#762).
- `test_save_safety.py` is over the 300-line guideline, because the plan asks for one file.

### CLAUDE.md line (plan step 5, not applied)
Under "Deep references": `**[docs/SAVE_SAFETY.md](src/docs/SAVE_SAFETY.md)** (every rule that protects saves, what is lost if it breaks, and its tests; update it with any sync change, \`test_save_safety.py\` checks the test names)`

## Broken rules
Found here, not fixed. Each has a strict xfail test in `src/tests/test_save_safety.py`; run it with `--runxfail` to see the failure.
When one is fixed its test fails as XPASS: remove the mark and the "Broken today" note in SAVE_SAFETY.md.

1. **Rule 14: a truncated save is pushed at the next launch.** `src/cli/run_reconcile.py:103` (`_reconcile_save`) pushes without `_save_is_safe_to_push`.
   Repro: sync a 1000-byte save, empty the local file, run the game. The server's current save is now 0 bytes.
   Lost: the good save is only in the history. The post-game guard (#213) refuses it, and the next launch undoes that. Other devices pull the empty save.
   Test: `test_truncated_save_is_not_pushed_by_the_next_launch`.
2. **Rule 15: the size guard is off when the metadata request fails.** `src/cli/run.py:645-648` sets `server_size = None`, which means "no save on the server".
   Repro: the save shrinks from 1000 bytes to 1 during the session and `get_save_meta` times out afterwards. The 1-byte save is pushed.
   Lost: as above. Test: `test_truncated_save_is_not_pushed_when_the_size_check_fails`.
3. **Rule 5: the post-game push does not notice that the server changed during the session.** `src/cli/run.py:639-651` compares only with the hash from before the launch.
   Repro: device A plays a PS2 game, device B pushes the PS2 card meanwhile (locks are per game, the card is shared), A quits. A's card replaces B's, with no conflict record or warning.
   Lost: B's progress, silently; it stays in the history for 5 pushes. Test: `test_save_changed_on_both_sides_during_a_session_is_reported`.
4. **Rule 46: a GameCube card in the wrong format is pushed after the pull was skipped.** `src/cli/run_ps2.py:104` returns `(False, None)`, so `src/cli/run.py:639` sees a difference and pushes.
   Repro: this device uses GCIFolder, the server's newer card is MemoryCard, play any GameCube game. The message says saves will not sync, but the server's card is now this device's.
   Lost: the other device's card is no longer current, and devices in turn push each other's out of the history. Test: `test_mismatched_gc_card_is_not_replaced_after_the_game`.
5. **Rule 36: a failed restore leaves a row without a file.** `src/server/store/blobs.py:129-133` (`_push_blob`, also used when linking games) inserts the row, then writes the file, with no rollback. #704 fixed only `_push_blob_file`.
   Repro: two versions, make `blobs/saves` unwritable, restore the older one (OSError), then any other commit on that connection. `pull_save` returns nothing.
   Lost: the server answers 204 for a game that has a save until an older version is restored. Test: `test_failed_restore_keeps_the_current_save`.
6. **Rule 63: linked games on one device overwrite each other's progress.** One baseline per group and device (`src/server/api/blobs.py:69-71` with `src/server/store/blobs.py:397`), but one local file per game.
   Repro: link two games that are both set up on one device, play A, then start B. B's old file looks like "only this device changed" and is pushed over A's progress. The watcher does the same with no launch, and it also replaces the save chosen with `keep="target"`.
   Lost: the newest progress, with no conflict warning; it stays in the history. Being fixed in #762.
   Tests: `test_linked_game_starts_from_the_progress_of_the_other_game`, `test_watcher_does_not_push_a_linked_games_old_save`, `test_save_chosen_when_linking_survives_the_next_launch`.

## Mutation results
Each change was made in its own scratch copy of `src/`, and only the tests named for that rule were run. The first failing test is shown.
Rules 5, 14, 15, 36, 46 and 63 are broken without a change (above).

- Rule 1, `meta-fail-as-none`: test_run_reconcile.py::test_reconcile_meta_failure_leaves_real_server_save_untouched
- Rule 1, `offline-fallback-removed`: test_run_reconcile.py::test_run_game_falls_back_offline_when_save_state_unreadable
- Rule 2, `server-moved-ignored`: test_run_reconcile.py::test_baseline_pulls_when_only_server_changed_despite_newer_local_mtime
- Rule 2, `local-moved-ignored`: test_run_reconcile.py::test_baseline_pushes_when_only_local_changed_despite_older_local_mtime
- Rule 3, `newest-wins-flipped`: test_run_reconcile.py::test_divergence_local_newer_pushes
- Rule 4, `conflict-any-mismatch`: test_run_reconcile.py::test_reconcile_stale_local_untouched_since_baseline_is_not_a_conflict
- Rule 4, `conflict-silent`: test_run_reconcile.py::test_reconcile_both_sides_moved_past_baseline_is_a_real_conflict
- Rule 4, `conflict-not-sent`: test_run_reconcile.py::test_reconcile_both_sides_moved_past_baseline_is_a_real_conflict
- Rule 4, `conflict-not-logged`: test_run_reconcile.py::test_reconcile_both_sides_moved_past_baseline_is_a_real_conflict
- Rule 4, `card-baseline-none`: test_run_reconcile.py::test_reconcile_shared_memcard_stale_local_untouched_is_not_a_conflict
- Rule 6, `push-no-baseline`: test_saves.py::test_push_records_pushing_devices_own_baseline
- Rule 6, `pull-no-baseline`: test_saves.py::test_pull_records_pulling_devices_own_baseline
- Rule 6, `baseline-shared-devices`: test_saves.py::test_pull_records_pulling_devices_own_baseline
- Rule 7, `pull-baseline-early`: test_transfer_dataloss_715.py::test_save_baseline_only_after_delivery
- Rule 8, `reconcile-blank-path-cwd`: test_run_reconcile.py::test_reconcile_blank_save_path_never_touches_cwd
- Rule 8, `postgame-blank-path-cwd`: test_run_reconcile.py::test_run_switch_never_pushes_cwd_when_save_path_still_blank
- Rule 9, `hash-of-blob-bytes`: test_blob_tree.py::test_folder_push_records_manifest_hash_and_content_size[/games/zelda/save]
- Rule 9, `folder-hash-mtime`: test_save_safety.py::test_folder_hash_sees_a_same_size_change_but_not_a_touch
- Rule 9, `file-hash-changed`: test_blob_tree.py::test_file_round_trip_and_hash_is_plain_sha256
- Rule 9, `postgame-guard-blobsize`: test_blob_tree.py::test_folder_push_records_manifest_hash_and_content_size[/games/zelda/save]
- Rule 10, `walk-toplevel`: test_blob_tree.py::test_dir_round_trip_keeps_nested_layout
- Rule 10, `folder-mtime-toplevel`: test_save_safety.py::test_progress_nested_in_a_folder_card_counts_as_newer
- Rule 11, `postgame-no-push`: test_save_safety.py::test_session_pulls_newer_save_then_pushes_progress_and_unlocks
- Rule 11, `no-release`: test_save_safety.py::test_session_pulls_newer_save_then_pushes_progress_and_unlocks
- Rule 11, `no-reconcile`: test_save_safety.py::test_session_pulls_newer_save_then_pushes_progress_and_unlocks
- Rule 12, `health-no-retry`: test_save_safety.py::test_server_missing_one_health_check_still_syncs
- Rule 13, `postgame-guard-off`: test_save_safety.py::test_truncated_save_is_not_pushed_after_a_session[]
- Rule 13, `guard-zero`: test_save_safety.py::test_truncated_save_is_not_pushed_after_a_session[]
- Rule 13, `guard-shrink`: test_save_safety.py::test_truncated_save_is_not_pushed_after_a_session[xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx]
- Rule 16, `lock-steal`: test_save_safety.py::test_lock_is_held_while_the_game_runs
- Rule 16, `lock-release-any`: test_save_safety.py::test_lock_is_released_only_by_its_holder
- Rule 16, `launch-ignores-lock`: test_save_safety.py::test_locked_game_is_not_launched[dev-a]
- Rule 16, `launch-ignores-lock-race`: test_save_safety.py::test_lock_is_held_while_the_game_runs
- Rule 17, `heartbeat-slow`: test_lock_heartbeat_interval.py::test_heartbeat_interval_stays_under_presence_offline_timeout
- Rule 17, `heartbeat-noop`: test_save_safety.py::test_heartbeat_refreshes_the_lock
- Rule 18, `lock-never-expires`: test_locks.py::test_expired_lock_reads_as_unlocked
- Rule 19, `sigint-child-ignored`: test_save_safety.py::test_stopping_the_game_still_pushes_and_unlocks[SIGINT]
- Rule 19, `sighup-unhandled`: pytest itself ended by SIGHUP; test_run_safety_699.py::test_interrupt_signals_registered also fails
- Rule 19, `sigterm-exits`: test_save_safety.py::test_stopping_the_game_still_pushes_and_unlocks[SIGTERM]
- Rule 20, `sigterm-sends-term`: test_run_sigterm.py::test_handler_never_sigterms_the_emulator_and_kills_after_grace
- Rule 20, `sigterm-no-kill`: test_run_sigterm.py::test_handler_never_sigterms_the_emulator_and_kills_after_grace
- Rule 21, `detach-parent-unwinds`: test_save_safety.py::test_detached_push_keeps_the_lock_until_it_is_done
- Rule 21, `detach-no-setsid`: test_save_safety.py::test_detached_push_leaves_the_launchers_session
- Rule 21, `detach-no-sighup`: test_save_safety.py::test_detached_push_leaves_the_launchers_session
- Rule 21, `detach-no-scope`: test_save_safety.py::test_detached_push_leaves_the_launchers_session
- Rule 21, `detach-not-called`: test_save_safety.py::test_detached_push_keeps_the_lock_until_it_is_done
- Rule 23, `timeout-30`: test_save_safety.py::test_save_and_card_transfers_get_the_long_timeout
- Rule 23, `push-timeout-short`: test_save_safety.py::test_save_and_card_transfers_get_the_long_timeout
- Rule 24, `folder-no-bak`: test_memcard_folder_sync.py::test_write_memcard_backs_up_whole_folder_and_extracts
- Rule 24, `file-no-bak`: test_save_safety.py::test_session_pulls_newer_save_then_pushes_progress_and_unlocks
- Rule 25, `extract-in-place`: test_blob_tree.py::test_tampered_blob_is_rejected_and_target_untouched[changed-member]
- Rule 25, `upload-no-verify-members`: test_blob_tree.py::test_tampered_blob_is_rejected_and_target_untouched[changed-member]
- Rule 26, `file-direct-write`: test_save_safety.py::test_pulled_save_replaces_the_file_in_one_step
- Rule 27, `unsafe-paths`: test_blob_tree.py::test_unsafe_manifest_paths_are_rejected[../evil]
- Rule 27, `links-ok`: test_blob_tree.py::test_symlink_member_is_rejected
- Rule 27, `tar-special`: test_run_safety_699.py::test_fifo_member_rejected
- Rule 28, `manual-pull-204-wipes`: test_save_safety.py::test_pull_with_nothing_on_the_server_keeps_the_local_save
- Rule 29, `foldercard-silent`: test_blob_tree.py::test_file_blob_onto_folder_card_raises_mismatch
- Rule 29, `foldercard-no-localwins`: test_run_reconcile.py::test_reconcile_folder_card_vs_raw_server_copy_local_wins
- Rule 30, `pack-bak`: test_blob_tree.py::test_bak_files_and_include_filter
- Rule 31, `rom-direct`: test_transfer_dataloss_715.py::test_failed_download_keeps_existing_rom[badhash]
- Rule 31, `rom-nohash`: test_transfer_dataloss_715.py::test_failed_download_keeps_existing_rom[badhash]
- Rule 32, `verify-off`: test_blob_tree.py::test_corrupt_upload_is_400_and_leaves_no_staged_file
- Rule 32, `empty-accepted`: test_transfer_dataloss_715.py::test_empty_upload_rejected[/games/zelda/save]
- Rule 33, `history-limit-1`: test_saves.py::test_save_history_accumulates_generations
- Rule 33, `no-dedupe-file`: test_saves.py::test_save_history_dedupes_identical_pushes
- Rule 34, `restore-drops-newer`: test_console_memcard.py::test_restore_console_save_makes_old_version_current
- Rule 35, `row-before-file`: test_hardening_704.py::test_failed_move_leaves_no_row
- Rule 35, `prune-unlink-before-commit`: test_save_safety.py::test_pruned_files_are_still_there_when_the_rows_are_committed
- Rule 37, `integrity-no-hash`: test_integrity.py::test_integrity_hash_mismatch
- Rule 37, `integrity-no-zero`: test_integrity.py::test_integrity_zero_byte
- Rule 37, `integrity-no-shrink`: test_integrity.py::test_integrity_shrank
- Rule 37, `lastgood-unchecked`: test_integrity.py::test_integrity_last_good_version_points_at_prior_healthy
- Rule 37, `restore-unreadable`: test_blob_tree.py::test_restore_of_unreadable_generation_is_409
- Rule 38, `v38-no-original`: test_tree_migration.py::test_v38_converts_blobs_and_remaps_hashes
- Rule 38, `v38-no-dbbackup`: test_tree_migration.py::test_v38_converts_blobs_and_remaps_hashes
- Rule 38, `v38-no-remap`: test_tree_migration.py::test_v38_converts_blobs_and_remaps_hashes
- Rule 38, `v36-no-envelope`: test_legacy_blob_conversion.py::test_legacy_blobs_survive_the_full_upgrade_chain
- Rule 39, `v35-no-backfill`: test_console_memcard.py::test_v35_backfills_pre_480_card_into_history
- Rule 40, `v37-delete`: test_device_removal.py::test_v37_quarantines_only_orphans
- Rule 40, `v37-no-table-all-orphans`: test_device_removal.py::test_v37_skips_missing_tables_and_dirs
- Rule 41, `remove-deletes-saves`: test_device_removal.py::test_removed_devices_current_save_survives
- Rule 41, `clear-wipes`: test_device_removal.py::test_clear_devices_keeps_saves_and_hides_placeholder
- Rule 41, `ref-missing-cards`: test_device_removal.py::test_remove_card_and_mod_pusher_no_fk_error
- Rule 42, `ref-missing-baseline`: test_save_safety.py::test_every_device_column_is_moved_when_devices_merge
- Rule 42, `placeholder-auth`: test_device_removal.py::test_placeholder_hidden_from_api_and_rejected_by_auth
- Rule 43, `pin-off`: test_restore_safety.py::test_pin_check
- Rule 43, `cors-any`: test_restore_safety.py::test_cors_rejects_foreign_origin
- Rule 44, `shared-flag-dropped`: test_save_safety.py::test_shared_card_is_synced_for_the_console_not_the_game
- Rule 44, `card-per-game`: test_save_safety.py::test_shared_card_is_synced_for_the_console_not_the_game
- Rule 45, `gc-mismatch-pulled`: test_gc_card_format_mismatch.py::test_pull_skips_when_gc_formats_differ
- Rule 45, `gc-push-untagged`: test_gc_card_format_mismatch.py::test_push_sends_local_format_for_gc
- Rule 45, `gc-server-drops-format`: test_console_memcard.py::test_memcard_card_format_header_round_trips
- Rule 47, `wii-ambiguous`: test_wii_save_sync.py::test_ambiguous_multi_title_write_warns_and_skips
- Rule 47, `ps3-ambiguous`: test_run_ps3.py::test_resolve_none_and_ambiguous
- Rule 47, `switch-ambiguous`: test_switch_save_sync.py::test_ambiguous_multi_title_write_warns_and_skips
- Rule 47, `wii-system-titles`: test_wii_save_sync.py::test_ignores_system_titles_and_content_folder
- Rule 47, `wii-old-folder`: test_save_safety.py::test_only_the_title_written_this_session_is_learned[cli.run_wii-_WII_NAND_ROOTS-_resolve_written_wii_save-title/00010000/{}/data]
- Rule 48, `switch-emptymatch`: test_switch_save_sync.py::test_find_local_switch_save_ignores_empty_folder
- Rule 48, `run-no-seed`: test_run_reconcile.py::test_run_seeds_existing_save_before_first_switch_launch
- Rule 48, `run-no-localmatch`: test_run_reconcile.py::test_run_matches_existing_local_save_by_stored_title_id
- Rule 49, `run-backfill-off`: test_run_reconcile.py::test_switch_known_save_path_backfills_blank_title_id
- Rule 49, `run-backfill-overwrites`: test_run_reconcile.py::test_switch_known_save_path_keeps_stored_title_id
- Rule 50, `switch-bak`: test_switch_save_sync.py::test_bak_profile_folder_is_never_matched_or_resolved
- Rule 50, `switch-profile-ignored`: test_switch_profile.py::test_device_profile_prefers_the_root_that_has_it
- Rule 50, `switch-stored-profile-loses`: test_switch_profile.py::test_resolve_fills_blank_profile_once_and_stored_wins
- Rule 50, `run-keeps-stray-profile`: test_switch_profile.py::test_run_moves_save_path_from_stray_profile_to_device_profile
- Rule 50, `run-keeps-bak`: test_run_reconcile.py::test_switch_stored_bak_save_path_is_rematched_to_live_profile
- Rule 50, `profiles-dat-order`: test_switch_profile.py::test_profiles_dat_gives_real_folder_and_skips_empty_entries
- Rule 51, `ra-drops-configured`: test_save_safety.py::test_configured_save_is_kept_when_another_save_is_newer
- Rule 51, `ra-adopts-bak`: test_run_reconcile.py::test_resolve_save_ignores_bak_files
- Rule 51, `ra-adopts-old`: test_run_reconcile.py::test_resolve_save_none_when_nothing_written
- Rule 51, `ra-no-adopt`: test_save_safety.py::test_save_written_under_another_name_is_adopted_and_pushed
- Rule 52, `recv-guess-path`: test_receive_save_path.py::test_title_id_save_is_left_blank
- Rule 52, `recv-overwrites-own`: test_receive_save_path.py::test_receiving_a_configured_game_again_keeps_its_own_paths[rom]
- Rule 52, `recv-shared-derived`: test_receive_save_path.py::test_shared_folders_are_kept[ps2-/pcsx2/sstates-/pcsx2/sstates]
- Rule 53, `rename-tree-check-off`: renameGameFiles.test.ts::a file inside it stays in place
- Rule 53, `rename-moves-title-folder`: renameGameFiles.test.ts::a title folder outside the known trees stays in place
- Rule 54, `rename-ignores-taken`: renameGameFiles.test.ts::a taken %s name stops the whole rename
- Rule 54, `rename-legacy-overwrites`: renameGameFiles.test.ts::a legacy save does not replace a save already at the new name
- Rule 55, `rename-flat-moves`: renameGameFiles.test.ts::flat saves stay in their folder (#775)
- Rule 56, `watch-stale`: test_save_watcher.py::test_stale_save_is_not_pushed_over_newer_server_save
- Rule 56, `watch-fail-push`: test_save_watcher.py::test_failed_request_is_not_pushed[get_save_meta]
- Rule 57, `watch-unsettled`: test_save_watcher.py::test_unsettled_save_is_not_pushed
- Rule 57, `watch-unsafe`: test_save_watcher.py::test_truncated_save_is_refused
- Rule 57, `watch-locked`: test_save_watcher.py::test_save_locked_by_other_device_is_skipped
- Rule 57, `watch-lockfail`: test_save_safety.py::test_watcher_does_not_push_when_the_lock_check_fails
- Rule 58, `watch-shared-card`: test_save_watcher.py::test_shared_cards_and_states_are_never_watched_per_game
- Rule 59, `group-no-resolve`: test_save_links.py::test_push_via_one_pull_via_other
- Rule 59, `group-lock-own`: test_save_links.py::test_lock_covers_group
- Rule 60, `group-keep-ignored`: test_save_links.py::test_keep_choice_when_both_have_saves[target-theirs-mine]
- Rule 60, `group-loser-dropped`: test_save_links.py::test_keep_choice_when_both_have_saves[target-theirs-mine]
- Rule 61, `group-root-delete`: test_save_links.py::test_deleting_root_keeps_member_save
- Rule 61, `group-rest-detached`: test_save_links.py::test_unlink_root_promotes_member
- Rule 61, `group-unlink-empty`: test_save_links.py::test_unlink_member
- Rule 61, `group-console-change`: test_save_links.py::test_console_change_leaves_group
- Rule 61, `group-nested`: test_save_links.py::test_unlink_root_promotes_member
- Rule 62, `group-cross-console`: test_save_links.py::test_link_errors
- Rule 62, `group-shared-card`: test_save_links.py::test_link_errors

## 12. Log
- 2026-12-15 design and plan: awaiting approval
- 2026-12-15 plan approved by the user
- 2026-12-15 steps 1 to 4 done; six rules found broken
