import hashlib
import json
from pathlib import Path
import subprocess
import sys

import numpy as np
from PIL import Image

from backend.services.data.pick_order_gallery_release import gallery_release_manifest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "backend" / "scripts" / "diagnose_draft_pipeline.py"


def test_public_cli_reports_earliest_gate_and_checks_saved_crop_hashes(tmp_path):
    raw_crop = tmp_path / "slot.png"
    prepared_crop = tmp_path / "slot_prepared.png"
    raw_crop.write_bytes(b"raw-source-crop")
    prepared_crop.write_bytes(b"prepared-crop")
    game = {
        "game_id": "sample::series1::game1::1",
        "video_id": "sample-vod",
        "status": "needs_review",
        "frames_examined": 12,
        "timings_ms": {"decoded_frames": 12, "full_game_wall_ms": 1000},
        "capture_assistance": {"fully_automatic": True, "manual_layout_intervals": []},
        "adaptive_layout": {
            "accepted": True,
            "method": "cached",
            "layout_id": "known-layout",
            "identity_slot_geometry_validated": True,
            "structural_validation_performed": True,
            "slot_mapping_validated": False,
            "chronology_usable": False,
        },
        "identity_crop_debug": {
            "timestamp_sec": 10.5,
            "recognition_engine": "hero_vision_expanded_v1",
            "crops": [{
                "slot": "blue_pick1",
                "raw_frame": str(raw_crop),
                "raw_sha256": hashlib.sha256(raw_crop.read_bytes()).hexdigest(),
                "prepared_frame": str(prepared_crop),
                "prepared_sha256": hashlib.sha256(prepared_crop.read_bytes()).hexdigest(),
            }],
        },
        "recognition_runtime": {"deltas": {"forward_calls": 1}},
        "slot_suggestions": [{"slot": "blue_pick1", "hero": None, "reason": "unrecognized_hero"}],
        "identity_complete": False,
        "lock_events": [{"slot": "blue_pick1", "final_slot_verified": False}],
        "order_complete": False,
        "batch_order_complete": False,
        "chronology_usable": False,
    }
    report_path = tmp_path / "report.json"
    report_path.write_text(json.dumps({"games": [game]}), encoding="utf-8")
    output_path = tmp_path / "diagnostic.json"

    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--report", str(report_path), "--output", str(output_path),
         "--artifact-root", str(tmp_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    result = json.loads(output_path.read_text(encoding="utf-8"))
    row = result["games"][0]
    assert row["stages"]["acquisition"]["status"] == "PASS"
    assert row["stages"]["layout_detection"]["status"] == "PASS"
    assert row["stages"]["structural_mapping"]["status"] == "NEEDS_REVIEW"
    assert row["stages"]["recognition"]["status"] == "NEEDS_REVIEW"
    assert row["stages"]["temporal_chronology"]["status"] == "NEEDS_REVIEW"
    assert row["crop_artifacts"]["status"] == "PASS"
    assert row["crop_artifacts"]["verified_files"] == 2
    assert row["earliest_blocker"] == "structural_mapping"


def test_public_cli_marks_missing_recognition_as_not_tested_when_no_crops_exist(tmp_path):
    report_path = tmp_path / "id_auto.json"
    report_path.write_text(json.dumps({"games": [{
        "game_id": "id::series1::game1::1",
        "video_id": "id-vod",
        "status": "needs_review",
        "notes": "no_observed_complete_transition",
        "detection_diagnostics": {"frames_examined": 200, "maximum_filled": 10},
        "timings_ms": {"decoded_frames": 600},
        "capture_assistance": {"fully_automatic": True, "manual_layout_intervals": []},
        "recognition_runtime": {"deltas": {"forward_calls": 0}},
        "identity_crop_debug": None,
        "slot_suggestions": [],
        "order_complete": False,
    }]}), encoding="utf-8")
    output_path = tmp_path / "diagnostic.json"

    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--report", str(report_path), "--output", str(output_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    row = json.loads(output_path.read_text(encoding="utf-8"))["games"][0]
    assert row["stages"]["layout_detection"]["status"] == "FAIL"
    assert row["stages"]["recognition"]["status"] == "NOT_TESTED"
    assert row["earliest_blocker"] == "layout_detection"


def test_public_cli_refuses_to_overwrite_input_report(tmp_path):
    report_path = tmp_path / "report.json"
    original_report = json.dumps({"games": [{
        "game_id": "preserve::series1::game1::1",
        "video_id": "preserve-vod",
        "status": "needs_review",
    }]})
    report_path.write_text(original_report, encoding="utf-8")

    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--report", str(report_path), "--output", str(report_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode != 0
    assert "output destination collides with an input" in completed.stderr
    assert report_path.read_text(encoding="utf-8") == original_report


def test_public_cli_preflights_all_report_outputs_before_writing(tmp_path):
    report_path = tmp_path / "report.json"
    report_path.write_text(json.dumps({"games": []}), encoding="utf-8")
    output_path = tmp_path / "diagnostic.json"
    markdown_path = output_path.with_suffix(".md")
    markdown_path.write_text("preserve this existing diagnostic", encoding="utf-8")

    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--report", str(report_path), "--output", str(output_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode != 0
    assert "output destination already exists" in completed.stderr
    assert not output_path.exists()
    assert markdown_path.read_text(encoding="utf-8") == "preserve this existing diagnostic"


def test_public_cli_preflights_recognition_contact_sheet_before_replay(tmp_path):
    report_path = tmp_path / "capture.json"
    report_path.write_text(json.dumps({"games": []}), encoding="utf-8")
    gallery = tmp_path / "gallery"
    icons = tmp_path / "icons"
    artifact_root = tmp_path / "artifacts"
    gallery.mkdir()
    icons.mkdir()
    artifact_root.mkdir()
    manifest = tmp_path / "gallery-manifest.json"
    manifest.write_text("{}", encoding="utf-8")
    output_path = tmp_path / "replay.json"
    contact_sheet_path = tmp_path / "replay-contact-sheet.png"
    contact_sheet_path.write_bytes(b"preserve this review sheet")

    completed = subprocess.run(
        [
            sys.executable, str(SCRIPT), "--replay-recognition", "--report", str(report_path),
            "--output", str(output_path), "--artifact-root", str(artifact_root),
            "--gallery-dir", str(gallery), "--gallery-manifest", str(manifest),
            "--hero-icon-dir", str(icons),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode != 0
    assert "output destination already exists" in completed.stderr
    assert not output_path.exists()
    assert contact_sheet_path.read_bytes() == b"preserve this review sheet"


def test_assisted_profile_does_not_block_downstream_stage_diagnosis(tmp_path):
    report_path = tmp_path / "assisted.json"
    report_path.write_text(json.dumps({"games": [{
        "game_id": "assisted::series1::game1::1",
        "video_id": "assisted-vod",
        "status": "needs_review",
        "timings_ms": {"decoded_frames": 10},
        "capture_assistance": {
            "fully_automatic": False,
            "manual_layout_intervals": [{"layout_id": "known-layout", "start_sec": 0}],
        },
        "adaptive_layout": {
            "accepted": True,
            "layout_id": "known-layout",
            "method": "manual_registered_profile",
            "identity_slot_geometry_validated": True,
            "structural_validation_performed": False,
            "slot_mapping_validated": False,
        },
        "recognition_runtime": {"deltas": {"forward_calls": 10}},
        "identity_complete": False,
        "slot_suggestions": [],
        "lock_events": [{"slot": "blue_pick1"}],
        "order_complete": False,
    }]}), encoding="utf-8")
    output_path = tmp_path / "diagnostic.json"

    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "--report", str(report_path), "--output", str(output_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    row = json.loads(output_path.read_text(encoding="utf-8"))["games"][0]
    assert row["stages"]["layout_detection"]["status"] == "NEEDS_REVIEW"
    assert row["earliest_automatic_gap"] == "layout_detection"
    assert row["earliest_blocker"] == "structural_mapping"


def test_recognition_replay_uses_saved_crops_without_scanning_video(tmp_path):
    blue = [f"Blue{i}" for i in range(1, 6)]
    red = [f"Red{i}" for i in range(1, 6)]

    gallery = tmp_path / "gallery"
    crops_dir = tmp_path / "crops"
    hero_icon_dir = tmp_path / "icons"
    crops_dir.mkdir()
    hero_icon_dir.mkdir()
    crop_records = []
    for index, hero in enumerate(blue + red, start=1):
        y, x = np.indices((48, 36))
        image = np.stack((
            (x * (index + 2) + index * 19) % 255,
            (y * (index + 3) + index * 29) % 255,
            ((x + y) * (index + 1) + index * 37) % 255,
        ), axis=2).astype(np.uint8)
        hero_dir = gallery / hero
        hero_dir.mkdir(parents=True)
        reference = hero_dir / f"{hero}.png"
        Image.fromarray(image).save(reference)
        crop = crops_dir / f"{hero}.png"
        Image.fromarray(image).save(crop)
        crop_records.append({
            "slot": f"{'blue' if hero.startswith('Blue') else 'red'}_pick{hero[-1]}",
            "raw_frame": str(crop),
            "raw_sha256": hashlib.sha256(crop.read_bytes()).hexdigest(),
            "raw_shape": [48, 36, 3],
        })

    gallery_manifest = gallery_release_manifest(gallery)
    manifest_path = tmp_path / "gallery-manifest.json"
    manifest_path.write_text(json.dumps(gallery_manifest), encoding="utf-8")
    report_path = tmp_path / "capture.json"
    report_path.write_text(json.dumps({"games": [{
        "game_id": "T.json::series1::game1::1",
        "video_id": "saved-vod-id",
        "provenance": {"gallery_release_id": gallery_manifest["release_id"]},
        "identity_crop_debug": {
            "recognition_engine": "visual_reference_v1",
            "preprocessing": "baseline",
            "timestamp_sec": 42.5,
            "crops": crop_records,
        },
    }]}), encoding="utf-8")
    roster_path = tmp_path / "target-game-roster.json"
    roster_path.write_text(json.dumps({
        "game_id": "T.json::series1::game1::1",
        "blue_picks": blue,
        "red_picks": red,
        "evidence_status": "synthetic_fixture",
    }), encoding="utf-8")
    output_path = tmp_path / "recognition-replay.json"

    completed = subprocess.run(
        [
            sys.executable, str(SCRIPT), "--replay-recognition", "--report", str(report_path),
            "--output", str(output_path), "--artifact-root", str(tmp_path),
            "--roster-json", str(roster_path), "--gallery-dir", str(gallery),
            "--gallery-manifest", str(manifest_path), "--hero-icon-dir", str(hero_icon_dir),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    result = json.loads(output_path.read_text(encoding="utf-8"))
    assert result["mode"] == "saved_crop_recognition_replay"
    assert result["video_decoded"] is False
    assert result["raw_crops_loaded"] == 10
    assert result["identity_accuracy"] == "NOT_TESTED"
    assert result["diagnostic_only"] is True
    contact_sheet = Path(result["contact_sheet"]["path"])
    assert contact_sheet.is_file()
    assert contact_sheet.stat().st_size < 2_000_000
