"""Authorized, bounded nine-hero snapshot extraction for development games."""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import sys
import tempfile
import time

import cv2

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
    MIN_STABILITY_SPAN_SEC,
    plan_snapshot_search_windows,
    search_window_coverage_complete,
    snapshot_search_stop_reason,
    _save_candidate,
    bind_reviewed_crop_geometry,
    observation_from_tracker,
    recognize_nine_hero_snapshot,
    select_snapshot_candidate,
    stable_snapshot_candidates,
    unresolved_seven_batches,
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
LATE_DRAFT_FPS = 8.0
LATE_DRAFT_VISIBLE_THRESHOLD = 7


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


def _decode_command(
    info: dict, start: float, duration: float, *, sample_fps: float = SCAN_FPS
) -> list[str]:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("FFmpeg is required for authorized VOD decoding")
    if not math.isfinite(sample_fps) or sample_fps <= 0:
        raise ValueError("Sample rate must be a positive finite number")
    command = decoder_command(ffmpeg, info["url"], start, duration)
    filter_index = command.index("-vf") + 1
    command[filter_index] = f"fps={sample_fps:g},showinfo"
    return command


def _exact_candidate_crop_digest(candidate: dict, frame, profile: dict) -> str:
    """Key recognition reuse only by exact source pixels and the active slot map."""
    mapping = profile.get("slot_mapping")
    bounds = profile.get("slot_bounds")
    if not isinstance(mapping, dict) or not isinstance(bounds, dict):
        raise ValueError("Candidate profile lacks slot mapping or bounds")
    digest = hashlib.sha256()
    digest.update(str(candidate.get("profile_id")).encode("utf-8"))
    for physical, logical in sorted(mapping.items()):
        if logical == "red_pick5":
            continue
        if physical not in bounds:
            raise ValueError(f"Candidate profile lacks bounds for {physical}")
        x, y, width, height = (int(value) for value in bounds[physical])
        crop = frame[y:y + height, x:x + width]
        if crop.size == 0:
            raise ValueError(f"Candidate crop is empty for {physical}")
        digest.update(physical.encode("utf-8"))
        digest.update(str(crop.shape).encode("ascii"))
        digest.update(crop.tobytes())
    return digest.hexdigest()


def _write_report(path: Path, report: dict) -> None:
    if path.exists():
        raise FileExistsError(f"Refusing to overwrite prior report: {path}")
    path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _load_recognition_context(args) -> dict:
    """Validate optional roster/model inputs before decoding any video frames."""
    context = {
        "final_rosters": None,
        "roster_source": None,
        "engine": None,
        "gallery_release": None,
        "recognition_contract": None,
        "blocker": "independent_final_roster_not_supplied",
    }
    if args.final_roster_json is None:
        return context
    roster_payload = load_json(args.final_roster_json)
    if (
        not isinstance(roster_payload, dict)
        or roster_payload.get("game_id") != args.game_id
        or roster_payload.get("provenance_type") != "independent_final_roster"
        or not isinstance(roster_payload.get("source_url"), str)
        or not roster_payload["source_url"].startswith("https://")
    ):
        raise ValueError("Final roster must be independently sourced and game-bound")
    rosters = roster_payload.get("teams")
    if not isinstance(rosters, dict) or any(
        not isinstance(rosters.get(team), list)
        or len(rosters[team]) != 5
        or len(set(rosters[team])) != 5
        or any(not isinstance(hero, str) or not hero for hero in rosters[team])
        for team in ("blue", "red")
    ):
        raise ValueError("Final roster must contain five unique named heroes per team")
    context.update(
        final_rosters=rosters,
        roster_source={
            "source_url": roster_payload["source_url"],
            "source_name": roster_payload.get("source_name"),
            "source_sha256": hashlib.sha256(args.final_roster_json.read_bytes()).hexdigest(),
        },
        blocker=None,
    )
    if args.hero_vision_model_dir is None or args.gallery_manifest is None:
        context["blocker"] = "pinned_model_or_frozen_gallery_not_configured"
        return context

    from backend.services.data.hero_vision_recognition import HeroVisionEngine, MODEL_FILES

    missing = [
        name for name in MODEL_FILES
        if not (args.hero_vision_model_dir / name).is_file()
    ]
    if missing:
        context["blocker"] = "pinned_model_artifacts_missing:" + ",".join(missing)
        return context
    try:
        gallery_release = validate_gallery_release(args.gallery_dir, args.gallery_manifest)
        engine = HeroVisionEngine.from_local_model(args.hero_vision_model_dir)
    except ImportError as exc:
        context["blocker"] = "recognition_runtime_unavailable:" + type(exc).__name__
        return context
    except (OSError, ValueError) as exc:
        context["blocker"] = "recognition_release_validation_failed:" + type(exc).__name__
        return context
    model_files = {
        name: hashlib.sha256((args.hero_vision_model_dir / name).read_bytes()).hexdigest()
        for name in MODEL_FILES
    }
    context.update(
        engine=engine,
        gallery_release=gallery_release,
        recognition_contract={
            "engine_id": engine.engine_id,
            "model_revision": engine.model_revision,
            "artifact_signature": engine.artifact_signature,
            "model_file_sha256": model_files,
            "preprocessing": engine.preprocessing,
            "gallery_release_id": gallery_release["release_id"],
            "gallery_manifest_sha256": hashlib.sha256(
                args.gallery_manifest.read_bytes()
            ).hexdigest(),
        },
        blocker=None,
    )
    return context


def _score_candidate_frame(candidate, frame, profiles, context, args):
    """Run identity/OOD and roster gates for one already-stable candidate frame."""
    profile = profiles[candidate["profile_id"]]
    mapping = profile["slot_mapping"]
    bounds = profile["slot_bounds"]
    crop_started = time.perf_counter()
    crops = {}
    for physical, logical in mapping.items():
        if logical not in {
            *(f"blue_pick{i}" for i in range(1, 6)),
            *(f"red_pick{i}" for i in range(1, 5)),
        }:
            continue
        x, y, width, height = bounds[physical]
        crops[logical] = frame[y:y + height, x:x + width].copy()
    crop_ms = (time.perf_counter() - crop_started) * 1000
    attempt_started = time.perf_counter()
    recognition = recognize_nine_hero_snapshot(
        crops,
        context["final_rosters"],
        context["engine"],
        gallery_dir=args.gallery_dir,
        hero_icon_dir=args.hero_icon_dir,
        slot_mapping=mapping,
    )
    wall_ms = (time.perf_counter() - attempt_started) * 1000
    return recognition, crop_ms, wall_ms


def _write_scan_failure(args, *, stage: str, category: str, attempt_count: int,
                        retry_count: int | None = None,
                        exception: Exception | None = None) -> dict:
    """Write a redacted receipt without retaining downloader output."""
    video_id = None
    if args.manifest is not None and args.game_id:
        try:
            video_id = _manifest_entry(args.manifest, args.game_id).get("video_id")
        except (OSError, KeyError, TypeError, ValueError):
            pass

    status_code = None
    if exception is not None:
        safe_category = getattr(exception, "failure_code", None)
        if safe_category:
            category = safe_category
            status_code = getattr(exception, "http_status", None)
            retry_count = getattr(exception, "retry_count", retry_count)
        else:
            match = re.search(
                r"\bHTTP(?:\s+Error)?\s+(\d{3})\b", str(exception), re.I
            )
            if match:
                status_code = int(match.group(1))
                category = (
                    "rate_limited" if status_code == 429 else
                    "http_forbidden" if status_code == 403 else
                    "video_unavailable" if status_code == 404 else "http_error"
                )

    report = {
        "schema_version": 1,
        "mode": "bounded_authorized_nine_hero_snapshot_scan",
        "game_id": args.game_id,
        "video_id": video_id,
        "status": "blocked",
        "failed_stage": stage,
        "failure_category": category,
        "http_status": status_code,
        "access_attempt_count": attempt_count,
        "access_attempt_count_semantics": (
            "scanner_adapter_invocations; underlying client requests may differ"
        ),
        "retry_count": retry_count,
        "retry_count_status": "known" if retry_count is not None else "unavailable",
        "retry_limit": 0,
        "retry_policy": (
            "yt_dlp_and_extractor_retries_disabled"
            if stage == "video_metadata_access"
            else "scanner_does_not_retry_this_stage"
        ),
        "exception_type": type(exception).__name__ if exception is not None else None,
        "message_redacted": True,
    }
    path = args.output_dir / "nine-hero-snapshot-failure.json"
    _write_report(path, report)
    print(json.dumps({"status": report["status"], "failure_category": category,
                      "failed_stage": stage, "failure_report": str(path.resolve())},
                     sort_keys=True))
    return report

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
        raise ValueError(f"Initial decode window must be in (0, {MAX_SCAN_SECONDS}] seconds")
    if args.start_sec is None:
        args.start_sec = 0.0
    if args.recognition_cooldown_sec < 0 or not math.isfinite(args.recognition_cooldown_sec):
        raise ValueError("Recognition cooldown must be finite and nonnegative")
    entry = _manifest_entry(args.manifest, args.game_id)
    video_id = entry.get("video_id")
    if video_id in BLOCKED_VIDEO_IDS:
        _write_scan_failure(
            args,
            stage="source_access_preflight",
            category="no_retry_access_denial",
            attempt_count=0,
            retry_count=0,
        )
        return 1
    _validate_manifest_vod_url(entry)
    if not math.isfinite(args.start_sec) or abs(args.start_sec) > 1e-9:
        raise ValueError(
            "Complete snapshot scans must start at 0s to observe early placeholder-to-pick transitions"
        )
    roster_record = _roster_record(args.roster_vod_index, entry)
    source_registry = load_vod_sources(args.source_registry)
    source = next((item for item in source_registry["sources"]
                   if item.get("source_id") == entry.get("source_id")), None)
    if source is None:
        raise ValueError("No registered official source for the selected game")
    rights = require_media_rights(args.media_rights_file, {source["channel_id"]})
    rights_sha256 = hashlib.sha256(args.media_rights_file.read_bytes()).hexdigest()

    metadata_started = time.perf_counter()
    try:
        info = video_info(entry["vod_url"], retries=0)
    except Exception as exc:
        _write_scan_failure(
            args,
            stage="video_metadata_access",
            category=getattr(exc, "failure_code", "metadata_acquisition_failure"),
            attempt_count=1,
            retry_count=getattr(exc, "retry_count", 0),
            exception=exc,
        )
        return 1
    vod_metadata_ms = (time.perf_counter() - metadata_started) * 1000
    if info.get("id") != video_id or info.get("channel_id") != source["channel_id"]:
        _write_scan_failure(
            args,
            stage="video_identity_check",
            category="unverified_video_identity",
            attempt_count=1,
            retry_count=0,
        )
        return 1
    verification_started = time.perf_counter()
    try:
        verified = verify_game_video(
            info, _raw_game_metadata(roster_record, args.game_id), entry, source_registry
        )
    except Exception as exc:
        _write_scan_failure(
            args,
            stage="game_vod_verification",
            category="game_vod_verification_failed",
            attempt_count=1,
            retry_count=0,
            exception=exc,
        )
        return 1
    vod_verification_ms = (time.perf_counter() - verification_started) * 1000
    authorized_end_sec = float(info.get("duration") or 0)
    if not math.isfinite(authorized_end_sec) or authorized_end_sec <= 0:
        _write_scan_failure(
            args,
            stage="video_metadata_access",
            category="authorized_game_duration_unavailable",
            attempt_count=1,
            retry_count=0,
        )
        return 1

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
    cv2.setNumThreads(1)
    runtime = CaptureRuntime()
    tracker = capture_tracker(
        profile,
        baseline,
        None,
        float(info.get("fps") or 30),
        manual_layout_id=args.manual_layout_id,
    )
    recognition_context = _load_recognition_context(args)
    recognition_attempts = []
    accepted_candidate = None
    accepted_recognition = None
    attempted_crop_digests = set()
    last_attempt_by_pass = {}
    profiles: dict[str, dict] = {}
    observations = []
    main_observations = []
    actual_windows = []
    tracker_instances = [tracker]
    scan_exception = None
    first_r5_lock_sec = None
    late_draft_started_sec = None
    late_checkpoint_tracker = None
    late_checkpoint_observation = None
    late_checkpoint_sec = None
    checkpoint_after_b45 = False
    late_sampling_active = False
    backward_search_complete = False
    backward_search = {"performed": False}
    evaluated_timestamps = []
    maximum_visible_art_slots = 0
    maximum_committed_slots = 0
    maximum_recognized_identities = 0
    exact_crop_cache_hits = 0
    scan_frames_dir.mkdir(parents=True, exist_ok=True)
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
        "tracker_observations": 0,
        "recognition_cache_hits": 0,
    }
    started = time.perf_counter()

    def evaluate_frame(frame, timestamp, active_tracker, stream_rows, search_pass, sample_fps):
        nonlocal accepted_candidate, accepted_recognition
        nonlocal maximum_visible_art_slots, maximum_committed_slots
        nonlocal maximum_recognized_identities, exact_crop_cache_hits
        before = time.perf_counter()
        active_tracker.observe(frame, timestamp)
        timings["tracker_observations"] += 1
        timings["tracker_observe_ms"] += (time.perf_counter() - before) * 1000
        before = time.perf_counter()
        try:
            observation, geometry = observation_from_tracker(
                active_tracker, frame, timestamp, profile_id=layout_id
            )
            profile_key = observation["profile_id"]
            if profile_key and geometry.get("slot_bounds"):
                profiles[profile_key] = geometry
            if profile_key not in profiles:
                observation["profile_id"] = None
            observation["sampling_pass"] = search_pass
            observation["sample_fps"] = sample_fps
            if (
                profile_key in profiles
                and not _observation_rejections(observation, profiles[profile_key])
            ):
                path = scan_frames_dir / f"candidate_{len(observations):06d}.png"
                if not cv2.imwrite(str(path), frame, [cv2.IMWRITE_PNG_COMPRESSION, 3]):
                    raise OSError("Unable to preserve a candidate source frame")
                observation["frame_path"] = str(path.resolve())
            else:
                observation["frame_path"] = None
        except (KeyError, TypeError, ValueError):
            observation = {
                "timestamp_sec": float(timestamp),
                "profile_id": None,
                "geometry_validated": False,
                "locked_slots": [],
                "visible_hero_slots": [],
                "obstructed_slots": None,
                "slot_content_status": "unknown_pending_identity_recognition",
                "r5_locked": None,
                "pre_swap_confirmed": False,
                "sampling_pass": search_pass,
                "sample_fps": sample_fps,
                "frame_path": None,
            }
        timings["candidate_state_analysis_ms"] += (time.perf_counter() - before) * 1000
        stream_rows.append(observation)
        observations.append(observation)
        evaluated_timestamps.append(float(timestamp))
        maximum_visible_art_slots = max(
            maximum_visible_art_slots, len(observation.get("visible_hero_slots") or [])
        )
        maximum_committed_slots = max(
            maximum_committed_slots, len(observation.get("locked_slots") or [])
        )
        if len(stream_rows) >= 2 and recognition_context["engine"] is not None:
            lookback = max(
                2, math.ceil(MIN_STABILITY_SPAN_SEC * sample_fps) + 1
            )
            selection_started = time.perf_counter()
            candidate, _ = select_snapshot_candidate(stream_rows[-lookback:], profiles)
            timings["candidate_selection_ms"] += (
                time.perf_counter() - selection_started
            ) * 1000
            if candidate is not None:
                profile_for_candidate = profiles[candidate["profile_id"]]
                crop_digest = _exact_candidate_crop_digest(
                    candidate, frame, profile_for_candidate
                )
                last_attempt = last_attempt_by_pass.get(search_pass, float("-inf"))
                cooldown = (
                    0.0 if search_pass == "backward"
                    else min(args.recognition_cooldown_sec, 0.25)
                    if sample_fps >= LATE_DRAFT_FPS
                    else args.recognition_cooldown_sec
                )
                if crop_digest in attempted_crop_digests:
                    exact_crop_cache_hits += 1
                    timings["recognition_cache_hits"] += 1
                elif timestamp - last_attempt >= cooldown:
                    attempted_crop_digests.add(crop_digest)
                    recognition, crop_ms, recognition_ms = _score_candidate_frame(
                        candidate, frame, profiles, recognition_context, args
                    )
                    timings["source_crop_extraction_ms"] += crop_ms
                    timings["recognition_wall_ms"] += recognition_ms
                    timings["roster_assignment_wall_ms"] += float(
                        recognition.get("roster_assignment_wall_ms", 0.0)
                    )
                    identities = recognition.get("recognized_identities")
                    if isinstance(identities, dict):
                        maximum_recognized_identities = max(
                            maximum_recognized_identities, len(identities)
                        )
                    recognition_attempts.append({
                        "timestamp_sec": float(timestamp),
                        "search_pass": search_pass,
                        "accepted": recognition.get("accepted") is True,
                        "reason": recognition.get("reason"),
                        "slot_content_status": recognition.get("slot_content_status"),
                        "committed_slot_count": len(candidate.get("locked_slots", [])),
                        "visible_art_slot_count": len(candidate.get("visible_hero_slots", [])),
                        "recognized_identity_count": len(identities) if isinstance(identities, dict) else 0,
                        "recognition_contract": recognition_context["recognition_contract"],
                        "recognition": recognition,
                        "source_crop_extraction_ms": round(crop_ms, 3),
                        "runtime_ms": round(recognition_ms, 3),
                    })
                    last_attempt_by_pass[search_pass] = float(timestamp)
                    if recognition.get("accepted") is True:
                        accepted_candidate = candidate
                        accepted_recognition = recognition
        if timings["frames_decoded"] % 30 == 0:
            runtime.sample_memory()
        return observation

    scheduled_windows = plan_snapshot_search_windows(
        0.0, authorized_end_sec, args.duration_sec, MAX_SCAN_SECONDS
    )
    last_main_timestamp = float("-inf")
    draft_end_reached = False
    for planned in scheduled_windows:
        cursor = planned["start_sec"]
        window_end = planned["end_sec"]
        while cursor < window_end and not draft_end_reached and accepted_candidate is None:
            sample_fps = LATE_DRAFT_FPS if late_sampling_active else SCAN_FPS
            segment_start = cursor
            segment_first = None
            segment_last = None
            segment_frames = 0
            upshift_requested = False
            segment_error = None
            command = _decode_command(
                info, segment_start, window_end - segment_start, sample_fps=sample_fps
            )
            frame_iterator = iter(decoded_frames(
                command,
                fps=float(info.get("fps") or 30),
                start_sec=segment_start,
                use_timestamps=True,
            ))
            try:
                while True:
                    decode_started = time.perf_counter()
                    try:
                        frame, timestamp = next(frame_iterator)
                    except StopIteration:
                        break
                    except Exception as exc:
                        segment_error = exc
                        break
                    timings["decoder_wait_ms"] += (time.perf_counter() - decode_started) * 1000
                    timings["frames_decoded"] += 1
                    if timestamp < segment_start - 1e-4 or timestamp >= window_end:
                        continue
                    if timestamp <= last_main_timestamp + 1e-6:
                        continue
                    last_main_timestamp = float(timestamp)
                    if segment_first is None:
                        segment_first = float(timestamp)
                    segment_last = float(timestamp)
                    segment_frames += 1
                    observation = evaluate_frame(
                        frame, timestamp, tracker, main_observations, "forward", sample_fps
                    )
                    if accepted_candidate is not None:
                        break
                    locked = set(observation.get("locked_slots") or [])
                    b45_committed = {"blue_pick4", "blue_pick5"} <= locked
                    if b45_committed and not checkpoint_after_b45:
                        late_checkpoint_tracker = deepcopy(tracker)
                        late_checkpoint_observation = observation
                        late_checkpoint_sec = float(timestamp)
                        checkpoint_after_b45 = True
                    if observation.get("r5_locked") is True:
                        first_r5_lock_sec = float(timestamp)
                        draft_end_reached = True
                        break
                    late_evidence = (
                        len(observation.get("visible_hero_slots") or [])
                        >= LATE_DRAFT_VISIBLE_THRESHOLD or b45_committed
                    )
                    if late_evidence and late_checkpoint_tracker is None:
                        late_checkpoint_tracker = deepcopy(tracker)
                        late_checkpoint_observation = observation
                        late_checkpoint_sec = float(timestamp)
                    if late_evidence and not late_sampling_active:
                        late_sampling_active = True
                        late_draft_started_sec = float(timestamp)
                        upshift_requested = True
                        break
                    if timings["frames_decoded"] % 30 == 0:
                        runtime.sample_memory()
            finally:
                close = getattr(frame_iterator, "close", None)
                if close is not None:
                    close()
            segment_coverage_complete = search_window_coverage_complete(
                segment_start,
                window_end,
                segment_first,
                segment_last,
                sample_fps,
            )
            if (
                segment_error is None
                and not upshift_requested
                and not draft_end_reached
                and accepted_candidate is None
                and not segment_coverage_complete
            ):
                segment_error = RuntimeError(
                    "Forward decoder ended before the requested search-window boundary"
                )
            actual_windows.append({
                "search_pass": "forward",
                "start_sec": segment_start,
                "end_sec": window_end if segment_error is None and not upshift_requested
                and not draft_end_reached and accepted_candidate is None
                else segment_last,
                "sample_fps": sample_fps,
                "frames_evaluated": segment_frames,
                "first_evaluated_timestamp_sec": segment_first,
                "last_evaluated_timestamp_sec": segment_last,
                "coverage_complete": segment_coverage_complete,
                "window_end_reason": (
                    "acquisition_error" if segment_error is not None
                    else "accepted_snapshot" if accepted_candidate is not None
                    else "verified_r5_lock" if draft_end_reached
                    else "late_draft_sampling_upshift" if upshift_requested
                    else "window_exhausted"
                ),
            })
            if segment_error is not None:
                scan_exception = segment_error
                break
            if accepted_candidate is not None or draft_end_reached:
                break
            if upshift_requested:
                if segment_last is None:
                    cursor = window_end
                else:
                    cursor = min(window_end, segment_last + 1e-3)
                continue
            cursor = window_end
        if scan_exception is not None or accepted_candidate is not None or draft_end_reached:
            break

    if first_r5_lock_sec is not None and accepted_candidate is None and scan_exception is None:
        backward_start = late_checkpoint_sec if late_checkpoint_sec is not None else 0.0
        backward_tracker = (
            deepcopy(late_checkpoint_tracker)
            if late_checkpoint_tracker is not None else capture_tracker(
                profile,
                baseline,
                None,
                float(info.get("fps") or 30),
                manual_layout_id=args.manual_layout_id,
            )
        )
        checkpoint_row = late_checkpoint_observation
        if first_r5_lock_sec - backward_start < MIN_STABILITY_SPAN_SEC:
            backward_start = 0.0
            backward_tracker = capture_tracker(
                profile,
                baseline,
                None,
                float(info.get("fps") or 30),
                manual_layout_id=args.manual_layout_id,
            )
            checkpoint_row = None
        if first_r5_lock_sec > backward_start:
            backward_search = {
                "performed": True,
                "start_sec": backward_start,
                "end_sec": first_r5_lock_sec,
                "sample_fps": LATE_DRAFT_FPS,
                "frames_evaluated": 0,
            }
            tracker_instances.append(backward_tracker)
            backward_rows = [checkpoint_row] if checkpoint_row is not None else []
            backward_windows = plan_snapshot_search_windows(
                backward_start,
                first_r5_lock_sec,
                min(MAX_SCAN_SECONDS, first_r5_lock_sec - backward_start),
                MAX_SCAN_SECONDS,
            )
            backward_ok = True
            for planned in backward_windows:
                interval_start = planned["start_sec"]
                interval_end = planned["end_sec"]
                command = _decode_command(
                    info, interval_start, interval_end - interval_start,
                    sample_fps=LATE_DRAFT_FPS,
                )
                frame_iterator = iter(decoded_frames(
                    command,
                    fps=float(info.get("fps") or 30),
                    start_sec=interval_start,
                    use_timestamps=True,
                ))
                interval_frames = 0
                interval_first = None
                interval_last = None
                interval_error = None
                try:
                    while True:
                        decode_started = time.perf_counter()
                        try:
                            frame, timestamp = next(frame_iterator)
                        except StopIteration:
                            break
                        except Exception as exc:
                            interval_error = exc
                            break
                        timings["decoder_wait_ms"] += (time.perf_counter() - decode_started) * 1000
                        timings["frames_decoded"] += 1
                        if timestamp <= backward_start + 1e-6 or timestamp >= first_r5_lock_sec:
                            continue
                        if interval_first is None:
                            interval_first = float(timestamp)
                        interval_last = float(timestamp)
                        interval_frames += 1
                        evaluate_frame(
                            frame, timestamp, backward_tracker, backward_rows,
                            "backward_r5_interval", LATE_DRAFT_FPS,
                        )
                        backward_search["frames_evaluated"] += 1
                        if accepted_candidate is not None:
                            break
                    if interval_error is None and interval_frames == 0:
                        interval_error = RuntimeError(
                            "Backward R5 interval yielded no frames for validation"
                        )
                    interval_coverage_complete = search_window_coverage_complete(
                        interval_start,
                        first_r5_lock_sec,
                        interval_first,
                        interval_last,
                        LATE_DRAFT_FPS,
                    )
                    if (
                        interval_error is None
                        and accepted_candidate is None
                        and not interval_coverage_complete
                    ):
                        interval_error = RuntimeError(
                            "Backward decoder ended before the verified R5 boundary"
                        )
                finally:
                    close = getattr(frame_iterator, "close", None)
                    if close is not None:
                        close()
                actual_windows.append({
                    "search_pass": "backward_r5_interval",
                    "start_sec": interval_start,
                    "end_sec": interval_end if interval_error is None else interval_last,
                    "sample_fps": LATE_DRAFT_FPS,
                    "frames_evaluated": interval_frames,
                    "first_evaluated_timestamp_sec": interval_first,
                    "last_evaluated_timestamp_sec": interval_last,
                    "coverage_complete": interval_coverage_complete,
                    "window_end_reason": (
                        "acquisition_error" if interval_error is not None
                        else "accepted_snapshot" if accepted_candidate is not None
                        else "pre_r5_interval_exhausted"
                    ),
                })
                if interval_error is not None:
                    scan_exception = interval_error
                    backward_ok = False
                    break
                if accepted_candidate is not None:
                    backward_ok = False
                    break
            backward_search_complete = backward_ok and accepted_candidate is None
            backward_search["completed"] = backward_search_complete

    timings["total_scan_ms"] = (time.perf_counter() - started) * 1000
    runtime.sample_memory()
    if not observations and scan_exception is None:
        raise ValueError("Authorized game footage yielded no decodable frames")
    if scan_exception is not None:
        acquisition_error = {
            "type": type(scan_exception).__name__,
            "message_redacted": True,
        }
    else:
        acquisition_error = None
    stop_reason = snapshot_search_stop_reason(
        accepted_snapshot=accepted_candidate is not None,
        verified_draft_end=first_r5_lock_sec is not None,
        backward_search_complete=backward_search_complete,
        authorized_footage_exhausted=(
            first_r5_lock_sec is None and accepted_candidate is None
            and scan_exception is None
        ),
        acquisition_error=scan_exception is not None,
    )
    early_stop_reason = (
        "accepted_nine_hero_snapshot" if accepted_candidate is not None else None
    )
    latest_observations = {}
    for item in observations:
        timestamp_key = round(float(item["timestamp_sec"]), 4)
        existing = latest_observations.get(timestamp_key)
        if existing is None or item.get("sampling_pass") == "backward_r5_interval":
            latest_observations[timestamp_key] = item
    observations = sorted(
        latest_observations.values(), key=lambda item: float(item["timestamp_sec"])
    )
    first_evaluated_timestamp = min(evaluated_timestamps) if evaluated_timestamps else None
    last_evaluated_timestamp = max(evaluated_timestamps) if evaluated_timestamps else None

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
            "scan_start_sec": 0.0,
            "scan_duration_sec": authorized_end_sec,
            "initial_window_sec": args.duration_sec,
            "extension_window_sec": MAX_SCAN_SECONDS,
            "sample_fps": SCAN_FPS,
            "late_draft_sample_fps": LATE_DRAFT_FPS,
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
        timings["candidate_selection_ms"]
        + (time.perf_counter() - selection_started) * 1000, 3
    )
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
    if accepted_recognition is not None:
        draft_reconstruction = {
            "status": "proposed_pending_independent_label",
            "r5": accepted_recognition["r5"],
            "batches": accepted_recognition["batches"],
            "unresolved_slots": [],
            "unresolved_batches": [],
            "commitment_verified": False,
            "chronology_status": accepted_recognition.get(
                "chronology_status", "proposed_until_independent_owner_review"
            ),
        }
    else:
        unresolved_reason = (
            recognition_attempts[-1].get("reason") if recognition_attempts
            else recognition_context.get("blocker")
            or "no_eligible_nine_hero_snapshot_candidate"
        )
        draft_reconstruction = unresolved_seven_batches(str(unresolved_reason))

    report = {
        "schema_version": 1,
        "mode": "bounded_authorized_nine_hero_snapshot_scan",
        "game_id": args.game_id,
        "video_id": video_id,
        "source_url": entry["vod_url"],
        "status": (
            "identities_recognized_chronology_proposed" if accepted_candidate is not None
            else "candidate_needs_review" if chosen is not None
            else "needs_review"
        ),
        "candidate": saved,
        "draft_reconstruction": draft_reconstruction,
        "candidate_count": len(candidates),
        "selection_metrics": selection_metrics,
        "search": {
            "authorized_game_interval": {
                "start_sec": 0.0,
                "end_sec": authorized_end_sec,
            },
            "initial_window_sec": args.duration_sec,
            "extension_window_sec": MAX_SCAN_SECONDS,
            "scheduled_window_count": len(scheduled_windows),
            "evaluated_windows": actual_windows,
            "first_evaluated_timestamp_sec": first_evaluated_timestamp,
            "last_evaluated_timestamp_sec": last_evaluated_timestamp,
            "verified_draft_end": first_r5_lock_sec is not None,
            "draft_end_detected_at_sec": first_r5_lock_sec,
            "backward_search": backward_search,
            "stop_reason": stop_reason,
            "acquisition_error": acquisition_error,
            "observation_counts": {
                "maximum_committed_slots": maximum_committed_slots,
                "maximum_visible_art_slots": maximum_visible_art_slots,
                "maximum_recognized_identities": maximum_recognized_identities,
                "candidate_count": len(candidates),
                "recognition_attempt_count": len(recognition_attempts),
                "exact_crop_cache_hits": exact_crop_cache_hits,
            },
        },
        "recognition_attempts": recognition_attempts,
        "recognition_blocker": recognition_context.get("blocker"),
        "recognition": accepted_recognition,
        "recognition_contract": recognition_context.get("recognition_contract"),
        "recognition_engine_stats": (
            dict(recognition_context["engine"].stats)
            if recognition_context.get("engine") is not None else None
        ),
        "final_roster_source": recognition_context.get("roster_source"),
        "reviewed_crop_geometry_binding": profile_review,
        "runtime_ms": timings,
        "total_pipeline_ms": round((time.perf_counter() - pipeline_started) * 1000, 3),
        "memory": runtime.memory,
        "sampling": {
            "strategy": "coarse_then_adaptive_late_draft_with_pre_r5_replay",
            "coarse_sample_fps": SCAN_FPS,
            "late_sample_fps": LATE_DRAFT_FPS,
            "late_draft_visible_slot_threshold": LATE_DRAFT_VISIBLE_THRESHOLD,
            "late_draft_started_at_sec": late_draft_started_sec,
            "exact_crop_inference_cache": True,
            "early_stop_reason": early_stop_reason,
            "adaptive_sampling_implemented": True,
        },
        "tracker": {
            "frames_examined": timings["tracker_observations"],
            "anchor_frames": sum(item.anchor_frames for item in tracker_instances),
            "maximum_filled_slots": max(
                (item.maximum_filled for item in tracker_instances), default=0
            ),
            "swap_seen": any(item.swap_seen for item in tracker_instances),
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
            "This command processes one identity-verified authorized per-game VOD from its beginning and extends bounded decode windows to the VOD end unless a snapshot is accepted or a verified R5 lock triggers the required backward interval search.",
            "A visible-art slot count is not a semantic portrait or commitment label; Hero Vision and the unchanged commitment gates remain separate.",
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
    parser.add_argument("--start-sec", type=float, default=0.0,
                        help="Must be 0 so early placeholder transitions can be observed")
    parser.add_argument("--duration-sec", type=float, default=300.0,
                        help="Initial decode window; the authorized per-game VOD is searched beyond it")
    parser.add_argument("--manual-layout-id")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--final-roster-json", type=Path)
    parser.add_argument("--hero-vision-model-dir", type=Path)
    parser.add_argument("--gallery-dir", type=Path)
    parser.add_argument("--gallery-manifest", type=Path)
    parser.add_argument("--hero-icon-dir", type=Path)
    parser.add_argument("--recognition-cooldown-sec", type=float, default=1.5)
    args = parser.parse_args(argv)
    try:
        if args.scan_vod:
            required = (
                args.manifest, args.roster_vod_index, args.game_id,
                args.media_rights_file, args.profiles, args.profile_validation_report,
                args.profile_derivation_report,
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
