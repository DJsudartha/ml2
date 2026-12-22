"""Characterization of the four /draft handlers and the advisor pipeline's forwarding (WP-H, #143).

Pins what the handlers and ``advisor_pipeline`` hand to the next layer, before any of that
forwarding is shared. Every collaborator is replaced at the seam the code already exposes: the
pipeline functions the routes look up at call time, and ``recommend_next_*``/``build_*_advice``
inside the pipeline. No scorer, artifact, advisor model or dataset is touched.

Each field carries a value that differs from every other field, so crossing two of them
(``blue_picks``/``red_picks``, ``blue_bans``/``red_bans``) is detected, not only a dropped one.
"""
from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.services.modeling import advisor_pipeline

client = TestClient(app, raise_server_exceptions=False)

ROUTES = [  # (endpoint, pipeline function the route calls)
    ("/draft/recommend-bans", "recommend_bans"),
    ("/draft/advise-bans", "advise_bans"),
    ("/draft/recommend-picks", "recommend_picks"),
    ("/draft/advise-picks", "advise_picks"),
]

DISTINCT = {
    "team": "red", "blue_picks": ["B-pick"], "red_picks": ["R-pick-1", "R-pick-2"], "blue_bans": ["B-ban"],
    "red_bans": ["R-ban-1", "R-ban-2", "R-ban-3"], "top_k": 7, "strict_turn": False, "rerank_pool_size": 11,
}
DEFAULTS = {
    "team": "blue", "blue_picks": [], "red_picks": [], "blue_bans": [], "red_bans": [],
    "top_k": 3, "strict_turn": True, "rerank_pool_size": None,
}


def _spy(monkeypatch: pytest.MonkeyPatch, function: str, result: Any = None):
    calls: list[dict[str, Any]] = []

    def fake(**kwargs: Any) -> Any:
        calls.append(kwargs)
        return {"echo": function} if result is None else result

    monkeypatch.setattr(advisor_pipeline, function, fake)
    return calls


# ------------------------------------------------------------------------------- HTTP handlers

@pytest.mark.parametrize(("endpoint", "function"), ROUTES)
def test_each_route_forwards_every_field_by_keyword_to_its_own_pipeline_function(monkeypatch, endpoint, function):
    calls = {name: _spy(monkeypatch, name) for _, name in ROUTES}

    response = client.post(endpoint, json=DISTINCT)

    assert response.status_code == 200
    assert response.json() == {"echo": function}
    assert calls[function] == [DISTINCT]
    assert all(not seen for name, seen in calls.items() if name != function)


@pytest.mark.parametrize(("endpoint", "function"), ROUTES)
def test_omitted_request_fields_take_their_documented_defaults(monkeypatch, endpoint, function):
    calls = _spy(monkeypatch, function)

    assert client.post(endpoint, json={"team": "blue"}).status_code == 200
    assert calls == [DEFAULTS]


@pytest.mark.parametrize(("endpoint", "function"), ROUTES)
def test_request_values_are_coerced_before_forwarding(monkeypatch, endpoint, function):
    calls = _spy(monkeypatch, function)

    body = {"team": "red", "top_k": "5", "strict_turn": "false", "rerank_pool_size": "9"}
    assert client.post(endpoint, json=body).status_code == 200
    assert calls == [{**DEFAULTS, "team": "red", "top_k": 5, "strict_turn": False, "rerank_pool_size": 9}]
    assert type(calls[0]["top_k"]) is int and type(calls[0]["rerank_pool_size"]) is int


@pytest.mark.parametrize(("endpoint", "function"), ROUTES)
def test_the_response_is_the_pipeline_result_unchanged(monkeypatch, endpoint, function):
    payload = {"recommendation": {"recommendations": []}, "advisor": None, "extra": [1, {"a": 2.5}]}
    _spy(monkeypatch, function, payload)

    response = client.post(endpoint, json={"team": "blue"})

    assert (response.status_code, response.json()) == (200, payload)


@pytest.mark.parametrize(("endpoint", "function"), ROUTES)
def test_a_value_error_from_the_pipeline_becomes_a_422_with_its_message(monkeypatch, endpoint, function):
    def refuse(**kwargs: Any):
        raise ValueError("synthetic refusal")

    monkeypatch.setattr(advisor_pipeline, function, refuse)

    response = client.post(endpoint, json={"team": "blue"})

    assert (response.status_code, response.json()) == (422, {"detail": "synthetic refusal"})


@pytest.mark.parametrize(("endpoint", "function"), ROUTES)
def test_any_other_pipeline_error_is_an_unhandled_500(monkeypatch, endpoint, function):
    def explode(**kwargs: Any):
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(advisor_pipeline, function, explode)

    response = client.post(endpoint, json={"team": "blue"})

    assert response.status_code == 500
    assert "synthetic failure" not in response.text


@pytest.mark.parametrize(("endpoint", "function"), ROUTES)
def test_request_validation_failures_are_422_before_the_pipeline_is_called(monkeypatch, endpoint, function):
    calls = _spy(monkeypatch, function)

    missing = client.post(endpoint, json={})
    wrong_team = client.post(endpoint, json={"team": "green"})

    assert missing.status_code == wrong_team.status_code == 422
    assert [(d["type"], d["loc"]) for d in missing.json()["detail"]] == [("missing", ["body", "team"])]
    assert [(d["type"], d["loc"]) for d in wrong_team.json()["detail"]] == [("literal_error", ["body", "team"])]
    assert calls == []


@pytest.mark.parametrize(("endpoint", "function"), ROUTES)
def test_only_post_is_routed(endpoint, function):
    assert client.get(endpoint).status_code == 405
    assert client.put(endpoint, json={"team": "blue"}).status_code == 405


# ------------------------------------------------------------------------------- pipeline forwarding

@pytest.mark.parametrize(("function", "target"), [("recommend_bans", "recommend_next_bans"),
                                                   ("recommend_picks", "recommend_next_picks")])
def test_pipeline_recommend_forwards_to_the_matching_scorer_entry_point(monkeypatch, function, target):
    seen: dict[str, list[dict[str, Any]]] = {"recommend_next_bans": [], "recommend_next_picks": []}
    result = {"recommendations": ["sentinel"]}
    for name in seen:
        monkeypatch.setattr(advisor_pipeline, name,
                            lambda _name=name, **kwargs: seen[_name].append(kwargs) or result)

    assert getattr(advisor_pipeline, function)(**DISTINCT) is result
    assert seen[target] == [DISTINCT]
    assert seen["recommend_next_bans" if target.endswith("picks") else "recommend_next_picks"] == []


@pytest.mark.parametrize(("function", "target"), [("recommend_bans", "recommend_next_bans"),
                                                   ("recommend_picks", "recommend_next_picks")])
def test_pipeline_recommend_defaults_are_forwarded_as_given(monkeypatch, function, target):
    seen: list[dict[str, Any]] = []
    monkeypatch.setattr(advisor_pipeline, target, lambda **kwargs: seen.append(kwargs) or {})

    getattr(advisor_pipeline, function)()

    assert seen == [{"blue_picks": None, "red_picks": None, "blue_bans": None, "red_bans": None,
                     "team": "blue", "top_k": 3, "strict_turn": True, "rerank_pool_size": None}]


@pytest.mark.parametrize(("function", "recommend", "builder"), [
    ("advise_bans", "recommend_bans", "build_ban_advice"),
    ("advise_picks", "recommend_picks", "build_pick_advice"),
])
def test_pipeline_advise_recommends_then_builds_advice_from_that_same_recommendation(
        monkeypatch, function, recommend, builder):
    recommendation = {"recommendations": [{"hero": "sentinel"}]}
    advisor = {"advice": "sentinel advice"}
    order: list[str] = []
    recommend_calls: list[dict[str, Any]] = []
    builder_calls: list[dict[str, Any]] = []

    def fake_recommend(**kwargs: Any):
        order.append("recommend")
        recommend_calls.append(kwargs)
        return recommendation

    def fake_builder(**kwargs: Any):
        order.append("advise")
        builder_calls.append(kwargs)
        return advisor

    monkeypatch.setattr(advisor_pipeline, recommend, fake_recommend)
    monkeypatch.setattr(advisor_pipeline, builder, fake_builder)

    result = getattr(advisor_pipeline, function)(**DISTINCT)

    assert order == ["recommend", "advise"]
    assert recommend_calls == [DISTINCT]
    assert builder_calls == [{"recommendation": recommendation, **{k: DISTINCT[k] for k in (
        "blue_picks", "red_picks", "blue_bans", "red_bans")}}]
    assert builder_calls[0]["recommendation"] is recommendation
    assert list(result) == ["recommendation", "advisor"]
    assert result["recommendation"] is recommendation and result["advisor"] is advisor


@pytest.mark.parametrize(("function", "recommend", "builder"), [
    ("advise_bans", "recommend_bans", "build_ban_advice"),
    ("advise_picks", "recommend_picks", "build_pick_advice"),
])
def test_pipeline_advise_passes_omitted_lists_through_as_none(monkeypatch, function, recommend, builder):
    builder_calls: list[dict[str, Any]] = []
    monkeypatch.setattr(advisor_pipeline, recommend, lambda **kwargs: {"recommendations": []})
    monkeypatch.setattr(advisor_pipeline, builder, lambda **kwargs: builder_calls.append(kwargs) or {})

    getattr(advisor_pipeline, function)()

    assert builder_calls == [{"recommendation": {"recommendations": []}, "blue_picks": None,
                              "red_picks": None, "blue_bans": None, "red_bans": None}]


@pytest.mark.parametrize(("function", "recommend", "builder"), [
    ("advise_bans", "recommend_bans", "build_ban_advice"),
    ("advise_picks", "recommend_picks", "build_pick_advice"),
])
def test_pipeline_advise_propagates_recommendation_errors_without_building_advice(
        monkeypatch, function, recommend, builder):
    def refuse(**kwargs: Any):
        raise ValueError("synthetic refusal")

    built: list[Any] = []
    monkeypatch.setattr(advisor_pipeline, recommend, refuse)
    monkeypatch.setattr(advisor_pipeline, builder, lambda **kwargs: built.append(kwargs))

    with pytest.raises(ValueError, match="synthetic refusal"):
        getattr(advisor_pipeline, function)()
    assert built == []
