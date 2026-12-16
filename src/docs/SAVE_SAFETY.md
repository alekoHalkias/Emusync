# Save-safety rules

The rules that protect saves, what is lost when one breaks, and the tests that fail when it does.
Check any rewrite of the sync code against this list. The reasons behind the rules are in [GOTCHAS.md](GOTCHAS.md).

- Python tests are in `src/tests/`, TypeScript tests next to the code in `src/gui/`.
- `test_save_safety.py` fails if a test named here no longer exists, or if a row has neither a test nor a reason.
- "Broken today" marks a rule the code does not keep yet. Its test is a strict `xfail`: it starts failing once the
  code is fixed, and then the `xfail` mark and the "Broken today" note must be removed.

## Choosing between push and pull

| # | Rule | Lost if it breaks | Tests |
|---|---|---|---|
| 1 | If the server's save state cannot be read, nothing is pushed or pulled and the game starts offline. A failed request never means "no save on the server" (#717). | The newer server save is replaced by an old local one. | `test_run_reconcile.py::test_reconcile_meta_failure_leaves_real_server_save_untouched`, `test_run_reconcile.py::test_run_game_falls_back_offline_when_save_state_unreadable` |
| 2 | If only one side changed since this device's baseline, that side wins. File times are not compared (#734). | A device with a wrong clock pushes an old save over newer progress. | `test_run_reconcile.py::test_baseline_pulls_when_only_server_changed_despite_newer_local_mtime`, `test_run_reconcile.py::test_baseline_pushes_when_only_local_changed_despite_older_local_mtime` |
| 3 | If both sides changed, or there is no baseline, the newer save wins. | The newer progress is replaced. | `test_run_reconcile.py::test_divergence_local_newer_pushes`, `test_run_reconcile.py::test_divergence_server_newer_pulls` |
| 4 | It is a conflict only when both sides moved past the baseline. A conflict is always shown, logged and sent to the server (#460, #481). | A replaced save goes unnoticed, or false warnings hide the real ones. | `test_run_reconcile.py::test_reconcile_both_sides_moved_past_baseline_is_a_real_conflict`, `test_run_reconcile.py::test_reconcile_local_newer_conflict_pushes_warns_and_logs`, `test_run_reconcile.py::test_reconcile_stale_local_untouched_since_baseline_is_not_a_conflict`, `test_run_reconcile.py::test_reconcile_shared_memcard_stale_local_untouched_is_not_a_conflict` |
| 5 | The same holds after the game: if the server also changed during the session, the push is reported as a conflict. (#782) | Two devices playing different PS2 games replace each other's card without a word. | `test_save_safety.py::test_save_changed_on_both_sides_during_a_session_is_reported` |
| 6 | Every push and pull stores the baseline of that device only, for saves and cards. | Wrong direction at the next launch. | `test_saves.py::test_push_records_pushing_devices_own_baseline`, `test_saves.py::test_pull_records_pulling_devices_own_baseline`, `test_console_memcard.py::test_memcard_push_records_pushing_devices_own_baseline`, `test_console_memcard.py::test_memcard_pull_records_pulling_devices_own_baseline` |
| 7 | The pull baseline is stored only after the whole file was sent (#715). | An aborted download looks synced, so the old local save is pushed over the server's. | `test_transfer_dataloss_715.py::test_save_baseline_only_after_delivery`, `test_transfer_dataloss_715.py::test_memcard_baseline_only_after_delivery` |
| 8 | A blank save path is never read as the current folder. | An unrelated folder is uploaded as the save, or overwritten. | `test_run_reconcile.py::test_reconcile_blank_save_path_never_touches_cwd`, `test_run_reconcile.py::test_run_switch_never_pushes_cwd_when_save_path_still_blank` |
| 9 | Content hashes come from the file contents, never from packaging or file times, and are the same on client and server (#478, #734, #739). | Every game reports a false conflict, or a changed save is seen as unchanged and never synced. | `test_blob_tree.py::test_file_round_trip_and_hash_is_plain_sha256`, `test_blob_tree.py::test_folder_push_records_manifest_hash_and_content_size`, `test_save_safety.py::test_folder_hash_sees_a_same_size_change_but_not_a_touch` |
| 10 | Files in subfolders of a folder save count for its content and its age (#402). | Saves are left out of the sync, or fresh progress looks old and is replaced. | `test_blob_tree.py::test_dir_round_trip_keeps_nested_layout`, `test_memcard_folder_sync.py::test_memcard_bytes_includes_nested_game_subfolders`, `test_save_safety.py::test_progress_nested_in_a_folder_card_counts_as_newer` |

## One play session

| # | Rule | Lost if it breaks | Tests |
|---|---|---|---|
| 11 | The newest save is in place before the game starts, and progress is pushed when it ends. | The session starts from an old save, or its progress stays on one device. | `test_save_safety.py::test_session_pulls_newer_save_then_pushes_progress_and_unlocks` |
| 12 | One missed health check does not start the game offline (#458). | The session runs on an old save and is not synced. | `test_save_safety.py::test_server_missing_one_health_check_still_syncs`, `test_health_retry.py::test_health_retries_past_a_transient_failure` |
| 13 | An empty save, or one under half the size of the server's, is not pushed after a game (#213). | A crashed emulator's broken file replaces the good save. | `test_save_safety.py::test_truncated_save_is_not_pushed_after_a_session`, `test_run_reconcile.py::test_zero_byte_save_is_never_safe`, `test_run_reconcile.py::test_drastically_shrunk_save_is_unsafe` |
| 14 | The same save is not pushed at the next launch either. The server's save is put back and the broken one kept as `.bak` (#781). | As above, one launch later. | `test_save_safety.py::test_truncated_save_is_not_pushed_by_the_next_launch`, `test_save_safety.py::test_empty_save_is_not_pushed_when_the_server_has_none` |
| 15 | If the server's save size cannot be read, nothing is pushed until the next launch (#781). | As above, on a bad connection. | `test_save_safety.py::test_truncated_save_is_not_pushed_when_the_size_check_fails` |
| 16 | One device holds the game's lock for the whole session. Others cannot take it or release it, and a locked game does not start, not even twice on one device. | Two sessions run at once and one loses its progress. | `test_save_safety.py::test_lock_is_held_while_the_game_runs`, `test_save_safety.py::test_locked_game_is_not_launched`, `test_save_safety.py::test_lock_is_released_only_by_its_holder`, `test_locks.py::test_second_device_cannot_acquire_held_lock` |
| 17 | The lock is refreshed at least every 120 seconds, well below the 5 minute offline limit (#458). | The server frees the lock mid-game and another device starts. | `test_save_safety.py::test_heartbeat_refreshes_the_lock`, `test_lock_heartbeat_interval.py::test_heartbeat_interval_stays_under_presence_offline_timeout` |
| 18 | A lock older than 4 hours counts as free (#734). | After a crash the game cannot be played or synced. | `test_locks.py::test_expired_lock_reads_as_unlocked`, `test_locks.py::test_stale_lock_can_be_taken_after_ttl` |
| 19 | Stopping the game by SIGTERM, SIGHUP or SIGINT still pushes the save and frees the lock (#472, #699). | The session's progress is not synced. | `test_save_safety.py::test_stopping_the_game_still_pushes_and_unlocks`, `test_run_safety_699.py::test_interrupt_signals_registered` |
| 20 | EmuSync never sends the emulator SIGTERM. It kills it only if it still runs after 10 seconds (#742). | RetroArch quits without saving on a second SIGTERM. | `test_run_sigterm.py::test_handler_never_sigterms_the_emulator_and_kills_after_grace`, `test_run_sigterm.py::test_already_signaled_emulator_gets_no_second_sigterm` |
| 21 | After the game, the push runs in the background in its own session and systemd scope, and the lock is freed only after it (#725, #742). | Steam ends the push with the game, or another device starts before the new save arrives. | `test_save_safety.py::test_detached_push_keeps_the_lock_until_it_is_done`, `test_save_safety.py::test_detached_push_leaves_the_launchers_session`, `test_run_detach.py::test_escape_scope_changes_cgroup` |
| 22 | On Windows the push runs before `emusync run` ends. | The progress is not synced. | Not tested: the tests run on Linux, which always has `os.fork`. |
| 23 | Save and card transfers allow minutes, not seconds (#699). | Large saves on a slow network never sync. | `test_save_safety.py::test_save_and_card_transfers_get_the_long_timeout`, `test_run_safety_699.py::test_transfer_timeout_generous_lock_short` |

## Writing saves to disk

| # | Rule | Lost if it breaks | Tests |
|---|---|---|---|
| 24 | A pull keeps the replaced file or folder as `.bak`. | The only copy of unsynced local progress. | `test_memcard_folder_sync.py::test_write_memcard_backs_up_whole_folder_and_extracts`, `test_restore_safety.py::test_memcard_restore_replaces_file_card_and_backs_up`, `test_save_safety.py::test_session_pulls_newer_save_then_pushes_progress_and_unlocks` |
| 25 | A pull is checked and unpacked next to the save first. A bad download leaves the local save as it was (#692). | The local save is deleted or half replaced. | `test_blob_tree.py::test_tampered_blob_is_rejected_and_target_untouched`, `test_restore_safety.py::test_memcard_restore_failure_keeps_card` |
| 26 | A save file is replaced in one step, never written in place (#734). | A crash while writing leaves a broken save. | `test_save_safety.py::test_pulled_save_replaces_the_file_in_one_step` |
| 27 | Archives cannot write outside the save folder or contain links or special files (#699). | Files elsewhere on the device are overwritten. | `test_blob_tree.py::test_unsafe_manifest_paths_are_rejected`, `test_blob_tree.py::test_symlink_member_is_rejected`, `test_run_safety_699.py::test_fifo_member_rejected`, `test_run_safety_699.py::test_setuid_bit_stripped` |
| 28 | A pull when the server has no save changes nothing. | The local save is removed. | `test_save_safety.py::test_pull_with_nothing_on_the_server_keeps_the_local_save` |
| 29 | A single-file server copy never replaces a folder save. The local folder is kept and pushed, with a warning (#718). | The folder save, or a pull that did nothing is reported as done. | `test_blob_tree.py::test_file_blob_onto_folder_card_raises_mismatch`, `test_run_reconcile.py::test_reconcile_folder_card_vs_raw_server_copy_local_wins` |
| 30 | `.bak` files are never uploaded. | Old backups spread to every device. | `test_blob_tree.py::test_bak_files_and_include_filter` |
| 31 | A ROM download replaces the old ROM only after its hash matches (#715). | A working ROM is replaced by a broken one. | `test_transfer_dataloss_715.py::test_failed_download_keeps_existing_rom` |

## Saves on the server

| # | Rule | Lost if it breaks | Tests |
|---|---|---|---|
| 32 | Empty, corrupt or old-format uploads are refused (#715, #739). | A broken file becomes the newest save and every device pulls it. | `test_transfer_dataloss_715.py::test_empty_upload_rejected`, `test_blob_tree.py::test_corrupt_upload_is_400_and_leaves_no_staged_file`, `test_saves.py::test_push_save_rejects_pre_739_formats` |
| 33 | The last 5 versions are kept, and pushing the same save again does not use one up. | No older version to go back to. | `test_saves.py::test_save_history_accumulates_generations`, `test_saves.py::test_save_history_pruned_to_limit`, `test_saves.py::test_save_history_dedupes_identical_pushes`, `test_console_memcard.py::test_console_save_history_dedupes_identical_pushes` |
| 34 | Restoring a version adds a new one on top and removes nothing. | The versions after the restored one. | `test_saves.py::test_restore_save_makes_old_version_current`, `test_console_memcard.py::test_restore_console_save_makes_old_version_current` |
| 35 | A failed upload leaves no database row, and old files are deleted only after the database change is final (#704). | The current save points to a missing file. | `test_hardening_704.py::test_failed_move_leaves_no_row`, `test_save_safety.py::test_pruned_files_are_still_there_when_the_rows_are_committed` |
| 36 | A failed restore leaves the current save as it was (#783). | The server has a save entry but no file, so every pull gets nothing. | `test_save_safety.py::test_failed_restore_keeps_the_current_save` |
| 37 | Damaged saves are found (empty, shrunken, changed on disk), and "last good" is only ever a version that still checks out (#285). | Damage spreads unseen, or the repair restores another broken version. | `test_integrity.py::test_integrity_zero_byte`, `test_integrity.py::test_integrity_shrank`, `test_integrity.py::test_integrity_hash_mismatch`, `test_integrity.py::test_integrity_last_good_version_points_at_prior_healthy`, `test_blob_tree.py::test_restore_of_unreadable_generation_is_409` |
| 38 | The database upgrade to the new save format keeps every original file and the old database, and updates hashes and baselines together (#739). | Saves that cannot be converted, or a false conflict on every device. | `test_tree_migration.py::test_v38_converts_blobs_and_remaps_hashes`, `test_legacy_blob_conversion.py::test_legacy_blobs_survive_the_full_upgrade_chain` |
| 39 | Memory cards stored before version history existed are copied into it (#737). | The console's card disappears after the update. | `test_console_memcard.py::test_v35_backfills_pre_480_card_into_history` |
| 40 | Save files without a database row are moved aside, never deleted. If the table cannot be read, nothing is moved (#750). | Saves that could still be recovered, or all of them. | `test_device_removal.py::test_v37_quarantines_only_orphans`, `test_device_removal.py::test_v37_skips_missing_tables_and_dirs` |
| 41 | Removing a device, or all of them, keeps the current save of every game and card it pushed (#750). | Games whose newest save came from that device. | `test_device_removal.py::test_removed_devices_current_save_survives`, `test_device_removal.py::test_remove_card_and_mod_pusher_no_fk_error`, `test_device_removal.py::test_clear_devices_keeps_saves_and_hides_placeholder` |
| 42 | Every table that names a device is included when devices are merged or removed, and the hidden "removed" device cannot log in. | Saves, baselines or conflicts of that device. | `test_save_safety.py::test_every_device_column_is_moved_when_devices_merge`, `test_device_removal.py::test_placeholder_hidden_from_api_and_rejected_by_auth` |
| 43 | Requests with a wrong PIN, or from a web page elsewhere, are refused (#692). | Anyone on the network can replace saves. | `test_restore_safety.py::test_pin_check`, `test_restore_safety.py::test_cors_rejects_foreign_origin` |

## Shared memory cards (PS2, Dreamcast, GameCube, PSP, 3DS)

| # | Rule | Lost if it breaks | Tests |
|---|---|---|---|
| 44 | These consoles sync one card for the whole console, never one per game. The list of consoles is kept in one place (#490). | One game's old copy of the card replaces the saves of all others. | `test_save_safety.py::test_shared_card_is_synced_for_the_console_not_the_game`, `test_new_consoles.py::test_shared_membership_matches_console_abbrs` |
| 45 | A GameCube card in another format than this device uses is not pulled. Each card carries its format (#428). | Both formats end up mixed in one folder and Dolphin reads the wrong one. | `test_gc_card_format_mismatch.py::test_pull_skips_when_gc_formats_differ`, `test_gc_card_format_mismatch.py::test_push_sends_local_format_for_gc`, `test_console_memcard.py::test_memcard_card_format_header_round_trips` |
| 46 | Such a card is not pushed by a launch either, before or after the game. Only a manual push replaces the server's card (#782). | The other devices' card is replaced by one they cannot use. | `test_save_safety.py::test_mismatched_gc_card_is_not_replaced_after_the_game`, `test_second_game_on_card.py::test_newer_card_in_another_format_is_not_pushed_before_the_game` |
| 70 | A game started while another device plays a different game on the same card shows a warning first. It never changes the server's card (#782). | The first player's progress is replaced. | `test_second_game_on_card.py::test_second_game_warns_and_its_changes_are_not_kept` |
| 71 | After that second game, the card is put back as it was and the session's card is kept as `.bak`, also after a crash (#782). | The changed card is uploaded at the next launch and replaces the first player's, or progress from before the session is lost. | `test_second_game_on_card.py::test_second_game_warns_and_its_changes_are_not_kept`, `test_second_game_on_card.py::test_unsynced_progress_from_before_the_second_game_survives`, `test_second_game_on_card.py::test_card_left_by_a_crash_is_put_back_at_the_next_launch` |

## Finding the save

| # | Rule | Lost if it breaks | Tests |
|---|---|---|---|
| 47 | On Wii, PS3 and Switch the save folder is learned only when exactly one title was written in the session. Wii system titles never count (#422, #431, #443). | One game's save is synced as another game's. | `test_save_safety.py::test_only_the_title_written_this_session_is_learned`, `test_wii_save_sync.py::test_ambiguous_multi_title_write_warns_and_skips`, `test_wii_save_sync.py::test_ignores_system_titles_and_content_folder`, `test_run_ps3.py::test_resolve_none_and_ambiguous`, `test_switch_save_sync.py::test_ambiguous_multi_title_write_warns_and_skips` |
| 48 | Before the first launch on a Switch device, its own save is found by title ID. If it has none, the server's save is put in place (#443). Empty folders do not count as a save. | A new game replaces the synced progress. | `test_run_reconcile.py::test_run_matches_existing_local_save_by_stored_title_id`, `test_run_reconcile.py::test_run_seeds_existing_save_before_first_switch_launch`, `test_switch_save_sync.py::test_find_local_switch_save_ignores_empty_folder` |
| 49 | A missing Switch title ID is filled in from a known save folder. A stored one is never changed (#725). | Devices never find each other's save, or sync the wrong game. | `test_run_reconcile.py::test_switch_known_save_path_backfills_blank_title_id`, `test_run_reconcile.py::test_switch_known_save_path_keeps_stored_title_id` |
| 50 | Switch saves are read and written only in this device's Eden profile, never in another profile or a `.bak` copy (#725, #727). | Saves go to a folder Eden never reads. | `test_switch_profile.py::test_profiles_dat_gives_real_folder_and_skips_empty_entries`, `test_switch_profile.py::test_device_profile_prefers_the_root_that_has_it`, `test_switch_profile.py::test_resolve_fills_blank_profile_once_and_stored_wins`, `test_switch_profile.py::test_run_moves_save_path_from_stray_profile_to_device_profile`, `test_switch_save_sync.py::test_bak_profile_folder_is_never_matched_or_resolved`, `test_run_reconcile.py::test_switch_stored_bak_save_path_is_rematched_to_live_profile` |
| 51 | If RetroArch wrote the save under another name, that file is used from then on. If the configured save was written, it is kept. Backups and files from earlier sessions are never picked (#210). | The session's progress is not synced, or another game's save is. | `test_save_safety.py::test_save_written_under_another_name_is_adopted_and_pushed`, `test_save_safety.py::test_configured_save_is_kept_when_another_save_is_newer`, `test_run_reconcile.py::test_resolve_save_none_when_nothing_written`, `test_run_reconcile.py::test_resolve_save_ignores_bak_files` |
| 52 | A received ROM never gets a save path that belongs to another game, and a game already set up here keeps its own (#765). | Two games write to the same save. | `test_receive_save_path.py::test_title_id_save_is_left_blank`, `test_receive_save_path.py::test_derive_game_path`, `test_receive_save_path.py::test_shared_folders_are_kept`, `test_receive_save_path.py::test_receiving_a_configured_game_again_keeps_its_own_paths` |

## Renaming a game

| # | Rule | Lost if it breaks | Tests |
|---|---|---|---|
| 53 | Save folders named by the emulator (Switch, Wii, PS3) are never moved (#764). | The emulator no longer finds the save. | `renameGameFiles.test.ts::stays in place when it exists`, `renameGameFiles.test.ts::a file inside it stays in place`, `renameGameFiles.test.ts::a title folder outside the known trees stays in place` |
| 54 | A rename never replaces another file. If a name is taken, nothing is moved (#775). | Another game's save or ROM. | `renameGameFiles.test.ts::a taken %s name stops the whole rename`, `renameGameFiles.test.ts::a taken second ROM copy stops the whole rename`, `renameGameFiles.test.ts::a legacy save does not replace a save already at the new name` |
| 55 | A save directly in the saves folder is renamed in that folder (#775). | The save moves out of the folder the emulator reads. | `renameGameFiles.test.ts::flat saves stay in their folder (#775)` |

## Background save watcher

| # | Rule | Lost if it breaks | Tests |
|---|---|---|---|
| 56 | It pushes only if the server has no save or still has the one this device last synced. If a request fails, it does not push (#761). | An old save replaces newer progress with no one playing. | `test_save_watcher.py::test_stale_save_is_not_pushed_over_newer_server_save`, `test_save_watcher.py::test_both_changed_is_not_pushed_and_logged_once`, `test_save_watcher.py::test_never_synced_save_is_not_pushed`, `test_save_watcher.py::test_failed_request_is_not_pushed` |
| 57 | It skips a file still being written, an empty or shrunken save, and a game locked elsewhere or whose lock cannot be read. | A broken or old save replaces the good one. | `test_save_watcher.py::test_unsettled_save_is_not_pushed`, `test_save_watcher.py::test_truncated_save_is_refused`, `test_save_watcher.py::test_zero_byte_save_is_refused`, `test_save_watcher.py::test_save_locked_by_other_device_is_skipped`, `test_save_safety.py::test_watcher_does_not_push_when_the_lock_check_fails` |
| 58 | It never watches a shared memory card as one game's save (#775). | The whole card is stored as that game's save. | `test_save_watcher.py::test_shared_cards_and_states_are_never_watched_per_game` |

## Games that share a save (#756)

| # | Rule | Lost if it breaks | Tests |
|---|---|---|---|
| 59 | Linked games use one save history and one lock on the server. | Progress in one game is missing in the other, or both are played at once. | `test_save_links.py::test_push_via_one_pull_via_other`, `test_save_links.py::test_history_and_restore_through_member`, `test_save_links.py::test_lock_covers_group` |
| 60 | When both games have a save, the user's choice stays current and the other stays in the history. | The save that was not chosen. | `test_save_links.py::test_keep_choice_when_both_have_saves` |
| 61 | A game that leaves the group takes the current save with it. If the main game leaves, is deleted or changes console, the rest keep theirs. | The shared save of the remaining games. | `test_save_links.py::test_unlink_member`, `test_save_links.py::test_unlink_root_promotes_member`, `test_save_links.py::test_deleting_root_keeps_member_save`, `test_save_links.py::test_console_change_leaves_group` |
| 62 | Only games on the same console can be linked, and never on a shared-card console. | A save is replaced by one the emulator cannot read. | `test_save_links.py::test_link_errors` |
| 63 | Linked games on one device each have their own save file, and the old file of one never replaces the progress of the other. Each has its own baseline (#780). | The newest progress, or the save chosen when linking, without a conflict warning. | `test_save_safety.py::test_linked_game_starts_from_the_progress_of_the_other_game`, `test_save_safety.py::test_watcher_does_not_push_a_linked_games_old_save`, `test_save_safety.py::test_save_chosen_when_linking_survives_the_next_launch` |

## Save states

| # | Rule | Lost if it breaks | Tests |
|---|---|---|---|
| 64 | States follow the same push and pull rules as saves: if only one side changed, that side wins (#762). | States made offline, or newer ones from another device. | `test_state_reconcile.py::test_state_changed_only_here_is_pushed`, `test_state_reconcile.py::test_state_changed_only_on_server_is_pulled`, `test_state_reconcile.py::test_offline_state_survives_the_next_online_launch` |
| 65 | If both sides changed, the newer set is used and both stay in the server's history, even if the sync is interrupted. | The set that was not used. | `test_state_reconcile.py::test_both_changed_newer_wins_and_both_stay_in_history`, `test_state_reconcile.py::test_interrupted_conflict_keeps_both_copies` |
| 66 | An empty or missing state folder is never pushed. | All of the game's states become an empty entry. | `test_state_reconcile.py::test_empty_folder_pulls_and_is_never_a_push` |
| 67 | If the server's states cannot be read, the game still starts and no state is pushed or pulled (#734). | The game does not start, or old states replace newer ones. | `test_state_reconcile.py::test_failed_state_request_launches_without_state_sync` |
| 68 | On PS2, where all games share one folder, only the launched game's files are pushed or replaced (#294). | States of other games. | `test_state_reconcile.py::test_ps2_only_touches_the_launched_games_files` |
| 69 | The watcher pushes a state only if the server still has the one this device last synced. | Old states replace newer ones with no one playing. | `test_save_watcher.py::test_state_is_pushed_only_from_the_synced_baseline` |
