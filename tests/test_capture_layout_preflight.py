"""Capture CLI behavior for synthetic layout-compatibility observations."""

import json
import sys

import cv2
import numpy as np

import backend.scripts.capture_complete_drafts as command
import backend.services.data.complete_draft as capture


def synthetic_cli(monkeypatch, tmp_path, anchor_score):
    baseline = np.full((100, 400, 3), 220, np.uint8)
    baseline[25:50, 10:20] = 0
    baseline_path = tmp_path / "empty.jpg"
    assert cv2.imwrite(str(baseline_path), baseline)
    slots = {
        f"{team}_pick{pick}": [index / 10, 0, 0.1, 1]
        for index, (team, pick) in enumerate(
            (team, pick) for team in ("blue", "red") for pick in range(1, 6)
        )
    }
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"games": [{
        "game_id": "development-control",
        "video_id": "abcdefghijk",
        "source_id": "mlbb_esports",
        "layout_id": "synthetic",
        "status": "matched",
        "vod_url": "synthetic-media",
        "blue_picks": ["A", "B", "C", "D", "E"],
        "red_picks": ["F", "G", "H", "I", "J"],
    }]}))
    profiles = tmp_path / "profiles.json"
    profiles.write_text(json.dumps({"synthetic": {
        "version": "synthetic-v1",
        "placeholder_frame": str(baseline_path),
        "layout": {"coordinate_space": "normalized", "slots": slots,
                   "completion": {"anchor_threshold": 0.75}},
    }}))
    output = tmp_path / "output"
    monkeypatch.setattr(sys, "argv", ["capture_complete_drafts", "--manifest", str(manifest),
        "--profiles", str(profiles), "--raw-dir", str(tmp_path / "empty-raw"),
        "--output-dir", str(output), "--evidence-mode", "none"])
    monkeypatch.setattr(command.shutil, "which", lambda _: "synthetic-ffmpeg")
    monkeypatch.setattr(command, "video_info", lambda _: {
        "channel_id": "UCMncR-XXNXhMyJELEgCrHlg", "url": "synthetic-stream", "fps": 60,
    })
    monkeypatch.setattr(capture.CompletionTracker, "anchor_score", lambda *_: anchor_score)
    decoder_calls = []

    def frames(decoder_command, **kwargs):
        decoder_calls.append(decoder_command)
        for stamp in (0, 15, 30, 45):
            yield baseline.copy(), stamp

    monkeypatch.setattr(command, "decoded_frames", frames)
    return output, decoder_calls


def test_unknown_profile_abstains_before_full_capture(monkeypatch, tmp_path):
    output, decoder_calls = synthetic_cli(monkeypatch, tmp_path, 0.4)

    assert command.main() == 1

    report = json.loads((output / "report.json").read_text())
    row = report["games"][0]
    assert row["notes"] == "layout_anchor_not_observed"
    assert row["order_complete"] is False
    assert row["picks"] == []
    assert row["proposed_picks"] == []
    assert len(decoder_calls) == 1
    assert row["layout_preflight"]["samples_examined"] == 4
    assert row["layout_preflight"]["anchor_samples"] == 0
    assert row["pipeline_metrics"]["chronological_reconstruction"]["status"] == "not_attempted"
    assert row["pipeline_metrics"]["reconstruction_accuracy"]["status"] == "not_measured"
    assert row["pipeline_metrics"]["automatic_recovery"]["status"] == "not_attempted"
    assert row["pipeline_metrics"]["human_intervention"]["status"] == "not_established_until_recovery_checked"
    assert row["pipeline_metrics"]["automatic_recovery"]["source_vod_recovery_status"] == "not_attempted"
    assert row["pipeline_metrics"]["qualification_compatible"] is False
    assert row["pipeline_metrics"]["recognition_version"] is None
    assert row["pipeline_metrics"]["draft_format_version"] is None
    assert row["pipeline_metrics"]["case_bound_commitment_rule_version"] is None
    signature = row["technical_signature"]
    assert signature["profile_version"] == "synthetic-v1"
    assert signature["recognition_version"] is None
    assert signature["draft_format_version"] is None
    assert signature["commitment_rule_version"] is None
    assert signature["case_bound_commitment_rule_version"] is None
    assert signature["qualification_compatible"] is False
    assert not list(output.rglob("*.jpg"))


def test_compatible_profile_still_requires_complete_draft(monkeypatch, tmp_path):
    output, decoder_calls = synthetic_cli(monkeypatch, tmp_path, 1.0)

    assert command.main() == 1

    row = json.loads((output / "report.json").read_text())["games"][0]
    assert row["notes"] == "no_observed_complete_transition"
    assert row["order_complete"] is False
    assert row["layout_preflight"]["compatible"] is True
    assert row["layout_preflight"]["anchor_samples"] == 3
    assert len(decoder_calls) == 2
    filters = [call[call.index("-vf") + 1] for call in decoder_calls]
    assert filters == ["fps=1/15.0,showinfo", "showinfo"]
    assert row["pipeline_metrics"]["chronological_reconstruction"]["status"] == "abstained"
    assert row["pipeline_metrics"]["draft_window_detection"]["status"] == "not_measured"
    assert row["pipeline_metrics"]["automatic_recovery"]["decode_retries"] == 0


def test_unavailable_frames_are_distinct_from_profile_mismatch(monkeypatch, tmp_path):
    output, _ = synthetic_cli(monkeypatch, tmp_path, 0.4)
    monkeypatch.setattr(command, "decoded_frames", lambda *_, **__: (x for x in ()))
    assert command.main() == 1
    row = json.loads((output / "report.json").read_text())["games"][0]
    assert row["notes"] == "layout_preflight_no_frames"
    assert row["layout_preflight"]["samples_examined"] == 0
    assert row["pipeline_metrics"]["anchor_detection"]["status"] == "unavailable"
    assert row["pipeline_metrics"]["chronological_reconstruction"]["status"] == "not_attempted"
    assert row["order_complete"] is False


def test_wrong_frame_shape_never_claims_compatible_profile(monkeypatch, tmp_path):
    output, _ = synthetic_cli(monkeypatch, tmp_path, 1.0)
    monkeypatch.setattr(command, "decoded_frames", lambda *_, **__: (
        (np.zeros((200, 400, 3), np.uint8), timestamp) for timestamp in (0, 15, 30)
    ))
    assert command.main() == 1
    row = json.loads((output / "report.json").read_text())["games"][0]
    assert row["notes"] == "layout_frame_shape_mismatch"
    assert row["layout_preflight"]["shape_matches"] == 0
    assert row["layout_preflight"]["compatible"] is False
    assert row["pipeline_metrics"]["anchor_detection"]["status"] == "shape_mismatch"
    assert row["order_complete"] is False
