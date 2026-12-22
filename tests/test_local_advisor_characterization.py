"""Characterization of the two local advisors' public entry points (WP-H, #143).

``build_ban_advice`` and ``build_pick_advice`` share a lot of code and differ on purpose; this file
pins both so shared pieces can be extracted without changing either. Everything runs on synthetic
recommendations. The optional ``sentence-transformers`` backend is never imported or downloaded:
each test that needs it substitutes a stub class on the advisor module (the seam the code exposes),
and an autouse guard makes any unplanned model construction fail instead of fetching a model.

Expected advice text is worked out by hand from the reason tables; the retrieved-principle ids and
scores are the TF-IDF output of the current code on the fixed synthetic queries below (a
characterization, not an independent oracle).

Known and kept: the ban advisor turns a retrieval failure into ``error=...`` plus fallback text;
the pick advisor lets the same failure propagate.
"""
from __future__ import annotations

import math
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from backend.services.llm import ban_advisor, pick_advisor
from backend.services.llm.draft_principles import DRAFT_PRINCIPLES
from backend.services.llm.pick_principles import PICK_DRAFT_PRINCIPLES

BAN_KEYS = ("prior_score context_peak context_support current_slot_share phase_fit_share ban_rate hero_power "
            "enemy_pick_synergy_max counter_vs_our_picks_max enemy_role_completion_max").split()
PICK_KEYS = ("prior_score order_adjustment context_peak context_support secure_power_signal flexibility_signal "
             "hero_power adjusted_win_rate pick_rate hero_flexibility ally_pick_synergy_signal "
             "ally_pick_synergy_max counter_vs_enemy_picks_signal counter_vs_enemy_picks_max "
             "ally_role_completion_signal ally_role_completion_max ally_role_overlap_max").split()
LISTS = {"blue_picks": ["B1", "B2"], "red_picks": ["R1"], "blue_bans": None, "red_bans": ["X1", "X2", "X3"]}


def _item(hero: str, rank: int, keys: list[str], reasons: list[str], **components: float) -> dict[str, Any]:
    return {"hero": hero, "rank": rank, "score": 1.0 / rank,
            "score_components": {**dict.fromkeys(keys, 0.0), **components}, "reasons": reasons}


BAN_RECOMMENDATION = {"team": "blue", "ban_order": 2, "phase_index": 1, "recommendations": [
    _item("Syn Alpha", 1, BAN_KEYS, ["strong fit for this exact ban slot", "high global ban contest rate"],
          phase_fit_share=0.5, current_slot_share=0.25, ban_rate=0.125),
    _item("Syn Bravo", 2, BAN_KEYS, [], hero_power=0.9, enemy_pick_synergy_max=0.5, ban_rate=0.2999),
    _item("Syn Charlie", 3, BAN_KEYS, ["something unmapped"], counter_vs_our_picks_max=0.30),
    _item("Syn Delta", 4, BAN_KEYS, ["high overall hero power"]),
]}
PICK_RECOMMENDATION = {
    "team": "red", "pick_order": 3, "phase_index": 1, "global_pick_index": 2,
    "order_profile": {"id": "syn-profile", "summary": "synthetic summary"}, "recommendations": [
        _item("Syn Alpha", 1, PICK_KEYS, ["safe early priority for this pick window", "high overall hero power"],
              order_adjustment=0.25, secure_power_signal=0.9, flexibility_signal=0.4, hero_power=0.5),
        _item("Syn Bravo", 2, PICK_KEYS, [], ally_role_completion_signal=0.5, ally_pick_synergy_signal=0.30,
              counter_vs_enemy_picks_signal=0.2999),
        _item("Syn Charlie", 3, PICK_KEYS, ["something unmapped"], flexibility_signal=0.31),
        _item("Syn Delta", 4, PICK_KEYS, ["keeps our draft flexible"]),
    ]}

BAN_QUERY = (
    "team_to_act=blue\nban_order=2\nphase_index=1\nblue_picks=B1, B2\nred_picks=R1\nblue_bans=none\n"
    "red_bans=X1, X2, X3\n"
    "hero=Syn Alpha rank=1 reasons=strong fit for this exact ban slot | high global ban contest rate "
    "phase_fit=0.5000 slot_fit=0.2500 ban_rate=0.1250 hero_power=0.0000 enemy_synergy=0.0000 "
    "counter_threat=0.0000 enemy_role_completion=0.0000\n"
    "hero=Syn Bravo rank=2 reasons= phase_fit=0.0000 slot_fit=0.0000 ban_rate=0.2999 hero_power=0.9000 "
    "enemy_synergy=0.5000 counter_threat=0.0000 enemy_role_completion=0.0000\n"
    "hero=Syn Charlie rank=3 reasons=something unmapped phase_fit=0.0000 slot_fit=0.0000 ban_rate=0.0000 "
    "hero_power=0.0000 enemy_synergy=0.0000 counter_threat=0.3000 enemy_role_completion=0.0000"
)
PICK_QUERY = (
    "team_to_act=red\npick_order=3\nphase_index=1\nglobal_pick_index=2\norder_profile=syn-profile\n"
    "order_profile_summary=synthetic summary\nblue_picks=B1, B2\nred_picks=R1\nblue_bans=none\n"
    "red_bans=X1, X2, X3\n"
    "hero=Syn Alpha rank=1 reasons=safe early priority for this pick window | high overall hero power "
    "order_adjustment=0.2500 secure_power_signal=0.9000 flexibility_signal=0.4000 hero_power=0.5000 "
    "adjusted_win_rate=0.0000 pick_rate=0.0000 hero_flexibility=0.0000 ally_synergy_signal=0.0000 "
    "ally_synergy=0.0000 enemy_counter_signal=0.0000 enemy_counter_pressure=0.0000 ally_role_signal=0.0000 "
    "ally_role_completion=0.0000 ally_role_overlap=0.0000\n"
    "hero=Syn Bravo rank=2 reasons= order_adjustment=0.0000 secure_power_signal=0.0000 "
    "flexibility_signal=0.0000 hero_power=0.0000 adjusted_win_rate=0.0000 pick_rate=0.0000 "
    "hero_flexibility=0.0000 ally_synergy_signal=0.3000 ally_synergy=0.0000 enemy_counter_signal=0.2999 "
    "enemy_counter_pressure=0.0000 ally_role_signal=0.5000 ally_role_completion=0.0000 "
    "ally_role_overlap=0.0000\n"
    "hero=Syn Charlie rank=3 reasons=something unmapped order_adjustment=0.0000 secure_power_signal=0.0000 "
    "flexibility_signal=0.3100 hero_power=0.0000 adjusted_win_rate=0.0000 pick_rate=0.0000 "
    "hero_flexibility=0.0000 ally_synergy_signal=0.0000 ally_synergy=0.0000 enemy_counter_signal=0.0000 "
    "enemy_counter_pressure=0.0000 ally_role_signal=0.0000 ally_role_completion=0.0000 "
    "ally_role_overlap=0.0000"
)

ADVISORS = {
    "ban": SimpleNamespace(
        name="ban", module=ban_advisor, build=ban_advisor.build_ban_advice, recommendation=BAN_RECOMMENDATION,
        principles=DRAFT_PRINCIPLES, query=BAN_QUERY, catches=True, keys=BAN_KEYS,
        signal="ban_rate", label="high ban rate",
        empty="No legal bans are available in the current draft state.",
        advice=("Ban Syn Alpha now.\nWhy: strong slot fit; high ban rate.\nFocus: Slot-Specific Timing.\n"
                "Next: Syn Bravo (high power; enemy synergy risk); Syn Charlie (something unmapped; "
                "threatens our picks)."),
        ids=["slot_specific_timing", "deny_enemy_synergy", "early_meta_pressure"],
        ids5=["slot_specific_timing", "deny_enemy_synergy", "early_meta_pressure", "deny_counter_threat",
              "pattern_continuation"],
        scores=[0.24781742457962738, 0.15895218538364703, 0.1417944244339744],
        missing_key="phase_fit_share"),
    "pick": SimpleNamespace(
        name="pick", module=pick_advisor, build=pick_advisor.build_pick_advice, recommendation=PICK_RECOMMENDATION,
        principles=PICK_DRAFT_PRINCIPLES, query=PICK_QUERY, catches=False, keys=PICK_KEYS,
        signal="counter_vs_enemy_picks_signal", label="good into enemy reveals",
        empty="No legal picks are available in the current draft state.",
        advice=("Pick Syn Alpha now.\nWhy: safe early priority; high power.\nFocus: Fit Over Raw Power.\n"
                "Next: Syn Bravo (fills a role gap; strong ally synergy); Syn Charlie (something unmapped; "
                "keeps draft flexible)."),
        ids=["fit_over_raw_power", "build_ally_synergy", "secure_power"],
        ids5=["fit_over_raw_power", "build_ally_synergy", "secure_power", "complete_missing_roles",
              "pressure_enemy_reveals"],
        scores=[0.16669100782581336, 0.11850022285077706, 0.10523995626632529],
        missing_key="order_adjustment"),
}


@pytest.fixture(params=sorted(ADVISORS))
def advisor(request):
    return ADVISORS[request.param]


class _NoModelDownloads:
    def __init__(self, *args: Any, **kwargs: Any):
        raise AssertionError("a test constructed SentenceTransformer without installing its own stub")


@pytest.fixture(autouse=True)
def _isolated_backend(monkeypatch: pytest.MonkeyPatch):
    for name in ("LOCAL_DRAFT_ADVISOR_BACKEND", "LOCAL_DRAFT_ADVISOR_EMBEDDINGS_MODEL",
                 "LOCAL_DRAFT_ADVISOR_TOP_PRINCIPLES"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    for module in (ban_advisor, pick_advisor):
        monkeypatch.setattr(module, "SentenceTransformer", _NoModelDownloads)
        module._semantic_backend.cache_clear()
    yield
    for module in (ban_advisor, pick_advisor):
        module._semantic_backend.cache_clear()


def _stub(advisor, *, ranking_weights=None, fail_construct=None, fail_encode=None):
    """A stand-in for SentenceTransformer. Documents embed as unit vectors, the query as ``ranking_weights``."""
    count = len(advisor.principles)
    record = SimpleNamespace(constructed=[], encoded=[])
    weights = np.array(ranking_weights if ranking_weights is not None else range(count, 0, -1), dtype=float)

    class Stub:
        def __init__(self, name: str):
            record.constructed.append(name)
            if fail_construct:
                raise fail_construct

        def encode(self, sentences: list[str], convert_to_tensor: bool = False):
            record.encoded.append((list(sentences), convert_to_tensor))
            if fail_encode and len(sentences) == 1:
                raise fail_encode
            return np.eye(count) if len(sentences) == count else weights.reshape(1, -1)

    return Stub, record


def _install(monkeypatch, advisor, stub):
    monkeypatch.setattr(advisor.module, "SentenceTransformer", stub)
    advisor.module._semantic_backend.cache_clear()


def _advice(advisor, recommendation=None, **lists):
    return advisor.build(recommendation=advisor.recommendation if recommendation is None else recommendation, **{**LISTS, **lists})


# --------------------------------------------------------------------- default TF-IDF output

def test_default_backend_advice_text_and_metadata(advisor):
    result = _advice(advisor)

    assert list(result) == ["uses_llm", "provider", "model", "advice", "retrieved_principles", "error"]
    assert (result["uses_llm"], result["provider"], result["model"], result["error"]) == (
        False, "local-semantic", "tfidf-cosine-v1", None)
    assert result["advice"] == advisor.advice


def test_default_backend_retrieval_order_and_scores(advisor):
    principles = _advice(advisor)["retrieved_principles"]
    source = {item["id"]: item for item in advisor.principles}

    assert [p["id"] for p in principles] == advisor.ids
    assert [p["score"] for p in principles] == pytest.approx(advisor.scores, rel=1e-6)
    assert [p["score"] for p in principles] == sorted((p["score"] for p in principles), reverse=True)
    for principle in principles:
        assert list(principle) == ["id", "title", "text", "score"]
        assert {k: principle[k] for k in ("title", "text")} == {k: source[principle["id"]][k] for k in ("title", "text")}
        assert type(principle["score"]) is float


def test_advice_opens_with_the_best_hero_and_lists_only_two_backups(advisor):
    lines = _advice(advisor)["advice"].split("\n")

    assert [line.split(" ")[0] for line in lines] == [advisor.name.title(), "Why:", "Focus:", "Next:"]
    assert "Syn Delta" not in "\n".join(lines)


@pytest.mark.parametrize(("value", "shown"), [(0.30, True), (0.2999, False)])
def test_supplemental_labels_use_an_inclusive_point_three_threshold(advisor, value, shown):
    one = {**advisor.recommendation,
           "recommendations": [_item("Syn Only", 1, advisor.keys, [], **{advisor.signal: value})]}

    why = _advice(advisor, one)["advice"].split("\n")[1]

    assert why == (f"Why: {advisor.label}." if shown else "Why: best overall score.")


def test_supplemental_labels_are_ordered_by_strength_and_deduplicated_against_reasons(advisor):
    advice = _advice(advisor)["advice"]
    if advisor.name == "ban":  # Syn Bravo: hero_power 0.9 outranks enemy_pick_synergy_max 0.5
        assert "Syn Bravo (high power; enemy synergy risk)" in advice
        assert advice.split("\n")[1] == "Why: strong slot fit; high ban rate."  # reasons first, then labels
    else:  # Syn Alpha: reason "high overall hero power" and label "high power" collapse to one entry
        assert advice.split("\n")[1] == "Why: safe early priority; high power."
        assert "Syn Bravo (fills a role gap; strong ally synergy)" in advice


def test_a_recommendation_without_reasons_or_signals_reads_best_overall_score(advisor):
    bare = {**advisor.recommendation, "recommendations": [_item("Syn Only", 1, advisor.keys, [])]}

    advice = _advice(advisor, bare)["advice"].split("\n")

    assert advice[0] == f"{advisor.name.title()} Syn Only now."
    assert advice[1] == "Why: best overall score."
    assert len(advice) == 3  # no backups, so no "Next:" line


@pytest.mark.parametrize("recommendation", [{"recommendations": []}, {}])
def test_empty_recommendation_returns_the_fixed_empty_result(advisor, recommendation):
    assert _advice(advisor, recommendation) == {
        "uses_llm": False, "provider": "local-semantic", "model": None, "advice": advisor.empty,
        "retrieved_principles": [], "error": None}


def test_omitted_lists_are_treated_as_empty(advisor):
    omitted = advisor.build(recommendation=advisor.recommendation)
    explicit = advisor.build(recommendation=advisor.recommendation, blue_picks=[], red_picks=[],
                             blue_bans=[], red_bans=[])

    assert omitted == explicit


# --------------------------------------------------------------------- query text, via the encoder seam

def test_the_retrieval_query_is_built_from_the_state_and_the_top_three_recommendations(monkeypatch, advisor):
    stub, record = _stub(advisor)
    _install(monkeypatch, advisor, stub)
    monkeypatch.setenv("LOCAL_DRAFT_ADVISOR_BACKEND", "sentence-transformers")

    _advice(advisor)

    documents, query = record.encoded
    assert documents == ([f"{p['title']}. {p['text']}" for p in advisor.principles], False)
    assert query == ([advisor.query], False)


def test_none_lists_read_as_none_in_the_query_and_forwarded_lists_are_joined(monkeypatch, advisor):
    stub, record = _stub(advisor)
    _install(monkeypatch, advisor, stub)
    monkeypatch.setenv("LOCAL_DRAFT_ADVISOR_BACKEND", "sentence-transformers")

    advisor.build(recommendation=advisor.recommendation)
    query = record.encoded[1][0][0]

    assert "blue_picks=none\nred_picks=none\nblue_bans=none\nred_bans=none\n" in query


# --------------------------------------------------------------------- backend selection

@pytest.mark.parametrize("preference", ["sentence-transformers", "auto", " AUTO ", "Sentence-Transformers"])
def test_semantic_preferences_use_the_stub_model_and_its_ranking(monkeypatch, advisor, preference):
    weights = [1, 5, 2, 8, 3, 7, 4, 6]
    stub, record = _stub(advisor, ranking_weights=weights)
    _install(monkeypatch, advisor, stub)
    monkeypatch.setenv("LOCAL_DRAFT_ADVISOR_BACKEND", preference)

    result = _advice(advisor)

    assert record.constructed == ["all-MiniLM-L6-v2"]
    assert result["model"] == "sentence-transformers" and result["error"] is None
    expected_order = [3, 5, 7, 1, 4, 6, 2, 0][:3]
    assert [p["id"] for p in result["retrieved_principles"]] == [advisor.principles[i]["id"] for i in expected_order]
    norm = math.sqrt(sum(w * w for w in weights))
    assert [p["score"] for p in result["retrieved_principles"]] == pytest.approx([weights[i] / norm for i in expected_order])
    assert result["advice"].split("\n")[2] == f"Focus: {advisor.principles[3]['title']}."


@pytest.mark.parametrize("preference", ["tfidf", "", "bogus"])
def test_other_preferences_never_construct_the_semantic_model(monkeypatch, advisor, preference):
    stub, record = _stub(advisor)
    _install(monkeypatch, advisor, stub)
    monkeypatch.setenv("LOCAL_DRAFT_ADVISOR_BACKEND", preference)

    assert _advice(advisor)["model"] == "tfidf-cosine-v1"
    assert record.constructed == []


def test_the_embeddings_model_name_can_be_overridden_and_blank_means_default(monkeypatch, advisor):
    for value, expected in (("custom/model-name", "custom/model-name"), ("  ", "all-MiniLM-L6-v2")):
        stub, record = _stub(advisor)
        _install(monkeypatch, advisor, stub)
        monkeypatch.setenv("LOCAL_DRAFT_ADVISOR_BACKEND", "auto")
        monkeypatch.setenv("LOCAL_DRAFT_ADVISOR_EMBEDDINGS_MODEL", value)

        _advice(advisor)

        assert record.constructed == [expected]


@pytest.mark.parametrize("preference", ["auto", "sentence-transformers"])
def test_an_unavailable_optional_backend_falls_back_to_tfidf_silently(monkeypatch, advisor, preference):
    monkeypatch.setattr(advisor.module, "SentenceTransformer", None)
    advisor.module._semantic_backend.cache_clear()
    monkeypatch.setenv("LOCAL_DRAFT_ADVISOR_BACKEND", preference)

    result = _advice(advisor)

    assert (result["model"], result["error"]) == ("tfidf-cosine-v1", None)
    assert result["advice"] == advisor.advice


def test_auto_falls_back_to_tfidf_when_the_semantic_model_fails_to_load(monkeypatch, advisor):
    stub, record = _stub(advisor, fail_construct=OSError("synthetic load failure"))
    _install(monkeypatch, advisor, stub)
    monkeypatch.setenv("LOCAL_DRAFT_ADVISOR_BACKEND", "auto")

    result = _advice(advisor)

    assert record.constructed == ["all-MiniLM-L6-v2"]
    assert (result["model"], result["error"], result["advice"]) == ("tfidf-cosine-v1", None, advisor.advice)


def test_the_selected_backend_is_built_once_and_reused(monkeypatch, advisor):
    stub, record = _stub(advisor)
    _install(monkeypatch, advisor, stub)
    monkeypatch.setenv("LOCAL_DRAFT_ADVISOR_BACKEND", "auto")

    _advice(advisor)
    _advice(advisor)

    assert len(record.constructed) == 1
    assert len(record.encoded) == 3  # documents once, then one query per call


@pytest.mark.parametrize(("raw", "expected"), [("1", 1), ("2", 2), ("5", 5), ("0", 1), ("9", 5), ("-4", 1),
                                               (" 4 ", 4), ("abc", 3), ("", 3), ("2.5", 3)])
def test_top_principles_override_is_clamped_to_one_through_five(monkeypatch, advisor, raw, expected):
    monkeypatch.setenv("LOCAL_DRAFT_ADVISOR_TOP_PRINCIPLES", raw)

    principles = _advice(advisor)["retrieved_principles"]

    assert [p["id"] for p in principles] == advisor.ids5[:expected]


# --------------------------------------------------------------------- the ban/pick difference

def test_a_failing_explicit_semantic_backend_is_an_error_result_for_bans_and_an_exception_for_picks(
        monkeypatch, advisor):
    failure = RuntimeError("synthetic backend failure")
    stub, _ = _stub(advisor, fail_construct=failure)
    _install(monkeypatch, advisor, stub)
    monkeypatch.setenv("LOCAL_DRAFT_ADVISOR_BACKEND", "sentence-transformers")

    if advisor.catches:
        result = _advice(advisor)
        assert result == {
            "uses_llm": False, "provider": "local-semantic", "model": None,
            "advice": "Ban Syn Alpha now.\nWhy: strong slot fit; high ban rate.\nNext: Syn Bravo "
                      "(high power; enemy synergy risk); Syn Charlie (something unmapped; threatens our picks).",
            "retrieved_principles": [], "error": "synthetic backend failure"}
    else:
        with pytest.raises(RuntimeError, match="synthetic backend failure"):
            _advice(advisor)


def test_a_failing_query_encoding_follows_the_same_difference(monkeypatch, advisor):
    stub, _ = _stub(advisor, fail_encode=ValueError("synthetic encode failure"))
    _install(monkeypatch, advisor, stub)
    monkeypatch.setenv("LOCAL_DRAFT_ADVISOR_BACKEND", "auto")

    if advisor.catches:
        result = _advice(advisor)
        assert (result["model"], result["error"], result["retrieved_principles"]) == (
            None, "synthetic encode failure", [])
        assert result["advice"].split("\n")[0] == "Ban Syn Alpha now."
        assert "Focus:" not in result["advice"]
    else:
        with pytest.raises(ValueError, match="synthetic encode failure"):
            _advice(advisor)


def test_a_malformed_recommendation_follows_the_same_difference(advisor):
    broken = {**advisor.recommendation, "recommendations": [
        {"hero": "Syn Broken", "rank": 1, "score": 1.0, "score_components": {}, "reasons": []}]}

    if advisor.catches:
        result = _advice(advisor, broken)
        assert result["error"] == repr(advisor.missing_key)
        assert result["advice"] == "Ban Syn Broken now.\nWhy: best overall score."
        assert result["retrieved_principles"] == [] and result["model"] is None
    else:
        with pytest.raises(KeyError, match=advisor.missing_key):
            _advice(advisor, broken)


# --------------------------------------------------------------------- module-level names callers can patch

def test_the_module_level_helpers_remain_the_seams_the_advisor_reads(monkeypatch, advisor):
    monkeypatch.setattr(advisor.module, "_local_top_principles", lambda: 1)
    monkeypatch.setattr(advisor.module, "_local_backend_preference", lambda: "tfidf")
    monkeypatch.setattr(advisor.module, "_local_embeddings_model", lambda: "unused")

    assert [p["id"] for p in _advice(advisor)["retrieved_principles"]] == advisor.ids[:1]


def test_the_module_level_constants_and_types_remain_importable(advisor):
    module = advisor.module

    assert (module.DEFAULT_LOCAL_BACKEND, module.DEFAULT_LOCAL_EMBEDDINGS_MODEL, module.DEFAULT_TOP_PRINCIPLES) == (
        "tfidf", "all-MiniLM-L6-v2", 3)
    assert {module.RetrievedPrinciple, module.EmbeddingEncoder, module.QueryVectorizer, module.ROOT_DIR}
    assert callable(module._principle_documents) and callable(module._compact_reason_summary)


# --------------------------------------------------------------------- per-module defaults and sklearn seams
# Each advisor read ITS OWN DEFAULT_* constants, TfidfVectorizer and cosine_similarity at call time, so
# patching them on one module changed that advisor only. Pinned on the original source and kept.

def _other(advisor):
    return ADVISORS["pick" if advisor.name == "ban" else "ban"]


def test_a_patched_default_top_principles_applies_to_that_advisor_only(monkeypatch, advisor):
    monkeypatch.setattr(advisor.module, "DEFAULT_TOP_PRINCIPLES", 2)

    assert [p["id"] for p in _advice(advisor)["retrieved_principles"]] == advisor.ids[:2]
    assert len(_advice(_other(advisor))["retrieved_principles"]) == 3
    monkeypatch.setenv("LOCAL_DRAFT_ADVISOR_TOP_PRINCIPLES", "not a number")
    assert len(_advice(advisor)["retrieved_principles"]) == 2  # the invalid-value fallback is the patched default
    monkeypatch.setenv("LOCAL_DRAFT_ADVISOR_TOP_PRINCIPLES", "4")
    assert len(_advice(advisor)["retrieved_principles"]) == 4  # an explicit value still wins


def test_a_patched_default_backend_applies_to_that_advisor_only(monkeypatch, advisor):
    stub, record = _stub(advisor)
    other_stub, other_record = _stub(_other(advisor))
    _install(monkeypatch, advisor, stub)
    _install(monkeypatch, _other(advisor), other_stub)
    monkeypatch.setattr(advisor.module, "DEFAULT_LOCAL_BACKEND", "auto")

    assert _advice(advisor)["model"] == "sentence-transformers"
    assert _advice(_other(advisor))["model"] == "tfidf-cosine-v1"
    assert (len(record.constructed), other_record.constructed) == (1, [])


def test_a_patched_default_embeddings_model_applies_to_that_advisor_only(monkeypatch, advisor):
    stub, record = _stub(advisor)
    other_stub, other_record = _stub(_other(advisor))
    _install(monkeypatch, advisor, stub)
    _install(monkeypatch, _other(advisor), other_stub)
    monkeypatch.setenv("LOCAL_DRAFT_ADVISOR_BACKEND", "auto")
    monkeypatch.setenv("LOCAL_DRAFT_ADVISOR_EMBEDDINGS_MODEL", "   ")  # blank falls back to the default
    monkeypatch.setattr(advisor.module, "DEFAULT_LOCAL_EMBEDDINGS_MODEL", "patched/model")

    _advice(advisor)
    _advice(_other(advisor))

    assert record.constructed == ["patched/model"]
    assert other_record.constructed == ["all-MiniLM-L6-v2"]


def test_patching_the_modules_tfidf_vectorizer_changes_the_fitted_backend(monkeypatch, advisor):
    built: list[dict[str, Any]] = []
    real = advisor.module.TfidfVectorizer

    class Recording(real):
        def __init__(self, **kwargs: Any):
            built.append(kwargs)
            super().__init__(**kwargs)

    monkeypatch.setattr(advisor.module, "TfidfVectorizer", Recording)
    advisor.module._semantic_backend.cache_clear()

    result = _advice(advisor)
    _advice(_other(advisor))

    assert built == [{"ngram_range": (1, 2), "stop_words": "english"}]  # this advisor only, once
    assert [p["id"] for p in result["retrieved_principles"]] == advisor.ids


@pytest.mark.parametrize("semantic", [False, True])
def test_patching_the_modules_cosine_similarity_changes_the_ranking(monkeypatch, advisor, semantic):
    if semantic:
        stub, _ = _stub(advisor)
        _install(monkeypatch, advisor, stub)
        monkeypatch.setenv("LOCAL_DRAFT_ADVISOR_BACKEND", "auto")
    seen: list[tuple[Any, Any]] = []
    count = len(advisor.principles)

    def descending(query_vector: Any, document_matrix: Any):
        seen.append((query_vector, document_matrix))
        return np.arange(count, 0, -1, dtype=float).reshape(1, -1)

    monkeypatch.setattr(advisor.module, "cosine_similarity", descending)

    principles = _advice(advisor)["retrieved_principles"]

    assert len(seen) == 1
    assert [p["id"] for p in principles] == [item["id"] for item in advisor.principles[:3]]
    assert [p["score"] for p in principles] == [float(count), float(count - 1), float(count - 2)]
    assert [p["id"] for p in _advice(_other(advisor))["retrieved_principles"]] == _other(advisor).ids  # untouched
