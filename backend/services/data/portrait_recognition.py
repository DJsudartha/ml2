"""Recognition engine contract independent of capture geometry and draft state.

Engines receive read-only raw BGR portraits and roster-bound reference images. Each owns
its preprocessing and temporal score aggregation; input pixels must remain
unchanged. Scores are finite similarities in [0, 1] for exactly the supplied
slots and heroes. Native content/OOD rejection remains an additional veto.

Matching a future engine's score range is insufficient to establish calibration:
its scores must be validated against the unchanged assignment acceptance gates
before that engine is activated. This module selects or loads no model.
"""

from dataclasses import dataclass, field
from typing import Protocol

import numpy as np


@dataclass(frozen=True)
class TeamPortraitEvidence:
    scores: dict[str, dict[str, float]]
    rejected_slots: dict[str, str]
    # Indices refer to each slot's input sample list; engines must omit these
    # samples from their score aggregation and report why they were rejected.
    excluded_samples: dict[str, list[dict]] = field(default_factory=dict)


class PortraitRecognitionEngine(Protocol):
    engine_id: str

    def score_team(
        self,
        samples_by_slot: dict[str, list[np.ndarray]],
        references_by_hero: dict[str, list[np.ndarray]],
    ) -> TeamPortraitEvidence:
        """Return roster-bound evidence without accepting identity or commitment."""
        ...
