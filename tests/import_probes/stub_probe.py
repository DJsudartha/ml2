"""Fresh-interpreter probe for tests/test_serving_import_boundary.py (not collected by pytest).

Usage: python -I stub_probe.py REPO_ROOT. Installs a stub for ``backend.services.modeling.ban_recommender``
before ``advisor_pipeline`` is imported, so the legacy dependency boundary is exercised without
pandas, xgboost or any trained model. Prints one JSON document with what the stub received.
"""
from __future__ import annotations

import json
import sys
import types


def main():
    sys.path.insert(0, sys.argv[1])
    sys.modules["sentence_transformers"] = None  # the optional semantic backend is irrelevant here
    calls = []

    def simulate_ban_sequence(*args, **kwargs):
        calls.append([list(args), kwargs])
        return {"stub": True}

    stub = types.ModuleType("backend.services.modeling.ban_recommender")
    stub.simulate_ban_sequence = simulate_ban_sequence
    sys.modules[stub.__name__] = stub

    from backend.services.modeling import advisor_pipeline
    from backend.services.modeling.advisor_pipeline import simulate_ban_sequence as exported

    out = {"export_is_stub": exported is simulate_ban_sequence
           and advisor_pipeline.simulate_ban_sequence is simulate_ban_sequence}
    out["keywords"] = {"ok": advisor_pipeline.simulate_bans(
        blue_picks=["a"], red_picks=["b"], blue_bans=["c"], red_bans=["d"], top_k=5)}
    out["positional"] = {"ok": advisor_pipeline.simulate_bans(["a"], ["b"], ["c"], ["d"], 7)}
    out["defaults"] = {"ok": advisor_pipeline.simulate_bans()}
    out["calls"] = calls
    print(json.dumps(out, sort_keys=True))


if __name__ == "__main__":
    main()
