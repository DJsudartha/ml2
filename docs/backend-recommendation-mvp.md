# Backend recommendation MVP

This isolated worktree exposes the contextual Draft Lab scoring formula through the existing FastAPI `/draft/recommend-picks`, `/draft/recommend-bans`, `/draft/advise-picks`, and `/draft/advise-bans` routes. It does not load or train an XGBoost model for these routes. The original direct legacy recommender modules remain available for their existing callers.

## Launch on Windows

From this worktree root:

```powershell
python -m pip install -r backend/requirements.txt -r backend/requirements-dev.txt
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

The existing simulator can target `http://127.0.0.1:8000`; no frontend contract change is needed. Stop any other server using port 8000 first. The semantic advisors now default to the existing local TF-IDF implementation, avoiding embedding-model downloads. An explicit `LOCAL_DRAFT_ADVISOR_BACKEND` override retains the prior optional embedding behavior.

Example first pick:

```powershell
$draft = @{
  team = 'blue'
  blue_picks = @(); red_picks = @()
  blue_bans = @('Fanny', 'Zhuxin', 'Hayabusa')
  red_bans = @('Joy', 'Suyou', 'Lukas')
  top_k = 5; strict_turn = $true
} | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/draft/recommend-picks -ContentType application/json -Body $draft
```

The same payload works with `/draft/advise-picks`; its response keeps the existing `recommendation` plus `advisor` shape. An initial ban request is `{ "team": "blue", "top_k": 5 }`.

## Behavior and source

`backend/services/modeling/mvp_artifacts/contextual-v1-dori.json` is a 28,201-byte compact serving artifact. It contains the unchanged global, batch, side, ally, and enemy counts from exactly 17 finalized development games across 16 matches: 119 batches, 170 positive memberships, and 51 historically observed heroes. The exact game and match inventories are unchanged. It also contains the unchanged team-specific first- and second-phase ban counts and the 134-name current simulator pool, including Dori. It contains no raw game examples, review exports, query targets, holdout payloads, or unverified candidates. The original `contextual-v1.json` remains unchanged for the incumbent replay.

The active artifact derives from the same pinned development source and unchanged payload and dataset identities. Its exported artifact SHA-256 is `5467be69b1fb20ccd7a9859b3987c56580914a15b6e1c1b6e6263adbf8a53dac`; only its simulator catalog and full frontend-source digest differ from the incumbent artifact. The conversion utility rejects source bytes unless the complete snapshot hash and static development record allowlist pass before JSON payload decoding. Runtime reads only the active compact artifact, checks its exact hash before decoding, and caches it once per process.

`simulator_source_sha256` hashes the raw bytes of `frontend/src/features/draft-simulator/data/heroes.ts`, including checkout line endings. Both retained exports recorded CRLF source bytes; an otherwise identical LF checkout produces a different source digest. This declaration does not require a runtime checkout to share those line endings. Reproduction must record the source bytes and line-ending policy; do not regenerate or re-pin an artifact merely to match a local checkout. The artifact files themselves have `-text` Git attributes and are checked without line-ending normalization.

The contextual scorer preserves the frozen weights: global 0.20, batch 0.35, side 0.15, ally 0.15, enemy 0.15, conditional smoothing strength 10, and global pseudocount 1. Seven synthetic golden cases compare all components and top-five rankings with the original scorer. Bans only filter pick candidates; they do not change contextual score statistics. Ban recommendation scores are observed team/phase frequencies, without counter-pick or predicted-win claims.

Pick batches are `B1 -> {R1,R2} -> {B2,B3} -> R3 -> R4 -> {B4,B5} -> R5`. A partial double pick retains the context before that batch and only filters its first interactive member. R3 accepts only three known bans per team; R4 and subsequent batches require all five per team under `strict_turn=true`. Invalid prefixes, duplicates, pick/ban overlaps, unknown heroes, and wrong strict turns return HTTP 422. `strict_turn=false` retains requested-side preview overrides and allows missing ban information with `ban_knowledge=unknown_or_incomplete`; supplied future-phase bans are still rejected at early pick states.

Top-k is capped at 20 by the existing API. The current pool excludes selected heroes, known bans, and configured disabled heroes. Observed candidates keep their contextual scores; unsupported candidates follow with score zero and an explicit `catalog_fallback` evidence marker, ordered by hero name. No probabilities or legal historical universe are inferred from fallback. `rerank_pool_size` is retained for compatibility; the contextual scorer has no second-stage reranker and reports that policy explicitly.

Optional configuration, set before starting the server:

- `ML2_SIMULATOR_HERO_POOL`: path to a JSON array of unique exact hero names, to configure a different current simulator pool.
- `ML2_DISABLED_HEROES`: comma-separated names to exclude from that pool.

Configuration is cached; restart the server after changes. Corrupt artifacts and invalid pool configuration fail rather than silently changing the learned source. The response includes artifact/source hashes, dataset counts, fit status, and unknown historical eligibility warnings.

## Incumbent baseline replay

From a checkout, create a private output directory and run the public inference-only command:

```powershell
New-Item -ItemType Directory -Force private/baseline-replay | Out-Null
python -m backend.scripts.replay_incumbent_baseline --output private/baseline-replay/run-001.json
```

Use a new output filename on every invocation. Reports are exclusively created; existing
reports, inputs and artifacts are never overwritten. Exit code 0 means all seven synthetic
pick cases matched the original scorer's frozen top-five rankings and scores. These cover
the seven canonical batches; they are an incumbent reference, with no out-of-sample accuracy,
optimal-pick, win-probability or promotion claim. The command neither fits a model nor
changes serving configuration or the active process.

The replay uses the existing `tests/mvp_golden.json`. Its SHA-256 after CRLF-to-LF normalization
is `81b22622e661f5ae89117b05e1134af7ecedb614e84644e3373027e8f0df2ce5`; other input changes
are rejected before decoding. `--inputs` permits an identical copy. Artifact bytes are
checked exactly against the retained `contextual-v1.json` incumbent pin,
`59be2a4013f89d284daa1e637d2ce5a8874cc6e7efb320409d796421199a898e`; no line-ending
normalization applies to the artifact. This replay does not verify the active
`contextual-v1-dori.json` serving artifact or its serving pin. Run without simulator-pool or disabled-hero overrides so the replay remains
pinned. No network, source snapshot, training record, review label or media access is needed.

The JSON report answers which incumbent bytes were checked, whether the synthetic inference
results reproduced, and why a run was rejected. It separates stable `verification` content
from `run` metadata (`run_id`, `entry_point=cli_replay`, and UTC start time).
`verification_sha256` hashes UTF-8 JSON of `verification` with sorted keys and compact
separators. That digest repeats across unchanged runs; the complete report hash changes
with its run metadata. Preserve both when keeping operational evidence.

`source_provenance` contains declarations authenticated by the pinned artifact, including
snapshot, payload, dataset, simulator-source and historical source-code hashes. They are
explicitly `declared_in_verified_artifact`; `source_bytes_checked=false` means the command
has **not** independently checked those historical source bytes. It does not claim an
unavailable source was verified. The existing API continues exposing `base_model_name` and
`source_provenance` (artifact/source snapshot hashes and aggregate counts), with unchanged
request/response shape and canonical turn behavior.

Integrity, provenance, input or inference mismatches return exit code 1 and a structured
rejection with a safe failure code and an actionable next step. They do not activate or
replace anything. Report creation failures return a safe JSON failure on stdout; inspect
the output location and choose a new file in an existing writable private directory.
Reports and stdout omit local paths, raw source records and exception traces. Keep run
reports private. This check does not establish deployment status or release readiness.

## Validation and limits

52 focused tests passed, including the four actual unmocked FastAPI routes, the existing API forwarding/schema tests, legacy direct recommender/advisor regressions, all 20 draft actions, all seven golden score cases, partial-double invariance, first/second ban boundaries, disabled/known exclusions, catalog-only cold start, malformed source/artifact guards, and empty-statistic fallback. Scoped Ruff passed. Tests use `--basetemp private/backend-mvp-pytest` after creating the `private` parent.

```powershell
python -m pytest -q tests/test_contextual_mvp.py tests/test_draft_api.py tests/test_pick_advisor.py tests/test_ban_advisor.py tests/test_pick_recommender.py tests/test_ban_recommender.py --basetemp private/backend-mvp-pytest
```

No model-quality validation was performed. This is a full-development MVP fit; its predictions do not measure out-of-sample accuracy. The source is small and tournament-specific, the scorer ranks double-pick members independently, historical competitive eligibility is unknown, and some source patch metadata is missing. Current legality depends on maintaining the simulator pool and explicit restrictions. Ban frequencies are descriptive source statistics, not independently validated optimal bans. Zero-score fallback guarantees usable candidates only while eligible configured heroes remain. Production deployment and frontend changes are outside this task.

For explicit artifact reproduction, run `python -m backend.scripts.export_backend_mvp --snapshot <exact-v2-snapshot> --hero-source <current-heroes.ts> --output <new-file>`. It exclusively creates output; never overwrite the frozen snapshots or historical source. A changed source or artifact requires a deliberately reviewed new version and pinned hash.
