"""Authorized, bounded nine-hero snapshot extraction for development games."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import shutil
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.services.common.file_utils import load_json  # noqa: E402
from backend.services.data.complete_draft import decoded_frames  # noqa: E402
from backend.services.data.complete_draft_identity import (  # noqa: E402
    profile_with_asset_root,
)
from backend.services.data.complete_draft_vod import (  # noqa: E402
    UnverifiedGameVodError,
    decoder_command,
    verify_game_video,
    video_info,
)
from backend.services.data.nine_hero_snapshot import (  # noqa: E402
    _observation_rejections,
    _save_candidate,
    bind_reviewed_crop_geometry,
    observation_from_tracker,
    recognize_nine_hero_snapshot,
    stable_snapshot_candidates,
    main as frame_manifest_main,
)
from backend.services.data.pick_order_media_rights import require_media_rights  # noqa: E402
from backend.services.data.pick_order_gallery_release import validate_gallery_release  # noqa: E402
from backend.services.data.liquipedia_vods import parse_youtube_vod  # noqa: E402
from backend.services.data.vod_sources import load_vod_sources  # noqa: E402
from backend.scripts.capture_complete_drafts import CaptureRuntime, capture_tracker  # noqa: E402

BLOCKED_VIDEO_IDS = {"m2ArfPQQa9Q", "xz9CL6vGkUo", "8nwbWWiMqjM"}
MAX_SCAN_SECONDS = 420
SCAN_FPS = 2.0


def _manifest_entry(manifest_path: Path, game_id: str) -> dict:
    manifest = load_json(manifest_path)
    if (
        not isinstance(manifest, dict)
        or manifest.get("version") != 3
        or manifest.get("kind") != "exposed_development_capture_manifest"
        or manifest.get("cohort_id") != "t2_t3_reset_epoch_20261204"
    ):
        raise ValueError("Expected the authorized existing 30-game development manifest")
    matches = [
        row for row in manifest.get("games", [])
        if isinstance(row, dict) and row.get("game_id") == game_id
    ]
    if len(matches) != 1 or matches[0].get("status") != "matched":
        raise ValueError("Selected game is absent or unmatched in the development manifest")
    return matches[0]


def _validate_manifest_vod_url(entry: dict) -> dict:
    parsed = parse_youtube_vod(entry.get("vod_url"))
    if not isinstance(parsed, dict) or parsed.get("video_id") != entry.get("video_id"):
        raise ValueError("Manifest video ID does not match its YouTube URL")
    return parsed


def _roster_record(index_path: Path, entry: dict) -> dict:
    payload = load_json(index_path)
    if (
        not isinstance(payload, dict)
        or payload.get("kind") != "development_roster_and_vod_projection"
        or payload.get("cohort_id") != "dev-cross-region-20261204"
    ):
        raise ValueError("Roster index is not the existing authorized development cohort")
    source = [
        row for row in payload.get("records", [])
        if row.get("game_key") == entry.get("game_id", "").split(".json::", 1)[0].replace("MPL", "MPL")
        or row.get("video_id") == entry.get("video_id")
    ]
    exact = [row for row in source if row.get("video_id") == entry.get("video_id")]
    if len(exact) != 1:
        raise ValueError("Selected game lacks one exact roster-index association")
    record = exact[0]
    if record.get("source_payload_sha256") != entry.get("source_payload_sha256"):
        raise ValueError("Roster and capture manifest source hashes do not match")
    return record


def _raw_game_metadata(record: dict, game_id: str) -> dict:
    try:
        game_no = int(game_id.rsplit("::", 1)[-1])
    except ValueError:
        game_no = int(record.get("game_number") or 0)
    return {
        "game_id": game_id,
        "game_no": game_no,
        "blue_team_name": record.get("blue_team"),
        "red_team_name": record.get("red_team"),
        "tournament": record.get("tournament"),
        "date": record.get("date"),
    }


def _decode_command(info: dict, start: float, duration: float) -> list[str]:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("FFmpeg is required for bounded VOD decoding")
    command = decoder_command(ffmpeg, info["url"], start, duration)
    filter_index = command.index("-vf") + 1
    command[filter_index] = f"fps={SCAN_FPS:g},showinfo"
    return command


def _write_report(path: Path, report: dict) -> None:
    if path.exists():
        raise FileExistsError(f"Refusing to overwrite prior report: {path}")
    path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def run_authorized_vod_scan(args) -> int:
    """Run the bounded scan with ephemeral candidate-frame storage."""
    args.output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="nine-hero-candidate-frames-", dir=args.output_dir
    ) as temporary_frames:
        return _run_authorized_vod_scan(args, Path(temporary_frames))


def _run_authorized_vod_scan(args, scan_frames_dir: Path) -> int:
    """Stream one rights-cleared cohort game over a strict time window."""
    pipeline_started = time.perf_counter()
    if args.duration_sec <= 0 or args.duration_sec > MAX_SCAN_SECONDS:
        raise ValueError(f"Bounded scan duration must be in (0, {MAX_SCAN_SECONDS}] seconds")
    if args.start_sec < 0:
        raise ValueError("Scan start must be nonnegative")
    if args.max_recognition_candidates < 1 or args.max_recognition_candidates > 60:
        raise ValueError("Recognition candidate limit must be in [1, 60]")
    if args.recognition_cooldown_sec < 0 or not math.isfinite(args.recognition_cooldown_sec):
        raise ValueError("Recognition cooldown must be finite and nonnegative")
    entry = _manifest_entry(args.manifest, args.game_id)
    video_id = entry.get("video_id")
    if video_id in BLOCKED_VIDEO_IDS:
        raise ValueError("This video ID is on the no-retry access-denial list")
    _validate_manifest_vod_url(entry)
    roster_record = _roster_record(args.roster_vod_index, entry)
    source_registry = load_vod_sources(args.source_registry)
    source = next((item for item in source_registry["sources"]
                   if item.get("source_id") == entry.get("source_id")), None)
    if source is None:
        raise ValueError("No registered official source for the selected game")
    rights = require_media_rights(args.media_rights_file, {source["channel_id"]})
    rights_sha256 = hashlib.sha256(args.media_rights_file.read_bytes()).hexdigest()

    metadata_started = time.perf_counter()
    info = video_info(entry["vod_url"])
    vod_metadata_ms = (time.perf_counter() - metadata_started) * 1000
    if info.get("id") != video_id or info.get("channel_id") != source["channel_id"]:
        raise UnverifiedGameVodError("selected VOD ID or official channel did not verify")
    verification_started = time.perf_counter()
    verified = verify_game_video(
        info, _raw_game_metadata(roster_record, args.game_id), entry, source_registry
    )
    vod_verification_ms = (time.perf_counter() - verification_started) * 1000
    if args.start_sec + args.duration_sec >= float(info.get("duration") or 0):
        raise ValueError("Bounded window reaches the VOD end; refusing a possible full-game scan")

    profile_payload = load_json(args.profiles)
    profile_review = bind_reviewed_crop_geometry(
        profile_payload,
        args.profiles,
        args.profile_validation_report,
        args.profile_derivation_report,
    )
    layout_id = entry.get("layout_id")
    profile = profile_payload.get(layout_id)
    if not isinstance(profile, dict):
        raise ValueError(f"No capture profile for {layout_id}")
    profile = profile_with_asset_root(profile, args.profile_assets_root)
    if not profile.get("placeholder_frame"):
        raise ValueError("Capture profile lacks a placeholder reference frame")
    baseline = __import__("cv2").imread(str(profile["placeholder_frame"]))
    if baseline is None:
        raise ValueError("Capture profile placeholder frame is unreadable")
    import cv2

    cv2.setNumThreads(1)
    runtime = CaptureRuntime()
    tracker = capture_tracker(
        profile,
        baseline,
        None,
        float(info.get("fps") or 30),
        manual_layout_id=args.manual_layout_id,
    )
    profiles: dict[str, dict] = {}
    observations = []
    scan_frames_dir.mkdir(parents=True, exist_ok=True)
    command = _decode_command(info, args.start_sec, args.duration_sec)
    frame_iterator = iter(decoded_frames(
        command,
        fps=float(info.get("fps") or 30),
        start_sec=args.start_sec,
        use_timestamps=True,
    ))
    timings = {
        "vod_metadata_ms": round(vod_metadata_ms, 3),
        "vod_verification_ms": round(vod_verification_ms, 3),
        "decoder_wait_ms": 0.0,
        "tracker_observe_ms": 0.0,
        "candidate_state_analysis_ms": 0.0,
        "candidate_selection_ms": 0.0,
        "source_crop_extraction_ms": 0.0,
        "recognition_wall_ms": 0.0,
        "roster_assignment_wall_ms": 0.0,
        "frames_decoded": 0,
    }
    started = time.perf_counter()
    try:
        while True:
            decode_started = time.perf_counter()
            try:
                frame, timestamp = next(frame_iterator)
            except StopIteration:
                break
            timings["decoder_wait_ms"] += (time.perf_counter() - decode_started) * 1000
            timings["frames_decoded"] += 1
            if timestamp < args.start_sec or timestamp >= args.start_sec + args.duration_sec:
                continue
            before = time.perf_counter()
            tracker.observe(frame, timestamp)
            timings["tracker_observe_ms"] += (time.perf_counter() - before) * 1000
            before = time.perf_counter()
            try:
                observation, geometry = observation_from_tracker(
                    tracker, frame, timestamp, profile_id=layout_id
                )
                profile_key = observation["profile_id"]
                if profile_key and geometry.get("slot_bounds"):
                    profiles[profile_key] = geometry
                if profile_key not in profiles:
                    observation["profile_id"] = None
                if (
                    profile_key in profiles
                    and not _observation_rejections(observation, profiles[profile_key])
                ):
                    path = scan_frames_dir / f"candidate_{len(observations):05d}.png"
                    if not cv2.imwrite(str(path), frame, [cv2.IMWRITE_PNG_COMPRESSION, 3]):
                        raise OSError("Unable to preserve a candidate source frame")
                    observation["frame_path"] = str(path.resolve())
                observations.append(observation)
            except (KeyError, TypeError, ValueError):
                observations.append({
                    "timestamp_sec": float(timestamp),
                    "profile_id": None,
                    "geometry_validated": False,
                    "locked_slots": [],
                    "visible_hero_slots": [],
                    "obstructed_slots": None,
                    "slot_content_status": "unknown_pending_identity_recognition",
                    "r5_locked": None,
                    "pre_swap_confirmed": False,
                })
            timings["candidate_state_analysis_ms"] += (time.perf_counter() - before) * 1000
            if timings["frames_decoded"] % 30 == 0:
                runtime.sample_memory()
    finally:
        close = getattr(frame_iterator, "close", None)
        if close is not None:
            close()
    timings["total_scan_ms"] = (time.perf_counter() - started) * 1000
    runtime.sample_memory()

    if not observations:
        raise ValueError("The bounded VOD window yielded no decodable frames")
    frame_manifest = {
        "schema_version": 1,
        "game_id": args.game_id,
        "source_provenance": {
            "video_id": video_id,
            "vod_url": entry["vod_url"],
            "source_id": entry["source_id"],
            "source_kind": entry.get("source_kind"),
            "capture_manifest_sha256": hashlib.sha256(args.manifest.read_bytes()).hexdigest(),
            "roster_index_sha256": hashlib.sha256(args.roster_vod_index.read_bytes()).hexdigest(),
            "source_payload_sha256": entry.get("source_payload_sha256"),
            "media_rights_sha256": rights_sha256,
            "media_rights_scope": rights.get("cohort_scope") or rights.get("allowed_cohort_ids"),
            "reviewed_crop_geometry_binding": profile_review,
            "vod_verification": verified,
            "scan_start_sec": args.start_sec,
            "scan_duration_sec": args.duration_sec,
            "sample_fps": SCAN_FPS,
            "manual_layout_id": args.manual_layout_id,
        },
        "layout_profiles": profiles,
        "observations": [
            {key: value for key, value in item.items() if key != "frame_path"}
            for item in observations
        ],
    }
    frame_manifest_path = args.output_dir / "frame-observations.json"
    frame_manifest_path.write_text(
        json.dumps(frame_manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    selection_started = time.perf_counter()
    candidates, selection_metrics = stable_snapshot_candidates(observations, profiles)
    timings["candidate_selection_ms"] = round(
        (time.perf_counter() - selection_started) * 1000, 3
    )
    recognition_attempts = []
    accepted_candidate = None
    accepted_recognition = None
    final_rosters = None
    roster_source = None
    engine = None
    gallery_release = None
    recognition_contract = None
    if args.final_roster_json:
        roster_payload = load_json(args.final_roster_json)
        if (
            not isinstance(roster_payload, dict)
            or roster_payload.get("game_id") != args.game_id
            or roster_payload.get("provenance_type") != "independent_final_roster"
            or not isinstance(roster_payload.get("source_url"), str)
            or not roster_payload["source_url"].startswith("https://")
        ):
            raise ValueError("Final roster must be independently sourced and game-bound")
        final_rosters = roster_payload.get("teams")
        if args.hero_vision_model_dir is None or args.gallery_manifest is None:
            raise ValueError("Recognition requires the pinned local model and frozen gallery manifest")
        gallery_release = validate_gallery_release(args.gallery_dir, args.gallery_manifest)
        from backend.services.data.hero_vision_recognition import HeroVisionEngine
        engine = HeroVisionEngine.from_local_model(args.hero_vision_model_dir)
        model_files = {
            name: hashlib.sha256((args.hero_vision_model_dir / name).read_bytes()).hexdigest()
            for name in engine.MODEL_FILES
        }
        recognition_contract = {
            "engine_id": engine.engine_id,
            "model_revision": engine.model_revision,
            "artifact_signature": engine.artifact_signature,
            "model_file_sha256": model_files,
            "preprocessing": engine.preprocessing,
            "gallery_release_id": gallery_release["release_id"],
            "gallery_manifest_sha256": hashlib.sha256(
                args.gallery_manifest.read_bytes()
            ).hexdigest(),
        }
        roster_source = {
            "source_url": roster_payload["source_url"],
            "source_name": roster_payload.get("source_name"),
            "source_sha256": hashlib.sha256(args.final_roster_json.read_bytes()).hexdigest(),
        }
        last_attempt_sec = float("-inf")
        for candidate in candidates:
            if len(recognition_attempts) >= args.max_recognition_candidates:
                break
            when = float(candidate["timestamp_sec"])
            if when - last_attempt_sec < args.recognition_cooldown_sec:
                continue
            frame = cv2.imread(candidate["frame_path"], cv2.IMREAD_COLOR)
            if frame is None:
                continue
            profile_for_candidate = profiles[candidate["profile_id"]]
            mapping = profile_for_candidate["slot_mapping"]
            bounds = profile_for_candidate["slot_bounds"]
            crop_started = time.perf_counter()
            crops_by_logical = {}
            for physical, logical in mapping.items():
                if logical not in {
                    *(f"blue_pick{i}" for i in range(1, 6)),
                    *(f"red_pick{i}" for i in range(1, 5)),
                }:
                    continue
                x, y, width, height = bounds[physical]
                crops_by_logical[logical] = frame[y:y + height, x:x + width].copy()
            timings["source_crop_extraction_ms"] += (
                time.perf_counter() - crop_started
            ) * 1000
            attempt_started = time.perf_counter()
            recognition = recognize_nine_hero_snapshot(
                crops_by_logical,
                final_rosters,
                engine,
                gallery_dir=args.gallery_dir,
                hero_icon_dir=args.hero_icon_dir,
                slot_mapping=mapping,
            )
            recognition_elapsed_ms = (time.perf_counter() - attempt_started) * 1000
            recognition_attempts.append({
                "timestamp_sec": when,
                "accepted": recognition.get("accepted") is True,
                "reason": recognition.get("reason"),
                "slot_content_status": recognition.get("slot_content_status"),
                "recognition_contract": recognition_contract,
                "recognition": recognition,
                "runtime_ms": round(recognition_elapsed_ms, 3),
            })
            timings["recognition_wall_ms"] += recognition_elapsed_ms
            timings["roster_assignment_wall_ms"] += float(
                recognition.get("roster_assignment_wall_ms", 0.0)
            )
            last_attempt_sec = when
            if recognition.get("accepted") is True:
                accepted_candidate = candidate
                accepted_recognition = recognition
                break
        if gallery_release is None:
            raise ValueError("Frozen gallery release validation failed")
    runtime.sample_memory()
    chosen = accepted_candidate or (candidates[0] if candidates else None)
    if chosen is not None:
        chosen = {
            **chosen,
            "slot_content_status": (
                accepted_recognition.get("slot_content_status")
                if accepted_recognition is not None
                else "not_certified_identity_recognition_pending_or_rejected"
            ),
        }
    selected_dir = args.output_dir / "selected"
    selected_dir.mkdir(parents=True, exist_ok=True)
    if any(selected_dir.iterdir()):
        raise FileExistsError(f"Refusing to overwrite existing selected evidence: {selected_dir}")
    saved = _save_candidate(chosen, profiles, selected_dir) if chosen else None

    report = {
        "schema_version": 1,
        "mode": "bounded_authorized_nine_hero_snapshot_scan",
        "game_id": args.game_id,
        "video_id": video_id,
        "source_url": entry["vod_url"],
        "status": (
            "candidate_recognized" if accepted_candidate is not None
            else "candidate_needs_review" if chosen is not None
            else "needs_review"
        ),
        "candidate": saved,
        "candidate_count": len(candidates),
        "selection_metrics": selection_metrics,
        "recognition_attempts": recognition_attempts,
        "recognition": accepted_recognition,
        "recognition_contract": recognition_contract,
        "recognition_engine_stats": (
            dict(engine.stats) if engine is not None else None
        ),
        "final_roster_source": roster_source,
        "reviewed_crop_geometry_binding": profile_review,
        "runtime_ms": timings,
        "total_pipeline_ms": round((time.perf_counter() - pipeline_started) * 1000, 3),
        "memory": runtime.memory,
        "tracker": {
            "frames_examined": tracker.frames_examined,
            "anchor_frames": tracker.anchor_frames,
            "maximum_filled_slots": tracker.maximum_filled,
            "swap_seen": tracker.swap_seen,
        },
        "capture_mode": {
            "fully_automatic": args.manual_layout_id is None,
            "manual_layout_id": args.manual_layout_id,
            "layout_registry_profile": layout_id,
        },
        "limitations": [
            "Identity recognition and slot commitment remain separate decisions.",
            "The tracker does not classify portrait semantics; slot content remains unknown until the existing nine-identity gate accepts it.",
            "A rejected recognition attempt stays a review candidate; later bounded candidates are tried subject to the configured cooldown.",
            "Only the selected original full-resolution frame is retained; intermediate candidate source frames are temporary.",
            "R5 is roster-inferred only after four accepted red identities and an independent five-hero final roster.",
            "Proposed batches are development evidence until manually compared with independent chronology labels.",
            "This command processes only the declared bounded window and does not access any blocked video IDs.",
        ],
    }
    _write_report(args.output_dir / "nine-hero-snapshot-report.json", report)
    print(json.dumps({
        "status": report["status"],
        "game_id": args.game_id,
        "frames_decoded": timings["frames_decoded"],
        "candidate_count": len(candidates),
        "report": str((args.output_dir / "nine-hero-snapshot-report.json").resolve()),
    }, sort_keys=True))
    return 0 if accepted_candidate is not None else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frames-manifest", type=Path,
                        help="Replay/test local frame observations through the public selector")
    parser.add_argument("--scan-vod", action="store_true",
                        help="Run one rights-verified bounded scan from the existing development cohort")
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--roster-vod-index", type=Path)
    parser.add_argument("--game-id")
    parser.add_argument("--media-rights-file", type=Path)
    parser.add_argument("--source-registry", type=Path, default=ROOT / "backend/data/vod_sources.json")
    parser.add_argument("--profiles", type=Path)
    parser.add_argument("--profile-validation-report", type=Path)
    parser.add_argument("--profile-derivation-report", type=Path)
    parser.add_argument("--profile-assets-root", type=Path)
    parser.add_argument("--start-sec", type=float)
    parser.add_argument("--duration-sec", type=float, default=300.0)
    parser.add_argument("--manual-layout-id")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--final-roster-json", type=Path)
    parser.add_argument("--hero-vision-model-dir", type=Path)
    parser.add_argument("--gallery-dir", type=Path)
    parser.add_argument("--gallery-manifest", type=Path)
    parser.add_argument("--hero-icon-dir", type=Path)
    parser.add_argument("--recognition-cooldown-sec", type=float, default=1.5)
    parser.add_argument("--max-recognition-candidates", type=int, default=60)
    args = parser.parse_args(argv)
    try:
        if args.scan_vod:
            required = (
                args.manifest, args.roster_vod_index, args.game_id,
                args.media_rights_file, args.profiles, args.profile_validation_report,
                args.profile_derivation_report, args.start_sec,
            )
            if any(value is None for value in required):
                parser.error("--scan-vod requires manifest, roster index, game ID, rights, profiles, and start time")
            if args.output_dir.exists() and any(args.output_dir.iterdir()):
                parser.error("Output directory must be new or empty")
            args.output_dir.mkdir(parents=True, exist_ok=True)
            return run_authorized_vod_scan(args)
        if args.frames_manifest is None:
            parser.error("Use --frames-manifest or --scan-vod")
        return frame_manifest_main([
            "--frames-manifest", str(args.frames_manifest),
            "--output-dir", str(args.output_dir),
        ])
    except (OSError, KeyError, TypeError, ValueError, RuntimeError, UnverifiedGameVodError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
