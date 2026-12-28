"""Owner-authorized committed-catalog checks; never report artifact field values.

Only the two serving artifacts are read. Historical inputs and replay payloads
are outside this module's scope; equal artifact fields are compared in memory.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from backend.main import app
from backend.services.modeling import contextual_mvp as mvp


ARTIFACTS = Path(__file__).resolve().parents[1] / "backend/services/modeling/mvp_artifacts"
ACTIVE_SHA256 = "5467be69b1fb20ccd7a9859b3987c56580914a15b6e1c1b6e6263adbf8a53dac"
INCUMBENT_SHA256 = "59be2a4013f89d284daa1e637d2ce5a8874cc6e7efb320409d796421199a898e"


@pytest.fixture(autouse=True)
def default_catalog_configuration(monkeypatch):
    monkeypatch.delenv("ML2_SIMULATOR_HERO_POOL", raising=False)
    monkeypatch.delenv("ML2_DISABLED_HEROES", raising=False)
    mvp.load_snapshot.cache_clear()
    mvp.hero_pool.cache_clear()
    yield
    mvp.load_snapshot.cache_clear()
    mvp.hero_pool.cache_clear()


def require_safe(condition, message):
    """Keep assertion rewriting and failure output away from artifact contents."""
    if not condition:
        pytest.fail(message, pytrace=False)


def read_verified_artifact(filename, expected_sha256):
    raw = (ARTIFACTS / filename).read_bytes()
    require_safe(hashlib.sha256(raw).hexdigest() == expected_sha256,
                 "Committed artifact digest differs from the approved pin")
    return json.loads(raw)


def test_default_serving_catalog_activates_dori_once():
    require_safe(mvp.ARTIFACT == ARTIFACTS / "contextual-v1-dori.json",
                 "Active serving artifact is not the approved Dori artifact")
    require_safe(mvp.ARTIFACT_SHA256 == ACTIVE_SHA256,
                 "Active serving digest is not the approved Dori pin")
    pool = mvp.hero_pool()
    require_safe(len(pool) == 134 and pool.count("Dori") == 1,
                 "Default serving catalog must contain 134 unique heroes including Dori")


@pytest.mark.parametrize("route,payload", [
    ("recommend-picks", {"team": "red", "blue_picks": ["Dori"], "strict_turn": False}),
    ("recommend-bans", {"team": "red", "blue_bans": ["Dori"]}),
])
def test_active_api_accepts_dori_without_a_snapshot_fixture(route, payload):
    response = TestClient(app).post(f"/draft/{route}", json=payload)
    require_safe(response.status_code == 200, "Active API rejected a valid Dori draft")
    body = response.json()
    require_safe(body["source_provenance"]["artifact_sha256"] == ACTIVE_SHA256,
                 "Active API response does not identify the approved Dori artifact")


def test_committed_artifact_revision_changes_only_the_two_approved_fields():
    incumbent = read_verified_artifact("contextual-v1.json", INCUMBENT_SHA256)
    active = read_verified_artifact("contextual-v1-dori.json", ACTIVE_SHA256)
    require_safe(set(incumbent) == set(active), "Artifact key sets differ")
    changed_fields = {key for key in incumbent if incumbent[key] != active[key]}
    require_safe(changed_fields == {"simulator_heroes", "simulator_source_sha256"},
                 "Artifact revision differs outside the two approved catalog fields")
    old_catalog = incumbent["simulator_heroes"]
    new_catalog = active["simulator_heroes"]
    require_safe("Dori" not in old_catalog and new_catalog == sorted([*old_catalog, "Dori"])
                 and len(new_catalog) == len(set(new_catalog)) == 134,
                 "Artifact catalog revision must add exactly one Dori")
