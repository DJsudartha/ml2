# CLAUDE.md

@AGENTS.md

`AGENTS.md` is the shared instruction file for every coding agent in this repository,
so nothing from it is repeated here. Guidance in it that names a specific agent's
roles, models or tooling applies to that agent only. This file adds what is specific
to Claude Code.

## Where things live

- Domain vocabulary: `CONTEXT.md`. Decisions: `docs/adr/`. How skills read them:
  `docs/agents/domain.md`.
- Issues, labels and triage vocabulary: `docs/agents/issue-tracker.md` and
  `docs/agents/triage-labels.md`.
- Volatile status (open PRs, handoffs, blockers, which branch is current) lives in
  GitHub, not in the repository docs. Run `gh issue list` and `gh pr list` before
  relying on any status you read elsewhere.

## Working here

- Do not assume the local checkout is current. Compare it with `origin/main` before
  documenting or changing behavior, and do new work in a clean worktree on a
  short-lived branch (`feat/*`, `fix/*`, `chore/*`, `docs/*` or `exp/*`, per
  `README.md`).
- Protected data: do not read or edit `private/`, `backend/data/`, evaluation-freeze
  documents, `.env` files, keys, datasets, or review media payloads. If a tool blocks
  a path, do not reach the same data through another tool. Enforcement for Claude
  Code is per-machine (`.claude/settings.local.json`, git-excluded); the rule applies
  with or without it.
- Skills and MCP tools such as Serena (read-only code navigation) and Repomix are
  user-scope setup, not part of the repository. Use the repository's own search and
  tests when they are absent, and do not rely on a skill that `AGENTS.md` or the
  repository does not name.
- Run the checks in `AGENTS.md` and `README.md` before proposing a change, and state
  which ones you did not run.
