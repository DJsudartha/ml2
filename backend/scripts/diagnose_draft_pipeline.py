"""Replay saved capture reports into a stage-by-stage diagnostic matrix.

Report mode reads serialized outputs and may hash-check crop artifacts.
Recognition mode reads only hash-verified saved crops plus explicitly supplied
local roster, gallery, and model artifacts. Neither mode opens or downloads VODs.
"""

import argparse
import hashlib
import json
from pathlib import Path
import sys
import textwrap
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


STAGE_ORDER = (
    "acquisition",
    "layout_detection",
    "structural_mapping",
    "recognition",
    "temporal_chronology",
)
ALLOWED_STATUSES = {"PASS", "FAIL", "NEEDS_REVIEW", "NOT_TESTED"}


def _read_capture_rows(path):
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, dict) and isinstance(payload.get("games"), list):
        return payload["games"]
    if isinstance(payload, dict) and payload.get("game_id"):
        return [payload]
    raise ValueError(f"{path}: expected a capture report with a games list")


def _preflight_new_outputs(output_paths, source_paths):
    """Refuse collisions and pre-existing destinations before writing any output."""
    outputs = [Path(path).resolve() for path in output_paths]
    if len(set(outputs)) != len(outputs):
        raise ValueError("output destinations resolve to the same path")

    sources = {Path(path).resolve() for path in source_paths if path is not None}
    for output in outputs:
        if output in sources:
            raise ValueError(f"output destination collides with an input: {output}")
        if output.exists() or output.is_symlink():
            raise FileExistsError(f"output destination already exists: {output}")


def _hash_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _artifact_file_check(raw_path, expected_sha256, artifact_root):
    if not raw_path or not expected_sha256:
        return None, "path_or_sha256_missing", None
    path = Path(raw_path).resolve()
    try:
        path.relative_to(artifact_root)
    except ValueError:
        return path, "outside_artifact_root", None
    if not path.is_file():
        return path, "file_missing", None
    actual = _hash_file(path)
    if actual != expected_sha256:
        return path, "hash_mismatch", actual
    return path, None, actual


def _verify_artifacts(game, artifact_root):
    records = []
    debug = game.get("identity_crop_debug") or {}
    for crop in debug.get("crops", []):
        for path_key, hash_key, kind in (
            ("raw_frame", "raw_sha256", "raw_crop"),
            ("prepared_frame", "prepared_sha256", "prepared_crop"),
        ):
            if crop.get(path_key) or crop.get(hash_key):
                records.append({
                    "path": crop.get(path_key),
                    "expected_sha256": crop.get(hash_key),
                    "kind": kind,
                    "slot": crop.get("slot"),
                })
    for crop in game.get("review_crops", []):
        if crop.get("frame") or crop.get("sha256"):
            records.append({
                "path": crop.get("frame"),
                "expected_sha256": crop.get("sha256"),
                "kind": "review_crop",
                "slot": crop.get("slot"),
            })

    if not records:
        return {
            "status": "NOT_TESTED",
            "checked_files": 0,
            "verified_files": 0,
            "problems": [],
        }

    root = artifact_root.resolve()
    verified = 0
    problems = []
    for record in records:
        _, reason, actual = _artifact_file_check(
            record.get("path"), record.get("expected_sha256"), root
        )
        if reason:
            problem = {**record, "reason": reason}
            if actual:
                problem["actual_sha256"] = actual
            problems.append(problem)
            continue
        verified += 1

    return {
        "status": "PASS" if not problems else "FAIL",
        "checked_files": len(records),
        "verified_files": verified,
        "problems": problems,
    }


def _stage(status, summary, **evidence):
    if status not in ALLOWED_STATUSES:
        raise ValueError(f"Unsupported diagnostic status: {status}")
    return {"status": status, "summary": summary, **evidence}


def diagnose_game(game, source_report, *, artifact_root=None):
    timings = game.get("timings_ms") or {}
    timing_boundaries = game.get("timing_boundaries") or {}
    diagnostics = game.get("detection_diagnostics") or {}
    adaptive = game.get("adaptive_layout") or {}
    assistance = game.get("capture_assistance") or {}
    provenance = game.get("provenance") or {}
    runtime = game.get("recognition_runtime") or {}
    runtime_deltas = runtime.get("deltas") or {}
    suggestions = game.get("slot_suggestions") or []
    lock_events = game.get("lock_events") or []

    decoded = timings.get("decoded_frames")
    frames_examined = game.get("frames_examined", diagnostics.get("frames_examined"))
    acquired = bool(game.get("game_id") and game.get("video_id") and decoded)
    acquisition_status = "PASS" if acquired else "NOT_TESTED"
    stages = {
        "acquisition": _stage(
            acquisition_status,
            "A timestamped frame stream was decoded; this does not independently verify event-time accuracy.",
            video_id=game.get("video_id"),
            decoded_frames=decoded,
            frames_examined=frames_examined,
            timestamp_accuracy="NOT_TESTED",
            video_identity_verified=provenance.get("video_match_verified"),
            draft_window_verified="NOT_TESTED",
        )
    }

    manual_intervals = assistance.get("manual_layout_intervals") or provenance.get(
        "manual_layout_assistance", []
    )
    fully_automatic = assistance.get("fully_automatic") is True and not manual_intervals
    accepted = adaptive.get("accepted")
    auto_fail_reason = (
        "no_observed_complete_transition" in str(game.get("notes", ""))
        or adaptive.get("reason") in {"no_supported_panel_pair", "no_supported_transition"}
    )
    if accepted is False or auto_fail_reason:
        layout_status = "FAIL"
    elif accepted is True and fully_automatic:
        layout_status = "PASS"
    elif accepted is True:
        layout_status = "NEEDS_REVIEW"
    else:
        layout_status = "NOT_TESTED" if not acquired else "NEEDS_REVIEW"
    stages["layout_detection"] = _stage(
        layout_status,
        "Registered geometry was reused." if accepted is True else (
            "No supported active layout was selected." if layout_status == "FAIL"
            else "The saved report does not establish a selected layout."
        ),
        automatic=fully_automatic,
        manual_intervals=manual_intervals,
        layout_id=adaptive.get("layout_id") or provenance.get("layout_id"),
        method=adaptive.get("method"),
        profile_accepted=accepted,
        profile_status=adaptive.get("profile_status"),
        transition_status=(
            "NOT_TESTED" if adaptive.get("transition") is None
            else "NEEDS_REVIEW"
        ),
        transition_evidence=adaptive.get("transition"),
        diagnostics_reason=game.get("notes") if auto_fail_reason else adaptive.get("reason"),
    )

    crop_artifacts = (
        _verify_artifacts(game, artifact_root)
        if artifact_root is not None
        else {"status": "NOT_TESTED", "checked_files": 0, "verified_files": 0, "problems": []}
    )
    geometry_validated = adaptive.get("identity_slot_geometry_validated") is True
    mapping_validated = adaptive.get("slot_mapping_validated") is True
    structural_validated = adaptive.get("structural_validation_performed") is True
    if mapping_validated and structural_validated and geometry_validated:
        structural_status = "PASS"
    elif adaptive or game.get("identity_crop_debug"):
        structural_status = "NEEDS_REVIEW"
    else:
        structural_status = "NOT_TESTED"
    if crop_artifacts["status"] == "FAIL":
        structural_status = "FAIL"
    stages["structural_mapping"] = _stage(
        structural_status,
        "Crop geometry and structural/chronological mapping are separate checks.",
        crop_geometry_validated=geometry_validated,
        crop_artifact_integrity=crop_artifacts["status"],
        identity_slot_geometry_validated=geometry_validated,
        structural_validation_performed=structural_validated,
        slot_mapping_validated=mapping_validated,
        slot_semantics=provenance.get("slot_semantics"),
    )

    forward_calls = runtime_deltas.get("forward_calls", 0)
    accepted_candidates = sum(bool(item.get("hero")) for item in suggestions)
    identity_complete = game.get("identity_complete") is True
    if not forward_calls:
        recognition_status = "NOT_TESTED"
    elif identity_complete and len(suggestions) == 10 and accepted_candidates == 10:
        recognition_status = "PASS"
    else:
        recognition_status = "NEEDS_REVIEW"
    stages["recognition"] = _stage(
        recognition_status,
        "Stored candidates are diagnostic proposals; this audit does not create independent identity labels.",
        engine_id=runtime.get("engine_id"),
        forward_calls=forward_calls,
        candidate_identity_count=accepted_candidates,
        identity_complete=identity_complete,
        identity_labels="NOT_TESTED",
        identity_warnings=game.get("identity_warnings", []),
    )

    order_complete = game.get("order_complete") is True
    chronology_usable = game.get("chronology_usable") is True
    human_lock_confirmation = game.get("needs_human_lock_confirmation") is True
    if not lock_events and not game.get("proposed_batches"):
        chronology_status = "NOT_TESTED"
    elif order_complete and chronology_usable and not human_lock_confirmation:
        chronology_status = "PASS"
    else:
        chronology_status = "NEEDS_REVIEW"
    verified_locks = sum(
        bool(event.get("final_slot_verified") and event.get("final_artwork_persisted"))
        for event in lock_events
    )
    stages["temporal_chronology"] = _stage(
        chronology_status,
        "Lock evidence, batch membership, chronology eligibility, and roster consistency must all pass independently.",
        lock_event_count=len(lock_events),
        final_slots_verified=verified_locks,
        needs_human_lock_confirmation=human_lock_confirmation,
        proposed_batch_count=len(game.get("proposed_batches") or []),
        batch_order_complete=game.get("batch_order_complete"),
        chronology_usable=chronology_usable,
        order_complete=order_complete,
        ambiguity_reasons=game.get("ambiguity_reasons", []),
    )

    earliest_automatic_gap = next(
        (name for name in STAGE_ORDER if stages[name]["status"] in {"FAIL", "NEEDS_REVIEW"}),
        None,
    )
    # A manually selected, accepted profile is a known intervention, not a
    # reason to stop downstream diagnosis. Keep its automation gap visible,
    # while naming the first unresolved downstream stage as the blocker.
    downstream_stages = (
        tuple(name for name in STAGE_ORDER if name != "layout_detection")
        if manual_intervals and accepted is True else STAGE_ORDER
    )
    earliest_blocker = next(
        (name for name in downstream_stages if stages[name]["status"] in {"FAIL", "NEEDS_REVIEW"}),
        None,
    )
    no_evidence = next(
        (name for name in STAGE_ORDER if stages[name]["status"] == "NOT_TESTED"),
        None,
    )
    memory = game.get("memory_usage") or {}
    measurements = {
        "full_game_wall_ms": timings.get("full_game_wall_ms"),
        "decoded_frames": decoded,
        "frames_examined": frames_examined,
        "decoder_wait_ms": timings.get("decoder_wait_ms"),
        "layout_detection_ms": timings.get("layout_detection_ms"),
        "crop_extraction_ms": timings.get("post_completion_crop_extraction_ms"),
        "matcher_inference_and_preprocessing_ms": timings.get("matcher_ms"),
        "roster_assignment_ms": timings.get("roster_assignment_and_validation_ms"),
        "temporal_chronology_ms": timings.get("chronology_reconstruction_ms"),
        "inference_ms": runtime_deltas.get("inference_ms"),
        "preprocessing_ms": runtime_deltas.get("preprocessing_ms"),
        "forward_calls": forward_calls,
        "process_peak_sampled_bytes": memory.get("process_rss_peak_sampled"),
        "process_tree_peak_sampled_bytes": memory.get("process_tree_rss_peak_sampled"),
        "timing_boundaries": timing_boundaries,
        "timing_note": "Stage timings overlap; decoder wait is not pure decode time and timings must not be summed.",
    }

    return {
        "game_id": game.get("game_id"),
        "video_id": game.get("video_id"),
        "source_report": str(source_report),
        "capture_status": game.get("status"),
        "capture_mode": "automatic" if fully_automatic else "manually_assisted",
        "earliest_automatic_gap": earliest_automatic_gap,
        "earliest_blocker": earliest_blocker,
        "next_unexecuted_stage": no_evidence,
        "stages": stages,
        "crop_artifacts": crop_artifacts,
        "measurements": measurements,
    }


def _markdown_report(games):
    lines = [
        "# Saved Draft Pipeline Diagnostic",
        "",
        "This is a read-only replay of serialized capture reports. It does not reopen video, rerun recognition, or independently verify hero labels or timestamps.",
        "",
        "| Game | Mode | Acquisition | Layout | Structural mapping | Recognition | Temporal chronology | Earliest blocker | Crop files |",
        "|---|---|---:|---:|---:|---:|---:|---|---:|",
    ]
    for game in games:
        stages = game["stages"]
        lines.append(
            "| {game} | {mode} | {acq} | {layout} | {structure} | {recognition} | {chrono} | {blocker} | {crops} |".format(
                game=(game.get("game_id") or "unknown").replace("|", "\\|"),
                mode=game["capture_mode"],
                acq=stages["acquisition"]["status"],
                layout=stages["layout_detection"]["status"],
                structure=stages["structural_mapping"]["status"],
                recognition=stages["recognition"]["status"],
                chrono=stages["temporal_chronology"]["status"],
                blocker=game.get("earliest_blocker") or "none",
                crops=game["crop_artifacts"]["verified_files"],
            )
        )
    lines.extend([
        "",
        "## Evidence limits",
        "",
        "- `PASS` means the recorded stage evidence met the narrow check described in its JSON fields; it is not formal qualification.",
        "- Candidate hero names are not independent labels. This report does not score identity accuracy.",
        "- Timestamp accuracy and draft-window completeness require separately labeled event times.",
        "- Layout-transition validation requires time-separated, verified full-frame inputs; crop-only files do not establish a transition.",
        "- Runtime boundaries overlap and must not be added together.",
        "",
    ])
    return "\n".join(lines)


def _verified_crop_path(raw_path, expected_sha256, artifact_root):
    root = artifact_root.resolve()
    path, reason, _ = _artifact_file_check(raw_path, expected_sha256, root)
    if reason == "path_or_sha256_missing":
        raise ValueError("Saved crop is missing its path or SHA-256")
    if reason == "outside_artifact_root":
        raise ValueError("Saved crop is outside --artifact-root")
    if reason == "file_missing":
        raise ValueError(f"Saved crop is missing: {path.name}")
    if reason == "hash_mismatch":
        raise ValueError(f"Saved crop hash does not match: {path.name}")
    return path


def _load_roster_for_replay(game, raw_dir, roster_json):
    if roster_json is not None:
        roster = json.loads(roster_json.read_text(encoding="utf-8"))
        if not isinstance(roster, dict) or roster.get("game_id") != game.get("game_id"):
            raise ValueError("--roster-json must identify the same single game as --report")
        raw_game = roster
        roster_source = str(roster_json)
        roster_sha256 = _hash_file(roster_json)
    else:
        from backend.services.data.raw_games import load_raw_games_by_id

        raw_game = load_raw_games_by_id(raw_dir).get(game.get("game_id"))
        if raw_game is None:
            raise ValueError("Game roster is absent from --raw-dir; use an exact single-game --roster-json")
        roster_source = str(raw_dir)
        roster_sha256 = None

    for team in ("blue", "red"):
        picks = raw_game.get(f"{team}_picks")
        if (not isinstance(picks, list) or len(picks) != 5
                or len(set(picks)) != 5 or not all(isinstance(hero, str) and hero for hero in picks)):
            raise ValueError(f"{team} roster must contain five distinct heroes")
    return raw_game, roster_source, roster_sha256


def _write_recognition_contact_sheet(path, crops_by_slot, teams, timestamp_sec):
    from PIL import Image, ImageDraw, ImageFont

    columns, cell_width, cell_height, header_height = 5, 340, 238, 58
    sheet = Image.new(
        "RGB", (columns * cell_width, header_height + 2 * cell_height), "#f4f6f8"
    )
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default()
    draw.text(
        (16, 14),
        f"Saved-crop recognition replay | t={timestamp_sec:.3f}s | candidates only; no independent labels",
        fill="#17212b", font=font,
    )

    for team_index, team in enumerate(("blue", "red")):
        assignment = teams[team]
        for pick_index in range(1, 6):
            slot = f"{team}_pick{pick_index}"
            row = assignment.get("slots", {}).get(slot, {})
            x = (pick_index - 1) * cell_width
            y = header_height + team_index * cell_height
            draw.rounded_rectangle(
                (x + 4, y + 4, x + cell_width - 4, y + cell_height - 4),
                radius=8, fill="white", outline="#cbd3dc", width=1,
            )
            draw.text((x + 12, y + 12), slot, fill="#17212b", font=font)

            image = Image.fromarray(crops_by_slot[slot][:, :, ::-1])
            image.thumbnail((100, 155), Image.Resampling.LANCZOS)
            sheet.paste(image, (x + 12, y + 38))

            candidate = row.get("assigned_candidate") or "unknown"
            accepted = row.get("hero") or "none"
            lines = [
                f"Team accepted: {assignment.get('accepted', False)}",
                f"Candidate: {candidate}",
                f"Accepted: {accepted}",
                f"Score / margin: {row.get('confidence', 0):.3f} / {row.get('margin', 0):.3f}",
                f"Reason: {row.get('reason') or 'none'}",
            ]
            tops = row.get("top_candidates") or []
            if tops:
                lines.append("Top: " + ", ".join(
                    f"{item.get('hero')} {item.get('score', 0):.3f}"
                    for item in tops[:2]
                ))
            exclusions = row.get("excluded_observations") or []
            if exclusions:
                lines.append("Rejected: " + "; ".join(
                    str(item.get("reason", "unknown")) for item in exclusions
                ))
            text_x, text_y = x + 122, y + 38
            for line in lines:
                for wrapped in textwrap.wrap(line, width=34)[:2]:
                    draw.text((text_x, text_y), wrapped, fill="#8b1e1e" if "Rejected:" in line or "Reason:" in line and row.get("reason") else "#293645", font=font)
                    text_y += 18
    path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(path, format="PNG", optimize=True)
    return {
        "path": str(path),
        "sha256": _hash_file(path),
        "bytes": path.stat().st_size,
    }


def replay_saved_crop_recognition(
    game, report_path, *, artifact_root, raw_dir, roster_json, gallery_dir, gallery_manifest,
    hero_icon_dir, contact_sheet_path, hero_vision_model_dir=None,
):
    """Rerun only the stored raw-crop snapshot with the report's pinned inputs."""
    import cv2

    from backend.services.data.hero_portrait_matcher import (
        VisualReferenceEngine,
        match_team_portraits,
    )
    from backend.services.data.hero_vision_recognition import HeroVisionEngine
    from backend.services.data.pick_order_gallery_release import validate_gallery_release
    from backend.services.data.vod_pick_order_suggestions import hero_reference_paths

    crop_debug = game.get("identity_crop_debug") or {}
    crop_records = crop_debug.get("crops") or []
    if len(crop_records) != 10:
        raise ValueError("Recognition replay requires one saved source crop for each of 10 slots")

    gallery_release = validate_gallery_release(gallery_dir, gallery_manifest)
    provenance = game.get("provenance") or {}
    expected_release = provenance.get("gallery_release_id")
    if not expected_release or gallery_release.get("release_id") != expected_release:
        raise ValueError("Supplied frozen gallery does not match the capture report release")

    capture_engine = crop_debug.get("recognition_engine")
    preprocessing = crop_debug.get("preprocessing", "baseline")
    if capture_engine == "hero_vision_expanded_v1":
        if hero_vision_model_dir is None:
            raise ValueError("Hero Vision replay requires --hero-vision-model-dir; downloads are disabled")
        engine = HeroVisionEngine.from_local_model(hero_vision_model_dir)
        expected_revision = provenance.get("recognition_model_revision")
        if expected_revision and engine.model_revision != expected_revision:
            raise ValueError("Local Hero Vision model revision does not match the capture report")
    elif capture_engine == "visual_reference_v1":
        mode = "aspect_preserving_v1" if "aspect_preserving" in preprocessing else "baseline"
        engine = VisualReferenceEngine(preprocessing=mode)
    else:
        raise ValueError(f"Unsupported recorded recognition engine: {capture_engine}")

    raw_game, roster_source, roster_sha256 = _load_roster_for_replay(
        game, raw_dir, roster_json
    )

    cv2.setNumThreads(1)
    crops_by_slot = {}
    input_records = []
    for record in crop_records:
        slot = record.get("slot")
        if slot in crops_by_slot:
            raise ValueError(f"Duplicate saved crop slot: {slot}")
        path = _verified_crop_path(
            record.get("raw_frame"), record.get("raw_sha256"), artifact_root
        )
        image = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError(f"OpenCV could not read saved crop: {path.name}")
        expected_shape = record.get("raw_shape")
        if expected_shape and list(image.shape) != expected_shape:
            raise ValueError(f"Saved crop dimensions changed: {path.name}")
        crops_by_slot[slot] = image
        input_records.append({
            "slot": slot,
            "sha256": record["raw_sha256"],
            "shape": list(image.shape),
        })

    started = time.perf_counter()
    teams = {}
    reference_assets = []
    for team in ("blue", "red"):
        slots = {f"{team}_pick{index}" for index in range(1, 6)}
        if not slots <= set(crops_by_slot):
            raise ValueError(f"Saved crops do not contain all {team} pick slots")
        candidates = list(raw_game.get(f"{team}_picks", []))
        if len(candidates) != 5 or len(set(candidates)) != 5:
            raise ValueError(f"{team} roster must contain five distinct heroes")
        references = {}
        for hero in candidates:
            images = []
            for reference_path in hero_reference_paths(
                hero, hero_icon_dir=hero_icon_dir, gallery_dir=gallery_dir
            ):
                image = cv2.imread(str(reference_path), cv2.IMREAD_COLOR)
                if image is not None:
                    images.append(image)
                    try:
                        relative_path = "gallery/" + reference_path.resolve().relative_to(
                            gallery_dir.resolve()
                        ).as_posix()
                    except ValueError:
                        relative_path = "hero_icon/" + reference_path.resolve().relative_to(
                            hero_icon_dir.resolve()
                        ).as_posix()
                    reference_assets.append({
                        "hero": hero,
                        "path": relative_path,
                        "sha256": _hash_file(reference_path),
                    })
            if not images:
                raise ValueError(f"No local reference images are available for {hero}")
            references[hero] = images
        result = match_team_portraits(
            {slot: [crops_by_slot[slot]] for slot in sorted(slots)},
            references,
            engine=engine,
            preprocessing=getattr(engine, "preprocessing", "baseline"),
        )
        teams[team] = result

    elapsed_ms = (time.perf_counter() - started) * 1000
    stats = getattr(engine, "stats", {})
    contact_sheet = _write_recognition_contact_sheet(
        contact_sheet_path, crops_by_slot, teams, crop_debug.get("timestamp_sec", 0.0)
    )
    return {
        "version": 1,
        "mode": "saved_crop_recognition_replay",
        "diagnostic_only": True,
        "game_id": game.get("game_id"),
        "video_id": game.get("video_id"),
        "video_decoded": False,
        "capture_report": str(report_path),
        "roster_source": roster_source,
        "roster_source_sha256": roster_sha256,
        "crop_timestamp_sec": crop_debug.get("timestamp_sec"),
        "temporal_aggregation": "single_saved_frame_per_slot",
        "recognition_engine": getattr(engine, "engine_id", capture_engine),
        "preprocessing": preprocessing,
        "model_revision": getattr(engine, "model_revision", None),
        "model_artifact_signature": getattr(engine, "artifact_signature", None),
        "gallery_release_id": gallery_release["release_id"],
        "identity_accuracy": "NOT_TESTED",
        "label_source": "none",
        "raw_crops_loaded": len(input_records),
        "input_crops": input_records,
        "reference_assets": reference_assets,
        "teams": teams,
        "contact_sheet": contact_sheet,
        "runtime_ms": {
            "total_replay_ms": round(elapsed_ms, 3),
            "inference_ms": stats.get("inference_ms"),
            "preprocessing_ms": stats.get("preprocessing_ms"),
            "forward_calls": stats.get("forward_calls"),
            "query_cache_hits": stats.get("query_cache_hits"),
            "reference_cache_hits": stats.get("reference_cache_hits"),
        },
        "limitations": [
            "This is one saved snapshot, not temporal identity aggregation.",
            "Candidate assignments are not human-verified labels or chronology evidence.",
            "Gallery assets are release-verified; canonical HeroIcon files are read from the supplied local directory.",
        ],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sources = parser.add_mutually_exclusive_group(required=True)
    sources.add_argument("--report", type=Path, action="append", help="Capture report JSON; repeat for multiple runs")
    sources.add_argument("--report-root", type=Path, help="Recursively read report.json files under a directory")
    parser.add_argument(
        "--output", type=Path, required=True,
        help="New diagnostic JSON destination; existing outputs are refused",
    )
    parser.add_argument("--artifact-root", type=Path, help="Root allowed for read-only crop hash verification")
    parser.add_argument("--replay-recognition", action="store_true", help="Rerun the recorded engine on one saved raw-crop snapshot")
    parser.add_argument("--game-id", help="Select one game when a report contains more than one")
    parser.add_argument("--raw-dir", type=Path, default=ROOT / "backend" / "data" / "raw" / "tournaments")
    parser.add_argument("--roster-json", type=Path, help="Exact single-game roster input; avoids loading unrelated tournament rows")
    parser.add_argument("--gallery-dir", type=Path)
    parser.add_argument("--gallery-manifest", type=Path)
    parser.add_argument("--hero-icon-dir", type=Path, default=ROOT / "frontend" / "public" / "HeroIcon")
    parser.add_argument("--hero-vision-model-dir", type=Path)
    args = parser.parse_args(argv)

    if args.replay_recognition:
        if args.report_root or not args.report or len(args.report) != 1:
            parser.error("--replay-recognition requires exactly one --report")
        if not args.artifact_root or not args.artifact_root.is_dir():
            parser.error("--replay-recognition requires an existing --artifact-root")
        if not args.gallery_dir or not args.gallery_manifest:
            parser.error("--replay-recognition requires --gallery-dir and --gallery-manifest")
        contact_sheet_path = args.output.with_name(args.output.stem + "-contact-sheet.png")
        try:
            _preflight_new_outputs(
                [args.output, contact_sheet_path],
                [args.report[0], args.artifact_root, args.raw_dir, args.roster_json,
                 args.gallery_dir, args.gallery_manifest, args.hero_icon_dir,
                 args.hero_vision_model_dir],
            )
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        try:
            rows = _read_capture_rows(args.report[0])
            if args.game_id:
                rows = [row for row in rows if row.get("game_id") == args.game_id]
            if len(rows) != 1:
                raise ValueError("Select exactly one game with --game-id")
            result = replay_saved_crop_recognition(
                rows[0], args.report[0], artifact_root=args.artifact_root,
                raw_dir=args.raw_dir, roster_json=args.roster_json,
                gallery_dir=args.gallery_dir,
                gallery_manifest=args.gallery_manifest, hero_icon_dir=args.hero_icon_dir,
                contact_sheet_path=contact_sheet_path,
                hero_vision_model_dir=args.hero_vision_model_dir,
            )
        except (OSError, KeyError, TypeError, ValueError) as exc:
            parser.error(str(exc))
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(json.dumps({
            "mode": result["mode"],
            "game_id": result["game_id"],
            "raw_crops_loaded": result["raw_crops_loaded"],
            "video_decoded": False,
            "output": str(args.output),
        }, sort_keys=True))
        return 0

    if args.report_root:
        report_paths = sorted(args.report_root.rglob("report.json"))
    else:
        report_paths = args.report
    if not report_paths:
        parser.error("No capture report JSON files found")
    if args.artifact_root and not args.artifact_root.is_dir():
        parser.error("--artifact-root must be an existing directory")
    markdown_path = args.output.with_suffix(".md")
    try:
        _preflight_new_outputs([args.output, markdown_path], report_paths)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    games = []
    for report_path in report_paths:
        for game in _read_capture_rows(report_path):
            games.append(diagnose_game(
                game, report_path, artifact_root=args.artifact_root
            ))

    payload = {"version": 1, "games": games}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    markdown_path.write_text(_markdown_report(games), encoding="utf-8")
    print(json.dumps({
        "games": len(games),
        "output": str(args.output),
        "markdown": str(markdown_path),
        "earliest_blockers": sum(bool(game.get("earliest_blocker")) for game in games),
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
