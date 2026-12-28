from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("matching_inference", [True, False])
def test_in_process_replay_restores_active_artifact_and_catalog_after_return_or_error(
        tmp_path, monkeypatch, matching_inference):
    from backend.scripts import replay_incumbent_baseline as replay_module
    from backend.services.modeling import contextual_mvp as mvp

    monkeypatch.delenv("ML2_SIMULATOR_HERO_POOL", raising=False)
    monkeypatch.delenv("ML2_DISABLED_HEROES", raising=False)
    monkeypatch.setattr(mvp, "SOURCE_SHA256", "synthetic-source")
    monkeypatch.setattr(mvp, "ALLOWED_GAMES", ("synthetic-game",))

    def write_synthetic_artifact(filename, hero):
        artifact = {
            "schema_version": 1, "version": "contextual-backend-mvp-v1",
            "source_snapshot_sha256": "synthetic-source",
            "training_game_ids": ["synthetic-game"],
            "counts": {"games": 17, "matches": 16, "examples": 119, "positive_memberships": 170},
            "simulator_heroes": [hero], "fit_status": "synthetic", "limitations": {},
            "statistics": {"global": {hero: 1}, "batch": {}, "side": {}, "ally": {}, "enemy": {}},
            "protocol": {"global_uniform_pseudocount": 1, "conditional_prior_memberships": 10,
                         "weights": {"global": .2, "batch": .35, "side": .15, "ally": .15, "enemy": .15}},
        }
        artifact.update({key: "synthetic-provenance" for key in replay_module.SOURCE_FIELDS
                         if key != "source_snapshot_sha256"})
        path = tmp_path / filename
        raw = json.dumps(artifact).encode("utf-8")
        path.write_bytes(raw)
        return path, hashlib.sha256(raw).hexdigest()

    active_path, active_hash = write_synthetic_artifact("active.json", "Syn Active")
    incumbent_path, incumbent_hash = write_synthetic_artifact("incumbent.json", "Syn Incumbent")
    monkeypatch.setattr(mvp, "ARTIFACT", active_path)
    monkeypatch.setattr(mvp, "ARTIFACT_SHA256", active_hash)
    monkeypatch.setattr(replay_module, "INCUMBENT_ARTIFACT", incumbent_path)
    monkeypatch.setattr(replay_module, "INCUMBENT_ARTIFACT_SHA256", incumbent_hash)
    inputs = tmp_path / "synthetic-inputs.json"
    raw_inputs = json.dumps({
        "source_snapshot_sha256": "synthetic-source",
        "cases": [{"request": {"strict_turn": False, "top_k": 1},
                   "ranked": ["Syn Incumbent" if matching_inference else "Syn Wrong"],
                   "scores": {"Syn Incumbent": {"score": 1.0}}}],
    }).encode("utf-8")
    inputs.write_bytes(raw_inputs)
    monkeypatch.setattr(replay_module, "INPUTS_SHA256", hashlib.sha256(raw_inputs).hexdigest())
    mvp.load_snapshot.cache_clear()
    mvp.hero_pool.cache_clear()
    try:
        assert mvp.hero_pool() == ("Syn Active",)
        if matching_inference:
            result = replay_module.replay(inputs)
            assert result["status"] == "passed"
            assert result["artifact_sha256"] == incumbent_hash
        else:
            with pytest.raises(RuntimeError, match="Pinned inference result mismatch"):
                replay_module.replay(inputs)
        assert mvp.ARTIFACT == active_path
        assert mvp.ARTIFACT_SHA256 == active_hash
        assert mvp.hero_pool() == ("Syn Active",)
        assert mvp.load_snapshot()["simulator_heroes"] == ["Syn Active"]
    finally:
        mvp.load_snapshot.cache_clear()
        mvp.hero_pool.cache_clear()


def test_public_replay_verifies_the_pinned_incumbent(tmp_path):
    output = tmp_path / "report.json"
    result = subprocess.run(
        [sys.executable, "-m", "backend.scripts.replay_incumbent_baseline", "--output", str(output)],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    report = json.loads(output.read_text(encoding="utf-8"))
    verification = report["verification"]
    assert verification["status"] == "passed"
    assert verification["reference_kind"] == "incumbent_only"
    assert verification["model_version"] == "contextual-backend-mvp-v1"
    assert verification["artifact_sha256"] == "59be2a4013f89d284daa1e637d2ce5a8874cc6e7efb320409d796421199a898e"
    assert verification["inputs_sha256"] == "81b22622e661f5ae89117b05e1134af7ecedb614e84644e3373027e8f0df2ce5"
    assert verification["source_provenance"]["source_snapshot_sha256"] == "2db7d7456e1c66794e6c9fc2ab1c27bdbdb46d1ce0df3b89409f9ec0834b9657"
    assert verification["source_bytes_checked"] is False
    assert verification["case_count"] == 7
    assert verification["results"][0]["ranked"] == ["Hirara", "Paquito", "Melissa", "Belerick", "Carmilla"]
    assert verification["results"][0]["scores"][0] == 0.11067538126361655
    assert verification["quality_evaluation"] == "not_performed"
    assert verification["activation"] == "not_attempted"
    assert report["run"]["entry_point"] == "cli_replay"
    assert report["run"]["run_id"]


def test_replay_verification_is_repeatable_while_run_metadata_is_distinct(tmp_path):
    reports = []
    for number in range(2):
        output = tmp_path / f"report-{number}.json"
        result = subprocess.run(
            [sys.executable, "-m", "backend.scripts.replay_incumbent_baseline", "--output", str(output)],
            cwd=ROOT, capture_output=True, text=True, check=False,
        )
        assert result.returncode == 0, result.stderr or result.stdout
        reports.append(json.loads(output.read_text(encoding="utf-8")))
    assert reports[0]["verification"] == reports[1]["verification"]
    assert reports[0]["verification_sha256"] == reports[1]["verification_sha256"]
    assert reports[0]["run"]["run_id"] != reports[1]["run"]["run_id"]


def test_existing_api_preserves_incumbent_identity_scores_and_canonical_turns():
    from fastapi.testclient import TestClient
    from backend.main import app

    client = TestClient(app)
    golden = json.loads((ROOT / "tests/mvp_golden.json").read_text(encoding="utf-8"))["cases"]
    for case, batch, global_index in zip(
        golden, ("B1", "R1,R2", "B2,B3", "R3", "R4", "B4,B5", "R5"), (1, 2, 4, 6, 7, 8, 10),
    ):
        response = client.post("/draft/recommend-picks", json=case["request"])
        assert response.status_code == 200
        body = response.json()
        assert body["base_model_name"] == "contextual-backend-mvp-v1"
        assert body["source_provenance"] == {
            "artifact_sha256": "5467be69b1fb20ccd7a9859b3987c56580914a15b6e1c1b6e6263adbf8a53dac",
            "source_snapshot_sha256": "2db7d7456e1c66794e6c9fc2ab1c27bdbdb46d1ce0df3b89409f9ec0834b9657",
            "counts": {"games": 17, "matches": 16, "examples": 119, "positive_memberships": 170},
        }
        for row in body["recommendations"]:
            assert row["score"] == pytest.approx(case["scores"][row["hero"]]["score"], abs=1e-14)
        assert body["batch_id"] == batch
        assert body["global_pick_index"] == global_index
        assert body["team"] == case["request"]["team"]
        assert [row["hero"] for row in body["recommendations"]] == case["ranked"]
        assert all({"hero", "rank", "score", "score_components", "reasons"} <= row.keys()
                   for row in body["recommendations"])
    wrong_turn = {**golden[0]["request"], "team": "red"}
    assert client.post("/draft/recommend-picks", json=wrong_turn).status_code == 422
    ban = client.post("/draft/recommend-bans", json={"team": "blue", "top_k": 1})
    assert ban.status_code == 200
    assert ban.json()["recommendations"][0]["hero"] == "Atlas"
    assert ban.json()["turn_index"] == 1


def isolated_runtime(tmp_path):
    root = tmp_path / "isolated"
    for relative in (
        "backend/scripts/replay_incumbent_baseline.py",
        "backend/scripts/export_backend_mvp.py",
        "backend/services/modeling/contextual_mvp.py",
        "backend/services/modeling/mvp_constants.py",
        "backend/services/modeling/ban_constants.py",
        "backend/services/modeling/pick_constants.py",
        "backend/services/modeling/mvp_artifacts/contextual-v1.json",
        "tests/mvp_golden.json",
    ):
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, target)
    return root


@pytest.mark.parametrize("corruption,expected_code", [
    ("artifact", "artifact_integrity_mismatch"),
    ("provenance", "artifact_provenance_mismatch"),
    ("inputs", "replay_input_integrity_mismatch"),
    ("inference", "inference_mismatch"),
])
def test_rejected_replay_reports_safe_failure_and_retains_api_incumbent(tmp_path, corruption, expected_code):
    from fastapi.testclient import TestClient
    from backend.main import app

    client = TestClient(app)
    request = json.loads((ROOT / "tests/mvp_golden.json").read_text(encoding="utf-8"))["cases"][0]["request"]
    before = client.post("/draft/recommend-picks", json=request).json()
    root = isolated_runtime(tmp_path)
    if corruption == "artifact":
        (root / "backend/services/modeling/mvp_artifacts/contextual-v1.json").write_bytes(b"PRIVATE_CORRUPTION_MARKER")
    elif corruption == "inputs":
        (root / "tests/mvp_golden.json").write_bytes(b"PRIVATE_CORRUPTION_MARKER")
    elif corruption == "inference":
        scorer = root / "backend/services/modeling/contextual_mvp.py"
        scorer.write_text(scorer.read_text(encoding="utf-8").replace(
            '"score": sum(', '"score": 0.001 + sum(', 1,
        ), encoding="utf-8")
    else:
        pin = root / "backend/services/modeling/mvp_constants.py"
        pin.write_text(pin.read_text(encoding="utf-8").replace(
            "2db7d7456e1c66794e6c9fc2ab1c27bdbdb46d1ce0df3b89409f9ec0834b9657", "0" * 64,
        ), encoding="utf-8")
    output = tmp_path / "rejected.json"
    result = subprocess.run(
        [sys.executable, "-m", "backend.scripts.replay_incumbent_baseline", "--output", str(output)],
        cwd=root, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 1
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["verification"]["status"] == "rejected"
    assert report["verification"]["failure"]["code"] == expected_code
    assert report["verification"]["failure"]["action"]
    assert report["verification"]["activation"] == "not_attempted"
    visible = output.read_text(encoding="utf-8") + result.stdout + result.stderr
    assert "PRIVATE_CORRUPTION_MARKER" not in visible
    assert str(root) not in visible
    assert "Traceback" not in visible
    assert client.post("/draft/recommend-picks", json=request).json() == before


def test_replay_never_overwrites_an_existing_input_or_report(tmp_path):
    root = isolated_runtime(tmp_path)
    artifact = root / "backend/services/modeling/mvp_artifacts/contextual-v1.json"
    original = artifact.read_bytes()
    result = subprocess.run(
        [sys.executable, "-m", "backend.scripts.replay_incumbent_baseline", "--output", str(artifact)],
        cwd=root, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 1
    assert artifact.read_bytes() == original
    assert json.loads(result.stdout)["failure"]["code"] == "report_output_unavailable"
    assert str(root) not in result.stdout + result.stderr


def test_replay_rejects_configuration_overrides(tmp_path, monkeypatch):
    monkeypatch.setenv("ML2_DISABLED_HEROES", "Hirara")
    output = tmp_path / "override.json"
    result = subprocess.run(
        [sys.executable, "-m", "backend.scripts.replay_incumbent_baseline", "--output", str(output)],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 1
    assert json.loads(output.read_text(encoding="utf-8"))["verification"]["failure"]["code"] == "configuration_override"


def test_replay_accepts_only_line_ending_changes_to_the_pinned_inputs(tmp_path):
    inputs = tmp_path / "lf-inputs.json"
    inputs.write_bytes((ROOT / "tests/mvp_golden.json").read_bytes().replace(b"\r\n", b"\n"))
    output = tmp_path / "normalized.json"
    result = subprocess.run(
        [sys.executable, "-m", "backend.scripts.replay_incumbent_baseline", "--inputs", str(inputs), "--output", str(output)],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    assert json.loads(output.read_text(encoding="utf-8"))["verification"]["inputs_hash_encoding"] == "utf8_lf"
