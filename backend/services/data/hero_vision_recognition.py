"""Local Hero Vision adapter for raw BGR portraits and roster-bound references.

The development candidate uses square padding before the published PIL transform,
the published native OOD gate, and exact model-input reuse. Assignment thresholds
and draft commitment remain the caller's responsibility.
"""

from __future__ import annotations

from collections import OrderedDict
import hashlib
import json
from pathlib import Path
from time import perf_counter

import numpy as np
from PIL import Image

from backend.services.data.portrait_recognition import TeamPortraitEvidence


HERO_VISION_REVISION = "a85ba8a05ccdbdb2d35b2de0ed1dc1b1c59d8b8f"
PREPROCESS_VERSION = "hero-vision-pil-rgb-224-imagenet-v1:aspect_preserving_pad"
MODEL_FILES = {
    "hero_student.onnx": "24667f6933436aaee93263786f313bffcfd0ce559c9a72729552dadc9269087c",
    "hero_student_db.npz": "ca8662abb5a8b85b14f23c09ae69ae4b9002a29fce0d3b3e551f238cf731eef4",
    "hero_student_labels.json": "58b0c6107d5bcdd75cecea52d9a0ff0dc7652479e00e0d8be65b4c9f5572d4b5",
}
_MEAN = np.asarray([0.485, 0.456, 0.406], dtype=np.float32)
_STD = np.asarray([0.229, 0.224, 0.225], dtype=np.float32)


def preprocess_hero_vision_portrait(image: np.ndarray) -> np.ndarray:
    """Preserve source aspect ratio and pixels; return the pinned model tensor."""
    values = np.asarray(image)
    if values.ndim != 3 or values.shape[2] != 3 or not values.size or values.dtype != np.uint8:
        raise ValueError("Hero Vision requires a nonempty uint8 BGR portrait")
    rgb = Image.fromarray(values[:, :, ::-1])
    side = max(rgb.size)
    padded = Image.new("RGB", (side, side), (14, 19, 32))
    padded.paste(rgb, ((side - rgb.width) // 2, (side - rgb.height) // 2))
    resized = padded.resize((224, 224), Image.Resampling.BILINEAR)
    array = np.asarray(resized, dtype=np.float32).transpose(2, 0, 1) / 255.0
    return ((array - _MEAN[:, None, None]) / _STD[:, None, None])[None].astype(np.float32)


def hero_vision_preprocessed_preview(image: np.ndarray) -> np.ndarray:
    """Render the exact normalized model input as a separate uint8 BGR image."""
    tensor = preprocess_hero_vision_portrait(image)[0]
    rgb = (tensor * _STD[:, None, None] + _MEAN[:, None, None]).transpose(1, 2, 0)
    return np.clip(np.rint(rgb[:, :, ::-1] * 255.0), 0, 255).astype(np.uint8)


class HeroVisionEngine:
    """Score only supplied roster heroes; native rejected frames add no identity evidence."""

    engine_id = "hero_vision_expanded_v1"
    preprocessing = PREPROCESS_VERSION
    model_revision = HERO_VISION_REVISION
    artifact_signature = hashlib.sha256(json.dumps({
        "revision": HERO_VISION_REVISION,
        "files": MODEL_FILES,
        "preprocessing": PREPROCESS_VERSION,
    }, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def __init__(self, session, labels: list[str], database: np.ndarray, *, query_cache_size: int = 256):
        if (len(labels) != 136 or len(set(labels)) != 136
                or "EMPTY_OR_UNKNOWN" not in labels or not all(isinstance(x, str) and x for x in labels)):
            raise ValueError("Hero Vision requires its 136 unique native labels")
        matrix = np.asarray(database, dtype=np.float32)
        if matrix.ndim != 2 or matrix.shape[1] != 768 or not len(matrix) or not np.isfinite(matrix).all():
            raise ValueError("Hero Vision requires a finite nonempty Nx768 native database")
        if not isinstance(query_cache_size, int) or query_cache_size < 0:
            raise ValueError("Query cache size must be a nonnegative integer")
        self.session, self.labels, self.database = session, tuple(labels), matrix.copy()
        self.query_cache_size = query_cache_size
        self._queries = OrderedDict()
        self._references = {}
        self.stats = {
            "forward_calls": 0, "query_cache_hits": 0, "reference_cache_hits": 0,
            "preprocessing_ms": 0.0, "inference_ms": 0.0, "score_team_ms": 0.0,
        }

    def preprocess_preview(self, image: np.ndarray) -> np.ndarray:
        """Return a displayable BGR copy of the exact model input tensor."""
        return hero_vision_preprocessed_preview(image)

    @classmethod
    def from_local_model(cls, model_dir: Path, **kwargs):
        """Load only hash-pinned files already present locally; never download."""
        model_dir = Path(model_dir)
        for name, expected in MODEL_FILES.items():
            path = model_dir / name
            if not path.is_file():
                raise ValueError(f"Pinned Hero Vision artifact is absent or changed: {name}")
            with path.open("rb") as handle:
                actual = hashlib.file_digest(handle, "sha256").hexdigest()
            if actual != expected:
                raise ValueError(f"Pinned Hero Vision artifact is absent or changed: {name}")
        labels = json.loads((model_dir / "hero_student_labels.json").read_text(encoding="utf-8"))
        with np.load(model_dir / "hero_student_db.npz", allow_pickle=False) as archive:
            matrices = [np.asarray(archive[key]) for key in archive.files
                        if np.asarray(archive[key]).shape == (1725, 768)]
        if len(matrices) != 1:
            raise ValueError("Pinned Hero Vision database does not contain one 1725x768 matrix")
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        session = ort.InferenceSession(str(model_dir / "hero_student.onnx"),
                                       sess_options=options, providers=["CPUExecutionProvider"])
        if session.get_providers()[0] != "CPUExecutionProvider":
            raise RuntimeError("Hero Vision did not select CPUExecutionProvider")
        return cls(session, labels, matrices[0], **kwargs)

    def _forward(self, tensor):
        started = perf_counter()
        outputs = self.session.run(None, {self.session.get_inputs()[0].name: tensor})
        self.stats["inference_ms"] += (perf_counter() - started) * 1000
        by_name = {item.name.casefold(): np.asarray(output) for item, output
                   in zip(self.session.get_outputs(), outputs, strict=True)}
        embedding = next((v for k, v in by_name.items() if "embedding" in k), None)
        logits = next((v for k, v in by_name.items() if "logit" in k), None)
        if (embedding is None or logits is None or embedding.shape != (1, 768)
                or logits.shape != (1, 136) or not np.isfinite(embedding).all()
                or not np.isfinite(logits).all()):
            raise ValueError("Hero Vision returned invalid embedding/logit outputs")
        self.stats["forward_calls"] += 1
        return embedding[0].astype(np.float32, copy=True), logits[0].astype(np.float32, copy=True)

    def _predict(self, image, *, reference=False):
        started = perf_counter()
        tensor = preprocess_hero_vision_portrait(image)
        self.stats["preprocessing_ms"] += (perf_counter() - started) * 1000
        key = hashlib.sha256(tensor.tobytes()).digest()
        if reference and key in self._references:
            self.stats["reference_cache_hits"] += 1
            return self._references[key], None
        if key in self._queries:
            self.stats["query_cache_hits"] += 1
            self._queries.move_to_end(key)
            output = self._queries[key]
        else:
            output = self._forward(tensor)
            if self.query_cache_size:
                self._queries[key] = output
                if len(self._queries) > self.query_cache_size:
                    self._queries.popitem(last=False)
        if reference:
            self._references[key] = output[0]
        return output

    def _rejection_reasons(self, vector, logits):
        values = logits.astype(np.float64)
        probabilities = np.exp(values - np.max(values))
        probabilities /= probabilities.sum()
        order = np.argsort(-probabilities)
        top = int(order[0])
        if self.labels[top] == "EMPTY_OR_UNKNOWN":
            return ["empty_or_unknown_class"]
        confidence = float(probabilities[top])
        entropy = float(-np.sum(probabilities * np.log(np.clip(probabilities, 1e-8, 1.0))))
        norm = float(np.linalg.norm(vector))
        db_top1 = float(np.max(self.database @ (vector / norm))) if norm > 0 else 0.0
        reasons = [reason for value, threshold, reason in (
            (confidence, 0.52, "low_confidence"),
            (confidence - float(probabilities[int(order[1])]), 0.30, "low_margin"),
            (float(logits[top]) / 18.0, 0.27, "low_proto_cos"),
            (db_top1, 0.885, "low_db_sim"),
        ) if value < threshold]
        if entropy > 2.75:
            reasons.append("high_entropy")
        return reasons

    def score_team(self, samples_by_slot, references_by_hero) -> TeamPortraitEvidence:
        started = perf_counter()
        references = {hero: [self._predict(image, reference=True)[0] for image in images]
                      for hero, images in references_by_hero.items()}
        scores, rejected, excluded = {}, {}, {}
        for slot, samples in samples_by_slot.items():
            values = {hero: [] for hero in references}
            rejections = []
            excluded[slot] = []
            for sample_index, image in enumerate(samples):
                vector, logits = self._predict(image)
                reasons = self._rejection_reasons(vector, logits)
                if reasons:
                    rejections.extend(reasons)
                    excluded[slot].append({
                        "sample_index": sample_index,
                        "reason": "hero_vision_" + "+".join(reasons),
                    })
                    continue
                norm = float(np.linalg.norm(vector))
                for hero, vectors in references.items():
                    similarities = [float(np.dot(vector / norm, ref / np.linalg.norm(ref)))
                                    for ref in vectors if np.linalg.norm(ref) > 0]
                    values[hero].append(float(np.clip(max(similarities, default=0.0), 0, 1)))
            scores[slot] = {hero: float(np.median(v)) if v else 0.0 for hero, v in values.items()}
            if not any(values.values()):
                rejected[slot] = "hero_vision_" + ("+".join(sorted(set(rejections))) or "no_portrait_samples")
        self.stats["score_team_ms"] += (perf_counter() - started) * 1000
        return TeamPortraitEvidence(scores, rejected, excluded)
