"""Synthetic characterization of the contextual scorer's current observable behavior.

Scope (issue #138, parent #137): test-only. These tests record what
``backend.services.modeling.contextual_mvp.recommend_picks`` / ``recommend_bans`` and the
four ``/draft/*`` routes do today, so later import, constant and forwarding refactors can be
judged against independent expectations. They do NOT validate model quality, and they say
nothing about the committed serving artifact: every test below runs against a small synthetic
snapshot injected through the module's ``load_snapshot`` seam, and the real artifact path is
pointed at a file that does not exist so an accidental read fails loudly.

Existing coverage inventory (tests/test_contextual_mvp.py, tests/test_draft_api.py), which this
file extends rather than repeats:
  * seven real-artifact golden pick batches, partial-pair filtering for three batches, one
    permuted completed pair, future bans at R3 / missing bans at R4, strict-turn rejection,
    catalog fallback, disabled-hero exclusion, four 422 shapes on one route, four unmocked
    routes, phase/team ban scores, the 20-action walk, artifact/export integrity guards,
    and mocked route forwarding.
Missing matrix added here (synthetic only):
  * worked, hand-derived scores, ranks, components and tie order        -> Alpha..Foxtrot cases
  * non-strict bans and non-strict picks (other side, missing/partial bans)
  * which pick is treated as the open pair member; unordered completed pairs
  * all ten pick counts and all ten ban counts: team, order, turn, phase, batch metadata
  * oversized lists, duplicate / unknown / disabled / pool-override heroes, both sides
  * terminal states, top_k and rerank_pool_size boundaries
  * response key sets and value types, exact reason / evidence strings, input immutability
  * the same rejections and a success shape through the real FastAPI routes

Expected numbers are exact fractions worked from the documented mixture (docs/
backend-recommendation-mvp.md) on the synthetic statistics below; they are not read back from
the implementation. Behavior that looks questionable is pinned as *current* behavior and named
as such; it is reported, not repaired here.
"""
from __future__ import annotations

from copy import deepcopy
from fractions import Fraction as F
import json

from fastapi.testclient import TestClient
import pytest

from backend.main import app
from backend.services.modeling import contextual_mvp as mvp

CLIENT = TestClient(app)

POOL = (
    "Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot", "Golf", "Hotel", "India",
    "Juliet", "Kilo", "Lima", "Mike", "November", "Oscar", "Papa", "Quebec", "Romeo",
    "Sierra", "Tango", "Uniform", "Victor",
)  # 22 heroes; Alpha..Foxtrot have synthetic observed statistics, the rest are fallback.


def _snapshot():
    return {
        "schema_version": 1,
        "version": "synthetic-contextual-test-v0",
        "fit_status": "synthetic-fixture",
        "limitations": {"synthetic": "fixture only; says nothing about real data"},
        # games is 17 on purpose: ban_rate is currently n / 17 (a literal in the scorer).
        "counts": {"games": 17, "matches": 5, "examples": 7, "positive_memberships": 11},
        "simulator_heroes": list(POOL),
        "protocol": {
            "global_uniform_pseudocount": 1,
            "conditional_prior_memberships": 2,
            "weights": {"global": 0.5, "batch": 0.25, "side": 0.125, "ally": 0.0625, "enemy": 0.0625},
        },
        "statistics": {
            "global": {"Alpha": 4, "Bravo": 2, "Charlie": 1, "Delta": 1, "Echo": 2, "Foxtrot": 0},
            "batch": {"B1": {"Alpha": 2, "Bravo": 1}, "B2,B3": {"Charlie": 3}},
            "side": {"blue": {"Alpha": 3, "Charlie": 1}, "red": {"Bravo": 2, "Delta": 1}},
            "ally": {"Alpha": {"Bravo": 2}, "Bravo": {"Alpha": 1, "Delta": 1}},
            "enemy": {"Charlie": {"Alpha": 1}, "Delta": {"Delta": 2}},
        },
        "ban_phase_counts": {
            "1": {"blue": {"Alpha": 3, "Bravo": 1, "Echo": 0}, "red": {"Bravo": 2, "Charlie": 2}},
            "2": {"blue": {"Delta": 4}, "red": {}},
        },
    }


@pytest.fixture(autouse=True)
def synthetic_serving_state(monkeypatch, tmp_path):
    snapshot = _snapshot()
    monkeypatch.setattr(mvp, "ARTIFACT", tmp_path / "real-artifact-must-not-be-read.json")
    monkeypatch.setattr(mvp, "load_snapshot", lambda: snapshot)
    monkeypatch.delenv("ML2_SIMULATOR_HERO_POOL", raising=False)
    monkeypatch.delenv("ML2_DISABLED_HEROES", raising=False)
    mvp.hero_pool.cache_clear()
    yield snapshot
    mvp.hero_pool.cache_clear()


# Hand-written chronology (independent of the module's sequence constants).
PICKS = ("Golf", "Hotel", "India", "Juliet", "Kilo", "Lima", "Mike", "November", "Oscar", "Papa")
PICK_SIDES = ("blue", "red", "red", "blue", "blue", "red", "red", "blue", "blue", "red")
BANS = ("Quebec", "Romeo", "Sierra", "Tango", "Uniform", "Victor", "Alpha", "Charlie", "Delta", "Echo")
BAN_SIDES = ("blue", "red", "blue", "red", "blue", "red", "red", "blue", "red", "blue")
W_BANS = {"blue_bans": ["Quebec", "Sierra", "Uniform"], "red_bans": ["Romeo", "Tango", "Victor"]}


def _split(items, sides):
    return ([h for h, s in zip(items, sides) if s == "blue"],
            [h for h, s in zip(items, sides) if s == "red"])


def pick_state(count):
    """Canonical state before pick `count` (0-10) with the current phase's bans complete."""
    blue, red = _split(PICKS[:count], PICK_SIDES)
    bb, rb = _split(BANS[: 6 if count < 6 else 10], BAN_SIDES)
    return {"blue_picks": blue, "red_picks": red, "blue_bans": bb, "red_bans": rb}


def ban_state(count):
    """Canonical state before ban `count` (0-10): no picks in phase one, three each in phase two."""
    bb, rb = _split(BANS[:count], BAN_SIDES)
    blue, red = _split(PICKS[: 0 if count < 6 else 6], PICK_SIDES)
    return {"blue_picks": blue, "red_picks": red, "blue_bans": bb, "red_bans": rb}


def close(fraction):
    return pytest.approx(float(fraction), rel=1e-12, abs=1e-15)


def heroes(result):
    return [r["hero"] for r in result["recommendations"]]


def scores(result):
    return {r["hero"]: r["score"] for r in result["recommendations"]}


def rejected(call, **kwargs):
    with pytest.raises(ValueError) as caught:
        call(**kwargs)
    return str(caught.value)


@pytest.fixture(params=[mvp.recommend_picks, mvp.recommend_bans], ids=["picks", "bans"])
def either(request):
    return request.param


# --------------------------------------------------------------------------- worked scores

def test_first_blue_pick_matches_worked_scores_ranks_and_components():
    result = mvp.recommend_picks(team="blue", **pick_state(0), top_k=9)
    assert heroes(result) == ["Alpha", "Bravo", "Echo", "Charlie", "Delta", "Foxtrot",
                              "Golf", "Hotel", "India"]
    worked = {"Alpha": F(193, 480), "Bravo": F(31, 160), "Echo": F(23, 160),
              "Charlie": F(7, 60), "Delta": F(23, 240), "Foxtrot": F(23, 480)}
    by_hero = {r["hero"]: r for r in result["recommendations"]}
    for hero, expected in worked.items():
        assert by_hero[hero]["score"] == close(expected)
        assert by_hero[hero]["score_components"]["prior_score"] == by_hero[hero]["score"]
        assert by_hero[hero]["evidence_source"] == "finalized_development_statistics"
    alpha = by_hero["Alpha"]["score_components"]
    assert (alpha["global"], alpha["batch"], alpha["side"], alpha["ally"], alpha["enemy"]) == (
        close(F(5, 16)), close(F(21, 40)), close(F(29, 48)), close(F(5, 16)), close(F(5, 16)))
    foxtrot = by_hero["Foxtrot"]["score_components"]  # pseudocount keeps a zero-count hero > 0
    assert (foxtrot["global"], foxtrot["batch"], foxtrot["side"]) == (
        close(F(1, 16)), close(F(1, 40)), close(F(1, 48)))
    for hero in ("Golf", "Hotel", "India"):  # fallback: score exactly zero, alphabetical
        assert by_hero[hero]["score"] == 0.0
        assert by_hero[hero]["evidence_source"] == "catalog_fallback"
    assert [r["rank"] for r in result["recommendations"]] == list(range(1, 10))
    assert result["fallback_count"] == 3


def test_non_strict_preview_for_other_side_scores_with_requested_side_statistics():
    result = mvp.recommend_picks(team="red", strict_turn=False, **pick_state(0), top_k=6)
    assert heroes(result) == ["Alpha", "Bravo", "Echo", "Delta", "Charlie", "Foxtrot"]
    for hero, expected in {"Alpha": F(219, 640), "Bravo": F(157, 640), "Echo": F(93, 640),
                           "Delta": F(39, 320), "Charlie": F(31, 320), "Foxtrot": F(31, 640)}.items():
        assert scores(result)[hero] == close(expected)
    # Turn metadata still describes the draft turn that is really next (blue's B1).
    assert (result["team"], result["turn_override"], result["pick_order"]) == ("red", True, 1)
    assert (result["turn_index"], result["global_pick_index"], result["batch_id"]) == (7, 1, "B1")


def test_ally_and_enemy_context_is_averaged_and_independent_of_list_order():
    state = {"team": "red", "blue_picks": ["Charlie", "Hotel", "India"],
             "red_picks": ["Alpha", "Bravo"], **W_BANS, "top_k": 6}
    result = mvp.recommend_picks(**state)
    assert heroes(result) == ["Echo", "Delta", "Foxtrot", "Golf", "Juliet", "Kilo"]
    for hero, expected in {"Echo": F(1277, 7680), "Delta": F(331, 2304), "Foxtrot": F(1277, 23040)}.items():
        assert scores(result)[hero] == close(expected)
    delta = [r for r in result["recommendations"] if r["hero"] == "Delta"][0]["score_components"]
    assert (delta["global"], delta["batch"], delta["side"], delta["ally"], delta["enemy"]) == (
        close(F(1, 8)), close(F(1, 8)), close(F(1, 4)), close(F(3, 16)), close(F(1, 9)))
    permuted = {**state, "blue_picks": ["India", "Hotel", "Charlie"], "red_picks": ["Bravo", "Alpha"]}
    assert mvp.recommend_picks(**permuted) == result


def test_context_heroes_without_statistics_contribute_the_global_baseline():
    # Red's picks have no enemy statistics, so they add the plain global distribution and
    # only the ally context (Alpha, batch B2,B3) moves these scores away from the baseline.
    with_fallback_enemies = mvp.recommend_picks(team="blue", blue_picks=["Alpha"],
                                                red_picks=["Golf", "Hotel"], **W_BANS, top_k=5)
    for hero, expected in {"Charlie": F(1009, 3840), "Bravo": F(433, 2560), "Echo": F(353, 2560),
                           "Delta": F(353, 3840), "Foxtrot": F(353, 7680)}.items():
        assert scores(with_fallback_enemies)[hero] == close(expected)
    assert heroes(with_fallback_enemies) == ["Charlie", "Bravo", "Echo", "Delta", "Foxtrot"]


def test_ban_scores_are_phase_team_frequencies_with_zero_count_evidence_sorted_by_name():
    result = mvp.recommend_bans(team="blue", **ban_state(0), top_k=6)
    assert heroes(result) == ["Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot"]
    assert [r["score"] for r in result["recommendations"]] == [0.75, 0.25, 0.0, 0.0, 0.0, 0.0]
    # Echo is listed with count zero: it keeps "evidence" yet ties the fallback heroes at 0.0,
    # so name order interleaves evidence-backed and fallback rows (current behavior).
    assert [r["evidence_source"] for r in result["recommendations"]] == [
        "finalized_development_statistics", "finalized_development_statistics", "catalog_fallback",
        "catalog_fallback", "finalized_development_statistics", "catalog_fallback"]
    assert [r["reasons"] for r in result["recommendations"]][:3] == [
        ["Source-backed completed-phase ban frequency"], ["Source-backed completed-phase ban frequency"],
        ["Deterministic simulator-pool fallback; no observed support"]]
    alpha = result["recommendations"][0]["score_components"]
    assert alpha["phase_fit_share"] == 0.75 and alpha["ban_rate"] == close(F(3, 17))
    assert result["fallback_count"] == 3


def test_second_phase_ban_uses_phase_two_counts_and_empty_counts_mean_all_fallback():
    blue = mvp.recommend_bans(team="blue", **ban_state(7), top_k=4)
    assert heroes(blue) == ["Delta", "Bravo", "Charlie", "Echo"]
    assert blue["recommendations"][0]["score"] == 1.0
    assert blue["recommendations"][0]["score_components"]["ban_rate"] == close(F(4, 17))
    red = mvp.recommend_bans(team="red", **ban_state(6), top_k=4)
    assert heroes(red) == ["Alpha", "Bravo", "Charlie", "Delta"]  # catalog order: no phase-2 red data
    assert {r["evidence_source"] for r in red["recommendations"]} == {"catalog_fallback"}
    assert red["fallback_count"] == 4 and all(r["score"] == 0.0 for r in red["recommendations"])


# --------------------------------------------------------------------------- pair semantics

def test_open_pair_member_is_ignored_as_context_and_excluded_from_candidates():
    first = mvp.recommend_picks(team="red", blue_picks=["Alpha"], red_picks=[], **W_BANS, top_k=20)
    second = mvp.recommend_picks(team="red", blue_picks=["Alpha"], red_picks=["Bravo"], **W_BANS, top_k=20)
    for hero, expected in {"Echo": F(111, 640), "Delta": F(9, 64), "Charlie": F(37, 320),
                           "Foxtrot": F(37, 640)}.items():
        assert scores(first)[hero] == close(expected)
        assert scores(second)[hero] == close(expected)
    assert "Bravo" in heroes(first) and "Bravo" not in heroes(second)
    assert "Alpha" not in heroes(first) and "Alpha" not in heroes(second)
    assert (first["remaining_selections"], second["remaining_selections"]) == (2, 1)
    assert first["inference_mode"] == "unordered_prebatch_marginal_hero_scores"
    assert second["inference_mode"] == "remaining_member_filter_only"
    assert (second["batch_id"], second["batch_size"], second["pick_order"]) == ("R1,R2", 2, 2)


@pytest.mark.parametrize("count", [2, 4, 8])
def test_second_pair_member_state_scores_like_the_state_before_the_pair_started(count):
    before = mvp.recommend_picks(team=PICK_SIDES[count], **pick_state(count - 1), top_k=20)
    after = mvp.recommend_picks(team=PICK_SIDES[count], **pick_state(count), top_k=20)
    chosen = PICKS[count - 1]
    assert chosen in heroes(before) and chosen not in heroes(after)
    for hero, score in scores(after).items():
        assert score == scores(before)[hero]
    assert after["remaining_selections"] == 1 and before["remaining_selections"] == 2


def test_open_pair_member_is_the_last_listed_pick_current_behavior():
    # Current behavior: the trailing entry of the side's pick list is treated as the open pair
    # member, so list order matters for an in-progress pair (unlike completed pairs above).
    base = {"team": "blue", "red_picks": ["Golf", "Hotel"], **W_BANS, "top_k": 5}
    alpha_first = mvp.recommend_picks(blue_picks=["Alpha", "Oscar"], **base)
    oscar_first = mvp.recommend_picks(blue_picks=["Oscar", "Alpha"], **base)
    assert scores(alpha_first)["Charlie"] == close(F(1009, 3840))
    assert scores(oscar_first)["Charlie"] == close(F(4, 15))
    for hero, expected in {"Bravo": F(23, 160), "Echo": F(23, 160), "Delta": F(23, 240),
                           "Foxtrot": F(23, 480)}.items():
        assert scores(oscar_first)[hero] == close(expected)


def test_non_strict_preview_for_the_other_side_during_an_open_pair_current_behavior():
    # Current behavior: the open-pair trim is applied to the side that is really on turn (red),
    # not to the requested side, so a blue preview ignores red's already-chosen member.
    preview = mvp.recommend_picks(team="blue", strict_turn=False, blue_picks=["Alpha"],
                                  red_picks=["Bravo"], **W_BANS, top_k=5)
    equivalent = mvp.recommend_picks(team="blue", strict_turn=False, blue_picks=["Alpha"],
                                     red_picks=[], **W_BANS, top_k=6)
    for hero, expected in {"Echo": F(85, 512), "Charlie": F(101, 768), "Delta": F(85, 768),
                           "Foxtrot": F(85, 1536)}.items():
        assert scores(preview)[hero] == close(expected) == scores(equivalent)[hero]
    assert "Bravo" not in heroes(preview) and "Bravo" in heroes(equivalent)
    assert (preview["team"], preview["turn_override"], preview["pick_order"]) == ("blue", True, 2)
    assert (preview["turn_index"], preview["global_pick_index"], preview["batch_id"]) == (9, 3, "R1,R2")


@pytest.mark.parametrize("count,swap", [
    (3, {"red_picks": ["India", "Hotel"]}),
    (5, {"blue_picks": ["Golf", "Kilo", "Juliet"], "red_picks": ["India", "Hotel"]}),
    (9, {"blue_picks": ["Golf", "Kilo", "Juliet", "Oscar", "November"],
         "red_picks": ["India", "Hotel", "Lima", "Mike"]}),
])
def test_completed_pair_member_order_does_not_change_the_response(count, swap):
    state = pick_state(count)
    swapped = {**state, **swap}
    assert swapped != state and all(sorted(swapped[k]) == sorted(state[k]) for k in swap)
    assert mvp.recommend_picks(team=PICK_SIDES[count], **swapped, top_k=6) == \
        mvp.recommend_picks(team=PICK_SIDES[count], **state, top_k=6)


# ----------------------------------------------------------------------- turn metadata tables

PICK_TABLE = [
    # count, team, pick_order, phase, turn_index, global_pick_index, batch, size, remaining, mode, profile
    (0, "blue", 1, 1, 7, 1, "B1", 1, 1, "unordered_prebatch_marginal_hero_scores", "opener"),
    (1, "red", 1, 1, 8, 2, "R1,R2", 2, 2, "unordered_prebatch_marginal_hero_scores", "bridge"),
    (2, "red", 2, 1, 9, 3, "R1,R2", 2, 1, "remaining_member_filter_only", "bridge"),
    (3, "blue", 2, 1, 10, 4, "B2,B3", 2, 2, "unordered_prebatch_marginal_hero_scores", "bridge"),
    (4, "blue", 3, 1, 11, 5, "B2,B3", 2, 1, "remaining_member_filter_only", "bridge"),
    (5, "red", 3, 1, 12, 6, "R3", 1, 1, "unordered_prebatch_marginal_hero_scores", "bridge"),
    (6, "red", 4, 2, 17, 7, "R4", 1, 1, "unordered_prebatch_marginal_hero_scores", "closer"),
    (7, "blue", 4, 2, 18, 8, "B4,B5", 2, 2, "unordered_prebatch_marginal_hero_scores", "closer"),
    (8, "blue", 5, 2, 19, 9, "B4,B5", 2, 1, "remaining_member_filter_only", "closer"),
    (9, "red", 5, 2, 20, 10, "R5", 1, 1, "unordered_prebatch_marginal_hero_scores", "closer"),
]


@pytest.mark.parametrize("row", PICK_TABLE, ids=[f"pick{r[0]}" for r in PICK_TABLE])
def test_pick_turn_and_batch_metadata_for_every_pick_count(row):
    count, team, order, phase, turn, global_index, batch, size, remaining, mode, profile = row
    result = mvp.recommend_picks(team=team, **pick_state(count), top_k=20)
    assert (result["team"], result["pick_order"], result["phase_index"], result["turn_index"]) == (
        team, order, phase, turn)
    assert (result["global_pick_index"], result["turn_override"]) == (global_index, False)
    assert (result["batch_id"], result["batch_size"], result["remaining_selections"]) == (
        batch, size, remaining)
    assert result["inference_mode"] == mode
    title = {"opener": "Opener", "bridge": "Bridge", "closer": "Closer"}[profile]
    assert result["order_profile"] == {"id": profile, "title": title,
                                       "summary": "Canonical pre-batch context"}
    assert result["ban_knowledge"] == "completed_phases_known"
    eligible = 22 - count - (6 if count < 6 else 10)
    assert result["candidate_count"] == eligible == result["rerank_pool_size"]
    used = set(sum(pick_state(count).values(), []))
    assert not used & set(heroes(result)) and len(result["recommendations"]) == min(20, eligible)


BAN_TABLE = [  # count, team, ban_order, turn_index, phase
    (0, "blue", 1, 1, 1), (1, "red", 1, 2, 1), (2, "blue", 2, 3, 1), (3, "red", 2, 4, 1),
    (4, "blue", 3, 5, 1), (5, "red", 3, 6, 1), (6, "red", 4, 13, 2), (7, "blue", 4, 14, 2),
    (8, "red", 5, 15, 2), (9, "blue", 5, 16, 2),
]


@pytest.mark.parametrize("row", BAN_TABLE, ids=[f"ban{r[0]}" for r in BAN_TABLE])
def test_ban_turn_metadata_for_every_ban_count(row):
    count, team, order, turn, phase = row
    result = mvp.recommend_bans(team=team, **ban_state(count), top_k=20)
    assert (result["team"], result["ban_order"], result["turn_index"], result["phase_index"],
            result["turn_override"]) == (team, order, turn, phase, False)
    assert (result["batch_id"], result["batch_size"], result["remaining_selections"]) == (None, None, 1)
    assert result["order_profile"]["id"] == "bridge"
    assert result["inference_mode"] == "unordered_prebatch_marginal_hero_scores"
    assert result["ban_knowledge"] == "unknown_or_incomplete"
    eligible = 22 - count - (0 if count < 6 else 6)
    assert result["candidate_count"] == eligible
    used = set(sum(ban_state(count).values(), []))
    assert not used & set(heroes(result))


# ------------------------------------------------------------------------ non-strict behavior

def test_non_strict_picks_accept_missing_or_partial_bans_and_report_incomplete_knowledge():
    none = mvp.recommend_picks(team="blue", strict_turn=False)
    assert none["ban_knowledge"] == "unknown_or_incomplete" and none["candidate_count"] == 22
    partial = mvp.recommend_picks(team="blue", strict_turn=False, blue_bans=["Quebec", "Romeo"])
    assert partial["ban_knowledge"] == "unknown_or_incomplete" and partial["candidate_count"] == 20
    complete = mvp.recommend_picks(team="blue", strict_turn=False, **W_BANS)
    assert complete["ban_knowledge"] == "completed_phases_known"
    # At R4 the completed phase needs five bans per side, so three each is still incomplete.
    r4 = {**pick_state(6), "blue_bans": ["Quebec", "Sierra", "Uniform"],
          "red_bans": ["Romeo", "Tango", "Victor"]}
    assert mvp.recommend_picks(team="red", strict_turn=False, **r4)["ban_knowledge"] == \
        "unknown_or_incomplete"
    assert mvp.recommend_picks(team="red", **pick_state(6))["ban_knowledge"] == "completed_phases_known"


def test_non_strict_picks_still_reject_future_phase_bans_and_non_canonical_picks():
    four_bans = {"blue_bans": ["Quebec", "Romeo", "Sierra", "Tango"]}
    assert rejected(mvp.recommend_picks, strict_turn=False, **four_bans) == \
        "Future-phase bans cannot enter the current pick state"
    assert rejected(mvp.recommend_picks, strict_turn=False, red_picks=["Golf"]) == \
        "Picks do not match a current canonical draft prefix"
    assert rejected(mvp.recommend_picks, strict_turn=False, blue_picks=["Golf", "Hotel"]) == \
        "Picks do not match a current canonical draft prefix"


@pytest.mark.parametrize("kwargs,message", [
    ({"team": "blue"}, "Pick phase requires 6 completed bans"),
    ({"team": "red"}, "Pick phase requires 6 completed bans"),  # bans are checked before the turn
    ({"team": "red", **W_BANS}, "It is currently blue's pick turn, not red's."),
    ({"team": "blue", **{k: v for k, v in pick_state(6).items() if k.endswith("picks")},
      "blue_bans": ["Quebec", "Sierra", "Uniform"], "red_bans": ["Romeo", "Tango", "Victor"]},
     "Pick phase requires 10 completed bans"),
    ({"team": "blue", "blue_picks": ["Golf", "Hotel"], **W_BANS},
     "Picks do not match a current canonical draft prefix"),
    ({"team": "blue", **W_BANS, "blue_bans": W_BANS["blue_bans"] + ["Papa"]},
     "Future-phase bans cannot enter the current pick state"),
])
def test_strict_pick_rejections_use_exact_messages_in_current_check_order(kwargs, message):
    assert rejected(mvp.recommend_picks, **kwargs) == message


@pytest.mark.parametrize("kwargs,message", [
    ({"team": "red", **ban_state(0)}, "It is currently blue's ban turn, not red's."),
    ({"team": "blue", **ban_state(1)}, "It is currently red's ban turn, not blue's."),
    ({"team": "blue", "blue_bans": ["Quebec", "Romeo"]}, "Bans do not match a canonical current draft prefix"),
    ({"team": "blue", "blue_picks": ["Golf"]}, "Bans require the matching first or second draft phase"),
    ({"team": "red", **{**ban_state(6), "red_picks": ["Hotel"]}},
     "Bans require the matching first or second draft phase"),
    ({"team": "blue", **{**ban_state(6), "blue_picks": [], "red_picks": []}},
     "Bans require the matching first or second draft phase"),
])
def test_strict_ban_rejections_use_exact_messages(kwargs, message):
    assert rejected(mvp.recommend_bans, **kwargs) == message


def test_non_strict_bans_ignore_prefix_phase_and_turn_checks_and_derive_metadata_from_totals():
    other_side = mvp.recommend_bans(team="red", strict_turn=False, top_k=3)
    assert (other_side["team"], other_side["ban_order"], other_side["turn_index"],
            other_side["turn_override"], other_side["phase_index"]) == ("red", 1, 1, True, 1)
    skewed = mvp.recommend_bans(team="blue", strict_turn=False, blue_bans=["Quebec", "Sierra"])
    assert (skewed["ban_order"], skewed["turn_index"], skewed["turn_override"]) == (3, 3, False)
    with_picks = mvp.recommend_bans(team="blue", strict_turn=False, blue_picks=["Golf"], top_k=20)
    assert "Golf" not in heroes(with_picks) and with_picks["candidate_count"] == 21
    # Phase follows the total ban count, not the picks, so six bans select phase two data.
    six = mvp.recommend_bans(team="blue", strict_turn=False, blue_bans=["Quebec", "Sierra", "Uniform"],
                             red_bans=["Romeo", "Tango", "Victor"], top_k=1)
    assert six["phase_index"] == 2 and heroes(six) == ["Delta"] and six["turn_override"] is True


def test_non_strict_bans_still_reject_terminal_and_invalid_lists():
    assert rejected(mvp.recommend_bans, team="blue", strict_turn=False, **ban_state(10)) == \
        "No remaining ban turns in the current draft state"
    assert rejected(mvp.recommend_bans, team="blue", strict_turn=False, blue_picks=["Golf", "Golf"]) == \
        "A hero cannot occur twice or be both selected and banned"


# ---------------------------------------------------------- lists, availability, terminal states

@pytest.mark.parametrize("field", ["blue_picks", "red_picks", "blue_bans", "red_bans"])
def test_a_sixth_entry_in_any_list_is_rejected_before_other_checks(either, field):
    message = rejected(either, team="blue", strict_turn=False, **{field: list(POOL[:6])})
    assert message == "Each team has at most five picks and five bans"
    # The size check precedes membership checks even when a hero is unknown.
    assert rejected(either, team="blue", **{field: ["Zulu", *POOL[:5]]}) == message


@pytest.mark.parametrize("field", ["blue_picks", "red_picks", "blue_bans", "red_bans"])
def test_five_entries_pass_the_list_check_and_are_judged_by_later_rules(either, field):
    try:
        either(team="blue", strict_turn=False, **{field: list(POOL[:5])})
    except ValueError as caught:  # e.g. a non-canonical pick prefix, not the size rule
        assert str(caught) != "Each team has at most five picks and five bans"


@pytest.mark.parametrize("state", [
    {"blue_picks": ["Golf", "Golf"]},
    {"blue_picks": ["Golf"], "red_picks": ["Golf"]},
    {"blue_picks": ["Golf"], "blue_bans": ["Golf"]},
    {"blue_bans": ["Golf"], "red_bans": ["Golf"]},
    {"red_picks": ["Golf"], "blue_bans": ["Golf"]},
])
def test_duplicate_or_overlapping_heroes_are_rejected_for_both_actions(either, state):
    assert rejected(either, team="blue", strict_turn=False, **state) == \
        "A hero cannot occur twice or be both selected and banned"


@pytest.mark.parametrize("hero", ["Zulu", "alpha", "Alpha ", " Alpha", "", 7, None])
def test_unknown_inexact_or_non_string_hero_names_are_rejected(either, hero):
    assert rejected(either, team="blue", strict_turn=False, blue_picks=[hero]) == "Unknown simulator hero"


@pytest.mark.parametrize("team", [None, "", "Blue", "green", 1])
def test_team_must_be_exactly_blue_or_red(either, team):
    assert rejected(either, team=team) == "Team must be 'blue' or 'red'"


def test_none_lists_equal_empty_lists_and_caller_lists_are_never_mutated():
    nones = mvp.recommend_picks(team="blue", strict_turn=False, blue_picks=None, red_picks=None,
                                blue_bans=None, red_bans=None)
    assert nones == mvp.recommend_picks(team="blue", strict_turn=False, blue_picks=[], red_picks=[],
                                        blue_bans=[], red_bans=[])
    state = pick_state(5)
    snapshot = deepcopy(state)
    first = mvp.recommend_picks(team="red", **state)
    assert state == snapshot and first == mvp.recommend_picks(team="red", **state)
    first["recommendations"].clear()
    first["limitations"]["tampered"] = True
    assert mvp.load_snapshot()["limitations"] == {"synthetic": "fixture only; says nothing about real data"}


def test_terminal_states_reject_both_actions_before_prefix_checks():
    full_picks = {"blue_picks": [PICKS[i] for i in (0, 3, 4, 7, 8)],
                  "red_picks": [PICKS[i] for i in (1, 2, 5, 6, 9)]}
    assert rejected(mvp.recommend_picks, team="blue", **full_picks) == \
        "No remaining pick turns in the current draft state"
    assert rejected(mvp.recommend_picks, team="blue", strict_turn=False, **pick_state(10)) == \
        "No remaining pick turns in the current draft state"
    assert rejected(mvp.recommend_bans, team="blue", **ban_state(10)) == \
        "No remaining ban turns in the current draft state"
    # A full pick set never makes the next ban terminal, and vice versa.
    assert mvp.recommend_bans(team="blue", strict_turn=False, **full_picks)["ban_order"] == 1


def test_disabled_heroes_leave_the_pool_without_being_double_counted(monkeypatch):
    monkeypatch.setenv("ML2_DISABLED_HEROES", "Echo, Foxtrot")
    mvp.hero_pool.cache_clear()
    plain = mvp.recommend_picks(team="blue", **pick_state(0), top_k=20)
    assert {"Echo", "Foxtrot"}.isdisjoint(heroes(plain)) and plain["candidate_count"] == 14
    # Submitting a disabled hero as an existing pick is accepted and does not shrink it twice.
    picked = mvp.recommend_picks(team="red", blue_picks=["Echo"], **W_BANS, top_k=20)
    assert picked["candidate_count"] == 14 and "Echo" not in heroes(picked)


def test_pool_override_file_defines_candidates_and_extra_names_are_accepted(monkeypatch, tmp_path):
    path = tmp_path / "pool.json"
    path.write_text(json.dumps(["Alpha", "Bravo", "Charlie", "Whiskey"]), encoding="utf-8")
    monkeypatch.setenv("ML2_SIMULATOR_HERO_POOL", str(path))
    mvp.hero_pool.cache_clear()
    result = mvp.recommend_picks(team="blue", strict_turn=False, top_k=10)
    assert heroes(result) == ["Alpha", "Bravo", "Charlie", "Whiskey"] and result["candidate_count"] == 4
    assert result["recommendations"][-1]["evidence_source"] == "catalog_fallback"
    # Current behavior: a name is accepted if it is in the snapshot list OR the active pool.
    accepted = mvp.recommend_picks(team="red", strict_turn=False, blue_picks=["Whiskey"], red_bans=["Delta"])
    assert set(heroes(accepted)) == {"Alpha", "Bravo", "Charlie"}


@pytest.mark.parametrize("top_k", [0, 21, -1, True, 3.0, "3", None])
def test_top_k_must_be_an_int_from_one_to_twenty(either, top_k):
    assert rejected(either, team="blue", strict_turn=False, top_k=top_k) == "top_k must be between 1 and 20"


@pytest.mark.parametrize("rerank", [0, -1, True, 2.0, "2"])
def test_rerank_pool_size_must_be_a_positive_int_when_given(either, rerank):
    assert rejected(either, team="blue", strict_turn=False, rerank_pool_size=rerank) == \
        "rerank_pool_size must be positive"


def test_top_k_and_rerank_pool_size_boundaries_on_a_small_candidate_set():
    state = pick_state(9)  # three candidates left: Bravo, Foxtrot, Papa
    everything = mvp.recommend_picks(team="red", **state, top_k=20)
    assert heroes(everything) == ["Bravo", "Foxtrot", "Papa"] and everything["candidate_count"] == 3
    assert everything["rerank_pool_size"] == 3
    assert len(mvp.recommend_picks(team="red", **state, top_k=1)["recommendations"]) == 1
    assert mvp.recommend_picks(team="red", **state, rerank_pool_size=2)["rerank_pool_size"] == 2
    assert mvp.recommend_picks(team="red", **state, rerank_pool_size=99)["rerank_pool_size"] == 3
    # rerank_pool_size is advisory: it never changes which rows are returned.
    assert mvp.recommend_picks(team="red", **state, rerank_pool_size=1, top_k=20)["recommendations"] == \
        everything["recommendations"]


# ------------------------------------------------------------------------ response contract

COMMON_KEYS = {
    "candidate_count", "rerank_pool_size", "recommendations", "reasoning", "base_model_source",
    "base_model_name", "order_profile", "batch_id", "batch_size", "remaining_selections",
    "trained_second_pick_model", "inference_mode", "ban_knowledge", "historical_eligibility",
    "simulator_pool_policy", "fallback_count", "fit_status", "limitations", "rerank_policy",
    "source_provenance"}
PICK_KEYS = COMMON_KEYS | {"team", "pick_order", "phase_index", "turn_index", "global_pick_index",
                           "turn_override", "training_context"}
BAN_KEYS = COMMON_KEYS | {"team", "ban_order", "turn_index", "phase_index", "turn_override",
                          "ban_evidence"}
LEGACY_COMPONENTS = {
    "prior_score", "order_adjustment", "context_peak", "context_support", "secure_power_signal",
    "flexibility_signal", "hero_power", "adjusted_win_rate", "pick_rate", "hero_flexibility",
    "ally_pick_synergy_signal", "ally_pick_synergy_max", "counter_vs_enemy_picks_signal",
    "counter_vs_enemy_picks_max", "ally_role_completion_signal", "ally_role_completion_max",
    "ally_role_overlap_max", "phase_fit_share", "current_slot_share", "ban_rate",
    "enemy_pick_synergy_max", "counter_vs_our_picks_max", "enemy_role_completion_max"}


def _assert_common_types(result):
    for key in ("candidate_count", "rerank_pool_size", "remaining_selections", "fallback_count"):
        assert type(result[key]) is int
    for key in ("turn_override", "trained_second_pick_model"):
        assert type(result[key]) is bool
    for key in ("reasoning", "base_model_source", "base_model_name", "inference_mode", "ban_knowledge",
                "historical_eligibility", "simulator_pool_policy", "fit_status", "rerank_policy"):
        assert type(result[key]) is str
    assert set(result["order_profile"]) == {"id", "title", "summary"}
    assert set(result["source_provenance"]) == {"artifact_sha256", "source_snapshot_sha256", "counts"}
    for key in ("artifact_sha256", "source_snapshot_sha256"):
        digest = result["source_provenance"][key]
        assert len(digest) == 64 and set(digest) <= set("0123456789abcdef")
    assert result["source_provenance"]["counts"] == mvp.load_snapshot()["counts"]
    for row in result["recommendations"]:
        assert set(row) == {"hero", "rank", "score", "score_components", "reasons", "evidence_source"}
        assert type(row["hero"]) is str and type(row["rank"]) is int and type(row["score"]) is float
        assert type(row["reasons"]) is list and len(row["reasons"]) == 1
        assert LEGACY_COMPONENTS <= set(row["score_components"])
        assert all(type(v) is float for v in row["score_components"].values())


def test_pick_response_keys_types_and_fixed_strings():
    result = mvp.recommend_picks(team="blue", **pick_state(0), top_k=7)
    assert set(result) == PICK_KEYS
    _assert_common_types(result)
    for key in ("pick_order", "phase_index", "turn_index", "global_pick_index"):
        assert type(result[key]) is int
    assert result["base_model_source"] == "finalized_development_contextual_statistics"
    assert result["base_model_name"] == "synthetic-contextual-test-v0"
    assert result["fit_status"] == "synthetic-fixture"
    assert (result["historical_eligibility"], result["trained_second_pick_model"]) == ("unknown", False)
    assert result["simulator_pool_policy"] == "configured_current_pool_minus_known_exclusions"
    assert result["rerank_policy"] == "fixed contextual scores; no second-stage reranker"
    assert result["training_context"]["target"] == "confirmed-ordered-pick"
    assert result["training_context"]["uses_confirmed_pick_order"] is True
    row = result["recommendations"]
    assert row[0]["reasons"] == ["Contextual finalized development frequency"]
    assert row[-1]["reasons"] == ["Deterministic simulator-pool fallback; no observed support"]
    assert set(row[0]["score_components"]) == LEGACY_COMPONENTS | {"global", "batch", "side", "ally", "enemy"}
    assert set(row[-1]["score_components"]) == LEGACY_COMPONENTS  # fallback rows carry only zeros
    assert all(v == 0.0 for k, v in row[-1]["score_components"].items())
    assert row[0]["score_components"]["phase_fit_share"] == 0.0 and row[0]["score_components"]["ban_rate"] == 0.0


def test_ban_response_keys_types_and_fixed_strings():
    result = mvp.recommend_bans(team="blue", **ban_state(0), top_k=6)
    assert set(result) == BAN_KEYS
    _assert_common_types(result)
    assert "training_context" not in result and type(result["ban_evidence"]) is str
    for key in ("ban_order", "turn_index", "phase_index"):
        assert type(result[key]) is int
    assert result["base_model_source"] == "source_backed_completed_phase_ban_counts"
    assert set(result["recommendations"][0]["score_components"]) == LEGACY_COMPONENTS
    assert set(result["recommendations"][-1]["score_components"]) == LEGACY_COMPONENTS


def test_repeated_calls_are_deterministic_for_both_actions():
    assert mvp.recommend_picks(team="blue", **pick_state(0)) == mvp.recommend_picks(team="blue", **pick_state(0))
    assert mvp.recommend_bans(team="blue", **ban_state(0)) == mvp.recommend_bans(team="blue", **ban_state(0))


def test_synthetic_snapshot_is_what_the_scorer_reads_and_the_real_artifact_is_untouched():
    assert mvp.load_snapshot()["version"] == "synthetic-contextual-test-v0"
    assert not mvp.ARTIFACT.exists()


# ------------------------------------------------------------------------------- API seam

def _pick_body(**overrides):
    return {"team": "blue", **pick_state(0), **overrides}


def test_recommend_routes_return_exactly_the_scorer_payload_with_defaults():
    picks = CLIENT.post("/draft/recommend-picks", json=_pick_body())
    assert picks.status_code == 200
    assert picks.json() == json.loads(json.dumps(mvp.recommend_picks(team="blue", **pick_state(0))))
    assert [r["hero"] for r in picks.json()["recommendations"]] == ["Alpha", "Bravo", "Echo"]  # top_k=3
    bans = CLIENT.post("/draft/recommend-bans", json={"team": "blue", **ban_state(0), "top_k": 5})
    assert bans.status_code == 200
    assert bans.json() == json.loads(json.dumps(mvp.recommend_bans(team="blue", **ban_state(0), top_k=5)))
    assert set(bans.json()) == BAN_KEYS


PICK_ROUTES = ["/draft/recommend-picks", "/draft/advise-picks"]
BAN_ROUTES = ["/draft/recommend-bans", "/draft/advise-bans"]
PICK_REJECTIONS = [
    ({"team": "red", **pick_state(0)}, "It is currently blue's pick turn, not red's."),
    ({"team": "blue", **W_BANS, "blue_picks": list(POOL[:6])}, "Each team has at most five picks and five bans"),
    ({"team": "blue", **W_BANS, "blue_picks": ["Golf"], "red_picks": ["Golf"]},
     "A hero cannot occur twice or be both selected and banned"),
    ({"team": "blue", **W_BANS, "blue_picks": ["Zulu"]}, "Unknown simulator hero"),
    ({"team": "blue", "strict_turn": False, **pick_state(10)}, "No remaining pick turns in the current draft state"),
    ({"team": "blue"}, "Pick phase requires 6 completed bans"),
]
BAN_REJECTIONS = [
    ({"team": "red", **ban_state(0)}, "It is currently blue's ban turn, not red's."),
    ({"team": "blue", "blue_bans": list(POOL[:6])}, "Each team has at most five picks and five bans"),
    ({"team": "blue", "blue_bans": ["Golf", "Golf"]}, "A hero cannot occur twice or be both selected and banned"),
    ({"team": "blue", "blue_bans": ["Zulu"], "strict_turn": False}, "Unknown simulator hero"),
    ({"team": "blue", **ban_state(10)}, "No remaining ban turns in the current draft state"),
    ({"team": "blue", "blue_picks": ["Golf"]}, "Bans require the matching first or second draft phase"),
]


@pytest.mark.parametrize("route", PICK_ROUTES)
@pytest.mark.parametrize("body,message", PICK_REJECTIONS)
def test_pick_routes_map_scorer_rejections_to_422_with_the_scorer_message(route, body, message):
    response = CLIENT.post(route, json=body)
    assert (response.status_code, response.json()) == (422, {"detail": message})


@pytest.mark.parametrize("route", BAN_ROUTES)
@pytest.mark.parametrize("body,message", BAN_REJECTIONS)
def test_ban_routes_map_scorer_rejections_to_422_with_the_scorer_message(route, body, message):
    response = CLIENT.post(route, json=body)
    assert (response.status_code, response.json()) == (422, {"detail": message})
