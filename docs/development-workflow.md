# ML² Development Workflow

This document is the shared source of truth for issue-driven, specification-first AI-assisted development. [AGENTS.md](../AGENTS.md) describes Codex's repository duties; [CLAUDE.md](../CLAUDE.md) defines the independent reviewer role. [GitHub issue management](github-issue-management.md) defines labels, priority, risk, milestones, templates, and dependencies.

## Activation and Scope

The project owner activates this workflow explicitly. Until then, these documents are prepared guidance. Once activated, use the workflow for newly assigned issues. Do not impose new review gates on completed work, interrupt ongoing T2/T3 work, or start unrelated issues automatically.

Keep the issue's approved objective and acceptance criteria as the scope boundary. Raise missing, contradictory, or materially changed requirements for a human decision before relying on them.

## Responsibilities

- **Project owner:** defines objectives, approves critical specifications and evaluation methods, resolves disagreements, and approves merges.
- **Codex:** primary engineering agent for planning, research, implementation, testing, debugging, and documentation; prepares independent review handoffs.
- **Claude:** independently reviews specifications and implementations, challenges assumptions, and reports evidence-backed findings.
- **GitHub Actions:** runs the verification configured for the repository.
- **GitHub Issues:** source of truth for active tasks, specifications, acceptance criteria, dependencies, pull requests, review findings, and implementation history.
- **Obsidian:** persistent project knowledge, architecture decisions, experiment findings, lessons, and relevant history, using the existing project integration.

## Issue Lifecycle

1. Retrieve the assigned issue and relevant comments.
2. Check acceptance criteria, current status, and open dependencies. Resolve blocking dependencies before implementation.
3. Propose or verify type, areas, priority, risk, and milestone. Ask the owner about missing or ambiguous decisions; do not guess.
4. Load relevant project context, architecture decisions, skills, and existing Obsidian guidance.
5. Prepare a plan or specification appropriate to the risk. Complete required pre-implementation review and owner approval before coding.
6. Implement on an isolated branch, link the pull request to the issue, and stay within approved scope.
7. Run relevant checks and record commands, results, limitations, and provenance accurately.
8. Complete required independent review, identify the exact commit reviewed, and address verified findings.
9. Prepare the final pull request for human approval. The project owner decides whether to merge.
10. After merge, update issue status and relevant project knowledge through the established integrations.

Do not mark an issue ready while its required dependencies remain open. Existing ready labels do not override dependency state.

## Risk-Based Workflow

Risk describes the consequence of an incorrect change. It is distinct from priority, which describes urgency. Use the highest applicable risk tier and scale planning, review, and evidence to it.

### Low

Codex implements, runs relevant checks, and prepares a pull request for human approval. Independent Claude review is optional.

Examples: documentation corrections and isolated cosmetic changes.

### Medium

Codex plans and implements, runs relevant checks, and prepares the pull request. Claude independently reviews the implementation; Codex addresses verified findings; the owner approves the merge.

Examples: a normal frontend feature, a hero filter, or isolated backend functionality.

### High

Codex prepares a specification. Claude reviews it before implementation. Codex implements the reviewed specification, relevant tests and CI run, and Claude independently reviews the implementation. The owner approves the merge.

Examples: hero recognition redesign, draft extraction, or significant recommendation logic changes.

### Critical

Codex prepares a detailed specification and evaluation plan. Claude reviews both. The owner approves the specification and evaluation methodology before implementation. Codex implements the approved work; independent validation and configured CI run; Claude reviews the exact implementation revision. The owner explicitly approves the final implementation and merge.

Examples: training-target changes, evaluation methodology, protected evaluation datasets, major architecture changes, and production model activation.

## Quality Gates

A pull request is ready for final human approval when approved acceptance criteria are met, relevant tests and required CI checks pass, required independent reviews are complete, blocking findings are resolved, limitations are disclosed, changes remain in scope, and evaluation integrity is preserved. AI agreement alone is not evidence of correctness.

If a required reviewer or validation environment is unavailable, prepare the handoff and stop at that gate. Do not simulate a review or claim an unrun check passed. Allow at most two independent AI review-and-fix rounds; escalate unresolved findings, conflicting requirements, or material scope changes to the owner. The round limit never waives a defect.

## Review Handoff

For each required independent review, provide the issue URL, relevant specification, branch, exact commit SHA, pull request URL when available, diff, acceptance criteria, test commands and results, known limitations, and specific questions. Ask Claude to identify the revision reviewed. Record findings in the relevant issue or pull request where authorized.

## Evaluation Integrity

- Keep development, calibration, gallery-source, smoke-test, and protected holdout matches separate according to current project policy.
- Keep holdouts match-disjoint and record the exclusion-registry hash and frozen component versions.
- A holdout exposed to development or tuning is retired and never reused as a holdout.
- Do not tune against protected holdouts, change thresholds or training targets, or regenerate protected artifacts without the required authorization.
- Report unsuccessful experiments and preserve artifact provenance.
- Follow [CONTEXT.md](../CONTEXT.md), [ADR 0001](adr/0001-match-disjoint-pick-order-evaluation.md), and the issue's applicable project-specific policy when they are more specific.

For T10, preserve its approved policy semantics: a weekly candidate that passes the frozen approved policy may activate without a separate human decision for each candidate. This workflow does not add that gate. Human approval remains required for code merges and changes to the approved policy or evaluation method.

## Knowledge and Completion

Use GitHub as the record for active work and review history. After meaningful ML² work, a verified material blocker, or a user-confirmed decision, use the existing **$obsidian-project-memory** integration for durable project knowledge. Follow the vault's AGENTS.md and AI Access Guide, append one evidence-based entry to the existing work log, and leave the initial baseline untouched. Update the overview only when verified status changes materially. Report vault access failures; do not commit private vault content or machine-specific paths.

An issue is complete after its approved requirements are implemented, verified, reviewed as required, and merged with human approval. Record the outcome and relevant project knowledge through the established integrations.

