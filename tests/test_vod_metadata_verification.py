"""Metadata verifier behavior through its public CLI, using synthetic source records."""

import json
import subprocess
import sys

import pytest

from backend.scripts.verify_pick_order_holdout_vods import main
from backend.services.data.complete_draft_vod import video_info


def test_capture_metadata_timeout_has_a_safe_typed_failure(monkeypatch, capsys):
    def timed_out(*args, **kwargs):
        raise subprocess.TimeoutExpired(
            ["synthetic", "https://example.invalid/?token=SECRET_SENTINEL"],
            60, output=b"SECRET_SENTINEL", stderr=b"SECRET_SENTINEL",
        )

    monkeypatch.setattr(subprocess, "run", timed_out)

    with pytest.raises(RuntimeError) as caught:
        video_info("https://example.invalid/?token=SECRET_SENTINEL")

    assert caught.value.failure_code == "metadata_timeout"
    assert type(caught.value).__name__ == "VideoMetadataError"
    assert str(caught.value) == "Video metadata failed (metadata_timeout)"
    assert "SECRET_SENTINEL" not in str(caught.value) + repr(caught.value)
    assert caught.value.__suppress_context__ is True
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize(("diagnostic", "failure_code"), [
    (b"ERROR: Private video. SECRET_SENTINEL", "private_video"),
    ("ERROR: Video has been removed by the uploader SECRET_SENTINEL", "removed_video"),
    ("ERROR: Video unavailable SECRET_SENTINEL", "unavailable_video"),
    (b"ERROR: getaddrinfo failed SECRET_SENTINEL", "dns_failure"),
    ("ERROR: Connection reset by peer SECRET_SENTINEL", "network_failure"),
    ("ERROR: Read timed out SECRET_SENTINEL", "metadata_timeout"),
    ("ERROR: HTTP Error 403: Forbidden SECRET_SENTINEL", "http_forbidden"),
    ("ERROR: unexpected extractor response SECRET_SENTINEL", "unknown_metadata_failure"),
])
def test_capture_metadata_process_failure_preserves_only_a_safe_category(
    monkeypatch, capsys, diagnostic, failure_code,
):
    def failed(*args, **kwargs):
        raise subprocess.CalledProcessError(
            1, ["synthetic", "https://example.invalid/?token=SECRET_SENTINEL"],
            output=b"SECRET_SENTINEL", stderr=diagnostic,
        )

    monkeypatch.setattr(subprocess, "run", failed)

    with pytest.raises(RuntimeError) as caught:
        video_info("https://example.invalid/?token=SECRET_SENTINEL")

    assert caught.value.failure_code == failure_code
    assert str(caught.value) == f"Video metadata failed ({failure_code})"
    assert "SECRET_SENTINEL" not in str(caught.value) + repr(caught.value)
    assert caught.value.__suppress_context__ is True
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize(("payload", "failure_code"), [
    (b"SECRET_SENTINEL", "invalid_metadata_json"),
    (b"\xffSECRET_SENTINEL", "invalid_metadata_response"),
    (b"[]", "invalid_metadata_response"),
    (b"null", "invalid_metadata_response"),
    (b"{}", "invalid_metadata_response"),
    (b'"SECRET_SENTINEL"', "invalid_metadata_response"),
])
def test_capture_metadata_rejects_invalid_response_without_payload_leakage(
    monkeypatch, capsys, payload, failure_code,
):
    monkeypatch.setattr(
        subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess(
            ["synthetic"], 0, stdout=payload, stderr=b"SECRET_SENTINEL",
        ),
    )

    with pytest.raises(RuntimeError) as caught:
        video_info("https://example.invalid/?token=SECRET_SENTINEL")

    assert caught.value.failure_code == failure_code
    assert "SECRET_SENTINEL" not in str(caught.value) + repr(caught.value)
    assert capsys.readouterr() == ("", "")


def test_capture_metadata_keeps_valid_response_available_to_callers(monkeypatch):
    metadata = {"id": "abcdefghijk", "channel_id": "approved", "fps": 30}
    monkeypatch.setattr(
        subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess(
            ["synthetic"], 0, stdout=json.dumps(metadata).encode(),
        ),
    )

    assert video_info("https://example.invalid/synthetic") == metadata


def test_capture_cli_reports_metadata_category_without_source_text(
    tmp_path, monkeypatch, capsys,
):
    import backend.scripts.capture_complete_drafts as capture

    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"games": [{
        "game_id": "synthetic", "status": "matched", "layout_id": "test",
        "video_id": "abcdefghijk", "source_id": "mpl_indonesia",
        "vod_url": "https://example.invalid/?token=SECRET_SENTINEL",
        "blue_picks": ["A", "B", "C", "D", "E"],
        "red_picks": ["F", "G", "H", "I", "J"],
    }]}), encoding="utf-8")
    profiles = tmp_path / "profiles.json"
    profiles.write_text('{"test": {}}', encoding="utf-8")
    raw = tmp_path / "raw"
    raw.mkdir()
    output = tmp_path / "output"
    monkeypatch.setattr(capture.shutil, "which", lambda _: "ffmpeg")
    monkeypatch.setattr(sys, "argv", [
        "capture", "--manifest", str(manifest), "--profiles", str(profiles),
        "--raw-dir", str(raw), "--output-dir", str(output),
        "--evidence-mode", "none",
    ])

    def failed_metadata(*args, **kwargs):
        raise subprocess.CalledProcessError(
            1, ["synthetic"], stderr="Private video SECRET_SENTINEL",
        )

    monkeypatch.setattr(subprocess, "run", failed_metadata)

    assert capture.main() == 1

    emitted = (output / "report.json").read_text(encoding="utf-8")
    row = json.loads(emitted)["games"][0]
    assert row["metadata_failure"] == "private_video"
    assert row["order_complete"] is False
    assert not row.get("picks")
    assert "SECRET_SENTINEL" not in emitted + capsys.readouterr().out


def _inputs(tmp_path, monkeypatch, metadata_fixture=None):
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "synthetic.json").write_text(json.dumps({
        "tournament": "M7", "pagename": "M7_World_Championship/Knockout_Stage",
        "series": [{
            "date": "2026-01-18 07:00:00", "blue_team_name": "Aurora Gaming PH",
            "red_team_name": "Alter Ego", "games": [{
                "game_no": 1, "liquipedia_match_id": "synthetic-match",
                "liquipedia_game_id": 1, "blue_team": [], "red_team": [],
            }],
        }],
    }), encoding="utf-8")
    holdout = tmp_path / "manifest.json"
    holdout.write_text(json.dumps({"version": 1, "games": [{
        "game_id": "synthetic.json::series1::game1::1", "video_id": "abcdefghijk",
        "source_id": "mlbb_esports", "source_kind": "per_game",
    }]}), encoding="utf-8")
    output = tmp_path / "verification.json"
    args = ["verify_pick_order_holdout_vods", "--holdout", str(holdout),
            "--raw-dir", str(raw), "--output", str(output)]
    if metadata_fixture is not None:
        fixture = tmp_path / "metadata.json"
        fixture.write_text(json.dumps(metadata_fixture), encoding="utf-8")
        args.extend(["--metadata-fixture", str(fixture)])
    monkeypatch.setattr(sys, "argv", args)
    return output


def test_missing_metadata_does_not_claim_an_uploader_or_video_mismatch(
    tmp_path, monkeypatch,
):
    output = _inputs(tmp_path, monkeypatch, {})

    assert main() == 1

    row = json.loads(output.read_text(encoding="utf-8"))["games"][0]
    assert row["verified"] is False
    assert row["rejection_reasons"] == ["video_metadata_unavailable"]
    assert row["channel_id"] is None
    assert row["candidate_details"] is None


def test_private_video_failure_is_reported_without_source_error_text(
    tmp_path, monkeypatch, capsys,
):
    output = _inputs(tmp_path, monkeypatch)
    source_error = (
        "ERROR: [youtube] abcdefghijk: Private video. "
        "https://example.invalid/?token=PRIVATE_SECRET_SENTINEL"
    )

    def failed_metadata(*args, **kwargs):
        raise subprocess.CalledProcessError(1, ["synthetic"], stderr=source_error)

    monkeypatch.setattr(subprocess, "run", failed_metadata)

    assert main() == 1

    emitted = output.read_text(encoding="utf-8")
    row = json.loads(emitted)["games"][0]
    assert row["rejection_reasons"] == ["video_metadata_unavailable"]
    assert row["metadata_failure"] == "private_video"
    assert row["verified"] is False
    assert "PRIVATE_SECRET_SENTINEL" not in emitted + capsys.readouterr().out


@pytest.mark.parametrize(("source_error", "failure_code"), [
    (subprocess.TimeoutExpired(["synthetic"], 60), "metadata_timeout"),
    (json.JSONDecodeError("invalid", "SECRET_PAYLOAD_SENTINEL", 0), "invalid_metadata_json"),
    (subprocess.CalledProcessError(1, ["synthetic"], stderr=b"getaddrinfo failed"), "dns_failure"),
    (subprocess.CalledProcessError(1, ["synthetic"], stderr="HTTP Error 429: Too Many Requests"), "rate_limited"),
    (subprocess.CalledProcessError(1, ["synthetic"], stderr="Sign in to confirm you are not a bot"), "access_restricted"),
    (subprocess.CalledProcessError(1, ["synthetic"], stderr="Video has been removed by the uploader"), "removed_video"),
    (subprocess.CalledProcessError(1, ["synthetic"], stderr="SECRET_PAYLOAD_SENTINEL"), "unknown_metadata_failure"),
])
def test_cli_keeps_source_failure_categories_without_false_mismatch_codes(
    tmp_path, monkeypatch, capsys, source_error, failure_code,
):
    output = _inputs(tmp_path, monkeypatch)

    def failed_metadata(*args, **kwargs):
        raise source_error

    monkeypatch.setattr(subprocess, "run", failed_metadata)

    assert main() == 1

    emitted = output.read_text(encoding="utf-8")
    row = json.loads(emitted)["games"][0]
    assert row["rejection_reasons"] == ["video_metadata_unavailable"]
    assert row["metadata_failure"] == failure_code
    assert row["verified"] is False
    assert "SECRET_PAYLOAD_SENTINEL" not in emitted + capsys.readouterr().out


def test_shared_media_verifier_preserves_specific_failure_and_original_link():
    from backend.services.data.liquipedia_vods import verify_manifest_media

    manifest = {"games": [{
        "game_id": "synthetic", "status": "matched", "video_id": "abcdefghijk",
        "vod_url": "https://youtu.be/abcdefghijk", "source_id": "official",
        "provenance": "liquipedia_game_vod",
    }]}
    registry = {"sources": [{"source_id": "official", "channel_id": "approved"}]}

    def failed_metadata(url):
        raise RuntimeError("Private video https://example.invalid/?token=SECRET_SENTINEL")

    result = verify_manifest_media(manifest, registry, failed_metadata)

    row = result["games"][0]
    assert row["status"] == "needs_review"
    assert row["availability"] == "unavailable"
    assert row["metadata_failure"] == "private_video"
    assert row["vod_url"] == "https://youtu.be/abcdefghijk"
    assert row["provenance"] == "liquipedia_game_vod"
    assert "SECRET_SENTINEL" not in json.dumps(result)
    assert manifest["games"][0]["status"] == "matched"


@pytest.mark.parametrize("metadata", [{}, None, []])
def test_shared_media_verifier_does_not_infer_mismatch_from_absent_metadata(metadata):
    from backend.services.data.liquipedia_vods import verify_manifest_media

    manifest = {"games": [{
        "game_id": "synthetic", "status": "matched", "video_id": "abcdefghijk",
        "vod_url": "https://youtu.be/abcdefghijk", "source_id": "official",
        "provenance": "liquipedia_game_vod",
    }]}
    registry = {"sources": [{"source_id": "official", "channel_id": "approved"}]}

    row = verify_manifest_media(
        manifest, registry, lambda _: metadata,
    )["games"][0]

    assert row["status"] == "needs_review"
    assert row["availability"] == "unavailable"
    assert row["metadata_failure"] == "missing_metadata"
    assert "mismatch" not in row["reason"].casefold()
    assert row["video_id"] == "abcdefghijk"
    assert row["vod_url"] == "https://youtu.be/abcdefghijk"
    assert row["provenance"] == "liquipedia_game_vod"


@pytest.mark.parametrize(("field", "value", "expected_reason"), [
    ("channel_id", "UC-unofficial", "wrong_uploader"),
    ("id", "ABCDEFGHIJK", "wrong_video_id"),
    ("title", "M7 RORA vs AE Game 2", "game_number_mismatch"),
])
def test_available_metadata_still_rejects_genuine_mismatches(
    tmp_path, monkeypatch, field, value, expected_reason,
):
    metadata = {
        "id": "abcdefghijk", "channel_id": "UCMncR-XXNXhMyJELEgCrHlg",
        "title": "M7 RORA vs AE Game 1", "description": "M7 World Championship",
        "duration": 2400, "upload_date": "20260118",
    }
    metadata[field] = value
    output = _inputs(tmp_path, monkeypatch, {"abcdefghijk": metadata})

    assert main() == 1

    row = json.loads(output.read_text(encoding="utf-8"))["games"][0]
    assert expected_reason in row["rejection_reasons"]
    assert row["metadata_failure"] is None
    assert row["verified"] is False


def test_valid_fixture_remains_unverified_and_expected_video_id_is_preserved(
    tmp_path, monkeypatch,
):
    output = _inputs(tmp_path, monkeypatch, {"abcdefghijk": {
        "id": "abcdefghijk", "channel_id": "UCMncR-XXNXhMyJELEgCrHlg",
        "title": "M7 RORA vs AE Game 1", "description": "M7 World Championship",
        "duration": 2400, "upload_date": "20260118",
    }})

    assert main() == 1

    row = json.loads(output.read_text(encoding="utf-8"))["games"][0]
    assert row["rejection_reasons"] == []
    assert row["verification_mode"] == "fixture"
    assert row["verified"] is False
    assert row["video_id"] == "abcdefghijk"
