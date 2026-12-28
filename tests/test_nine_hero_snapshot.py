from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from backend.scripts.extract_nine_hero_snapshots import _validate_manifest_vod_url
from backend.scripts import extract_nine_hero_snapshots as snapshot_cli
from backend.services.data import complete_draft_vod
from backend.services.data.nine_hero_snapshot import (
    bind_reviewed_crop_geometry,
    observation_from_tracker,
    reconstruct_seven_batches,
    select_snapshot_candidate,
    stable_snapshot_candidates,
)


REPO = Path(__file__).resolve().parents[1]
SLOTS = [f"{team}_pick{i}" for team in ("blue", "red") for i in range(1, 6)]
MAPPING = {slot: slot for slot in SLOTS}
SYNTHETIC_PROVENANCE = {
    "provenance_type": "synthetic_test",
    "scope": "synthetic_only",
}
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
        "slot_content_status": "synthetic_verified_unobstructed",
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
        "source_provenance": SYNTHETIC_PROVENANCE,
        "layout_profile": {"profile_id": "test-layout", "slot_mapping": MAPPING,
                           "slot_bounds": BOUNDS},
        "observations": rows,
    }), encoding="utf-8")

    result = run_cli(manifest, tmp_path / "out")

    assert result.returncode == 0, result.stderr
    report = json.loads((tmp_path / "out" / "snapshot-report.json").read_text("utf-8"))
    assert report["status"] == "synthetic_candidate_needs_review"
    assert report["evidence_class"] == "synthetic_test_only"
    assert report["candidate"]["timestamp_sec"] == 10.5
    assert report["candidate"]["r5_committed"] is False
    assert report["candidate"]["slot_content_status"] == "synthetic_verified_unobstructed"
    assert report["candidate"]["candidate_readiness"] == (
        "provisional_pending_identity_and_content_checks"
    )
    assert report["draft_reconstruction"]["status"] == "unresolved"
    assert set(report["draft_reconstruction"]["unresolved_slots"]) == set(LOCKED)
    assert len(report["draft_reconstruction"]["batches"]) == 7
    assert all(
        pick["hero"] is None and pick["status"] == "unresolved"
        for batch in report["draft_reconstruction"]["batches"]
        for pick in batch["picks"]
    )
    crops = list((tmp_path / "out" / "crops").glob("*.png"))
    assert len(crops) == 9
    assert (tmp_path / "out" / "original-frame.png").is_file()
    model_inputs = list((tmp_path / "out" / "model-inputs").glob("*.png"))
    assert len(model_inputs) == 9
    assert {crop["preprocessing"] for crop in report["candidate"]["crop_files"]} == {
        report["candidate"]["preprocessing"]
    }
    for crop in report["candidate"]["crop_files"]:
        processed_path = Path(crop["preprocessed_path"])
        processed = cv2.imread(str(processed_path))
        assert processed is not None
        assert processed.shape == tuple(crop["preprocessed_shape"])
        assert hashlib.sha256(processed_path.read_bytes()).hexdigest() == (
            crop["preprocessed_sha256"]
        )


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
        "source_provenance": SYNTHETIC_PROVENANCE,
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
        "source_provenance": SYNTHETIC_PROVENANCE,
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
        "source_provenance": SYNTHETIC_PROVENANCE,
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
        "source_provenance": SYNTHETIC_PROVENANCE,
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
        "source_provenance": SYNTHETIC_PROVENANCE,
        "layout_profile": {"profile_id": "test-layout", "slot_mapping": MAPPING,
                           "slot_bounds": BOUNDS},
        "observations": rows,
    }), encoding="utf-8")

    result = run_cli(manifest, tmp_path / "out")

    assert result.returncode == 1
    report = json.loads((tmp_path / "out" / "snapshot-report.json").read_text("utf-8"))
    assert report["status"] == "needs_review"
    assert "r5_commitment_state_unknown" in report["rejection_reasons"]


def test_public_frame_manifest_requires_synthetic_only_provenance(tmp_path):
    manifest = tmp_path / "frames.json"
    manifest.write_text(json.dumps({
        "schema_version": 1,
        "game_id": "synthetic-game",
        "layout_profile": {"profile_id": "test-layout", "slot_mapping": MAPPING,
                           "slot_bounds": BOUNDS},
        "observations": [],
    }), encoding="utf-8")

    result = run_cli(manifest, tmp_path / "out")

    assert result.returncode != 0
    assert "synthetic_test/synthetic_only" in result.stderr
    assert not (tmp_path / "out" / "snapshot-report.json").exists()


def test_vod_cli_reports_blocked_source_preflight_without_access_attempt(tmp_path):
    manifest = tmp_path / "cohort.json"
    manifest.write_text(json.dumps({
        "version": 3,
        "kind": "exposed_development_capture_manifest",
        "cohort_id": "t2_t3_reset_epoch_20261204",
        "games": [{
            "game_id": "blocked-game",
            "status": "matched",
            "video_id": "xz9CL6vGkUo",
            "vod_url": "https://www.youtube.com/watch?v=xz9CL6vGkUo",
        }],
    }), encoding="utf-8")
    output = tmp_path / "blocked-output"

    result = snapshot_cli.main([
        "--scan-vod",
        "--manifest", str(manifest),
        "--roster-vod-index", str(tmp_path / "unused-roster-index.json"),
        "--game-id", "blocked-game",
        "--media-rights-file", str(tmp_path / "unused-rights.json"),
        "--profiles", str(tmp_path / "unused-profiles.json"),
        "--profile-validation-report", str(tmp_path / "unused-validation.json"),
        "--profile-derivation-report", str(tmp_path / "unused-derivation.json"),
        "--start-sec", "120",
        "--output-dir", str(output),
    ])

    assert result == 1
    report = json.loads(
        (output / "nine-hero-snapshot-failure.json").read_text("utf-8")
    )
    assert report["failure_category"] == "no_retry_access_denial"
    assert report["access_attempt_count"] == 0
    assert report["retry_count"] == 0
    assert report["retry_limit"] == 0
    assert "vod_url" not in report



def test_video_metadata_error_classifies_rate_limit_and_disables_retries(monkeypatch):
    captured = {}

    def failed(command, **kwargs):
        captured["command"] = command
        raise subprocess.CalledProcessError(
            1, command, stderr=b"ERROR: HTTP Error 429: Too Many Requests"
        )

    monkeypatch.setattr(complete_draft_vod.subprocess, "run", failed)

    with pytest.raises(complete_draft_vod.VideoMetadataError) as caught:
        complete_draft_vod.video_info(
            "https://example.invalid/?token=SECRET_SENTINEL", retries=0
        )

    assert caught.value.failure_code == "rate_limited"
    assert caught.value.http_status == 429
    assert "SECRET_SENTINEL" not in repr(caught.value)
    assert captured["command"][captured["command"].index("--retries") + 1] == "0"
    assert captured["command"][
        captured["command"].index("--extractor-retries") + 1
    ] == "0"

def test_recognition_context_uses_module_level_pinned_model_file_registry(tmp_path, monkeypatch):
    from backend.services.data import hero_vision_recognition

    model_dir = tmp_path / "pinned-model"
    model_dir.mkdir()
    for name in hero_vision_recognition.MODEL_FILES:
        (model_dir / name).write_bytes(b"synthetic pinned file")
    roster_path = tmp_path / "independent-roster.json"
    roster_path.write_text(json.dumps({
        "game_id": "synthetic-game",
        "provenance_type": "independent_final_roster",
        "source_url": "https://example.test/match",
        "teams": {
            "blue": ["A", "B", "C", "D", "E"],
            "red": ["F", "G", "H", "I", "J"],
        },
    }), encoding="utf-8")
    gallery_manifest = tmp_path / "gallery-manifest.json"
    gallery_manifest.write_text("{}", encoding="utf-8")
    engine = SimpleNamespace(
        engine_id="pinned-test-engine",
        model_revision="pinned-test-revision",
        artifact_signature="pinned-test-signature",
        preprocessing="test-preprocessing",
    )
    monkeypatch.setattr(
        snapshot_cli, "validate_gallery_release", lambda *_args: {"release_id": "test"}
    )
    monkeypatch.setattr(
        hero_vision_recognition.HeroVisionEngine,
        "from_local_model",
        classmethod(lambda _cls, _path: engine),
    )
    args = SimpleNamespace(
        game_id="synthetic-game",
        final_roster_json=roster_path,
        hero_vision_model_dir=model_dir,
        gallery_manifest=gallery_manifest,
        gallery_dir=tmp_path / "gallery",
    )

    context = snapshot_cli._load_recognition_context(args)

    assert context["engine"] is engine
    assert context["blocker"] is None
    assert context["recognition_contract"]["engine_id"] == "pinned-test-engine"
    assert set(context["recognition_contract"]["model_file_sha256"]) == set(
        hero_vision_recognition.MODEL_FILES
    )


def test_missing_hero_vision_runtime_becomes_explicit_review_blocker(tmp_path, monkeypatch):
    from backend.services.data import hero_vision_recognition

    model_dir = tmp_path / "pinned-model"
    model_dir.mkdir()
    for name in hero_vision_recognition.MODEL_FILES:
        (model_dir / name).write_bytes(b"synthetic pinned file")
    roster_path = tmp_path / "independent-roster.json"
    roster_path.write_text(json.dumps({
        "game_id": "synthetic-game",
        "provenance_type": "independent_final_roster",
        "source_url": "https://example.test/match",
        "teams": {
            "blue": ["A", "B", "C", "D", "E"],
            "red": ["F", "G", "H", "I", "J"],
        },
    }), encoding="utf-8")
    gallery_manifest = tmp_path / "gallery-manifest.json"
    gallery_manifest.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(
        snapshot_cli, "validate_gallery_release", lambda *_args: {"release_id": "test"}
    )
    def no_onnxruntime(_cls, _path):
        raise ModuleNotFoundError("onnxruntime")
    monkeypatch.setattr(
        hero_vision_recognition.HeroVisionEngine,
        "from_local_model",
        classmethod(no_onnxruntime),
    )
    args = SimpleNamespace(
        game_id="synthetic-game",
        final_roster_json=roster_path,
        hero_vision_model_dir=model_dir,
        gallery_manifest=gallery_manifest,
        gallery_dir=tmp_path / "gallery",
    )

    context = snapshot_cli._load_recognition_context(args)

    assert context["engine"] is None
    assert context["blocker"] == "recognition_runtime_unavailable:ModuleNotFoundError"
    assert context["final_rosters"]["blue"] == ["A", "B", "C", "D", "E"]


@pytest.mark.parametrize(
    ("stderr", "stdout", "exit_code", "expected_category", "expected_status"),
    [
        ("ERROR: HTTP Error 429: Too Many Requests SECRET_SENTINEL", "", 1, "rate_limited", 429),
        ("ERROR: HTTP Error 403: Forbidden SECRET_SENTINEL", "", 1, "http_forbidden", 403),
        ("ERROR: [youtube] abc: Video unavailable. This video is private SECRET_SENTINEL", "", 1, "video_unavailable", None),
        ("ERROR: HTTP Error 404: Not Found SECRET_SENTINEL", "", 1, "video_unavailable", 404),
        ("ERROR: HTTP Error 503: Service Unavailable SECRET_SENTINEL", "", 1, "http_error", 503),
        ("ERROR: DNS lookup failed: getaddrinfo failed SECRET_SENTINEL", "", 1, "network_failure", None),
        ("ModuleNotFoundError: No module named 'yt_dlp' SECRET_SENTINEL", "", 1, "extractor_dependency_missing", None),
        ("", "malformed metadata SECRET_SENTINEL", 0, "metadata_parse_failure", None),
    ],
    ids=["rate-limit", "forbidden", "private-video", "not-found", "http-503", "network", "missing-dependency", "invalid-json"],
)
def test_snapshot_scan_cli_reports_safe_metadata_failure_without_retry_or_leak(
    tmp_path, monkeypatch, stderr, stdout, exit_code, expected_category, expected_status
):
    fake_root = tmp_path / "fake-extractor"
    package = fake_root / "yt_dlp"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    args_file = tmp_path / "extractor-args.txt"
    (package / "__main__.py").write_text(
        "import os, sys\n"
        "with open(os.environ['FAKE_YTDLP_ARGS'], 'w', encoding='utf-8') as out:\n"
        "    out.write('\\n'.join(sys.argv[1:]))\n"
        "sys.stdout.write(os.environ.get('FAKE_YTDLP_STDOUT', ''))\n"
        "sys.stderr.write(os.environ.get('FAKE_YTDLP_ERROR', ''))\n"
        "raise SystemExit(int(os.environ.get('FAKE_YTDLP_EXIT', '0')))\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("FAKE_YTDLP_ARGS", str(args_file))
    monkeypatch.setenv("FAKE_YTDLP_ERROR", stderr)
    monkeypatch.setenv("FAKE_YTDLP_STDOUT", stdout)
    monkeypatch.setenv("FAKE_YTDLP_EXIT", str(exit_code))
    python_path = [str(fake_root), str(REPO)]
    if os.environ.get("PYTHONPATH"):
        python_path.append(os.environ["PYTHONPATH"])
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(python_path))

    game_id = "MPLIDS18PL_SYNTHETIC.json::series1::game1::1"
    entry = {
        "game_id": game_id,
        "status": "matched",
        "video_id": "abcdefghijk",
        "vod_url": "https://www.youtube.com/watch?v=abcdefghijk",
        "source_id": "mpl_indonesia",
        "source_payload_sha256": "synthetic-source-hash",
        "layout_id": "test-layout",
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps({
        "version": 3,
        "kind": "exposed_development_capture_manifest",
        "cohort_id": "t2_t3_reset_epoch_20261204",
        "games": [entry],
    }), encoding="utf-8")
    roster_path = tmp_path / "roster-index.json"
    roster_path.write_text(json.dumps({
        "kind": "development_roster_and_vod_projection",
        "cohort_id": "dev-cross-region-20261204",
        "records": [{
            "video_id": entry["video_id"],
            "source_payload_sha256": entry["source_payload_sha256"],
        }],
    }), encoding="utf-8")
    rights_path = tmp_path / "rights.json"
    rights_path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(
        snapshot_cli,
        "load_vod_sources",
        lambda *_args: {"sources": [{
            "source_id": "mpl_indonesia", "channel_id": "approved-channel",
        }]},
    )
    monkeypatch.setattr(snapshot_cli, "require_media_rights", lambda *_args: {})
    args = SimpleNamespace(
        duration_sec=300.0,
        start_sec=0.0,
        recognition_cooldown_sec=1.5,
        manifest=manifest_path,
        game_id=game_id,
        roster_vod_index=roster_path,
        source_registry=tmp_path / "source-registry.json",
        media_rights_file=rights_path,
        profiles=tmp_path / "profiles.json",
        profile_validation_report=tmp_path / "profile-validation.json",
        profile_derivation_report=tmp_path / "profile-derivation.json",
        profile_assets_root=None,
        manual_layout_id=None,
        final_roster_json=None,
        hero_vision_model_dir=None,
        gallery_manifest=None,
        gallery_dir=None,
        hero_icon_dir=None,
        output_dir=tmp_path / "scan-output",
    )

    assert snapshot_cli.run_authorized_vod_scan(args) == 1

    receipt_path = args.output_dir / "nine-hero-snapshot-failure.json"
    receipt_text = receipt_path.read_text("utf-8")
    receipt = json.loads(receipt_text)
    extractor_args = args_file.read_text("utf-8").splitlines()
    assert receipt["failure_category"] == expected_category
    assert receipt["http_status"] == expected_status
    assert receipt["retry_count"] == 0
    assert receipt["retry_count_status"] == "known"
    assert receipt["retry_limit"] == 0
    assert "SECRET_SENTINEL" not in receipt_text
    assert "--ignore-config" in extractor_args
    assert extractor_args[extractor_args.index("--retries") + 1] == "0"
    assert extractor_args[extractor_args.index("--extractor-retries") + 1] == "0"

def test_tracker_adapter_does_not_claim_unknown_slot_content_is_unobstructed():
    class Tracker:
        layout_state = None
        _active_geometry_layout = {"identity_crop_geometry_verified": True}
        _active_slot_mapping = MAPPING
        previous = {slot: object() for slot in LOCKED}
        lock_event_crops = {}
        swap_seen = False
        lock_candidates = {
            slot: {"first_crop": np.full((2, 2, 3), index, dtype=np.uint8)}
            for index, slot in enumerate(LOCKED, start=1)
        }

        def verified_lock_events(self, timestamp_sec, _previous):
            return [{
                "slot": slot,
                "timestamp_sec": 5.0,
                "stable_through_sec": timestamp_sec - 0.5,
                "placeholder_observed": True,
                "final_slot_verified": True,
                "final_artwork_persisted": True,
            } for slot in LOCKED]

        def identity_crops(self, _frame, *, timestamp_sec):
            return {"source_bounds": BOUNDS}

    result, _ = observation_from_tracker(
        Tracker(), np.zeros((80, 220, 3), dtype=np.uint8), 20.0,
        profile_id="test-layout",
    )

    assert result["obstructed_slots"] is None
    assert result["slot_content_status"] == "unknown_pending_identity_recognition"


def test_vod_scan_wrapper_cleans_intermediate_source_frames(tmp_path, monkeypatch):
    args = type("Args", (), {"output_dir": tmp_path / "scan-output"})()
    observed = {}

    def fake_scan(_args, candidate_dir):
        marker = candidate_dir / "candidate.png"
        marker.write_bytes(b"temporary")
        observed["directory"] = candidate_dir
        observed["marker"] = marker
        assert marker.is_file()
        return 23

    monkeypatch.setattr(snapshot_cli, "_run_authorized_vod_scan", fake_scan)

    result = snapshot_cli.run_authorized_vod_scan(args)

    assert result == 23
    assert not observed["directory"].exists()
    assert not list(args.output_dir.iterdir())


def test_authorized_scan_switches_to_late_sampling_after_seven_visible_slots(
    tmp_path, monkeypatch
):
    baseline_path = tmp_path / "baseline.png"
    write_frame(baseline_path)
    profiles_path = tmp_path / "profiles.json"
    profiles_path.write_text(json.dumps({
        "test-layout": {"placeholder_frame": str(baseline_path)},
    }), encoding="utf-8")
    manifest_path = tmp_path / "authorized-manifest.json"
    manifest_path.write_text("{}", encoding="utf-8")
    roster_index_path = tmp_path / "roster-index.json"
    roster_index_path.write_text("{}", encoding="utf-8")
    rights_path = tmp_path / "rights.json"
    rights_path.write_text("{}", encoding="utf-8")
    profile_review_path = tmp_path / "profile-review.json"
    derivation_path = tmp_path / "derivation.json"
    entry = {
        "game_id": "synthetic-authorized-game",
        "video_id": "synthetic-video",
        "vod_url": "https://example.test/synthetic-video",
        "source_id": "synthetic-source",
        "source_payload_sha256": "synthetic-hash",
        "layout_id": "test-layout",
    }
    monkeypatch.setattr(snapshot_cli, "_manifest_entry", lambda *_args: entry)
    monkeypatch.setattr(snapshot_cli, "_validate_manifest_vod_url", lambda *_args: {})
    monkeypatch.setattr(snapshot_cli, "_roster_record", lambda *_args: {})
    monkeypatch.setattr(
        snapshot_cli,
        "load_vod_sources",
        lambda *_args: {"sources": [{"source_id": "synthetic-source",
                                      "channel_id": "synthetic-channel"}]},
    )
    monkeypatch.setattr(snapshot_cli, "require_media_rights", lambda *_args: {})
    monkeypatch.setattr(snapshot_cli, "video_info", lambda *_args, **_kwargs: {
        "id": "synthetic-video",
        "channel_id": "synthetic-channel",
        "duration": 4.0,
        "fps": 30.0,
    })
    monkeypatch.setattr(snapshot_cli, "verify_game_video", lambda *_args: {})
    monkeypatch.setattr(snapshot_cli, "bind_reviewed_crop_geometry", lambda *_args: {})
    monkeypatch.setattr(snapshot_cli, "profile_with_asset_root", lambda profile, _root: profile)
    monkeypatch.setattr(
        snapshot_cli,
        "capture_tracker",
        lambda *_args, **_kwargs: SimpleNamespace(
            observe=lambda *_observe_args: None,
            anchor_frames=0,
            maximum_filled=0,
            swap_seen=False,
        ),
    )
    monkeypatch.setattr(snapshot_cli.shutil, "which", lambda _name: "synthetic-ffmpeg")
    monkeypatch.setattr(
        snapshot_cli,
        "_decode_command",
        lambda _info, start, duration, *, sample_fps: [sample_fps, start, duration],
    )

    def synthetic_frames(command, *, fps, start_sec, use_timestamps):
        sample_fps, start, duration = command
        index = 0
        while start + index / sample_fps < start + duration:
            timestamp = start + index / sample_fps
            yield np.zeros((80, 220, 3), dtype=np.uint8), timestamp
            index += 1

    monkeypatch.setattr(snapshot_cli, "decoded_frames", synthetic_frames)

    def synthetic_observation(_tracker, _frame, timestamp, *, profile_id):
        visible = LOCKED[:7] if timestamp >= 0.5 else []
        return ({
            "timestamp_sec": timestamp,
            "profile_id": profile_id,
            "geometry_validated": False,
            "locked_slots": [],
            "visible_hero_slots": visible,
            "obstructed_slots": None,
            "r5_locked": None,
            "pre_swap_confirmed": False,
        }, {})

    monkeypatch.setattr(snapshot_cli, "observation_from_tracker", synthetic_observation)
    args = SimpleNamespace(
        duration_sec=2.0,
        start_sec=0.0,
        recognition_cooldown_sec=1.5,
        manifest=manifest_path,
        game_id=entry["game_id"],
        roster_vod_index=roster_index_path,
        source_registry=tmp_path / "source-registry.json",
        media_rights_file=rights_path,
        profiles=profiles_path,
        profile_validation_report=profile_review_path,
        profile_derivation_report=derivation_path,
        profile_assets_root=None,
        manual_layout_id=None,
        final_roster_json=None,
        hero_vision_model_dir=None,
        gallery_manifest=None,
        gallery_dir=None,
        hero_icon_dir=None,
        output_dir=tmp_path / "scan-output",
    )

    result = snapshot_cli.run_authorized_vod_scan(args)

    assert result == 1
    report = json.loads((args.output_dir / "nine-hero-snapshot-report.json").read_text("utf-8"))
    windows = report["search"]["evaluated_windows"]
    assert [window["sample_fps"] for window in windows] == [2.0, 8.0, 8.0]
    assert windows[0]["window_end_reason"] == "late_draft_sampling_upshift"
    assert report["sampling"]["late_draft_started_at_sec"] == 0.5
    assert report["search"]["stop_reason"] == "authorized_footage_exhausted"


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



def _write_manifest(tmp_path, rows, *, search=None):
    manifest = tmp_path / "search-frames.json"
    payload = {
        "schema_version": 1,
        "game_id": "synthetic-search-game",
        "source_provenance": SYNTHETIC_PROVENANCE,
        "layout_profile": {"profile_id": "test-layout", "slot_mapping": MAPPING,
                           "slot_bounds": BOUNDS},
        "observations": rows,
    }
    if search is not None:
        payload["search"] = search
    manifest.write_text(json.dumps(payload), encoding="utf-8")
    return manifest


def test_snapshot_cli_extends_search_and_continues_after_rejected_frame(tmp_path):
    rows = []
    for timestamp, changes in (
        (4.5, {"obstructed_slots": ["blue_pick5"]}),
        (10.0, {}),
        (10.5, {}),
    ):
        path = tmp_path / f"frame-{str(timestamp).replace('.', '-')}.png"
        write_frame(path)
        item = observation(timestamp)
        item["frame_path"] = str(path)
        item.update(changes)
        rows.append(item)
    manifest = _write_manifest(tmp_path, rows, search={
        "start_sec": 0.0,
        "initial_window_sec": 5.0,
        "extension_window_sec": 5.0,
        "authorized_end_sec": 11.0,
    })

    result = run_cli(manifest, tmp_path / "out")

    assert result.returncode == 0, result.stderr
    report = json.loads((tmp_path / "out" / "snapshot-report.json").read_text("utf-8"))
    assert report["candidate"]["timestamp_sec"] == 10.5
    assert report["search"]["windows"] == [
        {"start_sec": 0.0, "end_sec": 5.0},
        {"start_sec": 5.0, "end_sec": 10.0},
        {"start_sec": 10.0, "end_sec": 11.0},
    ]
    assert report["search"]["rejected_observation_count"] >= 1
    assert report["search"]["stop_reason"] == "authorized_footage_exhausted"


def test_snapshot_cli_replays_interval_before_verified_r5_lock(tmp_path):
    committed = observation(12.0, r5_locked=True)
    committed["frame_path"] = str(tmp_path / "r5-committed.png")
    committed["r5_state_evidence"] = {
        "status": "verified_committed",
        "evidence_source": "synthetic_tracker_placeholder_and_persistence_state",
        "verified": True,
        "placeholder_observed": True,
        "stable_lock_event": True,
        "hero_art_visible": True,
    }
    write_frame(Path(committed["frame_path"]))
    backward = []
    for timestamp in (9.125, 10.0, 10.5, 11.0, 11.5, 11.875):
        path = tmp_path / f"backward-{str(timestamp).replace('.', '-')}.png"
        write_frame(path)
        item = observation(
            timestamp,
            obstruction=["blue_pick5"] if timestamp == 9.125 else (),
        )
        item["frame_path"] = str(path)
        backward.append(item)
    manifest = _write_manifest(tmp_path, [committed], search={
        "start_sec": 0.0,
        "initial_window_sec": 5.0,
        "extension_window_sec": 5.0,
        "authorized_end_sec": 12.0,
        "backward_search": {
            "start_sec": 9.0,
            "end_sec": 12.0,
            "sample_fps": 8.0,
            "observations": backward,
        },
    })

    result = run_cli(manifest, tmp_path / "out")

    assert result.returncode == 0, result.stderr
    report = json.loads((tmp_path / "out" / "snapshot-report.json").read_text("utf-8"))
    assert report["candidate"]["timestamp_sec"] == 10.5
    assert report["candidate"]["r5_committed"] is False
    assert report["search"]["backward_search"] == {
        "performed": True,
        "start_sec": 9.0,
        "end_sec": 12.0,
        "sample_fps": 8.0,
        "observations_examined": 6,
        "coverage_complete": True,
    }
    assert report["search"]["stop_reason"] == "verified_draft_end_after_backward_search"


def test_snapshot_cli_does_not_claim_r5_end_after_truncated_backward_search(tmp_path):
    committed = observation(12.0, r5_locked=True)
    committed_path = tmp_path / "r5-committed.png"
    write_frame(committed_path)
    committed["frame_path"] = str(committed_path)
    committed["r5_state_evidence"] = {
        "status": "verified_committed",
        "evidence_source": "synthetic_tracker_placeholder_and_persistence_state",
        "verified": True,
        "placeholder_observed": True,
        "stable_lock_event": True,
        "hero_art_visible": True,
    }
    backward = []
    for timestamp in (10.0, 10.5):
        path = tmp_path / f"truncated-backward-{str(timestamp).replace('.', '-')}.png"
        write_frame(path)
        item = observation(timestamp)
        item["frame_path"] = str(path)
        backward.append(item)
    manifest = _write_manifest(tmp_path, [committed], search={
        "start_sec": 0.0,
        "initial_window_sec": 5.0,
        "extension_window_sec": 5.0,
        "authorized_end_sec": 12.0,
        "backward_search": {
            "start_sec": 9.0,
            "end_sec": 12.0,
            "sample_fps": 8.0,
            "observations": backward,
        },
    })

    result = run_cli(manifest, tmp_path / "out")

    assert result.returncode == 0, result.stderr
    report = json.loads((tmp_path / "out" / "snapshot-report.json").read_text("utf-8"))
    assert report["search"]["backward_search"]["coverage_complete"] is False
    assert report["search"]["coverage_complete"] is False
    assert report["search"]["acquisition_error_reason"] == "backward_r5_interval_incomplete"
    assert report["search"]["stop_reason"] == "acquisition_error"


def test_snapshot_cli_does_not_claim_exhaustion_for_truncated_search_window(tmp_path):
    frames = []
    for timestamp in (2.0, 2.5):
        path = tmp_path / f"partial-{str(timestamp).replace('.', '-')}.png"
        write_frame(path)
        item = observation(timestamp)
        item["frame_path"] = str(path)
        item["r5_locked"] = None
        item["r5_state_evidence"] = {"status": "unknown", "verified": False}
        frames.append(item)
    manifest = _write_manifest(tmp_path, frames, search={
        "start_sec": 0.0,
        "initial_window_sec": 5.0,
        "extension_window_sec": 5.0,
        "authorized_end_sec": 5.0,
        "sample_fps": 2.0,
    })

    result = run_cli(manifest, tmp_path / "out")

    assert result.returncode == 1
    report = json.loads((tmp_path / "out" / "snapshot-report.json").read_text("utf-8"))
    assert report["search"]["stop_reason"] == "acquisition_error"
    assert report["search"]["coverage_complete"] is False
    assert report["search"]["acquisition_error_reason"] == "evaluated_frames_end_before_search_boundary"

def test_snapshot_cli_reports_footage_exhaustion_without_claiming_draft_end(tmp_path):
    frames = []
    for timestamp in (2.0, 2.5):
        path = tmp_path / f"unknown-{str(timestamp).replace('.', '-')}.png"
        write_frame(path)
        item = observation(timestamp)
        item["frame_path"] = str(path)
        item["r5_locked"] = None
        item["r5_state_evidence"] = {"status": "unknown", "verified": False}
        frames.append(item)
    manifest = _write_manifest(tmp_path, frames, search={
        "start_sec": 0.0,
        "initial_window_sec": 1.0,
        "extension_window_sec": 1.0,
        "authorized_end_sec": 3.0,
    })

    result = run_cli(manifest, tmp_path / "out")

    assert result.returncode == 1
    report = json.loads((tmp_path / "out" / "snapshot-report.json").read_text("utf-8"))
    assert report["search"]["stop_reason"] == "authorized_footage_exhausted"
    assert report["search"]["verified_draft_end"] is False


# --- #133: adaptive 8 fps stability and per-window backward coverage -------------------

# observation() lock events must follow the fixture's 5.0 s lock time, so synthetic
# time starts at 10.0; the offsets below are the 8 fps cadence (0.125 s apart).
EIGHT_FPS = [10.0 + index / 8 for index in range(9)]


def _layout_profiles():
    return {"test-layout": {"profile_id": "test-layout", "slot_mapping": MAPPING,
                            "slot_bounds": BOUNDS}}


@pytest.mark.parametrize(
    ("span", "first_candidate"),
    [(0.125, 10.125), (0.4, 10.5), (0.5, 10.5), (0.6, 10.625)],
)
def test_stability_span_accumulates_across_adjacent_8_fps_observations(span, first_candidate):
    rows = [observation(timestamp) for timestamp in EIGHT_FPS]

    candidates, metrics = stable_snapshot_candidates(
        rows, _layout_profiles(), minimum_stability_span_sec=span
    )

    assert candidates[0]["timestamp_sec"] == first_candidate
    assert metrics["candidate_count"] == len(candidates)
    selected, _ = select_snapshot_candidate(
        rows, _layout_profiles(), minimum_stability_span_sec=span
    )
    assert selected["timestamp_sec"] == first_candidate


def test_stability_requires_the_full_span_before_any_8_fps_candidate():
    rows = [observation(timestamp) for timestamp in EIGHT_FPS[:4]]  # 0.375s < 0.4s

    candidates, metrics = stable_snapshot_candidates(rows, _layout_profiles())

    assert candidates == []
    assert metrics["rejection_counts"]["insufficient_distinct_temporal_evidence"] == 1


def test_stability_run_restarts_when_slot_evidence_changes():
    rows = [observation(timestamp) for timestamp in EIGHT_FPS]
    for row in rows[4:]:  # 10.5 onward is a new run; 10.0-10.375 never reached 0.4s
        row["slot_signatures"] = {**row["slot_signatures"], "blue_pick1": "changed"}

    candidates, _ = stable_snapshot_candidates(rows, _layout_profiles())

    assert candidates[0]["timestamp_sec"] == 11.0


def test_stability_run_restarts_after_an_ineligible_observation():
    rows = [observation(timestamp) for timestamp in EIGHT_FPS]
    rows[2]["obstructed_slots"] = ["blue_pick1"]  # 10.25 breaks the run; it restarts at 10.375

    candidates, _ = stable_snapshot_candidates(rows, _layout_profiles())

    assert candidates[0]["timestamp_sec"] == 10.875


def test_repeated_timestamp_does_not_extend_the_8_fps_stable_span():
    rows = [observation(timestamp) for timestamp in (10.0, 10.125, 10.25, 10.25, 10.375)]

    candidates, metrics = stable_snapshot_candidates(rows, _layout_profiles())

    assert candidates == []
    assert metrics["rejection_counts"]["duplicate_or_nonmonotonic_timestamp"] == 1


def _scan_with_backward_replay(
    tmp_path, monkeypatch, *, late_fps=8.0, eligible_backward=False,
    truncate_backward_window=None,
):
    """Synthetic scan: 7 visible slots at 0.5s, verified R5 lock at 3.0s, 1s windows.

    The forward pass never sees a nine-hero frame (the marker pixel is only set when the
    decoder replays an earlier range). With eligible_backward, a clear nine-hero state is
    visible to the backward replay from 1.4s to 2.4s, which lies in its second window.
    """
    baseline_path = tmp_path / "baseline.png"
    write_frame(baseline_path)
    profiles_path = tmp_path / "profiles.json"
    profiles_path.write_text(json.dumps({
        "test-layout": {"placeholder_frame": str(baseline_path)},
    }), encoding="utf-8")
    inputs = {}
    for name in ("authorized-manifest", "roster-index", "rights"):
        inputs[name] = tmp_path / f"{name}.json"
        inputs[name].write_text("{}", encoding="utf-8")
    entry = {
        "game_id": "synthetic-authorized-game",
        "video_id": "synthetic-video",
        "vod_url": "https://example.test/synthetic-video",
        "source_id": "synthetic-source",
        "source_payload_sha256": "synthetic-hash",
        "layout_id": "test-layout",
    }
    monkeypatch.setattr(snapshot_cli, "MAX_SCAN_SECONDS", 1.0)
    monkeypatch.setattr(snapshot_cli, "LATE_DRAFT_FPS", late_fps)
    monkeypatch.setattr(snapshot_cli, "_manifest_entry", lambda *_args: entry)
    monkeypatch.setattr(snapshot_cli, "_validate_manifest_vod_url", lambda *_args: {})
    monkeypatch.setattr(snapshot_cli, "_roster_record", lambda *_args: {})
    monkeypatch.setattr(
        snapshot_cli,
        "load_vod_sources",
        lambda *_args: {"sources": [{"source_id": "synthetic-source",
                                      "channel_id": "synthetic-channel"}]},
    )
    monkeypatch.setattr(snapshot_cli, "require_media_rights", lambda *_args: {})
    monkeypatch.setattr(snapshot_cli, "video_info", lambda *_args, **_kwargs: {
        "id": "synthetic-video", "channel_id": "synthetic-channel",
        "duration": 5.0, "fps": 30.0,
    })
    monkeypatch.setattr(snapshot_cli, "verify_game_video", lambda *_args: {})
    monkeypatch.setattr(snapshot_cli, "bind_reviewed_crop_geometry", lambda *_args: {})
    monkeypatch.setattr(snapshot_cli, "profile_with_asset_root", lambda profile, _root: profile)
    monkeypatch.setattr(
        snapshot_cli,
        "capture_tracker",
        lambda *_args, **_kwargs: SimpleNamespace(
            observe=lambda *_observe_args: None,
            anchor_frames=0,
            maximum_filled=0,
            swap_seen=False,
        ),
    )
    monkeypatch.setattr(snapshot_cli.shutil, "which", lambda _name: "synthetic-ffmpeg")
    monkeypatch.setattr(
        snapshot_cli,
        "_decode_command",
        lambda _info, start, duration, *, sample_fps: [sample_fps, start, duration],
    )
    monkeypatch.setattr(snapshot_cli, "_load_recognition_context", lambda _args: {
        "final_rosters": None, "roster_source": None, "gallery_release": None,
        "engine": SimpleNamespace(stats={}),
        "recognition_contract": {"engine_id": "synthetic"}, "blocker": None,
    })
    monkeypatch.setattr(snapshot_cli, "_score_candidate_frame", lambda *_args: ({
        "accepted": True,
        "reason": None,
        "slot_content_status": "synthetic_verified_unobstructed",
        "recognized_identities": {slot: f"Syn {slot}" for slot in LOCKED},
        "r5": {"status": "synthetic"},
        "batches": [],
    }, 0.0, 0.0))

    state = {"high_water": 0.0, "backward_windows": 0}

    def synthetic_frames(command, *, fps, start_sec, use_timestamps):
        sample_fps, start, duration = command
        backward = start < state["high_water"] - 1e-9
        state["high_water"] = max(state["high_water"], start)
        stop = start + duration
        if backward:
            if state["backward_windows"] == truncate_backward_window:
                stop = start + 0.25  # decoder ends well before this window's own end
            state["backward_windows"] += 1
        index = 0
        while start + index / sample_fps < stop:
            frame = np.zeros((80, 220, 3), dtype=np.uint8)
            frame[0, 0, 0] = 255 if backward else 0
            yield frame, start + index / sample_fps
            index += 1

    monkeypatch.setattr(snapshot_cli, "decoded_frames", synthetic_frames)

    def synthetic_observation(_tracker, frame, timestamp, *, profile_id):
        if frame[0, 0, 0] == 255 and eligible_backward and 1.4 <= timestamp <= 2.4:
            row = observation(timestamp)
            row["lock_events"] = [
                {**event, "timestamp_sec": 1.0, "stable_through_sec": timestamp}
                for event in row["lock_events"]
            ]
            return row, {"profile_id": profile_id, "slot_mapping": MAPPING,
                         "slot_bounds": BOUNDS}
        return ({
            "timestamp_sec": timestamp,
            "profile_id": profile_id,
            "geometry_validated": False,
            "locked_slots": [],
            "visible_hero_slots": LOCKED[:7] if timestamp >= 0.5 else [],
            "obstructed_slots": None,
            "r5_locked": True if timestamp >= 3.0 - 1e-9 else None,
            "pre_swap_confirmed": False,
        }, {})

    monkeypatch.setattr(snapshot_cli, "observation_from_tracker", synthetic_observation)
    args = SimpleNamespace(
        duration_sec=1.0,
        start_sec=0.0,
        recognition_cooldown_sec=1.5,
        manifest=inputs["authorized-manifest"],
        game_id=entry["game_id"],
        roster_vod_index=inputs["roster-index"],
        source_registry=tmp_path / "source-registry.json",
        media_rights_file=inputs["rights"],
        profiles=profiles_path,
        profile_validation_report=tmp_path / "profile-review.json",
        profile_derivation_report=tmp_path / "derivation.json",
        profile_assets_root=None,
        manual_layout_id=None,
        final_roster_json=None,
        hero_vision_model_dir=None,
        gallery_manifest=None,
        gallery_dir=None,
        hero_icon_dir=None,
        output_dir=tmp_path / "scan-output",
    )

    result = snapshot_cli.run_authorized_vod_scan(args)

    report = json.loads((args.output_dir / "nine-hero-snapshot-report.json").read_text("utf-8"))
    backward = [
        window for window in report["search"]["evaluated_windows"]
        if window["search_pass"] == "backward_r5_interval"
    ]
    return result, report, backward


@pytest.mark.parametrize("late_fps", [2.0, 8.0])
def test_backward_scan_reaches_a_valid_candidate_in_a_later_window(
    tmp_path, monkeypatch, late_fps
):
    result, report, backward = _scan_with_backward_replay(
        tmp_path, monkeypatch, late_fps=late_fps, eligible_backward=True
    )

    assert result == 0
    assert report["search"]["draft_end_detected_at_sec"] == 3.0
    assert [(w["start_sec"], w["end_sec"], w["window_end_reason"]) for w in backward] == [
        (0.5, 1.5, "pre_r5_interval_exhausted"),
        (1.5, 2.5, "accepted_snapshot"),
    ]
    assert backward[0]["coverage_complete"] is True
    assert 1.5 <= report["candidate"]["timestamp_sec"] <= 2.5
    assert report["search"]["stop_reason"] == "accepted_snapshot"


@pytest.mark.parametrize("late_fps", [2.0, 8.0])
def test_backward_scan_completes_every_window_when_no_candidate_exists(
    tmp_path, monkeypatch, late_fps
):
    result, report, backward = _scan_with_backward_replay(
        tmp_path, monkeypatch, late_fps=late_fps
    )

    assert result == 1
    assert [(w["start_sec"], w["end_sec"]) for w in backward] == [
        (0.5, 1.5), (1.5, 2.5), (2.5, 3.0),
    ]
    assert all(
        w["coverage_complete"] is True and w["window_end_reason"] == "pre_r5_interval_exhausted"
        for w in backward
    )
    assert report["search"]["backward_search"]["completed"] is True
    assert report["search"]["stop_reason"] == "verified_draft_end_after_backward_search"


@pytest.mark.parametrize("truncated_window", [0, 1, 2])
def test_backward_scan_still_rejects_a_truly_truncated_window(
    tmp_path, monkeypatch, truncated_window
):
    result, report, backward = _scan_with_backward_replay(
        tmp_path, monkeypatch, truncate_backward_window=truncated_window
    )

    assert result == 1
    assert len(backward) == truncated_window + 1
    assert all(w["coverage_complete"] is True for w in backward[:-1])
    assert backward[-1]["coverage_complete"] is False
    assert backward[-1]["window_end_reason"] == "acquisition_error"
    assert report["search"]["acquisition_error"]["type"] == "RuntimeError"
    assert report["search"]["backward_search"]["completed"] is False
    assert report["search"]["stop_reason"] == "acquisition_error"
