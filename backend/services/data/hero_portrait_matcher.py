"""Conservative one-to-one matching for broadcast hero portraits.

The public boundary accepts a complete team score matrix. Image preparation and
temporal aggregation can evolve independently while the assignment invariants
remain testable: each final hero is used exactly once, weak portraits abstain,
and a near-tied team solution never becomes an order suggestion.
"""

from __future__ import annotations

from itertools import permutations
import math
from typing import Any

import numpy as np

from backend.services.data.portrait_recognition import (
    PortraitRecognitionEngine,
    TeamPortraitEvidence,
)
from backend.services.data.slot_content import assess_slot_content


def _load_cv2():
    try:
        import cv2
    except ImportError as exc:
        raise ImportError(
            "opencv-python-headless is required for hero portrait matching"
        ) from exc
    return cv2


def _cosine_similarity(left: np.ndarray, right: np.ndarray) -> float:
    denominator = float(np.linalg.norm(left) * np.linalg.norm(right))
    if denominator <= 0.0:
        return 0.0
    return float(np.dot(left, right) / denominator)


def preprocess_portrait(image: np.ndarray, *, mode: str = "baseline") -> np.ndarray:
    """Prepare pixels for this matcher, leaving the caller's raw crop untouched."""
    cv2 = _load_cv2()
    if image is None or image.ndim != 3 or image.shape[2] != 3 or image.size == 0:
        raise ValueError("Portrait must be a nonempty three-channel image")
    if mode == "baseline":
        return cv2.resize(image, (64, 64), interpolation=cv2.INTER_AREA)
    if mode != "aspect_preserving_v1":
        raise ValueError(f"Unknown portrait preprocessing mode: {mode}")
    height, width = image.shape[:2]
    scale = min(64 / width, 64 / height)
    resized_width, resized_height = max(1, round(width * scale)), max(1, round(height * scale))
    resized = cv2.resize(image, (resized_width, resized_height),
                         interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
    left, top = (64 - resized_width) // 2, (64 - resized_height) // 2
    return cv2.copyMakeBorder(resized, top, 64 - resized_height - top,
                             left, 64 - resized_width - left, cv2.BORDER_REPLICATE)


def _portrait_descriptor(image: np.ndarray, *, preprocessing: str = "baseline") -> np.ndarray:
    cv2 = _load_cv2()
    resized = preprocess_portrait(image, mode=preprocessing)
    lab = cv2.cvtColor(resized, cv2.COLOR_BGR2LAB)
    luminance, channel_a, channel_b = cv2.split(lab)
    normalized_luminance = cv2.createCLAHE(
        clipLimit=2.0, tileGridSize=(4, 4)
    ).apply(luminance)
    normalized = cv2.cvtColor(
        cv2.merge((normalized_luminance, channel_a, channel_b)),
        cv2.COLOR_LAB2BGR,
    )
    hsv = cv2.cvtColor(normalized, cv2.COLOR_BGR2HSV)
    histogram = cv2.calcHist(
        [hsv], [0, 1], None, [18, 8], [0, 180, 0, 256]
    ).flatten()
    histogram /= max(float(np.linalg.norm(histogram)), 1e-9)
    gray = cv2.cvtColor(normalized, cv2.COLOR_BGR2GRAY).astype("float32") / 255.0
    appearance = cv2.resize(gray, (24, 24), interpolation=cv2.INTER_AREA).flatten()
    appearance = (appearance - float(np.mean(appearance))) / max(
        float(np.std(appearance)), 1e-6
    )
    gradient_x = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gradient_y = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    edges = cv2.resize(
        cv2.magnitude(gradient_x, gradient_y),
        (16, 16),
        interpolation=cv2.INTER_AREA,
    ).flatten()
    edges /= max(float(np.linalg.norm(edges)), 1e-9)
    descriptor = np.concatenate((histogram * 2.0, appearance, edges * 4.0))
    norm = float(np.linalg.norm(descriptor))
    return descriptor / norm if norm > 0.0 else descriptor


def _descriptor_variants(image: np.ndarray, *, preprocessing: str = "baseline") -> list[np.ndarray]:
    if image is None or image.size == 0:
        return []
    height, width = image.shape[:2]
    variants = []
    for inset in (0.0, 0.03, 0.06):
        x = round(width * inset)
        y = round(height * inset)
        cropped = image[y : height - y or height, x : width - x or width]
        if cropped.size:
            variants.append(_portrait_descriptor(cropped, preprocessing=preprocessing))
    return variants


def _portrait_score(samples: list[np.ndarray], references: list[np.ndarray], *, preprocessing: str = "baseline") -> float:
    reference_descriptors = [
        descriptor
        for reference in references
        for descriptor in _descriptor_variants(reference, preprocessing=preprocessing)
    ]
    if not reference_descriptors:
        return 0.0
    observation_scores = []
    for sample in samples:
        sample_descriptors = _descriptor_variants(sample, preprocessing=preprocessing)
        if sample_descriptors:
            observation_scores.append(
                max(
                    max(
                        0.0,
                        min(
                            1.0,
                            (
                                _cosine_similarity(
                                    sample_descriptor, reference_descriptor
                                )
                                + 1.0
                            )
                            / 2.0,
                        ),
                    )
                    for sample_descriptor in sample_descriptors
                    for reference_descriptor in reference_descriptors
                )
            )
    return float(np.median(observation_scores)) if observation_scores else 0.0


class VisualReferenceEngine:
    """Current descriptor matcher with its existing temporal median scoring."""

    engine_id = "visual_reference_v1"

    def __init__(self, *, preprocessing: str = "baseline"):
        self.preprocessing = preprocessing

    def score_team(self, samples_by_slot, references_by_hero) -> TeamPortraitEvidence:
        return TeamPortraitEvidence(
            scores={
                slot: {
                    hero: _portrait_score(samples, references, preprocessing=self.preprocessing)
                    for hero, references in references_by_hero.items()
                }
                for slot, samples in samples_by_slot.items()
            },
            rejected_slots={},
        )


def match_team_portraits(
    samples_by_slot: dict[str, list[np.ndarray]],
    references_by_hero: dict[str, list[np.ndarray]],
    *,
    min_similarity: float = 0.72,
    min_slot_margin: float = -0.02,
    min_team_margin: float = 0.01,
    preprocessing: str = "baseline",
    engine: PortraitRecognitionEngine | None = None,
    verified_nonhero_references: dict[str, list[np.ndarray]] | None = None,
) -> dict[str, Any]:
    """Filter unusable raw samples, then score and apply the unique-team gate.

    Texture alone never establishes hero artwork. Native engine vetoes and
    manually verified exact nonhero matches may only remove evidence; they
    cannot establish identity, reset draft state, or confirm commitment.
    """
    def readonly_images(images):
        views = []
        for image in images:
            view = image.view()
            view.setflags(write=False)
            views.append(view)
        return views

    usable = {slot: [] for slot in samples_by_slot}
    usable_source_indices = {slot: [] for slot in samples_by_slot}
    excluded = {slot: [] for slot in samples_by_slot}
    for slot, samples in samples_by_slot.items():
        for sample_index, crop in enumerate(samples):
            content = assess_slot_content(
                crop, verified_nonhero_references=verified_nonhero_references
            )
            if content["status"] != "unusable":
                usable[slot].append(crop)
                usable_source_indices[slot].append(sample_index)
            else:
                excluded[slot].append({
                    "sample_index": sample_index, "reason": content["reason"],
                    "content_category": content.get("content_category"),
                })
    selected_engine = engine or VisualReferenceEngine(preprocessing=preprocessing)
    evidence = selected_engine.score_team(
        {slot: readonly_images(images) for slot, images in usable.items()},
        {hero: readonly_images(images) for hero, images in references_by_hero.items()},
    )
    try:
        valid = (
            isinstance(evidence, TeamPortraitEvidence)
            and set(evidence.scores) == set(samples_by_slot)
            and set(evidence.rejected_slots) <= set(samples_by_slot)
            and set(evidence.excluded_samples) <= set(samples_by_slot)
            and all(isinstance(reason, str) and reason for reason in evidence.rejected_slots.values())
            and all(
                set(values) == set(references_by_hero)
                and all(math.isfinite(value) and 0 <= value <= 1 for value in values.values())
                for values in evidence.scores.values()
            )
        )
    except (AttributeError, TypeError, ValueError):
        valid = False
    native_excluded = {slot: set() for slot in samples_by_slot}
    if valid:
        try:
            for slot, items in evidence.excluded_samples.items():
                if not isinstance(items, list):
                    valid = False
                    break
                for item in items:
                    sample_index = item.get("sample_index") if isinstance(item, dict) else None
                    reason = item.get("reason") if isinstance(item, dict) else None
                    if (
                        type(sample_index) is not int
                        or not 0 <= sample_index < len(usable[slot])
                        or sample_index in native_excluded[slot]
                        or not isinstance(reason, str)
                        or not reason.strip()
                    ):
                        valid = False
                        break
                    native_excluded[slot].add(sample_index)
                    source_index = usable_source_indices[slot][sample_index]
                    excluded[slot].append({
                        "sample_index": source_index,
                        "reason": reason,
                        "content_category": "recognition_engine_rejected",
                    })
                if not valid:
                    break
        except (AttributeError, KeyError, TypeError):
            valid = False
    if not valid:
        raise ValueError("Invalid recognition engine evidence: require finite roster-bound scores and slot vetoes")
    result = assign_unique_heroes(
        evidence.scores,
        list(references_by_hero),
        min_similarity=min_similarity,
        min_slot_margin=min_slot_margin,
        min_team_margin=min_team_margin,
    )
    usable_counts = {
        slot: len(usable[slot]) - len(native_excluded[slot])
        for slot in samples_by_slot
    }
    for slot, row in result["slots"].items():
        row["observations"] = usable_counts[slot]
        row["excluded_observations"] = excluded[slot]
        if not usable_counts[slot]:
            row["hero"] = None
            # The exhaustive assignment still resolves zero-score ties lexically.
            # That deterministic tie is not evidence and must not be displayed as
            # a recognition candidate when every sample was vetoed as unusable.
            row["assigned_candidate"] = None
            row["top_candidates"] = []
            row["reason"] = "no_usable_portrait_samples"
        elif slot in evidence.rejected_slots:
            row["hero"] = None
            row["reason"] = evidence.rejected_slots[slot]
        if not usable_counts[slot] or slot in evidence.rejected_slots:
            observation = row["individual_observation"]
            observation["accepted"] = False
            observation["hero"] = None
            observation["candidate"] = None
            observation["reason"] = row["reason"]
    individual_slots: dict[str, list[str]] = {}
    for slot, row in result["slots"].items():
        observation = row["individual_observation"]
        if observation["accepted"]:
            individual_slots.setdefault(observation["hero"], []).append(slot)
    for conflicting_slots in individual_slots.values():
        if len(conflicting_slots) > 1:
            for slot in conflicting_slots:
                observation = result["slots"][slot]["individual_observation"]
                observation.update({
                    "accepted": False, "hero": None,
                    "reason": "conflicting_slot_identity",
                    "conflicting_slots": conflicting_slots,
                })
    if any(count == 0 for count in usable_counts.values()):
        result["accepted"] = False
        result["reason"] = "no_usable_portrait_samples"
    elif evidence.rejected_slots:
        result["accepted"] = False
        result["reason"] = "recognition_engine_rejected_content"
    result["recognition_engine"] = selected_engine.engine_id
    return result


def assign_unique_heroes(
    scores_by_slot: dict[str, dict[str, float]],
    candidate_heroes: list[str],
    *,
    min_similarity: float,
    min_slot_margin: float,
    min_team_margin: float,
) -> dict[str, Any]:
    """Return the best gated bijection between team slots and final heroes."""
    slots = sorted(scores_by_slot)
    heroes = [str(hero) for hero in candidate_heroes]
    if not slots or len(slots) != len(heroes) or len(set(heroes)) != len(heroes):
        return {
            "accepted": False,
            "reason": "invalid_team_assignment_inputs",
            "team_margin": 0.0,
            "slots": {},
        }

    ranked: list[tuple[float, tuple[str, ...]]] = []
    for assigned in permutations(heroes):
        mean_score = sum(
            float(scores_by_slot[slot].get(hero, 0.0))
            for slot, hero in zip(slots, assigned)
        ) / len(slots)
        ranked.append((mean_score, assigned))
    ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
    best_score, best_assignment = ranked[0]
    runner_up_score = ranked[1][0] if len(ranked) > 1 else 0.0
    team_margin = best_score - runner_up_score

    rows: dict[str, dict[str, Any]] = {}
    assignment_accepted = team_margin >= min_team_margin
    for slot, assigned_hero in zip(slots, best_assignment):
        scored = sorted(
            (
                {
                    "hero": hero,
                    "score": round(float(scores_by_slot[slot].get(hero, 0.0)), 4),
                }
                for hero in heroes
            ),
            key=lambda item: (item["score"], item["hero"]),
            reverse=True,
        )
        assigned_score = float(scores_by_slot[slot].get(assigned_hero, 0.0))
        best_alternative = max(
            (
                float(scores_by_slot[slot].get(hero, 0.0))
                for hero in heroes
                if hero != assigned_hero
            ),
            default=0.0,
        )
        slot_margin = assigned_score - best_alternative
        slot_accepted = (
            assignment_accepted
            and assigned_score >= min_similarity
            and slot_margin >= min_slot_margin
        )
        if not assignment_accepted:
            reason = "ambiguous_team_assignment"
        elif assigned_score < min_similarity:
            reason = "low_similarity"
        elif slot_margin < min_slot_margin:
            reason = "ambiguous_slot_identity"
        else:
            reason = None
        rows[slot] = {
            "hero": assigned_hero if slot_accepted else None,
            "assigned_candidate": assigned_hero,
            "confidence": round(assigned_score, 4),
            "margin": round(slot_margin, 4),
            "team_margin": round(team_margin, 4),
            "top_candidates": scored[:2],
            "reason": reason,
        }

        # Keep a roster-bound visual observation separate from the full bijection.
        # It cannot establish side mapping, commitment, or chronology. A strict
        # top candidate is required even when the assignment slot-margin floor
        # permits a small negative margin for a globally resolved assignment.
        individual_candidate = max(
            heroes, key=lambda hero: (float(scores_by_slot[slot].get(hero, 0.0)), hero)
        )
        individual_score = float(scores_by_slot[slot].get(individual_candidate, 0.0))
        individual_alternative = max(
            (float(scores_by_slot[slot].get(hero, 0.0))
             for hero in heroes if hero != individual_candidate), default=0.0,
        )
        individual_margin = individual_score - individual_alternative
        individual_accepted = (
            individual_score >= min_similarity
            and individual_margin >= min_slot_margin
            and individual_margin > 0.0
        )
        rows[slot]["individual_observation"] = {
            "hero": individual_candidate if individual_accepted else None,
            "candidate": individual_candidate,
            "accepted": individual_accepted,
            "confidence": round(individual_score, 4),
            "margin": round(individual_margin, 4),
            "reason": (None if individual_accepted else
                       "low_similarity" if individual_score < min_similarity else
                       "ambiguous_slot_identity"),
            "candidate_scope": "supplied_team_roster",
            "physical_slot": slot,
            "side_mapping_validated": False,
            "team_assignment_validated": False,
            "commitment_validated": False,
        }

    accepted = assignment_accepted and all(row["hero"] for row in rows.values())
    if not assignment_accepted:
        reason = "ambiguous_team_assignment"
    elif not accepted:
        reason = "one_or_more_slots_below_identity_gate"
    else:
        reason = None
    return {
        "accepted": accepted,
        "reason": reason,
        "mean_similarity": round(best_score, 4),
        "team_margin": round(team_margin, 4),
        "slots": rows,
    }
