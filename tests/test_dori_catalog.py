"""Synthetic Dori current-catalog behavior, independent of historical evidence."""

from fastapi.testclient import TestClient
import pytest

from backend.main import app
from backend.services.modeling import contextual_mvp as mvp


@pytest.fixture(autouse=True)
def isolated_configuration(monkeypatch):
    loader = mvp.load_snapshot
    monkeypatch.delenv("ML2_SIMULATOR_HERO_POOL", raising=False)
    monkeypatch.delenv("ML2_DISABLED_HEROES", raising=False)
    mvp.hero_pool.cache_clear()
    loader.cache_clear()
    yield
    mvp.hero_pool.cache_clear()
    loader.cache_clear()


@pytest.fixture
def synthetic(monkeypatch):
    snapshot = {
        "version": "synthetic-dori-test", "fit_status": "synthetic",
        "counts": {"games": 17}, "limitations": {"synthetic": "not historical evidence"},
        "simulator_heroes": ["Dori", "Syn Alpha", "Syn Beta", "Syn Other"],
        "protocol": {"global_uniform_pseudocount": 1, "conditional_prior_memberships": 2,
                     "weights": {"global": .2, "batch": .35, "side": .15, "ally": .15, "enemy": .15}},
        "statistics": {"global": {"Syn Alpha": 3, "Syn Beta": 1}, "batch": {}, "side": {},
                       "ally": {"Syn Other": {"Syn Beta": 2}}, "enemy": {}},
        "ban_phase_counts": {"1": {"blue": {"Syn Alpha": 2}, "red": {}},
                             "2": {"blue": {}, "red": {}}},
    }
    monkeypatch.setattr(mvp, "load_snapshot", lambda: snapshot)
    return snapshot


def test_synthetic_current_catalog_contains_dori_once(synthetic):
    assert mvp.hero_pool().count("Dori") == 1


@pytest.mark.parametrize("action", ["pick", "ban"])
def test_dori_without_observations_has_explicit_zero_fallback(synthetic, action):
    recommend = mvp.recommend_picks if action == "pick" else mvp.recommend_bans
    result = recommend(strict_turn=False, top_k=4)
    dori = next(row for row in result["recommendations"] if row["hero"] == "Dori")
    assert dori["score"] == 0
    assert set(dori["score_components"].values()) == {0}
    assert dori["evidence_source"] == "catalog_fallback"
    assert dori["reasons"] == ["Deterministic simulator-pool fallback; no observed support"]
    fallback = [row["hero"] for row in result["recommendations"] if row["evidence_source"] == "catalog_fallback"]
    assert fallback == sorted(fallback)
    assert result["historical_eligibility"] == "unknown"


@pytest.mark.parametrize("field", ["blue_picks", "red_picks", "blue_bans", "red_bans", "disabled"])
def test_dori_is_excluded_when_unavailable(synthetic, monkeypatch, field):
    request = {"strict_turn": False, "top_k": 4}
    if field == "disabled":
        monkeypatch.setenv("ML2_DISABLED_HEROES", "Dori")
    elif field == "red_picks":
        request.update(blue_picks=["Syn Other"], red_picks=["Dori"])
    else:
        request[field] = ["Dori"]
    for recommend in (mvp.recommend_picks, mvp.recommend_bans):
        assert "Dori" not in {row["hero"] for row in recommend(**request)["recommendations"]}


def test_unobserved_dori_context_uses_global_prior_with_mixed_ally_context(synthetic):
    # At B2,B3, two prior blue picks are allies. Global Alpha=4/6; Other's
    # conditional Alpha=1/3, missing Dori Alpha=2/3; ally average=1/2.
    scores = mvp.contextual_scores(synthetic["statistics"], synthetic["protocol"],
                                   "B2,B3", "blue", ["Syn Other", "Dori"], ["Dori"])
    assert scores["Syn Alpha"]["components"]["ally"] == pytest.approx(1 / 2)
    assert scores["Syn Alpha"]["components"]["enemy"] == pytest.approx(2 / 3)
    assert scores["Syn Alpha"]["score"] == pytest.approx(77 / 120)


def test_api_accepts_dori_and_preserves_duplicate_and_strict_turn_rejections(synthetic):
    client = TestClient(app)
    response = client.post("/draft/recommend-picks", json={
        "team": "red", "blue_picks": ["Dori"], "strict_turn": False})
    assert response.status_code == 200
    assert response.json()["batch_id"] == "R1,R2"
    assert response.json()["remaining_selections"] == 2
    response = client.post("/draft/recommend-bans", json={"team": "red", "blue_bans": ["Dori"]})
    assert response.status_code == 200
    for request in ({"blue_picks": ["Dori"], "red_bans": ["Dori"], "strict_turn": False},
                    {"team": "red", "blue_picks": ["Dori"]}):
        assert client.post("/draft/recommend-picks", json=request).status_code == 422
