# Pick-order qualification calibration and replay

The calibrate/evaluate commands assess pick-order reconstruction only; preflight checks metadata declarations. It does not accept games,
change annotations, refresh sources, inspect media, train a model, or change serving.
Recommendation quality and win probability are outside this policy kind.

The real benchmark and numerical-policy acceptance criteria for #78 remain unmet
until the private inputs below are supplied. No real calibration threshold, sample
requirement or approval is supplied by this change. The public tests use explicitly
synthetic games and illustrative numbers; those numbers are not recommended defaults.

## Synthetic selector execution-isolation proof

The separate Linux `selector-isolation` CI job runs this bounded software check:

```bash
docker pull python:3.12-slim
python -m backend.scripts.prove_selector_isolation prove --output /existing/output-directory/selector-isolation.json
```

The output must be a new file. There is no real-data input option. The launcher
stages an explicit source allowlist and the committed, explicitly synthetic fixtures
from the current Git revision. It mounts only that code and five calibration/input
documents, including the evaluation identity manifest and its evidence hash. It
does not mount evaluation predictions/references, the checkout, private directories,
credentials or a Docker socket. Neither the production Dockerfile nor serving is used.

The resolved image ID is used for both containers. The launcher inspects the actual
container configuration before execution: UID/GID 65534, no network or IPC, no added
capabilities, no-new-privileges, read-only root/code/inputs, 128 MiB memory, one CPU,
32 processes, limited open files/file sizes, 60-second execution timeout, and bounded
temporary filesystems (16 MiB `/tmp`, 4 MiB `/output`). No host write directory is
mounted. The observer reads and hashes an allowed calibration file, attempts an
actual read of the excluded synthetic held-out canary, checks read-only input/code
access and absence of a Docker socket, then runs the existing public `calibrate`
command inside that same container. Calibration outputs stay in its bounded tmpfs.

A second, test-only unsafe control adds exactly one read-only mount containing the
synthetic held-out predictions and references. The same observer must detect that
canary's exact hash and stop before selection. This control never exposes private
material or relaxes the other container restrictions.

The JSON proof binds the Git revision, exact staged source/input/canary hashes,
selector command, generated policy hash, resolved image ID/digests, Docker versions,
inspected isolation configuration and both observations. CI prints this synthetic
report even on a failing proof. Missing Linux/Docker/image support, a readable canary
in the restricted container, a failed selector, or an undetected unsafe control
returns nonzero with `NOT_PROVEN`; there is no successful local skip. A standalone
`observe` command supplies observations only and cannot report an isolation `PASS`.

This is evidence for the recorded synthetic execution boundary, not a hostile-kernel
or hostile-Docker-daemon sandbox claim. Local host tests do not establish Linux
isolation. Until the actual CI job succeeds, the Linux proof remains **NOT_PROVEN**.
Even a proof `PASS` leaves real-data admissibility, untouched reference independence,
policy approval, and numerical calibration unmet; qualification stays disabled.

## Metadata-only preflight

Before assembling calibration or evaluation payloads, the separate preflight accepts
a dedicated identity/custody/exposure manifest. It does not recover metadata from
mixed receipts and does not open, resolve, hash, or verify any referenced proposal,
label, OCR, media, evaluation, custody-audit or review-record file. Only the supplied
metadata manifest and the separately supplied identity-only exclusion registry are
read. Prepare these declarations through an authorized metadata process first.

The preflight is an additive partial foundation for #78. It does not calibrate a
threshold, evaluate order accuracy, establish empirical admissibility, qualify a
game, authenticate a person, or enable automatic acceptance.

Create the access-restricted private root and its output parent before running:

~~~powershell
python -m backend.scripts.replay_order_qualification preflight --metadata-manifest private/qualification/identity-custody-manifest.json --exclusion-registry private/qualification/exclusion-registry.json --output private/qualification/metadata-report-v1.json --private-root private/qualification
~~~

The metadata manifest is a schema-version-1 object with exactly these fields:

| Field | Contract |
| --- | --- |
| kind | order_qualification_metadata_manifest |
| schema_version, version | Integer 1 and a distinct, nonempty version identifier. |
| data_origin | real or synthetic. Positive software fixtures remain synthetic. Neither value enables a gate. |
| exclusion_registry_sha256 | Exact bytes of the supplied exclusion registry, checked before its decoding. |
| roles | Exactly custodian, policy_selector, independent_evaluator and reference_reviewer, each an opaque actor identifier. One declared holder per role in this manifest. |
| custodian_overlap_audits | A list of role, record_id and sha256 bindings for every role whose holder also holds custodian. No audit bytes are opened. Unsupported or repeated audit roles are rejected. |
| games | Nonempty identity/exposure records described below. |

Each game has exactly game_id, source-qualified match_id, layout_id, partition,
exclusion_status, historical_holdout_lineage, reference_provenance, custody_record,
exposure and payload_references. Identity strings are nonempty canonical strings:
no surrounding whitespace or control characters, with a maximum of 512 characters.
The runner cannot establish that supplied identities correspond to a real source.
Repeated games, repeated matches within one partition, and shared matches across
partitions are rejected even if their layout declarations differ. Partition is
calibration or qualification_evaluation.

- exclusion_status is not_listed, excluded or unknown. It must agree with the
  hash-bound registry's game/match membership. Matching is by match irrespective of
  layout. Excluded evaluation matches block; matching excluded calibration material
  may remain disclosed only for calibration, development, gallery_source or
  smoke_test reasons. Any reserved_evaluation or retired_holdout entry blocks that
  whole match from calibration across layouts and game IDs, even if another entry
  calls it development. The registry supplies no release or reallocation authority.
  Not listed does not prove absence of unregistered exposure.
- historical_holdout_lineage is none, retired, protected or unresolved.
  Unresolved lineage and protected holdouts block. A retired holdout cannot return
  to calibration or evaluation. A declaration cannot perform retirement, authorize
  reallocation or clear a protection.
- reference_provenance is independent_blind, proposal_assisted or missing.
  Independent-blind declarations with prior machine-answer exposure conflict.
  Proposal-assisted calibration remains disclosed and requires declared exposure;
  evaluation requires independent-blind references. Missing references block.
- custody_record contains exactly a record_id and SHA-256 binding. This is an opaque
  reference, not proof of custody or authority.
- payload_references is a list of kind, path and sha256 declarations. Kind is
  proposal, labels, ocr, media or evaluation. Paths are relative forward-slash
  references without traversal, drive prefixes or backslashes. The path and hash
  are checked as metadata only; targets need not exist and are never accessed.

The exposure object has exactly these independent fields:

| Field | Values and meaning |
| --- | --- |
| capture | complete, interrupted, failed, none or unknown; retained as capture status only. |
| proposal_generation | yes, no or unknown; generation alone does not prove anyone inspected an answer. |
| developer_inspection | yes, no or unknown; inspected evaluation material blocks. |
| policy_selection_access | clear, exposed or unknown; exposed means the policy selector saw this case's answers/results before policy freeze. It blocks evaluation, while calibration access remains disclosed. |
| evaluator_prefreeze_result_access | clear, exposed or unknown; evaluation results received before identity/policy freeze block. |
| blind_reviewer_answer_exposure | clear, exposed or unknown; prior machine-answer exposure cannot be called an independent-blind reference. |

Any unknown exposure remains a blocker. Capture or proposal-generation existence
does not by itself establish answer exposure. Custodian overlap needs an explicit
bound audit declaration; that declaration never waives an access restriction.
The preflight does not invent a blanket conflict matrix for other shared role
holders. Broader independence requirements still need an accountable approved policy.

The registry retains its existing version-1 format: version and entries, plus an
optional matching canonical exclusion_registry_id. Each entry has only game_id,
liquipedia_match_id, layout_id, reason and source. The preflight rejects unexpected
fields in both metadata inputs, including embedded payload values, and rejects
duplicate JSON keys and unsupported schemas without echoing them. Original bytes
are unchanged. Reports are new files within the private root and never overwrite.

Exit 0 means metadata_checked, including when declared blockers remain. Read
metadata_valid, metadata_requirements_satisfied, metadata_blockers and the separate
capture/exposure/provenance counts. Metadata schema rejection exits 1. In every
case empirical_admissibility_established, qualification_gate_enabled and
automatic_acceptance_performed remain false. The report omits identifiers, actor
details, payload values and local paths; its verification digest is deterministic,
while run ID and execution time are separate.

Metadata declarations and hashes do not authenticate human independence, establish
source truth, or prove unrecorded access never occurred. Real source/reference
verification, unresolved lineage resolution, numerical requirements, independent
evaluation and explicit policy approval remain outstanding. Synthetic fixtures
prove CLI and file-boundary mechanics only.

## Freeze before opening evaluation results

1. An authorized data steward selects identity-only calibration and evaluation
   manifests. Use one game from each distinct, source-qualified match and one
   layout, recognition version and commitment-rule version per cycle. The two
   partitions must share neither game nor match. Existing development, calibration,
   gallery, smoke-test and retired-holdout exclusions stay outside evaluation.
   Match exclusions apply across layouts; a different layout cannot clear a match's
   reservation or prior exposure.
   Reserved-evaluation and retired-holdout matches also stay outside calibration;
   the runner rejects them before opening either partition's answer evidence.
2. Freeze the calibration evidence and proposed numerical requirements. A separate
   evaluation custodian freezes the untouched evaluation evidence without showing
   its results to the person selecting thresholds. Its identity manifest commits
   the calibration-manifest, requirements and exclusion-registry byte hashes.
3. Run `calibrate`. It checks identities and hashes before decoding calibration
   evidence. It never opens the evaluation payload. Recognition candidates are only
   observed calibration scores; select the candidate admitting the most games while
   meeting the proposed calibration precision, coverage and minimum qualified count.
   Break a tie with the higher threshold. No qualifying candidate produces a null
   threshold and an explicit disabled decision.
4. The policy owner reviews the concrete proposed values and calibration disclosure,
   then supplies an explicit approval record bound to the exact policy bytes.
   The immutable policy retains `approval_status=pending`; the separate approval
   record supplies sign-off. Editing a policy invalidates its approval.
5. Run `evaluate` once the frozen policy and approval exist. It validates the frozen
   contract and approval chronology, then rederives the threshold and all numerical
   requirements from the exact precommitted calibration and requirements bytes before
   opening evaluation evidence. A new approval cannot authorize edited policy values
   against an existing frozen evaluation contract. Missing
   approval leaves that payload unopened. Changes to the calibration material,
   proposed numerical requirements, components or exclusions require a new policy
   cycle. An evaluation that informed development or tuning must be retired under
   the existing exclusion policy; do not claim it is untouched again.

All hashes cover exact file bytes, with no line-ending normalization. Hashes prove
identity, not that a reviewer was blind or that an approval was authorized. Private
review and approval records must establish those facts; the runner validates their
supplied attestations and does not authenticate people or reopen their media.
The evaluator implementation is the one exception: its source hash uses UTF-8 LF
line endings for cross-platform checkout compatibility. The policy pins this hash
and `exact-unordered-seven-batch-order-v1`; changed evaluation code or metric
definitions require a new frozen policy cycle.

## Public commands

Create an access-restricted private directory first. Both output files must be new
files below the explicitly designated `--private-root`, with existing parents.
The caller is responsible for that directory's operating-system permissions. The
command resolves paths, refuses escapes and existing files, and never overwrites.

```powershell
python -m backend.scripts.replay_order_qualification calibrate `
  --calibration-manifest private/qualification/calibration-manifest.json `
  --evaluation-manifest private/qualification/evaluation-manifest.json `
  --exclusion-registry backend/data/pick_order_exclusions.json `
  --calibration-results private/qualification/calibration-evidence.json `
  --requirements private/qualification/proposed-requirements.json `
  --policy-output private/qualification/policy-v1.json `
  --output private/qualification/calibration-report-v1.json `
  --private-root private/qualification

python -m backend.scripts.replay_order_qualification evaluate `
  --calibration-manifest private/qualification/calibration-manifest.json `
  --evaluation-manifest private/qualification/evaluation-manifest.json `
  --exclusion-registry backend/data/pick_order_exclusions.json `
  --calibration-results private/qualification/calibration-evidence.json `
  --requirements private/qualification/proposed-requirements.json `
  --policy private/qualification/policy-v1.json `
  --approval private/qualification/policy-v1-approval.json `
  --evaluation-results private/qualification/evaluation-evidence.json `
  --output private/qualification/evaluation-report-v1.json `
  --private-root private/qualification
```

`calibrate` exits 0 only when it produces a calibrated proposal. That is not approval
or readiness. `evaluate` exits 0 only for a passing, approved real-evidence decision;
synthetic evidence always leaves `qualification_gate_enabled=false` and exits 1,
even if `evaluation_passed=true` demonstrates successful software mechanics.
No action in either mode performs automatic acceptance or modifies another file.

## Private input contracts

All documents are schema version 1 objects. Keep genuine manifests, evidence,
requirements, policies, approvals and reports private and out of commits.

| Document | Required fields |
| --- | --- |
| Identity manifest | `kind=order_qualification_manifest`; distinct `version`; `partition=calibration` or `qualification_evaluation`; `data_origin=real` or `synthetic`; `frozen_at`; `recognition_version`; `commitment_rule_version`; exact `evidence_sha256`; `games` containing only identity metadata |
| Game identity | Nonempty `game_id`, source-qualified `match_id`, and `layout_id`. Repeated matches within either partition and any cross-partition overlap are rejected. |
| Evaluation manifest additions | `untouched=true`; `results_exposed_before_policy=false`; exact `calibration_manifest_sha256`, `requirements_sha256`, `exclusion_registry_sha256` precommitted before calibration. These are honest exposure declarations, not an override for retired data. |
| Evidence | `kind=order_qualification_evidence`; `games` with exactly the selected IDs, no extras or duplicates. Each record has capture status, usable-evidence status, recognition status/score, commitment status/version, proposed batches and reference provenance. |
| Proposed requirements | `kind=order_qualification_requirements`; `version`; `policy_version`; every numerical field below. There are no omitted-field defaults. |
| Approval | `kind=order_qualification_approval`; `policy_sha256` of the exact generated file; matching `policy_version`; `approved=true`; genuine private `approval_record_id`; matching `data_origin`; honest `approved_at`. The record ID references accountable sign-off without publishing a person's identity. |

The existing version 1 exclusion-registry format is reused unchanged. Its original
file bytes and canonical registry ID are both frozen in the policy lineage.
Unknown versions, changed hashes, mismatched components, excluded evaluation matches,
unreadable input and malformed schemas yield safe disabled reports.

Dates may retain day precision (`YYYY-MM-DD`). Offset-aware ISO timestamps are also
accepted. A day describes the full day, not an invented midnight review time. If
that precision cannot establish manifest freeze before policy calibration, or
approval after policy freeze and before replay, the decision is disabled. Generated
run timestamps describe the command's execution, never a human review.

### Numerical requirements and commitment

| Numerical field | Meaning |
| --- | --- |
| `minimum_order_precision` | Required exact-order proportion among all policy-qualified games, in `(0,1]`. |
| `minimum_coverage` | Required policy-qualified fraction of every selected game, in `(0,1]`; applied during calibration and evaluation. |
| `minimum_calibration_qualified_games` | Positive integer qualified-game count required when selecting an observed recognition threshold. |
| `minimum_evaluation_games` | Positive integer count of selected evaluation games from distinct matches. |
| `minimum_evaluation_qualified_games` | Positive integer count required for the evaluation precision denominator. |

These fields and the selected recognition threshold are concrete numerical-policy
deliverables requiring explicit owner approval before independent evaluation.
The runner supplies no real values. The approval pins the complete final policy,
including those fields and its recognition/commitment versions.

Every evidence row supplies `capture_status=complete|interrupted|failed`, boolean
`usable_evidence` and `identities_complete`, and a finite `recognition_min_score`
in `[0,1]`. `commitment_status=verified|missing|uncertain` is separate and must use
the frozen `commitment_rule_version`. A declared verified commitment requires a
`commitment_evidence_sha256`. This is a reference to supporting private evidence;
the runner does not inspect those underlying bytes. Capture failures remain visible
in the capture-status counts even if saved material is usable.

Eligibility always requires all of: a valid complete order, usable evidence,
complete recognition meeting the frozen threshold, and verified commitment under
the frozen rule. High recognition or a complete proposal alone cannot qualify.
There is no switch to lower commitment criteria. An alternative rule requires a new
version, calibration, independent evaluation and concrete approval.

### Reference labels and unordered pairs

Each `reference` has `provenance`, boolean `reviewed`, boolean
`machine_answers_shown`, and its seven `batches` when known:

| Provenance | Required disclosure and use |
| --- | --- |
| `independent_blind` | The reviewer established the reference without first seeing machine answers; `machine_answers_shown=false`. Required for every evaluation reference. |
| `proposal_assisted` | The reviewer saw machine answers before finalizing the reference; `machine_answers_shown=true`. Disclosed calibration material only; it is never independent gold. |
| `missing` | No reviewed reference; `reviewed=false`. It cannot silently disappear from the evaluation denominator. |

Contradictory exposure fields are rejected. A declaration of independence cannot
replace the private review record establishing it.

Both proposed and reference orders use B1, {R1,R2}, {B2,B3}, R3, R4, {B4,B5}, R5,
with batch sizes 1,2,2,1,1,2,1 and ten unique heroes. Equality ignores order within
each pair and preserves the order between batches. Partial or duplicate orders are
incomplete; seven batches are never counted as seven independent observations.

## Observable decisions

The aggregate report has a `run_id`, explicit CLI entry point and actual UTC start
time. `verification` and its SHA-256 are stable for repeated evaluation of the same
frozen inputs; run metadata is separate. The digest covers the UTF-8, sorted-key,
two-space-indented JSON plus final newline used by the command.

Completeness, usable evidence, recognition, commitment and capture status have
separate counts. Completeness and qualification coverage use all selected games.
Exact-order precision uses all qualified games and is null unless every one has a
complete independent reference; assisted or missing labels are not dropped to
manufacture precision. Every selected evaluation game also needs an independent
reviewed reference for the gate to pass. Reports disclose provenance categories,
the frozen numerical values, sample unit and actionable failure codes.

The unit is one game per distinct match. All proportions are descriptive; this
implementation makes no confidence-interval or population-accuracy claim. It does
not treat correlated crops or batches as independent games. Sample sufficiency is
the explicitly approved minimum, not a statistical guarantee inferred by code.

Reports verify the supplied files' byte hashes and lineage. They explicitly say
`underlying_evidence_bytes_checked=false`; media, external review records, reviewer
independence and approval authority still need the private evidence audit. Reports
and stdout omit game identities, labels, reviewer details, local paths, raw errors
and exception traces. Keep even aggregate operational reports private.

## Exact outstanding human/evidence inputs

No protected labels or media were opened for this implementation. Software success
on synthetic inputs does not complete the benchmark, calibration or approval work.
The next review request is bounded to one layout and one recognition/commitment
version, with exactly the identity membership frozen below; it requests no new media
collection or processing.

| Needed input | Human task before the next dependent action |
| --- | --- |
| Concrete proposed numerical requirements | Provide precision and coverage targets plus calibration/evaluation sample minima in the fields above. They remain proposed until the complete calibrated policy is explicitly approved. |
| Authorized identity-only sampling plan | Select exactly the proposed calibration and evaluation counts from distinct source-qualified matches, restricted to one layout/version. Freeze the exact private IDs before opening payloads. Exclude existing protected holdouts and all development/tuning matches from evaluation. If the authorized inventory cannot meet the counts, record that shortfall and keep the gate disabled. |
| Calibration reference records | Supply reviewed orders and honest independent-versus-assisted exposure for those selected calibration identities, with machine outputs and separate recognition/commitment evidence. No unreviewed proposal becomes a reference. |
| Untouched evaluation reference records | An independent reviewer supplies complete seven-batch references for the selected evaluation identities without seeing proposed answers first. Preserve supplied timestamp precision and any earlier exposure; retire contaminated selections. |
| Frozen manifests and concrete approval | Custodian freezes evidence hashes and the precommitted calibration contract. Policy owner then approves the resulting exact policy byte hash after reviewing its concrete values and provenance. Do not tune those values after evaluation results become visible. |

Until those real inputs and approval exist, automatic qualification remains disabled.
