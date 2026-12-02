# Bound custodian execution

`backend.scripts.authorized_custodian_execution` adds a public supervised projection
path for honestly declared `data_origin: real` maps. The ordinary synthetic exporter,
validator and proof remain strict. This capability does not require pre-extracted
identities: it uses the existing fixed producer adapters inside the custodian runtime.

Current implementation/testing authorization covers wholly synthetic files and
fictional approval fixtures only. Actual protected execution requires separate
external approval of a concrete exact package. No actual inventory acceptance,
reference labels, numerical policy, source rights, training or gate enablement is
provided by this software.

## Public commands

After an external operator has approved the exact package and provided the record
hash through a trusted channel, the independently authorized Linux runtime can run:

```bash
python -B -m backend.scripts.authorized_custodian_execution project-authorized \
  --package /approved/metadata/execution-package.json \
  --authorization /approved/metadata/execution-record.json \
  --authorization-sha256 <independently-provided-record-sha256>
```

The referenced image must already exist locally by resolved `sha256:` ID with
repository digests. This command does not pull images, start Docker Desktop,
install dependencies, discover inputs or upload files.

Validate a released bundle without mounting or reopening any original source:

```bash
python -B -m backend.scripts.authorized_custodian_execution validate-authorized \
  --bundle /approved/released/revision-1 \
  --authorization-sha256 <independently-provided-record-sha256> \
  --receipt-sha256 <independently-trusted-supervisor-output-receipt-sha256>
```

Optional `--registry-output /existing/private/parent/new-registry.json` creates a
new narrow registry only when accepted-contract metadata can represent every
restriction. A partial quarantine always withholds it. Existing outputs are refused.
The second pin comes from the trusted custodian supervisor's completed output and
is passed through downstream custody; a consumer must not derive its expected pin
from an untrusted bundle. Input approval alone cannot authenticate invented or
rehashed projection output. Trusted automated refreshes may pass this output pin
without a new weekly human signoff.

## Exact metadata contracts

Packages, execution records and coverage acceptances use canonical UTF-8 JSON:
sorted keys, two-space indentation, one final LF, finite JSON values and no duplicate
keys. All SHA256 values bind exact bytes. Source maps retain their existing exact-byte
hash contract and may use any valid JSON formatting. Version fields are integer 1.

An execution record contains exactly `schema_version`,
`kind: custodian_execution_authorization`, opaque `record_id`, `basis`,
`package_sha256`, `source_map_sha256`, `mode`, and `coverage_acceptance_sha256`.
`basis` is `external_operator` or the explicitly fictional `fictional_fixture`.
The public real-execution command rejects fictional records; only the synthetic
proof's internal fixture path can exercise container execution with those records.
The independent CLI hash pins this record; the record pins the complete package,
source map, mode and optional coverage acceptance. A filename, a hash or a
self-authored record does **not** authenticate approval or confer authority.
The external operator must supply an actually authorized record and its trusted
hash. A validated automatic refresh may issue a new record inside an unchanged
previously accepted authority contract; weekly manual signoff is not required.

The package contains exactly:

| Field | Binding |
| --- | --- |
| `schema_version`, `kind` | `1`, `custodian_execution_package` |
| `mode` | `partial_quarantine` or `accepted_contract`, matching the execution record |
| `source_root` | Absolute approved resolution boundary; this directory is never mounted |
| `source_map` | Exact metadata `path` and `sha256`; the map must honestly declare real origin |
| `mounts` | Ordered exact source ID, relative `path`, `sha256`, and opaque `/sources/source-000.json` target for every mapped file; no additional file/directory mount |
| `code_revision`, `code_sha256` | Exact Git revision and every file in the fixed `prove_exporter_isolation.SOURCE_NAMES` allowlist; running/staged code must match the pinned Git bytes, with checkout CRLF normalized only for code comparison |
| `image_id` | Resolved image ID, never a mutable tag |
| `output_root`, `output` | Existing absolute parent and a new bounded output path |
| `previous_bundle` | Null, or explicit metadata directory `path`, `receipt_sha256` and independently bound `authorization_sha256`; no embedded source reference is followed |
| `coverage_acceptance` | Null for quarantine; otherwise exact separate acceptance metadata `path` and `sha256` |

An accepted-contract coverage record contains exactly `schema_version`,
`kind: custodian_coverage_acceptance`, opaque `record_id`, `contract_sha256`,
`coverage: comprehensive`, `accepted_at`, `recorded_at`, and `provenance`.
Either timestamp may be null when unknown; supplied times must have an explicit
offset. The approval event time and recording time remain distinct. Provenance is
`external_record` or `user_relayed_verbal`; an honestly unknown verbal event time
never needs to be invented. These declarations do not authenticate the person or
make the implementation-scope approval into actual source-coverage acceptance.
The contract hash binds
the canonical source-map `contract` object, including its declared authority owner,
namespaces, kinds and coverage. The execution record separately pins these acceptance
bytes. This records a supplied external scope acceptance; the software cannot
authenticate its issuer, global completeness, currentness or absence of exposure.
No such actual accepted contract is supplied by a fixture or by this change.

An acceptance may additionally carry a `revisions` list. Each entry has exactly
`previous_authority_sha256` (the immediate predecessor exclusions-file hash),
`previous_contract_sha256` (canonical predecessor contract), `authority_revision`,
and `resolutions`. Each resolution has only `record_sha256`, the canonical hash of
one exact prior record containing UNKNOWN assertions. One newly introduced entry
may bind the current revision and predecessor; earlier entries must remain
unchanged. An explicitly accepted material contract change needs such an entry,
including an unknown-to-named authority-owner update. A coverage acceptance alone
cannot silently retarget an unrelated predecessor or erase the revision ledger.

## Guard order and runtime

Before source mounting or byte access, the supervisor checks the independent
execution-record pin, package/map/mode/acceptance bindings, exact mount list,
source kinds/layout coverage, path containment and symlink/junction components,
new output, pinned code allowlist/revision and resolved image. Missing approval,
changed bindings, unsupported declarations or absent runtime fail with fixed safe
codes. Sources are statted only; their hashes are not computed on the host.

The supervisor stages only reviewed code and bounded metadata. Each approved
source file gets its own read-only opaque mount. No containing source directory,
checkout, private directory, environment file, credential, Docker socket or host
output directory is mounted. It reuses the existing inspected profile: UID/GID
65534, network/IPC disabled, no capabilities, no-new-privileges, read-only root,
128 MiB memory, one CPU, 32 processes, bounded temporary output, file sizes and
open files, and a 60-second execution timeout. At most 64 files, each at most
16 MiB, are admitted. The actual container configuration is checked before start.

Only inside that boundary are exact source bytes hash-checked and decoded by fixed
adapters. Source drift rejects before projection. Embedded paths/URLs are never
followed. Only schema-checked identity metadata leaves the worker. A second
inspected container receives code and the released metadata only; it cannot access
the mixed sources. The released bundle has `exclusions.json`, `candidates.json`,
`receipt.json`, `execution.json`, and the supervisor's `validation.json`; an eligible
accepted-contract run may also produce `registry.json`.

The execution envelope binds record/package/map and actual inspected configuration
hashes without releasing host source paths. Released metadata validation checks
these bindings and history without treating a stored runtime assertion as a fresh
inspection. Only the current supervisor reports `current_runtime_inspection_performed`
and `runtime_isolation_verified` after inspecting both current containers.
Human identity, completeness and both qualification gates remain unestablished/false.

Unexpected supervisor exceptions retain `execution_input_or_output_invalid` and
report one fixed `failure_phase`: `supervisor_bindings`, `supervisor_runtime_setup`,
`supervisor_staging`, `supervisor_projection`, `supervisor_metadata_validation`,
`supervisor_publication`, or `supervisor_cleanup`. The phase identifies the current
supervisor operation, including its runtime cleanup; it does not establish whether
source bytes were opened or read. Exception text, paths and runtime output are never
included. Parsed worker rejections keep their existing `restricted_projection`
phase and allowlisted worker code; `source_hash_mismatch` remains unchanged.

## Quarantine, accepted scope and history

`partial_quarantine` initially permits authority sources only (`experimental_holdout`
and `consistency_selection`); it needs no candidate input. It always adds a quarantine
blocker and withholds the narrow registry and candidate clearance, including when
all supplied metadata looks complete. Unknown authority, exposure, lineage,
currentness and coverage remain explicit blockers.

`accepted_contract` requires the separately bound external comprehensive scope
acceptance. It uses the existing rich validation/adaptation rules. Unknown metadata,
conflicts, missing predecessor, unrepresentable restrictions or an incomplete
declared scope still block use. The acceptance record cannot clear a reserved or
retired match. Historical reservation and exposure records are retained across
refreshes; contract changes require a new accepted cycle. No missing actual registry
or independent benchmark is assumed to exist.

For an explicitly resolved UNKNOWN record, the replacement must be the unique
record with the same namespace/game/match/layout/source identity in the declared
authoritative revision and the same exclusion/candidate projection. Its assertions
must be fully resolved. Original predecessor
records remain unchanged in the export history; their canonical hashes and the
externally pinned acceptance identify exactly which historical uncertainty was
resolved. Reporting/adaptation excludes only those resolved historical rows from
its effective view and reports historical/effective/resolved counts separately.
Every unlisted unknown remains blocking.
Positive `retired_holdout` and `reserved_evaluation` reasons remain restrictive
independently of reservation/lineage declarations, including after unknowns are
resolved. A candidate carrying either reason stays blocked, connected identities
inherit the restriction, and the narrow registry is withheld when it cannot
represent that candidate-source restriction.

Replacement facts must retain or strengthen known protected/reserved status,
preserve all known positive exposure and every alias/predecessor/successor edge,
and retain known retirement/successor lineage and protected/retired reasons.
Known reservation restrictions cannot become a calibration-permitting reason.
Missing/ambiguous replacements, unresolved targets, duplicate resolution claims,
wrong predecessor/contract bindings and any weakening reject the revision. This
does not release a reserved match, make exposed material untouched, establish
historical evaluation admissibility, authenticate a person or enable either gate.
Later unchanged-contract refreshes reuse the accepted ledger without new weekly
human signoff; changing or omitting its earlier entries is rejected.

## Synthetic verification and trust limits

`observe-fixture` accepts fictional records only and never opens caller-named
privileged source files. It substitutes the committed synthetic holdout fixture,
or its closed candidate/version-2 consistency variant with fixed identity fields, into an
owned temporary directory. No caller payload values enter either variant.
Its output is always simulation-only and
does not establish runtime isolation. `_project` and `_validate` are worker protocol
entry points, not approval interfaces; projection requires the physical restricted
worker observations and the supervisor's current execution context.

`prove-fixture --output /existing/private/parent/new-proof.json` runs the complete
supervisor on Linux using physically synthetic inputs and fictional records. It
exercises partial quarantine, rejected source drift, the accepted-contract branch,
and denied canary reads with intentionally unsafe exporter/validator controls.
It additionally projects a fixed version-2 consistency-selection variant into
partial quarantine, without replacing the original fixture/history checks. The
existing exporter CI job runs this check. Missing Linux/Docker support returns
nonzero `NOT_PROVEN`; host observations are never a successful proof substitute.
Logical real-origin metadata in these fixtures exercises the privileged input class;
the outer proof remains explicitly synthetic, with no real approval claim.

The host/operator, Git executable, Docker executable/daemon and kernel are trusted.
This is not protection against malicious host/root, forged external approval, or
an adversarial daemon. A concurrent source replacement may change which inode is
mounted; the in-container exact hash rejects drift, but the software cannot prove
that no unrecorded access or unseen authority supersession occurred. Do not run a
private package until its actual paths, code, runtime and approval are reviewed.
