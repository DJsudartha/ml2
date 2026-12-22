"""Import-boundary characterization for the default serving path (issue #141, WP-E).

The four ``POST /draft/*`` routes are served by ``advisor_pipeline`` and the contextual scorer.
``advisor_pipeline`` also keeps a legacy ``simulate_bans`` wrapper over the XGBoost-era
``ban_recommender`` module, whose import pulls xgboost and the feature stack. Nothing on the
serving path needs that stack. These tests pin two things, each in a fresh interpreter so
an already-populated ``sys.modules`` cannot hide a coupling:

* behavior that must not change: the four routes' status codes and payloads on a synthetic
  snapshot, ``simulate_bans`` forwarding and signature, ``advisor_pipeline.simulate_ban_sequence``
  remaining reachable, the retained ``ban_recommender`` module and CLI, and the container
  allowlist still shipping the legacy closure so the retained callable works there;
* the boundary: serving requests and ``import advisor_pipeline`` load none of the legacy
  modules, default serving survives xgboost being absent, and ``simulate_bans`` then fails loudly
  (ImportError) when called, never silently.

Inputs are synthetic only: the scorer's ``load_snapshot`` seam is replaced inside the child
process, the advisors use their default TF-IDF backend, and nothing opens the serving artifact,
the golden file, ``backend/data`` or any dataset. The real ``simulate_ban_sequence`` needs
trained models under ``backend/data`` and is therefore only exercised through a stub of its
single dependency boundary (``recommend_next_bans``) or not at all.

What this does not show: that the real artifact serves identically, model quality, or any
memory/start-up saving. ``sentence_transformers``/``torch`` (the optional semantic backend) are
still imported by the advisors when installed, and pandas stays loaded because scikit-learn
imports it; both are outside this issue.
"""
from __future__ import annotations

import inspect
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODELING = "backend.services.modeling"
LEGACY = (
    f"{MODELING}.ban_recommender", f"{MODELING}.features", f"{MODELING}.feature_engineering_profile",
    f"{MODELING}.hero_power_model", "backend.services.common.hero_grade_utils", "xgboost",
)  # pandas is not listed: scikit-learn imports it itself when installed, so it stays loaded
SIGNATURE = [("blue_picks", None), ("red_picks", None), ("blue_bans", None), ("red_bans", None), ("top_k", 3)]

# Runs in a fresh interpreter: argv = [repo root, JSON config]. Prints one JSON document.
PROBE = r'''
import json, sys, types
root, cfg = sys.argv[1], json.loads(sys.argv[2])
sys.path.insert(0, root)
LEGACY = cfg["legacy"]
# None in sys.modules behaves as "not installed": any import of the name raises ImportError. The
# optional semantic backend is always blocked: the advisors default to TF-IDF, and importing
# sentence_transformers drags in torch, which would make every probe take a minute.
for name in ["sentence_transformers", *cfg.get("block", [])]:
    sys.modules[name] = None
out = {}
def seen():
    return [m for m in LEGACY if sys.modules.get(m) is not None]
def attempt(label, call):
    try:
        out[label] = {"ok": call()}
    except BaseException as exc:  # recorded, so a failing step does not hide the later ones
        out[label] = {"error": type(exc).__name__, "message": str(exc)}

if cfg["mode"] == "stub":
    calls = []
    stub = types.ModuleType("backend.services.modeling.ban_recommender")
    def simulate_ban_sequence(*args, **kwargs):
        calls.append([list(args), kwargs])
        return {"stub": True}
    stub.simulate_ban_sequence = simulate_ban_sequence
    sys.modules[stub.__name__] = stub
    from backend.services.modeling import advisor_pipeline as ap
    from backend.services.modeling.advisor_pipeline import simulate_ban_sequence as exported
    out["export_is_stub"] = exported is simulate_ban_sequence and ap.simulate_ban_sequence is simulate_ban_sequence
    attempt("keywords", lambda: ap.simulate_bans(blue_picks=["a"], red_picks=["b"], blue_bans=["c"], red_bans=["d"], top_k=5))
    attempt("positional", lambda: ap.simulate_bans(["a"], ["b"], ["c"], ["d"], 7))
    attempt("defaults", lambda: ap.simulate_bans())
    out["calls"] = calls
    print(json.dumps(out, sort_keys=True)); sys.exit(0)

from backend.main import app
out["legacy_after_app"] = seen()
attempt("pipeline_import", lambda: bool(__import__("backend.services.modeling.advisor_pipeline", fromlist=["x"])))
out["legacy_after_pipeline"] = seen()
from backend.services.modeling import contextual_mvp as mvp
POOL = ["Syn " + n for n in "Alpha Bravo Charlie Delta Echo Foxtrot Golf Hotel India Juliet Kilo Lima".split()]
snapshot = {
    "schema_version": 1, "version": "synthetic-import-boundary-v0", "fit_status": "synthetic-fixture",
    "limitations": {"synthetic": "fixture only"},
    "counts": {"games": 17, "matches": 5, "examples": 7, "positive_memberships": 11},
    "simulator_heroes": POOL,
    "protocol": {"global_uniform_pseudocount": 1, "conditional_prior_memberships": 2,
                 "weights": {"global": 0.5, "batch": 0.25, "side": 0.125, "ally": 0.0625, "enemy": 0.0625}},
    "statistics": {"global": {"Syn Alpha": 3, "Syn Bravo": 1, "Syn Charlie": 0}, "batch": {},
                   "side": {"blue": {}, "red": {}}, "ally": {}, "enemy": {}},
    "ban_phase_counts": {"1": {"blue": {"Syn Alpha": 2}, "red": {"Syn Bravo": 1}}, "2": {"blue": {}, "red": {}}},
}
mvp.load_snapshot = lambda: snapshot
mvp.hero_pool.cache_clear()
from fastapi.testclient import TestClient
client = TestClient(app, raise_server_exceptions=False)
picks = {"team": "blue", "blue_bans": ["Syn Golf", "Syn Hotel", "Syn India"],
         "red_bans": ["Syn Juliet", "Syn Kilo", "Syn Lima"], "top_k": 3}
bans = {"team": "blue", "top_k": 3}
routes = {}
for path, body in (("recommend-picks", picks), ("advise-picks", picks), ("recommend-bans", bans),
                   ("advise-bans", bans), ("wrong-team", {**picks, "team": "red"})):
    response = client.post("/draft/" + ("recommend-picks" if path == "wrong-team" else path), json=body)
    routes[path] = [response.status_code, response.json() if response.status_code != 500 else None]
out["routes"] = routes
out["legacy_after_routes"] = seen()
out["loaded"] = sorted(m for m in ("sklearn", "numpy", "backend.services.llm.ban_advisor", "backend.services.llm.pick_advisor")
                       if m in sys.modules)
out["backend_modules"] = sorted(m for m in sys.modules if m.startswith("backend."))
out["direct"] = {"picks": mvp.recommend_picks(**picks), "bans": mvp.recommend_bans(**bans)}
if cfg.get("simulate"):
    def simulate():
        from backend.services.modeling import advisor_pipeline
        return advisor_pipeline.simulate_bans()
    attempt("simulate", simulate)
print(json.dumps(out, sort_keys=True, default=str))
'''


def run_probe(**config):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ML2_", "LOCAL_DRAFT_"))}
    env.update(LOCAL_DRAFT_ADVISOR_BACKEND="tfidf", HF_HUB_OFFLINE="1", PYTHONDONTWRITEBYTECODE="1")
    config = {"legacy": list(LEGACY), **config}
    proc = subprocess.run([sys.executable, "-I", "-c", PROBE, str(ROOT), json.dumps(config)],
                          cwd=ROOT, env=env, capture_output=True, text=True, timeout=600, check=False)
    assert proc.returncode == 0, proc.stderr[-2000:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


@pytest.fixture(scope="module")
def serving():
    return run_probe(mode="serve")


@pytest.fixture(scope="module")
def serving_without_legacy_dependencies():
    return run_probe(mode="serve", block=["xgboost"], simulate=True)


@pytest.fixture(scope="module")
def stubbed_boundary():
    return run_probe(mode="stub")


# ------------------------------------------------------------------ behavior that must not change

def test_importing_the_app_alone_loads_no_legacy_module(serving):
    assert serving["legacy_after_app"] == []


def test_four_routes_return_the_contextual_payloads_on_a_synthetic_snapshot(serving):
    routes = serving["routes"]
    assert {path: status for path, (status, _) in routes.items()} == {
        "recommend-picks": 200, "advise-picks": 200, "recommend-bans": 200, "advise-bans": 200, "wrong-team": 422}
    pick, ban = routes["recommend-picks"][1], routes["recommend-bans"][1]
    assert pick == serving["direct"]["picks"] and ban == serving["direct"]["bans"]
    assert routes["advise-picks"][1]["recommendation"] == pick
    assert routes["advise-bans"][1]["recommendation"] == ban
    # Worked, not read back: only Alpha, Bravo, Charlie have observed counts (3, 1, 0), so with
    # every conditional part equal to the pseudo-count base each score is (n + 1) / (4 + 3).
    assert [r["hero"] for r in pick["recommendations"]] == ["Syn Alpha", "Syn Bravo", "Syn Charlie"]
    assert [r["score"] for r in pick["recommendations"]] == pytest.approx([4 / 7, 2 / 7, 1 / 7])
    assert ban["recommendations"][0]["hero"] == "Syn Alpha"
    assert ban["recommendations"][0]["evidence_source"] == "finalized_development_statistics"
    assert routes["wrong-team"][1] == {"detail": "It is currently blue's pick turn, not red's."}


def test_advice_payloads_keep_their_shape_and_default_local_backend(serving):
    for route, opening in (("advise-picks", "Pick Syn Alpha now."), ("advise-bans", "Ban Syn Alpha now.")):
        advisor = serving["routes"][route][1]["advisor"]
        assert sorted(advisor) == ["advice", "error", "model", "provider", "retrieved_principles", "uses_llm"]
        assert (advisor["provider"], advisor["model"], advisor["error"], advisor["uses_llm"]) == (
            "local-semantic", "tfidf-cosine-v1", None, False)
        assert advisor["advice"].startswith(opening) and advisor["retrieved_principles"]


def test_sklearn_and_numpy_stay_loaded_for_the_tfidf_advisors(serving):
    assert {"sklearn", "numpy", "backend.services.llm.ban_advisor", "backend.services.llm.pick_advisor"} <= set(
        serving["loaded"])


def test_simulate_bans_forwards_every_argument_unchanged_and_returns_the_result(stubbed_boundary):
    assert stubbed_boundary["keywords"] == {"ok": {"stub": True}}
    assert stubbed_boundary["calls"] == [
        [[], {"blue_picks": ["a"], "red_picks": ["b"], "blue_bans": ["c"], "red_bans": ["d"], "top_k": 5}],
        [[], {"blue_picks": ["a"], "red_picks": ["b"], "blue_bans": ["c"], "red_bans": ["d"], "top_k": 7}],
        [[], {"blue_picks": None, "red_picks": None, "blue_bans": None, "red_bans": None, "top_k": 3}],
    ]
    assert stubbed_boundary["positional"] == stubbed_boundary["defaults"] == {"ok": {"stub": True}}


def test_simulate_ban_sequence_stays_importable_from_the_pipeline_module(stubbed_boundary):
    assert stubbed_boundary["export_is_stub"] is True


def test_simulate_bans_signature_is_unchanged():
    from backend.services.modeling import advisor_pipeline

    parameters = inspect.signature(advisor_pipeline.simulate_bans).parameters.values()
    assert [(p.name, p.default) for p in parameters] == SIGNATURE


def test_retained_ban_recommender_module_keeps_its_callables():
    from backend.services.modeling import ban_recommender

    parameters = inspect.signature(ban_recommender.simulate_ban_sequence).parameters.values()
    assert [(p.name, p.default) for p in parameters] == SIGNATURE
    assert callable(ban_recommender.recommend_next_bans) and callable(ban_recommender.resolve_next_ban_turn)


def test_retained_ban_recommender_cli_still_starts(tmp_path):
    proc = subprocess.run([sys.executable, "-I", "-c",
                           f"import sys, runpy; sys.path.insert(0, {str(ROOT)!r}); sys.argv = ['x', '--help']; "
                           f"runpy.run_module('{MODELING}.ban_recommender', run_name='__main__')"],
                          cwd=tmp_path, capture_output=True, text=True, timeout=300, check=False)
    assert proc.returncode == 0, proc.stderr[-1000:]
    assert "--simulate" in proc.stdout and "--top-k" in proc.stdout


def test_simulate_ban_sequence_alternates_turns_and_stops_when_all_ten_bans_are_made(monkeypatch):
    from backend.services.modeling import ban_recommender

    chronology = ["blue", "red", "blue", "red", "blue", "red", "red", "blue", "red", "blue"]  # hand-written
    seen = []

    def fake_next_bans(**kwargs):
        seen.append(kwargs)
        count = len(kwargs["blue_bans"]) + len(kwargs["red_bans"])
        return {"team": chronology[count], "recommendations": [{"hero": f"Syn Ban{count}"}]}

    monkeypatch.setattr(ban_recommender, "recommend_next_bans", fake_next_bans)
    result = ban_recommender.simulate_ban_sequence(blue_picks=["Syn P", "Syn P"], top_k=2)
    assert len(result["steps"]) == 10
    assert result["blue_bans"] == [f"Syn Ban{i}" for i, side in enumerate(chronology) if side == "blue"]
    assert result["red_bans"] == [f"Syn Ban{i}" for i, side in enumerate(chronology) if side == "red"]
    assert all(call["team"] is None and call["strict_turn"] is True and call["top_k"] == 2 for call in seen)
    assert seen[0]["blue_picks"] == ["Syn P"]  # repeated names are collapsed on entry


def test_container_allowlist_still_ships_the_serving_and_legacy_closures(serving):
    allowed = {line[1:].strip() for line in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
               if line.startswith("!")}
    missing = []
    for module in set(serving["backend_modules"]) | set(LEGACY[:5]):
        base = module.replace(".", "/")
        files = {name for name in (base + ".py", base + "/__init__.py") if (ROOT / name).exists()}
        if not files <= allowed:  # a namespace package has no file to ship
            missing.append(module)
    assert missing == []


# --------------------------------------------------------------------------------- the boundary

def test_importing_the_pipeline_module_loads_no_legacy_module(serving):
    assert serving["pipeline_import"] == {"ok": True}
    assert serving["legacy_after_pipeline"] == []


def test_serving_all_four_routes_loads_no_legacy_module(serving):
    assert serving["legacy_after_routes"] == []


def test_default_serving_is_unchanged_when_the_legacy_dependencies_are_absent(
        serving, serving_without_legacy_dependencies):
    assert serving_without_legacy_dependencies["routes"] == serving["routes"]
    assert serving_without_legacy_dependencies["legacy_after_routes"] == []


def test_simulate_bans_fails_loudly_at_call_time_when_the_legacy_dependencies_are_absent(
        serving_without_legacy_dependencies):
    assert serving_without_legacy_dependencies["pipeline_import"] == {"ok": True}  # the import itself succeeds
    outcome = serving_without_legacy_dependencies["simulate"]
    assert outcome["error"] in {"ImportError", "ModuleNotFoundError"}
    assert "xgboost" in outcome["message"]
