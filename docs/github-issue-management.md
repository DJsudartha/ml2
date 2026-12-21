# GitHub Issue Management

Use this guide to classify ML² issues and maintain issue metadata. The [development workflow](development-workflow.md) defines execution and review gates; this document does not replace issue-specific acceptance criteria.

## Classification

Apply one primary type, one or more relevant areas, one priority, one risk, and a milestone when evidence supports them. Ask the project owner to resolve ambiguity instead of inferring missing metadata. Priority measures urgency; risk measures the consequence of an incorrect implementation.

### Standard Labels

Create only missing labels from this taxonomy. The color is a proposed consistent GitHub color; the description is the intended label description.

| Category | Label | Color | Description |
|---|---|---|---|
| Type | type:bug | d73a4a | Defect or behavior that fails an existing requirement. |
| Type | type:feature | a2eeef | User-facing or system capability request. |
| Type | type:research | 5319e7 | Bounded investigation or experiment with stated evidence and limits. |
| Type | type:task | 0075ca | Scoped engineering work that is not better represented by another type. |
| Type | type:refactor | fbca04 | Internal structure change with behavior held constant. |
| Type | type:docs | 0e8a16 | Documentation or process change. |
| Area | area:frontend | 1d76db | React, TypeScript, Vite, or browser UI. |
| Area | area:backend | 0052cc | FastAPI routes, services, or backend runtime. |
| Area | area:ml | 5319e7 | Recommendation models, targets, or model behavior. |
| Area | area:computer-vision | 6f42c1 | Hero recognition, image processing, or draft-panel geometry. |
| Area | area:data-pipeline | 006b75 | Ingestion, extraction, data processing, or artifact lineage. |
| Area | area:evaluation | b60205 | Evaluation design, benchmarks, holdouts, or review policy. |
| Area | area:infrastructure | c5def5 | CI, deployment, storage, or operational infrastructure. |
| Priority | P0:critical | b60205 | Immediate action needed to prevent severe impact. |
| Priority | P1:high | d93f0b | Urgent work with substantial impact or a blocking dependency. |
| Priority | P2:normal | fbca04 | Normal planned work. |
| Priority | P3:low | 0e8a16 | Deferrable improvement with limited urgency. |
| Risk | risk:low | 0e8a16 | Incorrect work has limited, readily reversible consequences. |
| Risk | risk:medium | fbca04 | Incorrect work can disrupt a feature or require contained recovery. |
| Risk | risk:high | d93f0b | Incorrect work can materially affect users, data, or pipeline quality. |
| Risk | risk:critical | b60205 | Incorrect work can compromise evaluation validity, model targets, protected data, or production activation. |

P0–P3 on review findings are review severities, not issue priorities. Use the taxonomy label for issue urgency and the risk label separately.

### Classification Examples

| Example | Type / area | Priority | Risk |
|---|---|---|---|
| Frontend typo | type:bug, area:frontend | Evidence-based | risk:low |
| Hero filter | type:feature, area:frontend | Evidence-based | risk:medium |
| Hero recognition redesign | type:feature or type:task, area:computer-vision, often area:data-pipeline | Evidence-based | risk:high |
| Training-target change | type:task, area:ml, often area:evaluation | Evidence-based | risk:critical |
| Protected evaluation change | type:task, area:evaluation and relevant areas | Evidence-based | risk:critical |

Choose a type based on the issue's primary outcome; avoid adding multiple types to express secondary work. Set priority only from explicit urgency, impact, or a documented blocking relationship. Do not assume P2 when priority is unknown.

## Milestones

Milestones group deliverables and carry no invented dates. Preserve T1–T10 identifiers from the existing roadmap.

| Milestone | Scope | Completion objective |
|---|---|---|
| M1 — Baseline and Evaluation Foundation | T1–T3 | Complete the incumbent baseline, qualification benchmark, and draft-quality policy under their approved acceptance criteria. |
| M2 — Draft Extraction and Qualification | T4 and related extraction work | Deliver qualified draft extraction and snapshots against the approved capture and qualification criteria. |
| M3 — Contextual Recommendation Model | T5 and T7 | Train matched candidates and evaluate them against the approved targets and evaluation plan. |
| M4 — Automated Weekly Pipeline | T6, T8–T9 | Deliver private intake, isolated serving, and shadow processing under the approved operational controls. |
| M5 — Production Activation | T10 | Activate only through the approved frozen policy and gates described by T10. |
| M6 — Product Experience | Frontend and usability improvements | Complete scoped product improvements with acceptance criteria and relevant frontend verification. |

Use a milestone only when an issue maps to one deliverable group. Parent issues spanning M1–M5 may remain unassigned. M6 is supported by the frontend backlog, but do not create unrelated subprojects or deadlines.

## Dependencies and Readiness

Use GitHub's native issue dependencies as the canonical blocker relationship. Check each blocker is closed before implementation. A ready-for-agent label never overrides an open dependency. Preserve existing dependency edges; report mismatches instead of inventing or deleting edges. If native dependencies are unavailable, follow the compatibility procedure in [docs/agents/issue-tracker.md](agents/issue-tracker.md).

## Templates

Use the Markdown templates in .github/ISSUE_TEMPLATE/:

- bug_report.md for a reproducible defect.
- feature_request.md for a proposed capability.
- research_experiment.md for a bounded investigation; research permission does not authorize production implementation.
- engineering_task.md for scoped implementation work.
- epic.md for a parent objective organized through native GitHub sub-issues.

The four type labels used as template defaults were absent in the metadata dry run; provision them before relying on automatic labels.

The epic template intentionally has no special epic label. Existing YAML forms remain available for compatibility; their legacy labels should not be deleted or renamed as part of this documentation change.

## Existing Label Compatibility

Keep existing label names and meanings until an explicitly approved migration can preserve their metadata and references. Add standardized labels alongside them; do not rename or delete legacy labels during triage.

The project documents five compatibility roles in [docs/agents/triage-labels.md](agents/triage-labels.md): needs-triage, needs-info, ready-for-agent, ready-for-human, and wontfix. Their current live availability must be checked before use. The external /triage integration is not vendored, so do not assume it is available. Wayfinder labels documented in the issue tracker are separate and are outside this taxonomy.

