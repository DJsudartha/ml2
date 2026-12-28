"""Infer review-only pick orders from bounded VOD streams without saving full frames."""

import argparse
from contextlib import closing, contextmanager
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import shutil
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from backend.services.common.file_utils import load_json, save_json  # noqa: E402
from backend.services.data.complete_draft import decoded_frames, find_complete_frame  # noqa: E402
from backend.services.data.complete_draft_identity import (  # noqa: E402
    identity_observations as _identity_observations,
    make_completion_tracker as _tracker,
    profile_with_asset_root as _profile_with_asset_root,
    resolve_layout as capture_layout,
    sample_identity_frames as _sample_identity_frames,
)
from backend.services.data.complete_draft_preflight import (  # noqa: E402
    PREFLIGHT_VERSION,
    capture_stage_metrics,
    capture_technical_signature,
    profile_compatibility,
)
from backend.services.data.complete_draft_vod import (  # noqa: E402
    UnverifiedGameVodError,
    VideoMetadataError,
    decoder_command as _decoder_command,
    input_identity as _capture_input_identity,
    verified_vod_records as _verified_vod_records,
    verify_game_video as _verify_game_video,
    video_info,
)
from backend.services.data.raw_games import (  # noqa: E402
    RAW_TOURNAMENTS_DIR, load_raw_games_by_id,
)
from backend.services.data.liquipedia_vods import parse_youtube_vod  # noqa: E402
from backend.services.data.hero_portrait_matcher import VisualReferenceEngine  # noqa: E402
from backend.services.data.portrait_recognition import PortraitRecognitionEngine  # noqa: E402
from backend.services.data.pick_order_media_rights import require_media_rights  # noqa: E402
from backend.services.data.pick_order_gallery_release import validate_gallery_release  # noqa: E402
from backend.services.data.pick_order_results import (  # noqa: E402
    COMPLETE_DRAFT_EXTRACTOR_VERSION, failed_pick_order_result, incomplete_pick_order_result,
)
from backend.services.data.pick_order_review_artifacts import (  # noqa: E402
    cached_evidence_exists as _cached_evidence_exists,
    capture_report_payload,
    persist_evidence as _persist_evidence,
    persist_identity_debug_evidence as persist_identity_debug_evidence,
    persist_movement_crops as _persist_movement_crops,
    write_image as _write_image,
)
from backend.services.data.vod_sources import load_vod_sources  # noqa: E402
from backend.services.data.vod_pick_order_suggestions import (  # noqa: E402
    EXTRACTOR_VERSION as SUGGESTION_EXTRACTOR_VERSION,
    HERO_REFERENCE_GALLERY_DIR,
    suggest_pick_order_from_game_evidence,
)

EXTRACTOR_VERSION = COMPLETE_DRAFT_EXTRACTOR_VERSION

def _process_memory():
    try:
        import psutil
    except ImportError:
        return None
    try:
        process = psutil.Process()
        own = process.memory_info().rss
        total = own
        for child in process.children(recursive=True):
            try:
                total += child.memory_info().rss
            except psutil.Error:
                continue
        return own, total
    except (psutil.Error, OSError):
        return None


class CaptureRuntime:
    """Accumulate wall-clock stages and sampled process/decoder RSS without media retention."""

    def __init__(self, *, clock=time.perf_counter, memory_reader=_process_memory):
        self.timings = {}
        self.memory = {"metric": "sampled_rss_bytes", "sample_count": 0}
        self.clock = clock
        self.memory_reader = memory_reader
        self.sample_memory()

    def sample_memory(self):
        reading = self.memory_reader()
        if reading is None:
            return
        own, total = reading
        self.memory.setdefault("process_rss_start", own)
        self.memory["sample_count"] += 1
        self.memory["process_rss_end"] = own
        self.memory["process_rss_peak_sampled"] = max(
            own, self.memory.get("process_rss_peak_sampled", 0)
        )
        self.memory["process_tree_rss_peak_sampled"] = max(
            total, self.memory.get("process_tree_rss_peak_sampled", 0)
        )

    @contextmanager
    def stage(self, name):
        started = self.clock()
        try:
            yield
        finally:
            self.timings[name] = self.timings.get(name, 0.0) + (self.clock() - started) * 1000
            self.sample_memory()


def input_identity(
    entry,
    profile,
    reference,
    *,
    start,
    duration,
    probe,
    raw_game=None,
    vod_verification=None,
    evidence_mode="frame",
    tail_sec=20,
    gallery_dir=HERO_REFERENCE_GALLERY_DIR,
    recognition_engine=None,
    gallery_release=None,
    identity_preprocessing=None,
):
    """Compatibility facade that injects this command's extractor version."""
    return _capture_input_identity(
        {**entry, "capture_layout_preflight_version": PREFLIGHT_VERSION},
        profile,
        reference,
        start=start,
        duration=duration,
        probe=probe,
        extractor_version=EXTRACTOR_VERSION,
        raw_game=raw_game,
        vod_verification=vod_verification,
        evidence_mode=evidence_mode,
        tail_sec=tail_sec,
        gallery_dir=gallery_dir,
        recognition_engine=recognition_engine,
        gallery_release=gallery_release,
        identity_preprocessing=identity_preprocessing,
    )


def load_recognition_engine(
    engine_id, *, model_dir=None, preprocessing="baseline"
) -> PortraitRecognitionEngine:
    """Load one local recognition engine for the selected development profile."""
    if engine_id == "visual_reference":
        return VisualReferenceEngine(preprocessing=preprocessing)
    if engine_id == "hero_vision":
        if model_dir is None:
            raise ValueError("Hero Vision requires --hero-vision-model-dir")
        from backend.services.data.hero_vision_recognition import HeroVisionEngine

        return HeroVisionEngine.from_local_model(model_dir)
    raise ValueError(f"Unsupported recognition engine: {engine_id}")


def _profile_engine_id(profile, override):
    if (
        profile.get("identity_mode", "visual_reference") != "visual_reference"
        or profile.get("identity_assignment") != "team_unique"
    ):
        return None
    return override or profile.get("identity_engine", "visual_reference")


def _gallery_source_provenance(gallery_dir, gallery_release):
    path = Path(gallery_dir) / "source_provenance.json"
    if not path.is_file():
        return gallery_release
    provenance = load_json(path)
    version = provenance.get("version") if isinstance(provenance, dict) else None
    if (
        not isinstance(provenance, dict)
        or type(version) is not int
        or version not in (1, 2)
        or provenance.get("pack_release_id") != gallery_release.get("release_id")
        or not provenance.get("source_release_id")
    ):
        raise ValueError("Gallery source provenance does not match its frozen image pack")

    metadata_release = None
    if version == 2:
        from backend.scripts.build_hero_vision_gallery_pack import (
            validate_gallery_metadata_release,
        )

        metadata_release = validate_gallery_metadata_release(Path(gallery_dir))
        if metadata_release.get("image_release_id") != gallery_release.get("release_id"):
            raise ValueError("Gallery metadata release does not match its frozen image pack")

    result = {
        **gallery_release,
        "source_release_id": provenance["source_release_id"],
        "artwork_type_counts": provenance.get("artwork_type_counts", {}),
        "broadcast_provenance_gaps": provenance.get("broadcast_provenance_gaps"),
        "source_provenance_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }
    if metadata_release is not None:
        result["metadata_release_id"] = metadata_release["metadata_release_id"]
    return result


def validate_capture_gallery_release(gallery_dir, gallery_manifest=None):
    """Validate the frozen image release and supported source-provenance version."""
    gallery_dir = Path(gallery_dir)
    manifest = gallery_manifest or gallery_dir / "gallery_manifest.json"
    gallery_release = validate_gallery_release(gallery_dir, manifest)
    return _gallery_source_provenance(gallery_dir, gallery_release)


def manual_layout_intervals(profile, *, manual_layout_id=None, manual_intervals=None):
    """Validate explicit development assistance in absolute VOD seconds [start, end)."""
    if manual_layout_id is not None and manual_intervals is not None:
        raise ValueError("Choose a manual layout or transition intervals, not both")
    if manual_layout_id is None and manual_intervals is None:
        return []
    registry = capture_layout(profile).get("adaptive_panels", {}).get("registry", {}).get("layouts", {})
    intervals = ([{"start_sec": 0., "end_sec": None, "layout_id": manual_layout_id}]
                 if manual_layout_id is not None else manual_intervals)
    if not isinstance(intervals, list) or not intervals:
        raise ValueError("Manual layout intervals must be a nonempty list")
    resolved = []
    for item in intervals:
        if not isinstance(item, dict) or set(item) != {"start_sec", "end_sec", "layout_id"}:
            raise ValueError("Manual intervals require start_sec, end_sec, and layout_id")
        name = item["layout_id"]
        if not isinstance(name, str) or name not in registry:
            raise ValueError("Manual layout must name a registered layout")
        if registry[name].get("identity_crop_geometry_verified") is not True:
            raise ValueError("Manual layout requires confirmed portrait crop geometry")
        start, end = item["start_sec"], item["end_sec"]
        if (isinstance(start, bool) or not isinstance(start, (int, float))
                or not math.isfinite(start) or start < 0
                or (end is not None and (isinstance(end, bool) or not isinstance(end, (int, float))
                                        or not math.isfinite(end) or end <= start))):
            raise ValueError("Manual layout intervals require finite nonnegative ordered times")
        if end is None and manual_layout_id is None:
            raise ValueError(
                "Manual transition intervals require a finite end_sec; "
                "use --manual-layout-id for a single-layout override"
            )
        resolved.append({"start_sec": float(start), "end_sec": None if end is None else float(end),
                         "layout_id": name})
    resolved.sort(key=lambda item: item["start_sec"])
    for previous, current in zip(resolved, resolved[1:]):
        if previous["end_sec"] is None or previous["end_sec"] > current["start_sec"]:
            raise ValueError("Manual layout intervals must not overlap")
    return resolved


class _ManualLayoutController:
    """Keep automatic recovery available outside explicitly supplied intervals."""

    def __init__(self, automatic, intervals):
        self.automatic = automatic
        self.layouts = automatic.layouts
        self.intervals = intervals
        self.active_layout_id = None
        self.geometry_epoch = 0
        self.interventions = []

    def observe(self, frame, time_sec):
        from backend.services.data.vod_layouts import slot_bounds_for_frame

        automatic = self.automatic.observe(frame, time_sec)
        interval = next((item for item in self.intervals
                         if item["start_sec"] <= time_sec
                         and (item["end_sec"] is None or time_sec < item["end_sec"])), None)
        if interval is None or automatic["accepted"]:
            result = automatic
            result.update(manual_intervention=False, structural_validation_performed=True)
        else:
            name = interval["layout_id"]
            slots = slot_bounds_for_frame(self.layouts[name], frame.shape)
            height, width = frame.shape[:2]
            valid = all(x >= 0 and y >= 0 and w > 0 and h > 0
                        and x + w <= width and y + h <= height
                        for x, y, w, h in slots.values())
            result = {
                "accepted": valid, "layout_id": name, "slots": slots,
                "panels": {}, "structural_grids": {}, "transition": None,
                "profile_status": "manual_development", "stable_observations": 0,
                "chronology_usable": False, "method": "manual_registered_profile",
                "discovery_attempted": False, "review_required": True,
                "reason": None if valid else "manual_crop_out_of_bounds",
                "manual_intervention": True, "manual_interval": deepcopy(interval),
                "structural_validation_performed": False,
                "automatic_validation": {
                    key: deepcopy(automatic.get(key))
                    for key in ("accepted", "layout_id", "reason", "method",
                                "profile_status", "stable_observations", "panels",
                                "structural_grids", "discovery_attempted")
                },
            }
            if not self.interventions or self.interventions[-1]["interval"] != interval:
                self.interventions.append({"interval": deepcopy(interval), "first_observed_sec": time_sec,
                                           "last_observed_sec": time_sec, "observations": 0})
            self.interventions[-1]["last_observed_sec"] = time_sec
            self.interventions[-1]["observations"] += 1
        if result["accepted"]:
            changed = self.active_layout_id != result["layout_id"]
            result["transition"] = ("initial" if self.active_layout_id is None else "switched") if changed else None
            self.geometry_epoch += int(changed)
            self.active_layout_id = result["layout_id"]
        result["geometry_epoch"] = self.geometry_epoch
        return result


def capture_tracker(profile, baseline, reference, source_fps, *, manual_layout_id=None, manual_intervals=None):
    """Build capture tracking with an optional explicit, review-only geometry override."""
    intervals = manual_layout_intervals(
        profile, manual_layout_id=manual_layout_id, manual_intervals=manual_intervals,
    )
    layout = capture_layout(profile)
    tracker = _tracker(layout, baseline, reference, source_fps)
    if intervals:
        if tracker._layout_controller is None:
            raise ValueError("Manual layout selection requires an adaptive registered profile")
        tracker._layout_controller = _ManualLayoutController(tracker._layout_controller, intervals)
    return tracker


def _timed_frames(frames, timings, runtime=None):
    """Measure time waiting for each decoded frame from the streaming reader."""
    iterator = iter(frames)
    try:
        while True:
            started = time.perf_counter()
            try:
                item = next(iterator)
            except StopIteration:
                return
            finally:
                timings["decoder_wait_ms"] = timings.get("decoder_wait_ms", 0.0) + (
                    time.perf_counter() - started
                ) * 1000.0
            timings["decoded_frames"] = timings.get("decoded_frames", 0) + 1
            if runtime is not None and timings["decoded_frames"] % 30 == 0:
                runtime.sample_memory()
            yield item
    finally:
        close = getattr(iterator, "close", None)
        if close is not None:
            close()


def _incomplete_suggestion(game_id, reason, completion=None, tracker=None):
    return incomplete_pick_order_result(
        game_id=game_id,
        reason=reason,
        extractor_version=EXTRACTOR_VERSION,
        completion=completion,
        detection_diagnostics=(
            {
                "frames_examined": tracker.frames_examined,
                "anchor_frames": tracker.anchor_frames,
                "maximum_filled": tracker.maximum_filled,
                "swap_seen": tracker.swap_seen,
                "first_movement_event": getattr(tracker, "first_movement_event", None),
            }
            if tracker is not None
            else None
        ),
    )


def _selected_entries(args):
    manifest = load_json(args.manifest)
    holdout_selection = manifest.get("purpose") == "blind_match_disjoint_holdout"
    entries = [
        entry
        for entry in manifest["games"]
        if (entry.get("status") == "matched" or
            (holdout_selection and entry.get("status") is None))
        and (not args.game_id or entry["game_id"] == args.game_id)
        and (not args.source_id or entry.get("source_id") == args.source_id)
    ]
    if args.limit is not None:
        if args.limit < 1:
            raise ValueError("--limit must be positive")
        entries = entries[: args.limit]
    return entries


def _manifest_game(entry):
    """Use a fixed manifest row only when it carries both valid final hero sets."""
    if not entry.get("game_id"):
        return None
    for team in ("blue", "red"):
        picks = entry.get(f"{team}_picks")
        if (
            not isinstance(picks, list)
            or len(picks) != 5
            or not all(isinstance(hero, str) and hero for hero in picks)
            or len(set(picks)) != 5
        ):
            return None
    game = dict(entry)
    game.setdefault("source_file", str(entry["game_id"]).split("::", 1)[0])
    try:
        game.setdefault("game_no", int(str(entry["game_id"]).rsplit("::", 1)[-1]))
    except ValueError:
        pass
    return game


def _report_payload(rows, requested_games):
    """Compatibility facade for the capture command's stable report helper."""
    return capture_report_payload(rows, requested_games, EXTRACTOR_VERSION)


def _save_checkpoint(path, payload):
    temporary = path.with_suffix(".partial")
    try:
        save_json(temporary, payload)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _review_import(args):
    """Exercise the public review output with supplied non-media evidence."""
    payload = load_json(args.evidence_json)
    if not isinstance(payload, dict) or not isinstance(payload.get("games"), list):
        raise ValueError("Evidence input must contain games list")
    rows = []
    for item in payload["games"]:
        raw_game = item["raw_game"]
        completion = item.get("completion", {})
        provenance = item.get("provenance", {})
        suggestion = suggest_pick_order_from_game_evidence(
            raw_game,
            item.get("slot_observations", []),
            lock_events=item.get("lock_events", []),
            first_settled_timestamp_sec=completion.get("timestamp_sec"),
            require_lock_events=True,
            complete_frame_verified=(
                completion.get("swap_detected_before_selection") is False
            ),
            provenance={"capture_extractor_version": EXTRACTOR_VERSION, **provenance},
        )
        suggestion.update(completion)
        suggestion["status"] = "needs_review"
        suggestion["extractor_version"] = EXTRACTOR_VERSION
        rows.append(suggestion)
    report = _report_payload(rows, len(rows))
    save_json(args.output_dir / "report.json", report)
    print(json.dumps(report["counts"], sort_keys=True))
    return 0 if all(row.get("order_complete") for row in rows) else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument(
        "--evidence-json", type=Path,
        help="Review supplied observations/events without accessing or saving media",
    )
    parser.add_argument("--profiles", type=Path)
    parser.add_argument(
        "--profile-assets-root",
        type=Path,
        help="Resolve missing relative profile assets from another checkout/root",
    )
    parser.add_argument(
        "--media-rights-file", type=Path,
        help="Private record of actual authorization for selected YouTube channels",
    )
    parser.add_argument(
        "--gallery-manifest", type=Path,
        help="Immutable hash manifest of the authorized private reference gallery",
    )
    parser.add_argument(
        "--gallery-dir", type=Path, default=HERO_REFERENCE_GALLERY_DIR,
        help="Location of the frozen local reference gallery",
    )
    parser.add_argument(
        "--identity-preprocessing", choices=("baseline", "aspect_preserving_v1"),
        help="Opt-in development comparison using original-resolution portrait crops",
    )
    parser.add_argument(
        "--identity-engine", choices=("hero_vision", "visual_reference"),
        help="Override a profile's engine; Hero Vision is primary, visual_reference is rollback",
    )
    parser.add_argument(
        "--hero-vision-model-dir", type=Path,
        help="Local directory containing the hash-pinned Hero Vision ONNX bundle",
    )
    parser.add_argument(
        "--vod-verification",
        type=Path,
        help="Previously verified official per-game VOD audit (version 1)",
    )
    parser.add_argument("--raw-dir", type=Path, default=RAW_TOURNAMENTS_DIR)
    parser.add_argument(
        "--source-registry", type=Path,
        default=ROOT / "backend/data/vod_sources.json",
        help="Official VOD source registry for this capture run",
    )
    parser.add_argument(
        "--references", type=Path, help="Optional compatibility fallback keyed by video ID"
    )
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--probe-sec", type=float)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--game-id")
    manual = parser.add_mutually_exclusive_group()
    manual.add_argument(
        "--manual-layout-id",
        help="Development assistance: use one confirmed registered crop profile for this game",
    )
    manual.add_argument(
        "--manual-layout-intervals-file", type=Path,
        help="Development assistance: JSON list of finite {start_sec,end_sec,layout_id} VOD intervals",
    )
    parser.add_argument("--source-id", help="Restrict processing to one broadcaster")
    parser.add_argument("--start-sec", type=float)
    parser.add_argument("--duration-sec", type=float, default=1500)
    parser.add_argument("--tail-sec", type=float, default=20)
    parser.add_argument(
        "--evidence-mode", choices=("crops", "frame", "none"), default="crops"
    )
    args = parser.parse_args()
    if args.evidence_json:
        if not args.evidence_json.is_file():
            parser.error("--evidence-json file not found")
        try:
            return _review_import(args)
        except (KeyError, TypeError, ValueError) as exc:
            parser.error(str(exc))
    if args.manifest is None:
        parser.error("--manifest is required for VOD capture")
    gallery_release = None
    try:
        selected_for_rights = _selected_entries(args)
    except ValueError as exc:
        parser.error(str(exc))
    try:
        source_registry = load_vod_sources(args.source_registry)
    except (OSError, TypeError, ValueError) as exc:
        parser.error(str(exc))
    profiles = load_json(args.profiles) if args.profiles else {}
    assistance_requested = args.manual_layout_id is not None or args.manual_layout_intervals_file is not None
    embedded_schedules = [
        key for key, profile in profiles.items()
        if isinstance(profile, dict) and profile.get("manual_layout_intervals")
    ]
    if embedded_schedules and not assistance_requested:
        parser.error(
            "Manual layout schedules require explicit --game-id and CLI assistance"
        )
    if assistance_requested:
        if not args.game_id or len(selected_for_rights) != 1 or args.probe_sec is not None:
            parser.error("Manual layout assistance requires exactly one --game-id and a capture run")
        try:
            intervals = (load_json(args.manual_layout_intervals_file)
                         if args.manual_layout_intervals_file is not None else None)
            key = selected_for_rights[0].get("layout_id")
            profile = profiles.get(key, {})
            schedule = manual_layout_intervals(
                profile, manual_layout_id=args.manual_layout_id, manual_intervals=intervals,
            )
            profiles[key] = {**profile, "manual_layout_intervals": schedule}
        except (OSError, TypeError, ValueError) as exc:
            parser.error(str(exc))
    selected_profiles = {
        entry.get("layout_id"): profiles.get(entry.get("layout_id"), {})
        for entry in selected_for_rights
    }
    selected_engine_ids = {
        _profile_engine_id(profile, args.identity_engine)
        for profile in selected_profiles.values()
    } - {None}
    if len(selected_engine_ids) > 1:
        parser.error("Selected games must use one recognition engine")
    selected_engine_id = next(iter(selected_engine_ids), None)
    if args.identity_engine and any(
        profile.get("identity_mode", "visual_reference") != "visual_reference"
        or profile.get("identity_assignment") != "team_unique"
        for profile in selected_profiles.values()
    ):
        parser.error("Selectable recognition engines require visual_reference with team_unique")
    if selected_engine_id == "hero_vision" and args.probe_sec is None:
        if args.hero_vision_model_dir is None:
            parser.error("Hero Vision requires --hero-vision-model-dir")
        if args.identity_preprocessing not in (None, "aspect_preserving_v1"):
            parser.error("Hero Vision uses its pinned aspect-preserving preprocessing")
        if any(profile.get("identity_assignment") != "team_unique"
               for profile in selected_profiles.values()
               if profile.get("identity_mode", "visual_reference") == "visual_reference"):
            parser.error("Hero Vision requires visual_reference with team_unique")
    elif args.identity_engine == "hero_vision" and args.hero_vision_model_dir is None:
        parser.error("Hero Vision requires --hero-vision-model-dir")
    if args.probe_sec is None:
        for entry in selected_for_rights:
            profile = profiles.get(entry.get("layout_id"), {})
            preprocessing = args.identity_preprocessing or profile.get("identity_preprocessing", "baseline")
            engine_id = _profile_engine_id(profile, args.identity_engine)
            if engine_id != "hero_vision" and preprocessing != "baseline" and (
                preprocessing != "aspect_preserving_v1"
                or profile.get("identity_mode", "visual_reference") != "visual_reference"
                or profile.get("identity_assignment") != "team_unique"
            ):
                parser.error("aspect_preserving_v1 requires visual_reference with team_unique")
    youtube_entries = [entry for entry in selected_for_rights
                       if parse_youtube_vod(entry.get("vod_url"))]
    if youtube_entries:
        channel_ids = {
            source["source_id"]: source["channel_id"]
            for source in source_registry["sources"]
        }
        try:
            require_media_rights(
                args.media_rights_file,
                {channel_ids[entry["source_id"]] for entry in youtube_entries},
            )
            if args.gallery_manifest is None:
                raise ValueError("Frozen gallery manifest is required for new YouTube capture")
            if args.probe_sec is None:
                gallery_release = validate_capture_gallery_release(
                    args.gallery_dir, args.gallery_manifest
                )
        except (KeyError, TypeError, ValueError) as exc:
            parser.error(str(exc))
    if selected_engine_id == "hero_vision" and args.probe_sec is None:
        try:
            if args.gallery_manifest is None:
                raise ValueError("Frozen gallery manifest is required for Hero Vision capture")
            if gallery_release is None:
                gallery_release = validate_capture_gallery_release(
                    args.gallery_dir, args.gallery_manifest
                )
        except (OSError, KeyError, TypeError, ValueError) as exc:
            parser.error(str(exc))
    import cv2

    cv2.setNumThreads(1)
    if not 0 < args.duration_sec <= 1500 or not 0 < args.tail_sec <= 60:
        parser.error("Use a positive duration up to 1500 seconds and tail up to 60 seconds")
    if args.probe_sec is not None and args.probe_sec < 0:
        parser.error("--probe-sec must be nonnegative")
    if args.start_sec is not None and args.start_sec < 0:
        parser.error("--start-sec must be nonnegative")
    if args.probe_sec is None and not args.profiles:
        parser.error("--profiles is required for complete-draft capture")
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        parser.error("FFmpeg must be available on PATH")

    references = load_json(args.references) if args.references else {}
    raw_games = load_raw_games_by_id(args.raw_dir) if args.probe_sec is None else {}
    try:
        entries = _selected_entries(args)
    except ValueError as exc:
        parser.error(str(exc))
    if not entries:
        parser.error("No matched games selected")
    for entry in entries:
        if entry["game_id"] not in raw_games:
            manifest_game = _manifest_game(entry)
            if manifest_game is not None:
                raw_games[entry["game_id"]] = manifest_game
    missing_games = [
        entry["game_id"] for entry in entries if entry["game_id"] not in raw_games
    ]
    if args.probe_sec is None and missing_games:
        parser.error(f"Raw Liquipedia games missing for {len(missing_games)} selected entries")

    recognition_engines_by_profile = {}
    if args.probe_sec is None:
        loaded_engines = {}
        try:
            for layout_id, profile in selected_profiles.items():
                engine_id = _profile_engine_id(profile, args.identity_engine)
                if engine_id is None:
                    continue
                preprocessing = (
                    args.identity_preprocessing
                    or profile.get("identity_preprocessing", "baseline")
                )
                key = (
                    engine_id,
                    preprocessing if engine_id == "visual_reference" else None,
                )
                if key not in loaded_engines:
                    loaded_engines[key] = load_recognition_engine(
                        engine_id,
                        model_dir=args.hero_vision_model_dir,
                        preprocessing=preprocessing,
                    )
                recognition_engines_by_profile[layout_id] = loaded_engines[key]
        except (OSError, RuntimeError, ValueError) as exc:
            parser.error(str(exc))

    approved = {
        source["source_id"]: source["channel_id"]
        for source in source_registry["sources"]
    }
    verification_records = {}
    if args.vod_verification:
        if not args.vod_verification.is_file():
            parser.error("--vod-verification file not found")
        try:
            verification_records = _verified_vod_records(
                load_json(args.vod_verification), entries, approved
            )
        except (KeyError, TypeError, ValueError) as exc:
            parser.error(str(exc))
    report_path = args.output_dir / (
        "probes.json" if args.probe_sec is not None else "report.json"
    )
    previous = (
        {row["game_id"]: row for row in load_json(report_path).get("games", [])}
        if report_path.exists()
        else {}
    )
    rows = []
    for entry in entries:
        reference = references.get(entry["video_id"])
        profile = _profile_with_asset_root(
            profiles.get(entry.get("layout_id"), {}), args.profile_assets_root
        )
        recognition_engine = recognition_engines_by_profile.get(entry.get("layout_id"))
        identity_preprocessing = profile.get("identity_preprocessing", "baseline")
        if recognition_engine is not None:
            if recognition_engine.engine_id == "hero_vision_expanded_v1":
                identity_preprocessing = recognition_engine.preprocessing
            else:
                identity_preprocessing = (
                    args.identity_preprocessing or identity_preprocessing
                )
            profile = {
                **profile,
                "identity_engine": recognition_engine.engine_id,
                "identity_preprocessing": identity_preprocessing,
            }
        elif args.identity_preprocessing:
            identity_preprocessing = args.identity_preprocessing
            profile = {**profile, "identity_preprocessing": identity_preprocessing}
        engine_stats_before = dict(getattr(recognition_engine, "stats", {}))
        raw_game = raw_games.get(entry["game_id"])
        start = (
            args.probe_sec
            if args.probe_sec is not None
            else entry.get("scan_start_sec", 0)
        )
        if args.start_sec is not None and args.probe_sec is None:
            start = args.start_sec
        elif reference and args.probe_sec is None:
            start = reference.get("scan_start_sec", start)
        identity = input_identity(
            entry,
            profile,
            reference,
            start=start,
            duration=args.duration_sec,
            probe=args.probe_sec,
            raw_game=raw_game,
            vod_verification=verification_records.get(entry["game_id"]),
            evidence_mode=args.evidence_mode,
            tail_sec=args.tail_sec,
            gallery_dir=args.gallery_dir,
            recognition_engine=recognition_engine,
            gallery_release=gallery_release,
            identity_preprocessing=identity_preprocessing,
        )
        cached = previous.get(entry["game_id"], {})
        if (
            cached.get("job_identity") == identity
            and cached.get("order_complete")
            and _cached_evidence_exists(cached, args.evidence_mode)
        ):
            rows.append(cached)
            print(f"{entry['video_id']}: reusing completed order", flush=True)
            continue
        row = {
            "game_id": entry["game_id"],
            "video_id": entry["video_id"],
            "job_identity": identity,
            "capture_assistance": {
                "fully_automatic": not bool(profile.get("manual_layout_intervals")),
                "manual_layout_intervals": deepcopy(profile.get("manual_layout_intervals", [])),
                "structural_validation_overridden": bool(profile.get("manual_layout_intervals")),
            },
        }
        game_started = time.perf_counter()
        tracker = None
        runtime = CaptureRuntime()
        timing = runtime.timings
        timing.update(decoded_frames=0, decoder_wait_ms=0.0, layout_detection_ms=0.0)
        metadata_status = "not_measured"
        metadata_stage_completed = False
        preflight = None
        decode_attempts = 0
        reconstruction_started = False
        attempt_diagnostics = []
        performance = {"metadata_wall_seconds": None, "preflight_wall_seconds": None, "attempts": []}
        row["performance"] = performance
        metadata_signature = capture_technical_signature(
            profile, layout_id=entry.get("layout_id"), layout=None,
            gallery_release_id=gallery_release["release_id"] if gallery_release else None,
            capture_extractor_version=EXTRACTOR_VERSION,
            suggestion_extractor_version=SUGGESTION_EXTRACTOR_VERSION,
        )

        def checkpoint(stage):
            _save_checkpoint(args.output_dir / "checkpoints" / f"{identity}.json", {
                "version": 1,
                "kind": "capture_progress_checkpoint",
                "entrypoint": "capture_complete_drafts",
                "job_identity": identity,
                "stage": stage,
                "metadata_status": metadata_status,
                "technical_signature": row.get("technical_signature", metadata_signature),
                "layout_preflight": preflight,
                "attempts": attempt_diagnostics[-3:],
                "performance": performance,
                "accepted": False,
            })

        metadata_started = time.perf_counter()
        try:
            if parse_youtube_vod(entry.get("vod_url")) and args.probe_sec is None:
                metadata_status = "failed"
            info = video_info(entry["vod_url"])
            timing["video_metadata_ms"] = (time.perf_counter() - metadata_started) * 1000.0
            if info.get("channel_id") != approved.get(entry["source_id"]):
                raise ValueError("Unexpected video uploader")
            is_youtube = parse_youtube_vod(entry.get("vod_url")) is not None
            if is_youtube and info.get("id") != entry.get("video_id"):
                raise UnverifiedGameVodError("unverified_game_video_id")
            metadata_match = (
                verification_records.get(entry["game_id"])
                or _verify_game_video(info, raw_game, entry, source_registry)
                if is_youtube and args.probe_sec is None else None
            )
            if is_youtube and args.probe_sec is None:
                metadata_status = "passed" if metadata_match is not None else "failed"
            metadata_stage_completed = True
            performance["metadata_wall_seconds"] = time.perf_counter() - metadata_started
            checkpoint("metadata_checked")
            command = _decoder_command(
                ffmpeg,
                info["url"],
                start,
                args.duration_sec,
                one_frame=args.probe_sec is not None,
            )
            if args.probe_sec is not None:
                with closing(
                    decoded_frames(
                        command,
                        fps=float(info["fps"]),
                        start_sec=start,
                        use_timestamps=True,
                    )
                ) as frames:
                    frame, timestamp = next(frames)
                destination = (
                    args.output_dir / "probes" / f"{entry['video_id']}_{identity}.jpg"
                )
                _write_image(destination, frame)
                row.update(
                    status="calibration_probe",
                    timestamp_sec=timestamp,
                    frame=str(destination.resolve()),
                )
            else:
                preflight_started = time.perf_counter()
                baseline = cv2.imread(profile["placeholder_frame"])
                if baseline is None:
                    raise ValueError("Unreadable placeholder reference")
                layout = capture_layout(profile)
                row["technical_signature"] = capture_technical_signature(
                    profile, layout_id=entry.get("layout_id"), layout=layout,
                    gallery_release_id=gallery_release["release_id"] if gallery_release else None,
                    capture_extractor_version=EXTRACTOR_VERSION,
                    suggestion_extractor_version=SUGGESTION_EXTRACTOR_VERSION,
                )
                preflight_tracker = capture_tracker(
                    profile, baseline, reference, info["fps"],
                    manual_intervals=profile.get("manual_layout_intervals"),
                )
                preflight_command = _decoder_command(
                    ffmpeg, info["url"], start, args.duration_sec,
                    sample_interval_sec=min(15.0, args.duration_sec / 3),
                )
                with closing(
                    decoded_frames(
                        preflight_command,
                        fps=1 / min(15.0, args.duration_sec / 3),
                        start_sec=start,
                        use_timestamps=True,
                    )
                ) as frames:
                    preflight = profile_compatibility(frames, preflight_tracker)
                performance["preflight_wall_seconds"] = time.perf_counter() - preflight_started
                row["layout_preflight"] = {
                    **preflight,
                    "profile_version": profile.get("version"),
                    "layout_id": entry.get("layout_id"),
                }
                checkpoint("layout_preflight_completed")
                if not preflight["compatible"]:
                    row.update(_incomplete_suggestion(entry["game_id"], preflight["reason"]))
                    row["pipeline_metrics"] = capture_stage_metrics(
                        row, metadata_status=metadata_status, preflight=preflight,
                        decode_attempts=decode_attempts,
                        reconstruction_started=reconstruction_started,
                    )
                    rows.append(row)
                    save_json(report_path, _report_payload(rows, len(entries)))
                    print(f"{entry['video_id']}: needs_review; {preflight['reason']}", flush=True)
                    continue
                result = None
                for attempt in range(3):
                    decode_attempts += 1
                    reconstruction_started = True
                    tracker = capture_tracker(
                        profile, baseline, reference, info["fps"],
                        manual_intervals=profile.get("manual_layout_intervals"),
                    )
                    attempt_diagnostics.append({"attempt": attempt + 1, "status": "in_progress"})
                    attempt_diagnostic = attempt_diagnostics[-1]
                    attempt_started = time.perf_counter()
                    attempt_performance = {
                        "attempt": attempt + 1, "decoded_frames": 0, "decoded_image_bytes": 0,
                        "decoder_wait_wall_seconds": 0.0, "detector_wall_seconds": 0.0,
                        "identity_wall_seconds": None,
                    }
                    performance["attempts"].append(attempt_performance)

                    def progress():
                        attempt_performance["wall_seconds"] = time.perf_counter() - attempt_started
                        attempt_diagnostic.update(
                            frames_examined=tracker.frames_examined,
                            anchor_frames=tracker.anchor_frames,
                            maximum_filled=tracker.maximum_filled,
                            swap_seen=tracker.swap_seen,
                        )
                        checkpoint("chronological_attempt_progress")

                    checkpoint("chronological_attempt_started")
                    try:
                        with closing(
                            _timed_frames(
                                decoded_frames(
                                    command,
                                    fps=float(info["fps"]),
                                    start_sec=start,
                                    use_timestamps=True,
                                ),
                                timing,
                                runtime,
                            )
                        ) as frames:
                            complete = find_complete_frame(
                                frames, tracker, timings=timing,
                                diagnostics=attempt_performance, on_progress=progress,
                            )
                            if complete is None:
                                if (
                                    attempt < 2
                                    and tracker.maximum_filled >= 8
                                    and not tracker.swap_seen
                                ):
                                    attempt_diagnostic["status"] = "abstained"
                                    print(
                                        f"{entry['video_id']}: retry {attempt + 1}/2 "
                                        "after incomplete transition",
                                        flush=True,
                                    )
                                    continue
                                result = _incomplete_suggestion(
                                    entry["game_id"],
                                    (
                                        "reciprocal_slot_artwork_movement"
                                        if getattr(tracker, "first_movement_event", None)
                                        else "slot_artwork_change_observed"
                                        if tracker.swap_seen
                                        else "layout_anchor_not_observed"
                                        if not tracker.anchor_frames
                                        else "no_observed_complete_transition"
                                    ),
                                    tracker=tracker,
                                )
                                attempt_diagnostic["status"] = "abstained"
                                break
                            first_frame, completion = complete
                            sampling_started = time.perf_counter()
                            sampled_frames, sampling_warnings = _sample_identity_frames(
                                frames, tracker, first_frame, completion,
                                timings=timing, runtime=runtime,
                            )
                            timing["sampling_wall_ms"] = (
                                time.perf_counter() - sampling_started
                            ) * 1000.0
                            first_samples = [
                                crops for crops, _ in tracker.completion_observations
                            ]
                            first_crops = first_samples[0]
                            identity_started = time.perf_counter()
                            observations, warnings = _identity_observations(
                                profile, layout, raw_game, tracker, first_frame,
                                completion, sampled_frames=sampled_frames,
                                gallery_dir=args.gallery_dir,
                                recognition_engine=recognition_engine,
                                runtime=runtime,
                            )
                            attempt_performance["identity_wall_seconds"] = time.perf_counter() - identity_started
                            warnings.extend(sampling_warnings)
                            manual_layout_assistance = deepcopy(
                                profile.get("manual_layout_intervals", [])
                            )
                            structural_validation_performed = not bool(
                                manual_layout_assistance
                            )
                            adaptive_layout = completion.get(
                                "adaptive_layout", getattr(tracker, "layout_state", None)
                            )
                            chronology_usable = (
                                structural_validation_performed
                                and completion.get("chronology_usable", True) is True
                                and (adaptive_layout is None
                                     or adaptive_layout.get("chronology_usable") is True)
                            )
                            provenance = {
                                "liquipedia_match_id": raw_game.get("liquipedia_match_id"),
                                "liquipedia_game_id": raw_game.get("liquipedia_game_id"),
                                "video_id": entry["video_id"],
                                "source_id": entry.get("source_id"),
                                "source_kind": entry.get("source_kind"),
                                "layout_id": entry.get("layout_id"),
                                "layout_version": profile.get("version"),
                                "slot_semantics": (
                                    "unverified_screen_geometry" if getattr(tracker, "layout_state", None) is not None
                                    else profile.get("slot_semantics")
                                ),
                                "layout_validated": (
                                    tracker.anchor_frames >= 3 and
                                    not tracker.swap_seen and
                                    bool(profile.get("version")) and
                                    structural_validation_performed
                                ),
                                "structural_validation_performed": structural_validation_performed,
                                "chronology_usable": chronology_usable,
                                "first_settled_timestamp_sec": completion["timestamp_sec"],
                                "capture_extractor_version": EXTRACTOR_VERSION,
                                "recognition_engine": getattr(
                                    recognition_engine, "engine_id", None
                                ),
                                "recognition_model_revision": getattr(
                                    recognition_engine, "model_revision", None
                                ),
                                "recognition_model_signature": getattr(
                                    recognition_engine, "artifact_signature", None
                                ),
                                "identity_preprocessing": identity_preprocessing,
                                "gallery_release_id": (
                                    gallery_release["release_id"]
                                    if gallery_release else None
                                ),
                                "gallery_source_release_id": (
                                    gallery_release.get("source_release_id")
                                    if gallery_release else None
                                ),
                                "gallery_artwork_type_counts": (
                                    gallery_release.get("artwork_type_counts")
                                    if gallery_release else None
                                ),
                                "gallery_broadcast_provenance_gaps": (
                                    gallery_release.get("broadcast_provenance_gaps")
                                    if gallery_release else None
                                ),
                                "video_match_verified": metadata_match is not None,
                                "video_match_confidence": (
                                    metadata_match["match_confidence"]
                                    if metadata_match else None
                                ),
                                "video_verification_mode": (
                                    metadata_match.get("verification_mode")
                                    if metadata_match else None
                                ),
                                "automatic_window": (
                                    args.start_sec is None and reference is None and
                                    args.probe_sec is None
                                ),
                                "manual_window_supplied": args.start_sec is not None,
                                "video_reference_supplied": reference is not None,
                                "manual_layout_assistance": manual_layout_assistance,
                                "fully_automatic_capture": (
                                    not profile.get("manual_layout_intervals")
                                    and args.start_sec is None and reference is None
                                ),
                                "layout_validation_mode": (
                                    "manual_crop_geometry" if profile.get("manual_layout_intervals")
                                    else "automatic_structure"
                                ),
                            }
                            with runtime.stage("chronology_reconstruction_ms"):
                                result = suggest_pick_order_from_game_evidence(
                                    raw_game,
                                    observations,
                                    provenance=provenance,
                                    complete_frame_verified=(
                                        not tracker.swap_seen and tracker.anchor_frames >= 3
                                    ),
                                    lock_events=tracker.lock_events,
                                    first_settled_timestamp_sec=completion["timestamp_sec"],
                                    require_lock_events=True,
                                )
                            result.update(completion)
                            result["chronology_usable"] = chronology_usable
                            result["identity_warnings"] = warnings
                            result["status"] = "needs_review"
                            _persist_evidence(
                                result,
                                first_frame,
                                first_crops,
                                output_dir=args.output_dir,
                                video_id=entry["video_id"],
                                identity=identity,
                                evidence_mode=args.evidence_mode,
                                lock_event_crops=tracker.lock_event_crops,
                                lock_events=tracker.lock_events,
                                identity_observation=next(iter(getattr(
                                    tracker, "completion_identity_observations", []
                                )), None),
                                identity_preprocessing=identity_preprocessing,
                                recognition_engine=recognition_engine,
                            )
                        attempt_diagnostic["status"] = (
                            "proposed_complete" if result.get("order_complete") else "abstained"
                        )
                        break
                    except (TimeoutError, RuntimeError) as exc:
                        attempt_diagnostic.update(status="failed", failure_type=type(exc).__name__)
                        if attempt == 2:
                            raise
                        print(f"{entry['video_id']}: retry {attempt + 1}/2", flush=True)
                    except BaseException as exc:
                        attempt_diagnostic["status"] = (
                            "failed" if isinstance(exc, Exception) else "interrupted"
                        )
                        raise
                    finally:
                        attempt_performance["wall_seconds"] = time.perf_counter() - attempt_started
                        attempt_diagnostic.update(
                            frames_examined=tracker.frames_examined,
                            anchor_frames=tracker.anchor_frames,
                            maximum_filled=tracker.maximum_filled,
                            swap_seen=tracker.swap_seen,
                        )
                        event = getattr(tracker, "first_movement_event", None)
                        if event is not None:
                            if args.evidence_mode == "crops":
                                try:
                                    event["crops"] = _persist_movement_crops(
                                        event, tracker.first_movement_crops,
                                        output_dir=args.output_dir, identity=identity,
                                    )
                                except (OSError, ValueError):
                                    event["crop_retention_failed"] = True
                            attempt_diagnostic["first_movement_event"] = event
                        checkpoint("chronological_attempt_finished")
                result["source_fps"] = info["fps"]
                row.update(result)
        except UnverifiedGameVodError as exc:
            metadata_status = "failed"
            row.update(_incomplete_suggestion(entry["game_id"], str(exc)))
        except VideoMetadataError as exc:
            row.update(failed_pick_order_result(
                game_id=entry["game_id"], reason=exc.failure_code,
            ))
            row["metadata_failure"] = exc.failure_code
        except Exception as exc:
            row.update(
                failed_pick_order_result(
                    game_id=entry["game_id"], reason=type(exc).__name__
                )
            )
        finally:
            if not metadata_stage_completed:
                performance["metadata_wall_seconds"] = time.perf_counter() - metadata_started
                metadata_status = "failed"
                checkpoint("metadata_failed")
        timing["full_game_wall_ms"] = (time.perf_counter() - game_started) * 1000.0
        runtime.sample_memory()
        if tracker is not None:
            row["capture_assistance"]["applied_intervals"] = deepcopy(
                getattr(tracker._layout_controller, "interventions", [])
            )
        row["timings_ms"] = timing
        row["memory_usage"] = runtime.memory
        row["timing_boundaries"] = {
            "decoder_wait_ms": "wall time waiting for streaming decoder; overlaps FFmpeg processing",
            "layout_detection_ms": "tracker observation and sampled layout validation; includes temporal tracking and tracker crop work",
            "post_completion_crop_extraction_ms": "additional source-resolution identity crop extraction after completion only",
            "matcher_ms": "team recognition scoring plus exhaustive roster assignment and validation",
            "roster_assignment_and_validation_ms": "matcher wall time minus engine score_team_ms when that counter is available",
            "chronology_reconstruction_ms": "seven-batch evidence reconstruction and validation",
            "memory_usage": "RSS sampled every 30 yielded frames and at stage boundaries; tree includes active decoder children; shared pages may be counted more than once",
            "stage_overlap": "engine preprocessing and inference are included in matcher_ms; stage timings are not additive",
        }
        if recognition_engine is not None:
            stats_after = getattr(recognition_engine, "stats", {})
            stat_names = (
                "forward_calls", "query_cache_hits", "reference_cache_hits",
                "preprocessing_ms", "inference_ms", "score_team_ms",
            )
            row["recognition_runtime"] = {
                "engine_id": recognition_engine.engine_id,
                "model_revision": getattr(recognition_engine, "model_revision", None),
                "artifact_signature": getattr(recognition_engine, "artifact_signature", None),
                "preprocessing": getattr(recognition_engine, "preprocessing", None),
                "deltas": {
                    name: stats_after.get(name, 0) - engine_stats_before.get(name, 0)
                    for name in stat_names
                },
            }
        row["pipeline_metrics"] = capture_stage_metrics(
            row, metadata_status=metadata_status, preflight=preflight,
            decode_attempts=decode_attempts,
            reconstruction_started=reconstruction_started,
        )
        rows.append(row)
        save_json(report_path, _report_payload(rows, len(entries)))
        detail = (
            f"order_complete={bool(row.get('order_complete'))}; "
            f"confidence={row.get('confidence', 0):.4f}"
            if args.probe_sec is None
            else f"timestamp_sec={row.get('timestamp_sec')}"
        )
        print(f"{entry['video_id']}: {row['status']}; {detail}", flush=True)
    save_json(report_path, _report_payload(rows, len(entries)))
    return (
        0
        if all(
            row.get("order_complete") or row.get("status") == "calibration_probe"
            for row in rows
        )
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
