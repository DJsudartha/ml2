"""Synthetic public import/export compatibility checks for the constants extraction."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_scorer_import_does_not_load_the_export_script():
    program = (
        f"import sys; sys.path.insert(0, {str(ROOT)!r}); "
        "import backend.services.modeling.contextual_mvp; "
        "assert 'backend.scripts.export_backend_mvp' not in sys.modules"
    )
    result = subprocess.run([sys.executable, "-I", "-B", "-c", program],
                            capture_output=True, text=True, timeout=30, check=False)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("module_mode", [False, True])
def test_exporter_help_remains_available_from_an_unrelated_directory(tmp_path, module_mode):
    if module_mode:
        command = [sys.executable, "-I", "-B", "-c",
                   f"import runpy,sys; sys.path.insert(0, {str(ROOT)!r}); "
                   "sys.argv=['export_backend_mvp','--help']; "
                   "runpy.run_module('backend.scripts.export_backend_mvp', run_name='__main__')"]
    else:
        command = [sys.executable, "-I", "-B", str(ROOT / "backend/scripts/export_backend_mvp.py"), "--help"]
    result = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, timeout=30, check=False)
    assert result.returncode == 0, result.stderr
    assert all(flag in result.stdout for flag in ("--snapshot", "--hero-source", "--output"))


def test_original_module_attributes_remain_compatible():
    from backend.scripts import export_backend_mvp as exporter
    from backend.services.modeling import contextual_mvp as scorer, mvp_constants as constants

    for name in ("ALLOWED_GAMES", "BATCHES", "SOURCE_SHA256"):
        assert getattr(exporter, name) is getattr(constants, name)
        assert getattr(scorer, name) is getattr(constants, name)


def test_exporter_rejects_bad_source_and_identity_before_decoding(monkeypatch):
    from backend.scripts import export_backend_mvp as exporter

    def forbidden(*args, **kwargs):
        pytest.fail("Unauthorized bytes reached JSON decoding")

    monkeypatch.setattr(exporter.json, "loads", forbidden)
    raw = b'{"game_id":"Syn unauthorized","payload":{}}'
    with pytest.raises(ValueError, match="pinned development-only"):
        exporter.approved_payload(raw)
    monkeypatch.setattr(exporter, "SOURCE_SHA256", hashlib.sha256(raw).hexdigest())
    with pytest.raises(ValueError, match="allowlist"):
        exporter.approved_payload(raw)


def test_scorer_rejects_a_mismatched_source_pin_on_synthetic_artifact(tmp_path, monkeypatch):
    from backend.services.modeling import contextual_mvp as scorer

    artifact = {"schema_version": 1, "version": "contextual-backend-mvp-v1",
                "source_snapshot_sha256": "0" * 64}
    raw = json.dumps(artifact).encode()
    target = tmp_path / "synthetic.json"
    target.write_bytes(raw)
    monkeypatch.setattr(scorer, "ARTIFACT", target)
    monkeypatch.setattr(scorer, "ARTIFACT_SHA256", hashlib.sha256(raw).hexdigest())
    scorer.load_snapshot.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="Unapproved"):
            scorer.load_snapshot()
    finally:
        scorer.load_snapshot.cache_clear()


def test_exporter_preserves_phase_counts_and_metadata_for_synthetic_inputs(tmp_path, monkeypatch):
    from backend.scripts import export_backend_mvp as exporter

    batches = ("B1", "R1,R2", "B2,B3", "R3", "R4", "B4,B5", "R5")
    examples = []
    for batch in batches:
        features = {f"prior_{side}_bans": [f"Syn {side} {i}" for i in range(5 if batch == "R4" else 3)]
                    for side in ("blue", "red")}
        examples.append({"game_id": "Syn game", "batch_id": batch, "model_features": features})
    payload = {"dataset": {"examples": examples}, "dataset_sha256": "synthetic-dataset",
               "scoring_version": "synthetic-scoring", "training_match_ids": ["Syn match"],
               "counts": {"games": 1}, "statistics": {"synthetic": 1}, "protocol": {"synthetic": True},
               "limitations": {"synthetic": "only"}, "fit_status": "synthetic", "source_code_sha256": {}}
    monkeypatch.setattr(exporter, "approved_payload", lambda raw: payload if raw == b"synthetic" else None)
    monkeypatch.setattr(exporter, "ALLOWED_GAMES", ("Syn game",))
    snapshot = tmp_path / "snapshot"
    snapshot.write_bytes(b"synthetic")
    hero_source = tmp_path / "heroes.ts"
    hero_source.write_text("\n".join(f'name: "Syn Hero {i:03}"' for i in range(100)), encoding="utf-8")
    result = exporter.export(snapshot, hero_source)
    assert result["ban_phase_counts"] == {
        "1": {"blue": {"Syn blue 0": 1, "Syn blue 1": 1, "Syn blue 2": 1},
              "red": {"Syn red 0": 1, "Syn red 1": 1, "Syn red 2": 1}},
        "2": {"blue": {"Syn blue 3": 1, "Syn blue 4": 1}, "red": {"Syn red 3": 1, "Syn red 4": 1}}}
    assert result["source_dataset_sha256"] == "synthetic-dataset"
    assert result["source_scoring_version"] == "synthetic-scoring"
    assert result["training_game_ids"] == ["Syn game"]
    assert result["training_match_ids"] == ["Syn match"]
    assert result["counts"] == {"games": 1}
    assert result["statistics"] == {"synthetic": 1}
    assert result["protocol"] == {"synthetic": True}
    assert result["version"] == "contextual-backend-mvp-v1"
    assert result["schema_version"] == 1
    assert result["simulator_heroes"][0] == "Syn Hero 000"
    assert result["simulator_heroes"][-1] == "Syn Hero 099"
