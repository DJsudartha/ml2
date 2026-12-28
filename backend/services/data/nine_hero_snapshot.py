"""Conservative selection and reconstruction for nine-hero draft snapshots.

This module consumes layout/commitment evidence produced by the existing capture
tracker. A candidate remains a review artifact: hero identity, draft commitment,
and chronological batch reconstruction are recorded as separate evidence.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from time import perf_counter
from typing import Any, Iterable

import cv2
import numpy as np

from backend.services.data.complete_draft import resolve_slot_mapping
from backend.services.data.hero_vision_recognition import (
    PREPROCESS_VERSION,
    hero_vision_preprocessed_preview,
)
from backend.services.modeling.pick_constants import PICK_BATCHES

ALL_LOGICAL_SLOTS = {
    f"{team}_pick{index}"
    for team in ("blue", "red")
    for index in range(1, 6)
}
NINE_LOGICAL_SLOTS = {
    *(f"blue_pick{index}" for index in range(1, 6)),
    *(f"red_pick{index}" for index in range(1, 5)),
}
MIN_STABILITY_SPAN_SEC = 0.4


def bind_reviewed_crop_geometry(
    profile_payload: dict[str, Any],
    profiles_path: Path,
    validation_report_path: Path,
    derivation_report_path: Path,
) -> dict[str, Any]:
    """Bind unchanged portrait coordinates to the owner-reviewed calibration record.

    The structural grid remains provisional; only the ten portrait rectangles in
    each reviewed variant receive identity-crop validation.
    """
    profiles_path = Path(profiles_path)
    validation_report_path = Path(validation_report_path)
    derivation_report_path = Path(derivation_report_path)
    profiles_sha = hashlib.sha256(profiles_path.read_bytes()).hexdigest()
    validation_bytes = validation_report_path.read_bytes()
    derivation_bytes = derivation_report_path.read_bytes()
    validation = json.loads(validation_bytes.decode("utf-8-sig"))
    derivation = json.loads(derivation_bytes.decode("utf-8-sig"))
    source_path = Path(validation.get("export_file", ""))
    if not source_path.is_file():
        raise ValueError("Owner-reviewed source profile export is unavailable")
    source_sha = hashlib.sha256(source_path.read_bytes()).hexdigest()
    if source_sha != validation.get("export_sha256"):
        raise ValueError("Owner-reviewed source profile hash mismatch")
    if derivation.get("source_export_sha256") != source_sha:
        raise ValueError("Derived profile does not reference the reviewed source export")
    if derivation.get("candidate_export_sha256") != profiles_sha:
        raise ValueError("Active profile export does not match its derivation report")

    source_payload = json.loads(source_path.read_text(encoding="utf-8-sig"))
    confirmed: dict[str, list[str]] = {}
    for task in validation.get("tasks", []):
        if not isinstance(task, dict) or task.get("geometry_confirmed_by_user") is not True:
            continue
        profile_key, layout_name = task.get("profile_key"), task.get("layout_name")
        source_profile = source_payload.get(profile_key)
        active_profile = profile_payload.get(profile_key)
        if not isinstance(source_profile, dict) or not isinstance(active_profile, dict):
            raise ValueError("Reviewed calibration profile is missing from the active export")
        source_layout = source_profile.get("layouts", {}).get(layout_name)
        active_layout = active_profile.get("layouts", {}).get(layout_name)
        if not isinstance(source_layout, dict) or not isinstance(active_layout, dict):
            raise ValueError("Reviewed layout variant is missing from the active export")
        if (
            source_layout.get("slots") != active_layout.get("slots")
            or source_layout.get("coordinate_space") != active_layout.get("coordinate_space")
            or source_layout.get("aspect_ratio") != active_layout.get("aspect_ratio")
            or len(active_layout.get("slots", {})) != 10
        ):
            raise ValueError("Active portrait rectangles differ from the owner-reviewed calibration")
        confirmed.setdefault(profile_key, []).append(layout_name)

    if not confirmed:
        raise ValueError("No owner-reviewed portrait geometry was found")
    for profile_key, names in confirmed.items():
        profile_payload[profile_key]["identity_crop_geometry_profiles"] = sorted(set(names))
    return {
        "validation_report_sha256": hashlib.sha256(validation_bytes).hexdigest(),
        "derivation_report_sha256": hashlib.sha256(derivation_bytes).hexdigest(),
        "source_profile_export_sha256": source_sha,
        "active_profile_export_sha256": profiles_sha,
        "confirmed_crop_profiles": {key: sorted(set(value)) for key, value in confirmed.items()},
        "structural_grid_status": "provisional",
    }


def _profile_mapping(profile: dict[str, Any]) -> dict[str, str]:
    bounds = profile.get("slot_bounds") or profile.get("slots")
    if not isinstance(bounds, dict):
        raise ValueError("Layout profile must include ten slot_bounds")
    layout = {"slots": bounds}
    if "slot_mapping" in profile:
        layout["slot_mapping"] = profile["slot_mapping"]
    mapping = resolve_slot_mapping(layout)
    if set(mapping) != set(bounds) or set(mapping.values()) != ALL_LOGICAL_SLOTS:
        raise ValueError("Layout slot mapping must be complete and unique")
    return mapping


def _valid_bounds(profile: dict[str, Any], frame_shape: tuple[int, ...]) -> dict[str, tuple[int, int, int, int]]:
    height, width = frame_shape[:2]
    raw = profile.get("slot_bounds") or profile.get("slots")
    if not isinstance(raw, dict) or set(raw) != ALL_LOGICAL_SLOTS:
        raise ValueError("Layout profile must provide ten physical portrait rectangles")
    resolved = {}
    for physical, values in raw.items():
        if not isinstance(values, (list, tuple)) or len(values) != 4:
            raise ValueError(f"Invalid rectangle for {physical}")
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
               for v in values):
            raise ValueError(f"Invalid rectangle for {physical}")
        x, y, w, h = (int(round(v)) for v in values)
        if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > width or y + h > height:
            raise ValueError(f"Portrait rectangle out of frame for {physical}")
        resolved[physical] = (x, y, w, h)
    return resolved


def _observation_rejections(
    observation: dict[str, Any],
    profile: dict[str, Any],
) -> list[str]:
    reasons = []
    expected = NINE_LOGICAL_SLOTS
    if observation.get("geometry_validated") is not True:
        reasons.append("layout_geometry_unvalidated")
    try:
        mapping = _profile_mapping(profile)
    except (TypeError, ValueError):
        mapping = {}
        reasons.append("slot_mapping_invalid")
    if observation.get("slot_mapping") != mapping:
        reasons.append("observed_slot_mapping_mismatch")
    if observation.get("profile_id") != profile.get("profile_id"):
        reasons.append("layout_profile_mismatch")

    locked = observation.get("locked_slots")
    if not isinstance(locked, list) or len(locked) != 9 or set(locked) != expected:
        reasons.append("nine_distinct_lock_events_required")
    visible = observation.get("visible_hero_slots")
    if not isinstance(visible, list) or len(visible) != 9 or set(visible) != expected:
        reasons.append("nine_hero_portraits_not_visible")
    obstructed = observation.get("obstructed_slots")
    if isinstance(obstructed, list) and any(slot in expected for slot in obstructed):
        reasons.append("portrait_obstructed")
    elif obstructed is not None and not isinstance(obstructed, list):
        reasons.append("slot_obstruction_evidence_invalid")
    r5_evidence = observation.get("r5_state_evidence")
    if observation.get("r5_locked") is not False:
        reasons.append(
            "r5_already_committed" if observation.get("r5_locked") is True
            else "r5_commitment_state_unknown"
        )
    elif (
        not isinstance(r5_evidence, dict)
        or r5_evidence.get("status") != "verified_uncommitted"
        or r5_evidence.get("verified") is not True
        or r5_evidence.get("placeholder_observed") is not True
        or r5_evidence.get("stable_lock_event") is not False
        or r5_evidence.get("hero_art_visible") is not False
    ):
        reasons.append("r5_commitment_state_unknown")
    if observation.get("pre_swap_confirmed") is not True:
        reasons.append("pre_swap_state_unverified")

    events = observation.get("lock_events")
    event_slots = set()
    valid_events = isinstance(events, list) and len(events) == 9
    if valid_events:
        for event in events:
            if not isinstance(event, dict):
                valid_events = False
                break
            slot = event.get("slot")
            when = event.get("timestamp_sec")
            stable_through = event.get("stable_through_sec")
            if (
                slot not in expected
                or slot in event_slots
                or event.get("placeholder_observed") is not True
                or event.get("final_slot_verified") is not True
                or event.get("final_artwork_persisted") is not True
                or event.get("visual_change_before_lock") is True
                or event.get("visual_change_after_lock") is True
                or isinstance(when, bool)
                or not isinstance(when, (int, float))
                or not math.isfinite(when)
                or isinstance(stable_through, bool)
                or not isinstance(stable_through, (int, float))
                or not math.isfinite(stable_through)
                or stable_through < when
            ):
                valid_events = False
                break
            event_slots.add(slot)
    if not valid_events or event_slots != expected:
        reasons.append("nine_distinct_lock_events_required")
    signatures = observation.get("slot_signatures")
    if (
        not isinstance(signatures, dict)
        or set(signatures) != expected
        or any(not isinstance(value, str) or not value for value in signatures.values())
    ):
        reasons.append("slot_stability_evidence_missing")
    timestamp = observation.get("timestamp_sec")
    if isinstance(timestamp, bool) or not isinstance(timestamp, (int, float)) or not math.isfinite(timestamp):
        reasons.append("invalid_timestamp")
    elif valid_events and any(event["stable_through_sec"] > timestamp for event in events):
        reasons.append("lock_event_after_candidate_frame")
    return sorted(set(reasons))


def plan_snapshot_search_windows(
    start_sec: float,
    authorized_end_sec: float,
    initial_window_sec: float,
    extension_window_sec: float,
) -> list[dict[str, float]]:
    """Partition one authorized game interval into sequential bounded decode windows."""
    values = (start_sec, authorized_end_sec, initial_window_sec, extension_window_sec)
    if any(isinstance(value, bool) or not isinstance(value, (int, float))
           or not math.isfinite(value) for value in values):
        raise ValueError("Snapshot search bounds must be finite numbers")
    if start_sec < 0 or authorized_end_sec <= start_sec:
        raise ValueError("Authorized footage bounds must form a positive interval")
    if initial_window_sec <= 0 or extension_window_sec <= 0:
        raise ValueError("Snapshot search windows must be positive")
    windows = []
    current = float(start_sec)
    duration = float(initial_window_sec)
    while current < authorized_end_sec:
        end = min(float(authorized_end_sec), current + duration)
        if end <= current:
            raise ValueError("Snapshot search window failed to advance")
        windows.append({"start_sec": current, "end_sec": end})
        current = end
        duration = float(extension_window_sec)
    return windows


def search_window_coverage_complete(
    start_sec: float,
    end_sec: float,
    first_evaluated_timestamp_sec: float | None,
    last_evaluated_timestamp_sec: float | None,
    sample_fps: float,
) -> bool:
    """Require samples near both boundaries before claiming a window was searched."""
    values = (start_sec, end_sec, sample_fps)
    if any(
        isinstance(value, bool) or not isinstance(value, (int, float))
        or not math.isfinite(value)
        for value in values
    ) or sample_fps <= 0 or end_sec <= start_sec:
        raise ValueError("Search-window coverage bounds and sample rate must be positive and finite")
    if (
        first_evaluated_timestamp_sec is None
        or last_evaluated_timestamp_sec is None
        or isinstance(first_evaluated_timestamp_sec, bool)
        or isinstance(last_evaluated_timestamp_sec, bool)
        or not isinstance(first_evaluated_timestamp_sec, (int, float))
        or not isinstance(last_evaluated_timestamp_sec, (int, float))
        or not math.isfinite(first_evaluated_timestamp_sec)
        or not math.isfinite(last_evaluated_timestamp_sec)
        or last_evaluated_timestamp_sec < first_evaluated_timestamp_sec
    ):
        return False
    boundary_tolerance_sec = 1.5 / sample_fps
    return (
        start_sec - boundary_tolerance_sec
        <= first_evaluated_timestamp_sec
        <= start_sec + boundary_tolerance_sec
        and end_sec - boundary_tolerance_sec
        <= last_evaluated_timestamp_sec
        <= end_sec + boundary_tolerance_sec
    )


def snapshot_search_stop_reason(
    *,
    accepted_snapshot: bool = False,
    verified_draft_end: bool = False,
    backward_search_complete: bool = False,
    authorized_footage_exhausted: bool = False,
    acquisition_error: bool = False,
) -> str | None:
    """Return a permitted terminal reason, or None while more search is required."""
    if accepted_snapshot:
        return "accepted_snapshot"
    if acquisition_error:
        return "acquisition_error"
    if verified_draft_end and backward_search_complete:
        return "verified_draft_end_after_backward_search"
    if authorized_footage_exhausted:
        return "authorized_footage_exhausted"
    return None


def stable_snapshot_candidates(
    observations: Iterable[dict[str, Any]],
    layout_profiles: dict[str, dict[str, Any]],
    *,
    minimum_stability_span_sec: float = MIN_STABILITY_SPAN_SEC,
    maximum_candidates: int = 60,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Return stable, distinct-frame candidates in time order, bounded for scoring."""
    if not math.isfinite(minimum_stability_span_sec) or minimum_stability_span_sec <= 0:
        raise ValueError("minimum_stability_span_sec must be positive")
    if type(maximum_candidates) is not int or maximum_candidates < 1:
        raise ValueError("maximum_candidates must be a positive integer")
    previous = None
    candidates = []
    rejection_counts: dict[str, int] = {}
    eligible = 0
    examined = 0
    for observation in observations:
        examined += 1
        if not isinstance(observation, dict):
            rejection_counts["invalid_observation"] = rejection_counts.get("invalid_observation", 0) + 1
            previous = None
            continue
        profile_id = observation.get("profile_id")
        profile = layout_profiles.get(profile_id) if isinstance(profile_id, str) else None
        reasons = ["layout_profile_unknown"] if not isinstance(profile, dict) else _observation_rejections(observation, profile)
        if reasons:
            for reason in reasons:
                rejection_counts[reason] = rejection_counts.get(reason, 0) + 1
            previous = None
            continue
        eligible += 1
        timestamp = float(observation["timestamp_sec"])
        signature = (
            profile_id,
            tuple(sorted(observation["slot_mapping"].items())),
            tuple(sorted(observation["locked_slots"])),
            tuple(sorted(observation["slot_signatures"].items())),
            json.dumps(observation["r5_state_evidence"], sort_keys=True, separators=(",", ":")),
            tuple(sorted(
                (event["slot"], float(event["timestamp_sec"]))
                for event in observation["lock_events"]
            )),
        )
        run_start = timestamp
        if previous is not None:
            previous_timestamp, previous_signature, previous_run_start = previous
            if timestamp > previous_timestamp and signature == previous_signature:
                # Span is measured from the start of the identical run, not the prior frame.
                run_start = previous_run_start
                if timestamp - run_start >= minimum_stability_span_sec:
                    candidates.append({
                        **observation,
                        "commitment_verified": True,
                        "candidate_readiness": "provisional_pending_identity_and_content_checks",
                    })
                    if len(candidates) >= maximum_candidates:
                        break
            elif timestamp <= previous_timestamp:
                rejection_counts["duplicate_or_nonmonotonic_timestamp"] = (
                    rejection_counts.get("duplicate_or_nonmonotonic_timestamp", 0) + 1
                )
                continue
        previous = (timestamp, signature, run_start)
    if not candidates:
        rejection_counts["insufficient_distinct_temporal_evidence"] = (
            rejection_counts.get("insufficient_distinct_temporal_evidence", 0) + 1
        )
    return candidates, {
        "frames_examined": examined,
        "eligible_observations": eligible,
        "candidate_count": len(candidates),
        "rejection_counts": rejection_counts,
        "stability_observations": 2 if candidates else (0 if previous is None else 1),
    }


def select_snapshot_candidate(
    observations: Iterable[dict[str, Any]],
    layout_profiles: dict[str, dict[str, Any]],
    *,
    minimum_stability_span_sec: float = MIN_STABILITY_SPAN_SEC,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Select the first frame in a stable pair of distinct valid nine-pick observations."""
    candidates, metrics = stable_snapshot_candidates(
        observations,
        layout_profiles,
        minimum_stability_span_sec=minimum_stability_span_sec,
        maximum_candidates=1,
    )
    return (candidates[0] if candidates else None), metrics


def observation_from_tracker(
    tracker: Any,
    frame: np.ndarray,
    timestamp_sec: float,
    *,
    profile_id: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Adapt existing temporal lock and geometry state into a snapshot observation."""

    state = getattr(tracker, "layout_state", None)
    active_layout = getattr(tracker, "_active_geometry_layout", {})
    mapping = dict(getattr(tracker, "_active_slot_mapping", {}))
    if set(mapping) != ALL_LOGICAL_SLOTS or set(mapping.values()) != ALL_LOGICAL_SLOTS:
        raise ValueError("Active tracker does not have a complete slot mapping")
    adaptive_ok = bool(
        state
        and state.get("accepted") is True
        and state.get("slot_mapping_validated") is True
        and state.get("identity_slot_geometry_validated") is True
    )
    manual_ok = (
        state is None and active_layout.get("identity_crop_geometry_verified") is True
    )
    geometry_validated = adaptive_ok or manual_ok

    events = tracker.verified_lock_events(float(timestamp_sec), tracker.previous)
    valid_events = []
    for event in events:
        slot = event.get("slot")
        if slot in NINE_LOGICAL_SLOTS and event.get("final_artwork_persisted") is True:
            valid_events.append(event)
    locked_slots = sorted({event["slot"] for event in valid_events})
    visible_slots = sorted(set(getattr(tracker, "previous", {})) & NINE_LOGICAL_SLOTS)
    current_layout_id = (
        state.get("layout_id") if isinstance(state, dict) else profile_id
    )
    identity = tracker.identity_crops(frame, timestamp_sec=timestamp_sec)
    logical_bounds = identity.get("source_bounds", {})
    physical_bounds = {
        physical: list(logical_bounds[logical])
        for physical, logical in mapping.items()
        if logical in logical_bounds
    }
    signatures = {
        event["slot"]: hashlib.sha256(
            tracker.lock_candidates[event["slot"]]["first_crop"].tobytes()
        ).hexdigest()
        for event in valid_events
        if event["slot"] in tracker.lock_candidates
    }
    lock_events = [
        event for event in valid_events
        if event.get("placeholder_observed") is True
        and event.get("final_slot_verified") is True
        and event.get("final_artwork_persisted") is True
    ]
    r5_event = next((event for event in events if event.get("slot") == "red_pick5"), {})
    r5_hero_visible = "red_pick5" in getattr(tracker, "previous", {})
    r5_stable_lock = bool(
        r5_event.get("final_slot_verified") is True
        and r5_event.get("final_artwork_persisted") is True
    )
    r5_placeholder_observed = r5_event.get("placeholder_observed") is True
    r5_uncommitted = (
        r5_placeholder_observed
        and not r5_stable_lock
        and not r5_hero_visible
        and "red_pick5" not in getattr(tracker, "lock_event_crops", {})
    )
    r5_state_evidence = {
        "status": "verified_uncommitted" if r5_uncommitted else
                  "verified_committed" if r5_stable_lock else "unknown",
        "evidence_source": "completion_tracker_placeholder_and_persistence_state",
        "placeholder_observed": r5_placeholder_observed,
        "stable_lock_event": r5_stable_lock,
        "hero_art_visible": r5_hero_visible,
        "verified": r5_uncommitted or r5_stable_lock,
    }
    observation = {
        "timestamp_sec": float(timestamp_sec),
        "profile_id": current_layout_id,
        "geometry_validated": geometry_validated,
        "slot_mapping": mapping,
        "locked_slots": locked_slots,
        "visible_hero_slots": visible_slots,
        # The tracker verifies persistent artwork/locks, not semantic portrait
        # content. Keep obstruction unknown until recognition gates inspect crops.
        "obstructed_slots": None,
        "slot_content_status": "unknown_pending_identity_recognition",
        "r5_locked": True if r5_stable_lock else False if r5_uncommitted else None,
        "r5_state_evidence": r5_state_evidence,
        "pre_swap_confirmed": getattr(tracker, "swap_seen", None) is False,
        "slot_signatures": signatures,
        "lock_events": lock_events,
    }
    profile = {
        "profile_id": current_layout_id,
        "slot_mapping": mapping,
        "slot_bounds": physical_bounds,
        "geometry_source": "registered_adaptive_profile" if adaptive_ok else "confirmed_manual_profile",
    }
    return observation, profile


def recognize_nine_hero_snapshot(
    crops_by_logical_slot: dict[str, np.ndarray],
    final_rosters: dict[str, list[str]],
    engine: Any,
    *,
    gallery_dir: Path,
    hero_icon_dir: Path | None = None,
    slot_mapping: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Use existing roster-constrained gates; the missing red slot is never scored as a hero."""
    from backend.services.data.hero_portrait_matcher import match_team_portraits
    from backend.services.data.vod_pick_order_suggestions import hero_reference_paths

    if set(crops_by_logical_slot) != NINE_LOGICAL_SLOTS:
        return {"accepted": False, "reason": "nine_source_resolution_crops_required"}
    if slot_mapping is None:
        slot_mapping = {slot: slot for slot in ALL_LOGICAL_SLOTS}
    references_by_team = {}
    for team in ("blue", "red"):
        roster = final_rosters.get(team)
        if not isinstance(roster, list) or len(roster) != 5 or len(set(roster)) != 5:
            return {"accepted": False, "reason": f"{team}_final_roster_invalid"}
        references = {}
        for hero in roster:
            images = []
            for path in hero_reference_paths(
                hero, gallery_dir=gallery_dir, hero_icon_dir=hero_icon_dir
            ):
                image = cv2.imread(str(path), cv2.IMREAD_COLOR)
                if image is not None:
                    images.append(image)
            if not images:
                return {"accepted": False, "reason": f"reference_gallery_missing:{hero}"}
            references[hero] = images
        references_by_team[team] = references

    blue_slots = {
        f"blue_pick{index}": [crops_by_logical_slot[f"blue_pick{index}"]]
        for index in range(1, 6)
    }
    engine_score_before = float(getattr(engine, "stats", {}).get("score_team_ms", 0.0))
    team_match_started = perf_counter()
    blue = match_team_portraits(
        blue_slots,
        references_by_team["blue"],
        engine=engine,
        preprocessing=getattr(engine, "preprocessing", "baseline"),
    )
    red_slots = {
        f"red_pick{index}": [crops_by_logical_slot[f"red_pick{index}"]]
        for index in range(1, 5)
    }
    red_slots["red_pick5"] = []
    red = match_team_portraits(
        red_slots,
        references_by_team["red"],
        engine=engine,
        preprocessing=getattr(engine, "preprocessing", "baseline"),
    )
    team_match_wall_ms = (perf_counter() - team_match_started) * 1000
    engine_score_after = float(getattr(engine, "stats", {}).get("score_team_ms", 0.0))
    assignment_wall_ms = max(0.0, team_match_wall_ms - (engine_score_after - engine_score_before))
    red_rows = red.get("slots", {})
    accepted_red = [
        red_rows.get(f"red_pick{index}", {}).get("hero")
        for index in range(1, 5)
    ]
    red_ok = (
        all(isinstance(hero, str) for hero in accepted_red)
        and len(set(accepted_red)) == 4
        and set(accepted_red) <= set(final_rosters["red"])
        and red.get("team_margin", 0.0) >= 0.01
        and red_rows.get("red_pick5", {}).get("hero") is None
        and red_rows.get("red_pick5", {}).get("reason") == "no_usable_portrait_samples"
        and all(red_rows[f"red_pick{index}"].get("observations", 0) == 1
                for index in range(1, 5))
    )
    identities = {}
    if blue.get("accepted") is True:
        identities.update({slot: row["hero"] for slot, row in blue["slots"].items()})
    if red_ok:
        identities.update({
            f"red_pick{index}": red_rows[f"red_pick{index}"]["hero"]
            for index in range(1, 5)
        })
    if blue.get("accepted") is not True or not red_ok:
        return {
            "accepted": False,
            "reason": "team_identity_assignment_rejected",
            "slot_content_status": "not_certified",
            "roster_assignment_wall_ms": round(assignment_wall_ms, 3),
            "blue_assignment": blue,
            "red_four_of_five_assignment": red,
            "engine_id": getattr(engine, "engine_id", None),
        }
    physical_identities = {
        physical: identities[logical]
        for physical, logical in slot_mapping.items()
        if logical in identities
    }
    reconstruction = reconstruct_seven_batches(
        physical_identities,
        final_rosters,
        slot_mapping=slot_mapping,
    )
    return {
        "accepted": True,
        "blue_assignment": blue,
        "red_four_of_five_assignment": red,
        "recognized_identities": identities,
        "identity_count": len(identities),
        "slot_content_status": "all_nine_passed_existing_identity_gates",
        "roster_assignment_wall_ms": round(assignment_wall_ms, 3),
        "r5": reconstruction["r5"],
        "batches": reconstruction["batches"],
        "commitment_verified": False,
        "chronology_status": "proposed_until_independent_owner_review",
        "engine_id": getattr(engine, "engine_id", None),
    }


def reconstruct_seven_batches(
    observed_heroes_by_physical_slot: dict[str, str],
    final_rosters: dict[str, list[str]],
    *,
    slot_mapping: dict[str, str],
) -> dict[str, Any]:
    """Map nine accepted identities to canonical batches; infer only singleton R5."""
    if not isinstance(slot_mapping, dict) or set(slot_mapping) != ALL_LOGICAL_SLOTS:
        raise ValueError("slot_mapping must cover every physical slot exactly once")
    if set(slot_mapping.values()) != ALL_LOGICAL_SLOTS or len(set(slot_mapping.values())) != 10:
        raise ValueError("slot_mapping must be complete and unique")
    r5_physical = next(
        (physical for physical, logical in slot_mapping.items() if logical == "red_pick5"),
        None,
    )
    expected_physical = set(slot_mapping) - {r5_physical}
    if set(observed_heroes_by_physical_slot) != expected_physical:
        raise ValueError("Exactly the nine pre-R5 physical slots must have accepted identities")

    logical: dict[str, str] = {}
    for physical, hero in observed_heroes_by_physical_slot.items():
        if not isinstance(hero, str) or not hero.strip():
            raise ValueError(f"Unknown identity in {physical}")
        logical_slot = slot_mapping[physical]
        logical[logical_slot] = hero
    if len(set(logical.values())) != 9:
        raise ValueError("Nine visible identities must be distinct")
    if set(logical) != NINE_LOGICAL_SLOTS:
        raise ValueError("Observed identities do not map to five blue and four red slots")

    normalized_rosters = {}
    for team in ("blue", "red"):
        heroes = final_rosters.get(team)
        if (
            not isinstance(heroes, list)
            or len(heroes) != 5
            or any(not isinstance(hero, str) or not hero.strip() for hero in heroes)
            or len(set(heroes)) != 5
        ):
            raise ValueError(f"{team} final roster must contain five distinct verified heroes")
        normalized_rosters[team] = set(heroes)
    if {hero for slot, hero in logical.items() if slot.startswith("blue_")} != normalized_rosters["blue"]:
        raise ValueError("Blue recognized identities do not match the verified final roster")
    observed_red = {hero for slot, hero in logical.items() if slot.startswith("red_")}
    if not observed_red <= normalized_rosters["red"]:
        raise ValueError("Red recognized identities do not match the verified final roster")
    missing_red = normalized_rosters["red"] - observed_red
    if len(missing_red) != 1:
        raise ValueError("Final red roster must leave exactly one R5 hero")
    inferred_r5 = next(iter(missing_red))

    by_turn = {}
    source_by_turn = {}
    for logical_slot, hero in logical.items():
        team, pick = logical_slot.split("_pick")
        by_turn[(team, int(pick))] = hero
        source_by_turn[(team, int(pick))] = "recognized"
    by_turn[("red", 5)] = inferred_r5
    source_by_turn[("red", 5)] = "roster_set_difference"

    batches = []
    for batch_index, batch in enumerate(PICK_BATCHES, start=1):
        picks = []
        for team, order, _turn_index in batch:
            key = (team, order)
            picks.append({
                "slot": f"{team}_pick{order}",
                "hero": by_turn[key],
                "source": source_by_turn[key],
            })
        batches.append({"batch": batch_index, "picks": picks})
    return {
        "status": "reconstructed",
        "batches": batches,
        "r5": {"hero": inferred_r5, "source": "roster_set_difference"},
        "commitment_verified": False,
        "chronology_label": "proposed_from_pre_R5_slot_mapping_pending_independent_review",
    }


def unresolved_seven_batches(reason: str) -> dict[str, Any]:
    """Represent a rejected or unscored snapshot without inventing hero labels."""
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("An unresolved reconstruction reason is required")
    batches = []
    for batch_index, batch in enumerate(PICK_BATCHES, start=1):
        picks = []
        for team, order, _turn_index in batch:
            slot = f"{team}_pick{order}"
            picks.append({
                "slot": slot,
                "hero": None,
                "status": "unresolved",
                "source": "unresolved",
                "reason": reason,
            })
        batches.append({"batch": batch_index, "picks": picks})
    return {
        "status": "unresolved",
        "reason": reason,
        "unresolved_slots": sorted(NINE_LOGICAL_SLOTS),
        "unresolved_batches": list(range(1, len(PICK_BATCHES) + 1)),
        "batches": batches,
        "commitment_verified": False,
    }


def _write_compact_jpeg(path: Path, image: np.ndarray, *, max_bytes: int = 1_900_000) -> dict[str, Any]:
    for quality in (90, 84, 78, 70, 62, 54):
        success, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
        if not success:
            raise OSError(f"Unable to encode review image: {path.name}")
        if len(encoded) <= max_bytes:
            path.write_bytes(encoded.tobytes())
            return {
                "path": str(path.resolve()),
                "sha256": hashlib.sha256(encoded.tobytes()).hexdigest(),
                "bytes": len(encoded),
                "quality": quality,
            }
    scale = min(1.0, 1500 / max(image.shape[:2]))
    resized = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    for quality in (70, 62, 54, 46):
        success, encoded = cv2.imencode(".jpg", resized, [cv2.IMWRITE_JPEG_QUALITY, quality])
        if success and len(encoded) <= max_bytes:
            path.write_bytes(encoded.tobytes())
            return {
                "path": str(path.resolve()),
                "sha256": hashlib.sha256(encoded.tobytes()).hexdigest(),
                "bytes": len(encoded),
                "quality": quality,
                "review_image_resized": True,
            }
    raise OSError(f"Could not fit review image under {max_bytes} bytes")


def _make_crop_contact_sheet(crops: list[tuple[str, np.ndarray]]) -> np.ndarray:
    cell_w, cell_h, label_h, columns = 180, 220, 28, 3
    rows = math.ceil(len(crops) / columns)
    sheet = np.full((rows * (cell_h + label_h), columns * cell_w, 3), 246, dtype=np.uint8)
    for index, (slot, crop) in enumerate(crops):
        x, y = (index % columns) * cell_w, (index // columns) * (cell_h + label_h)
        h, w = crop.shape[:2]
        scale = min((cell_w - 16) / max(w, 1), (cell_h - 12) / max(h, 1))
        resized = cv2.resize(crop, (max(1, round(w * scale)), max(1, round(h * scale))),
                             interpolation=cv2.INTER_AREA)
        px, py = x + (cell_w - resized.shape[1]) // 2, y + label_h + (cell_h - resized.shape[0]) // 2
        sheet[py:py + resized.shape[0], px:px + resized.shape[1]] = resized
        cv2.putText(sheet, slot.replace("_pick", " "), (x + 8, y + 20),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.55, (28, 42, 58), 1, cv2.LINE_AA)
    return sheet

def _save_candidate(
    candidate: dict[str, Any],
    layout_profiles: dict[str, dict[str, Any]],
    output_dir: Path,
) -> dict[str, Any]:
    frame_path = Path(candidate["frame_path"])
    frame = cv2.imread(str(frame_path), cv2.IMREAD_COLOR)
    if frame is None:
        raise ValueError(f"Unable to read candidate source frame: {frame_path}")
    profile = layout_profiles[candidate["profile_id"]]
    mapping = _profile_mapping(profile)
    bounds = _valid_bounds(profile, frame.shape)
    output_dir.mkdir(parents=True, exist_ok=True)
    if any(output_dir.iterdir()):
        raise FileExistsError(f"Refusing to overwrite nonempty output directory: {output_dir}")
    original_path = output_dir / "original-frame.png"
    if not cv2.imwrite(str(original_path), frame, [cv2.IMWRITE_PNG_COMPRESSION, 3]):
        raise OSError("Unable to write original candidate frame")
    crops_dir = output_dir / "crops"
    crops_dir.mkdir()
    model_inputs_dir = output_dir / "model-inputs"
    model_inputs_dir.mkdir()
    crop_files = []
    review_crops = []
    annotated = frame.copy()
    for physical, logical in sorted(mapping.items(), key=lambda item: item[1]):
        x, y, width, height = bounds[physical]
        color = (48, 178, 81) if logical in NINE_LOGICAL_SLOTS else (130, 130, 130)
        cv2.rectangle(annotated, (x, y), (x + width - 1, y + height - 1), color, 2)
        cv2.putText(annotated, logical.replace("_pick", " "), (x, max(20, y - 5)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.52, color, 2, cv2.LINE_AA)
        if logical not in NINE_LOGICAL_SLOTS:
            continue
        crop = frame[y:y + height, x:x + width].copy()
        path = crops_dir / f"{logical}.png"
        if not cv2.imwrite(str(path), crop, [cv2.IMWRITE_PNG_COMPRESSION, 3]):
            raise OSError(f"Unable to write crop {logical}")
        preprocessed = hero_vision_preprocessed_preview(crop)
        preprocessed_path = model_inputs_dir / f"{logical}.png"
        if not cv2.imwrite(
            str(preprocessed_path), preprocessed, [cv2.IMWRITE_PNG_COMPRESSION, 3]
        ):
            raise OSError(f"Unable to write preprocessed crop {logical}")
        crop_files.append({
            "slot": logical,
            "physical_slot": physical,
            "path": str(path.resolve()),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "source_bounds": [x, y, width, height],
            "shape": list(crop.shape),
            "preprocessed_path": str(preprocessed_path.resolve()),
            "preprocessed_sha256": hashlib.sha256(preprocessed_path.read_bytes()).hexdigest(),
            "preprocessed_shape": list(preprocessed.shape),
            "preprocessing": PREPROCESS_VERSION,
        })
        review_crops.append((logical, crop))
    annotated_path = _write_compact_jpeg(output_dir / "annotated-frame.jpg", annotated)
    sheet_path = _write_compact_jpeg(
        output_dir / "nine-portrait-contact-sheet.jpg",
        _make_crop_contact_sheet(review_crops),
    )
    return {
        "timestamp_sec": float(candidate["timestamp_sec"]),
        "profile_id": candidate["profile_id"],
        "candidate_readiness": candidate.get(
            "candidate_readiness", "provisional_pending_identity_and_content_checks"
        ),
        "slot_content_status": candidate.get(
            "slot_content_status", "unknown_pending_identity_recognition"
        ),
        "frame_path": str(original_path.resolve()),
        "frame_sha256": hashlib.sha256(original_path.read_bytes()).hexdigest(),
        "frame_shape": list(frame.shape),
        "annotated_frame": annotated_path,
        "portrait_contact_sheet": sheet_path,
        "preprocessing": PREPROCESS_VERSION,
        "r5_committed": (
            False if candidate.get("r5_locked") is False else
            True if candidate.get("r5_locked") is True else None
        ),
        "r5_commitment_evidence": candidate.get("r5_state_evidence"),
        "commitment_events": candidate.get("lock_events"),
        "commitment_verified": candidate.get("commitment_verified") is True,
        "pre_swap_confirmed": candidate.get("pre_swap_confirmed") is True,
        "crop_files": crop_files,
    }


def run_frame_manifest(frame_manifest: Path, output_dir: Path) -> tuple[int, dict[str, Any]]:
    payload = json.loads(frame_manifest.read_text(encoding="utf-8-sig"))
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise ValueError("Frame manifest must use schema_version 1")
    provenance = payload.get("source_provenance")
    if (
        not isinstance(provenance, dict)
        or provenance.get("provenance_type") != "synthetic_test"
        or provenance.get("scope") != "synthetic_only"
    ):
        raise ValueError(
            "The public frame-manifest seam accepts synthetic_test/synthetic_only inputs only; "
            "authorized media must use --scan-vod"
        )
    profiles = payload.get("layout_profiles")
    if profiles is None and isinstance(payload.get("layout_profile"), dict):
        profile = dict(payload["layout_profile"])
        profiles = {profile.get("profile_id"): profile}
    if not isinstance(profiles, dict) or not profiles:
        raise ValueError("Frame manifest must include registered layout_profiles")
    if not isinstance(payload.get("observations"), list):
        raise ValueError("Frame manifest must contain observations")
    observations = list(payload["observations"])
    search_spec = payload.get("search", {})
    if not isinstance(search_spec, dict):
        raise ValueError("Synthetic search specification must be an object")
    timestamps = [
        float(row["timestamp_sec"]) for row in observations
        if isinstance(row, dict) and isinstance(row.get("timestamp_sec"), (int, float))
    ]
    if not timestamps:
        raise ValueError("Synthetic frame manifest has no timestamped observations")
    start_sec = float(search_spec.get("start_sec", min(timestamps)))
    authorized_end_sec = float(
        search_spec.get("authorized_end_sec", max(timestamps) + 1e-9)
    )
    initial_window_sec = float(search_spec.get(
        "initial_window_sec", max(authorized_end_sec - start_sec, 1e-6)
    ))
    extension_window_sec = float(search_spec.get(
        "extension_window_sec", initial_window_sec
    ))
    windows = plan_snapshot_search_windows(
        start_sec, authorized_end_sec, initial_window_sec, extension_window_sec
    )
    observations = [
        row for row in observations
        if start_sec <= float(row.get("timestamp_sec", -1)) <= authorized_end_sec
    ]
    bounded_timestamps = [
        float(row["timestamp_sec"])
        for row in observations
        if isinstance(row, dict)
        and isinstance(row.get("timestamp_sec"), (int, float))
    ]
    r5_times = [
        float(row["timestamp_sec"]) for row in observations
        if row.get("r5_locked") is True
    ]
    r5_locked_at = min(r5_times) if r5_times else None
    sample_fps = float(search_spec.get("sample_fps", 2.0))
    first_evaluated = float(search_spec.get("first_evaluated_timestamp_sec", start_sec))
    recorded_last = search_spec.get("last_evaluated_timestamp_sec")
    last_evaluated = (
        float(recorded_last)
        if recorded_last is not None
        else max(bounded_timestamps, default=None)
    )
    required_forward_end = r5_locked_at if r5_locked_at is not None else authorized_end_sec
    forward_interval_exists = required_forward_end > start_sec
    forward_coverage_complete = forward_interval_exists and search_window_coverage_complete(
        start_sec, required_forward_end, first_evaluated, last_evaluated, sample_fps
    )
    acquisition_error_reason = None
    if not forward_interval_exists:
        acquisition_error_reason = "pre_r5_interval_not_present_in_search_window"
    elif not forward_coverage_complete:
        acquisition_error_reason = "evaluated_frames_end_before_search_boundary"
    backward_spec = search_spec.get("backward_search")
    backward_report = {"performed": False, "coverage_complete": False}
    if r5_locked_at is not None and isinstance(backward_spec, dict):
        backward_start = float(backward_spec.get("start_sec", start_sec))
        backward_end = float(backward_spec.get("end_sec", r5_locked_at))
        sample_fps = float(backward_spec.get("sample_fps", 0))
        if (
            backward_start < start_sec or backward_start >= r5_locked_at
            or backward_end < r5_locked_at or not math.isfinite(sample_fps)
            or sample_fps <= 2.0
            or not isinstance(backward_spec.get("observations", []), list)
        ):
            raise ValueError("Synthetic backward search must be a finer interval before verified R5")
        fine_rows = [
            row for row in backward_spec.get("observations", [])
            if isinstance(row, dict)
            and backward_start <= float(row.get("timestamp_sec", -1)) < r5_locked_at
        ]
        observations.extend(fine_rows)
        backward_first = float(backward_spec.get(
            "first_evaluated_timestamp_sec",
            min((row["timestamp_sec"] for row in fine_rows), default=float("inf")),
        ))
        backward_last = float(backward_spec.get(
            "last_evaluated_timestamp_sec",
            max((row["timestamp_sec"] for row in fine_rows), default=float("-inf")),
        ))
        backward_coverage_complete = search_window_coverage_complete(
            backward_start, r5_locked_at, backward_first, backward_last, sample_fps
        )
        backward_report = {
            "performed": True,
            "start_sec": backward_start,
            "end_sec": backward_end,
            "sample_fps": sample_fps,
            "observations_examined": len(fine_rows),
            "coverage_complete": backward_coverage_complete,
        }
        if not backward_coverage_complete:
            acquisition_error_reason = "backward_r5_interval_incomplete"
    observations.sort(key=lambda row: float(row.get("timestamp_sec", -1)))
    candidate, metrics = select_snapshot_candidate(observations, profiles)
    rejected_observation_count = sum(
        1 for row in observations
        if not isinstance(profiles.get(row.get("profile_id")), dict)
        or bool(_observation_rejections(row, profiles[row["profile_id"]]))
    )
    acquisition_error = bool(search_spec.get("acquisition_error")) or (
        forward_interval_exists and not forward_coverage_complete
    ) or (
        r5_locked_at is not None
        and isinstance(backward_spec, dict)
        and not backward_report["coverage_complete"]
    )
    if search_spec.get("acquisition_error") and acquisition_error_reason is None:
        acquisition_error_reason = "synthetic_acquisition_error"
    stop_reason = snapshot_search_stop_reason(
        verified_draft_end=r5_locked_at is not None,
        backward_search_complete=(
            backward_report["performed"] if r5_locked_at is not None else False
        ),
        authorized_footage_exhausted=(
            not acquisition_error and r5_locked_at is None
        ),
        acquisition_error=acquisition_error,
    )
    report = {
        "schema_version": 1,
        "mode": "synthetic_nine_hero_snapshot_candidate_selection",
        "game_id": payload.get("game_id"),
        "source_provenance": provenance,
        "status": "needs_review",
        "evidence_class": "synthetic_test_only",
        "candidate": None,
        "draft_reconstruction": unresolved_seven_batches(
            "synthetic_candidate_selection_does_not_recognize_identities"
        ),
        "metrics": metrics,
        "search": {
            "windows": windows,
            "first_evaluated_timestamp_sec": first_evaluated,
            "last_evaluated_timestamp_sec": last_evaluated,
            "authorized_end_sec": authorized_end_sec,
            "coverage_complete": forward_coverage_complete and (
                r5_locked_at is None
                or (
                    isinstance(backward_spec, dict)
                    and backward_report["coverage_complete"]
                )
            ),
            "acquisition_error_reason": acquisition_error_reason,
            "verified_draft_end": r5_locked_at is not None,
            "draft_end_at_sec": r5_locked_at,
            "backward_search": backward_report,
            "rejected_observation_count": rejected_observation_count,
            "stop_reason": stop_reason,
        },
        "rejection_reasons": sorted(metrics["rejection_counts"]),
        "limitations": [
            "Synthetic CLI output is test evidence only and cannot establish authorized game results.",
            "Candidate selection does not itself verify hero identity, model acceptance, or player-lock semantics.",
            "Chronological batch output remains provisional until independently reviewed.",
        ],
    }
    if candidate is not None:
        report["candidate"] = _save_candidate(candidate, profiles, output_dir)
        report["status"] = "synthetic_candidate_needs_review"
    output_dir.mkdir(parents=True, exist_ok=True)
    report_path = output_dir / "snapshot-report.json"
    if report_path.exists():
        raise FileExistsError(f"Refusing to overwrite report: {report_path}")
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return (0 if candidate is not None else 1), report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frames-manifest", type=Path, required=True,
                        help="Private frame observations emitted by the authorized capture/tracker adapter")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        code, report = run_frame_manifest(args.frames_manifest, args.output_dir)
    except (OSError, TypeError, ValueError, KeyError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    print(json.dumps({
        "status": report["status"],
        "game_id": report.get("game_id"),
        "frames_examined": report["metrics"]["frames_examined"],
        "output": str((args.output_dir / "snapshot-report.json").resolve()),
    }, sort_keys=True))
    return code
