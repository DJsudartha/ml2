import numpy as np
import pytest

from backend.services.data.slot_content import assess_slot_content


def test_uniform_crop_is_unusable_without_calling_it_an_empty_slot():
    crop = np.full((80, 40, 3), (30, 50, 200), dtype=np.uint8)

    result = assess_slot_content(crop)

    assert result["status"] == "unusable"
    assert result["reason"] == "spatially_uniform"
    assert result["metrics"]["spatial_range"] == 0


@pytest.mark.parametrize("crop", [
    None,
    np.empty((0, 40, 3), dtype=np.uint8),
    np.zeros((80, 40), dtype=np.uint8),
    np.zeros((80, 40, 4), dtype=np.uint8),
    np.zeros((80, 40, 3), dtype=np.float32),
    [[0, 0, 0]],
])
def test_missing_or_unsupported_pixels_are_unusable(crop):
    result = assess_slot_content(crop)

    assert result == {"status": "unusable", "reason": "invalid_raw_bgr",
                      "metrics": {}}


@pytest.mark.parametrize("contrast", [1, 255])
def test_nonuniform_pixels_remain_unknown_and_source_pixels_are_preserved(contrast):
    crop = np.zeros((80, 40, 3), dtype=np.uint8)
    crop[10:60, 10:30] = (0, contrast, contrast)
    before = crop.copy()

    result = assess_slot_content(crop)

    assert result == {"status": "unknown", "reason": "semantic_content_unverified",
                      "metrics": {"spatial_range": contrast}}
    assert np.array_equal(crop, before)


@pytest.mark.parametrize("category", ["placeholder", "player_photo", "statistics_card",
                                     "analytical_overlay", "hero_preview", "transition"])
def test_only_exact_manually_verified_nonhero_references_are_rejected(category):
    crop = np.random.default_rng(71).integers(0, 255, (60, 40, 3), dtype=np.uint8)
    before = crop.copy()
    result = assess_slot_content(crop, verified_nonhero_references={category: [crop.copy()]})
    assert result["status"] == "unusable"
    assert result["reason"] == "exact_verified_nonhero_reference"
    assert result["content_category"] == category
    changed = crop.copy()
    changed[0, 0, 0] ^= 1
    assert assess_slot_content(
        changed, verified_nonhero_references={category: [crop]}
    )["status"] == "unknown"
    assert np.array_equal(crop, before)
