"""Conservative pixel evidence for raw BGR slot crops.

This check does not establish layout validity, hero identity or pick commitment.
Textured crops remain unknown: artwork, player pictures, previews and overlays
cannot be distinguished from pixel variation alone. No result accepts a portrait.
"""

from __future__ import annotations

import numpy as np


def assess_slot_content(
    raw_crop: np.ndarray | None,
    *,
    verified_nonhero_references: dict[str, list[np.ndarray]] | None = None,
) -> dict:
    """Report unusable or unknown content without modifying source pixels.

    References must be manually verified development nonhero images supplied by
    the caller, never predictions, calibration crops, or unverified QA tags.
    Matching is exact at original shape and dtype: approximate resemblance is
    insufficient to reject a portrait. No references are learned or cached.
    """
    categories = {"placeholder", "player_photo", "statistics_card",
                  "analytical_overlay", "hero_preview", "transition"}
    for category, references in (verified_nonhero_references or {}).items():
        if category not in categories or any(
            not isinstance(reference, np.ndarray) or reference.dtype != np.uint8
            or reference.ndim != 3 or reference.shape[2] != 3 or reference.size == 0
            for reference in references
        ):
            raise ValueError("Invalid verified nonhero reference category or pixels")
    if (not isinstance(raw_crop, np.ndarray) or raw_crop.dtype != np.uint8
            or raw_crop.ndim != 3 or raw_crop.shape[2] != 3 or raw_crop.size == 0):
        return {"status": "unusable", "reason": "invalid_raw_bgr", "metrics": {}}
    spatial_range = int(np.ptp(raw_crop, axis=(0, 1)).max())
    if spatial_range == 0:
        return {"status": "unusable", "reason": "spatially_uniform",
                "metrics": {"spatial_range": spatial_range}}
    for category, references in (verified_nonhero_references or {}).items():
        if any(np.array_equal(raw_crop, reference) for reference in references):
            return {"status": "unusable", "reason": "exact_verified_nonhero_reference",
                    "content_category": category,
                    "metrics": {"spatial_range": spatial_range}}
    return {"status": "unknown", "reason": "semantic_content_unverified",
            "metrics": {"spatial_range": spatial_range}}
