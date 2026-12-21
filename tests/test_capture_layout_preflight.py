"""Capture CLI behavior for synthetic layout-compatibility observations."""

import json
import hashlib
from pathlib import Path
import sys

import cv2
import numpy as np
import pytest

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


def test_native_progress_is_atomic_before_an_attempt_can_be_killed(monkeypatch, tmp_path):
    output, _ = synthetic_cli(monkeypatch, tmp_path, 1.0)
    initial = list(command.decoded_frames([], fps=60))
    baseline = initial[0][0]

    def interrupted(decoder_command, **kwargs):
        if "fps=" in decoder_command[decoder_command.index("-vf") + 1]:
            yield from initial
            return
        for index in range(301):
            if index == 300:
                progress = json.loads(next((output / "checkpoints").glob("*.json")).read_text())
                assert progress["stage"] == "chronological_attempt_progress"
                assert progress["attempts"][0]["frames_examined"] == 300
                assert progress["performance"]["attempts"][0]["decoded_frames"] == 300
                assert progress["performance"]["attempts"][0]["decoded_image_bytes"] == 36_000_000
                assert progress["accepted"] is False
                raise KeyboardInterrupt
            yield baseline.copy(), index / 60

    monkeypatch.setattr(command, "decoded_frames", interrupted)
    with pytest.raises(KeyboardInterrupt):
        command.main()
    progress = json.loads(next((output / "checkpoints").glob("*.json")).read_text())
    assert progress["performance"]["metadata_wall_seconds"] >= 0
    assert progress["performance"]["preflight_wall_seconds"] >= 0
    assert progress["performance"]["attempts"][0]["identity_wall_seconds"] is None
    assert not (output / "report.json").exists()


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
    checkpoint = json.loads(next((output / "checkpoints").glob("*.json")).read_text())
    assert checkpoint["stage"] == "chronological_attempt_finished"
    assert checkpoint["attempts"][0]["status"] == "abstained"
    assert checkpoint["accepted"] is False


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


def test_interrupt_during_preflight_keeps_metadata_and_technical_checkpoint(
    monkeypatch, tmp_path,
):
    output, _ = synthetic_cli(monkeypatch, tmp_path, 1.0)
    monkeypatch.setattr(command, "video_info", lambda _: {
        "channel_id": "UCMncR-XXNXhMyJELEgCrHlg", "fps": 60,
        "url": "https://example.invalid/?token=PRIVATE_STREAM_SENTINEL",
        "description": "PRIVATE_METADATA_SENTINEL",
    })

    def interrupted_frames(*args, **kwargs):
        raise KeyboardInterrupt
        yield

    monkeypatch.setattr(command, "decoded_frames", interrupted_frames)

    with pytest.raises(KeyboardInterrupt):
        command.main()

    paths = list((output / "checkpoints").glob("*.json"))
    assert len(paths) == 1
    checkpoint_text = paths[0].read_text(encoding="utf-8")
    checkpoint = json.loads(checkpoint_text)
    assert checkpoint["stage"] == "metadata_checked"
    assert checkpoint["technical_signature"]["profile_version"] == "synthetic-v1"
    assert checkpoint["attempts"] == []
    assert checkpoint["accepted"] is False
    assert checkpoint["metadata_status"] == "not_measured"
    assert "PRIVATE_STREAM_SENTINEL" not in checkpoint_text
    assert "PRIVATE_METADATA_SENTINEL" not in checkpoint_text
    assert "picks" not in checkpoint
    assert not (output / "report.json").exists()


@pytest.mark.parametrize("failure", [
    RuntimeError("Private video PRIVATE_METADATA_ERROR_SENTINEL"),
    TimeoutError("https://example.invalid/?token=PRIVATE_METADATA_ERROR_SENTINEL"),
])
def test_metadata_failure_is_checkpointed_without_source_error_payload(
    monkeypatch, tmp_path, failure,
):
    output, decoder_calls = synthetic_cli(monkeypatch, tmp_path, 1.0)

    def failed_metadata(url):
        raise failure

    monkeypatch.setattr(command, "video_info", failed_metadata)

    assert command.main() == 1

    checkpoint_text = next((output / "checkpoints").glob("*.json")).read_text()
    checkpoint = json.loads(checkpoint_text)
    assert checkpoint["stage"] == "metadata_failed"
    assert checkpoint["metadata_status"] == "failed"
    assert checkpoint["technical_signature"]["profile_version"] == "synthetic-v1"
    assert checkpoint["attempts"] == []
    assert checkpoint["layout_preflight"] is None
    assert checkpoint["accepted"] is False
    assert "PRIVATE_METADATA_ERROR_SENTINEL" not in checkpoint_text
    assert "https://" not in checkpoint_text
    assert decoder_calls == []


def test_interrupt_during_decode_keeps_attempt_counters(monkeypatch, tmp_path):
    output, _ = synthetic_cli(monkeypatch, tmp_path, 1.0)
    synthetic_frames = command.decoded_frames

    def interrupted_frames(decoder_command, **kwargs):
        yield from synthetic_frames(decoder_command, **kwargs)
        if "fps=" not in decoder_command[decoder_command.index("-vf") + 1]:
            raise KeyboardInterrupt

    monkeypatch.setattr(command, "decoded_frames", interrupted_frames)

    with pytest.raises(KeyboardInterrupt):
        command.main()

    checkpoint = json.loads(next((output / "checkpoints").glob("*.json")).read_text())
    assert checkpoint["stage"] == "chronological_attempt_finished"
    assert checkpoint["layout_preflight"]["compatible"] is True
    assert checkpoint["technical_signature"]["resolved_layout_sha256"] is not None
    assert checkpoint["attempts"] == [{
        "attempt": 1, "status": "interrupted", "frames_examined": 4,
        "anchor_frames": 4, "maximum_filled": 0, "swap_seen": False,
    }]
    assert checkpoint["accepted"] is False
    assert not (output / "report.json").exists()


def test_decode_timeouts_checkpoint_at_most_three_attempts(monkeypatch, tmp_path):
    output, _ = synthetic_cli(monkeypatch, tmp_path, 1.0)
    synthetic_frames = command.decoded_frames

    def timeout_frames(decoder_command, **kwargs):
        yield from synthetic_frames(decoder_command, **kwargs)
        if "fps=" not in decoder_command[decoder_command.index("-vf") + 1]:
            raise TimeoutError("PRIVATE_SOURCE_ERROR_SENTINEL")

    monkeypatch.setattr(command, "decoded_frames", timeout_frames)

    assert command.main() == 1

    checkpoint_text = next((output / "checkpoints").glob("*.json")).read_text()
    checkpoint = json.loads(checkpoint_text)
    assert checkpoint["stage"] == "chronological_attempt_finished"
    assert checkpoint["accepted"] is False
    assert checkpoint["attempts"] == [{
        "attempt": number, "status": "failed", "failure_type": "TimeoutError",
        "frames_examined": 4, "anchor_frames": 4, "maximum_filled": 0,
        "swap_seen": False,
    } for number in (1, 2, 3)]
    assert "PRIVATE_SOURCE_ERROR_SENTINEL" not in checkpoint_text
    row = json.loads((output / "report.json").read_text())["games"][0]
    assert row["order_complete"] is False
    assert row.get("picks", []) == []


def test_interrupted_checkpoint_replace_preserves_previous_complete_json(
    monkeypatch, tmp_path,
):
    output, _ = synthetic_cli(monkeypatch, tmp_path, 1.0)
    replace = Path.replace
    writes = []

    def interrupted_replace(path, target):
        if Path(target).parent == output / "checkpoints":
            writes.append(target)
            if len(writes) == 2:
                raise KeyboardInterrupt
        return replace(path, target)

    monkeypatch.setattr(Path, "replace", interrupted_replace)

    with pytest.raises(KeyboardInterrupt):
        command.main()

    paths = list((output / "checkpoints").glob("*.json"))
    assert len(paths) == 1
    assert json.loads(paths[0].read_text())["stage"] == "metadata_checked"
    assert not list((output / "checkpoints").glob("*.partial"))
    assert not (output / "report.json").exists()


@pytest.mark.parametrize("evidence_mode", ["crops", "none", "crops_unwritable"])
def test_reciprocal_movement_is_diagnostic_not_verified_lock(monkeypatch, tmp_path, evidence_mode):
    output, _ = synthetic_cli(monkeypatch, tmp_path, 1.0)
    mode = "none" if evidence_mode == "none" else "crops"
    monkeypatch.setattr(sys, "argv", [mode if x == "none" else x for x in sys.argv])
    baseline_path = tmp_path / "empty.jpg"
    empty = np.full((100, 40, 3), 220, np.uint8)
    empty[30:50, 10:30] = 0
    baseline = np.concatenate([empty] * 10, axis=1)
    assert cv2.imwrite(str(baseline_path), baseline)
    if evidence_mode == "crops_unwritable":
        write_image = cv2.imwrite
        monkeypatch.setattr(cv2, "imwrite", lambda path, image: False
                            if "movement" in Path(path).parts else write_image(path, image))
    random = np.random.default_rng(77)
    portraits = [random.integers(0, 180, (100, 40, 3), dtype=np.uint8) for _ in range(9)]
    first = np.concatenate(portraits + [baseline[:, 360:400]], axis=1)
    moved = np.concatenate([portraits[1], portraits[0]] + portraits[2:] + [baseline[:, 360:400]], axis=1)
    monkeypatch.setattr(capture.CompletionTracker, "settled_card_geometry", lambda *_: (False, None))
    preflight_frames = command.decoded_frames

    def frames(decoder_command, **kwargs):
        if "fps=" in decoder_command[decoder_command.index("-vf") + 1]:
            yield from preflight_frames(decoder_command, **kwargs)
        else:
            yield first.copy(), 12.0
            yield first.copy(), 12.2
            yield moved.copy(), 12.4
            raise AssertionError("Chronology must stop after movement rejection")

    monkeypatch.setattr(command, "decoded_frames", frames)
    monkeypatch.setattr(command, "video_info", lambda _: {
        "channel_id": "UCMncR-XXNXhMyJELEgCrHlg", "fps": 60,
        "url": "https://example.invalid/?token=PRIVATE_STREAM_SENTINEL",
        "description": "PRIVATE_METADATA_SENTINEL",
    })

    assert command.main() == 1

    row = json.loads((output / "report.json").read_text())["games"][0]
    assert row["notes"] == "reciprocal_slot_artwork_movement"
    assert row["order_complete"] is False
    assert row["picks"] == [] and row["proposed_picks"] == []
    event = row["detection_diagnostics"]["first_movement_event"]
    assert event["source_time_sec"] == 12.4
    assert event["observation_index"] == 3
    assert event["slots"] == ["blue_pick1", "blue_pick2"]
    assert event["source_frame_sha256"] == hashlib.sha256(moved.tobytes()).hexdigest()
    assert event["lock_geometry_accepted"] is False
    assert event["accepted_lock_proof"] is False
    assert event["history"]["blue_pick1"]["source_time_sec"] == 12.2
    assert event["scores"]["slot_to_other_history"] > .9
    assert event["thresholds"]["cross_similarity_min_exclusive"] == .9
    expected_crops = 2 if evidence_mode == "crops" else 0
    assert len(event["crops"]) == expected_crops
    if expected_crops:
        assert {crop["slot"] for crop in event["crops"]} == {"blue_pick1", "blue_pick2"}
    for crop in event["crops"]:
        path = Path(crop["frame"])
        assert hashlib.sha256(path.read_bytes()).hexdigest() == crop["sha256"]
        assert cv2.imread(str(path)).shape == (64, 40, 3)
    assert len(list(output.rglob("*.jpg"))) == expected_crops
    assert event.get("crop_retention_failed", False) is (evidence_mode == "crops_unwritable")
    checkpoint = json.loads(next((output / "checkpoints").glob("*.json")).read_text())
    assert checkpoint["attempts"][0]["first_movement_event"] == event
    assert checkpoint["accepted"] is False
    assert "PRIVATE_STREAM_SENTINEL" not in json.dumps(event)
    assert "PRIVATE_METADATA_SENTINEL" not in json.dumps(event)
    assert "hero" not in json.dumps(event)
