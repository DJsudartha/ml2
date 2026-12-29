import cv2
import numpy as np
import pytest

from backend.services.data.complete_draft import CompletionTracker
from backend.services.data.hero_portrait_matcher import preprocess_portrait


@pytest.mark.parametrize("identity_mode", ["visual_reference", "broadcast_names"])
def test_capture_cli_rejects_unsupported_preprocessing_before_processing(tmp_path, identity_mode):
    import json
    from pathlib import Path
    import subprocess
    import sys

    manifest = tmp_path / "manifest.json"
    profiles = tmp_path / "profiles.json"
    output = tmp_path / "output"
    manifest.write_text(json.dumps({"games": [{"game_id": "synthetic", "layout_id": "test",
                                              "status": "matched", "vod_url": "unused"}]}))
    profiles.write_text(json.dumps({"test": {"identity_mode": identity_mode}}))
    result = subprocess.run(
        [sys.executable, str(Path(__file__).resolve().parents[1] /
                             "backend/scripts/capture_complete_drafts.py"),
         "--manifest", str(manifest), "--profiles", str(profiles),
         "--output-dir", str(output), "--identity-preprocessing", "aspect_preserving_v1"],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 2
    assert "aspect_preserving_v1 requires visual_reference with team_unique" in result.stderr
    assert not output.exists()


def test_identity_crops_preserve_source_pixels_and_snapshot_geometry():
    frame = np.full((720, 1280, 3), 80, np.uint8)
    slots = {
        f"{team}_pick{i + 1}": [0.05 + (i + offset) * 0.08, 0.2, 0.06, 0.2]
        for team, offset in (("blue", 0), ("red", 6))
        for i in range(5)
    }
    tracker = CompletionTracker({"coordinate_space": "normalized", "slots": slots}, frame)
    frame[160:270, 80:125] = (10, 20, 240)

    observation = tracker.identity_crops(frame, timestamp_sec=1.5)
    crop = observation["crops"]["blue_pick1"]
    assert crop.shape == (144, 76, 3)
    assert tuple(crop[20, 20]) == (10, 20, 240)
    assert observation["source_bounds"]["blue_pick1"] == (64, 144, 76, 144)
    assert observation["timestamp_sec"] == 1.5
    tracker.bounds["blue_pick1"] = (400, 200, 20, 20)
    frame[:] = 0
    assert observation["source_bounds"]["blue_pick1"] == (64, 144, 76, 144)
    assert tuple(crop[20, 20]) == (10, 20, 240)


def test_matcher_preprocessing_preserves_portrait_aspect_and_raw_pixels():
    portrait = np.full((100, 50, 3), 40, np.uint8)
    cv2.circle(portrait, (25, 50), 10, (0, 0, 255), -1)
    before = portrait.copy()
    prepared = preprocess_portrait(portrait, mode="aspect_preserving_v1")
    ys, xs = np.where(prepared[:, :, 2] > 180)
    assert prepared.shape == (64, 64, 3)
    assert abs((xs.max() - xs.min()) - (ys.max() - ys.min())) <= 1
    assert np.array_equal(portrait, before)


def test_completion_retains_source_identity_crops_with_accepted_frame_geometry():
    baseline = np.full((720, 1280, 3), 220, np.uint8)
    slots = {
        f"{team}_pick{i + 1}": [0.02 + (i + offset) * 0.09, 0.3, 0.07, 0.3]
        for team, offset in (("blue", 0), ("red", 5)) for i in range(5)
    }
    layout = {"coordinate_space": "normalized", "slots": slots,
              "anchors": [{"bounds": [0.1, 0.05, 0.05, 0.05], "hashes": ["0"]}]}
    for raw in slots.values():
        x, y = round(raw[0] * 1280), round(raw[1] * 720)
        baseline[y + 50:y + 150, x + 20:x + 60] = 0
    tracker = CompletionTracker(layout, baseline)
    frame = baseline.copy()
    rng = np.random.default_rng(83)
    for x, y, w, h in tracker.bounds.values():
        frame[y * 2:(y + h) * 2, x * 2:(x + w) * 2] = cv2.resize(
            rng.integers(0, 180, (64, 40, 3), dtype=np.uint8), (w * 2, h * 2))
    tracker.observe(baseline, 0)
    result = None
    for timestamp in (1, 1.1, 1.2, 1.3):
        result = tracker.observe(frame, timestamp)
        if result is not None:
            break
    assert result is not None
    accepted = tracker.completion_identity_observations[0]
    assert accepted["crops"]["blue_pick1"].shape == (216, 90, 3)
    tracker.bounds.clear()
    assert len(accepted["source_bounds"]) == 10
    assert len(accepted["crops"]) == 10


def test_identity_debug_evidence_keeps_lossless_raw_pixels_and_geometry(tmp_path):
    from backend.scripts.capture_complete_drafts import persist_identity_debug_evidence

    raw = np.full((100, 50, 3), (11, 77, 231), np.uint8)
    snapshot = {"crops": {"blue_pick1": raw},
                "source_bounds": {"blue_pick1": (30, 40, 50, 100)},
                "source_shape": (720, 1280, 3), "timestamp_sec": 8.5}
    result = persist_identity_debug_evidence(
        snapshot, tmp_path, preprocessing="aspect_preserving_v1"
    )
    assert np.array_equal(cv2.imread(result["crops"][0]["raw_frame"]), raw)
    prepared = cv2.imread(result["crops"][0]["prepared_frame"])
    assert prepared.shape == (64, 64, 3)
    assert result["crops"][0]["source_bounds"] == [30, 40, 50, 100]
    assert result["timestamp_sec"] == 8.5


def test_verified_temporary_replacement_does_not_extend_identity_observation_time(tmp_path):
    from types import SimpleNamespace
    from backend.scripts.capture_complete_drafts import _identity_observations
    from backend.services.data.hero_portrait_matcher import VisualReferenceEngine

    rng = np.random.default_rng(27)
    game = {f"{team}_picks": [f"Synthetic{team}{i}" for i in range(1, 6)]
            for team in ("blue", "red")}
    first = {}
    for team in ("blue", "red"):
        for i, hero in enumerate(game[f"{team}_picks"], start=1):
            crop = rng.integers(0, 200, (100, 50, 3), dtype=np.uint8)
            destination = tmp_path / hero / "reference.png"
            destination.parent.mkdir()
            assert cv2.imwrite(str(destination), crop)
            first[f"{team}_pick{i}"] = crop
    replacement = rng.integers(0, 200, (100, 50, 3), dtype=np.uint8)
    later = {**first, "blue_pick1": replacement}
    tracker = SimpleNamespace(completion_identity_observations=[
        {"crops": first, "timestamp_sec": 10.0},
        {"crops": later, "timestamp_sec": 20.0},
    ])
    observations, warnings = _identity_observations(
        {"identity_mode": "visual_reference", "identity_assignment": "team_unique"},
        {}, game, tracker, None, {"timestamp_sec": 10.0}, gallery_dir=tmp_path,
        recognition_engine=VisualReferenceEngine(),
        verified_nonhero_references={"statistics_card": [replacement]},
    )
    chosen = next(row for row in observations if row["slot"] == "blue_pick1")
    assert chosen["hero"] == "Syntheticblue1"
    assert chosen["observations"] == 1
    assert chosen["timestamp_sec"] == chosen["last_observed_sec"] == 10.0
    assert chosen["recognition_engine"] == "visual_reference_v1"
    assert not warnings


def test_hero_vision_can_score_confirmed_crops_without_chronology_mapping(tmp_path):
    from backend.scripts.capture_complete_drafts import _identity_observations
    from backend.services.data.portrait_recognition import TeamPortraitEvidence

    game = {f"{team}_picks": [f"{team.title()}{index}" for index in range(1, 6)]
            for team in ("blue", "red")}
    crops = {}
    expected = {}
    rng = np.random.default_rng(231)
    for team in ("blue", "red"):
        for index, hero in enumerate(game[f"{team}_picks"], start=1):
            slot = f"{team}_pick{index}"
            expected[slot] = hero
            crop = rng.integers(0, 255, (72, 48, 3), dtype=np.uint8)
            crops[slot] = crop
            destination = tmp_path / hero / "reference.png"
            destination.parent.mkdir()
            assert cv2.imwrite(str(destination), crop)

    class FakeHeroVision:
        engine_id = "hero_vision_expanded_v1"
        model_revision = "test-revision"
        artifact_signature = "test-signature"
        preprocessing = "hero-vision-aspect-preserving-test"

        def score_team(self, samples_by_slot, references_by_hero):
            return TeamPortraitEvidence(
                scores={
                    slot: {
                        hero: .95 if hero == expected[slot] else .1
                        for hero in references_by_hero
                    }
                    for slot in samples_by_slot
                },
                rejected_slots={},
            )

    layout_state = {
        "accepted": True,
        "slot_mapping_validated": False,
        "identity_slot_geometry_validated": True,
    }
    tracker = type("SavedTracker", (), {"completion_identity_observations": [
        {"crops": crops, "timestamp_sec": 10.0, "layout_state": layout_state},
        {"crops": crops, "timestamp_sec": 10.6, "layout_state": layout_state},
    ]})()
    observations, warnings = _identity_observations(
        {"identity_mode": "visual_reference", "identity_assignment": "team_unique"},
        {}, game, tracker, None, {"timestamp_sec": 10.0}, gallery_dir=tmp_path,
        recognition_engine=FakeHeroVision(),
    )

    assert len(observations) == 10
    assert {item["hero"] for item in observations} == {
        hero for team in ("blue", "red") for hero in game[f"{team}_picks"]
    }
    assert {item["recognition_engine"] for item in observations} == {
        "hero_vision_expanded_v1"
    }
    assert {item["timestamp_sec"] for item in observations} == {10.0}
    assert not warnings


@pytest.mark.parametrize("changed_mapping", [False, True])
def test_layout_transition_preserves_verified_locks_across_profile_mapping_change(changed_mapping):
    from copy import deepcopy

    def configured(top):
        return {"coordinate_space": "normalized", "slots": {
            **{f"blue_pick{i + 1}": [.04 + i * .35 / 5, top, .35 / 5, .25]
               for i in range(5)},
            **{f"red_pick{i + 1}": [.61 + (4 - i) * .35 / 5, top, .35 / 5, .25]
               for i in range(5)},
        }}

    def image(top, filled=False):
        value = np.full((360, 640, 3), 35, np.uint8)
        rng = np.random.default_rng(90)
        for left in (26, 390):
            for i in range(5):
                x, y = left + round(i * 224 / 5), round(top * 360)
                value[y + 2:y + 88, x + 2:x + 43] = (
                    cv2.resize(rng.integers(0, 180, (64, 40, 3), dtype=np.uint8), (41, 86))
                    if filled else 220
                )
                if not filled:
                    value[y + 30:y + 60, x + 10:x + 30] = 0
            cv2.rectangle(value, (left, round(top * 360)),
                          (left + 224, round(top * 360) + 90), (240,) * 3, 2)
            for i in range(1, 5):
                x = left + round(224 * i / 5)
                cv2.line(value, (x, round(top * 360)), (x, round(top * 360) + 90), (240,) * 3, 2)
        return value

    def distinct_observation(frame, timestamp):
        stamped = frame.copy()
        marker = round(timestamp * 100)
        stamped[0, 0] = (marker % 251, marker // 251, 80)
        return stamped

    standard, analysis = configured(.65), configured(.35)
    standard.update(slot_mapping_verified=True,
                    slot_mapping={slot: slot for slot in standard["slots"]})
    if changed_mapping:
        swapped = {slot: slot for slot in analysis["slots"]}
        swapped["blue_pick1"], swapped["blue_pick2"] = "blue_pick2", "blue_pick1"
        analysis.update(slot_mapping_verified=True, slot_mapping=swapped)
    profile = {**standard, "adaptive_panels": {"enabled": True, "stable_frames": 2,
               "registry": {"layouts": {"standard": standard, "analysis": analysis}}}}
    tracker = CompletionTracker(profile, image(.65))
    tracker.observe(distinct_observation(image(.65), 0), 0)
    tracker.observe(distinct_observation(image(.65), .5), .5)
    completions = [tracker.observe(distinct_observation(image(.65, True), timestamp), timestamp)
                   for timestamp in (1, 1.5, 2, 2.5)]
    assert any(value and value[1]["chronology_usable"] is False for value in completions)
    before = deepcopy(tracker.lock_events)
    assert len(before) == 10 and all(item["final_slot_verified"] for item in before)
    tracker.observe(distinct_observation(image(.35), 3), 3)
    assert tracker.observe(distinct_observation(image(.35), 3.5), 3.5) is None
    assert tracker.layout_state["accepted"]
    assert tracker.layout_state["layout_id"] == "analysis"
    assert tracker.layout_state["chronology_usable"] is False
    assert tracker.layout_state["slot_mapping_validated"] is True
    assert tracker.lock_events == before


def test_hero_vision_debug_evidence_uses_engine_preprocessing_preview(tmp_path):
    from backend.scripts.capture_complete_drafts import persist_identity_debug_evidence

    raw = np.full((91, 43, 3), (14, 89, 201), np.uint8)
    before = raw.copy()

    class EnginePreview:
        engine_id = "fake-hero-vision"

        def preprocess_preview(self, image):
            assert image.shape == (91, 43, 3)
            return np.full((224, 224, 3), (7, 111, 223), np.uint8)

    observation = {
        "crops": {"blue_pick1": raw},
        "source_bounds": {"blue_pick1": (3, 5, 43, 91)},
        "source_shape": (720, 1280, 3),
        "timestamp_sec": 12.5,
    }
    result = persist_identity_debug_evidence(
        observation,
        tmp_path,
        preprocessing="hero-vision-pil-rgb-224-imagenet-v1:aspect_preserving_pad",
        recognition_engine=EnginePreview(),
    )

    assert np.array_equal(cv2.imread(result["crops"][0]["raw_frame"]), before)
    prepared = cv2.imread(result["crops"][0]["prepared_frame"])
    assert prepared.shape == (224, 224, 3)
    assert tuple(prepared[0, 0]) == (7, 111, 223)
    assert result["recognition_engine"] == "fake-hero-vision"
    assert np.array_equal(raw, before)


def test_capture_cli_requires_local_hero_vision_bundle_before_processing(tmp_path):
    import json
    from pathlib import Path
    import subprocess
    import sys

    manifest = tmp_path / "manifest.json"
    profiles = tmp_path / "profiles.json"
    output = tmp_path / "output"
    manifest.write_text(json.dumps({"games": [{
        "game_id": "synthetic",
        "layout_id": "test",
        "status": "matched",
        "vod_url": "unused",
    }]}), encoding="utf-8")
    profiles.write_text(json.dumps({"test": {
        "identity_mode": "visual_reference",
        "identity_assignment": "team_unique",
        "identity_engine": "hero_vision",
    }}), encoding="utf-8")
    result = subprocess.run(
        [sys.executable,
         str(Path(__file__).resolve().parents[1] / "backend/scripts/capture_complete_drafts.py"),
         "--manifest", str(manifest), "--profiles", str(profiles),
         "--output-dir", str(output)],
        capture_output=True, text=True, check=False,
    )

    assert result.returncode == 2
    assert "Hero Vision requires --hero-vision-model-dir" in result.stderr
    assert not output.exists()
