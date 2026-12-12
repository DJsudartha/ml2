"""Layout resolution and hero identity extraction for complete draft capture."""

from __future__ import annotations

from contextlib import nullcontext
from copy import deepcopy
from pathlib import Path
import time
from typing import Any

import numpy as np

from backend.services.common.file_utils import load_json
from backend.services.data.broadcast_hero_names import read_broadcast_hero_names
from backend.services.data.complete_draft import (
    CompletionTracker,
    ReferenceCompletionTracker,
    analysis_image,
    portrait_similarity,
    resolve_slot_mapping,
)
from backend.services.data.hero_portrait_matcher import match_team_portraits
from backend.services.data.vod_pick_order_suggestions import (
    HERO_REFERENCE_GALLERY_DIR,
    hero_reference_paths,
    recognize_hero_crop,
)


def resolve_layout(profile: dict[str, Any]) -> dict[str, Any]:
    """Resolve a capture layout with its reusable variants and controller settings."""
    if profile.get("layout") is not None:
        layout = deepcopy(profile["layout"])
    else:
        layout = deepcopy(load_json(Path(profile["layouts_file"]))["layouts"][profile["layout_id"]])
    if layout.get("slots"):
        layout["slot_mapping"] = resolve_slot_mapping(layout)
    elif "slot_mapping" in layout:
        raise ValueError("slot_mapping cannot be configured without physical slot rectangles")
    identity_crop_geometry_verified = profile.get("identity_crop_geometry_verified") is True
    configured_identity_layouts = profile.get("identity_crop_geometry_profiles", [])
    if (not isinstance(configured_identity_layouts, list)
            or any(not isinstance(name, str) or not name for name in configured_identity_layouts)):
        raise ValueError("Confirmed identity crop profiles must be a list of layout IDs")
    confirmed_layout_ids = set(configured_identity_layouts)
    if identity_crop_geometry_verified and not confirmed_layout_ids:
        layout["identity_crop_geometry_verified"] = True
    else:
        layout.pop("identity_crop_geometry_verified", None)
    adaptive = {**layout.get("adaptive_panels", {}), **profile.get("adaptive_panels", {})}
    variants = profile.get("layouts")
    if variants is not None:
        if not isinstance(variants, dict) or not variants:
            raise ValueError("Capture profile layouts must be a nonempty registry")
        registered = deepcopy(variants)
        for registered_layout in registered.values():
            if not isinstance(registered_layout, dict):
                raise ValueError("Every registered capture layout must be an object")
            registered_layout["slot_mapping"] = resolve_slot_mapping(registered_layout)
        if confirmed_layout_ids - set(registered):
            raise ValueError("Confirmed identity crop profiles must exist in the layout registry")
        if confirmed_layout_ids:
            for name, registered_layout in registered.items():
                if name in confirmed_layout_ids:
                    registered_layout["identity_crop_geometry_verified"] = True
                else:
                    registered_layout.pop("identity_crop_geometry_verified", None)
            default_names = [name for name, item in registered.items() if item == layout]
            if any(name in confirmed_layout_ids for name in default_names):
                layout["identity_crop_geometry_verified"] = True
        elif identity_crop_geometry_verified:
            for registered_layout in registered.values():
                registered_layout["identity_crop_geometry_verified"] = True
        if layout not in registered.values():
            name = "capture_default"
            while name in registered:
                name += "_default"
            registered[name] = deepcopy(layout)
        adaptive.setdefault("enabled", True)
        adaptive["registry"] = {"layouts": registered}
    if adaptive:
        layout["adaptive_panels"] = adaptive
    return layout


def profile_with_asset_root(
    profile: dict[str, Any], asset_root: Path | None
) -> dict[str, Any]:
    resolved = dict(profile)
    if asset_root is None:
        return resolved
    for field in ("placeholder_frame", "layouts_file"):
        configured = resolved.get(field)
        if not configured:
            continue
        configured_path = Path(configured)
        if configured_path.is_absolute() or configured_path.is_file():
            continue
        candidate = asset_root / configured_path
        if candidate.is_file():
            resolved[field] = str(candidate)
    return resolved


def make_completion_tracker(
    layout: dict[str, Any],
    baseline: np.ndarray,
    reference: dict[str, Any] | None,
    source_fps: float,
) -> CompletionTracker | ReferenceCompletionTracker:
    if reference:
        import cv2

        image = cv2.imread(reference["frame"])
        if image is None:
            raise ValueError("Unreadable verified hero-reference frame")
        return ReferenceCompletionTracker(
            layout, image, minimum_frames=3, calibration_frame=baseline
        )
    return CompletionTracker(
        layout,
        baseline,
        minimum_frames=max(3, round(float(source_fps) * 0.15)),
    )


def sample_identity_frames(
    frames,
    tracker: CompletionTracker | ReferenceCompletionTracker,
    first_frame: np.ndarray,
    completion: dict[str, Any],
    *,
    timings: dict[str, float] | None = None,
    runtime: Any = None,
) -> tuple[list[tuple[np.ndarray, float]], list[str]]:
    """Take sparse in-memory observations; stop on role swaps or lost geometry."""
    samples = [(first_frame, completion["timestamp_sec"])]
    snapshots = getattr(tracker, "completion_identity_observations", [])
    tracker.sampled_identity_observations = [
        item for item in snapshots if item["timestamp_sec"] == completion["timestamp_sec"]
    ]
    if not tracker.sampled_identity_observations and hasattr(tracker, "identity_crops"):
        with runtime.stage("post_completion_crop_extraction_ms") if runtime else nullcontext():
            tracker.sampled_identity_observations = [tracker.identity_crops(
                first_frame, timestamp_sec=completion["timestamp_sec"]
            )]
    first_crops = tracker.pick_crops(first_frame)
    last_sample = float(completion["timestamp_sec"])
    deadline = last_sample + 2.5
    for frame, timestamp in frames:
        if timestamp > deadline:
            break
        if timestamp - last_sample < 0.5:
            continue
        analysis = analysis_image(frame)
        if hasattr(tracker, "validate_layout"):
            started = time.perf_counter()
            try:
                layout_valid = tracker.validate_layout(frame, timestamp)
            finally:
                if timings is not None:
                    timings["layout_detection_ms"] = timings.get("layout_detection_ms", 0.0) + (
                        time.perf_counter() - started
                    ) * 1000.0
            if not layout_valid:
                return samples, ["post_completion_swap_or_layout_change"]
        geometry_ok, _ = tracker.settled_card_geometry(analysis)
        current = tracker.pick_crops(frame)
        if not geometry_ok or any(
            portrait_similarity(first_crops[slot], current[slot]) < 0.65
            for slot in first_crops
        ):
            return samples, ["post_completion_swap_or_layout_change"]
        samples.append((frame, timestamp))
        if hasattr(tracker, "identity_crops"):
            with runtime.stage("post_completion_crop_extraction_ms") if runtime else nullcontext():
                tracker.sampled_identity_observations.append(
                    tracker.identity_crops(frame, timestamp_sec=timestamp)
                )
        last_sample = timestamp
        if len(samples) >= 3:
            break
    return samples, ([] if len(samples) >= 2 else ["identity_samples_not_time_separated"])


def identity_observations(
    profile: dict[str, Any],
    layout: dict[str, Any],
    raw_game: dict[str, Any],
    tracker: CompletionTracker | ReferenceCompletionTracker,
    first_frame: np.ndarray,
    completion: dict[str, Any],
    sampled_frames: list[tuple[np.ndarray, float]] | None = None,
    gallery_dir: Path = HERO_REFERENCE_GALLERY_DIR,
    recognition_engine: Any = None,
    verified_nonhero_references: dict[str, list[np.ndarray]] | None = None,
    runtime: Any = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Recognize the settled cards in memory; require repeated agreement."""
    mode = profile.get("identity_mode", "visual_reference")
    if recognition_engine is not None and (
        mode != "visual_reference" or profile.get("identity_assignment") != "team_unique"
    ):
        raise ValueError("Recognition engine requires visual_reference with team_unique")
    observations = []
    warnings = []
    if mode == "broadcast_names":
        active_layout = layout
        adaptive_state = getattr(tracker, "layout_state", None)
        if adaptive_state:
            registry = layout.get("adaptive_panels", {}).get("registry", {}).get("layouts", {})
            layout_id = adaptive_state.get("layout_id")
            if layout_id not in registry:
                return [], ["broadcast_name_layout_profile_unregistered"]
            active_layout = registry[layout_id]
        try:
            from rapidocr import RapidOCR
        except ImportError:
            return [], ["broadcast_name_ocr_dependency_missing"]
        engine = RapidOCR()
        frames = sampled_frames or tracker.completion_frames or [
            (first_frame, completion["timestamp_sec"])
        ]
        for frame, timestamp in frames:
            observations.extend(
                read_broadcast_hero_names(
                    frame, active_layout, raw_game, engine, timestamp_sec=timestamp
                )
            )
    elif mode == "visual_reference":
        preprocessing = profile.get("identity_preprocessing", "baseline")
        snapshots = (getattr(tracker, "sampled_identity_observations", [])
                     if sampled_frames else
                     getattr(tracker, "completion_identity_observations", []))
        if (preprocessing != "baseline" or recognition_engine is not None
                or verified_nonhero_references is not None):
            samples = [(item["crops"], item["timestamp_sec"]) for item in snapshots
                       if not item.get("layout_state") or
                       item["layout_state"].get("identity_slot_geometry_validated")]
            if not samples:
                return [], ["source_identity_snapshots_unavailable"]
        elif sampled_frames:
            samples = [
                (tracker.pick_crops(frame), timestamp)
                for frame, timestamp in sampled_frames
            ]
        else:
            samples = getattr(tracker, "completion_observations", [])
        if profile.get("identity_assignment") == "team_unique":
            cv2 = __import__("cv2")
            for team in ("blue", "red"):
                candidates = [str(hero) for hero in raw_game.get(f"{team}_picks", [])]
                references = {}
                for hero in candidates:
                    loaded = []
                    for path in hero_reference_paths(hero, gallery_dir=gallery_dir):
                        image = cv2.imread(str(path))
                        if image is not None:
                            loaded.append(image)
                    references[hero] = loaded
                samples_by_slot = {
                    f"{team}_pick{index}": [
                        crops[f"{team}_pick{index}"]
                        for crops, _ in samples
                        if f"{team}_pick{index}" in crops
                    ]
                    for index in range(1, 6)
                }
                scoring_before = getattr(recognition_engine, "stats", {}).get("score_team_ms")
                matcher_before = runtime.timings.get("matcher_ms", 0.0) if runtime else 0.0
                with runtime.stage("matcher_ms") if runtime else nullcontext():
                    assignment = match_team_portraits(
                        samples_by_slot, references, preprocessing=preprocessing,
                        engine=recognition_engine,
                        verified_nonhero_references=verified_nonhero_references,
                    )
                if runtime is not None and scoring_before is not None:
                    scoring_ms = recognition_engine.stats["score_team_ms"] - scoring_before
                    assignment_ms = runtime.timings["matcher_ms"] - matcher_before - scoring_ms
                    runtime.timings["roster_assignment_and_validation_ms"] = (
                        runtime.timings.get("roster_assignment_and_validation_ms", 0.0)
                        + max(0.0, assignment_ms)
                    )
                if not assignment.get("accepted"):
                    warnings.append(
                        f"{team}_team_portrait_assignment_"
                        f"{assignment.get('reason', 'rejected')}"
                    )
                for slot, match in assignment.get("slots", {}).items():
                    hero = match.get("hero")
                    excluded_indices = {
                        item["sample_index"] for item in match.get("excluded_observations", [])
                    }
                    slot_timestamps = [
                        timestamp for crops, timestamp in samples if slot in crops
                    ]
                    usable_timestamps = [
                        float(timestamp) for index, timestamp in enumerate(slot_timestamps)
                        if index not in excluded_indices
                    ]
                    observations.append({
                        "slot": slot,
                        "hero": hero,
                        "confidence": (
                            max(0.8, float(match.get("confidence", 0.0)))
                            if hero else float(match.get("confidence", 0.0))
                        ),
                        "source": "team_portrait_assignment",
                        "observations": int(match.get("observations", 0)),
                        "timestamp_sec": min(usable_timestamps) if usable_timestamps else None,
                        "last_observed_sec": max(usable_timestamps) if usable_timestamps else None,
                        "recognition_engine": assignment.get("recognition_engine"),
                        "excluded_observations": match.get("excluded_observations", []),
                        "best_candidate": match.get("assigned_candidate"),
                        "top_candidates": match.get("top_candidates", []),
                        "margin": match.get("margin"),
                        "assignment_margin": match.get("team_margin"),
                        "reason": match.get("reason"),
                    })
            if len([item for item in observations if item.get("hero")]) < 10:
                warnings.append("broadcast_art_gallery_incomplete_or_ambiguous")
            return observations, warnings
        for sample, timestamp in samples:
            for slot, crop in sample.items():
                team = slot.split("_")[0]
                candidates = list(raw_game.get(f"{team}_picks", []))
                match = (
                    recognize_hero_crop(crop, candidates)
                    if gallery_dir == HERO_REFERENCE_GALLERY_DIR else
                    recognize_hero_crop(crop, candidates, gallery_dir=gallery_dir)
                )
                if match.get("hero"):
                    observations.append({
                        "slot": slot,
                        "hero": match["hero"],
                        "confidence": match["confidence"],
                        "source": "canonical_or_confirmed_gallery",
                        "timestamp_sec": timestamp,
                    })
    else:
        raise ValueError(f"Unsupported game identity mode {mode}")

    grouped = {}
    for observation in observations:
        key = (observation["slot"], observation["hero"])
        grouped.setdefault(key, []).append(observation)
    stable = []
    for (slot, hero), seen in grouped.items():
        times = sorted({float(observation["timestamp_sec"])
                        for observation in seen})
        if len(times) < 2 or times[-1] - times[0] < 0.4:
            continue
        stable.append({
            "slot": slot,
            "hero": hero,
            "confidence": sum(float(item["confidence"]) for item in seen) / len(seen),
            "source": seen[0]["source"],
            "observations": len(seen),
            "timestamp_sec": times[0],
            "last_observed_sec": times[-1],
        })
    if mode == "visual_reference":
        rejected_slots = set()
        for team in ("blue", "red"):
            for hero in raw_game.get(f"{team}_picks", []):
                duplicates = sorted(
                    (item for item in stable
                     if item["slot"].startswith(f"{team}_")
                     and item["hero"] == hero),
                    key=lambda item: item["confidence"],
                    reverse=True,
                )
                if len(duplicates) < 2:
                    continue
                # One hero cannot occupy two pick cards on the same team.
                # Keep a clear stronger observation; otherwise reject both.
                keep = 1 if duplicates[0]["confidence"] - duplicates[1]["confidence"] >= 0.1 else 0
                rejected_slots.update(item["slot"] for item in duplicates[keep:])
                warnings.append(f"{team}_duplicate_visual_identity_{hero}")
        stable = [item for item in stable if item["slot"] not in rejected_slots]
    if mode == "visual_reference" and len(stable) < 10:
        warnings.append("broadcast_art_gallery_incomplete_or_ambiguous")
    return stable, warnings
