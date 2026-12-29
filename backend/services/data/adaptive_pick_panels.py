"""Localize two five-card grids without using artwork as an anchor.

The result describes screen geometry only. It never establishes that a card is a
hero, that a pick is committed, or that screen order is chronological order.
"""

from __future__ import annotations

from itertools import combinations
from copy import deepcopy
from hashlib import blake2b
import math
from time import perf_counter

import cv2
import numpy as np

from backend.services.data.vod_layouts import slot_bounds_for_frame

# Reason for a distinct frame that falls between two sampled validations: the
# controller did not judge it, so it is neither accepted nor a layout failure.
AWAITING_LAYOUT_VALIDATION = "awaiting_layout_validation"


class _SearchBudgetExceeded(RuntimeError):
    def __init__(self, work, limit):
        self.evidence = {"work": work, "limit": limit}


def _abstain(reason, *, confidence=0.0, evidence=None):
    return {
        "accepted": False, "method": "structural_grid", "reason": reason,
        "confidence": float(confidence), "slots": {}, "panels": {}, "structural_grids": {},
        "transforms": {}, "evidence": evidence or {}, "chronology_usable": False,
    }


def _union(boxes):
    left, top = min(b[0] for b in boxes), min(b[1] for b in boxes)
    return (left, top, max(b[0] + b[2] for b in boxes) - left,
            max(b[1] + b[3] for b in boxes) - top)


def _line_segments(mask):
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    lines = sorted((cv2.boundingRect(c) for c in contours), key=lambda b: b[0])
    merged = []
    for x, y, width, height in lines:
        center = x + (width - 1) / 2
        for index, (other_x, start, end) in enumerate(merged):
            overlap = min(y + height, end) - max(y, start)
            if abs(center - other_x) <= 4 and overlap >= .5 * min(height, end - start):
                merged[index] = ((center + other_x) / 2, min(y, start), max(y + height, end))
                break
        else:
            merged.append((center, y, y + height))
    return merged


def _candidates(edges, prior, scale_range):
    """Fit repeated separators and both row borders; portrait pixels are ignored."""
    _, _, panel_width, panel_height = prior
    minimum, maximum = scale_range
    # Transposing makes vertical slot stacks use the same structural fit.
    vertical = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((5, 1), np.uint8))
    vertical = cv2.morphologyEx(
        vertical, cv2.MORPH_OPEN,
        np.ones((max(8, round(panel_height * minimum * .65)), 1), np.uint8),
    )
    horizontal = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((1, 5), np.uint8))
    horizontal = cv2.morphologyEx(
        horizontal, cv2.MORPH_OPEN,
        np.ones((1, max(8, round(panel_width * minimum * .12))), np.uint8),
    )
    segments = _line_segments(vertical)
    if len(segments) > 256:
        raise _SearchBudgetExceeded("line_segments", 256)
    _, frame_width = edges.shape
    vertical_prefix = np.pad(np.cumsum(
        cv2.dilate(vertical, np.ones((1, 7), np.uint8)) > 0, axis=0), ((1, 0), (0, 0)))
    horizontal_prefix = np.pad(np.cumsum(
        cv2.dilate(horizontal, np.ones((7, 1), np.uint8)) > 0, axis=1), ((0, 0), (1, 0)))
    found = {}
    generated_hypotheses = 0
    # Evaluate each physical row band once, independent of how many lines trace it.
    bands = sorted({(top, bottom) for _, top, bottom in segments})
    for top, bottom in bands:
        height = bottom - top
        if not panel_height * minimum <= height <= panel_height * maximum:
            continue
        aligned = np.array([x for x, y0, y1 in segments
                            if min(bottom, y1) - max(top, y0) >= height * .55])
        if len(aligned) < 6:
            continue
        first, second = np.triu_indices(len(aligned), 1)
        starts, differences = aligned[first], aligned[second] - aligned[first]
        hypotheses = []
        for count in range(1, 6):
            pitch = differences / count
            keep = (5 * pitch >= panel_width * minimum) & (5 * pitch <= panel_width * maximum)
            for offset in range(6 - count):
                hypotheses.append(np.column_stack((starts[keep] - offset * pitch[keep], 5 * pitch[keep])))
        generated_hypotheses += sum(len(batch) for batch in hypotheses)
        if generated_hypotheses > 100000:
            raise _SearchBudgetExceeded("grid_hypotheses", 100000)
        rectangles = np.unique(np.rint(np.concatenate(hypotheses)).astype(int), axis=0)
        left, width = rectangles.T
        rectangles = rectangles[(left >= 0) & (left + width < frame_width)]
        if not len(rectangles):
            continue
        left, width = rectangles.T
        positions = np.rint(left[:, None] + width[:, None] * np.arange(6) / 5).astype(int)
        seams = (vertical_prefix[bottom, positions] - vertical_prefix[top, positions]) / height
        # All six edges must be present; extrapolation cannot validate a grid.
        keep = np.all(seams >= .55, axis=1)
        rectangles, seams = rectangles[keep], seams[keep]
        if not len(rectangles):
            continue
        left, width = rectangles.T
        borders = np.column_stack([
            (horizontal_prefix[y, left + width] - horizontal_prefix[y, left]) / width
            for y in (top, bottom - 1)
        ])
        keep = np.all(borders >= .5, axis=1)
        rectangles, seams, borders = rectangles[keep], seams[keep], borders[keep]
        # A partial candidate list cannot establish a unique panel pair.
        if len(found) + len(rectangles) > 256:
            raise _SearchBudgetExceeded("supported_grids", 256)
        # Eligibility already applies the individual support floors. Preserve
        # the remaining evidence for ranking: dividing by .6 and clipping made
        # almost every eligible broadcast edge arrangement score exactly 1.0.
        confidences = .65 * np.mean(seams, axis=1) + .35 * np.mean(borders, axis=1)
        for rectangle, seam, border, confidence in zip(rectangles, seams, borders, confidences):
            left, width = (int(v) for v in rectangle)
            key = (left, top, width, height)
            found[key] = {
                "bounds": (left, top + 1, width, height - 2), "confidence": float(confidence),
                "separator_support": seam.tolist(), "border_support": border.tolist(),
            }
    # Multiple edge traces of the same physical grid count as one candidate.
    return list(found.values())


def _overlap(a, b):
    intersection = max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])) * max(
        0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    return intersection / max(1, a[2] * a[3] + b[2] * b[3] - intersection)


def _compatible_named_slots(first, second):
    """Allow inset differences only when each named slot stays in one cell."""
    if set(first["slots"]) != set(second["slots"]):
        return False
    for team in ("blue", "red"):
        names = [f"{team}_pick{index}" for index in range(1, 6)]
        centers = [np.array([
            (geometry["slots"][name][0] + geometry["slots"][name][2] / 2,
             geometry["slots"][name][1] + geometry["slots"][name][3] / 2)
            for name in names
        ]) for geometry in (first, second)]
        axis = int(np.argmax(np.abs(centers[0][-1] - centers[0][0])))
        grid = first["structural_grids"][team]
        pitch = grid[axis + 2] / 5
        for first_center, second_center in zip(*centers):
            first_cell = math.floor((first_center[axis] - grid[axis]) / pitch)
            second_cell = math.floor((second_center[axis] - grid[axis]) / pitch)
            if (first_cell != second_cell
                    or np.linalg.norm(first_center - second_center) > .25 * pitch):
                return False
    return True


def _rank_candidates(candidates, prior):
    """Select one stable representative per grid using this panel's own prior."""
    def prior_distance(item):
        x, y, width, height = item["bounds"]
        px, py, pwidth, pheight = prior
        return (abs(x - px) / max(pwidth, 1) + abs(y - py) / max(pheight, 1)
                + abs(width - pwidth) / max(pwidth, 1)
                + abs(height - pheight) / max(pheight, 1))

    ordered = sorted(candidates, key=lambda item: (
        -item["confidence"], prior_distance(item), item["bounds"],
    ))
    rectangles = np.array([item["bounds"] for item in ordered], dtype=float).reshape(-1, 4)
    remaining = np.arange(len(ordered))
    distinct = []
    while remaining.size:
        selected = remaining[0]
        boxes, box = rectangles[remaining], rectangles[selected]
        intersection = np.prod(np.maximum(0, np.minimum(boxes[:, :2] + boxes[:, 2:], box[:2] + box[2:])
                                         - np.maximum(boxes[:, :2], box[:2])), axis=1)
        union = np.prod(boxes[:, 2:], axis=1) + box[2] * box[3] - intersection
        same_grid = intersection / np.maximum(1, union) >= .8
        # Inner/outer edge traces are one physical candidate. Once grouped,
        # retain the representative nearest this panel's calibrated prior;
        # ranking by edge density alone favors shortened interior rectangles.
        representative = min(remaining[same_grid], key=lambda index: (
            prior_distance(ordered[index]), -ordered[index]["confidence"], ordered[index]["bounds"],
        ))
        distinct.append({**ordered[representative], "bounds": tuple(ordered[representative]["bounds"])})
        remaining = remaining[~same_grid]
    distinct.sort(key=lambda item: (-item["confidence"], prior_distance(item), item["bounds"]))
    return distinct


def _rectangle(raw, *, relative=False):
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        raise ValueError("Expected a rectangle")
    values = tuple(float(value) for value in raw)
    x, y, width, height = values
    if (not all(math.isfinite(value) for value in values)
            or min(width, height) <= 0
            or (relative and (min(x, y) < 0 or x + width > 1 + 1e-9 or y + height > 1 + 1e-9))):
        raise ValueError("Invalid rectangle")
    return values


def _within_panel(rectangle, panel):
    x, y, width, height = rectangle
    px, py, panel_width, panel_height = panel
    return (px + x * panel_width, py + y * panel_height,
            width * panel_width, height * panel_height)


def _calibrated_geometry(layout, shape):
    """Resolve independent panel, structural-grid and portrait-crop priors."""
    raw_slots = dict(layout.get("slots", {}))
    configured = layout.get("pick_panels", {})
    if not isinstance(configured, dict):
        raise ValueError("Invalid panels")
    panel_rectangles, grid_rectangles = {}, {}
    for team in ("blue", "red"):
        panel = configured.get(team)
        if panel is None:
            continue
        bounds = _rectangle(panel["bounds"])
        panel_rectangles[team] = list(bounds)
        grid_rectangles[team] = list(_within_panel(
            _rectangle(panel.get("structural_grid", [0, 0, 1, 1]), relative=True), bounds,
        ))
        crops = panel.get("slot_crops")
        if crops is not None:
            if "structural_grid" not in panel:
                raise ValueError("Panel-relative crops require an explicit structural grid")
            expected = {f"{team}_pick{index}" for index in range(1, 6)}
            if not isinstance(crops, dict) or set(crops) != expected:
                raise ValueError("Five panel-relative crop rectangles required")
            for slot, crop in crops.items():
                raw_slots[slot] = list(_within_panel(_rectangle(crop, relative=True), bounds))
    for slot in tuple(raw_slots):
        if slot.startswith(("blue_pick", "red_pick")):
            raw_slots[slot] = list(_rectangle(raw_slots[slot]))
    resolved_layout = {**layout, "slots": raw_slots}
    native = slot_bounds_for_frame(resolved_layout, shape)
    panels = slot_bounds_for_frame({**layout, "slots": panel_rectangles}, shape)
    grids = slot_bounds_for_frame({**layout, "slots": grid_rectangles}, shape)
    return raw_slots, native, panels, grids


def locate_pick_panels(frame, profile):
    """Return revalidated screen-slot boxes in native frame pixels, or abstain.

    ``profile`` may be a capture profile containing ``layout`` or a layout itself.
    Its ten pick boxes are geometry priors, including individual slot overrides.
    Each optional ``pick_panels`` entry has complete ``bounds``; ``slot_crops``
    maps five slot IDs to normalized panel-relative crops, and ``structural_grid``
    is a separate normalized panel-relative rectangle whose six separators and
    two borders must be observed. Crops need not intersect that anchor band.
    Optional ``adaptive_panels`` settings are ``scale_range`` (default .55–1.5),
    ``minimum_confidence`` (.75), and ``minimum_margin`` (.04). No input is mutated.
    Dense scenes exceeding the bounded search work abstain without using a partial
    candidate list; manual calibration remains necessary in that case.
    """
    if (not isinstance(frame, np.ndarray) or frame.ndim not in (2, 3)
            or not frame.size or min(frame.shape[:2]) < 32
            or frame.dtype != np.uint8 or not isinstance(profile, dict)
            or (frame.ndim == 3 and frame.shape[2] not in (1, 3))):
        return _abstain("invalid_frame_or_profile")
    layout = profile.get("layout", profile)
    settings = profile.get("adaptive_panels", layout.get("adaptive_panels", {}) if isinstance(layout, dict) else {})
    if not isinstance(layout, dict) or not isinstance(settings, dict):
        return _abstain("invalid_frame_or_profile")
    try:
        expected = {f"{team}_pick{i}" for team in ("blue", "red") for i in range(1, 6)}
        raw_slots, native, panel_priors, grid_priors = _calibrated_geometry(layout, frame.shape)
        if not expected.issubset(raw_slots):
            return _abstain("ten_pick_slot_priors_required")
        for slot in expected:
            if (len(raw_slots[slot]) != 4 or
                    not all(math.isfinite(float(v)) for v in raw_slots[slot]) or
                    min(float(v) for v in raw_slots[slot][2:]) <= 0):
                return _abstain("invalid_slot_prior")
        scale_range = tuple(float(v) for v in settings.get("scale_range", (.55, 1.5)))
        minimum_confidence = float(settings.get("minimum_confidence", .75))
        minimum_margin = float(settings.get("minimum_margin", .04))
        if (len(scale_range) != 2 or not 0 < scale_range[0] <= scale_range[1] <= 3
                or not 0 <= minimum_confidence <= 1 or not 0 <= minimum_margin <= 1):
            return _abstain("invalid_detection_settings")
    except (KeyError, TypeError, ValueError, OverflowError):
        return _abstain("invalid_panel_prior" if layout.get("pick_panels") else "invalid_slot_prior")
    height, width = frame.shape[:2]
    if any(x < 0 or y < 0 or x + w > width or y + h > height
           for slot, (x, y, w, h) in native.items() if slot in expected):
        return _abstain("slot_prior_outside_frame")
    if any(_overlap(native[a], native[b]) > .04 for a, b in combinations(expected, 2)):
        return _abstain("overlapping_slot_priors")
    # Search remains bounded at 960px. Capture may already pass a 640px
    # analysis frame; report the actual input and search resolution so saved
    # full-frame probes cannot be mistaken for an identical live-capture run.
    factor = min(1., 960 / width)
    image = cv2.resize(frame, (round(width * factor), round(height * factor))) if factor < 1 else frame
    resolution_evidence = {
        "source_resolution": [width, height],
        "search_resolution": [image.shape[1], image.shape[0]],
        "search_scale": factor,
    }

    def abstain(reason, *, confidence=0.0, evidence=None):
        return _abstain(reason, confidence=confidence,
                        evidence={**resolution_evidence, **(evidence or {})})

    # Canny's strongest-channel gradient keeps isoluminant colored panel borders.
    edges = cv2.Canny(image, 50, 150)
    priors, axes, candidates, candidate_cache = {}, {}, {}, {}
    for team in ("blue", "red"):
        boxes = [native[f"{team}_pick{i}"] for i in range(1, 6)]
        panel = panel_priors.get(team, _union(boxes))
        if (panel[0] < 0 or panel[1] < 0 or panel[0] + panel[2] > width
                or panel[1] + panel[3] > height
                or any(_overlap(panel, box) <= 0 for box in boxes)):
            return abstain("invalid_panel_prior")
        panel_priors[team] = panel
        priors[team] = grid_priors.get(team, panel)
        centers = np.array([(x + w / 2, y + h / 2) for x, y, w, h in boxes])
        axis = 0 if np.ptp(centers[:, 0]) >= np.ptp(centers[:, 1]) else 1
        axes[team] = axis
        if (np.any(np.diff(centers[:, axis]) == 0) or
                not (np.all(np.diff(centers[:, axis]) > 0) or np.all(np.diff(centers[:, axis]) < 0))):
            return abstain("slot_orientation_is_ambiguous")
        prior = tuple(value * factor for value in priors[team])
        if axis == 1:
            prior = prior[1], prior[0], prior[3], prior[2]
        cache_key = axis, prior[2], prior[3]
        if cache_key not in candidate_cache:
            try:
                candidate_cache[cache_key] = _candidates(edges.T if axis == 1 else edges, prior, scale_range)
            except _SearchBudgetExceeded as exc:
                return abstain("structural_search_budget_exceeded", evidence=exc.evidence)
        found = _rank_candidates(candidate_cache[cache_key], prior)
        if axis == 1:
            for item in found:
                x, y, w, h = item["bounds"]
                item["bounds"] = y, x, h, w
        candidates[team] = found

    def candidate_diagnostics(team):
        return [{
            "bounds": list(item["bounds"]), "confidence": item["confidence"],
            "separator_support": item["separator_support"],
            "border_support": item["border_support"],
        } for item in candidates[team][:8]]

    pairs = []
    pair_rejections = {
        "overlap": 0, "relative_direction": 0,
        "vertical_alignment": 0, "gap": 0,
    }
    prior_dx = priors["red"][0] - priors["blue"][0]
    prior_dy = priors["red"][1] - priors["blue"][1]
    for blue in candidates["blue"]:
        for red in candidates["red"]:
            b, r = blue["bounds"], red["bounds"]
            if _overlap(b, r) > 0:
                pair_rejections["overlap"] += 1
                continue
            if abs(prior_dx) >= abs(prior_dy):
                if (r[0] - b[0]) * prior_dx <= 0:
                    pair_rejections["relative_direction"] += 1
                    continue
                if abs(r[1] - b[1]) > max(b[3], r[3]) * .5:
                    pair_rejections["vertical_alignment"] += 1
                    continue
                gap = (r[0] - b[0] - b[2]) if prior_dx > 0 else (b[0] - r[0] - r[2])
                prior_gap = abs(prior_dx) - (priors["blue"][2] if prior_dx > 0 else priors["red"][2])
                maximum_gap_ratio = max(1.5, 1.5 * prior_gap / max(priors["blue"][2], priors["red"][2]))
                if gap < 0 or gap > maximum_gap_ratio * max(b[2], r[2]):
                    pair_rejections["gap"] += 1
                    continue
            elif (r[1] - b[1]) * prior_dy <= 0:
                pair_rejections["relative_direction"] += 1
                continue
            # Generic broadcast graphics can supply perfect separators at a
            # different scale. Compare each panel against its own prior before
            # measuring bilateral scale agreement; moderate independent axis
            # changes remain possible, but incompatible sub-grids lose support.
            scale_agreement = float(np.mean([
                min(b[axis] / priors["blue"][axis], r[axis] / priors["red"][axis])
                / max(b[axis] / priors["blue"][axis], r[axis] / priors["red"][axis])
                for axis in (2, 3)
            ]))
            confidence = min(blue["confidence"], red["confidence"]) * scale_agreement
            pairs.append((confidence, blue, red, scale_agreement))
    pairs.sort(key=lambda item: item[0], reverse=True)
    search_evidence = {
        "candidate_counts": {team: len(items) for team, items in candidates.items()},
        "candidate_examples": {team: candidate_diagnostics(team) for team in ("blue", "red")},
        "pair_rejections": pair_rejections,
    }
    if not pairs:
        return abstain("no_supported_panel_pair", evidence=search_evidence)
    confidence, blue, red, scale_agreement = pairs[0]
    search_evidence.update(best_scale_agreement=scale_agreement,
                           best_confidence=confidence,
                           runner_up_confidence=pairs[1][0] if len(pairs) > 1 else None)
    if confidence < minimum_confidence:
        return abstain("low_structural_confidence", confidence=confidence,
                       evidence={**search_evidence, "best_confidence": confidence,
                                 "minimum_confidence": minimum_confidence})
    if len(pairs) > 1 and confidence - pairs[1][0] < minimum_margin:
        return abstain("ambiguous_panel_pair", confidence=confidence,
                       evidence={**search_evidence, "best_confidence": confidence,
                                 "runner_up_confidence": pairs[1][0], "minimum_margin": minimum_margin})
    panels, slots, transforms, structural_grids = {}, {}, {}, {}
    for team, candidate in (("blue", blue), ("red", red)):
        x, y, w, h = (value / factor for value in candidate["bounds"])
        px, py, pw, ph = priors[team]
        sx, sy = w / pw, h / ph
        tx, ty = x - sx * px, y - sy * py
        structural_grids[team] = tuple(round(v) for v in (x, y, w, h))
        a, b, c, d = panel_priors[team]
        panels[team] = tuple(round(v) for v in (sx * a + tx, sy * b + ty, sx * c, sy * d))
        transforms[team] = {"scale_x": sx, "scale_y": sy, "translate_x": tx, "translate_y": ty}
        for index in range(1, 6):
            slot = f"{team}_pick{index}"
            a, b, c, d = native[slot]
            slots[slot] = tuple(round(v) for v in (sx * a + tx, sy * b + ty, sx * c, sy * d))
    if any(x < 0 or y < 0 or w < 1 or h < 1 or x + w > width or y + h > height
           for x, y, w, h in [*panels.values(), *slots.values()]):
        return abstain("transformed_geometry_outside_frame")
    if _overlap(panels["blue"], panels["red"]) > 0:
        return abstain("transformed_panels_overlap")
    return {
        "accepted": True, "method": "structural_grid", "reason": None,
        "confidence": float(confidence), "slots": slots, "panels": panels,
        "transforms": transforms, "structural_grids": structural_grids,
        "evidence": {**resolution_evidence, **search_evidence, "blue": blue, "red": red},
        "chronology_usable": False,
    }


def _registered_layouts(registry):
    """Accept the existing layout registry and older embedded capture profiles."""
    if not isinstance(registry, dict):
        raise ValueError("A layout registry or capture profile is required")
    configured = registry.get("layouts")
    if configured is None and "layout" in registry:
        layout = deepcopy(registry["layout"])
        if isinstance(layout, dict):
            status = registry.get("status", registry.get("calibration", {}).get("review_status"))
            if status is not None:
                layout["status"] = "provisional" if status == "development_candidate_unconfirmed" else status
        configured = {registry.get("layout_id", "legacy"): layout}
    if configured is None and "slots" in registry:
        configured = {registry.get("layout_id", "legacy"): registry}
    if not isinstance(configured, dict) or not configured:
        raise ValueError("At least one registered layout is required")
    resolved = {str(key): deepcopy(value.get("layout", value))
                for key, value in configured.items() if isinstance(value, dict)}
    resolved = {key: value for key, value in resolved.items()
                if value.get("status", "active") in ("active", "registered", "provisional")}
    if not resolved:
        raise ValueError("At least one registered layout is required")
    return resolved


def _border_support(edges, rectangle):
    x, y, width, height = (round(value) for value in rectangle)
    if (x < 0 or y < 0 or width < 2 or height < 2
            or x + width >= edges.shape[1] or y + height >= edges.shape[0]):
        return None
    return [float(np.mean(edges[y:y + height + 1, column])) for column in (x, x + width)] + [
        float(np.mean(edges[row, x:x + width + 1])) for row in (y, y + height)]


def _locate_program_viewport(frame, settings, aspect_ratio):
    """Find a unique complete outer rectangle; artwork is never an anchor."""
    height, width = frame.shape[:2]
    factor = min(1., 1280 / width)
    image = cv2.resize(frame, (round(width * factor), round(height * factor))) if factor < 1 else frame
    edges = cv2.Canny(image, 50, 150)
    minimum_scale = .55
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=100,
                            minLineLength=round(image.shape[1] * minimum_scale), maxLineGap=20)
    empty = {"accepted": False, "method": "complete_program_border", "reason": "no_complete_program_border"}
    if lines is None:
        return empty
    segments = [(min(x0, x1), round((y0 + y1) / 2), max(x0, x1))
                for x0, y0, x1, y1 in lines.reshape(-1, 4) if abs(y1 - y0) <= 2]
    if len(segments) > 128:
        return {**empty, "reason": "program_border_search_budget_exceeded"}
    supported = []
    expanded = cv2.dilate(edges, np.ones((5, 5), np.uint8)) > 0
    minimum_support = float(settings.get("minimum_border_support", .9))
    if not .9 <= minimum_support <= 1:
        return {**empty, "reason": "invalid_program_border_settings"}
    for first, second in combinations(segments, 2):
        left, right = round((first[0] + second[0]) / 2), round((first[2] + second[2]) / 2)
        top, bottom = sorted((first[1], second[1]))
        panel_width, panel_height = right - left, bottom - top
        if (panel_width < image.shape[1] * minimum_scale or panel_height <= 0
                or abs(panel_width / panel_height / aspect_ratio - 1) > .015
                or abs(first[0] - second[0]) > max(4, panel_width * .02)
                or abs(first[2] - second[2]) > max(4, panel_width * .02)):
            continue
        # A crossing line can extend one Hough segment beyond the true corner.
        # Retain each observed endpoint pair and validate its complete sides.
        for candidate_left, candidate_right in ((left, right), (first[0], first[2]), (second[0], second[2])):
            bounds = (candidate_left, top, candidate_right - candidate_left, panel_height)
            support = _border_support(expanded, bounds)
            if support is not None and min(support) >= minimum_support:
                supported.append({"bounds": bounds, "confidence": min(support), "border_support": support})
    distinct = _rank_candidates(supported, (0, 0, image.shape[1], image.shape[0]))
    if len(distinct) != 1:
        return {**empty, "reason": "ambiguous_program_borders" if distinct else empty["reason"],
                "candidate_count": len(distinct)}
    selected = distinct[0]
    return {"accepted": True, "method": "complete_program_border", "reason": None,
            "viewport": tuple(round(value / factor) for value in selected["bounds"]),
            "border_support": selected["border_support"], "confidence": selected["confidence"],
            "coordinate_space": "native_frame_pixels", "candidate_count": 1}


def _fixed_geometry(frame, layout, *, with_diagnostics=False):
    """Validate calibrated geometry in place, optionally explaining rejection."""
    diagnostic = {
        "matched": False, "reason": "invalid_profile_geometry",
        "evidence": {"teams": {}, "anchors": [], "failed_checks": []},
    }

    def rejected(reason, **check):
        diagnostic["reason"] = reason
        if check:
            diagnostic["evidence"]["failed_checks"].append(check)
        return (None, diagnostic) if with_diagnostics else None

    def accepted(geometry):
        diagnostic.update(matched=True, reason=None)
        return (geometry, diagnostic) if with_diagnostics else geometry

    try:
        _, bounds, panels, grids = _calibrated_geometry(layout, frame.shape)
        expected = {f"{team}_pick{i}" for team in ("blue", "red") for i in range(1, 6)}
        if not expected.issubset(bounds):
            return rejected("missing_slot_priors")
        slots = {slot: bounds[slot] for slot in sorted(expected)}
        for team in ("blue", "red"):
            panels.setdefault(team, _union([slots[f"{team}_pick{i}"] for i in range(1, 6)]))
            grids.setdefault(team, panels[team])
        height, width = frame.shape[:2]
        if with_diagnostics:
            diagnostic["evidence"].update({
                "source_resolution": [width, height],
                "expected_slot_bounds": slots,
                "expected_panel_bounds": panels,
                "expected_grid_bounds": grids,
            })
        if any(x < 0 or y < 0 or w < 2 or h < 2 or x + w > width or y + h > height
               for x, y, w, h in [*slots.values(), *panels.values(), *grids.values()]):
            return rejected("geometry_outside_frame")
        if any(_overlap(slots[a], slots[b]) > .04 for a, b in combinations(expected, 2)):
            return rejected("overlapping_slot_geometry")
        if _overlap(panels["blue"], panels["red"]) > 0:
            return rejected("overlapping_panel_geometry")
        for team in ("blue", "red"):
            boxes = [slots[f"{team}_pick{i}"] for i in range(1, 6)]
            axis = 0 if abs(boxes[-1][0] - boxes[0][0]) >= abs(boxes[-1][1] - boxes[0][1]) else 1
            centers = np.array([box[axis] + box[axis + 2] / 2 for box in boxes])
            distances = np.diff(centers)
            if not (np.all(distances > 0) or np.all(distances < 0)):
                return rejected("slot_order_not_monotonic", team=team)
            pitch = grids[team][axis + 2] / 5
            expected_centers = grids[team][axis] + (np.arange(5) + .5) * pitch
            if distances[0] < 0:
                expected_centers = expected_centers[::-1]
            residual = float(np.max(np.abs(centers - expected_centers)) / pitch)
            if residual > .25:
                return rejected("slot_centers_not_grid_aligned", team=team,
                                maximum_pitch_residual=residual, threshold=.25)
        factor = min(1., 640 / width)
        image = cv2.resize(frame, (round(width * factor), round(height * factor))) if factor < 1 else frame
        if with_diagnostics:
            diagnostic["evidence"].update({
                "validation_resolution": [image.shape[1], image.shape[0]],
                "validation_scale": factor,
            })
        raw_edges = cv2.Canny(image, 50, 150)
        edges = cv2.dilate(raw_edges, np.ones((5, 5), np.uint8)) > 0
        viewport = layout.get("program_viewport", {})
        if viewport.get("enabled") is True and "bounds" in viewport:
            rectangle = slot_bounds_for_frame({"coordinate_space": "normalized", "slots": {
                "viewport": viewport["bounds"]}}, frame.shape)["viewport"]
            support = _border_support(edges, [value * factor for value in rectangle])
            if support is None or min(support) < float(viewport.get("minimum_border_support", .9)):
                return rejected(
                    "program_viewport_border_not_supported", border_support=support,
                    threshold=float(viewport.get("minimum_border_support", .9)),
                )
            diagnostic["evidence"]["viewport"] = {
                "method": "complete_program_border", "border_support": support,
                "coordinate_space": "native_frame_pixels",
            }
            return accepted({"slots": slots, "panels": panels, "structural_grids": grids,
                             "viewport": rectangle, "viewport_evidence": {
                                 "method": "complete_program_border", "border_support": support,
                                 "coordinate_space": "native_frame_pixels"}})
        grid_evidence = {}
        grid_rejected = False
        anchor_rejected = False
        for team in ("blue", "red"):
            x, y, w, h = (round(value * factor) for value in grids[team])
            centers = [slots[f"{team}_pick{i}"] for i in range(1, 6)]
            axis = 0 if abs(centers[-1][0] - centers[0][0]) >= abs(centers[-1][1] - centers[0][1]) else 1
            distances = np.diff([box[axis] + box[axis + 2] / 2 for box in centers])
            if not (np.all(distances > 0) or np.all(distances < 0)):
                return rejected("slot_order_not_monotonic", team=team)
            plane = edges if axis == 0 else edges.T
            oriented_edges = raw_edges if axis == 0 else raw_edges.T
            if axis == 1:
                x, y, w, h = y, x, h, w
            if w < 5 or h < 2:
                return rejected("structural_grid_too_small", team=team, grid_bounds=grids[team])
            seams = [float(np.mean(plane[y:y + h, min(plane.shape[1] - 1, x + round(w * i / 5))]))
                     for i in range(6)]
            borders = [float(np.mean(plane[min(plane.shape[0] - 1, row), x:x + w])) for row in (y, y + h)]
            # Wide dilation alone saturates on high-texture non-draft scenes.
            # Require separated long dividers aligned to the expected lattice,
            # independently of those broad edge-coverage measurements.
            dividers = cv2.morphologyEx(
                oriented_edges, cv2.MORPH_OPEN, np.ones((max(8, round(h * .1)), 1), np.uint8),
            )
            dividers = cv2.dilate(dividers, np.ones((1, 5), np.uint8)) > 0
            directional_support = [float(np.mean(dividers[
                y:y + h, min(dividers.shape[1] - 1, x + round(w * i / 5))
            ])) for i in range(6)]
            directional_indices = [index for index, value in enumerate(directional_support) if value >= .4]
            directional_alignment = (len(directional_indices) >= 2
                                     and directional_indices[-1] - directional_indices[0] >= 2)
            team_evidence = {
                "grid_bounds": grids[team], "separator_support": seams,
                "separator_threshold": .55, "border_support": borders,
                "border_threshold": .5,
                "directional_separator_support": directional_support,
                "directional_separator_indices": directional_indices,
                "directional_separator_threshold": .4,
                "directional_alignment_supported": directional_alignment,
            }
            supported = [index for index, support in enumerate(seams) if support >= .55]
            strict_support = len(supported) == 6 and min(borders) >= .5
            # Known coordinates constrain the lattice. A missing *internal*
            # divider may be occluded, but both extremities and two internal
            # dividers must still support the same five-cell grid. Stronger
            # row borders compensate for the missing features; cold discovery
            # still requires all six separators before creating a new prior.
            distributed_support = (
                0 in supported and 5 in supported and len(supported) >= 4
                and min(borders) >= .75
                and float(np.mean([seams[index] for index in supported])) >= .8
            )
            team_evidence.update(
                supported_separator_count=len(supported), supported_separator_indices=supported,
                strict_grid_supported=strict_support,
                validation_method=("complete_grid_support" if strict_support and directional_alignment else
                                   "distributed_grid_support" if distributed_support and directional_alignment else None),
                distributed_border_threshold=.75, distributed_mean_separator_threshold=.8,
                score=.65 * float(np.mean(seams)) + .35 * float(np.mean(borders)),
            )
            grid_evidence[team] = team_evidence
            if with_diagnostics:
                diagnostic["evidence"]["teams"][team] = team_evidence
        for team, team_evidence in grid_evidence.items():
            weak_seams = [
                {"team": team, "kind": "separator", "index": index,
                 "support": support, "threshold": team_evidence["separator_threshold"]}
                for index, support in enumerate(team_evidence["separator_support"])
                if support < team_evidence["separator_threshold"]
            ]
            weak_borders = [
                {"team": team, "kind": "border", "index": index,
                 "support": support, "threshold": team_evidence["border_threshold"]}
                for index, support in enumerate(team_evidence["border_support"])
                if support < team_evidence["border_threshold"]
            ]
            supported = team_evidence["validation_method"] is not None
            if weak_seams and not supported:
                grid_rejected = True
                if with_diagnostics:
                    diagnostic["evidence"]["failed_checks"].extend(weak_seams)
                diagnostic["reason"] = "insufficient_separator_support"
            if weak_borders and not supported:
                grid_rejected = True
                if with_diagnostics:
                    diagnostic["evidence"]["failed_checks"].extend(weak_borders)
                if diagnostic["reason"] == "invalid_profile_geometry":
                    diagnostic["reason"] = "insufficient_border_support"
            if not team_evidence["directional_alignment_supported"]:
                grid_rejected = True
                if with_diagnostics:
                    diagnostic["evidence"]["failed_checks"].append({
                        "team": team, "kind": "directional_alignment",
                        "supported_indices": team_evidence["directional_separator_indices"],
                        "minimum_count": 2, "minimum_index_span": 2,
                    })
                if diagnostic["reason"] == "invalid_profile_geometry":
                    diagnostic["reason"] = "insufficient_directional_alignment"
            if supported and weak_seams:
                team_evidence["occluded_separator_indices"] = [item["index"] for item in weak_seams]
        if grid_rejected and not with_diagnostics:
            return None
        for anchor in layout.get("anchors", []):
            supplementary = anchor.get("supplementary_only") is True
            if supplementary and not with_diagnostics:
                continue
            hashes = anchor.get("hashes", [])
            if supplementary:
                evidence = {
                    "name": anchor.get("name"), "evaluated": False,
                    "used_for_acceptance": False,
                }
                if not isinstance(hashes, (list, tuple)) or not hashes:
                    evidence["reason"] = "missing_hashes"
                    diagnostic["evidence"]["anchors"].append(evidence)
                    continue
                try:
                    box = slot_bounds_for_frame(
                        {"coordinate_space": "normalized", "slots": {"anchor": anchor["bounds"]}},
                        frame.shape,
                    )["anchor"]
                    x, y, w, h = box
                    if x < 0 or y < 0 or w < 1 or h < 1 or x + w > width or y + h > height:
                        evidence["reason"] = "anchor_outside_frame"
                        diagnostic["evidence"]["anchors"].append(evidence)
                        continue
                    crop = frame[y:y + h, x:x + w]
                    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
                    small = cv2.resize(gray, (9, 8))
                    observed = sum(int(bit) << i for i, bit in enumerate(
                        (small[:, 1:] > small[:, :-1]).flat
                    ))
                    scores = [1 - (observed ^ int(value, 16)).bit_count() / 64 for value in hashes]
                    threshold = float(layout.get("completion", {}).get("anchor_threshold", .75))
                except (AttributeError, KeyError, TypeError, ValueError, OverflowError, cv2.error):
                    evidence["reason"] = "invalid_anchor_metadata"
                    diagnostic["evidence"]["anchors"].append(evidence)
                    continue
                evidence.update(
                    evaluated=True, score=max(scores), template_scores=scores,
                    observed_hash=f"{observed:016x}", threshold=threshold,
                    normalized_bounds=anchor["bounds"], observed_bounds=box,
                )
                diagnostic["evidence"]["anchors"].append(evidence)
                continue
            if not hashes:
                if with_diagnostics:
                    diagnostic["evidence"]["anchors"].append({
                        "name": anchor.get("name"), "evaluated": False,
                        "reason": "missing_hashes",
                    })
                return rejected("anchor_hashes_missing", anchor=anchor.get("name"))
            box = slot_bounds_for_frame({"coordinate_space": "normalized", "slots": {"anchor": anchor["bounds"]}}, frame.shape)["anchor"]
            x, y, w, h = box
            crop = frame[y:y + h, x:x + w]
            if crop.size == 0:
                return rejected("anchor_outside_frame", anchor=anchor.get("name"))
            gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
            small = cv2.resize(gray, (9, 8))
            observed = sum(int(bit) << i for i, bit in enumerate((small[:, 1:] > small[:, :-1]).flat))
            scores = [1 - (observed ^ int(value, 16)).bit_count() / 64 for value in hashes]
            score = max(scores)
            threshold = float(layout.get("completion", {}).get("anchor_threshold", .75))
            if with_diagnostics:
                diagnostic["evidence"]["anchors"].append({
                    "name": anchor.get("name"), "evaluated": True, "score": score,
                    "template_scores": scores, "observed_hash": f"{observed:016x}",
                    "threshold": threshold, "normalized_bounds": anchor["bounds"],
                    "observed_bounds": box, "used_for_acceptance": not supplementary,
                })
            if not supplementary and score < threshold:
                anchor_rejected = True
                if with_diagnostics:
                    diagnostic["evidence"]["failed_checks"].append({
                        "kind": "anchor", "name": anchor.get("name"),
                        "score": score, "threshold": threshold,
                    })
                if diagnostic["reason"] == "invalid_profile_geometry":
                    diagnostic["reason"] = "anchor_mismatch"
        if grid_rejected or anchor_rejected or (with_diagnostics and diagnostic["evidence"]["failed_checks"]):
            return (None, diagnostic) if with_diagnostics else None
        return accepted({"slots": slots, "panels": panels, "structural_grids": grids,
                         "evidence": grid_evidence})
    except (KeyError, TypeError, ValueError, OverflowError, cv2.error):
        return rejected("invalid_profile_geometry")


def _displaced_border_evidence(frame, layout):
    """Cheap positive evidence only; missing lines never establish displacement."""
    height, width = frame.shape[:2]
    factor = min(1., 640 / width)
    image = cv2.resize(frame, (round(width * factor), round(height * factor))) if factor < 1 else frame
    edges = cv2.Canny(image, 50, 150)
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    if len(contours) > 256:
        return None
    expanded = cv2.dilate(edges, np.ones((5, 5), np.uint8)) > 0
    candidates = []
    for contour in contours:
        polygon = cv2.approxPolyDP(contour, cv2.arcLength(contour, True) * .01, True)
        if len(polygon) != 4 or not cv2.isContourConvex(polygon):
            continue
        x, y, w, h = cv2.boundingRect(contour)
        if min(w, h) < 8:
            continue
        bounds = (x, y, w - 1, h - 1)
        support = _border_support(expanded, bounds)
        if support is not None and min(support) >= .9:
            candidates.append({"bounds": bounds, "confidence": min(support), "border_support": support})
    candidates = _rank_candidates(candidates, (0, 0, image.shape[1], image.shape[0]))
    viewport = layout.get("program_viewport", {})
    if viewport.get("enabled") is True:
        if "bounds" in viewport:
            expected = slot_bounds_for_frame({"coordinate_space": "normalized", "slots": {
                "viewport": viewport["bounds"]}}, image.shape)["viewport"]
        else:
            expected = (0, 0, image.shape[1], image.shape[0])
        reference_aspect = layout.get("aspect_ratio", [expected[2], expected[3]])
        aspect = reference_aspect[0] / reference_aspect[1]
        moved = [item for item in candidates
                 if item["bounds"][2] >= image.shape[1] * .55
                 and abs(item["bounds"][2] / item["bounds"][3] / aspect - 1) <= .015
                 and max(abs(a - b) for a, b in zip(item["bounds"], expected)) > 3]
        if len(moved) == 1:
            return {"method": "displaced_complete_program_border", "bounds": moved[0]["bounds"],
                    "border_support": moved[0]["border_support"], "coordinate_space": "analysis_pixels"}
        return None
    _, slots, panels, _ = _calibrated_geometry(layout, image.shape)
    for team in ("blue", "red"):
        panels.setdefault(team, _union([slots[f"{team}_pick{i}"] for i in range(1, 6)]))
    eligible = {team: [item for item in candidates
                       if .55 <= item["bounds"][2] / panel[2] <= 1.5
                       and .55 <= item["bounds"][3] / panel[3] <= 1.5]
                for team, panel in panels.items()}
    prior_dx, prior_dy = panels["red"][0] - panels["blue"][0], panels["red"][1] - panels["blue"][1]
    for blue in eligible["blue"]:
        for red in eligible["red"]:
            b, r = blue["bounds"], red["bounds"]
            if _overlap(b, r) > 0:
                continue
            if abs(prior_dx) >= abs(prior_dy):
                if (r[0] - b[0]) * prior_dx <= 0 or abs(r[1] - b[1]) > max(b[3], r[3]) * .5:
                    continue
            elif (r[1] - b[1]) * prior_dy <= 0 or abs(r[0] - b[0]) > max(b[2], r[2]) * .5:
                continue
            if any(max(abs(a - value) for a, value in zip(item["bounds"], panels[team])) > 3
                   for team, item in (("blue", blue), ("red", red))):
                return {"method": "displaced_complete_panel_borders", "panels": {"blue": b, "red": r},
                        "coordinate_space": "analysis_pixels"}
    return None


class AdaptiveLayoutController:
    """Track validated geometry only; callers retain draft facts independently.

    ``registry`` accepts the existing ``layouts`` registry or a legacy capture
    profile containing ``layout``. Observations use monotonic source timestamps.
    Sampling caches geometry between checks; it does not certify unsampled frames.
    No returned geometry establishes slot content, pick commitment or chronology.
    """

    def __init__(self, registry, *, validation_interval_sec=.25, discovery_cooldown_sec=5.,
                 inconclusive_grace_sec=5., stable_frames=3, profile_diagnostics=False):
        self.layouts = _registered_layouts(registry)
        if (not self.layouts or not math.isfinite(validation_interval_sec) or validation_interval_sec <= 0
                or not math.isfinite(discovery_cooldown_sec) or discovery_cooldown_sec <= 0
                or not math.isfinite(inconclusive_grace_sec) or inconclusive_grace_sec <= 0
                or not isinstance(stable_frames, int) or stable_frames < 2
                or not isinstance(profile_diagnostics, bool)):
            raise ValueError("Positive intervals and at least two stable frames are required")
        self.validation_interval_sec = validation_interval_sec
        self.discovery_cooldown_sec = discovery_cooldown_sec
        self.inconclusive_grace_sec = inconclusive_grace_sec
        self.stable_frames = stable_frames
        self.profile_diagnostics = profile_diagnostics
        self.active_layout_id = None
        self.geometry_epoch = 0
        self._pending = None
        self._stable = 0
        self._pending_frame_hashes = set()
        self._last_time = -math.inf
        self._next_validation = -math.inf
        self._last_result = None
        self._last_validation_hash = None
        self._frame_shape = None
        self._registered_ids = tuple(self.layouts)
        self._next_discovery = -math.inf
        self._discovery_attempts = 0
        self._discovery_evidence = None
        self._provisional_serial = 0
        self._inconclusive_since = None

    def _discover(self, frame):
        # Rotate priors: one bounded structural search per cooldown, including
        # distinct panel orientations without multiplying work by registry size.
        prior_id = self._registered_ids[self._discovery_attempts % len(self._registered_ids)]
        self._discovery_attempts += 1
        prior = self.layouts[prior_id]
        viewport_settings = prior.get("program_viewport", {})
        viewport_attempt = None
        if viewport_settings.get("enabled") is True:
            aspect = prior.get("aspect_ratio", [16, 9])
            located = _locate_program_viewport(frame, viewport_settings, float(aspect[0]) / float(aspect[1]))
            viewport_attempt = deepcopy(located)
        else:
            located = {"accepted": False}
        if located["accepted"]:
            _, native, panels, grids = _calibrated_geometry(prior, frame.shape)
            x, y, width, height = located["viewport"]
            sx, sy = width / frame.shape[1], height / frame.shape[0]

            def transformed(rect):
                left, top, w, h = rect
                return tuple(round(value) for value in (x + left * sx, y + top * sy, w * sx, h * sy))

            located["slots"] = {slot: transformed(rect) for slot, rect in native.items() if "_pick" in slot}
            located["panels"] = {team: transformed(panels.get(team, _union([
                native[f"{team}_pick{i}"] for i in range(1, 6)]))) for team in ("blue", "red")}
            located["structural_grids"] = {team: transformed(rect) for team, rect in grids.items()}
        else:
            located = locate_pick_panels(frame, prior)
        self._discovery_evidence = {"prior_layout_id": prior_id, **deepcopy(located)}
        if viewport_attempt is not None:
            self._discovery_evidence["viewport_attempt"] = viewport_attempt
        if not located["accepted"]:
            return None
        height, width = frame.shape[:2]

        def normalized(rect):
            x, y, w, h = rect
            return [x / width, y / height, w / width, h / height]

        discovered = {
            "coordinate_space": "normalized", "status": "provisional",
            "slots": {slot: normalized(rect) for slot, rect in located["slots"].items()},
            "pick_panels": {}, "chronology_usable": False,
            **({"slot_mapping": deepcopy(prior["slot_mapping"])}
               if "slot_mapping" in prior else {}),
        }
        for team, panel in located["panels"].items():
            px, py, pw, ph = panel
            gx, gy, gw, gh = located["structural_grids"].get(team, panel)
            discovered["pick_panels"][team] = {
                "bounds": normalized(panel),
                "structural_grid": [(gx - px) / pw, (gy - py) / ph, gw / pw, gh / ph],
            }
        if "viewport" in located:
            discovered["program_viewport"] = {**viewport_settings, "bounds": normalized(located["viewport"])}
        geometry = _fixed_geometry(frame, discovered)
        if geometry is None:
            self._discovery_evidence["reason"] = "discovered_geometry_failed_fixed_validation"
            return None
        self._provisional_serial += 1
        layout_id = f"provisional_{self._provisional_serial}"
        self.layouts[layout_id] = discovered
        provisional_ids = [key for key in self.layouts if key not in self._registered_ids]
        if len(provisional_ids) > 16:
            for key in provisional_ids:
                if key != self.active_layout_id:
                    del self.layouts[key]
                    break
        return layout_id, geometry

    def observe(self, frame, time_sec):
        started = perf_counter()
        result = {"accepted": False, "layout_id": self.active_layout_id, "slots": {}, "panels": {},
                  "structural_grids": {}, "transition": None, "geometry_epoch": self.geometry_epoch,
                  "profile_status": None, "stable_observations": 0, "chronology_usable": False,
                  "method": "known_profile", "discovery_attempted": False, "reason": "invalid_observation",
                  "discovery_attempts": self._discovery_attempts, "retry_after_sec": None,
                  "discovery_evidence": deepcopy(self._discovery_evidence), "review_required": True,
                  "frame_evaluated": False, "observation_time_sec": None, "validated_at_sec": None,
                  "cached_from_sec": None, "profile_evaluations": [], "distinct_frame": False}
        valid = (isinstance(frame, np.ndarray) and frame.dtype == np.uint8 and frame.ndim in (2, 3)
                 and frame.size and min(frame.shape[:2]) >= 32
                 and (frame.ndim == 2 or frame.shape[2] == 3))
        if not valid or not isinstance(time_sec, (int, float)) or not math.isfinite(time_sec) or time_sec < self._last_time:
            result["timing_ms"] = (perf_counter() - started) * 1000
            return result
        self._last_time = time_sec
        frame_hash = blake2b(np.ascontiguousarray(frame).data, digest_size=16).digest()
        if (time_sec < self._next_validation and self._last_result is not None
                and frame.shape == self._frame_shape):
            cached_from = self._last_result.get("validated_at_sec")
            cached = {**deepcopy(self._last_result), "transition": None, "method": "cached",
                      "discovery_attempted": False, "frame_evaluated": False,
                      "distinct_frame": False,
                      "observation_time_sec": time_sec, "cached_from_sec": cached_from,
                      "timing_ms": (perf_counter() - started) * 1000}
            if frame_hash != self._last_validation_hash and cached["accepted"]:
                # Keep calibration state, but never certify a distinct unsampled
                # frame (which may already be transitioning) using stale boxes.
                cached.update(accepted=False, slots={}, panels={}, structural_grids={},
                              reason=AWAITING_LAYOUT_VALIDATION, review_required=True)
            return cached
        self._frame_shape = frame.shape
        self._next_validation = time_sec + self.validation_interval_sec
        self._last_validation_hash = frame_hash
        result.update(frame_evaluated=True, observation_time_sec=time_sec, validated_at_sec=time_sec)
        matches = []
        ordered = sorted(self.layouts, key=lambda key: key != self.active_layout_id)
        for layout_id in ordered:
            layout = self.layouts[layout_id]
            if self.profile_diagnostics:
                geometry, evaluation = _fixed_geometry(frame, layout, with_diagnostics=True)
                result["profile_evaluations"].append({
                    "layout_id": layout_id, "matched": evaluation["matched"],
                    "reason": evaluation["reason"], "evidence": evaluation["evidence"],
                })
            else:
                geometry = _fixed_geometry(frame, layout)
            if geometry is not None:
                matches.append((layout_id, geometry))
                if layout_id == self.active_layout_id:
                    break
        displacement = None
        if not matches and self.active_layout_id is not None:
            displacement = _displaced_border_evidence(frame, self.layouts[self.active_layout_id])
            if self._inconclusive_since is None:
                self._inconclusive_since = time_sec
        else:
            self._inconclusive_since = None
        grace_elapsed = (self._inconclusive_since is not None
                         and time_sec - self._inconclusive_since >= self.inconclusive_grace_sec)
        result["displacement_evidence"] = displacement
        if (not matches and (self.active_layout_id is None or displacement is not None or grace_elapsed)
                and time_sec >= self._next_discovery):
            result["discovery_attempted"] = True
            discovered = self._discover(frame)
            self._next_discovery = time_sec + self.discovery_cooldown_sec
            if discovered is not None:
                matches.append(discovered)
                result["method"] = "automatic_recalibration"
        result.update(discovery_attempts=self._discovery_attempts,
                      retry_after_sec=self._next_discovery if self._next_discovery > time_sec else None,
                      discovery_evidence=deepcopy(self._discovery_evidence))
        # Old and manually calibrated registry entries may resolve to exactly
        # the same ten named slots and grids. These are aliases, not competing
        # geometries. Prefer the active alias, then confirmed calibration, while
        # retaining provisional status and every profile's validation evidence.
        unique_matches = {}
        aliases = {}
        grid_groups = {}
        for layout_id, geometry in matches:
            grid_signature = tuple(
                (kind, key, tuple(values))
                for kind in ("panels", "structural_grids")
                for key, values in sorted(geometry.get(kind, {}).items())
            )
            grid_groups.setdefault(grid_signature, []).append((layout_id, geometry))
        matches = []
        for group in grid_groups.values():
            confirmed = [match for match in group if self.layouts[match[0]].get(
                "calibration", {}
            ).get("geometry_confirmed_by_user", False)]
            if len(confirmed) == 1:
                canonical_id, canonical_geometry = confirmed[0]
                compatible = [item for item in group if item[0] != canonical_id
                              and _compatible_named_slots(canonical_geometry, item[1])]
                compatible_ids = {item[0] for item in compatible}
                aliases[canonical_id] = [item[0] for item in compatible]
                matches.extend(item for item in group if item[0] not in compatible_ids)
            else:
                matches.extend(group)
        for layout_id, geometry in sorted(matches, key=lambda match: (
            match[0] != self.active_layout_id,
            not self.layouts[match[0]].get("calibration", {}).get("geometry_confirmed_by_user", False),
        )):
            signature = tuple(
                (kind, key, tuple(values))
                for kind in ("slots", "panels", "structural_grids")
                for key, values in sorted(geometry.get(kind, {}).items())
            )
            if signature in unique_matches:
                canonical_id = unique_matches[signature][0]
                aliases.setdefault(canonical_id, []).append(layout_id)
            else:
                unique_matches[signature] = (layout_id, geometry)
        matches = list(unique_matches.values())
        if len(matches) == 1:
            layout_id, geometry = matches[0]
            if self._pending != layout_id:
                self._pending_frame_hashes.clear()
                self._stable = 0
            distinct_frame = frame_hash not in self._pending_frame_hashes
            if distinct_frame:
                self._stable = min(self.stable_frames, self._stable + 1)
                # Only hashes that supplied the pending stability evidence are
                # needed. Once accepted, further observations do not increase it.
                if len(self._pending_frame_hashes) < self.stable_frames:
                    self._pending_frame_hashes.add(frame_hash)
            self._pending = layout_id
            status = "provisional" if self.layouts[layout_id].get("status") == "provisional" else "registered"
            result.update(layout_id=layout_id, profile_status=status, stable_observations=self._stable,
                          reason="validating_profile", distinct_frame=distinct_frame,
                          equivalent_profiles=aliases.get(layout_id, []))
            if self._stable >= self.stable_frames:
                transition = None
                if self.active_layout_id != layout_id:
                    transition = "initial" if self.active_layout_id is None else "switched"
                    self.geometry_epoch += 1
                self.active_layout_id = layout_id
                result.update(geometry, accepted=True, reason=None, transition=transition,
                              geometry_epoch=self.geometry_epoch, review_required=False)
        else:
            if not matches and self.active_layout_id is not None and displacement is None:
                # Missing support rejects this observation, not earlier calibration.
                self._pending, self._stable = self.active_layout_id, self.stable_frames
                result["reason"] = "inconclusive_active_profile"
                result["profile_status"] = (
                    "provisional" if self.layouts[self.active_layout_id].get("status") == "provisional"
                    else "registered"
                )
            else:
                self._pending, self._stable = None, 0
                self._pending_frame_hashes.clear()
                result["reason"] = "ambiguous_known_profiles" if matches else "no_matching_profile"
        result["timing_ms"] = (perf_counter() - started) * 1000
        self._last_result = deepcopy(result)
        return result
