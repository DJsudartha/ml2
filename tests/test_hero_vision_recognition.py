from types import SimpleNamespace

import numpy as np
import pytest

from backend.services.data.hero_vision_recognition import (
    HeroVisionEngine,
    hero_vision_preprocessed_preview,
)


class SyntheticOnnxSession:
    """External model boundary with red/blue hero and green empty classes."""

    def __init__(self):
        self.inputs = []

    def get_inputs(self):
        return [SimpleNamespace(name="images")]

    def get_outputs(self):
        return [SimpleNamespace(name="embedding"), SimpleNamespace(name="logits")]

    def run(self, _, inputs):
        tensor = inputs["images"]
        self.inputs.append(tensor.copy())
        color = int(np.argmax(tensor[0, :, 112, 112]))
        vector = np.zeros((1, 768), dtype=np.float32)
        vector[0, 0 if color == 0 else 1] = 1
        logits = np.zeros((1, 136), dtype=np.float32)
        logits[0, {0: 0, 2: 1, 1: 2}[color]] = 10
        return [vector, logits]


def portrait(bgr):
    return np.full((80, 40, 3), bgr, dtype=np.uint8)


def engine(session):
    labels = ["RedHero", "BlueHero", "EMPTY_OR_UNKNOWN"] + [
        f"unused-{index}" for index in range(133)
    ]
    database = np.eye(2, 768, dtype=np.float32)
    return HeroVisionEngine(session, labels, database)


def test_scores_source_portraits_against_only_rostered_references_without_mutation():
    session = SyntheticOnnxSession()
    recognizer = engine(session)
    red, blue = portrait((0, 0, 255)), portrait((255, 0, 0))
    before = red.copy()

    evidence = recognizer.score_team(
        {"blue_pick1": [red], "blue_pick2": [blue]},
        {"RedHero": [red], "BlueHero": [blue]},
    )

    assert evidence.scores == {
        "blue_pick1": {"RedHero": 1.0, "BlueHero": 0.0},
        "blue_pick2": {"RedHero": 0.0, "BlueHero": 1.0},
    }
    assert evidence.rejected_slots == {}
    assert np.array_equal(red, before)
    # A 2:1 portrait remains 2:1 inside the square model input.
    image = session.inputs[0][0].transpose(1, 2, 0)
    np.testing.assert_allclose(image[112, 0], [-1.878157, -1.703081, -1.246710], atol=1e-5)
    np.testing.assert_allclose(image[112, 112], [2.248908, -2.035714, -1.804444], atol=1e-5)


def test_identical_model_inputs_reuse_outputs_but_changed_portrait_is_inferred():
    session = SyntheticOnnxSession()
    recognizer = engine(session)
    reference, query = portrait((0, 0, 255)), portrait((0, 0, 220))
    first = recognizer.score_team({"slot": [query]}, {"RedHero": [reference]})
    assert len(session.inputs) == 2

    repeated = recognizer.score_team({"slot": [query.copy()]}, {"RedHero": [reference.copy()]})
    assert repeated == first
    assert len(session.inputs) == 2

    changed = recognizer.score_team({"slot": [portrait((0, 0, 180))]}, {"RedHero": [reference]})
    assert changed == first
    assert len(session.inputs) == 3


def test_native_empty_rejection_does_not_erase_earlier_valid_portrait():
    recognizer = engine(SyntheticOnnxSession())
    red, empty = portrait((0, 0, 255)), portrait((0, 255, 0))
    evidence = recognizer.score_team({"slot": [red, empty]}, {"RedHero": [red]})
    assert evidence.scores == {"slot": {"RedHero": 1.0}}
    assert evidence.rejected_slots == {}
    assert evidence.excluded_samples == {"slot": [
        {"sample_index": 1, "reason": "hero_vision_empty_or_unknown_class"},
    ]}


def test_native_empty_observations_cannot_establish_hero_identity():
    recognizer = engine(SyntheticOnnxSession())
    evidence = recognizer.score_team(
        {"slot": [portrait((0, 255, 0))]}, {"RedHero": [portrait((0, 0, 255))]},
    )
    assert evidence.scores == {"slot": {"RedHero": 0.0}}
    assert evidence.rejected_slots == {"slot": "hero_vision_empty_or_unknown_class"}


def test_malformed_model_outputs_fail_before_assignment():
    class MalformedSession(SyntheticOnnxSession):
        def run(self, _, inputs):
            return [np.full((1, 768), np.nan), np.zeros((1, 136))]

    recognizer = engine(MalformedSession())
    with pytest.raises(ValueError, match="invalid embedding/logit"):
        recognizer.score_team({"slot": [portrait((0, 0, 255))]}, {"RedHero": []})


def test_debug_preview_reconstructs_padded_model_pixels_without_changing_raw_crop():
    raw = portrait((0, 0, 255))
    before = raw.copy()
    preview = hero_vision_preprocessed_preview(raw)
    assert preview.shape == (224, 224, 3)
    assert preview.dtype == np.uint8
    assert preview[112, 0].tolist() == [32, 19, 14]
    assert preview[112, 112].tolist() == [0, 0, 255]
    assert np.array_equal(raw, before)


def test_runtime_counters_accumulate_without_charging_cached_outputs_as_inference():
    recognizer = engine(SyntheticOnnxSession())
    reference, query = portrait((0, 0, 255)), portrait((0, 0, 220))
    recognizer.score_team({"slot": [query]}, {"RedHero": [reference]})
    first = dict(recognizer.stats)
    assert first["preprocessing_ms"] > 0
    assert first["inference_ms"] > 0
    assert first["score_team_ms"] >= first["inference_ms"] + first["preprocessing_ms"]

    recognizer.score_team({"slot": [query]}, {"RedHero": [reference]})
    assert recognizer.stats["preprocessing_ms"] > first["preprocessing_ms"]
    assert recognizer.stats["score_team_ms"] > first["score_team_ms"]
    assert recognizer.stats["inference_ms"] == first["inference_ms"]


def test_artifact_signature_is_stable_across_instances_and_cache_settings():
    first = engine(SyntheticOnnxSession())
    second = engine(SyntheticOnnxSession())
    second.query_cache_size = 0
    assert first.artifact_signature == second.artifact_signature
    assert len(first.artifact_signature) == 64
    assert int(first.artifact_signature, 16) >= 0
