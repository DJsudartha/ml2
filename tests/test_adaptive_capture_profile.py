"""Capture consumes saved calibration variants through its public adapter."""

from copy import deepcopy
import json
import subprocess
import sys
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from backend.scripts.calibrate_draft_panels import load_calibration_profiles, save_calibration
from backend.scripts.capture_complete_drafts import capture_layout, capture_tracker, manual_layout_intervals
from backend.services.data.broadcast_hero_names import read_broadcast_hero_names
from backend.services.data.complete_draft import (
    CompletionTracker,
    ReferenceCompletionTracker,
    portrait_similarity,
    similarity,
)
from backend.services.data.vod_layouts import detect_active_video_bounds, slot_bounds_for_frame


def geometry(top=.65):
    return {"coordinate_space": "normalized", "slots": {
        **{f"blue_pick{i + 1}": [.04 + i * .07, top, .07, .25] for i in range(5)},
        **{f"red_pick{i + 1}": [.89 - i * .07, top, .07, .25] for i in range(5)},
    }}


def broadcast(top=390):
    frame = np.full((600, 1000, 3), 35, np.uint8)
    for left in (40, 610):
        cv2.rectangle(frame, (left, top), (left + 350, top + 150), (240,) * 3, 2)
        for index in range(1, 5):
            cv2.line(frame, (left + index * 70, top), (left + index * 70, top + 150), (240,) * 3, 2)
    return frame


def temporal_frame(image, time_sec):
    """Model a changing camera/timecode area outside the ten draft cells."""
    result = image.copy()
    marker = round(time_sec * 1000)
    result[10:20, 10:20] = (marker % 251, (marker // 251) % 251, 80)
    return result


def validate_layout(tracker, image, time_sec):
    return tracker.validate_layout(temporal_frame(image, time_sec), time_sec)


def observe(tracker, image, time_sec):
    return tracker.observe(temporal_frame(image, time_sec), time_sec)


def test_capture_tracks_calibration_variants_when_default_has_no_adaptive_settings(tmp_path):
    profiles = {"pilot": {"version": "standard", "layout": geometry()}}
    before = deepcopy(profiles)
    source = tmp_path / "analysis.png"
    assert cv2.imwrite(str(source), broadcast(210))
    panels = {"blue": [40, 210, 350, 150], "red": [610, 210, 350, 150]}
    output = tmp_path / "profiles.json"
    save_calibration(source, output, profiles, "pilot", panels,
                     {"blue": "horizontal", "red": "horizontal"},
                     {"blue": "forward", "red": "reverse"}, {}, "analysis",
                     structural_grids=panels)
    profile = load_calibration_profiles(output)["pilot"]
    tracker = CompletionTracker(capture_layout(profile), broadcast())

    for time_sec in (0., 1., 2.):
        validate_layout(tracker, broadcast(), time_sec)
    standard = deepcopy(tracker.layout_state)
    for time_sec in (3., 4., 5.):
        validate_layout(tracker, broadcast(210), time_sec)

    assert profiles == before
    assert standard["accepted"] and standard["layout_id"] == "standard"
    assert tracker.layout_state["accepted"] and tracker.layout_state["layout_id"] == "analysis"
    assert tracker.layout_state["transition"] == "switched"
    assert tracker.layout_state["slot_mapping_validated"] is True
    assert tracker.bounds["blue_pick1"] == (26, 134, 45, 96)


def test_capture_layout_applies_confirmed_default_and_profile_slot_mapping():
    physical_slots = {
        **{f"blue_pick{index + 1}": [x, .65, .07, .25]
           for index, x in enumerate((.04, .11, .18, .25, .32))},
        **{f"red_pick{5 - index}": [x, .65, .07, .25]
           for index, x in enumerate((.61, .68, .75, .82, .89))},
    }
    layout = {"coordinate_space": "normalized", "slots": physical_slots}
    profile = {"layout": layout}
    before = deepcopy(profile)
    resolved = capture_layout(profile)
    expected = {slot: slot for slot in physical_slots}

    assert resolved["slot_mapping"] == expected
    assert resolved["slots"] == physical_slots
    assert profile == before
    frame = np.full((600, 1000, 3), 10, np.uint8)
    for index, rect in enumerate(physical_slots.values(), start=1):
        x, y, width, height = [round(value * extent) for value, extent in
                               zip(rect, (1000, 600, 1000, 600))]
        frame[y:y + height, x:x + width] = (index * 15, 30, 200)
    tracker = CompletionTracker(resolved, frame)
    default_crops = tracker.identity_crops(frame)
    assert default_crops["source_bounds"]["blue_pick1"] == (41, 391, 70, 150)
    assert default_crops["source_bounds"]["red_pick1"] == (891, 391, 70, 150)

    override = dict(expected)
    override["blue_pick1"], override["red_pick1"] = (
        override["red_pick1"], override["blue_pick1"]
    )
    overridden = capture_layout({"layout": {**layout, "slot_mapping": override}})
    remapped_crops = CompletionTracker(overridden, frame).identity_crops(frame)

    assert overridden["slot_mapping"] == override
    assert remapped_crops["source_bounds"]["red_pick1"] == (41, 391, 70, 150)
    assert remapped_crops["source_bounds"]["blue_pick1"] == (891, 391, 70, 150)


@pytest.mark.parametrize("invalid_mapping", [
    {"missing": True}, {"duplicate": True}, {"unknown_target": True}, {"null": True},
])
def test_capture_rejects_incomplete_or_non_bijective_profile_slot_mapping(invalid_mapping):
    layout = geometry()
    mapping = {slot: slot for slot in layout["slots"]}
    if "missing" in invalid_mapping:
        mapping.pop("blue_pick1")
    elif "duplicate" in invalid_mapping:
        mapping["blue_pick1"] = "red_pick1"
    elif "unknown_target" in invalid_mapping:
        mapping["blue_pick1"] = "future_pick"
    else:
        mapping = None

    with pytest.raises(ValueError, match="slot_mapping"):
        capture_layout({"layout": {**layout, "slot_mapping": mapping}})


def test_capture_rejects_physical_keys_outside_the_registered_geometry_schema():
    layout = geometry()
    layout["slots"] = {
        f"physical_pick_{index}": rectangle
        for index, rectangle in enumerate(layout["slots"].values(), start=1)
    }

    with pytest.raises(ValueError, match="blue_pick/red_pick"):
        capture_layout({"layout": layout})


def test_broadcast_name_ocr_uses_logical_side_after_profile_override():
    layout = geometry()
    mapping = {slot: slot for slot in layout["slots"]}
    mapping["blue_pick1"], mapping["red_pick1"] = "red_pick1", "blue_pick1"
    resolved = capture_layout({"layout": {**layout, "slot_mapping": mapping}})
    frame = broadcast()
    active = detect_active_video_bounds(frame)
    physical_bounds = slot_bounds_for_frame(
        resolved, frame.shape, active_bounds=active
    )
    blue_slots = {slot: bounds for slot, bounds in physical_bounds.items()
                  if slot.startswith("blue_pick")}
    margin = round(active[2] * .02)
    x0 = min(bounds[0] for bounds in blue_slots.values()) - margin
    x1 = max(bounds[0] + bounds[2] for bounds in blue_slots.values()) + margin
    y0 = min(bounds[1] for bounds in blue_slots.values())
    x, y, width, height = physical_bounds["blue_pick1"]
    px, py = x + width // 2, y + height // 2
    rx, ry = py - y0, x1 - x0 - 1 - (px - x0)
    center = (rx * 4, ry * 4)
    box = np.asarray([[
        [center[0] - 2, center[1] - 2], [center[0] + 2, center[1] - 2],
        [center[0] + 2, center[1] + 2], [center[0] - 2, center[1] + 2],
    ]], dtype=np.float32)

    class OCR:
        calls = 0

        def __call__(self, image):
            self.calls += 1
            if self.calls == 1:
                return SimpleNamespace(boxes=box, txts=["RedHero"], scores=[.99])
            return SimpleNamespace(boxes=[], txts=[], scores=[])

    observations = read_broadcast_hero_names(
        frame, resolved, {"blue_picks": ["BlueHero"], "red_picks": ["RedHero"]}, OCR()
    )

    assert observations == [{
        "slot": "red_pick1", "hero": "RedHero", "confidence": .99,
        "source": "broadcast_name", "timestamp_sec": None, "observed_text": "RedHero",
    }]


def test_capture_marks_only_manually_confirmed_identity_crop_variants():
    base = geometry()
    confirmed = geometry(.35)
    profile = {
        "layout": base,
        "layouts": {"legacy": base, "confirmed_standard": confirmed},
        "identity_crop_geometry_verified": True,
        "identity_crop_geometry_profiles": ["confirmed_standard"],
        "adaptive_panels": {"enabled": True},
    }

    resolved = capture_layout(profile)
    registry = resolved["adaptive_panels"]["registry"]["layouts"]

    assert "identity_crop_geometry_verified" not in resolved
    assert "identity_crop_geometry_verified" not in registry["legacy"]
    assert registry["confirmed_standard"]["identity_crop_geometry_verified"] is True


def test_legacy_capture_profile_retains_fixed_layout_behavior():
    profile = {"layout": geometry()}
    before = deepcopy(profile)

    resolved = capture_layout(profile)
    tracker = CompletionTracker(resolved, broadcast())

    assert resolved["slot_mapping"] == {slot: slot for slot in profile["layout"]["slots"]}
    assert profile == before
    assert validate_layout(tracker, broadcast(210), 1.) is True
    assert tracker.layout_state is None


def synthetic_draft_images():
    """An empty-overlay baseline and a draft whose ten slots hold distinct portraits."""
    layout = {**geometry(), "anchors": [{"bounds": [.1, .1, .1, .1], "hashes": ["0"]}]}
    baseline = broadcast()
    rng = np.random.default_rng(516)
    complete = baseline.copy()
    for bounds in layout["slots"].values():
        x, y, width, height = [round(value * extent) for value, extent in
                               zip(bounds, (1000, 600, 1000, 600))]
        baseline[y + 3:y + height - 3, x + 3:x + width - 3] = 220
        baseline[y + 40:y + 100, x + 20:x + 45] = 0
        complete[y + 3:y + height - 3, x + 3:x + width - 3] = rng.integers(
            0, 180, (height - 6, width - 6, 3), dtype=np.uint8
        )
    return layout, baseline, complete


@pytest.mark.parametrize("adaptive", [True, False])
def test_capture_preserves_layout_chronology_eligibility(monkeypatch, tmp_path, adaptive):
    import backend.scripts.capture_complete_drafts as command

    layout, baseline, complete = synthetic_draft_images()
    baseline_path = tmp_path / "empty.png"
    assert cv2.imwrite(str(baseline_path), baseline)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"games": [{
        "game_id": "synthetic", "video_id": "synthetic", "layout_id": "pilot",
        "vod_url": "synthetic-local-media", "status": "matched",
        "source_id": "mlbb_esports",
        "blue_picks": [f"SyntheticBlue{i}" for i in range(1, 6)],
        "red_picks": [f"SyntheticRed{i}" for i in range(1, 6)],
    }]}), encoding="utf-8")
    profiles = tmp_path / "profiles.json"
    profiles.write_text(json.dumps({"pilot": {
        "version": "synthetic-v1", "layout": layout,
        **({"layouts": {"standard": layout}} if adaptive else {}),
        "placeholder_frame": str(baseline_path),
    }}), encoding="utf-8")
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    gallery = tmp_path / "gallery"
    gallery.mkdir()
    monkeypatch.setattr(command.shutil, "which", lambda _: "synthetic-ffmpeg")
    monkeypatch.setattr(command, "video_info", lambda _: {
        "channel_id": "UCMncR-XXNXhMyJELEgCrHlg", "url": "synthetic", "fps": 10,
    })
    frames = [(temporal_frame(baseline, float(i)), float(i)) for i in range(4)] + [
        (temporal_frame(complete, 4.0 + i * .4), 4.0 + i * .4) for i in range(20)
    ]
    monkeypatch.setattr(command, "decoded_frames", lambda *args, **kwargs: (item for item in frames))
    output = tmp_path / "output"
    monkeypatch.setattr(sys, "argv", [
        "capture", "--manifest", str(manifest), "--profiles", str(profiles),
        "--output-dir", str(output), "--raw-dir", str(raw_dir),
        "--gallery-dir", str(gallery), "--evidence-mode", "none",
    ])

    assert command.main() == 1
    result = json.loads((output / "report.json").read_text(encoding="utf-8"))["games"][0]

    if adaptive:
        assert result["adaptive_layout"]["accepted"] is True
        assert result["adaptive_layout"]["slot_mapping_validated"] is True
    assert result["chronology_usable"] is (not adaptive)
    assert result["provenance"]["layout_validated"] is True
    assert result["provenance"]["chronology_usable"] is (not adaptive)
    assert ("chronology_unverified_by_layout_evidence" in result["ambiguity_reasons"]) is adaptive
    assert result["batch_order_validated"] is False
    assert result["batch_order_complete"] is False


def test_manual_intervals_use_registered_crops_at_half_open_boundaries():
    standard, analysis = geometry(), geometry(.35)
    profile = {
        "layout": standard,
        "layouts": {"standard": standard, "analysis": analysis},
        "identity_crop_geometry_profiles": ["standard", "analysis"],
        "adaptive_panels": {"enabled": True},
    }
    before = deepcopy(profile)
    tracker = capture_tracker(profile, broadcast(), None, 30., manual_intervals=[
        {"start_sec": 0., "end_sec": 10., "layout_id": "standard"},
        {"start_sec": 10., "end_sec": 20., "layout_id": "analysis"},
    ])
    assert validate_layout(tracker, broadcast(), 9.999)
    assert tracker.layout_state["layout_id"] == "standard"
    assert validate_layout(tracker, broadcast(210), 10.)
    assert tracker.layout_state["layout_id"] == "analysis"
    assert tracker.layout_state["transition"] == "switched"
    assert tracker.layout_state["manual_intervention"] is True
    assert tracker.layout_state["structural_validation_performed"] is False
    assert tracker.layout_state["slot_mapping_validated"] is True
    assert tracker.layout_state["identity_slot_geometry_validated"] is True
    assert tracker.bounds["blue_pick1"] == (26, 134, 45, 96)
    validate_layout(tracker, broadcast(210), 20.)
    assert tracker.layout_state.get("manual_intervention") is False
    assert tracker.layout_state.get("automatic_validation") is None
    assert profile == before


def test_automatic_validated_profile_can_supersede_active_manual_interval(monkeypatch):
    import backend.services.data.adaptive_pick_panels as adaptive
    from backend.services.data.vod_layouts import slot_bounds_for_frame

    standard, analysis = geometry(), geometry(.35)

    class PositiveAutomaticDetection:
        def __init__(self, registry, **_kwargs):
            self.layouts = registry["layouts"]
            self.observed = 0

        def observe(self, frame, time_sec):
            self.observed += 1
            return {
                "accepted": True,
                "layout_id": "analysis",
                "slots": slot_bounds_for_frame(self.layouts["analysis"], frame.shape),
                "panels": {}, "structural_grids": {}, "transition": "switched",
                "profile_status": "validated", "stable_observations": 3,
                "chronology_usable": False, "method": "known_profile_match",
                "discovery_attempted": False, "review_required": False,
                "reason": None,
            }

    automatic = PositiveAutomaticDetection({"layouts": {"standard": standard, "analysis": analysis}})
    monkeypatch.setattr(adaptive, "AdaptiveLayoutController", lambda registry, **kwargs: automatic)
    profile = {
        "layout": standard,
        "layouts": {"standard": standard, "analysis": analysis},
        "identity_crop_geometry_profiles": ["standard", "analysis"],
        "adaptive_panels": {"enabled": True},
    }
    tracker = capture_tracker(profile, broadcast(), None, 30., manual_intervals=[
        {"start_sec": 0., "end_sec": 10., "layout_id": "standard"},
    ])

    assert validate_layout(tracker, broadcast(), 5.)
    assert automatic.observed == 1
    assert tracker.layout_state["layout_id"] == "analysis"
    assert tracker.layout_state["manual_intervention"] is False
    assert tracker.bounds["blue_pick1"] == (26, 134, 45, 96)


def test_manual_transition_intervals_require_explicit_end_boundaries():
    layout = geometry()
    profile = {
        "layout": layout,
        "layouts": {"standard": layout},
        "identity_crop_geometry_profiles": ["standard"],
    }

    with pytest.raises(ValueError, match="finite end_sec"):
        manual_layout_intervals(profile, manual_intervals=[
            {"start_sec": 260., "end_sec": None, "layout_id": "standard"},
        ])


@pytest.mark.parametrize("intervals", [
    [{"start_sec": 0, "end_sec": 10, "layout_id": "missing"}],
    [{"start_sec": 10, "end_sec": 10, "layout_id": "standard"}],
    [{"start_sec": -1, "end_sec": 10, "layout_id": "standard"}],
    [{"start_sec": float("nan"), "end_sec": 10, "layout_id": "standard"}],
    [{"start_sec": 0, "end_sec": float("inf"), "layout_id": "standard"}],
    [{"start_sec": 0, "end_sec": 10, "layout_id": "standard"},
     {"start_sec": 9, "end_sec": 20, "layout_id": "standard"}],
])
def test_manual_layout_rejects_unknown_invalid_and_overlapping_intervals(intervals):
    layout = geometry()
    profile = {"layout": layout, "layouts": {"standard": layout},
               "identity_crop_geometry_profiles": ["standard"]}
    with pytest.raises(ValueError):
        manual_layout_intervals(profile, manual_intervals=intervals)


def test_manual_registered_profile_requires_confirmed_geometry_and_reports_selection():
    layout = geometry()
    profile = {"layout": layout, "layouts": {"standard": layout}}
    with pytest.raises(ValueError, match="confirmed portrait"):
        capture_tracker(profile, broadcast(), None, 30., manual_layout_id="standard")
    profile["identity_crop_geometry_profiles"] = ["standard"]
    tracker = capture_tracker(profile, broadcast(), None, 30., manual_layout_id="standard")
    assert validate_layout(tracker, broadcast(), 100.)
    assert tracker.layout_state["method"] == "manual_registered_profile"
    assert tracker.layout_state["manual_interval"] == {
        "start_sec": 0., "end_sec": None, "layout_id": "standard",
    }


def test_manual_layout_cli_preserves_media_rights_gate(tmp_path):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"games": [{
        "game_id": "test", "video_id": "abcdefghijk", "layout_id": "pilot",
        "vod_url": "https://www.youtube.com/watch?v=abcdefghijk",
        "status": "matched", "source_id": "mlbb_esports",
    }]}), encoding="utf-8")
    layout = geometry()
    profiles = tmp_path / "profiles.json"
    profiles.write_text(json.dumps({"pilot": {
        "layout": layout, "layouts": {"standard": layout},
        "identity_crop_geometry_profiles": ["standard"],
    }}), encoding="utf-8")
    result = subprocess.run([
        sys.executable, "-m", "backend.scripts.capture_complete_drafts",
        "--manifest", str(manifest), "--profiles", str(profiles),
        "--output-dir", str(tmp_path / "output"), "--game-id", "test",
        "--manual-layout-id", "standard",
    ], capture_output=True, text=True, timeout=30)

    assert result.returncode != 0
    assert "rights" in result.stderr.casefold()
    assert not (tmp_path / "output").exists()


def test_capture_cli_accepts_scoped_source_registry_without_bypassing_rights(tmp_path):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"games": [{
        "game_id": "pilot", "video_id": "abcdefghijk", "layout_id": "pilot",
        "vod_url": "https://www.youtube.com/watch?v=abcdefghijk",
        "status": "matched", "source_id": "mpl_philippines",
    }]}), encoding="utf-8")
    registry = tmp_path / "sources.json"
    registry.write_text(json.dumps({"version": 1, "sources": [{
        "source_id": "mpl_philippines", "name": "MPL Philippines",
        "channel_id": "UC5ASeit2rM3taMSUChv9tNA",
    }]}), encoding="utf-8")
    output = tmp_path / "output"

    result = subprocess.run([
        sys.executable, "-m", "backend.scripts.capture_complete_drafts",
        "--manifest", str(manifest), "--source-registry", str(registry),
        "--output-dir", str(output), "--game-id", "pilot",
    ], capture_output=True, text=True, timeout=30)

    assert result.returncode != 0
    assert "rights" in result.stderr.casefold()
    assert "unrecognized arguments" not in result.stderr.casefold()
    assert not output.exists()


def test_manual_vod_verification_accepts_only_evidenced_registered_segments():
    from backend.scripts.capture_complete_drafts import _verified_vod_records

    entry = {
        "game_id": "MPLMYS18W8_0005.json::series1::game1::1",
        "video_id": "8nwbWWiMqjM",
        "source_id": "mpl_malaysia",
        "source_kind": "timestamped_broadcast_segment",
    }
    record = {
        "game_id": entry["game_id"],
        "video_id": entry["video_id"],
        "channel_id": "UCoRKiOsQ7Rfo8UuU44nl7Iw",
        "source_kind": entry["source_kind"],
        "verified": True,
        "verification_mode": "manual",
        "reviewer": "development reviewer",
        "verification_evidence": {"probe_path": "saved-development-probe.jpg"},
        "rejection_reasons": [],
    }
    channels = {"mpl_malaysia": record["channel_id"]}

    accepted = _verified_vod_records(
        {"version": 1, "games": [record]}, [entry], channels
    )

    assert accepted[entry["game_id"]]["verification_mode"] == "manual"
    for field, value in (
        ("reviewer", ""),
        ("verification_evidence", {}),
        ("source_kind", "per_game"),
    ):
        invalid = {**record, field: value}
        with pytest.raises(ValueError, match="selected games unverified"):
            _verified_vod_records({"version": 1, "games": [invalid]}, [entry], channels)


def test_embedded_manual_schedule_requires_explicit_single_game_selection(tmp_path):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"games": [
        {"game_id": "game-1", "video_id": "abcdefghijk", "layout_id": "pilot",
         "vod_url": "https://www.youtube.com/watch?v=abcdefghijk",
         "status": "matched", "source_id": "mlbb_esports"},
        {"game_id": "game-2", "video_id": "lmnopqrstuv", "layout_id": "pilot",
         "vod_url": "https://www.youtube.com/watch?v=lmnopqrstuv",
         "status": "matched", "source_id": "mlbb_esports"},
    ]}), encoding="utf-8")
    layout = geometry()
    profiles = tmp_path / "profiles.json"
    profiles.write_text(json.dumps({"pilot": {
        "layout": layout,
        "layouts": {"standard": layout},
        "identity_crop_geometry_profiles": ["standard"],
        "manual_layout_intervals": [
            {"start_sec": 0.0, "end_sec": None, "layout_id": "standard"}
        ],
    }}), encoding="utf-8")
    output = tmp_path / "output"

    result = subprocess.run([
        sys.executable, "-m", "backend.scripts.capture_complete_drafts",
        "--manifest", str(manifest), "--profiles", str(profiles),
        "--output-dir", str(output),
    ], capture_output=True, text=True, timeout=30)

    assert result.returncode != 0
    assert "manual layout schedules require explicit --game-id" in result.stderr.casefold()
    assert not output.exists()


def test_profile_slot_permutation_is_applied_without_moving_portrait_geometry():
    layout = geometry()
    mapping = {slot: slot for slot in layout["slots"]}
    mapping["blue_pick1"], mapping["blue_pick2"] = "blue_pick2", "blue_pick1"
    layout.update(slot_mapping=mapping)
    profile = {"layout": layout, "adaptive_panels": {"enabled": True, "stable_frames": 2}}
    tracker = CompletionTracker(capture_layout(profile), broadcast())
    validate_layout(tracker, broadcast(), 0.)

    assert validate_layout(tracker, broadcast(), 1.) is True
    assert tracker.layout_state["accepted"] is True
    assert tracker.layout_state["slot_mapping_validated"] is True
    assert tracker.layout_state["identity_slot_geometry_validated"] is False
    snapshot = tracker.identity_crops(temporal_frame(broadcast(), 1.))
    assert snapshot["source_bounds"]["blue_pick1"] == (109, 391, 71, 150)


def test_profile_mapping_keeps_logical_slot_keys_across_layout_transition():
    standard, analysis = geometry(), geometry(.35)
    analysis_mapping = {slot: slot for slot in analysis["slots"]}
    analysis_mapping["blue_pick1"], analysis_mapping["blue_pick2"] = (
        "blue_pick2", "blue_pick1"
    )
    analysis["slot_mapping"] = analysis_mapping
    profile = {
        "layout": standard,
        "layouts": {"standard": standard, "analysis": analysis},
        "identity_crop_geometry_profiles": ["standard", "analysis"],
        "adaptive_panels": {"enabled": True, "stable_frames": 2},
    }
    tracker = CompletionTracker(capture_layout(profile), broadcast())
    validate_layout(tracker, broadcast(), 0.)
    assert validate_layout(tracker, broadcast(), 1.)
    validate_layout(tracker, broadcast(210), 2.)
    assert validate_layout(tracker, broadcast(210), 3.)

    snapshot = tracker.identity_crops(temporal_frame(broadcast(210), 3.))
    assert tracker.layout_state["layout_id"] == "analysis"
    assert tracker.layout_state["slot_mapping_validated"] is True
    assert tracker.layout_state["identity_slot_geometry_validated"] is True
    assert set(snapshot["crops"]) == {f"{team}_pick{i}" for team in ("blue", "red")
                                      for i in range(1, 6)}
    assert snapshot["source_bounds"]["blue_pick1"] == (109, 209, 71, 150)


def test_profile_team_override_does_not_move_structural_border_checks():
    layout = geometry()
    layout["completion"] = {"settled_border_band": [.68, .9]}
    default_tracker = CompletionTracker(capture_layout({"layout": layout}), broadcast())
    mapping = {slot: slot for slot in layout["slots"]}
    mapping["blue_pick1"], mapping["red_pick1"] = "red_pick1", "blue_pick1"
    custom_layout = {**layout, "slot_mapping": mapping}
    custom_tracker = CompletionTracker(capture_layout({"layout": custom_layout}), broadcast())
    frame = np.full((384, 640, 3), 220, np.uint8)
    for boundary in (71, 115, 160, 205, 435, 480, 525, 570):
        cv2.line(frame, (boundary, 260), (boundary, 347), (0, 0, 0), 7)

    default_scores = default_tracker.settled_border_scores(frame)
    custom_scores = custom_tracker.settled_border_scores(frame)

    assert custom_scores == default_scores
    assert all(len(scores) == 4 and all(score >= .9 for score in scores)
               for scores in custom_scores.values())


def test_automatic_geometry_recovery_retains_the_active_profile_mapping():
    layout = geometry()
    mapping = {slot: slot for slot in layout["slots"]}
    mapping["blue_pick1"], mapping["red_pick1"] = "red_pick1", "blue_pick1"
    layout["slot_mapping"] = mapping
    profile = {"layout": layout, "adaptive_panels": {
        "enabled": True, "stable_frames": 2, "discovery_cooldown_sec": 5.,
    }}
    tracker = CompletionTracker(capture_layout(profile), broadcast())

    for time_sec in (0., 1., 2.):
        validate_layout(tracker, broadcast(), time_sec)
    moved = np.full((600, 1000, 3), 35, np.uint8)
    for left in (160, 580):
        cv2.rectangle(moved, (left, 280), (left + 300, 400), (240,) * 3, 2)
        for index in range(1, 5):
            boundary = left + 300 * index // 5
            cv2.line(moved, (boundary, 280), (boundary, 400), (240,) * 3, 2)
    for time_sec in (10., 11., 12.):
        validate_layout(tracker, moved, time_sec)

    snapshot = tracker.identity_crops(temporal_frame(moved, 12.))
    assert tracker.layout_state["accepted"] is True
    assert tracker.layout_state["profile_status"] == "provisional"
    assert tracker.layout_state["physical_to_logical_slot_mapping"] == mapping
    assert set(snapshot["crops"]) == {f"{team}_pick{i}" for team in ("blue", "red")
                                      for i in range(1, 6)}


def test_confirmed_crop_geometry_survives_unverified_chronology_mapping():
    layout = geometry()
    profile = {
        "layout": layout,
        "identity_crop_geometry_verified": True,
        "adaptive_panels": {"enabled": True, "stable_frames": 2},
    }
    tracker = CompletionTracker(capture_layout(profile), broadcast())

    validate_layout(tracker, broadcast(), 0.)
    accepted = validate_layout(tracker, broadcast(), 1.)
    snapshot = tracker.identity_crops(temporal_frame(broadcast(), 1.), timestamp_sec=1.)

    assert accepted is True
    assert tracker.layout_state["accepted"] is True
    assert tracker.layout_state["slot_mapping_validated"] is True
    assert tracker.layout_state["identity_slot_geometry_validated"] is True
    assert set(snapshot["crops"]) == set(layout["slots"])


@pytest.mark.parametrize("target", ("unrelated_slot", "", None, ["blue_pick1"]))
def test_invalid_profile_slot_mapping_is_rejected_before_capture(target):
    layout = geometry()
    mapping = {slot: slot for slot in layout["slots"]}
    mapping["blue_pick1"] = target
    layout.update(slot_mapping=mapping)
    profile = {"layout": layout, "adaptive_panels": {"enabled": True, "stable_frames": 2}}

    with pytest.raises(ValueError, match="slot_mapping"):
        capture_layout(profile)


@pytest.mark.parametrize("new_content", ("empty", "different_artwork"))
def test_first_accepted_transition_observation_preserves_a_verified_lock(new_content):
    def observed_frame(top=390):
        image = broadcast(top)
        rows, columns = np.indices((144, 64))
        placeholder = (((rows // 5 + columns // 5) % 2) * 30 + 35).astype(np.uint8)
        image[top + 3:top + 147, 43:107] = placeholder[:, :, None]
        return image

    standard, analysis = geometry(), geometry(.35)
    mapping = {slot: slot for slot in standard["slots"]}
    for layout in (standard, analysis):
        layout.update(slot_mapping_verified=True, slot_mapping=dict(mapping))
    profile = {"layout": standard, "layouts": {"standard": standard, "analysis": analysis},
               "adaptive_panels": {"enabled": True, "stable_frames": 2}}
    tracker = CompletionTracker(capture_layout(profile), observed_frame())
    observe(tracker, observed_frame(), 0.)
    observe(tracker, observed_frame(), 1.)
    picked = observed_frame()
    picked[393:537, 43:107] = np.random.default_rng(42).integers(0, 256, (144, 64, 3), dtype=np.uint8)
    observe(tracker, picked, 2.)
    observe(tracker, picked, 2.4)
    original = tuple(crop.copy() for crop in tracker.lock_event_crops["blue_pick1"])
    moved = observed_frame(210)
    if new_content == "different_artwork":
        moved[213:357, 43:75] = (20, 20, 230)
        moved[213:357, 75:107] = (20, 230, 20)

    observe(tracker, moved, 3.)
    observe(tracker, moved, 4.)
    event = next(event for event in tracker.verified_lock_events(4., {}) if event["slot"] == "blue_pick1")

    assert tracker.layout_state["accepted"] and tracker.layout_state["slot_mapping_validated"]
    assert tracker.layout_state["transition"] == "switched"
    assert event["final_slot_verified"] and event["timestamp_sec"] == 2.
    assert event["stable_through_sec"] == 2.4
    assert event["final_artwork_persisted"] is False
    assert event["visual_change_after_lock"] is True
    for before, after in zip(original, tracker.lock_event_crops["blue_pick1"]):
        np.testing.assert_array_equal(before, after)
    assert next(event for event in tracker.verified_lock_events(4.1)
                if event["slot"] == "blue_pick1")["final_artwork_persisted"] is False

    restored = observed_frame(210)
    restored[213:357, 43:107] = picked[393:537, 43:107]
    observe(tracker, restored, 5.)
    recovered = next(event for event in tracker.verified_lock_events(
        5.1, {"blue_pick1": restored[213:357, 43:107]}
    ) if event["slot"] == "blue_pick1")

    assert recovered["timestamp_sec"] == 2. and recovered["stable_through_sec"] == 2.4
    assert recovered["final_artwork_persisted"] is False


def test_color_similar_overlay_preserves_earlier_lock_crop_until_portrait_returns():
    layout = geometry()
    profile = {"layout": layout}
    tracker = CompletionTracker(capture_layout(profile), broadcast())
    portrait = np.zeros((64, 40, 3), np.uint8)
    overlay = np.zeros_like(portrait)
    colors = ((10, 30, 220), (20, 210, 40), (220, 40, 20), (200, 200, 20))
    for index, color in enumerate(colors):
        portrait[:, index * 10:(index + 1) * 10] = color
        overlay[index * 16:(index + 1) * 16, :] = color

    assert portrait_similarity(portrait, overlay) > 0.85
    assert similarity(portrait, overlay) < 0.85
    tracker.observe_slot_locks({}, 1.0)
    tracker.observe_slot_locks({"blue_pick1": portrait}, 2.0)
    tracker.observe_slot_locks({"blue_pick1": portrait}, 2.4)
    original = tuple(crop.copy() for crop in tracker.lock_event_crops["blue_pick1"])

    tracker.observe_slot_locks({"blue_pick1": overlay}, 3.0)
    obscured = next(
        event for event in tracker.verified_lock_events(3.2, {"blue_pick1": overlay})
        if event["slot"] == "blue_pick1"
    )

    assert obscured["timestamp_sec"] == 2.0
    assert obscured["final_artwork_persisted"] is False
    assert obscured["visual_change_after_lock"] is True
    for before, after in zip(original, tracker.lock_event_crops["blue_pick1"]):
        np.testing.assert_array_equal(before, after)

    tracker.observe_slot_locks({"blue_pick1": portrait}, 4.0)
    restored = next(
        event for event in tracker.verified_lock_events(4.2, {"blue_pick1": portrait})
        if event["slot"] == "blue_pick1"
    )
    assert restored["timestamp_sec"] == 2.0
    assert restored["final_artwork_persisted"] is True


def test_color_similar_overlay_cannot_establish_the_initial_lock():
    layout = geometry()
    tracker = CompletionTracker(capture_layout({"layout": layout}), broadcast())
    portrait = np.zeros((64, 40, 3), np.uint8)
    overlay = np.zeros_like(portrait)
    colors = ((10, 30, 220), (20, 210, 40), (220, 40, 20), (200, 200, 20))
    for index, color in enumerate(colors):
        portrait[:, index * 10:(index + 1) * 10] = color
        overlay[index * 16:(index + 1) * 16, :] = color

    tracker.observe_slot_locks({}, 1.0)
    tracker.observe_slot_locks({"blue_pick1": portrait}, 2.0)
    tracker.observe_slot_locks({"blue_pick1": overlay}, 2.4)
    tracker.observe_slot_locks({"blue_pick1": overlay}, 2.8)
    obscured = next(
        event for event in tracker.verified_lock_events(3.0, {"blue_pick1": overlay})
        if event["slot"] == "blue_pick1"
    )

    assert obscured["final_slot_verified"] is False
    assert obscured["final_artwork_persisted"] is False
    assert obscured["visual_change_before_lock"] is True
    assert "blue_pick1" not in tracker.lock_event_crops

    tracker.observe_slot_locks({"blue_pick1": portrait}, 3.2)
    tracker.observe_slot_locks({"blue_pick1": portrait}, 3.6)
    restored = next(
        event for event in tracker.verified_lock_events(3.8, {"blue_pick1": portrait})
        if event["slot"] == "blue_pick1"
    )
    assert restored["timestamp_sec"] == 3.2
    assert restored["stable_through_sec"] == 3.6
    assert restored["final_slot_verified"] is True
    assert restored["final_artwork_persisted"] is True


def test_inconclusive_outer_border_frame_keeps_capture_calibration_and_verified_facts():
    layout = geometry()
    layout.update(slot_mapping_verified=True, slot_mapping={slot: slot for slot in layout["slots"]})
    profile = {"layout": layout, "adaptive_panels": {"enabled": True, "stable_frames": 2}}
    tracker = CompletionTracker(capture_layout(profile), broadcast())
    validate_layout(tracker, broadcast(), 0.)
    assert validate_layout(tracker, broadcast(), 1.)
    portrait = np.random.default_rng(73).integers(0, 256, (64, 40, 3), dtype=np.uint8)
    tracker.observe_slot_locks({}, 1.)
    tracker.observe_slot_locks({"blue_pick1": portrait}, 2.)
    tracker.observe_slot_locks({"blue_pick1": portrait}, 2.4)
    hidden = broadcast()
    hidden[393:538, 387:394] = 35

    assert observe(tracker, hidden, 10.) is None
    uncertain = deepcopy(tracker.layout_state)
    recovered = validate_layout(tracker, broadcast(), 11.)
    event = next(event for event in tracker.verified_lock_events(11., {}) if event["slot"] == "blue_pick1")

    assert uncertain["reason"] == "inconclusive_active_profile"
    assert uncertain["geometry_epoch"] == 1 and not uncertain["discovery_attempted"]
    assert recovered and tracker.layout_state["transition"] is None
    assert tracker.layout_state["geometry_epoch"] == 1 and tracker.layout_state["slot_mapping_validated"]
    assert event["final_slot_verified"] and event["timestamp_sec"] == 2.
    assert event["final_artwork_persisted"] is False


# --- Tracking continuity across layout-validation sampling -------------------------------
# A real broadcast delivers ~30 fps, while the layout controller validates geometry only
# every .25 s. Frames between validations are not layout failures.

SOURCE_FPS = 30


def adaptive_tracker(kind, minimum_frames=3):
    layout, baseline, complete = synthetic_draft_images()
    resolved = capture_layout({"version": "synthetic-v1", "layout": layout,
                               "layouts": {"standard": layout}})
    if kind == "reference":
        tracker = ReferenceCompletionTracker(
            resolved, complete, minimum_frames=minimum_frames, calibration_frame=baseline
        )
    else:
        tracker = CompletionTracker(resolved, baseline, minimum_frames=minimum_frames)
    return tracker, baseline, complete


def first_completion(tracker, baseline, complete, step, empty_sec=1.5, filled_sec=3.0):
    for index in range(round((empty_sec + filled_sec) / step)):
        time_sec = index * step
        result = observe(tracker, baseline if time_sec < empty_sec else complete, time_sec)
        if result is not None:
            return result
    return None


@pytest.mark.parametrize("step", [.4, 1 / SOURCE_FPS], ids=["every_frame_sampled", "30_fps"])
@pytest.mark.parametrize("kind", ["completion", "reference"])
def test_unsampled_layout_observations_do_not_prevent_visual_completion(kind, step):
    tracker, baseline, complete = adaptive_tracker(kind)

    result = first_completion(tracker, baseline, complete, step)

    assert result is not None and tracker.swap_seen is False


def test_unsampled_layout_observations_do_not_discard_lock_candidates():
    tracker, baseline, complete = adaptive_tracker("completion")

    first_completion(tracker, baseline, complete, 1 / SOURCE_FPS)

    assert len(tracker.lock_event_crops) == 10


def warmed_adaptive_tracker():
    """Accept the layout, then observe two complete frames, each at a validation time."""
    tracker, baseline, complete = adaptive_tracker("completion", minimum_frames=5)
    for index in range(3):
        observe(tracker, baseline, index * .3)
    observe(tracker, complete, .9)
    observe(tracker, complete, 1.2)
    assert tracker.lock_candidates and tracker.previous
    return tracker, np.full_like(complete, 35)


def test_frame_awaiting_layout_validation_leaves_tracking_and_layout_state_untouched():
    tracker, blank = warmed_adaptive_tracker()
    before = (set(tracker.lock_candidates), set(tracker.previous), tracker.layout_state)

    assert observe(tracker, blank, 1.25) is None  # inside the .25 s validation interval

    assert (set(tracker.lock_candidates), set(tracker.previous),
            tracker.layout_state) == before
    assert tracker.layout_state["accepted"] is True


def test_capture_preflight_validates_the_adaptive_layout_before_counting_anchors():
    from backend.services.data.complete_draft_preflight import profile_compatibility

    tracker, baseline, _ = adaptive_tracker("completion")
    frames = [(temporal_frame(baseline, t), t) for t in (0., 5., 10., 15., 20., 25.)]
    blank = [(np.full_like(baseline, 35), t) for t in (0., 5., 10., 15., 20., 25.)]

    assert profile_compatibility(frames, tracker)["compatible"] is True
    assert profile_compatibility(blank, adaptive_tracker("completion")[0])["compatible"] is False


def test_failed_layout_validation_still_interrupts_tracking():
    tracker, blank = warmed_adaptive_tracker()

    assert observe(tracker, blank, 1.5) is None  # a validation is due and finds no panels

    assert tracker.layout_state["accepted"] is False
    assert tracker.layout_state["frame_evaluated"] is True
    assert tracker.previous == {} and tracker.previous_complete is None
    assert tracker.lock_candidates == {}


# --- Vertical calibrations ----------------------------------------------------------------

VERTICAL_PANELS = {"blue": [60, 100, 100, 350], "red": [840, 100, 100, 350]}
BOTH_VERTICAL = {"blue": "vertical", "red": "vertical"}
BLUE_FORWARD_RED_REVERSE = {"blue": "forward", "red": "reverse"}


def vertical_broadcast():
    frame = np.full((600, 1000, 3), 35, np.uint8)
    for left in (60, 840):
        cv2.rectangle(frame, (left, 100), (left + 100, 450), (240,) * 3, 2)
        for index in range(1, 5):
            y = 100 + index * 70
            cv2.line(frame, (left, y), (left + 100, y), (240,) * 3, 2)
    return frame


def save_vertical(tmp_path, directions=BLUE_FORWARD_RED_REVERSE, profiles=None, name="vertical"):
    source = tmp_path / f"{name}.png"
    assert cv2.imwrite(str(source), vertical_broadcast())
    output = tmp_path / f"{name}.json"
    save_calibration(source, output, profiles or {}, "pilot", VERTICAL_PANELS, BOTH_VERTICAL,
                     directions, {}, name, structural_grids=VERTICAL_PANELS)
    return load_calibration_profiles(output)


def vertical_geometry():
    return {"coordinate_space": "normalized", "slots": {
        **{f"blue_pick{i + 1}": [.06, .17 + i * .12, .1, .12] for i in range(5)},
        **{f"red_pick{i + 1}": [.84, .17 + i * .12, .1, .12] for i in range(5)},
    }}


@pytest.mark.parametrize("directions", [
    BLUE_FORWARD_RED_REVERSE, {"blue": "reverse", "red": "forward"},
], ids=["blue_forward_red_reverse", "blue_reverse_red_forward"])
def test_saved_vertical_calibration_resolves_and_keeps_its_screen_slot_names(tmp_path, directions):
    profile = save_vertical(tmp_path, directions)["pilot"]

    resolved = capture_layout(profile)

    identity = {slot: slot for slot in resolved["slots"]}
    assert resolved["slot_mapping"] == identity
    assert resolved["adaptive_panels"]["registry"]["layouts"]["vertical"]["slot_mapping"] == identity


def test_saved_vertical_calibration_is_validated_and_cropped_by_the_capture_tracker(tmp_path):
    tracker = CompletionTracker(
        capture_layout(save_vertical(tmp_path)["pilot"]), vertical_broadcast()
    )

    for time_sec in (0., 1., 2.):
        validate_layout(tracker, vertical_broadcast(), time_sec)

    assert tracker.layout_state["accepted"] and tracker.layout_state["slot_mapping_validated"]
    assert tracker.bounds["blue_pick1"][1] < tracker.bounds["blue_pick5"][1]  # forward: top first
    assert tracker.bounds["red_pick1"][1] > tracker.bounds["red_pick5"][1]  # reverse: bottom first


def test_vertical_variant_does_not_make_an_existing_horizontal_profile_unloadable(tmp_path):
    source = tmp_path / "horizontal.png"
    assert cv2.imwrite(str(source), broadcast())
    horizontal_output = tmp_path / "horizontal.json"
    horizontal_panels = {"blue": [40, 390, 350, 150], "red": [610, 390, 350, 150]}
    save_calibration(source, horizontal_output, {}, "pilot", horizontal_panels,
                     {"blue": "horizontal", "red": "horizontal"}, BLUE_FORWARD_RED_REVERSE,
                     {}, "horizontal", structural_grids=horizontal_panels)
    profiles = load_calibration_profiles(horizontal_output)

    profile = save_vertical(tmp_path, profiles=profiles, name="added_vertical")["pilot"]
    resolved = capture_layout(profile)

    registered = resolved["adaptive_panels"]["registry"]["layouts"]
    assert set(registered) >= {"horizontal", "added_vertical"}
    identity = {slot: slot for slot in resolved["slots"]}
    assert resolved["slot_mapping"] == identity
    assert all(item["slot_mapping"] == identity for item in registered.values())


def test_vertical_stack_beside_a_horizontal_panel_keeps_stack_names_and_default_convention():
    layout = vertical_geometry()
    layout["slots"].update({f"red_pick{i + 1}": [.89 - i * .07, .65, .07, .25] for i in range(5)})

    mapping = capture_layout({"layout": layout})["slot_mapping"]

    assert mapping == {slot: slot for slot in layout["slots"]}


def test_vertical_stack_names_that_collide_with_the_team_convention_fail_closed():
    layout = vertical_geometry()
    layout["slots"].update({
        **{f"red_pick{i + 1}": [.06, .17 + i * .12, .1, .12] for i in range(5)},
        **{f"blue_pick{i + 1}": [.61 + i * .07, .65, .07, .25] for i in range(5)},
    })

    with pytest.raises(ValueError, match="set slot_mapping"):
        capture_layout({"layout": layout})


def test_explicit_slot_mapping_still_overrides_vertical_stacks():
    layout = vertical_geometry()
    mapping = {slot: slot for slot in layout["slots"]}
    mapping["blue_pick1"], mapping["blue_pick5"] = "blue_pick5", "blue_pick1"

    assert capture_layout({"layout": {**layout, "slot_mapping": mapping}})["slot_mapping"] == mapping


def test_coincident_slot_centers_still_fail_closed():
    layout = geometry()
    layout["slots"]["blue_pick2"] = list(layout["slots"]["blue_pick1"])

    with pytest.raises(ValueError, match="distinct"):
        capture_layout({"layout": layout})


def dense_preflight(frames_count):
    from backend.services.data.complete_draft_preflight import profile_compatibility

    tracker, baseline, _ = adaptive_tracker("completion")
    frames = [(temporal_frame(baseline, index / SOURCE_FPS), index / SOURCE_FPS)
              for index in range(frames_count)]
    return profile_compatibility(frames, tracker)


def test_dense_preflight_counts_only_validated_frames_as_anchors():
    # The controller validates every .25 s (about every 8th frame at 30 fps) and accepts the
    # layout on its third validation, at the 17th frame. The remaining frames await validation
    # and previously reused that acceptance as anchors.
    short = dense_preflight(24)

    assert short["compatible"] is False
    assert short["samples_examined"] == 24 and short["anchor_samples"] == 1


def test_dense_preflight_still_accepts_a_stable_layout_given_enough_time():
    # Three validated acceptances take about 1.1 s at the .25 s interval; 90 frames is 3 s.
    long = dense_preflight(90)

    assert long["compatible"] is True and long["anchor_samples"] == 3
