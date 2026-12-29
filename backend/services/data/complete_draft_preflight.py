"""Conservative profile compatibility checks before chronological capture."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from backend.services.data.complete_draft import analysis_image
from backend.services.modeling.pick_constants import (
    FIRST_PICK_PHASE_REQUIRED_BANS,
    FIRST_PICK_PHASE_TURNS,
    PICK_SEQUENCE,
    SECOND_PICK_PHASE_REQUIRED_BANS,
)


PREFLIGHT_VERSION = "layout-anchors-v1"


def capture_technical_signature(
    profile, *, layout_id, layout, gallery_release_id,
    capture_extractor_version, suggestion_extractor_version,
) -> dict[str, Any]:
    """Bind available technical components without inventing benchmark versions."""
    versions = {
        name: profile.get(key) if isinstance(profile.get(key), str)
        and profile[key].strip() else None
        for name, key in (
            ("profile_version", "version"),
            ("recognition_version", "recognition_version"),
            ("draft_format_version", "draft_format_version"),
            ("commitment_rule_version", "commitment_rule_version"),
        )
    }
    unknown = [name for name, value in versions.items() if value is None]
    if layout is None:
        unknown.append("resolved_layout_sha256")
    if profile.get("identity_mode") == "visual_reference" and not gallery_release_id:
        unknown.append("portrait_gallery_release_id")
    unknown.append("case_bound_commitment_rule_version")
    return {
        **versions,
        "layout_id": layout_id,
        "resolved_layout_sha256": hashlib.sha256(
            json.dumps(layout, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest() if layout is not None else None,
        "identity_mode": profile.get("identity_mode"),
        "portrait_gallery_release_id": gallery_release_id,
        "slot_semantics": profile.get("slot_semantics"),
        "profile_calibration_status": profile.get("calibration_status") or (
            layout.get("status") if layout is not None else None
        ),
        "case_bound_commitment_rule_version": None,
        "capture_extractor_version": capture_extractor_version,
        "suggestion_extractor_version": suggestion_extractor_version,
        "implemented_pick_sequence": [list(turn) for turn in PICK_SEQUENCE],
        "implemented_ban_counts": {
            "before_first_pick": FIRST_PICK_PHASE_REQUIRED_BANS,
            "before_second_pick_phase": SECOND_PICK_PHASE_REQUIRED_BANS,
            "first_pick_phase_turns": FIRST_PICK_PHASE_TURNS,
        },
        "unknown_bindings": unknown,
        "qualification_compatible": False,
        "qualification_note": "diagnostic_signature_requires_separate_qualification_evidence",
    }


def profile_compatibility(frames, tracker) -> dict[str, Any]:
    """Require three sampled anchor matches; never infer picks or alter a profile."""
    result = {
        "version": PREFLIGHT_VERSION,
        "compatible": False,
        "reason": "layout_preflight_no_frames",
        "samples_examined": 0,
        "shape_matches": 0,
        "anchor_samples": 0,
        "maximum_anchor_score": None,
        "anchor_threshold": tracker.layout.get("completion", {}).get(
            "anchor_threshold", 0.65
        ),
    }
    for frame, timestamp in frames:
        result["samples_examined"] += 1
        analysis = analysis_image(frame)
        # An adaptive tracker reports an anchor only after validating the layout;
        # without this its anchor score is 0.0 and every adaptive profile abstains.
        layout_validated = tracker.validate_layout(analysis, timestamp)
        if analysis.shape != tracker.shape:
            continue
        result["shape_matches"] += 1
        # A frame awaiting validation leaves the last accepted state in place; it must not
        # reuse that state as its own anchor evidence.
        score = tracker.anchor_score(analysis) if layout_validated else 0.0
        if score is None:
            continue
        maximum = result["maximum_anchor_score"]
        result["maximum_anchor_score"] = float(
            score if maximum is None else max(score, maximum)
        )
        if score >= result["anchor_threshold"]:
            result["anchor_samples"] += 1
        if result["anchor_samples"] >= 3:
            result.update(compatible=True, reason=None)
            return result
    if result["samples_examined"]:
        result["reason"] = (
            "layout_frame_shape_mismatch"
            if not result["shape_matches"]
            else "layout_anchor_not_observed"
            if not result["anchor_samples"]
            else "layout_preflight_insufficient_anchors"
        )
    return result


def capture_stage_metrics(
    row, *, metadata_status, preflight, decode_attempts, reconstruction_started
) -> dict[str, Any]:
    """Report only stages this command observed; labels and intake stay unknown."""
    complete = bool(row.get("order_complete"))
    retries = max(0, decode_attempts - 1)
    signature = row.get("technical_signature", {})
    return {
        "match_acquisition": {
            "status": "not_measured", "reason": "normalized_input_supplied"
        },
        "vod_verification": {"status": metadata_status},
        "draft_window_detection": {
            "status": "not_measured", "reason": "configured_scan_window_only"
        },
        "anchor_detection": {
            "status": (
                "passed" if preflight and preflight["compatible"]
                else "not_measured" if not preflight
                else "unavailable" if not preflight["samples_examined"]
                else "shape_mismatch" if not preflight["shape_matches"]
                else "insufficient" if preflight["anchor_samples"]
                else "not_observed"
            ),
            "samples_examined": preflight["samples_examined"] if preflight else 0,
            "anchor_samples": preflight["anchor_samples"] if preflight else 0,
        },
        "chronological_reconstruction": {
            "status": (
                "proposed_complete" if complete else "abstained"
                if reconstruction_started else "not_attempted"
            )
        },
        "reconstruction_accuracy": {
            "status": "not_measured", "reason": "independent_reference_not_loaded"
        },
        "automatic_recovery": {
            "scope": "chronological_decode_only",
            "status": (
                "recovered" if complete and retries
                else "unrecovered" if retries else "not_attempted"
            ),
            "decode_attempts": decode_attempts,
            "decode_retries": retries,
            "source_vod_recovery_status": "not_attempted",
        },
        "human_intervention": {
            "status": (
                "review_required" if complete
                else "needed_for_profile_calibration"
                if signature.get("profile_calibration_status") == "needs_calibration"
                else "not_established_until_recovery_checked"
            ),
            "reason": (
                "proposal_requires_human_review" if complete
                else row.get("reason") or row.get("notes") or "capture_unresolved"
            ),
        },
        "qualification_compatible": False,
        "recognition_version": signature.get("recognition_version"),
        "draft_format_version": signature.get("draft_format_version"),
        "case_bound_commitment_rule_version": None,
    }
