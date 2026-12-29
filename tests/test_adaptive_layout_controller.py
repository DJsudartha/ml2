"""Synthetic layout state changes exercise the public frame/time interface."""

import cv2
import numpy as np
import pytest

from backend.services.data.adaptive_pick_panels import AdaptiveLayoutController


def layout(top=.65, left=.04, width=.35, height=.25):
    return {"coordinate_space": "normalized", "slots": {
        **{f"blue_pick{i + 1}": [left + i * width / 5, top, width / 5, height]
           for i in range(5)},
        **{f"red_pick{i + 1}": [.61 + (4 - i) * width / 5, top, width / 5, height]
           for i in range(5)},
    }}


def frame(top=390, blue_left=40, red_left=610, width=350, height=150):
    image = np.full((600, 1000, 3), 35, np.uint8)
    for left in (blue_left, red_left):
        cv2.rectangle(image, (left, top), (left + width, top + height), (240,) * 3, 2)
        for index in range(1, 5):
            boundary = left + width * index // 5
            cv2.line(image, (boundary, top), (boundary, top + height), (240,) * 3, 2)
    return image


def distinct_frame(image, time_sec):
    """Give synthetic consecutive frames a changing camera/timecode region."""
    if image is None:
        return image
    result = image.copy()
    marker = round(time_sec * 1000) if np.isfinite(time_sec) else 0
    result[10:15, 10:15] = (marker % 251, (marker // 251) % 251, 80)
    return result


def observe(controller, image, time_sec):
    return controller.observe(distinct_frame(image, time_sec), time_sec)


def test_known_profile_requires_time_separated_validation_and_reuses_geometry():
    controller = AdaptiveLayoutController({"layouts": {"standard": layout()}}, stable_frames=3)
    image = frame()

    first = observe(controller, image, 0.)
    duplicate = observe(controller, image, 0.)
    second = observe(controller, image, .5)
    ready = observe(controller, image, 1.)
    cached = controller.observe(distinct_frame(image, 1.), 1.01)

    assert not first["accepted"] and not duplicate["accepted"] and not second["accepted"]
    assert ready["accepted"] and ready["layout_id"] == "standard"
    assert ready["geometry_epoch"] == 1 and ready["transition"] == "initial"
    assert ready["profile_status"] == "registered"
    assert cached["accepted"] and cached["method"] == "cached"
    assert cached["geometry_epoch"] == 1 and cached["transition"] is None
    assert cached["discovery_attempted"] is False
    np.testing.assert_allclose(ready["slots"]["red_pick1"], (890, 390, 70, 150), atol=1)
    assert ready["chronology_usable"] is False


def test_cached_observation_identifies_which_frame_was_actually_validated():
    controller = AdaptiveLayoutController(
        {"layouts": {"standard": layout()}}, profile_diagnostics=True,
    )
    blank = np.full((600, 1000, 3), 35, np.uint8)

    first = observe(controller, blank, 0.)
    cached = observe(controller, frame(), .2)

    assert first["frame_evaluated"] is True
    assert cached["accepted"] is False
    assert cached["method"] == "cached"
    assert cached["frame_evaluated"] is False
    assert cached["validated_at_sec"] == 0.
    assert cached["cached_from_sec"] == 0.
    assert cached["profile_evaluations"] == first["profile_evaluations"]


def test_profile_evaluations_explain_valid_geometry_and_wrong_profile_rejection():
    correct = AdaptiveLayoutController(
        {"layouts": {"standard": layout()}}, stable_frames=2, profile_diagnostics=True,
    )
    positive = observe(correct, frame(), 0.)["profile_evaluations"][0]

    wrong_layout = layout(top=.25)
    wrong_layout["anchors"] = [{
        "name": "supplementary_mark", "bounds": [.45, .05, .1, .1],
        "hashes": ["0000000000000000"], "supplementary_only": True,
    }]
    wrong = AdaptiveLayoutController(
        {"layouts": {"shifted": wrong_layout}}, profile_diagnostics=True,
    )
    negative = observe(wrong, frame(), 0.)["profile_evaluations"][0]

    assert positive["layout_id"] == "standard" and positive["matched"] is True
    assert positive["reason"] is None
    assert positive["evidence"]["teams"]["blue"]["separator_threshold"] == .55
    assert len(positive["evidence"]["teams"]["blue"]["separator_support"]) == 6
    assert negative["layout_id"] == "shifted" and negative["matched"] is False
    assert negative["reason"] == "insufficient_separator_support"
    assert negative["evidence"]["failed_checks"][0]["team"] == "blue"
    assert negative["evidence"]["anchors"][0]["name"] == "supplementary_mark"
    assert negative["evidence"]["anchors"][0]["used_for_acceptance"] is False


def test_registered_grid_tolerates_two_obscured_internal_separators_with_full_border_evidence():
    controller = AdaptiveLayoutController(
        {"layouts": {"standard": layout()}}, stable_frames=2, profile_diagnostics=True,
    )
    partly_hidden = frame()
    # Preserve the panel's two outer edges, both row borders and two internal
    # separators on each side; a content overlay hides the other two.
    for left in (40, 610):
        for index in (1, 2):
            x = left + index * 70
            partly_hidden[394:537, x - 4:x + 5] = 35
    first = observe(controller, partly_hidden, 0.)
    next_frame = partly_hidden.copy()
    next_frame[10:15, 10:15] = 80
    ready = observe(controller, next_frame, 1.)

    assert not first["accepted"]
    assert ready["accepted"] and ready["layout_id"] == "standard"
    grid = ready["profile_evaluations"][0]["evidence"]["teams"]["blue"]
    assert grid["validation_method"] == "distributed_grid_support"
    assert grid["supported_separator_count"] == 4
    assert grid["separator_threshold"] == .55 and grid["border_threshold"] == .5


@pytest.mark.parametrize("hidden_indices", ((0,), (5,), (1, 2, 3)))
def test_partial_grid_support_cannot_extrapolate_missing_boundaries_or_too_few_dividers(hidden_indices):
    controller = AdaptiveLayoutController(
        {"layouts": {"standard": layout()}}, stable_frames=2, profile_diagnostics=True,
    )
    partial = frame()
    for left in (40, 610):
        for index in hidden_indices:
            x = left + index * 70
            partial[394:537, x - 4:x + 5] = 35

    for time_sec in (0., 1.):
        result = observe(controller, partial, time_sec)
        assert not result["accepted"] and result["slots"] == {}
        assert result["profile_evaluations"][0]["matched"] is False


def test_identical_frame_pixels_at_new_timestamps_do_not_supply_independent_stability():
    controller = AdaptiveLayoutController({"layouts": {"standard": layout()}}, stable_frames=3)
    same_frame = frame()
    first = controller.observe(same_frame, 0.)
    repeats = [controller.observe(same_frame.copy(), time_sec) for time_sec in (1., 2., 3.)]

    assert not first["accepted"]
    assert all(not result["accepted"] for result in repeats)
    assert all(result["stable_observations"] == 1 for result in repeats)
    assert all(result["distinct_frame"] is False for result in repeats)
    later = same_frame.copy()
    later[10:15, 10:15] = 80
    controller.observe(later, 4.)
    final = same_frame.copy()
    final[10:15, 10:15] = 120
    assert controller.observe(final, 5.)["accepted"]


def test_changed_frame_inside_sampling_interval_cannot_reuse_accepted_slot_coordinates():
    controller = AdaptiveLayoutController({"layouts": {
        "standard": layout(), "analysis": layout(top=.35),
    }}, stable_frames=2)
    observe(controller, frame(), 0.)
    ready = observe(controller, frame(), 1.)
    transition = observe(controller, frame(top=210), 1.1)

    assert ready["accepted"]
    assert transition["frame_evaluated"] is False
    assert transition["accepted"] is False and transition["slots"] == {}
    assert transition["reason"] == "awaiting_layout_validation"
    assert transition["geometry_epoch"] == ready["geometry_epoch"]


def test_equivalent_registered_geometry_does_not_create_false_profile_ambiguity():
    confirmed = {**layout(), "calibration": {"geometry_confirmed_by_user": True},
                 "status": "provisional"}
    controller = AdaptiveLayoutController({"layouts": {
        "legacy": layout(), "manually_calibrated": confirmed,
    }}, stable_frames=2)
    pending = observe(controller, frame(), 0.)
    accepted = observe(controller, frame(), 1.)

    assert pending["layout_id"] == "manually_calibrated"
    assert accepted["accepted"] and accepted["layout_id"] == "manually_calibrated"
    assert accepted["profile_status"] == "provisional"
    assert accepted["equivalent_profiles"] == ["legacy"]


def test_confirmed_portrait_rectangles_supersede_legacy_crops_only_on_identical_validated_grid():
    confirmed = layout()
    confirmed["pick_panels"] = {
        "blue": {"bounds": [.04, .65, .35, .25]},
        "red": {"bounds": [.61, .65, .35, .25]},
    }
    confirmed["calibration"] = {"geometry_confirmed_by_user": True}
    legacy = layout()
    legacy["pick_panels"] = confirmed["pick_panels"]
    legacy["slots"]["blue_pick3"] = [.182, .65, .066, .25]
    controller = AdaptiveLayoutController({"layouts": {
        "legacy": legacy, "confirmed_crops": confirmed,
    }}, stable_frames=2)
    observe(controller, frame(), 0.)
    result = observe(controller, frame(), 1.)

    assert result["accepted"] and result["layout_id"] == "confirmed_crops"
    assert result["slots"]["blue_pick3"] == (180, 390, 70, 150)


def test_confirmed_calibration_cannot_hide_conflicting_named_slot_directions():
    confirmed = layout()
    confirmed["pick_panels"] = {
        "blue": {"bounds": [.04, .65, .35, .25]},
        "red": {"bounds": [.61, .65, .35, .25]},
    }
    confirmed["calibration"] = {"geometry_confirmed_by_user": True}
    reversed_slots = layout()
    reversed_slots["pick_panels"] = confirmed["pick_panels"]
    for team in ("blue", "red"):
        normal = [reversed_slots["slots"][f"{team}_pick{index}"] for index in range(1, 6)]
        for index, bounds in enumerate(reversed(normal), 1):
            reversed_slots["slots"][f"{team}_pick{index}"] = bounds
    controller = AdaptiveLayoutController({"layouts": {
        "confirmed": confirmed, "reversed_names": reversed_slots,
    }}, stable_frames=2, profile_diagnostics=True)

    for time_sec in (0., 1., 2.):
        result = observe(controller, frame(), time_sec)
        assert all(profile["matched"] for profile in result["profile_evaluations"])
        assert result["accepted"] is False and result["slots"] == {}
        assert result["reason"] == "ambiguous_known_profiles"


def test_dense_unstructured_scene_cannot_validate_registered_slot_coordinates():
    controller = AdaptiveLayoutController(
        {"layouts": {"standard": layout()}}, stable_frames=2, profile_diagnostics=True,
    )
    rng = np.random.default_rng(902)
    for time_sec in (0., 1., 2.):
        scene = rng.integers(0, 256, (600, 1000, 3), dtype=np.uint8)
        result = controller.observe(scene, time_sec)
        assert not result["accepted"] and result["slots"] == {}
        assert result["profile_evaluations"][0]["matched"] is False


def test_supplementary_anchor_scores_are_reported_but_do_not_gate_geometry():
    configured = layout()
    configured["anchors"] = [{
        "name": "optional_broadcast_mark", "bounds": [.45, .05, .1, .1],
        "hashes": ["0000000000000000"], "supplementary_only": True,
    }]
    controller = AdaptiveLayoutController(
        {"layouts": {"standard": configured}}, stable_frames=2, profile_diagnostics=True,
    )

    result = observe(controller, frame(), 0.)
    anchor = result["profile_evaluations"][0]["evidence"]["anchors"][0]

    assert result["profile_evaluations"][0]["matched"] is True
    assert anchor["name"] == "optional_broadcast_mark"
    assert anchor["evaluated"] is True and anchor["used_for_acceptance"] is False
    assert anchor["score"] == anchor["template_scores"][0]


@pytest.mark.parametrize(("anchor", "completion", "diagnostic_reason"), [
    ({"name": "missing_hashes", "bounds": [.45, .05, .1, .1],
      "hashes": [], "supplementary_only": True}, {}, "missing_hashes"),
    ({"name": "malformed_hash", "bounds": [.45, .05, .1, .1],
      "hashes": ["not-hex"], "supplementary_only": True}, {}, "invalid_anchor_metadata"),
    ({"name": "outside_frame", "bounds": [1.2, .05, .1, .1],
      "hashes": ["0000000000000000"], "supplementary_only": True}, {}, "anchor_outside_frame"),
    ({"name": "invalid_threshold", "bounds": [.45, .05, .1, .1],
      "hashes": ["0000000000000000"], "supplementary_only": True},
     {"anchor_threshold": "not-numeric"}, "invalid_anchor_metadata"),
])
def test_supplementary_anchor_diagnostics_never_change_acceptance(
    anchor, completion, diagnostic_reason,
):
    outcomes = []
    diagnostic = None
    for enabled in (False, True):
        configured = layout()
        configured["anchors"] = [anchor]
        configured["completion"] = completion
        controller = AdaptiveLayoutController(
            {"layouts": {"standard": configured}}, stable_frames=2,
            profile_diagnostics=enabled,
        )
        observe(controller, frame(), 0.)
        outcome = observe(controller, frame(), 1.)
        outcomes.append((outcome["accepted"], outcome["layout_id"], outcome["reason"]))
        if enabled:
            diagnostic = outcome["profile_evaluations"][0]["evidence"]["anchors"][0]

    assert outcomes[0] == outcomes[1] == (True, "standard", None)
    assert diagnostic["used_for_acceptance"] is False
    assert diagnostic["evaluated"] is False
    assert diagnostic["reason"] == diagnostic_reason


def test_switches_repeatedly_between_arbitrary_profiles_without_accepting_transitions():
    controller = AdaptiveLayoutController({"layouts": {
        "standard": layout(), "analysis": layout(top=.35), "third": layout(top=.1),
    }}, stable_frames=2)
    observed = []
    for time_sec, top in enumerate((390, 390, 210, 210, 60, 60, 390, 390)):
        observed.append(observe(controller, frame(top=top), float(time_sec)))

    assert [item["accepted"] for item in observed] == [False, True] * 4
    assert [observed[i]["layout_id"] for i in (1, 3, 5, 7)] == ["standard", "analysis", "third", "standard"]
    assert [observed[i]["geometry_epoch"] for i in (1, 3, 5, 7)] == [1, 2, 3, 4]
    assert [observed[i]["transition"] for i in (1, 3, 5, 7)] == ["initial", "switched", "switched", "switched"]
    assert all(item["slots"] == {} for item in observed[::2])


def test_active_profile_is_checked_before_competing_registered_geometry():
    both = frame()
    upper = frame(top=210)
    both[:360] = upper[:360]
    controller = AdaptiveLayoutController({"layouts": {
        "standard": layout(), "analysis": layout(top=.35),
    }}, stable_frames=2)
    observe(controller, frame(), 0.)
    observe(controller, frame(), 1.)

    retained = observe(controller, both, 2.)

    assert retained["accepted"] and retained["layout_id"] == "standard"
    assert retained["transition"] is None and retained["geometry_epoch"] == 1


def test_unfamiliar_geometry_is_cached_only_as_a_multiframe_validated_provisional_profile():
    controller = AdaptiveLayoutController({"layout": layout()}, stable_frames=3)
    moved = frame(top=280, blue_left=160, red_left=580, width=300, height=120)

    first = observe(controller, moved, 0.)
    second = observe(controller, moved, 1.)
    ready = observe(controller, moved, 2.)

    assert first["discovery_attempted"] and not first["accepted"]
    assert not second["discovery_attempted"] and not second["accepted"]
    assert ready["accepted"] and ready["profile_status"] == "provisional"
    assert ready["layout_id"].startswith("provisional_")
    assert ready["stable_observations"] == 3 and ready["geometry_epoch"] == 1
    np.testing.assert_allclose(ready["slots"]["blue_pick1"], (160, 280, 60, 120), atol=4)
    assert ready["chronology_usable"] is False


def test_failed_discovery_has_bounded_retry_interval_and_keeps_unresolved_review_evidence():
    controller = AdaptiveLayoutController({"layout": layout()}, discovery_cooldown_sec=5.)
    blank = np.full((600, 1000, 3), 35, np.uint8)

    first = observe(controller, blank, 0.)
    cooldown = observe(controller, blank, 1.)
    retried = observe(controller, blank, 5.)

    assert first["discovery_attempted"] and first["discovery_attempts"] == 1
    assert first["review_required"] and first["discovery_evidence"]["reason"] == "no_supported_panel_pair"
    assert not cooldown["discovery_attempted"] and cooldown["discovery_attempts"] == 1
    assert cooldown["retry_after_sec"] == 5.
    assert retried["discovery_attempted"] and retried["discovery_attempts"] == 2
    assert not retried["accepted"] and retried["slots"] == {}


def test_resolution_change_invalidates_cached_pixel_coordinates():
    controller = AdaptiveLayoutController({"layout": layout()}, stable_frames=2)
    image = frame()
    observe(controller, image, 0.)
    observe(controller, image, 1.)

    resized = observe(controller, cv2.resize(image, (2000, 1200)), 1.01)

    assert resized["accepted"] and resized["method"] != "cached"
    np.testing.assert_allclose(resized["slots"]["red_pick1"], (1780, 780, 140, 300), atol=1)


def test_missing_structural_edge_stays_unresolved_and_invalid_observations_abstain():
    controller = AdaptiveLayoutController({"layout": layout()}, stable_frames=2)
    image = frame()
    for left in (40, 610):
        image[393:538, left + 347:left + 354] = 35

    missing = observe(controller, image, 0.)
    invalid = observe(controller, None, 1.)
    nonfinite = observe(controller, frame(), float("nan"))

    assert not missing["accepted"] and missing["slots"] == {} and missing["review_required"]
    assert not invalid["accepted"] and invalid["reason"] == "invalid_observation"
    assert not nonfinite["accepted"]


def test_inactive_registry_profiles_are_not_used_as_trusted_geometry():
    candidate = {**layout(), "status": "needs_calibration"}

    with pytest.raises(ValueError, match="registered layout"):
        AdaptiveLayoutController({"layouts": {"unreviewed": candidate}})


def test_invalid_screen_slot_mapping_cannot_be_used_for_automatic_recovery():
    configured = layout()
    configured["slots"]["blue_pick1"], configured["slots"]["blue_pick2"] = (
        configured["slots"]["blue_pick2"], configured["slots"]["blue_pick1"],
    )
    controller = AdaptiveLayoutController({"layout": configured}, stable_frames=2)

    observe(controller, frame(), 0.)
    result = observe(controller, frame(), 1.)

    assert not result["accepted"] and result["slots"] == {}


def test_legacy_unconfirmed_calibration_keeps_provisional_status_after_validation():
    controller = AdaptiveLayoutController({
        "layout": layout(), "calibration": {"review_status": "development_candidate_unconfirmed"},
    }, stable_frames=2)
    observe(controller, frame(), 0.)

    result = observe(controller, frame(), 1.)

    assert result["accepted"] and result["profile_status"] == "provisional"


def test_time_must_remain_monotonic_even_between_cached_observations():
    controller = AdaptiveLayoutController({"layout": layout()}, stable_frames=2)
    observe(controller, frame(), 0.)
    observe(controller, frame(), 1.)
    observe(controller, frame(), 1.1)

    backwards = observe(controller, frame(), 1.05)

    assert not backwards["accepted"] and backwards["reason"] == "invalid_observation"


def viewport_profile():
    return {"layout": {**layout(), "aspect_ratio": [16, 9],
                       "program_viewport": {"enabled": True}}}


def viewport_frame(rectangles=((200, 50, 768, 432),)):
    image = np.full((720, 1280, 3), 20, np.uint8)
    for x, y, width, height in rectangles:
        cv2.rectangle(image, (x, y), (x + width, y + height), (80, 125, 150), 2)
    return image


def test_program_viewport_transforms_geometry_without_portrait_seams():
    controller = AdaptiveLayoutController(viewport_profile(), stable_frames=2)
    image = viewport_frame()

    pending = observe(controller, image, 0.)
    ready = observe(controller, image, 1.)

    assert not pending["accepted"] and pending["discovery_attempted"]
    assert ready["accepted"] and ready["profile_status"] == "provisional"
    assert ready["viewport_evidence"]["method"] == "complete_program_border"
    assert min(ready["viewport_evidence"]["border_support"]) >= .9
    np.testing.assert_allclose(ready["slots"]["blue_pick1"], (231, 331, 54, 108), atol=4)
    np.testing.assert_allclose(ready["viewport"], (200, 50, 768, 432), atol=4)
    assert not ready["chronology_usable"]


def test_program_border_failure_falls_back_to_independent_panel_geometry():
    controller = AdaptiveLayoutController(viewport_profile(), stable_frames=2)
    moved = frame(top=280, blue_left=160, red_left=580, width=300, height=120)

    pending = observe(controller, moved, 0.)
    ready = observe(controller, moved, 1.)

    assert pending["discovery_attempted"] and not pending["accepted"]
    assert pending["discovery_evidence"]["viewport_attempt"]["reason"] == "no_complete_program_border"
    assert ready["accepted"] and ready["profile_status"] == "provisional"
    assert ready["discovery_attempts"] == 1 and not ready["discovery_attempted"]
    assert "viewport" not in ready and not ready["chronology_usable"]
    np.testing.assert_allclose(ready["slots"]["blue_pick1"], (160, 280, 60, 120), atol=4)


def test_incomplete_program_border_and_multiple_program_windows_abstain():
    incomplete = viewport_frame()
    incomplete[60:470, 965:973] = 20
    ambiguous = viewport_frame(((50, 20, 960, 540), (250, 180, 768, 432)))
    for image, reason in ((incomplete, "no_complete_program_border"),
                          (ambiguous, "ambiguous_program_borders")):
        controller = AdaptiveLayoutController(viewport_profile(), stable_frames=2)
        result = observe(controller, image, 0.)

        assert not result["accepted"] and result["slots"] == {}
        assert result["discovery_evidence"]["viewport_attempt"]["reason"] == reason
        assert result["discovery_evidence"]["reason"] == "no_supported_panel_pair"
        cooldown = observe(controller, image, 1.)
        retried = observe(controller, image, 5.)
        assert not cooldown["discovery_attempted"] and cooldown["discovery_attempts"] == 1
        assert cooldown["retry_after_sec"] == 5.
        assert retried["discovery_attempted"] and retried["discovery_attempts"] == 2
        assert not retried["accepted"] and retried["slots"] == {}


def test_program_viewport_movement_requires_revalidation_and_a_new_epoch():
    controller = AdaptiveLayoutController(viewport_profile(), stable_frames=2)
    observe(controller, viewport_frame(), 0.)
    first = observe(controller, viewport_frame(), 1.)
    moved = viewport_frame(((100, 120, 896, 504),))

    invalid = observe(controller, moved, 2.)
    pending = observe(controller, moved, 6.)
    ready = observe(controller, moved, 7.)

    assert first["accepted"] and first["geometry_epoch"] == 1
    assert not invalid["accepted"] and not pending["accepted"]
    assert ready["accepted"] and ready["geometry_epoch"] == 2 and ready["transition"] == "switched"
    np.testing.assert_allclose(ready["viewport"], (100, 120, 896, 504), atol=4)


def test_program_viewport_cannot_validate_an_invalid_source_slot_mapping():
    configured = viewport_profile()
    slots = configured["layout"]["slots"]
    slots["blue_pick1"], slots["blue_pick2"] = slots["blue_pick2"], slots["blue_pick1"]
    controller = AdaptiveLayoutController(configured, stable_frames=2)
    observe(controller, viewport_frame(), 0.)

    result = observe(controller, viewport_frame(), 1.)

    assert not result["accepted"] and result["slots"] == {}


@pytest.mark.parametrize("obscured", ("outer_border", "whole_frame"))
def test_confirmed_profile_waits_through_inconclusive_evidence_without_rediscovery(obscured):
    controller = AdaptiveLayoutController({"layouts": {"standard": layout()}}, stable_frames=2)
    observe(controller, frame(), 0.)
    observe(controller, frame(), 1.)
    hidden = frame()
    if obscured == "outer_border":
        hidden[393:538, 387:394] = 35
    else:
        hidden[:] = 35

    for time_sec in (2., 3., 4.):
        uncertain = observe(controller, hidden, time_sec)
        assert not uncertain["accepted"] and uncertain["slots"] == {}
        assert uncertain["reason"] == "inconclusive_active_profile"
        assert uncertain["layout_id"] == "standard" and uncertain["geometry_epoch"] == 1
        assert uncertain["transition"] is None and not uncertain["discovery_attempted"]
        assert uncertain["discovery_attempts"] == 0
    recovered = observe(controller, frame(), 31.)

    assert recovered["accepted"] and recovered["geometry_epoch"] == 1
    assert recovered["transition"] is None and not recovered["discovery_attempted"]


def test_inconclusive_layout_retries_discovery_after_grace_and_cooldown_without_losing_active_geometry():
    controller = AdaptiveLayoutController(
        {"layouts": {"standard": layout()}}, stable_frames=2,
        inconclusive_grace_sec=5., discovery_cooldown_sec=10., validation_interval_sec=.05,
    )
    observe(controller, frame(), 0.)
    confirmed = observe(controller, frame(), 1.)
    hidden = np.full((600, 1000, 3), 35, np.uint8)

    waiting = observe(controller, hidden, 2.)
    before_grace = observe(controller, hidden, 6.9)
    first_retry = observe(controller, hidden, 7.)
    cooling_down = observe(controller, hidden, 8.)
    second_retry = observe(controller, hidden, 17.)
    recovered = observe(controller, frame(), 18.)

    assert not waiting["discovery_attempted"] and not before_grace["discovery_attempted"]
    assert first_retry["discovery_attempted"] and first_retry["discovery_attempts"] == 1
    assert first_retry["retry_after_sec"] == 17.
    assert not cooling_down["discovery_attempted"] and cooling_down["discovery_attempts"] == 1
    assert second_retry["discovery_attempted"] and second_retry["discovery_attempts"] == 2
    for uncertain in (waiting, before_grace, first_retry, cooling_down, second_retry):
        assert not uncertain["accepted"] and uncertain["slots"] == {}
        assert uncertain["layout_id"] == "standard" and uncertain["geometry_epoch"] == 1
        assert uncertain["transition"] is None and uncertain["review_required"]
    assert recovered["accepted"] and recovered["slots"] == confirmed["slots"]
    assert recovered["transition"] is None and recovered["geometry_epoch"] == 1


def test_discovery_retry_through_capture_preserves_verified_lock_evidence():
    from backend.scripts.capture_complete_drafts import capture_layout
    from backend.services.data.complete_draft import CompletionTracker

    configured = layout()
    configured.update(slot_mapping_verified=True,
                      slot_mapping={slot: slot for slot in configured["slots"]})
    profile = {"layout": configured, "adaptive_panels": {
        "enabled": True, "stable_frames": 2, "inconclusive_grace_sec": 2.,
        "discovery_cooldown_sec": 5.,
    }}
    tracker = CompletionTracker(capture_layout(profile), frame())
    tracker.validate_layout(frame(), 0.)
    assert tracker.validate_layout(distinct_frame(frame(), 1.), 1.)
    portrait = np.random.default_rng(73).integers(0, 256, (64, 40, 3), dtype=np.uint8)
    tracker.observe_slot_locks({}, 1.)
    tracker.observe_slot_locks({"blue_pick1": portrait}, 2.)
    tracker.observe_slot_locks({"blue_pick1": portrait}, 2.4)
    original = tuple(crop.copy() for crop in tracker.lock_event_crops["blue_pick1"])
    hidden = np.full((600, 1000, 3), 35, np.uint8)

    assert tracker.observe(hidden, 3.) is None
    assert tracker.observe(hidden, 5.) is None
    assert tracker.layout_state["discovery_attempted"]
    assert tracker.layout_state["layout_id"] == "legacy"
    event = next(item for item in tracker.verified_lock_events(5., {})
                 if item["slot"] == "blue_pick1")
    assert event["final_slot_verified"] and event["timestamp_sec"] == 2.
    assert event["stable_through_sec"] == 2.4 and not event["final_artwork_persisted"]
    for before, after in zip(original, tracker.lock_event_crops["blue_pick1"]):
        np.testing.assert_array_equal(before, after)


def test_positive_displacement_of_both_panels_still_requests_recovery():
    controller = AdaptiveLayoutController({"layouts": {"standard": layout()}}, stable_frames=2)
    observe(controller, frame(), 0.)
    observe(controller, frame(), 1.)
    moved = frame(top=280, blue_left=160, red_left=580, width=300, height=120)

    pending = observe(controller, moved, 10.)
    recovered = observe(controller, moved, 11.)

    assert pending["discovery_attempted"] and not pending["accepted"]
    assert recovered["accepted"] and recovered["transition"] == "switched"
    assert recovered["geometry_epoch"] == 2 and recovered["profile_status"] == "provisional"


def test_confirmed_full_frame_profile_can_discover_an_embedded_program_viewport():
    controller = AdaptiveLayoutController(viewport_profile(), stable_frames=2)
    standard = cv2.resize(frame(), (1280, 720))
    observe(controller, standard, 0.)
    initial = observe(controller, standard, 1.)

    pending = observe(controller, viewport_frame(), 10.)
    switched = observe(controller, viewport_frame(), 11.)

    assert initial["accepted"]
    assert pending["discovery_attempted"] and not pending["accepted"]
    assert switched["accepted"] and switched["transition"] == "switched"
    assert switched["geometry_epoch"] == 2


def test_positive_registered_profile_still_switches_after_inconclusive_frames():
    controller = AdaptiveLayoutController({"layouts": {
        "standard": layout(), "analysis": layout(top=.35),
    }}, stable_frames=2)
    observe(controller, frame(), 0.)
    observe(controller, frame(), 1.)
    hidden = np.full((600, 1000, 3), 35, np.uint8)

    uncertain = observe(controller, hidden, 10.)
    pending = observe(controller, frame(top=210), 11.)
    switched = observe(controller, frame(top=210), 12.)

    assert uncertain["reason"] == "inconclusive_active_profile"
    assert not pending["accepted"] and pending["reason"] == "validating_profile"
    assert switched["accepted"] and switched["layout_id"] == "analysis"
    assert switched["transition"] == "switched" and switched["geometry_epoch"] == 2
    assert all(not result["discovery_attempted"] for result in (uncertain, pending, switched))
