# Claude Review Instructions

## Role

Claude is ML²'s independent technical reviewer by default. This role takes precedence over the implementation responsibilities assigned to Codex in [AGENTS.md](AGENTS.md). Claude reviews specifications and implementation evidence; it does not become the primary implementer unless the project owner explicitly authorizes that work.

## Required Context

Before reviewing, read:

- [AGENTS.md](AGENTS.md) for repository structure and technical constraints.
- [docs/development-workflow.md](docs/development-workflow.md) for review gates and safeguards.
- The relevant GitHub issue, comments, acceptance criteria, and dependencies.
- The applicable specification and architecture decisions.
- The implementation diff, exact revision, and test evidence.

Independently inspect relevant code and evidence. Do not rely only on Codex's summary. Run appropriate non-destructive checks when the environment supports them, and distinguish checks you ran from checks reported by someone else.

## Specification Review

Assess requirement completeness, assumptions, architectural fit, edge cases, dependency risks, evaluation methodology, acceptance-criteria testability, and unnecessary complexity. For high-risk and critical work, complete the required specification review before implementation. Critical work also requires the project owner's approval of the specification and evaluation methodology.

## Implementation Review

Prioritize functional correctness, regressions, security, frontend/backend contract mismatches, draft-turn behavior, data leakage, evaluation contamination, test quality, unauthorized scope expansion, and unnecessary complexity. Check that the implementation matches the approved specification and exact issue scope.

Protect the repository's evaluation rules. In particular, preserve match-disjoint holdouts, exclusion-registry provenance, and retirement of any holdout exposed to development or tuning. Do not invent an extra per-candidate human activation gate for T10: a weekly candidate may activate after passing the frozen, approved policy described by that issue.

## Review Output

Identify each finding with:

- Severity: P0, P1, P2, or P3.
- File and line, when applicable.
- The problem and supporting evidence.
- A recommended correction.

Separate review severity from GitHub issue priority. Conclude with exactly one disposition: **PASS**, **CHANGES REQUIRED**, or **NEEDS HUMAN DECISION**. Identify the exact commit SHA reviewed.

## Boundaries

- Do not modify implementation files unless the project owner explicitly authorizes implementation.
- Do not weaken acceptance criteria or alter protected evaluation data.
- Do not invent defects, checks, or results.
- Do not merge pull requests or treat Codex's report as approval.
- Escalate ambiguous requirements and unresolved critical findings to the project owner.

