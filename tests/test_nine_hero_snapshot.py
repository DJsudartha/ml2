from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

from backend.scripts.extract_nine_hero_snapshots import _validate_manifest_vod_url
from backend.services.data.nine_hero_snapshot import (
    bind_reviewed_crop_geometry,
    reconstruct_seven_batches,
)


REPO = Path(__file__).resolve().parents[1]
SLOTS = [f"{team}_pick{i}" for team in ("blue", "red") for i in range(1, 6)]
MAPPING = {slot: slot for slot in SLOTS}
BOUNDS = {
    **{f"blue_pick{i}": [(i - 1) * 20, 10, 16, 24] for i in range(1, 6)},
    **{f"red_pick{i}": [100 + (5 - i) * 20, 10, 16, 24] for i in range(1, 6)},
}
LOCKED = [f"blue_pick{i}" for i in range(1, 6)] + [
    f"red_pick{i}" for i in range(1, 5)
]
VISIBLE = list(LOCKED)


def observation(ts: float, *, obstruction=(), r5_locked=False, locked=LOCKED):
    return {
        "timestamp_sec": ts,
        "frame_path": f"frame-{ts}.png",
        "geometry_validated": True,
        "profile_id": "test-layout",
        "slot_mapping": MAPPING,
        "slot_bounds": BOUNDS,
        "locked_slots": locked,
        "visible_hero_slots": VISIBLE,
        "obstructed_slots": list(obstruction),
        "r5_locked": r5_locked,
        "r5_state_evidence": {
            "status": "verified_uncommitted",
            "evidence_source": "synthetic_tracker_placeholder_without_persistent_art",
            "verified": True,
            "placeholder_observed": True,
            "stable_lock_event": False,
            "hero_art_visible": False,
        },
        "pre_swap_confirmed": True,
        "slot_signatures": {slot: f"stable-{slot}" for slot in LOCKED},
        "lock_events": [
            {
                "slot": slot,
                "timestamp_sec": 5.0,
                "stable_through_sec": ts - 0.5,
                "placeholder_observed": True,
                "final_slot_verified": True,
                "final_artwork_persisted": True,
                "visual_change_before_lock": False,
                "visual_change_after_lock": False,
            }
            for slot in locked
        ],
    }


def write_frame(path: Path) -> None:
    frame = np.full((80, 220, 3), 16, dtype=np.uint8)
    for index, (slot, bounds) in enumerate(BOUNDS.items(), start=1):
        x, y, w, h = bounds
        frame[y:y+h, x:x+w] = (index * 17, index * 11, index * 7)
    assert cv2.imwrite(str(path), frame)


def run_cli(manifest: Path, output: Path):
    environment = dict(os.environ)
    environment["PYTHONPATH"] = str(REPO)
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "backend.scripts.extract_nine_hero_snapshots",
            "--frames-manifest",
            str(manifest),
            "--output-dir",
            str(output),
        ],
        cwd=REPO,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )


def test_snapshot_cli_selects_stable_nine_pick_frame_and_extracts_raw_crops(tmp_path):
    first, second = tmp_path / "frame-10.png", tmp_path / "frame-10p5.png"
    write_frame(first)
    write_frame(second)
    rows = [observation(10.0), observation(10.5)]
    rows[0]["frame_path"] = str(first)
    rows[1]["frame_path"] = str(second)
    manifest = tmp_path / "frames.json"
    manifest.write_text(json.dumps({
        "schema_version": 1,
        "game_id": "synthetic-game",
        "layout_profile": {"profile_id": "test-layout", "slot_mapping": MAPPING,
                           "slot_bounds": BOUNDS},
        "observations": rows,
    }), encoding="utf-8")

    result = run_cli(manifest, tmp_path / "out")

    assert result.returncode == 0, result.stderr
    report = json.loads((tmp_path / "out" / "snapshot-report.json").read_text("utf-8"))
    assert report["status"] == "candidate"
    assert report["candidate"]["timestamp_sec"] == 10.5
    assert report["candidate"]["r5_committed"] is False
    crops = list((tmp_path / "out" / "crops").glob("*.png"))
    assert len(crops) == 9
    assert (tmp_path / "out" / "original-frame.png").is_file()


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"locked_slots": LOCKED[:-1]}, "nine_distinct_lock_events_required"),
        ({"obstructed_slots": ["blue_pick5"]}, "portrait_obstructed"),
        ({"r5_locked": True}, "r5_already_committed"),
        ({"r5_state_evidence": None}, "r5_commitment_state_unknown"),
        ({"geometry_validated": False}, "layout_geometry_unvalidated"),
        ({"pre_swap_confirmed": False}, "pre_swap_state_unverified"),
    ],
)
def test_snapshot_cli_abstains_for_invalid_state(tmp_path, changes, reason):
    frames = []
    for timestamp in (20.0, 20.5):
        path = tmp_path / f"frame-{str(timestamp).replace('.', '-')}.png"
        write_frame(path)
        item = observation(timestamp)
        item["frame_path"] = str(path)
        item.update(changes)
        frames.append(item)
    manifest = tmp_path / "frames.json"
    manifest.write_text(json.dumps({
        "schema_version": 1,
        "game_id": "synthetic-game",
        "layout_profile": {"profile_id": "test-layout", "slot_mapping": MAPPING,
                           "slot_bounds": BOUNDS},
        "observations": frames,
    }), encoding="utf-8")

    result = run_cli(manifest, tmp_path / "out")

    assert result.returncode == 1
    report = json.loads((tmp_path / "out" / "snapshot-report.json").read_text("utf-8"))
    assert report["status"] == "needs_review"
    assert reason in report["rejection_reasons"]
    assert not (tmp_path / "out" / "original-frame.png").exists()


def test_snapshot_cli_abstains_when_r5_state_evidence_is_missing(tmp_path):
    frames = []
    for timestamp in (40.0, 40.5):
        path = tmp_path / f"frame-{str(timestamp).replace('.', '-')}.png"
        write_frame(path)
        item = observation(timestamp)
        item["frame_path"] = str(path)
        item.pop("r5_state_evidence")
        frames.append(item)
    manifest = tmp_path / "frames.json"
    manifest.write_text(json.dumps({
        "schema_version": 1,
        "game_id": "synthetic-game",
        "layout_profile": {"profile_id": "test-layout", "slot_mapping": MAPPING,
                           "slot_bounds": BOUNDS},
        "observations": frames,
    }), encoding="utf-8")

    result = run_cli(manifest, tmp_path / "out")

    assert result.returncode == 1
    report = json.loads((tmp_path / "out" / "snapshot-report.json").read_text("utf-8"))
    assert report["status"] == "needs_review"
    assert "r5_commitment_state_unknown" in report["rejection_reasons"]


def test_manifest_video_url_validation_compares_parsed_video_id():
    entry = {
        "video_id": "byJ-SMIAPQU",
        "vod_url": "https://www.youtube.com/watch?v=byJ-SMIAPQU",
    }

    parsed = _validate_manifest_vod_url(entry)

    assert parsed["video_id"] == entry["video_id"]
    with pytest.raises(ValueError, match="video ID does not match"):
        _validate_manifest_vod_url({**entry, "video_id": "wrong-video"})


def test_reviewed_geometry_binding_preserves_exact_portrait_rectangles(tmp_path):
    source = {
        "reviewed-profile": {
            "layouts": {
                "standard": {
                    "slots": dict(BOUNDS),
                    "coordinate_space": "normalized",
                    "aspect_ratio": [16, 9],
                }
            }
        }
    }
    source_path = tmp_path / "source.json"
    active_path = tmp_path / "active.json"
    source_path.write_text(json.dumps(source), encoding="utf-8")
    active_path.write_text(json.dumps(source), encoding="utf-8")
    import hashlib
    source_hash = hashlib.sha256(source_path.read_bytes()).hexdigest()
    active_hash = hashlib.sha256(active_path.read_bytes()).hexdigest()
    validation_path = tmp_path / "validation.json"
    derivation_path = tmp_path / "derivation.json"
    validation_path.write_text(json.dumps({
        "export_file": str(source_path),
        "export_sha256": source_hash,
        "tasks": [{
            "profile_key": "reviewed-profile",
            "layout_name": "standard",
            "geometry_confirmed_by_user": True,
        }],
    }), encoding="utf-8")
    derivation_path.write_text(json.dumps({
        "source_export_sha256": source_hash,
        "candidate_export_sha256": active_hash,
    }), encoding="utf-8")

    payload = json.loads(active_path.read_text(encoding="utf-8"))
    result = bind_reviewed_crop_geometry(
        payload, active_path, validation_path, derivation_path
    )

    assert payload["reviewed-profile"]["layouts"]["standard"]["slots"] == BOUNDS
    assert payload["reviewed-profile"]["identity_crop_geometry_profiles"] == ["standard"]
    assert result["structural_grid_status"] == "provisional"


def test_reviewed_geometry_binding_rejects_modified_portrait_rectangles(tmp_path):
    import hashlib
    source = {
        "reviewed-profile": {
            "layouts": {
                "standard": {
                    "slots": dict(BOUNDS),
                    "coordinate_space": "normalized",
                    "aspect_ratio": [16, 9],
                }
            }
        }
    }
    active = {
        "reviewed-profile": {
            "layouts": {
                "standard": {
                    "slots": {**BOUNDS, "blue_pick1": [2, 2, 30, 40]},
                    "coordinate_space": "normalized",
                    "aspect_ratio": [16, 9],
                }
            }
        }
    }
    source_path = tmp_path / "source.json"
    active_path = tmp_path / "active.json"
    validation_path = tmp_path / "validation.json"
    derivation_path = tmp_path / "derivation.json"
    source_path.write_text(json.dumps(source), encoding="utf-8")
    active_path.write_text(json.dumps(active), encoding="utf-8")
    source_hash = hashlib.sha256(source_path.read_bytes()).hexdigest()
    active_hash = hashlib.sha256(active_path.read_bytes()).hexdigest()
    validation_path.write_text(json.dumps({
        "export_file": str(source_path),
        "export_sha256": source_hash,
        "tasks": [{
            "profile_key": "reviewed-profile",
            "layout_name": "standard",
            "geometry_confirmed_by_user": True,
        }],
    }), encoding="utf-8")
    derivation_path.write_text(json.dumps({
        "source_export_sha256": source_hash,
        "candidate_export_sha256": active_hash,
    }), encoding="utf-8")

    with pytest.raises(ValueError, match="portrait rectangles differ"):
        bind_reviewed_crop_geometry(
            active, active_path, validation_path, derivation_path
        )


def test_snapshot_cli_does_not_count_repeated_timestamp_as_stability(tmp_path):
    path = tmp_path / "same.png"
    write_frame(path)
    rows = [observation(30.0), observation(30.0)]
    for row in rows:
        row["frame_path"] = str(path)
    manifest = tmp_path / "frames.json"
    manifest.write_text(json.dumps({
        "schema_version": 1,
        "game_id": "synthetic-game",
        "layout_profile": {"profile_id": "test-layout", "slot_mapping": MAPPING,
                           "slot_bounds": BOUNDS},
        "observations": rows,
    }), encoding="utf-8")

    result = run_cli(manifest, tmp_path / "out")

    assert result.returncode == 1
    report = json.loads((tmp_path / "out" / "snapshot-report.json").read_text("utf-8"))
    assert report["status"] == "needs_review"
    assert "insufficient_distinct_temporal_evidence" in report["rejection_reasons"]


def test_reconstruction_maps_physical_slots_and_infers_only_single_red_difference():
    blue = ["Atlas", "Eudora", "Paquito", "Khufra", "Harley"]
    red = ["Aulus", "Alice", "Valentina", "Carmilla", "Lukas"]
    observed = {
        "blue_pick1": "Atlas",
        "blue_pick2": "Eudora",
        "blue_pick3": "Paquito",
        "blue_pick4": "Khufra",
        "blue_pick5": "Harley",
        "red_pick1": "Aulus",
        "red_pick2": "Valentina",
        "red_pick3": "Carmilla",
        "red_pick4": "Lukas",
    }

    result = reconstruct_seven_batches(
        observed,
        {"blue": blue, "red": red},
        slot_mapping=MAPPING,
    )

    assert result["status"] == "reconstructed"
    assert result["batches"] == [
        {"batch": 1, "picks": [{"slot": "blue_pick1", "hero": "Atlas", "source": "recognized"}]},
        {"batch": 2, "picks": [
            {"slot": "red_pick1", "hero": "Aulus", "source": "recognized"},
            {"slot": "red_pick2", "hero": "Valentina", "source": "recognized"},
        ]},
        {"batch": 3, "picks": [
            {"slot": "blue_pick2", "hero": "Eudora", "source": "recognized"},
            {"slot": "blue_pick3", "hero": "Paquito", "source": "recognized"},
        ]},
        {"batch": 4, "picks": [{"slot": "red_pick3", "hero": "Carmilla", "source": "recognized"}]},
        {"batch": 5, "picks": [{"slot": "red_pick4", "hero": "Lukas", "source": "recognized"}]},
        {"batch": 6, "picks": [
            {"slot": "blue_pick4", "hero": "Khufra", "source": "recognized"},
            {"slot": "blue_pick5", "hero": "Harley", "source": "recognized"},
        ]},
        {"batch": 7, "picks": [{"slot": "red_pick5", "hero": "Alice", "source": "roster_set_difference"}]},
    ]
    assert result["r5"]["hero"] == "Alice"
    assert result["r5"]["source"] == "roster_set_difference"


def test_reconstruction_abstains_when_red_difference_is_not_a_single_hero():
    observed = {slot: hero for slot, hero in zip(
        [f"blue_pick{i}" for i in range(1, 6)] + [f"red_pick{i}" for i in range(1, 5)],
        ["Atlas", "Eudora", "Paquito", "Khufra", "Harley",
         "Aulus", "Valentina", "Carmilla", "Lukas"],
    )}
    with pytest.raises(ValueError, match="Red recognized identities do not match"):
        reconstruct_seven_batches(
            observed,
            {"blue": ["Atlas", "Eudora", "Paquito", "Khufra", "Harley"],
             "red": ["Aulus", "Valentina", "Alice", "Tigreal", "Karrie"]},
            slot_mapping=MAPPING,
        )


def test_snapshot_cli_skips_obstructed_candidate_and_selects_later_clear_pair(tmp_path):
    rows = []
    for timestamp, obstruction in (
        (50.0, ["blue_pick5"]),
        (60.0, []),
        (60.5, []),
    ):
        path = tmp_path / f"frame-{str(timestamp).replace('.', '-')}.png"
        write_frame(path)
        item = observation(timestamp, obstruction=obstruction)
        item["frame_path"] = str(path)
        rows.append(item)
    manifest = tmp_path / "frames.json"
    manifest.write_text(json.dumps({
        "schema_version": 1,
        "game_id": "synthetic-game",
        "layout_profile": {"profile_id": "test-layout", "slot_mapping": MAPPING,
                           "slot_bounds": BOUNDS},
        "observations": rows,
    }), encoding="utf-8")

    result = run_cli(manifest, tmp_path / "out")

    assert result.returncode == 0, result.stderr
    report = json.loads((tmp_path / "out" / "snapshot-report.json").read_text("utf-8"))
    assert report["candidate"]["timestamp_sec"] == 60.5
    assert report["candidate"]["r5_committed"] is False


def test_snapshot_cli_rejects_visible_r5_preview_as_uncommitted_evidence(tmp_path):
    rows = []
    for timestamp in (70.0, 70.5):
        path = tmp_path / f"frame-{str(timestamp).replace('.', '-')}.png"
        write_frame(path)
        item = observation(timestamp)
        item["frame_path"] = str(path)
        item["r5_state_evidence"]["hero_art_visible"] = True
        rows.append(item)
    manifest = tmp_path / "frames.json"
    manifest.write_text(json.dumps({
        "schema_version": 1,
        "game_id": "synthetic-game",
        "layout_profile": {"profile_id": "test-layout", "slot_mapping": MAPPING,
                           "slot_bounds": BOUNDS},
        "observations": rows,
    }), encoding="utf-8")

    result = run_cli(manifest, tmp_path / "out")

    assert result.returncode == 1
    report = json.loads((tmp_path / "out" / "snapshot-report.json").read_text("utf-8"))
    assert report["status"] == "needs_review"
    assert "r5_commitment_state_unknown" in report["rejection_reasons"]


def test_reconstruction_rejects_unknown_identity():
    observed = {
        "blue_pick1": "Atlas",
        "blue_pick2": "Eudora",
        "blue_pick3": "Paquito",
        "blue_pick4": "Khufra",
        "blue_pick5": "Harley",
        "red_pick1": "Aulus",
        "red_pick2": "Valentina",
        "red_pick3": "Carmilla",
        "red_pick4": None,
    }

    with pytest.raises(ValueError, match="Unknown identity"):
        reconstruct_seven_batches(
            observed,
            {"blue": ["Atlas", "Eudora", "Paquito", "Khufra", "Harley"],
             "red": ["Aulus", "Valentina", "Alice", "Carmilla", "Lukas"]},
            slot_mapping=MAPPING,
        )


def test_reconstruction_rejects_cross_team_physical_mapping_error():
    mapping = dict(MAPPING)
    mapping["blue_pick1"], mapping["red_pick1"] = (
        mapping["red_pick1"], mapping["blue_pick1"]
    )
    observed = {
        "blue_pick1": "Atlas",
        "blue_pick2": "Eudora",
        "blue_pick3": "Paquito",
        "blue_pick4": "Khufra",
        "blue_pick5": "Harley",
        "red_pick1": "Aulus",
        "red_pick2": "Valentina",
        "red_pick3": "Carmilla",
        "red_pick4": "Lukas",
    }

    with pytest.raises(ValueError, match="identities do not match"):
        reconstruct_seven_batches(
            observed,
            {"blue": ["Atlas", "Eudora", "Paquito", "Khufra", "Harley"],
             "red": ["Aulus", "Valentina", "Alice", "Carmilla", "Lukas"]},
            slot_mapping=mapping,
        )


def test_reconstruction_rejects_duplicate_or_incomplete_physical_mapping():
    observed = {
        "blue_pick1": "Atlas",
        "blue_pick2": "Eudora",
        "blue_pick3": "Paquito",
        "blue_pick4": "Khufra",
        "blue_pick5": "Harley",
        "red_pick1": "Aulus",
        "red_pick2": "Valentina",
        "red_pick3": "Carmilla",
        "red_pick4": "Lukas",
    }
    duplicate = dict(MAPPING)
    duplicate["red_pick1"] = "blue_pick1"
    incomplete = dict(MAPPING)
    incomplete.pop("red_pick5")
    rosters = {"blue": ["Atlas", "Eudora", "Paquito", "Khufra", "Harley"],
               "red": ["Aulus", "Valentina", "Alice", "Carmilla", "Lukas"]}

    with pytest.raises(ValueError, match="complete and unique"):
        reconstruct_seven_batches(observed, rosters, slot_mapping=duplicate)
    with pytest.raises(ValueError, match="cover every physical slot"):
        reconstruct_seven_batches(observed, rosters, slot_mapping=incomplete)
