"""Sequential complete-draft capture, with no extracted-frame cache on disk.

Visual completeness is a review candidate, never automatic pick-lock confirmation.
"""

from __future__ import annotations

from collections import deque
from copy import deepcopy
import hashlib
from itertools import permutations
import math
from pathlib import Path
import queue
import re
import subprocess
import threading
import time

import cv2
import numpy as np

from backend.services.data.adaptive_pick_panels import AWAITING_LAYOUT_VALIDATION
from backend.services.data.vod_layouts import (
    crop_slots,
    _anchor_score,
    detect_active_video_bounds,
    slot_bounds_for_frame,
)


def artwork(crop):
    h, w = crop.shape[:2]
    return cv2.resize(
        crop[int(h * 0.12) : int(h * 0.88), int(w * 0.12) : int(w * 0.88)], (40, 64)
    )


def similarity(a, b):
    return float(cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED)[0, 0])


def portrait_similarity(a, b):
    """Compare portrait identity despite broadcast zoom/reframing animations."""
    spatial = similarity(a, b)
    histograms = []
    for image in (a, b):
        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
        histogram = cv2.calcHist([hsv], [0, 1], None, [18, 16], [0, 180, 0, 256])
        histograms.append(cv2.normalize(histogram, None))
    color = float(
        cv2.compareHist(histograms[0], histograms[1], cv2.HISTCMP_CORREL)
    )
    return max(spatial, color)


def same_locked_artwork(a, b, *, minimum_similarity=0.85):
    """Require spatial evidence for the same settled slot image.

    Color histograms are useful for matching portraits across framing changes,
    but overlays can share a portrait's colors. Lock persistence compares crops
    from the same physical slot and therefore fails closed on spatial mismatch.
    """
    if not isinstance(a, np.ndarray) or not isinstance(b, np.ndarray) or a.shape != b.shape:
        return False
    return similarity(a, b) >= minimum_similarity


def analysis_image(frame):
    """Reduce spatial work while preserving every temporal observation."""
    height, width = frame.shape[:2]
    return (
        cv2.resize(frame, (640, round(height * 640 / width))) if width > 640 else frame
    )


def resolve_slot_mapping(layout, *, allow_legacy_empty=False):
    """Resolve physical portrait rectangles to canonical logical pick slots.

    The owner-confirmed tournament default assigns the five leftmost rectangles
    to Blue from left to right and the five rightmost rectangles to Red from
    right to left. A vertical stack has no such order, so it keeps the screen-slot
    names it was saved with; these identify screen positions (owner-approved) and
    do not establish chronological pick order. A registered layout may override either convention
    with a complete physical-key to logical-key ``slot_mapping``.
    """
    logical_slots = {
        f"{team}_pick{index}"
        for team in ("blue", "red")
        for index in range(1, 6)
    }
    all_rectangles = layout.get("slots")
    if allow_legacy_empty and not all_rectangles:
        return {slot: slot for slot in logical_slots}
    if (not isinstance(all_rectangles, dict)
            or any(not isinstance(key, str) or not key for key in all_rectangles)):
        raise ValueError("Registered layouts must define physical slot rectangles")
    physical_slots = {key: rect for key, rect in all_rectangles.items() if "_pick" in key}
    if set(physical_slots) != logical_slots:
        raise ValueError(
            "Registered layouts must use the ten supported blue_pick/red_pick geometry keys"
        )

    if "slot_mapping" in layout:
        configured = layout["slot_mapping"]
        if (not isinstance(configured, dict)
                or set(configured) != set(physical_slots)
                or any(not isinstance(target, str) for target in configured.values())
                or set(configured.values()) != logical_slots
                or len(set(configured.values())) != len(logical_slots)):
            raise ValueError(
                "slot_mapping must map every physical slot exactly once to the ten logical pick slots"
            )
        return dict(configured)

    centers = []
    for slot, rectangle in physical_slots.items():
        if (not isinstance(rectangle, (list, tuple)) or len(rectangle) != 4
                or any(isinstance(value, bool) or not isinstance(value, (int, float))
                       or not math.isfinite(value) for value in rectangle)
                or rectangle[2] <= 0 or rectangle[3] <= 0):
            raise ValueError("Physical pick slot rectangles must contain finite x, y, width, and height")
        centers.append((rectangle[0] + rectangle[2] / 2, rectangle[1] + rectangle[3] / 2, slot))
    centers.sort()
    groups = {"blue": centers[:5], "red": centers[5:]}
    # A vertical stack is wider in y than in x; it has no left-to-right reading order.
    stacks = {
        team for team, group in groups.items()
        if max(c[0] for c in group) - min(c[0] for c in group)
        < max(c[1] for c in group) - min(c[1] for c in group)
    }
    rows = [c for team, group in groups.items() if team not in stacks for c in group]
    if any(right[0] - left[0] <= 1e-9 for left, right in zip(rows, rows[1:])):
        raise ValueError("Default slot mapping requires distinct horizontal slot centers")

    mapping = {}
    for team, group in groups.items():
        if team in stacks:
            # shortcut: saved names are trusted as ordered (calibration enforces it; hand-written
            # layouts are not checked), upgrade if stacks are ever registered without calibration.
            mapping.update({slot: slot for _, _, slot in group})
        else:
            ordered = group if team == "blue" else group[::-1]
            mapping.update({slot: f"{team}_pick{index}"
                            for index, (_, _, slot) in enumerate(ordered, start=1)})
    if set(mapping.values()) != logical_slots:
        raise ValueError(
            "Vertical slot stack names conflict with the left/right team convention; "
            "set slot_mapping explicitly"
        )
    return mapping


def _logical_slot_bounds(physical_bounds, mapping):
    return {mapping.get(physical, physical): bounds
            for physical, bounds in physical_bounds.items()}


class CompletionTracker:
    """Keep the first complete frame while validating a short consecutive run.

    Requires a known empty overlay and an observed incomplete draft. Cross-slot
        artwork movement invalidates this attempt even if all ten slots later fill.
    """

    def __init__(self, layout, baseline, minimum_frames=3):
        self.layout = layout
        calibrated = analysis_image(baseline)
        self.shape = calibrated.shape
        self.active_bounds = detect_active_video_bounds(calibrated)
        self.physical_bounds = slot_bounds_for_frame(
            layout,
            calibrated.shape,
            active_bounds=self.active_bounds,
        )
        self._active_slot_mapping = resolve_slot_mapping(layout, allow_legacy_empty=True)
        self.bounds = _logical_slot_bounds(self.physical_bounds, self._active_slot_mapping)
        self.anchor_bounds = slot_bounds_for_frame(
            {
                "coordinate_space": "normalized",
                "slots": {
                    str(i): anchor["bounds"]
                    for i, anchor in enumerate(layout.get("anchors", []))
                },
            },
            calibrated.shape,
            active_bounds=self.active_bounds,
        )
        self.references = {
            s: artwork(c) for s, c in self.crops(calibrated).items() if "_pick" in s
        }
        if len(self.references) != 10 or minimum_frames < 2:
            raise ValueError(
                "Ten calibrated pick slots and at least two observations required"
            )
        self.minimum_frames = minimum_frames
        self.freeze_first_lock = bool(
            layout.get("completion", {}).get("freeze_first_lock", False)
        )
        self.history = {}
        self.history_locations = {}
        self.first_movement_event = None
        self.first_movement_crops = {}
        self.previous = {}
        self.previous_complete = None
        self.incomplete_seen = False
        self.swap_seen = False
        self.candidate = None
        self.run = 0
        self.frames_examined = 0
        self.maximum_filled = 0
        self.anchor_frames = 0
        self.completion_observations = []
        self.completion_frames = []
        self.completion_identity_observations = []
        self.previous_identity_observation = None
        self.placeholder_seen = set()
        self.lock_candidates = {}
        self.lock_event_crops = {}
        self.lock_events = []
        self._unobserved_preserved_locks = set()
        self._visual_change_after_lock = set()
        self._interrupted_lock_candidates = set()
        self._visual_change_before_lock = set()
        self.layout_state = None
        self._layout_controller = None
        self._active_geometry_layout = layout
        adaptive = layout.get("adaptive_panels", {})
        if adaptive.get("enabled") is True:
            from backend.services.data.adaptive_pick_panels import AdaptiveLayoutController

            self._layout_controller = AdaptiveLayoutController(
                adaptive.get("registry", {"layout": layout}),
                validation_interval_sec=adaptive.get("validation_interval_sec", .25),
                discovery_cooldown_sec=adaptive.get("discovery_cooldown_sec", 5.),
                inconclusive_grace_sec=adaptive.get("inconclusive_grace_sec", 5.),
                stable_frames=adaptive.get("stable_frames", 3),
            )

    def _interrupt_layout_continuity(self):
        # Verified locks and earlier evidence survive an interruption in geometry.
        self._unobserved_preserved_locks.update(self.lock_event_crops)
        self.previous = {}
        self.previous_complete = None
        self.previous_identity_observation = None
        self.candidate, self.run = None, 0
        self.lock_candidates = {slot: value for slot, value in self.lock_candidates.items()
                                if slot in self.lock_event_crops}
        self._interrupted_lock_candidates.intersection_update(self.lock_candidates)

    def validate_layout(self, frame, time_sec):
        """Validate a geometry observation without resetting established draft facts."""
        if self._layout_controller is None:
            return True
        analysis = analysis_image(frame)
        result = self._layout_controller.observe(analysis, time_sec)
        if result.get("reason") == AWAITING_LAYOUT_VALIDATION:
            # Unsampled frame: not certified, but no evidence the layout failed. Skip it
            # without resetting temporal tracking or overwriting the last judged state.
            return False
        self.layout_state = deepcopy(result)
        self.layout_state["slot_mapping_validated"] = False
        if not result["accepted"]:
            self._interrupt_layout_continuity()
            return False
        if result["transition"] is not None:
            self._interrupt_layout_continuity()
        self.shape = analysis.shape
        self._active_geometry_layout = self._layout_controller.layouts[result["layout_id"]]
        mapping = resolve_slot_mapping(self._active_geometry_layout)
        self._active_slot_mapping = mapping
        self.physical_bounds = dict(result["slots"])
        self.bounds = _logical_slot_bounds(self.physical_bounds, mapping)
        self.layout_state["slot_mapping_validated"] = True
        self.layout_state["physical_to_logical_slot_mapping"] = dict(mapping)
        self.layout_state["identity_slot_geometry_validated"] = (
            self._active_geometry_layout.get("identity_crop_geometry_verified") is True
        )
        return bool(result["accepted"])

    def observe_slot_locks(self, filled, time_sec, *, geometry_ok=True):
        """Retain only stable final-card transitions, not transient hovers."""
        if self.freeze_first_lock and not geometry_ok:
            return
        for slot in self.references:
            # The first stable placeholder-to-artwork transition is the lock
            # evidence. Later role swaps must not replace it with the artwork
            # that happens to occupy this screen position at completion.
            if self.freeze_first_lock and slot in self.lock_event_crops:
                continue
            observed = filled.get(slot)
            candidate = self.lock_candidates.get(slot)
            if slot in self.lock_event_crops and candidate is not None:
                if observed is None or not same_locked_artwork(observed, candidate["last_crop"]):
                    self._unobserved_preserved_locks.add(slot)
                    self._visual_change_after_lock.add(slot)
                    continue
                self._unobserved_preserved_locks.discard(slot)
            elif slot in self._interrupted_lock_candidates:
                if observed is None:
                    self.placeholder_seen.add(slot)
                    self.lock_candidates.pop(slot, None)
                    self._interrupted_lock_candidates.discard(slot)
                    continue
                if candidate is None or not same_locked_artwork(observed, candidate["last_crop"]):
                    continue
                # The pre-lock visual changed and later returned. Start a fresh
                # stability window at the return; do not backdate commitment.
                candidate = {
                    "first_seen_sec": time_sec,
                    "last_seen_sec": time_sec,
                    "first_crop": observed.copy(),
                    "last_crop": observed.copy(),
                }
                self.lock_candidates[slot] = candidate
                self._interrupted_lock_candidates.discard(slot)
                continue
            if observed is None:
                self.placeholder_seen.add(slot)
                self.lock_candidates.pop(slot, None)
                self.lock_event_crops.pop(slot, None)
                continue
            if candidate is None:
                candidate = {
                    "first_seen_sec": time_sec,
                    "last_seen_sec": time_sec,
                    "first_crop": observed.copy(),
                    "last_crop": observed.copy(),
                }
                self.lock_candidates[slot] = candidate
                self.lock_event_crops.pop(slot, None)
            else:
                if not same_locked_artwork(observed, candidate["last_crop"]):
                    if slot not in self.lock_event_crops:
                        self._visual_change_before_lock.add(slot)
                        self._interrupted_lock_candidates.add(slot)
                    else:
                        self._unobserved_preserved_locks.add(slot)
                        self._visual_change_after_lock.add(slot)
                    continue
                candidate["last_seen_sec"] = time_sec
                candidate["last_crop"] = observed.copy()
                if (time_sec - candidate["first_seen_sec"] >= 0.3 and
                    slot in self.placeholder_seen):
                    self.lock_event_crops[slot] = (
                        candidate["first_crop"].copy(),
                        candidate["last_crop"].copy(),
                    )

    def verified_lock_events(self, settled_timestamp_sec, settled_filled=None):
        events = []
        for slot in sorted(self.references):
            candidate = self.lock_candidates.get(slot)
            accepted = slot in self.lock_event_crops and candidate is not None
            events.append({
                "slot": slot,
                "timestamp_sec": candidate["first_seen_sec"] if candidate else None,
                "stable_through_sec": candidate["last_seen_sec"] if candidate else None,
                "placeholder_observed": slot in self.placeholder_seen,
                "final_slot_verified": bool(accepted),
                "visual_change_before_lock": slot in self._visual_change_before_lock,
                "visual_change_after_lock": slot in self._visual_change_after_lock,
                "final_artwork_persisted": bool(
                    accepted and slot not in self._unobserved_preserved_locks
                    and candidate["first_seen_sec"] < settled_timestamp_sec
                    and settled_filled is not None
                    and slot in settled_filled
                    and same_locked_artwork(candidate["last_crop"], settled_filled[slot])
                ),
            })
        self.lock_events = events
        return events

    def crops(self, frame):
        if not self.bounds:
            return crop_slots(frame, self.layout)
        return {
            s: frame[y : y + h, x : x + w] for s, (x, y, w, h) in self.bounds.items()
        }

    def anchor_score(self, frame):
        if self._layout_controller is not None:
            return 1.0 if self.layout_state and self.layout_state["accepted"] else 0.0
        anchors = self.layout.get("anchors", [])
        if not anchors or not all(a.get("hashes") for a in anchors):
            return _anchor_score(
                frame, self.layout, Path("backend/data/layout_anchors")
            )
        scores = []
        for i, anchor in enumerate(anchors):
            x, y, w, h = self.anchor_bounds[str(i)]
            gray = cv2.cvtColor(
                cv2.resize(frame[y : y + h, x : x + w], (9, 8)), cv2.COLOR_BGR2GRAY
            )
            value = sum(
                int(v) << j
                for j, v in enumerate((gray[:, 1:] > gray[:, :-1]).flatten())
            )
            scores.append(
                max(
                    1 - (value ^ int(ref, 16)).bit_count() / 64
                    for ref in anchor["hashes"]
                )
            )
        return float(np.mean(scores))

    def settled_border_scores(self, frame):
        """Check the calibrated player-card seams below the portrait strip.

        MPL enlarges the last locked hero over its neighbour. Ten recognizable
        portraits can therefore precede ten normal-sized, non-overlapping cards.
        A layout without a reviewed border band keeps its existing behavior.
        """
        settings = self._active_geometry_layout.get("completion", {})
        band = settings.get("settled_border_band")
        if band is None:
            return None
        if len(band) != 2 or not 0 <= band[0] < band[1] <= 1:
            raise ValueError("Invalid settled player-card border band")
        ax, ay, aw, ah = self.active_bounds
        y0 = ay + round(band[0] * ah)
        y1 = ay + round(band[1] * ah)
        gray = cv2.cvtColor(frame[y0:y1], cv2.COLOR_BGR2GRAY)
        if gray.shape[0] < 2:
            return {"blue": [], "red": []}
        gray_max = settings.get("settled_border_gray_max", 195)
        tolerance = max(2, round(aw * 0.004))
        scores = {}
        for team in ("blue", "red"):
            slots = sorted(
                (bounds for slot, bounds in self.physical_bounds.items()
                 if slot.startswith(f"{team}_pick")),
                key=lambda bounds: bounds[0],
            )
            team_scores = []
            for left, right in zip(slots, slots[1:]):
                boundary = round((left[0] + left[2] + right[0]) / 2)
                columns = gray[:, max(0, boundary - tolerance):boundary + tolerance + 1]
                team_scores.append(
                    float(np.max(np.mean(columns < gray_max, axis=0)))
                    if columns.size else 0.0
                )
            scores[team] = team_scores
        return scores

    def settled_card_geometry(self, frame):
        scores = self.settled_border_scores(frame)
        if scores is None:
            return True, None
        settings = self._active_geometry_layout.get("completion", {})
        threshold = settings.get("settled_border_dark_fraction", 0.7)
        required = settings.get("settled_required_separators", {})
        accepted = all(
            sum(score >= threshold for score in scores[team])
            >= required.get(team, len(scores[team]))
            for team in ("blue", "red")
        )
        return accepted, scores

    def observe(self, frame, time_sec):
        self.frames_examined += 1
        analysis = analysis_image(frame)
        if self._layout_controller is not None and not self.validate_layout(analysis, time_sec):
            return None
        if analysis.shape != self.shape:
            self.candidate, self.run = None, 0
            self.completion_frames = []
            self.completion_identity_observations = []
            return None
        anchor = self.anchor_score(analysis)
        if anchor is None or anchor < self.layout.get("completion", {}).get(
            "anchor_threshold", 0.65
        ):
            self.candidate, self.run = None, 0
            self.completion_frames = []
            self.completion_identity_observations = []
            return None
        self.anchor_frames += 1
        filled = {}
        for slot, crop in self.crops(analysis).items():
            if slot not in self.references:
                continue
            observed = artwork(crop)
            neutral = np.mean(
                (crop.max(axis=2) - crop.min(axis=2) < 35) & (crop.mean(axis=2) > 185)
            )
            difference = np.mean(
                np.abs(observed.astype(float) - self.references[slot].astype(float))
            )
            if (
                similarity(observed, self.references[slot]) < 0.65
                and similarity(
                    observed[20:44, 8:32], self.references[slot][20:44, 8:32]
                )
                < 0.6
                and difference > 30
                and np.std(observed) > 20
                and neutral < (0.4 if self.references[slot].mean() > 150 else 1.0)
            ):
                filled[slot] = observed
        self.maximum_filled = max(self.maximum_filled, len(filled))
        geometry_ok, geometry_scores = self.settled_card_geometry(analysis)
        self.observe_slot_locks(filled, time_sec, geometry_ok=geometry_ok)
        for slot, observed in filled.items():
            own = self.history.get(slot)
            own_score = similarity(observed, own) if own is not None else -1
            # Compare within a team; opposing heroes cannot be exchanged.
            moved = [
                (other, similarity(observed, ref))
                for other, ref in self.history.items()
                if other != slot and other.split("_")[0] == slot.split("_")[0]
            ]
            if own is not None:
                for other, score in moved:
                    if (
                        score > 0.9
                        and score > own_score + 0.2
                        and other in filled
                        and similarity(filled[other], own) > 0.9
                        and similarity(filled[other], own)
                        > similarity(filled[other], self.history[other]) + 0.2
                    ):
                        self.swap_seen = True
                        if self.first_movement_event is None:
                            self.first_movement_event = {
                                "kind": "reciprocal_slot_artwork_movement",
                                "source_time_sec": float(time_sec),
                                "observation_index": self.frames_examined,
                                "observation_index_basis": "capture_attempt_1_based",
                                "source_frame_sha256": hashlib.sha256(frame.tobytes()).hexdigest(),
                                "source_frame_shape": list(frame.shape),
                                "slots": [slot, other],
                                "history": {
                                    name: dict(self.history_locations.get(name, {}))
                                    for name in (slot, other)
                                },
                                "scores": {
                                    "slot_to_own_history": own_score,
                                    "slot_to_other_history": score,
                                    "other_to_slot_history": similarity(filled[other], own),
                                    "other_to_own_history": similarity(filled[other], self.history[other]),
                                },
                                "thresholds": {
                                    "cross_similarity_min_exclusive": 0.9,
                                    "cross_over_own_margin_min_exclusive": 0.2,
                                    "history_update_similarity_min_exclusive": 0.99,
                                },
                                "anchor_score": anchor,
                                "anchor_threshold": self.layout.get("completion", {}).get("anchor_threshold", 0.65),
                                "lock_geometry_accepted": bool(geometry_ok),
                                "accepted_lock_proof": False,
                                "crops": [],
                            }
                            self.first_movement_crops = {
                                slot: observed.copy(), other: filled[other].copy(),
                            }
                        break
        stable = len(filled) == 10 and geometry_ok and all(
            slot in self.previous
            and np.mean(
                np.abs(observed.astype(float) - self.previous[slot].astype(float))
            )
            < 5.0
            for slot, observed in filled.items()
        )
        if len(filled) < 10:
            self.incomplete_seen = True
            self.candidate, self.run = None, 0
            self.completion_frames = []
            self.completion_identity_observations = []
        elif not stable:
            self.candidate, self.run = None, 0
            self.completion_frames = []
            self.completion_identity_observations = []
        elif self.incomplete_seen and not self.swap_seen:
            if self.candidate is None:
                self.candidate = self.previous_complete or (frame.copy(), time_sec)
                self.run = 1 if self.previous_complete is not None else 0
                if self.previous_complete is not None:
                    previous_frame, previous_time = self.previous_complete
                    self.completion_observations = [
                        (self.pick_crops(previous_frame), previous_time)
                    ]
                    self.completion_frames = [(previous_frame.copy(), previous_time)]
                    self.completion_identity_observations = (
                        [self.previous_identity_observation]
                        if self.previous_identity_observation is not None else []
                    )
            self.completion_observations.append((self.pick_crops(frame), time_sec))
            self.completion_observations = self.completion_observations[-self.minimum_frames :]
            self.completion_frames.append((frame.copy(), time_sec))
            self.completion_frames = self.completion_frames[-self.minimum_frames:]
            self.completion_identity_observations.append(
                self.identity_crops(frame, timestamp_sec=time_sec)
            )
            self.completion_identity_observations = self.completion_identity_observations[-self.minimum_frames:]
            self.run += 1
            if self.run >= self.minimum_frames:
                selected, timestamp = self.candidate
                if self.freeze_first_lock and any(
                    slot in filled
                    and portrait_similarity(crops[1], filled[slot]) < 0.85
                    for slot, crops in self.lock_event_crops.items()
                ):
                    self.swap_seen = True
                    self.candidate, self.run = None, 0
                    self.completion_observations = []
                    self.completion_frames = []
                    return None
                self.verified_lock_events(timestamp, filled)
                return selected, {
                    "timestamp_sec": timestamp,
                    "validated_through_sec": time_sec,
                    "frames_examined": self.frames_examined,
                    "consecutive_complete_frames": self.run,
                    "status": "visual_completion_candidate",
                    "swap_detected_before_selection": False,
                    "needs_human_lock_confirmation": True,
                    "settled_separator_scores": geometry_scores,
                    **({"adaptive_layout": deepcopy(self.layout_state), "chronology_usable": False}
                       if self._layout_controller is not None else {}),
                }
        for slot, observed in filled.items():
            if slot not in self.history or (
                slot in self.previous
                and similarity(observed, self.previous[slot]) > 0.99
            ):
                self.history[slot] = observed.copy()
                self.history_locations[slot] = {
                    "source_time_sec": float(time_sec),
                    "observation_index": self.frames_examined,
                }
        self.previous = filled
        self.previous_complete = (
            (frame.copy(), time_sec) if len(filled) == 10 and geometry_ok else None
        )
        self.previous_identity_observation = (
            self.identity_crops(frame, timestamp_sec=time_sec)
            if len(filled) == 10 and geometry_ok else None
        )
        return None

    def pick_crops(self, frame):
        """Return normalized pick portraits using the calibrated active area."""
        analysis = analysis_image(frame)
        return {
            slot: artwork(crop).copy()
            for slot, crop in self.crops(analysis).items()
            if "_pick" in slot
        }

    def identity_crops(self, frame, *, timestamp_sec=None):
        """Snapshot raw source pixels and the geometry used for each identity crop."""
        height, width = frame.shape[:2]
        analysis_height, analysis_width = self.shape[:2]
        if self._layout_controller is not None and not (
            self.layout_state and self.layout_state["accepted"]
        ):
            return {"crops": {}, "source_bounds": {}, "timestamp_sec": timestamp_sec,
                    "source_shape": tuple(frame.shape), "layout_state": deepcopy(self.layout_state)}
        expected_shape = ((round(height * 640 / width), 640, *frame.shape[2:])
                          if width > 640 else frame.shape)
        if expected_shape != self.shape:
            return {"crops": {}, "source_bounds": {}, "timestamp_sec": timestamp_sec,
                    "source_shape": tuple(frame.shape), "layout_state": deepcopy(self.layout_state)}
        scale_x, scale_y = width / analysis_width, height / analysis_height
        bounds = {}
        crops = {}
        for slot, (x, y, w, h) in self.bounds.items():
            if "_pick" not in slot:
                continue
            x0, y0 = round(x * scale_x), round(y * scale_y)
            x1, y1 = round((x + w) * scale_x), round((y + h) * scale_y)
            if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
                continue
            bounds[slot] = (x0, y0, x1 - x0, y1 - y0)
            crops[slot] = frame[y0:y1, x0:x1].copy()
        return {"crops": crops, "source_bounds": bounds,
                "timestamp_sec": timestamp_sec, "source_shape": tuple(frame.shape),
                "layout_state": deepcopy(self.layout_state)}


class ReferenceCompletionTracker(CompletionTracker):
    """Match the ten actual broadcast portraits, independent of their final slots.

    The reference must be visually checked to contain ten heroes. Its slot order
    is not treated as pick order, so a post-swap reference is also usable.
    """

    def __init__(self, layout, reference, minimum_frames=3, calibration_frame=None):
        super().__init__(
            layout,
            reference if calibration_frame is None else calibration_frame,
            minimum_frames,
        )
        self.references = {
            s: artwork(c)
            for s, c in self.crops(analysis_image(reference)).items()
            if "_pick" in s
        }
        self.reference_sample = self.pick_crops(reference)
        self.initial_permutation = None

    def observe(self, frame, time_sec):
        self.frames_examined += 1
        analysis = analysis_image(frame)
        if self._layout_controller is not None and not self.validate_layout(analysis, time_sec):
            return None
        if analysis.shape != self.shape:
            self.run, self.candidate = 0, None
            return None
        anchor = self.anchor_score(analysis)
        if anchor is None or anchor < self.layout.get("completion", {}).get(
            "anchor_threshold", 0.65
        ):
            self.run, self.candidate = 0, None
            return None
        self.anchor_frames += 1
        assignment = {}
        confidence = {}
        for slot, crop in self.crops(analysis).items():
            if slot not in self.references:
                continue
            observed = artwork(crop)
            scores = sorted(
                (
                    (similarity(observed, ref), key)
                    for key, ref in self.references.items()
                    if key.split("_")[0] == slot.split("_")[0]
                ),
                reverse=True,
            )
            if scores[0][0] >= 0.85 and scores[0][0] - scores[1][0] >= 0.08:
                assignment[slot] = scores[0][1]
                confidence[slot] = scores[0][0]
        assignment = {
            s: hero
            for s, hero in assignment.items()
            if list(assignment.values()).count(hero) == 1
        }
        geometry_ok, geometry_scores = self.settled_card_geometry(analysis)
        self.maximum_filled = max(self.maximum_filled, len(assignment))
        pool_matched = len(assignment) == 10
        minimum_confidence = min(confidence.values()) if pool_matched else None
        pool_mean_confidence = (
            float(np.mean(list(confidence.values()))) if pool_matched else None
        )
        permutation = None
        globally_matched = None
        if pool_matched:
            permutation = tuple(
                tuple(
                    int(assignment[f"{team}_pick{index}"].rsplit("pick", 1)[1]) - 1
                    for index in range(1, 6)
                )
                for team in ("blue", "red")
            )
        elif geometry_ok and self.initial_permutation is not None:
            # An enlarged reference can contaminate adjacent portrait crops.
            # Once card geometry settles, a globally constrained team pool is
            # enough to prove all ten remain present; it does not name heroes.
            current = self.pick_crops(frame)
            globally_matched = {
                team: best_portrait_assignment([current], [self.reference_sample], team)
                for team in ("blue", "red")
            }
            coverage = self.layout.get("completion", {})
            if all(
                accepted_portrait_assignment(
                    item,
                    min_similarity=coverage.get("pool_min_similarity", 0.35),
                    min_mean_similarity=coverage.get("pool_mean_similarity", 0.7),
                    # This check proves team-pool coverage only. The enlarged
                    # reference itself can make an individual row margin
                    # negative; no hero label comes from this permutation.
                    min_slot_margin=-1.0,
                    min_team_margin=0.03,
                )
                for item in globally_matched.values()
            ):
                pool_matched = True
                permutation = tuple(
                    globally_matched[team]["permutation"]
                    for team in ("blue", "red")
                )
                minimum_confidence = min(
                    min(item["assigned_scores"])
                    for item in globally_matched.values()
                )
                pool_mean_confidence = float(np.mean([
                    item["mean_similarity"] for item in globally_matched.values()
                ]))
                self.maximum_filled = 10
        if permutation is not None:
            if self.initial_permutation is None:
                self.initial_permutation = permutation
            elif permutation != self.initial_permutation:
                self.swap_seen = True
        if not pool_matched or not geometry_ok or self.swap_seen:
            if not pool_matched:
                self.incomplete_seen = True
            self.run, self.candidate = 0, None
            self.completion_observations = []
            self.completion_frames = []
            self.completion_identity_observations = []
        elif self.incomplete_seen:
            if self.candidate is None:
                self.candidate = (frame.copy(), time_sec)
                self.completion_observations = []
                self.completion_frames = []
                self.completion_identity_observations = []
            self.completion_observations.append((self.pick_crops(frame), time_sec))
            self.completion_observations = self.completion_observations[
                -self.minimum_frames :
            ]
            self.completion_frames.append((frame.copy(), time_sec))
            self.completion_frames = self.completion_frames[-self.minimum_frames :]
            self.completion_identity_observations.append(
                self.identity_crops(frame, timestamp_sec=time_sec)
            )
            self.completion_identity_observations = self.completion_identity_observations[-self.minimum_frames:]
            self.run += 1
            if self.run >= self.minimum_frames:
                selected, timestamp = self.candidate
                return selected, {
                    "timestamp_sec": timestamp,
                    "validated_through_sec": time_sec,
                    "frames_examined": self.frames_examined,
                    "consecutive_complete_frames": self.run,
                    "status": "visual_completion_candidate",
                    "method": "video_reference_matching",
                    "minimum_similarity": minimum_confidence,
                    "mean_pool_similarity": pool_mean_confidence,
                    "swap_detected_before_selection": False,
                    "needs_human_lock_confirmation": True,
                    "settled_separator_scores": geometry_scores,
                    **({"adaptive_layout": deepcopy(self.layout_state), "chronology_usable": False}
                       if self._layout_controller is not None else {}),
                }
        return None


def best_portrait_assignment(query_samples, reference_samples, team):
    """Find the best one-to-one slot permutation for one team's portraits."""
    query_slots = [f"{team}_pick{index}" for index in range(1, 6)]
    reference_slots = [f"{team}_pick{index}" for index in range(1, 6)]
    if not query_samples or not reference_samples or any(
        slot not in sample
        for sample in (*query_samples, *reference_samples)
        for slot in query_slots
    ):
        return None
    matrix = np.array(
        [
            [
                float(
                    np.median(
                        [
                            portrait_similarity(
                                query[query_slot], reference[reference_slot]
                            )
                            for query in query_samples
                            for reference in reference_samples
                        ]
                    )
                )
                for reference_slot in reference_slots
            ]
            for query_slot in query_slots
        ]
    )
    ranked = sorted(
        (
            (float(sum(matrix[index, choice] for index, choice in enumerate(order))), order)
            for order in permutations(range(5))
        ),
        reverse=True,
    )
    best_total, best_order = ranked[0]
    second_total = ranked[1][0]
    assigned = [float(matrix[index, choice]) for index, choice in enumerate(best_order)]
    row_margins = [
        float(matrix[index, choice] - max(np.delete(matrix[index], choice)))
        for index, choice in enumerate(best_order)
    ]
    return {
        "mapping": {
            query_slots[index]: reference_slots[choice]
            for index, choice in enumerate(best_order)
        },
        "permutation": tuple(best_order),
        "assigned_scores": assigned,
        "row_margins": row_margins,
        "team_assignment_margin": float((best_total - second_total) / 5),
        "mean_similarity": float(best_total / 5),
    }


def accepted_portrait_assignment(
    assignment,
    *,
    min_similarity=0.35,
    min_mean_similarity=0.65,
    min_slot_margin=-0.15,
    min_team_margin=0.04,
):
    return bool(
        assignment
        and min(assignment["assigned_scores"]) >= min_similarity
        and assignment["mean_similarity"] >= min_mean_similarity
        and min(assignment["row_margins"]) >= min_slot_margin
        and assignment["team_assignment_margin"] >= min_team_margin
    )


def collect_last_stable_role_observations(
    frames,
    tracker,
    *,
    first_timestamp,
    tail_sec=20,
    sampling_interval_sec=0.1,
    minimum_observations=3,
):
    """Keep the last stable complete portrait arrangement entirely in memory."""
    first_samples = [crops for crops, _ in tracker.completion_observations]
    if not first_samples:
        raise ValueError("Complete-draft observations are unavailable")
    last_sampled = first_timestamp
    active_permutation = None
    active_samples = deque(maxlen=minimum_observations)
    last_stable = None
    for frame, timestamp in frames:
        if timestamp > first_timestamp + tail_sec:
            break
        if timestamp - last_sampled < sampling_interval_sec:
            continue
        last_sampled = timestamp
        # The overlay may deliberately animate or replace its central anchors when
        # portraits move into role order. Matching the same ten portraits is the
        # stronger invariant here, so do not require the calibration anchors to
        # remain unchanged after the first complete frame has been established.
        crops = tracker.pick_crops(frame)
        assignments = {
            team: best_portrait_assignment(first_samples, [crops], team)
            for team in ("blue", "red")
        }
        if not all(accepted_portrait_assignment(value) for value in assignments.values()):
            active_permutation = None
            active_samples.clear()
            continue
        permutation = tuple(
            assignments[team]["permutation"] for team in ("blue", "red")
        )
        if permutation != active_permutation:
            active_permutation = permutation
            active_samples.clear()
        active_samples.append((crops, timestamp))
        if len(active_samples) == minimum_observations:
            last_stable = {
                "samples": [sample for sample, _ in active_samples],
                "timestamp_sec": active_samples[-1][1],
                "permutation": {
                    team: list(assignments[team]["permutation"])
                    for team in ("blue", "red")
                },
            }
    return last_stable


def find_complete_frame(frames, tracker, *, timings=None, diagnostics=None, on_progress=None):
    """Return the first validated complete frame without writing it to disk."""
    iterator = iter(frames)
    while True:
        wait_started = time.perf_counter() if diagnostics is not None else None
        try:
            frame, timestamp = next(iterator)
        except StopIteration:
            break
        finally:
            if diagnostics is not None:
                diagnostics["decoder_wait_wall_seconds"] += time.perf_counter() - wait_started
        if diagnostics is not None:
            diagnostics["decoded_frames"] += 1
            diagnostics["decoded_image_bytes"] += frame.nbytes
            diagnostics.setdefault("first_source_time_sec", float(timestamp))
            diagnostics["last_source_time_sec"] = float(timestamp)
        started = time.perf_counter()
        try:
            result = tracker.observe(frame, timestamp)
        finally:
            elapsed = time.perf_counter() - started
            if diagnostics is not None:
                diagnostics["detector_wall_seconds"] += elapsed
            if timings is not None:
                timings["layout_detection_ms"] = timings.get("layout_detection_ms", 0.0) + elapsed * 1000.0
        if on_progress is not None and tracker.frames_examined % 300 == 0:
            on_progress()
        if result is not None:
            return result
        if tracker.swap_seen:
            break
    return None


def decoded_frames(command, *, fps, start_sec=0, idle_timeout=30, use_timestamps=False):
    """Decode every source frame from FFmpeg's MJPEG pipe; close it on early stop.

    Only a small in-memory queue is retained. No video or surplus JPEG is written.
    The caller must close this generator (use contextlib.closing).
    """
    if fps <= 0:
        raise ValueError("Source FPS must be positive")
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    chunks = queue.Queue(maxsize=4)
    stopped = threading.Event()
    errors = deque(maxlen=8)
    timestamps = queue.Queue()

    def read_stdout():
        while not stopped.is_set():
            chunk = process.stdout.read1(65536)
            while not stopped.is_set():
                try:
                    chunks.put(chunk, timeout=0.1)
                    break
                except queue.Full:
                    pass
            if not chunk:
                break

    def read_stderr():
        for line in process.stderr:
            errors.append(line)
            match = re.search(rb"\bn:\s*\d+.*?\bpts_time:([-\d.]+)", line)
            if match:
                timestamps.put(float(match.group(1)))

    reader = threading.Thread(target=read_stdout, daemon=True)
    error_reader = threading.Thread(target=read_stderr, daemon=True)
    reader.start()
    error_reader.start()
    pending = bytearray()
    index = 0
    try:
        while True:
            try:
                chunk = chunks.get(timeout=idle_timeout)
            except queue.Empty:
                raise TimeoutError(
                    "No video frames received within the media timeout"
                ) from None
            if not chunk:
                if process.wait(timeout=5):
                    raise RuntimeError(
                        "FFmpeg could not decode the bounded VOD section"
                    )
                break
            pending.extend(chunk)
            if len(pending) > 16 * 1024 * 1024:
                raise ValueError("Invalid oversized JPEG from decoder")
            while True:
                end = pending.find(b"\xff\xd9")
                if end < 0:
                    break
                encoded = bytes(pending[: end + 2])
                del pending[: end + 2]
                frame = cv2.imdecode(np.frombuffer(encoded, np.uint8), cv2.IMREAD_COLOR)
                if frame is None:
                    raise ValueError("Invalid decoded frame")
                timestamp = index / fps
                if use_timestamps:
                    try:
                        timestamp = timestamps.get(timeout=idle_timeout)
                    except queue.Empty:
                        raise ValueError(
                            "Decoder did not supply a source timestamp"
                        ) from None
                yield frame, start_sec + timestamp
                index += 1
    finally:
        stopped.set()
        if process.poll() is None:
            process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        reader.join(timeout=5)
        error_reader.join(timeout=5)
        process.stdout.close()
        process.stderr.close()


def select_complete_frame(frames, tracker, destination):
    """Save only the selected image. The input iterator is consumed until success."""
    result = find_complete_frame(frames, tracker)
    if result is not None:
        selected, metadata = result
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_name(destination.stem + ".partial.jpg")
        try:
            if not cv2.imwrite(str(temporary), selected):
                raise OSError("Unable to save complete draft frame")
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)
        return {**metadata, "frame": str(destination.resolve())}
    return {
        "status": "needs_review",
        "reason": "swap_detected"
        if tracker.swap_seen
        else "no_observed_complete_transition",
        "frames_examined": tracker.frames_examined,
        "maximum_filled_slots": tracker.maximum_filled,
        "anchor_frames": tracker.anchor_frames,
    }
