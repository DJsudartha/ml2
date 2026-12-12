import numpy as np
import pytest

from backend.services.data.hero_portrait_matcher import match_team_portraits
from backend.services.data.portrait_recognition import TeamPortraitEvidence


class SyntheticRecognitionEngine:
    """A deterministic external-engine stand-in exercising the public contract."""

    engine_id = "synthetic-v1"

    def score_team(self, samples_by_slot, references_by_hero):
        # Its native transform is deliberately unlike the visual matcher.
        assert samples_by_slot["blue_pick1"][0].shape == (97, 41, 3)
        return TeamPortraitEvidence(
            scores={"blue_pick1": {"A": .94, "B": .12},
                    "blue_pick2": {"A": .11, "B": .95}},
            rejected_slots={},
        )


def test_external_engine_receives_raw_portraits_and_reuses_roster_assignment():
    raw = np.random.default_rng(12).integers(0, 255, (97, 41, 3), dtype=np.uint8)
    before = raw.copy()
    result = match_team_portraits(
        {"blue_pick1": [raw], "blue_pick2": [raw]}, {"A": [raw], "B": [raw]},
        engine=SyntheticRecognitionEngine(),
    )
    assert result["accepted"]
    assert result["slots"]["blue_pick1"]["hero"] == "A"
    assert result["slots"]["blue_pick2"]["hero"] == "B"
    assert result["recognition_engine"] == "synthetic-v1"
    assert np.array_equal(raw, before)


def test_native_content_rejection_vetoes_an_otherwise_accepted_team_assignment():
    class RejectingEngine(SyntheticRecognitionEngine):
        def score_team(self, samples_by_slot, references_by_hero):
            result = super().score_team(samples_by_slot, references_by_hero)
            return TeamPortraitEvidence(result.scores, {"blue_pick2": "native_nonhero"})

    raw = np.random.default_rng(12).integers(0, 255, (97, 41, 3), dtype=np.uint8)
    result = match_team_portraits(
        {"blue_pick1": [raw], "blue_pick2": [raw]}, {"A": [raw], "B": [raw]},
        engine=RejectingEngine(),
    )
    assert result["accepted"] is False
    assert result["slots"]["blue_pick2"]["hero"] is None
    assert result["slots"]["blue_pick2"]["reason"] == "native_nonhero"
    assert result["slots"]["blue_pick1"]["hero"] == "A"


def test_no_usable_samples_do_not_export_zero_score_roster_tie_as_candidate():
    class AllOodEngine(SyntheticRecognitionEngine):
        def score_team(self, samples_by_slot, references_by_hero):
            scores = {
                slot: {"A": 0.0, "B": 0.0}
                for slot in samples_by_slot
            }
            excluded = {
                slot: [{"sample_index": 0, "reason": "hero_vision_empty_or_unknown_class"}]
                for slot in samples_by_slot
            }
            return TeamPortraitEvidence(scores, {}, excluded)

    raw = np.random.default_rng(28).integers(0, 255, (97, 41, 3), dtype=np.uint8)
    result = match_team_portraits(
        {"blue_pick1": [raw], "blue_pick2": [raw]},
        {"A": [raw], "B": [raw]},
        engine=AllOodEngine(),
    )

    for row in result["slots"].values():
        assert row["hero"] is None
        assert row["assigned_candidate"] is None
        assert row["top_candidates"] == []
        assert row["reason"] == "no_usable_portrait_samples"
        assert row["individual_observation"]["candidate"] is None


def test_partial_team_retains_individual_observation_when_unknown_slots_tie_assignment():
    class PartialTeamEngine:
        engine_id = "partial-team"

        def score_team(self, samples_by_slot, references_by_hero):
            return TeamPortraitEvidence(
                {"blue_pick1": {"A": .99, "B": .40, "C": .30},
                 "blue_pick2": {"A": 0.0, "B": 0.0, "C": 0.0},
                 "blue_pick3": {"A": 0.0, "B": 0.0, "C": 0.0}},
                {"blue_pick2": "native_nonhero", "blue_pick3": "native_nonhero"},
            )

    raw = np.random.default_rng(24).integers(0, 255, (80, 40, 3), dtype=np.uint8)
    result = match_team_portraits(
        {f"blue_pick{i}": [raw] for i in range(1, 4)},
        {hero: [raw] for hero in ("A", "B", "C")}, engine=PartialTeamEngine(),
    )

    assert result["accepted"] is False
    assert result["team_margin"] == 0.0
    slot = result["slots"]["blue_pick1"]
    assert slot["hero"] is None
    assert slot["reason"] == "ambiguous_team_assignment"
    observation = slot["individual_observation"]
    assert observation["hero"] == "A"
    assert observation["accepted"] is True
    assert observation["confidence"] == .99
    assert observation["margin"] == .59
    assert observation["team_assignment_validated"] is False
    assert observation["commitment_validated"] is False
    assert result["slots"]["blue_pick2"]["individual_observation"]["hero"] is None


def test_two_unusable_slots_keep_five_hero_team_assignment_at_zero_margin():
    class ThreeObservedSlotsEngine:
        engine_id = "three-observed-two-unusable"

        def score_team(self, samples_by_slot, references_by_hero):
            heroes = list(references_by_hero)
            observed = {"blue_pick1": heroes[0], "blue_pick2": heroes[1],
                        "blue_pick3": heroes[2]}
            scores = {
                slot: {hero: (0.0 if slot not in observed else
                              (.99 if hero == observed[slot] else .10))
                       for hero in heroes}
                for slot in samples_by_slot
            }
            excluded = {
                slot: [{"sample_index": 0, "reason": "ood_no_usable_portrait"}]
                for slot in ("blue_pick4", "blue_pick5")
            }
            return TeamPortraitEvidence(scores, {}, excluded)

    raw = np.random.default_rng(29).integers(0, 255, (80, 40, 3), dtype=np.uint8)
    result = match_team_portraits(
        {f"blue_pick{index}": [raw] for index in range(1, 6)},
        {f"Hero{index}": [raw] for index in range(1, 6)},
        engine=ThreeObservedSlotsEngine(),
    )

    assert result["accepted"] is False
    assert result["team_margin"] == 0.0
    assert result["reason"] == "no_usable_portrait_samples"
    for index in range(1, 4):
        observation = result["slots"][f"blue_pick{index}"]["individual_observation"]
        assert observation["accepted"] is True
        assert observation["hero"] == f"Hero{index}"
        assert result["slots"][f"blue_pick{index}"]["reason"] == "ambiguous_team_assignment"
    for index in (4, 5):
        row = result["slots"][f"blue_pick{index}"]
        assert row["reason"] == "no_usable_portrait_samples"
        assert row["individual_observation"]["hero"] is None


def test_native_vetoed_duplicate_cannot_erase_independent_usable_identity():
    class VetoedDuplicateEngine:
        engine_id = "vetoed-duplicate"

        def score_team(self, samples_by_slot, references_by_hero):
            return TeamPortraitEvidence(
                {"blue_pick1": {"A": .99, "B": .10},
                 "blue_pick2": {"A": .98, "B": .11}},
                {"blue_pick2": "native_nonhero"},
            )

    raw = np.random.default_rng(25).integers(0, 255, (80, 40, 3), dtype=np.uint8)
    result = match_team_portraits(
        {"blue_pick1": [raw], "blue_pick2": [raw]},
        {"A": [raw], "B": [raw]}, engine=VetoedDuplicateEngine(),
    )

    assert result["slots"]["blue_pick1"]["individual_observation"]["hero"] == "A"
    assert result["slots"]["blue_pick2"]["individual_observation"]["hero"] is None
    assert result["slots"]["blue_pick2"]["individual_observation"]["reason"] == "native_nonhero"
    assert result["accepted"] is False


@pytest.mark.parametrize(("first_scores", "second_scores", "reason"), [
    ({"A": .95, "B": .95}, {"A": .95, "B": .95}, "ambiguous_slot_identity"),
    ({"A": .99, "B": .10}, {"A": .98, "B": .11}, "conflicting_slot_identity"),
])
def test_individual_observations_reject_ties_and_conflicting_identities(
    first_scores, second_scores, reason
):
    class ConflictingEngine:
        engine_id = "conflicting-observations"

        def score_team(self, samples_by_slot, references_by_hero):
            return TeamPortraitEvidence(
                {"blue_pick1": first_scores, "blue_pick2": second_scores}, {}
            )

    raw = np.random.default_rng(26).integers(0, 255, (80, 40, 3), dtype=np.uint8)
    result = match_team_portraits(
        {"blue_pick1": [raw], "blue_pick2": [raw]},
        {"A": [raw], "B": [raw]}, engine=ConflictingEngine(),
    )

    assert result["accepted"] is False
    for row in result["slots"].values():
        observation = row["individual_observation"]
        assert observation["hero"] is None
        assert observation["accepted"] is False
        assert observation["reason"] == reason
        assert observation["team_assignment_validated"] is False
        assert observation["commitment_validated"] is False
        if reason == "conflicting_slot_identity":
            assert observation["candidate"] == "A"
            assert observation["conflicting_slots"] == ["blue_pick1", "blue_pick2"]


def test_single_obscured_slot_keeps_existing_strong_team_rows_and_individual_evidence():
    class ObscuredSlotEngine:
        engine_id = "one-obscured-slot"

        def score_team(self, samples_by_slot, references_by_hero):
            return TeamPortraitEvidence(
                {"blue_pick1": {"A": .99, "B": .10, "C": .10},
                 "blue_pick2": {"A": .10, "B": .98, "C": .10},
                 "blue_pick3": {"A": 0.0, "B": 0.0, "C": 0.0}},
                {"blue_pick3": "native_nonhero"},
            )

    raw = np.random.default_rng(27).integers(0, 255, (80, 40, 3), dtype=np.uint8)
    result = match_team_portraits(
        {f"blue_pick{i}": [raw] for i in range(1, 4)},
        {hero: [raw] for hero in ("A", "B", "C")}, engine=ObscuredSlotEngine(),
    )

    assert result["accepted"] is False
    assert result["reason"] == "recognition_engine_rejected_content"
    for slot, hero in (("blue_pick1", "A"), ("blue_pick2", "B")):
        assert result["slots"][slot]["hero"] == hero
        assert result["slots"][slot]["individual_observation"]["hero"] == hero
    assert result["slots"]["blue_pick3"]["individual_observation"]["hero"] is None


@pytest.mark.parametrize("scores", [
    {"blue_pick1": {"A": float("nan")}},
    {"blue_pick1": {"A": 1.1}},
    {"blue_pick1": {"A": -.1}},
    {"blue_pick1": {"A": .9, "unrostered": .99}},
    {"another_slot": {"A": .9}},
])
def test_invalid_engine_evidence_cannot_reach_assignment(scores):
    class InvalidEngine:
        engine_id = "invalid"

        def score_team(self, samples_by_slot, references_by_hero):
            return TeamPortraitEvidence(scores, {})

    raw = np.random.default_rng(12).integers(0, 255, (80, 40, 3), dtype=np.uint8)
    with pytest.raises(ValueError, match="engine evidence"):
        match_team_portraits({"blue_pick1": [raw]}, {"A": [raw]}, engine=InvalidEngine())


def test_temporary_verified_nonhero_replacement_does_not_remove_earlier_portrait():
    raw = np.random.default_rng(12).integers(0, 255, (97, 41, 3), dtype=np.uint8)
    replacement = np.random.default_rng(13).integers(0, 255, raw.shape, dtype=np.uint8)
    result = match_team_portraits(
        {"blue_pick1": [raw, replacement], "blue_pick2": [raw]},
        {"A": [raw], "B": [raw]}, engine=SyntheticRecognitionEngine(),
        verified_nonhero_references={"player_photo": [replacement]},
    )
    assert result["accepted"]
    assert result["slots"]["blue_pick1"]["observations"] == 1
    assert result["slots"]["blue_pick1"]["excluded_observations"] == [
        {"sample_index": 1, "reason": "exact_verified_nonhero_reference",
         "content_category": "player_photo"}
    ]


def test_all_unusable_samples_force_unknown_even_if_engine_proposes_identity():
    class OverconfidentEngine:
        engine_id = "overconfident"

        def score_team(self, samples_by_slot, references_by_hero):
            return TeamPortraitEvidence({"blue_pick1": {"A": 1.0}}, {})

    raw = np.full((80, 40, 3), 255, dtype=np.uint8)
    result = match_team_portraits({"blue_pick1": [raw]}, {"A": [raw]}, engine=OverconfidentEngine())
    assert result["accepted"] is False
    assert result["slots"]["blue_pick1"]["hero"] is None
    assert result["slots"]["blue_pick1"]["reason"] == "no_usable_portrait_samples"
    assert result["slots"]["blue_pick1"]["observations"] == 0


def test_engine_preprocessing_cannot_accidentally_overwrite_retained_raw_pixels():
    class InplaceEngine:
        engine_id = "inplace"

        def score_team(self, samples_by_slot, references_by_hero):
            samples_by_slot["blue_pick1"][0][:] = 0

    raw = np.random.default_rng(12).integers(0, 255, (80, 40, 3), dtype=np.uint8)
    before = raw.copy()
    with pytest.raises(ValueError, match="read-only"):
        match_team_portraits({"blue_pick1": [raw]}, {"A": [raw]}, engine=InplaceEngine())
    assert np.array_equal(raw, before)


def test_native_rejected_samples_are_excluded_from_observation_count_and_timing():
    class OneNativeRejection:
        engine_id = "native-ood-test"

        def score_team(self, samples_by_slot, references_by_hero):
            assert len(samples_by_slot["blue_pick1"]) == 2
            return TeamPortraitEvidence(
                {"blue_pick1": {"A": .96}},
                {},
                {"blue_pick1": [{"sample_index": 1, "reason": "native_ood_rejection"}]},
            )

    first = np.random.default_rng(21).integers(0, 255, (80, 40, 3), dtype=np.uint8)
    rejected = np.random.default_rng(22).integers(0, 255, (80, 40, 3), dtype=np.uint8)
    result = match_team_portraits(
        {"blue_pick1": [first, rejected]}, {"A": [first]}, engine=OneNativeRejection()
    )

    slot = result["slots"]["blue_pick1"]
    assert result["accepted"]
    assert slot["hero"] == "A"
    assert slot["observations"] == 1
    assert slot["excluded_observations"] == [
        {"sample_index": 1, "reason": "native_ood_rejection", "content_category": "recognition_engine_rejected"}
    ]


def test_invalid_native_sample_exclusion_is_rejected_before_assignment():
    class InvalidExclusion:
        engine_id = "invalid-exclusion"

        def score_team(self, samples_by_slot, references_by_hero):
            return TeamPortraitEvidence(
                {"blue_pick1": {"A": .96}},
                {},
                {"blue_pick1": [{"sample_index": 3, "reason": "native_ood_rejection"}]},
            )

    raw = np.random.default_rng(23).integers(0, 255, (80, 40, 3), dtype=np.uint8)
    with pytest.raises(ValueError, match="engine evidence"):
        match_team_portraits({"blue_pick1": [raw]}, {"A": [raw]}, engine=InvalidExclusion())
