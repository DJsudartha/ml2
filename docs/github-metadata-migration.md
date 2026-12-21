# GitHub Metadata Migration: Dry Run

This is the dry-run record and repeatable migration procedure for the issue-management taxonomy. GitHub labels, milestones, and issue assignments are live repository metadata; they are not created by merging these documentation files. Recheck the live state immediately before applying any command below.

## Snapshot and Blocker

Audit date: 2026-12-08. The GitHub API read returned 19 issues (16 open, 3 closed); none had a milestone assignment. The milestone catalog itself could not be read, so this does not establish that no milestones currently exist.

The live label inventory contained these 16 labels:

backend, blocked, bug, codex, dependencies, docs, feature, frontend, good first issue, infra, priority::low, priority:high, priority:medium, python, ready-for-agent, task.

None of the 21 standardized labels in [github-issue-management.md](github-issue-management.md#standard-labels) existed at audit time. Of the five compatibility roles documented by the repository, only ready-for-agent existed. The other four remain documented but absent. Wayfinder labels are a separate convention, not part of the 21-label taxonomy.

The actual after-state is unchanged: 16 labels, no milestone assignments on the 19 audited issues, and no issue metadata edits. The proposed additive taxonomy would bring the label inventory to 37 if all 21 standard labels are created; compatibility aliases are not included in that count. No existing label would be renamed or removed.

Live metadata writes were not available: gh auth status reported an invalid CLI token, and the connected GitHub tool exposed issue, branch, and pull-request operations but no create-label or create-milestone operation. No labels, milestones, issue labels, issue milestones, statuses, or dependencies were changed. The documentation pull request can proceed; metadata provisioning remains blocked until an authorized CLI or API with those write operations is available.

The dependency audit found no mismatch between native dependency edges and issue-body references. The legacy blocked label on #65 may be stale: its only native blocker, #64, is closed. T1–T10 dependencies remain as recorded in the issue table; #76 has ten native sub-issues, one closed at audit time.

## Issue Classification Dry Run

The table records the evidence-based proposal from the issue and dependency audit. “Owner decision” means leave that field unchanged until clarified. Existing issue state, labels, comments, body, history, and dependencies remain untouched by this dry run.

| Issue | State | Type | Areas | Priority | Risk | Milestone | Notes |
|---|---|---|---|---|---|---|---|
| #3 data scraper | Closed | type:feature | area:data-pipeline, area:backend | Owner decision | risk:high | Owner decision; M4 is plausible but historical assignment is unclear | Preserve closed state. |
| #4 login page | Open | type:feature | area:frontend | Owner decision | risk:medium | M6 | Frontend backlog supports M6. |
| #5 home page | Open | type:feature | area:frontend | Owner decision | risk:medium | M6 | Frontend backlog supports M6. |
| #64 consistency blockers in #63 | Closed | type:bug | area:computer-vision, area:data-pipeline, area:evaluation, area:backend | P1:high | risk:critical | M2 | Existing P1 evidence; closed by #63; do not reopen. |
| #65 calibrate layouts / dev gallery | Open | type:task | area:computer-vision, area:data-pipeline, area:evaluation | Owner decision | risk:high | M2 | Its only native blocker #64 is closed; preserve the potentially stale blocked label. |
| #66 blind 30+30 holdout | Open | type:task | area:evaluation, area:computer-vision, area:data-pipeline | Owner decision | risk:critical | Owner decision; M1 vs M2 is ambiguous | Preserve its existing dependency on #65. |
| #67 weekly review-only collection | Open | type:task | area:data-pipeline, area:infrastructure | Owner decision | risk:high | M4 | Preserve dependency on #66. |
| #76 contextual recommendations / weekly pipeline | Open | type:feature | area:ml, area:data-pipeline, area:evaluation, area:infrastructure, area:backend | Owner decision | risk:critical | None; spans M1–M5 | Preserve ten native T1–T10 sub-issues; one was closed at audit time. |
| #77 T1 incumbent baseline | Closed | type:task | area:ml, area:backend, area:data-pipeline | Owner decision | risk:medium | M1 | Preserve closed state and existing dependent edges. |
| #78 T2 qualification benchmark | Open | type:task | area:evaluation, area:computer-vision, area:data-pipeline | Owner decision | risk:critical | M1 | Preserve dependency on closed #77; no retroactive workflow gate. |
| #79 T3 draft-quality policy | Open | type:task | area:evaluation, area:ml | Owner decision | risk:critical | M1 | Preserve dependency on closed #77; no retroactive workflow gate. |
| #80 T4 qualified snapshots | Open | type:task | area:data-pipeline, area:computer-vision | Owner decision | risk:high | M2 | Preserve dependency on #78. |
| #81 T5 train matched candidates | Open | type:task | area:ml, area:data-pipeline | Owner decision | Owner decision; high vs critical needs confirmation | M3 | Preserve dependency on #80. |
| #82 T6 private weekly intake | Open | type:task | area:data-pipeline, area:infrastructure | Owner decision | risk:high | M4 | Preserve dependency on #80. |
| #83 T7 candidate evaluation | Open | type:task | area:evaluation, area:ml | Owner decision | risk:critical | M3 | Preserve dependencies on #79 and #81. |
| #84 T8 isolated serving | Open | type:task | area:backend, area:ml, area:infrastructure | Owner decision | risk:high | M4 | Preserve dependency on #81. |
| #85 T9 shadow processing | Open | type:task | area:data-pipeline, area:infrastructure, area:backend, area:ml | Owner decision | risk:high | M4 | Preserve dependencies on #82 and #84. |
| #86 T10 activation | Open | type:task | area:ml, area:backend, area:infrastructure, area:evaluation | Owner decision | risk:critical | M5 | Preserve blockers #83 and #85 and frozen-policy activation semantics; no per-candidate human gate. |
| #117 assisted slot interpolation | Open | type:feature | area:computer-vision, area:data-pipeline, area:backend | P3:low | risk:high | M2 | Existing P3 evidence. |

Priority is intentionally unresolved for 17 issues; the audit found support only for #64 and #117. #3, #66, and #76 have milestone ambiguity or no single milestone. #81 needs an owner decision on risk. Do not assign defaults to fill these gaps.

## Repeatable, Additive Procedure

Run from an authenticated repository checkout after reviewing this PR and taking a fresh metadata snapshot. Use GitHub CLI for writes as documented in [docs/agents/issue-tracker.md](agents/issue-tracker.md).

1. Record a fresh pre-migration snapshot of all labels, all open and closed issues with labels and milestones, and all milestones. Keep the snapshot outside the repository if it contains comments or private content.
2. For each missing standardized label, create it using the exact name, color, and description in github-issue-management.md. Skip an existing exact-name label. Do not use a force or update option, rename labels, delete labels, or change their descriptions/colors in place.
3. For each missing milestone, create M1–M6 using the scope and completion objective in github-issue-management.md; leave due dates unset. Skip an existing exact-title milestone and inspect its description before deciding whether it is equivalent.
4. Recheck the issue table against live issue bodies, comments, statuses, labels, milestones, and native dependency edges. Apply only fields without an owner-decision note and only when the current issue still matches the audited evidence. Add standardized labels alongside existing labels. Keep issue states and dependencies unchanged. Do not add a ready label automatically.
5. Verify the resulting label and milestone inventories and re-read each changed issue. Compare with the pre-migration snapshot and record every added label, milestone, and issue assignment.

Illustrative CLI calls for individual reviewed changes:

~~~powershell
gh label create "type:bug" --color "d73a4a" --description "Defect or behavior that fails an existing requirement."
gh api --method POST "repos/OWNER/REPO/milestones" -f title="M1 — Baseline and Evaluation Foundation" -f description="T1–T3: complete the baseline, qualification benchmark, and draft-quality policy against their approved acceptance criteria."
gh issue edit 64 --add-label "type:bug" --add-label "area:computer-vision" --add-label "P1:high" --add-label "risk:critical" --milestone "M2 — Draft Extraction and Qualification"
~~~

These calls are examples, not a command to blindly apply all rows. Inspect the live state first. The label create call fails if the label already exists; skip it on rerun. Issue label additions are additive. Milestones must be checked by exact title before creation. Do not create deadlines.

## Rollback and Recordkeeping

Keep the pre-migration snapshot and a change log identifying each label and milestone created and each issue field added. Roll back only changes recorded by this migration: remove only the newly added standardized labels from affected issues, restore each issue's prior milestone from the snapshot, and leave pre-existing labels, milestones, statuses, comments, history, and dependencies intact. Do not delete a created label or milestone as routine rollback; first verify it is unused and obtain owner approval. Never attempt rollback from memory when the snapshot is unavailable.

