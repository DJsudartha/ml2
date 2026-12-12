"""Synthetic structural grids: no broadcast frames or hero identities are fixtures."""

from copy import deepcopy

import cv2
import numpy as np

from backend.services.data.adaptive_pick_panels import locate_pick_panels


def profile():
    return {
        "layout": {
            "coordinate_space": "normalized",
            "slots": {
                **{f"blue_pick{i + 1}": [(.04 + i * .07), .65, .07, .25]
                   for i in range(5)},
                **{f"red_pick{i + 1}": [(.89 - i * .07), .65, .07, .25]
                   for i in range(5)},
            },
        },
    }


def grid(frame, rect, *, vertical=False):
    x, y, width, height = rect
    cv2.rectangle(frame, (x, y), (x + width, y + height), (240,) * 3, 2)
    for index in range(1, 5):
        if vertical:
            boundary = y + round(height * index / 5)
            cv2.line(frame, (x, boundary), (x + width, boundary), (240,) * 3, 2)
        else:
            boundary = x + round(width * index / 5)
            cv2.line(frame, (boundary, y), (boundary, y + height), (240,) * 3, 2)


def test_localizes_ten_slots_without_using_portrait_content_or_mutating_inputs():
    frame = np.full((600, 1000, 3), 35, np.uint8)
    grid(frame, (40, 390, 350, 150))
    grid(frame, (610, 390, 350, 150))
    configured = profile()
    original_frame, original_profile = frame.copy(), deepcopy(configured)

    result = locate_pick_panels(frame, configured)

    assert result["accepted"], result
    assert len(result["slots"]) == 10
    np.testing.assert_allclose(result["slots"]["blue_pick1"], (40, 390, 70, 150), atol=3)
    np.testing.assert_allclose(result["slots"]["red_pick1"], (890, 390, 70, 150), atol=3)
    assert result["chronology_usable"] is False
    assert configured == original_profile
    np.testing.assert_array_equal(frame, original_frame)


def test_adapts_each_panel_to_translation_and_independent_axis_scales():
    frame = np.full((600, 1000, 3), 35, np.uint8)
    grid(frame, (160, 280, 250, 120))
    grid(frame, (580, 285, 300, 165))

    result = locate_pick_panels(frame, profile())

    assert result["accepted"], result
    np.testing.assert_allclose(result["panels"]["blue"], (160, 280, 250, 120), atol=3)
    np.testing.assert_allclose(result["panels"]["red"], (580, 285, 300, 165), atol=3)
    np.testing.assert_allclose(result["slots"]["blue_pick5"], (360, 280, 50, 120), atol=3)
    np.testing.assert_allclose(result["slots"]["red_pick1"], (820, 285, 60, 165), atol=3)


def test_abstains_when_two_equally_supported_grid_pairs_are_visible():
    frame = np.full((600, 1000, 3), 35, np.uint8)
    for y in (120, 390):
        grid(frame, (40, y, 350, 150))
        grid(frame, (610, y, 350, 150))

    result = locate_pick_panels(frame, profile())

    assert not result["accepted"]
    assert result["reason"] == "ambiguous_panel_pair"
    assert result["slots"] == {}
    assert result["evidence"]["candidate_counts"]["blue"] > 1
    assert result["evidence"]["candidate_examples"]["blue"]
    assert "pair_rejections" in result["evidence"]


def test_discovery_scores_preserve_partial_support_instead_of_clipping_to_one():
    frame = np.full((600, 1000, 3), 35, np.uint8)
    for left in (40, 610):
        grid(frame, (left, 390, 350, 150))
        for index in range(1, 5):
            x = left + round(350 * index / 5)
            frame[410:430, x - 4:x + 5] = 35

    result = locate_pick_panels(frame, profile())

    assert result["accepted"], result
    assert .75 < result["confidence"] < .99
    assert result["evidence"]["blue"]["confidence"] < .99


def test_competing_broadcast_edge_grids_need_consistent_panel_scale_evidence():
    frame = np.full((600, 1000, 3), 35, np.uint8)
    grid(frame, (40, 390, 350, 150))
    # A much smaller unrelated graphics grid is not enough evidence for the
    # other half of this layout, even with six perfectly visible separators.
    grid(frame, (650, 390, 210, 90))

    result = locate_pick_panels(frame, profile())

    assert not result["accepted"] and result["slots"] == {}
    assert result["reason"] == "low_structural_confidence"
    assert result["evidence"]["best_scale_agreement"] < .75


def test_duplicate_border_traces_of_one_physical_grid_do_not_make_competing_layouts():
    frame = np.full((600, 1000, 3), 35, np.uint8)
    for left in (40, 610):
        grid(frame, (left, 390, 350, 150))
        grid(frame, (left + 1, 391, 350, 150))

    result = locate_pick_panels(frame, profile())

    assert result["accepted"], result
    np.testing.assert_allclose(result["panels"]["blue"], (40, 390, 350, 150), atol=4)
    np.testing.assert_allclose(result["panels"]["red"], (610, 390, 350, 150), atol=4)


def test_supports_vertical_stacks_and_preserves_screen_slot_direction():
    frame = np.full((600, 1000, 3), 35, np.uint8)
    grid(frame, (70, 120, 100, 350), vertical=True)
    grid(frame, (820, 120, 100, 350), vertical=True)
    configured = {"coordinate_space": "normalized", "slots": {
        **{f"blue_pick{i + 1}": [.07, .2 + i * 7 / 60, .1, 7 / 60]
           for i in range(5)},
        **{f"red_pick{i + 1}": [.82, .2 + (4 - i) * 7 / 60, .1, 7 / 60]
           for i in range(5)},
    }}

    result = locate_pick_panels(frame, configured)

    assert result["accepted"], result
    np.testing.assert_allclose(result["slots"]["blue_pick1"], (70, 120, 100, 70), atol=3)
    np.testing.assert_allclose(result["slots"]["red_pick1"], (820, 400, 100, 70), atol=3)


def test_blank_frame_and_invalid_or_overlapping_priors_fail_closed():
    frame = np.full((600, 1000, 3), 35, np.uint8)
    blank = locate_pick_panels(frame, profile())
    assert not blank["accepted"]
    assert blank["evidence"]["search_resolution"] == [960, 576]
    assert blank["evidence"]["candidate_counts"] == {"blue": 0, "red": 0}
    assert blank["evidence"]["candidate_examples"] == {"blue": [], "red": []}
    assert not locate_pick_panels(None, profile())["accepted"]
    assert not locate_pick_panels(frame, {"layout": {}})["accepted"]
    configured = profile()
    configured["layout"]["slots"]["blue_pick3"][2] = float("nan")
    assert not locate_pick_panels(frame, configured)["accepted"]
    grid(frame, (40, 390, 350, 150))
    grid(frame, (610, 390, 350, 150))
    configured = profile()
    configured["layout"]["slots"]["blue_pick3"][2] = .3

    result = locate_pick_panels(frame, configured)

    assert not result["accepted"]
    assert result["reason"] == "overlapping_slot_priors"
    configured = profile()
    configured["layout"]["pick_panels"] = {
        "blue": {"bounds": [None, .65, .35, .25]},
    }
    assert locate_pick_panels(frame, configured)["reason"] == "invalid_panel_prior"


def test_resolution_changes_and_individual_slot_insets_are_preserved():
    frame = np.full((1200, 2000, 3), 35, np.uint8)
    grid(frame, (80, 780, 700, 300))
    grid(frame, (1220, 780, 700, 300))
    configured = profile()
    configured["layout"]["slots"]["blue_pick2"] = [.112, .66, .05, .22]

    result = locate_pick_panels(frame, configured)

    assert result["accepted"], result
    np.testing.assert_allclose(result["slots"]["blue_pick2"], (224, 792, 100, 264), atol=5)


def test_discovery_evidence_records_source_and_search_resolution():
    source = np.full((600, 1000, 3), 35, np.uint8)
    grid(source, (40, 390, 350, 150))
    grid(source, (610, 390, 350, 150))
    source = cv2.resize(source, (1280, 768))
    capture_analysis = cv2.resize(source, (640, 384))

    source_result = locate_pick_panels(source, profile())
    capture_result = locate_pick_panels(capture_analysis, profile())

    assert source_result["accepted"], source_result
    assert capture_result["accepted"], capture_result
    assert source_result["evidence"]["source_resolution"] == [1280, 768]
    assert source_result["evidence"]["search_resolution"] == [960, 576]
    assert capture_result["evidence"]["search_resolution"] == [640, 384]
    assert source_result["evidence"]["search_scale"] == .75
    assert capture_result["evidence"]["search_scale"] == 1.


def test_manual_panel_bounds_preserve_inset_slot_overrides():
    frame = np.full((600, 1000, 3), 35, np.uint8)
    grid(frame, (40, 390, 350, 150))
    grid(frame, (610, 390, 350, 150))
    configured = profile()["layout"]
    configured["pick_panels"] = {
        "blue": {"bounds": [.04, .65, .35, .25]},
        "red": {"bounds": [.61, .65, .35, .25]},
    }
    for index in range(5):
        blue_x = 40 + index * 70 + 5
        red_x = 610 + (4 - index) * 70 + 5
        configured["slots"][f"blue_pick{index + 1}"] = [
            blue_x / 1000, 400 / 600, 60 / 1000, 130 / 600,
        ]
        configured["slots"][f"red_pick{index + 1}"] = [
            red_x / 1000, 400 / 600, 60 / 1000, 130 / 600,
        ]

    result = locate_pick_panels(frame, configured)

    assert result["accepted"], result
    np.testing.assert_allclose(result["slots"]["blue_pick1"], (45, 400, 60, 130), atol=3)
    np.testing.assert_allclose(result["slots"]["red_pick1"], (895, 400, 60, 130), atol=3)


def test_separate_structural_grid_maps_relative_crops_with_each_panel_transform():
    frame = np.full((600, 1000, 3), 35, np.uint8)
    grid(frame, (100, 360, 300, 120))
    grid(frame, (610, 330, 350, 150))
    configured = {"coordinate_space": "pixels", "resolution": [1000, 600],
                  "slots": {}, "pick_panels": {}}
    for team, left in (("blue", 40), ("red", 610)):
        configured["pick_panels"][team] = {
            "bounds": [left, 290, 350, 250],
            "structural_grid": [0, .4, 1, .6],
            "slot_crops": {
                f"{team}_pick{i + 1}": [.02 + i * .2, .05, .15, .25]
                for i in range(5)
            },
        }

    result = locate_pick_panels(frame, configured)

    assert result["accepted"], result
    np.testing.assert_allclose(result["panels"]["blue"], (100, 280, 300, 200), atol=4)
    np.testing.assert_allclose(result["panels"]["red"], (610, 230, 350, 250), atol=4)
    np.testing.assert_allclose(result["slots"]["blue_pick1"], (106, 290, 45, 50), atol=4)
    np.testing.assert_allclose(result["slots"]["red_pick5"], (897, 242, 52, 62), atol=4)


def test_relative_crops_reject_malformed_panel_coordinates_without_legacy_fallback():
    frame = np.full((600, 1000, 3), 35, np.uint8)
    grid(frame, (40, 390, 350, 150))
    grid(frame, (610, 390, 350, 150))
    configured = profile()
    configured["layout"]["pick_panels"] = {
        "blue": {
            "bounds": [.04, .65, .35, .25],
            "structural_grid": [0, 0, 1, 1],
            "slot_crops": {f"blue_pick{i + 1}": [i / 5, 0, .2, 1] for i in range(5)},
        },
    }
    configured["layout"]["pick_panels"]["blue"]["slot_crops"]["blue_pick1"] = [-.1, 0, .2, 1]

    result = locate_pick_panels(frame, configured)

    assert not result["accepted"]
    assert result["slots"] == {}
    configured["layout"]["pick_panels"]["blue"]["slot_crops"]["blue_pick1"] = [0, 0, .2, 1]
    configured["layout"]["pick_panels"]["blue"].pop("structural_grid")
    missing_grid = locate_pick_panels(frame, configured)
    assert not missing_grid["accepted"]
    assert missing_grid["slots"] == {}


def test_separate_grid_band_still_requires_all_structural_edges():
    frame = np.full((600, 1000, 3), 35, np.uint8)
    for left in (40, 610):
        grid(frame, (left, 390, 350, 150))
        frame[393:538, left + 347:left + 354] = 35
    configured = profile()
    for team, left in (("blue", .04), ("red", .61)):
        configured["layout"].setdefault("pick_panels", {})[team] = {
            "bounds": [left, .4, .35, .5],
            "structural_grid": [0, .5, 1, .5],
        }

    result = locate_pick_panels(frame, configured)

    assert not result["accepted"]
    assert result["slots"] == {}


def test_same_panel_geometry_is_stable_when_portrait_content_changes():
    def make_frame(filled):
        frame = np.full((600, 1000, 3), 35, np.uint8)
        if filled:
            for left in (40, 610):
                for index in range(5):
                    x = left + index * 70
                    color = (25 + index * 25, 40 + index * 18, 65 + index * 12)
                    frame[393:537, x + 3:x + 67] = color
                    cv2.circle(frame, (x + 35, 465), 10 + index, (220, 180, 130), -1)
        grid(frame, (40, 390, 350, 150))
        grid(frame, (610, 390, 350, 150))
        return frame

    configured = profile()
    first = locate_pick_panels(make_frame(False), configured)
    later = locate_pick_panels(make_frame(True), configured)

    assert first["accepted"] and later["accepted"]
    np.testing.assert_allclose(first["panels"]["blue"], later["panels"]["blue"], atol=2)
    np.testing.assert_allclose(first["panels"]["red"], later["panels"]["red"], atol=2)


def test_invalid_settings_and_channel_shapes_abstain_without_cv_errors():
    assert not locate_pick_panels(np.zeros((600, 1000, 2), np.uint8), profile())["accepted"]
    configured = profile()
    configured["adaptive_panels"] = []
    assert not locate_pick_panels(np.zeros((600, 1000, 3), np.uint8), configured)["accepted"]


def test_missing_outer_panel_border_does_not_validate_an_extrapolated_grid():
    frame = np.full((600, 1000, 3), 35, np.uint8)
    for left in (40, 610):
        grid(frame, (left, 390, 350, 150))
        frame[393:538, left + 347:left + 354] = 35

    result = locate_pick_panels(frame, profile())

    assert not result["accepted"]
    assert result["slots"] == {}


def test_incomplete_separator_support_abstains_despite_other_regular_edges():
    frame = np.full((600, 1000, 3), 35, np.uint8)
    for left in (40, 610):
        grid(frame, (left, 390, 350, 150))
        # Preserve a long fragment, but less than half the actual card height.
        frame[393:476, left + 137:left + 144] = 35

    result = locate_pick_panels(frame, profile())

    assert not result["accepted"]
    assert result["slots"] == {}


def test_dense_competing_grids_abstain_when_structural_search_budget_is_exhausted():
    frame = np.full((600, 1000, 3), 35, np.uint8)
    for top in (190, 390):
        cv2.line(frame, (10, top), (990, top), (240,) * 3, 2)
        cv2.line(frame, (10, top + 150), (990, top + 150), (240,) * 3, 2)
        for x in range(10, 991, 12):
            cv2.line(frame, (x, top), (x, top + 150), (240,) * 3, 2)

    result = locate_pick_panels(frame, profile())

    assert not result["accepted"]
    assert result["reason"] == "structural_search_budget_exceeded"
    assert result["slots"] == {}
    assert result["chronology_usable"] is False
