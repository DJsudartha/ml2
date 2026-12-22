"""Fresh-interpreter probe for tests/test_serving_import_boundary.py (not collected by pytest).

Usage: python -I serving_probe.py REPO_ROOT JSON_CONFIG, with config keys ``legacy`` (module names
to report on), ``block`` (names to make un-importable) and ``simulate`` (also call
``simulate_bans``). Prints one JSON document describing what was imported and what the four
``/draft`` routes returned for a synthetic snapshot.
"""
from __future__ import annotations

import json
import sys

POOL = ["Syn " + name for name in "Alpha Bravo Charlie Delta Echo Foxtrot Golf Hotel India Juliet Kilo Lima".split()]
SNAPSHOT = {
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
PICKS = {"team": "blue", "blue_bans": ["Syn Golf", "Syn Hotel", "Syn India"],
         "red_bans": ["Syn Juliet", "Syn Kilo", "Syn Lima"], "top_k": 3}
BANS = {"team": "blue", "top_k": 3}
REQUESTS = (  # (label, route, body)
    ("recommend-picks", "recommend-picks", PICKS), ("advise-picks", "advise-picks", PICKS),
    ("recommend-bans", "recommend-bans", BANS), ("advise-bans", "advise-bans", BANS),
    ("wrong-team", "recommend-picks", {**PICKS, "team": "red"}),
)


def attempt(out, label, call):
    try:
        out[label] = {"ok": call()}
    except BaseException as exc:  # recorded, so one failing step does not hide the later ones
        out[label] = {"error": type(exc).__name__, "message": str(exc)}


def main():
    root, config = sys.argv[1], json.loads(sys.argv[2])
    sys.path.insert(0, root)
    # None in sys.modules behaves as "not installed": importing the name raises ImportError. The
    # optional semantic backend is always blocked: the advisors default to TF-IDF, and importing
    # sentence_transformers drags in torch, which would make every probe take a minute.
    for name in ["sentence_transformers", *config.get("block", [])]:
        sys.modules[name] = None

    def legacy_loaded():
        return [name for name in config["legacy"] if sys.modules.get(name) is not None]

    out = {}
    from backend.main import app

    out["legacy_after_app"] = legacy_loaded()
    attempt(out, "pipeline_import",
            lambda: bool(__import__("backend.services.modeling.advisor_pipeline", fromlist=["x"])))
    pipeline = sys.modules.get("backend.services.modeling.advisor_pipeline")
    out["dir_lists_export"] = pipeline is not None and "simulate_ban_sequence" in dir(pipeline)
    out["legacy_after_pipeline"] = legacy_loaded()

    from backend.services.modeling import contextual_mvp as mvp

    mvp.load_snapshot = lambda: SNAPSHOT
    mvp.hero_pool.cache_clear()
    from fastapi.testclient import TestClient

    client = TestClient(app, raise_server_exceptions=False)
    routes = {}
    for label, route, body in REQUESTS:
        response = client.post("/draft/" + route, json=body)
        routes[label] = [response.status_code, response.json() if response.status_code != 500 else None]
    out["routes"] = routes
    out["legacy_after_routes"] = legacy_loaded()
    out["loaded"] = sorted(name for name in ("sklearn", "numpy", "backend.services.llm.ban_advisor",
                                             "backend.services.llm.pick_advisor") if name in sys.modules)
    out["backend_modules"] = sorted(name for name in sys.modules if name.startswith("backend."))
    out["direct"] = {"picks": mvp.recommend_picks(**PICKS), "bans": mvp.recommend_bans(**BANS)}
    if config.get("control"):  # positive control: really import the legacy module, then re-measure
        attempt(out, "control_import",
                lambda: bool(__import__("backend.services.modeling.ban_recommender", fromlist=["x"])))
        out["legacy_after_control_import"] = legacy_loaded()
    if config.get("simulate"):
        def simulate():
            from backend.services.modeling import advisor_pipeline

            return advisor_pipeline.simulate_bans()

        attempt(out, "simulate", simulate)
    print(json.dumps(out, sort_keys=True, default=str))


if __name__ == "__main__":
    main()
