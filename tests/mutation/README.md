# Mutation check for the contextual scorer characterization suite

`contextual_scorer_mutations.py` shows that `tests/test_contextual_scorer_characterization.py`
can actually fail. It breaks one expression of `backend/services/modeling/contextual_mvp.py` at a
time and runs the suite; a mutant that leaves the suite green *survived* and marks behavior the
suite does not pin. A characterization suite cannot start red, so this stands in for "red before
green". It shows sensitivity only: it does not show that the scorer is right, that the model is
good, or that the real serving artifact behaves like the synthetic snapshot.

## What the tool does and does not touch

- The scorer source is altered **in memory**: a patched `SourceFileLoader.get_code` compiles the
  mutated text for `backend.services.modeling.contextual_mvp` in a fresh interpreter per run. No
  file on disk is written or edited and no bytecode is cached, so a crash cannot leave a mutated
  scorer behind. `git status` must show nothing under `backend/` afterwards.
- It reads the scorer's source file and runs the synthetic suite. It never opens the serving
  artifact, the golden file, `backend/data` or any dataset, and it runs no other test file.
- Only a genuine test failure (pytest exit status 1) counts as a kill. A mutant that cannot
  import or collect reports `ERROR`, never a kill. The unmutated baseline must pass first.
- Each mutation names the exact source text it replaces and how many times that text occurs. If
  the scorer is edited so a pattern no longer matches, the tool stops with
  `pattern occurs Nx, expected Mx` instead of silently skipping the mutant.

## Reproduce

Use an interpreter that has the repo's backend dependencies (fastapi, pandas, xgboost, scikit-learn
...) **and** pytest. From the repository root:

```powershell
python tests/mutation/contextual_scorer_mutations.py                 # baseline, then every mutant
python tests/mutation/contextual_scorer_mutations.py --list          # names only
python tests/mutation/contextual_scorer_mutations.py --only "late"   # name substring
```

Exit status is 0 only if the baseline passes and every selected mutant is killed. A full run
takes about 1.5 minutes (one fresh interpreter per mutant). pytest runs with `-x`, so the
"first failing test" column is the first failure in file order, not the only test that fails.

`ML2_EXTRA_SITE_PACKAGES` (optional) appends one directory to the end of `sys.path` in each
child. It exists for machines where pytest is installed in a different interpreter than the app
dependencies, as on the author's workstation; the recorded run below used it. Nothing is installed.

To compare against another revision of the suite, save it to a file and pass `--suite`:

```powershell
git show 1307bb5:tests/test_contextual_scorer_characterization.py > old_suite.py
python tests/mutation/contextual_scorer_mutations.py --only "late" --suite old_suite.py
```

To add a mutation, append a `Mutation(name, old, new)` to `MUTATIONS` (use `which`/`copies` when
the text occurs more than once), run the tool, and fix the suite if the mutant survives.

## Recorded results

- Date: 2026-12-22. Scorer source: unchanged `origin/main` `cf164d6`. Suite: this branch.
- Environment: Windows 11; Python 3.12.5 (repo `.venv`) with pytest 9.0.2 and Ruff 0.15.8 from a
  second Python 3.12 install via `ML2_EXTRA_SITE_PACKAGES`.
- Baseline: `208 passed, 8 skipped` (the 8 skips are the symlink variant of the read-guard test on
  a Windows account without symlink rights; Linux CI runs them).
- Result: **31 killed, 0 survived, 0 errors of 31.**

| result | mutation | first failing test |
|---|---|---|
| killed | smoothing denominator | test_first_blue_pick_matches_worked_scores_ranks_and_components |
| killed | weights ignored | test_first_blue_pick_matches_worked_scores_ranks_and_components |
| killed | tie-break reversed | test_first_blue_pick_matches_worked_scores_ranks_and_components |
| killed | pick phase_bans boundary | test_ally_and_enemy_context_is_averaged_and_independent_of_list_order |
| killed | pick phase_index boundary | test_pick_turn_and_batch_metadata_for_every_pick_count[pick6] |
| killed | open-pair trim on requested side | test_non_strict_preview_for_the_other_side_during_an_open_pair_current_behavior |
| killed | open-pair trim drops first-listed pick | test_second_pair_member_state_scores_like_the_state_before_the_pair_started[4] |
| killed | open-pair trim never applied | test_open_pair_member_is_ignored_as_context_and_excluded_from_candidates |
| killed | open pair at count 4 never trimmed | test_second_pair_member_state_scores_like_the_state_before_the_pair_started[4] |
| killed | open pair at count 8 never trimmed | test_second_pair_member_state_scores_like_the_state_before_the_pair_started[8] |
| killed | late open pair drops first-listed pick | test_second_pair_member_state_scores_like_the_state_before_the_pair_started[8] |
| killed | strict side check removed | test_strict_pick_rejections_use_exact_messages_in_current_check_order[kwargs2-It is currently blue's pick turn, not red's.] |
| killed | list size limit 6 | test_a_sixth_entry_in_any_list_is_rejected_before_other_checks[picks-blue_picks] |
| killed | ban_rate denominator | test_ban_scores_are_phase_team_frequencies_with_zero_count_evidence_sorted_by_name |
| killed | rerank_pool_size ignored | test_top_k_and_rerank_pool_size_boundaries_on_a_small_candidate_set |
| killed | turn_override pick always false | test_non_strict_preview_for_other_side_scores_with_requested_side_statistics |
| killed | inference mode inverted | test_open_pair_member_is_ignored_as_context_and_excluded_from_candidates |
| killed | closer profile boundary | test_pick_turn_and_batch_metadata_for_every_pick_count[pick6] |
| killed | ban phase boundary | test_second_phase_ban_uses_phase_two_counts_and_empty_counts_mean_all_fallback |
| killed | bool top_k accepted | test_top_k_must_be_an_int_from_one_to_twenty[picks-True] |
| killed | prior_score not mirrored | test_first_blue_pick_matches_worked_scores_ranks_and_components |
| killed | bans not excluded from candidates | test_second_phase_ban_uses_phase_two_counts_and_empty_counts_mean_all_fallback |
| killed | limitations shared not copied | test_none_lists_equal_empty_lists_and_caller_lists_are_never_mutated |
| killed | pick terminal off by one | test_terminal_states_reject_both_actions_before_prefix_checks |
| killed | ban terminal off by one | test_non_strict_bans_still_reject_terminal_and_invalid_lists |
| killed | ban phase-two pick requirement | test_second_phase_ban_uses_phase_two_counts_and_empty_counts_mean_all_fallback |
| killed | duplicate check removed | test_non_strict_bans_still_reject_terminal_and_invalid_lists |
| killed | fallback reason text | test_ban_scores_are_phase_team_frequencies_with_zero_count_evidence_sorted_by_name |
| killed | unordered context made ordered | test_ally_and_enemy_context_is_averaged_and_independent_of_list_order |
| killed | pick_order off by one | test_non_strict_preview_for_other_side_scores_with_requested_side_statistics |
| killed | complete_bans flag | test_non_strict_picks_accept_missing_or_partial_bans_and_report_incomplete_knowledge |

### Late-pair mutants against the previous suite revision

The late-pair tests were strengthened after review: the open-pair states at pick counts 2, 4 and 8
now contain heroes with distinct conditional statistics, so a wrong trim changes every visible
score. Run against the previous revision (`1307bb5`, 163 tests), the three "late" mutants gave:

| mutation | previous suite (`1307bb5`) | this suite |
|---|---|---|
| open pair at count 4 never trimmed | killed (by an explicit-statistics test) | killed |
| open pair at count 8 never trimmed | **survived** | killed |
| late open pair drops first-listed pick | **survived** | killed |

## Limits

The mutation list is hand-chosen, not exhaustive, and every mutant is a single-expression edit.
Surviving no mutant here says nothing about mutations that are not listed. The synthetic weights
and `games = 17` are chosen for hand arithmetic, so a change to the frozen production weights or
to the `/ 17` literal's relation to `counts["games"]` is not detectable by this suite (the
`ban_rate` mutant above changes the literal itself, which the suite does see).
