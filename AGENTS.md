# AGENTS.md

## Project Overview

- This repository is an MLBB draft simulator with a Vite + React + TypeScript frontend, a FastAPI backend, and Python-based modeling and data-refresh scripts.
- The active frontend lives in `frontend/`.
- The active backend entrypoint is `backend.main:app`.
- Repository-level tests live in `tests/`. They cover the served recommendation path, advisors, and the pick-order, VOD and review pipelines.

## Repo Map

- `frontend/`: draft simulator UI, static hero assets, Vite build config, GitHub Pages output.
- `backend/`: FastAPI routes, recommendation services, advisor generation, scripts, and committed data/model artifacts.
- `tests/`: pytest coverage for the served recommendation path, advisor logic, retained XGBoost recommender modules, and the data pipelines.
- `.codex/skills/`: project-local Codex skill definitions that can be versioned with the repo.
- `.github/workflows/ci.yml`: the source of truth for CI checks.

## Commands

- Frontend install: `cd frontend && npm ci`
- Frontend dev: `cd frontend && npm run dev`
- Frontend lint: `cd frontend && npm run lint`
- Frontend typecheck: `cd frontend && npm run typecheck`
- Frontend deployment guard tests: `cd frontend && npm run test:deploy`
- Frontend tests: `cd frontend && npm run test`
- Frontend build: `cd frontend && npm run build` (local API default). CI and Pages use `npm run build:deploy`, which requires a public HTTPS `VITE_API_BASE_URL`.
- Backend install: `python -m pip install -r backend/requirements.txt -r backend/requirements-dev.txt`
- Backend dev server: `python -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000`
- Backend tests: `python -m pytest -q`
- Python lint: `ruff check backend tests .github/scripts`
- All checks from the repository root: `npm run check` (see `README.md`)

## Active Paths And Legacy Paths

- Treat `backend/main.py` as the active backend app entrypoint.
- Treat `backend/api/draft.py` and `backend/services/modeling/advisor_pipeline.py` as the active API flow.
- The four `POST /draft/*` routes score candidates in `backend/services/modeling/contextual_mvp.py`, which reads the committed artifact `backend/services/modeling/mvp_artifacts/contextual-v1-dori.json`. The original `contextual-v1.json` remains pinned for the incumbent replay. See `docs/backend-recommendation-mvp.md`.
- `ban_recommender.py` and `pick_recommender.py` (XGBoost rankers) are not on the route path. `advisor_pipeline.py` loads `simulate_ban_sequence` from the ban module lazily (inside `simulate_bans`, or on attribute access), so serving never imports xgboost or the feature stack. Treat the rest as retained code for scripts and direct callers.
- `backend/models/draft_model.py` is legacy and does not match the current documented app flow. Do not treat it as the primary source of truth unless the task explicitly targets legacy code.

## Working Rules

- Read the root `README.md` and the relevant feature files before editing.
- Treat the skills in `.codex/skills/` as project-local, versioned workflow guides.
- Keep frontend request and response shapes aligned with backend route models.
- Preserve the GitHub Pages base path `/ml2/` unless the task explicitly changes deployment.
- The frontend defaults to the local backend at `http://127.0.0.1:8000`; use `VITE_API_BASE_URL` for an explicit override.
- Preserve hero names exactly across frontend assets, backend data, and tests. Punctuation and spacing matter.
- Prefer consolidating duplicated request or type definitions rather than introducing new duplicates.

## Frontend Guidance

- Start with `frontend/src/features/draft-simulator/`.
- Check `api.ts`, `types/draft.ts`, `constants/draft.ts`, and `components/DraftInterface.tsx` before changing frontend data flow.
- Request and response types are defined once, in `types/draft.ts`. Several components and `RecommendationRequest.team` repeat the literal `"blue" | "red"` instead of using the `Team` type; reuse `Team` when touching them. Backend route models are not generated from these types, so check both sides when a field changes.
- Frontend tests use Vitest and Testing Library. Run them with lint, typecheck, and build validation.

## Backend Guidance

- Keep FastAPI routes thin and push logic into services.
- If request fields or response payloads change, update both backend route types and frontend consumers in the same change.
- Favor changes in `backend/services/modeling/` and `backend/services/llm/` over adding logic to route handlers.
- When debugging behavior, start from the relevant pytest files first.

## Modeling And Advisor Guidance

- High-risk regressions include turn and pick-batch resolution, strict-turn validation (invalid states return HTTP 422 through the `ValueError` handler in `backend/main.py`), unavailable-hero filtering, recommendation payload shape, and advisor text format. Order-profile selection applies only to the retained XGBoost pick recommender.
- For the served path, inspect `tests/test_contextual_mvp.py`, `tests/test_draft_api.py`, `tests/mvp_golden.json`, `tests/test_pick_advisor.py` and `tests/test_ban_advisor.py` first. `tests/test_pick_recommender.py` and `tests/test_ban_recommender.py` cover the retained XGBoost modules directly.
- The advisor layer currently expects a local semantic flow. Do not assume a hosted LLM is involved.
- Do not retrain models or regenerate committed artifacts unless the task explicitly calls for it. The active serving artifact's SHA-256 is checked at load; do not edit committed serving artifacts by hand.

## Data And Script Guidance

- Start with `backend/scripts/` for scraping, refresh, and training workflows.
- External-data tasks may require `backend/.env` and Liquipedia API keys.
- Separate raw-data refresh, processed-data rebuild, and model retraining as different operations.
- Avoid accidental churn under `backend/data/raw/`, `backend/data/processed/`, and `backend/data/modeling/models/`. If those files change, explain why.

## Review Priorities

- Prioritize bugs, schema drift, stale-path edits, incorrect draft-turn behavior, and accidental artifact churn over style-only feedback.
- For UI changes, call out any coupling to API-target behavior or the GitHub Pages base path.
- For backend changes, mention whether the change affects the frontend contract or committed data/model outputs.

## Agent skills

### Issue tracker

Issues and specs live in GitHub Issues for DJsudartha/ml2. See `docs/agents/issue-tracker.md`.

### Triage labels

Use the default labels: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, and `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Use a single context: root `CONTEXT.md` and `docs/adr/`, created when needed. See `docs/agents/domain.md`.
