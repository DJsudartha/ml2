# Custodian identity export

This stdlib CLI derives identities from directly mapped producer files. It does
not require an already-extracted identity inventory. Ordinary `export` and `validate`
remain synthetic-only: maps declaring `data_origin: real` are rejected. That declaration
is a phase guard, not proof that bytes are synthetic or an isolation mechanism.
Do not point this command at real protected sources under the present approval.

The separate [authorized execution supervisor](authorized-custodian-execution.md)
adds an honest privileged-input path with exact external execution-record bindings
and inspected runtime controls. Its implementation/tests use wholly synthetic
files and fictional approvals. No actual source inventory or real run is approved
by implementing that capability or passing its synthetic proof.

The approved cadence is initial and material source-authority/coverage contract
review by the custodian, followed by automatic validated versioned refreshes within the
unchanged approved contract. There is no weekly manual signoff. This approval
does not supply an actual authoritative inventory, real coverage acceptance, or
permission to execute against protected inputs. Those require a separate
custodian decision and exporter-specific runtime-boundary evidence.

## Public CLI

Run from the repository root, with an existing synthetic input root and separate
existing output root. All other paths are explicit relative paths under those
roots; use `/` separators even on Windows. There is no directory discovery,
recursive scan, URL fetch, embedded-reference following, or fallback parser.

```powershell
python -B -m backend.scripts.export_custodian_identities export `
  --input-root path/to/synthetic-inputs --source-map map.json `
  --output-root path/to/existing-output --output revision-1

python -B -m backend.scripts.export_custodian_identities validate `
  --input-root path/to/existing-output --bundle revision-1 `
  --output-root path/to/existing-output --output validation-1.json `
  --registry-output registry-1.json
```

`export` exclusively creates a new bundle directory with fixed filenames:

- `exclusions.json`: match-wide reservation/exposure/lineage records.
- `candidates.json`: separate candidate identities and opaque source ID plus
  JSON-pointer locators. Locators never grant permission to open a source.
- `receipt.json`: hashes of both artifacts, written last.

The shared envelope also commits both record projections, so the exclusion-file
hash binds candidate history. A validator opens only these three fixed metadata
files and an explicitly supplied previous bundle, never their mixed sources.
Each JSON input and each serialized bundle artifact is limited to 16 MiB.
The writer checks the exact UTF-8 bytes, including formatting and the final
newline, for every artifact before creating the output directory. Duplicate JSON
keys and nonstandard JSON constants are rejected. Traversal, symlink/junction
components, and overwrites are rejected.
An interrupted directory is retained rather than overwritten or deleted; without
its valid receipt and paired projections it is not a valid bundle.

`validate` returns a metadata report even when declared unknowns block use.
Exit zero means structural checks completed; inspect `blockers` and each
`candidate_dispositions[].blocked`. A false disposition means only that no
declared metadata blocker was found for the authorized development scope. It
does not establish empirical admissibility, independence, eligibility, or new
protected-source access. Both real-data gates always remain false.

The optional registry output is created only after richer validation and only
when representable by the existing version-1 exclusions registry. Empty registries,
unknowns, namespace collisions, or explicit alias/succession edges withhold this
legacy output. These edges lack target game/layout identities required by the
narrow contract; the exporter does not invent them. They are never
silently omitted or remapped. The richer projections and report remain usable
for custody review. Restrictions recorded only in the candidate projection also
withhold the narrow output rather than being omitted from its exclusions.
Before computing candidate availability, both complete rich projections are
checked for distinct qualified `(namespace, game_id)` or `(namespace, match_id)`
identities collapsing to the same bare game or match ID used by the legacy
consumer. Such collisions block candidate availability and withhold the registry;
already blocked candidates still participate. Different layouts, source records,
and revisions of the same qualified identity do not create namespace collisions.
Known `reserved_evaluation` and `retired_holdout` reasons independently restrict
the whole connected match, even alongside `unreserved` reservation or `none`
lineage declarations. Candidate-only restrictions still withhold the registry.
Repeated historical records use one truthful historical
reason per game in the narrow registry while retaining all history in the richer
artifacts. Ordinary protected/reserved records adapt with their truthful
`reserved_evaluation` reason, added to the existing reason enum.
`replay_order_qualification preflight` remains unchanged and accepts this narrow
output; its existing checks still cannot authorize or qualify games.

## Source map version 1

The map and metadata outputs accept exact field sets. Identifiers use bounded
ASCII letters/digits plus `_ . : -`; they cannot be free-text evidence. The
custodian must ensure that even syntactically valid identity fields contain only
authorized metadata. No program can distinguish a secret disguised as an ID.
Unrepresentable producer identifiers fail closed rather than being normalized.

Example map (replace the hash with the exact synthetic source-file SHA256):

```json
{
  "schema_version": 1,
  "kind": "custodian_identity_source_map",
  "data_origin": "synthetic",
  "contract": {
    "contract_id": "synthetic-contract",
    "authority_owner": "synthetic-custodian",
    "namespaces": ["synthetic-event"],
    "source_kinds": ["experimental_holdout"],
    "coverage": ["synthetic-reservations"],
    "acceptance": "custodian_declared"
  },
  "authority_revision": "r1",
  "previous_authority_sha256": null,
  "as_of": "2026-01-01T00:00:00+00:00",
  "currentness": "declared_current",
  "coverage_gaps": [],
  "sources": [{
    "source_id": "synthetic-source",
    "kind": "experimental_holdout",
    "version": 1,
    "path": "holdout-fixture.json",
    "sha256": "0000000000000000000000000000000000000000000000000000000000000000",
    "namespace": "synthetic-event",
    "layout_id": "synthetic-layout",
    "assertions": {
      "reservation": "reserved",
      "exposure": ["development"],
      "reason": "development",
      "lineage": "none",
      "aliases": [],
      "predecessors": [],
      "successors": []
    }
  }]
}
```

No game or match identities are pre-authored in this map. A corresponding
synthetic producer fixture can contain mixed fields:

```json
{
  "schema_version": 1,
  "kind": "prediction_free_holdout_cases",
  "games": [{
    "game_id": "synthetic-event::synthetic-match::game1",
    "match_id": "synthetic-match",
    "game_no": 1,
    "known_heroes": {"blue": ["SYNTHETIC_PAYLOAD_CANARY"]},
    "batches": [{"heroes": "SYNTHETIC_PAYLOAD_CANARY"}]
  }]
}
```

Only identity fields are projected from that fixture. Drafts, rosters, labels,
media, OCR, evaluation-case payloads, and arbitrary source fields never enter the
outputs or error text. The mapped source itself is parsed inside the custodian
process; it must never be supplied to ordinary agent metadata consumers or an LLM.

| Registered kind, adapter version 1 | Producer shape and destination |
| --- | --- |
| `consistency_selection` | `version:1` or `version:2`, `games[]` containing `game_id`, `liquipedia_match_id`, explicitly covered per-game `layout_id`; exclusion authority |
| `experimental_holdout` | `schema_version:1`, `kind:prediction_free_holdout_cases`, `games[]` containing `game_id`, `match_id`, positive integer `game_no`; exclusion authority |
| `experimental_candidates` | Same game identity fields, `kind:original_candidates_for_review`; candidate index |
| `raw_tournament` | `series[].games[]` containing `liquipedia_match_id`, positive integer `game_no`; candidate index only |

Raw positional game IDs follow the existing producer convention:
`<source basename>::series<1-based index>::game<1-based index>::<game_no>`.
Reassigning such an ID to another match on refresh fails as a conflict rather
than silently migrating its history.
The namespace/layout are custodian declarations, not claims of official identity
or historical eligibility. Adapter version 1 names these structural assumptions;
it does not invent a version field for raw tournament files. Experimental shapes
come from inspected producer code and are not claims of upstream integration.

Consistency selections may contain several per-game layouts, as their producer
does. For that kind only, a source may replace its scalar `layout_id` with a
nonempty, unique `layout_ids` list declaring every permitted layout. Each row keeps
its own supplied layout; missing or undeclared layouts reject the entire export.
Rows are never filtered to fit the declared list, and layouts are never inferred.
The list is a permitted-layout allowlist: not every declared layout must occur,
and it does not assert observed source coverage.
Consistency producer payload versions 1 and 2 use the same identity fields;
boolean, noninteger and unsupported versions reject. Source-map adapter version
remains 1. The original scalar form remains supported. Other source kinds retain exactly one
declared scalar layout. Neither declaration establishes authority or completeness.

Assertions apply to every projected game in one mapped source. Reservation is
`protected`, `reserved`, `unreserved` (candidate index only), or `unknown`.
Exposure is a nonempty list from `none_declared`, `development`, `review`,
`policy_selection`, `evaluation_result`, `unknown`; `none_declared` cannot coexist
with another exposure. Reason is an existing registry reason, `reserved_evaluation`,
or `unknown`. Lineage is `none`, `retired`, `successor`, or `unknown`.
Missing assertion fields are rejected; unknown evidence must be represented
explicitly rather than omitted. `currentness` is `declared_current`, `unknown`,
or `superseded`; gaps are explicit identifier lists, not prose payloads.

Relationships are lists of `{"namespace":"…","match_id":"…"}` records within
the declared contract namespaces. File-level relationships are accepted only for
a single extracted match; multi-match ambiguity, self-relationships and succession
cycles fail closed. No similarity or filename-based alias inference occurs.
Protected/reserved and retired identities block every related candidate match,
including aliases and predecessors/successors. Unresolved authority/exposure or
coverage conservatively blocks the whole declared run, without claiming a more
precise affected scope than the assertions establish.
The positive reasons `retired_holdout` and `reserved_evaluation` independently
retain that restriction, even alongside `reservation: unreserved` and
`lineage: none`. Candidate-source restrictions withhold the narrow registry rather
than becoming authoritative exclusion entries or silently disappearing.

## Refresh continuity and limits

For a refresh, retain the same `contract`, advance `authority_revision`, and set
`previous_authority_sha256` to the exact previous `exclusions.json` hash. Supply
the previous bundle explicitly with `--previous-bundle` to both commands; its
relative path is never taken from document contents. Contract changes require a
new accepted contract cycle. As-of may not move backwards. Creation time is the
actual artifact-generation time; neither it nor as-of invents a human review time.

Refreshes carry forward the earlier reservation **and exposure** records in both
projections. Retirement, succession, disappearing sources, and revised exposure
assertions do not erase history or clear restrictions. The validator checks
preservation against the explicitly supplied predecessor. Without that predecessor,
a refresh can be checked structurally but cannot authorize preparation or produce
a legacy registry. No unseen supersession or missing historical revision can be
detected from a supplied chain alone.

All authority and acceptance fields are custodian **declarations**. Schemas,
hashes, byte integrity and fixture tests cannot authenticate the custodian, establish
actual/global completeness, prove historical independence, or grant release.
Fresh agents, filtered stdout, and the separate synthetic selector proof do not
prove an exporter runtime boundary. No signing system, hosting, scheduler, real
inventory, or gate activation is added here.

Validate synthetic software behavior from the repository root:

```powershell
python -B -m pytest -q tests/test_custodian_identity_exports.py
```

## Synthetic execution-boundary proof

The separate `exporter-isolation` Linux CI job runs:

```bash
docker pull python:3.12-slim
python -m backend.scripts.prove_exporter_isolation prove --output /existing/output-directory/exporter-isolation.json
```

The output must be a new file. This command has no caller-supplied source directory
or real-data mode. It stages only an explicit committed code allowlist and three
wholly synthetic fixtures from the current Git revision. Fixture hashes bind the
source map to its mixed producer source. The exporter container receives only that
map/source pair and code, with read-only mounts. An actual attempted read of an
unmapped synthetic canary must fail before the public export CLI runs successfully.
An unsafe control adds exactly that one read-only canary mount; its bytes must be
read and hash-matched, and the observer must stop before export.

The launcher transfers only the three bounded released metadata files to a fresh
validator input directory, checking their hashes and that the synthetic payload
marker was not released. A separate container runs the public released-validator
CLI with only those metadata files and code mounted. It must be unable to read the
original mixed source. Its unsafe control mounts that synthetic source as the
forbidden canary and must detect its actual bytes before validation. The mixed
producer payload is never mounted into the restricted validator container.

An authorized projection rejection keeps the fixed `restricted_projection_failed`
code and adds `failure_phase: restricted_projection`. `worker_failure_code` contains
only a single explicitly allowlisted worker code, or `unavailable_or_unrecognized`;
raw child output, exception text, paths and arbitrary fields are discarded. The
existing `source_hash_mismatch` rejection remains unchanged. These diagnostics do
not establish whether source bytes were read or their hash matched. Rejection
publishes no bundle and does not authorize another source attempt.

All four containers use the same resolved image ID: UID/GID 65534, no network or
IPC, dropped capabilities, no-new-privileges, read-only root/code/inputs, bounded
temporary output, 128 MiB memory, one CPU, 32 processes, bounded open files/file
size and a 60-second execution timeout. The launcher inspects the actual mounts,
entry point, command and restrictions before running. It mounts no checkout,
private directory, credentials, host output directory or Docker socket.

The JSON report binds the Git revision, staged code/input hashes, resolved image,
Docker versions, exact CLI commands, inspected configurations, released-artifact
hashes and restricted/unsafe observations. The proof returns nonzero with
`NOT_PROVEN` when Linux/Docker/image support is absent, a restricted canary is
readable, a CLI fails, projection bindings differ or an unsafe control is missed.
Standalone `observe` supplies observations and never claims `PASS`.

This proves only the recorded synthetic runtime boundary when the actual Linux
job passes. It does not establish a real inventory, custodian identity, authority,
completeness, historical independence, actual protected-source execution safety
or admissibility. The proof report always retains real-source authorization,
completeness and both real-data gates as false. Existing selector-only proof is
separate and cannot substitute for this exporter/validator check. No private
evidence is uploaded and no infrastructure, paid dependency or secret is added.
