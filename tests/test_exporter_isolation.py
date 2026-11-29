"""Synthetic public proof seam; host observations never establish isolation."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures/exporter_isolation"


def run_cli(*args, env=None):
    return subprocess.run(
        [sys.executable, "-B", "-m", "backend.scripts.prove_exporter_isolation", *map(str, args)],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=20, check=False,
    )


def export_observation(tmp_path):
    inputs, output = tmp_path / "inputs", tmp_path / "output"
    inputs.mkdir()
    output.mkdir()
    for name in ("map.json", "mixed-source.json"):
        (inputs / name).write_bytes((FIXTURES / name).read_bytes().replace(b"\r\n", b"\n"))
    run = run_cli("observe", "--stage", "export", "--inputs", inputs,
                  "--output-root", output, "--canary", tmp_path / "absent.json")
    return run, output


def test_missing_runtime_never_claims_exporter_isolation(tmp_path):
    output = tmp_path / "proof.json"
    run = run_cli("prove", "--output", output, env={**os.environ, "PATH": ""})
    assert run.returncode == 1
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["status"] == "NOT_PROVEN"
    assert report["failure_codes"] == ["isolation_runtime_unavailable"]
    assert report["real_source_execution_authorized"] is False
    assert report["qualification_gate_enabled"] is False
    assert report["draft_quality_gate_enabled"] is False


def test_export_observer_releases_only_bounded_metadata_then_source_free_validation_works(tmp_path):
    run, output = export_observation(tmp_path)
    assert run.returncode == 0, run.stdout + run.stderr
    observed = json.loads(run.stdout)
    assert observed["command_succeeded"] is True
    assert observed["canary_readable"] is False
    assert "status" not in observed
    assert "SYNTHETIC_MIXED_PAYLOAD_DO_NOT_RELEASE" not in run.stdout + run.stderr
    assert set(observed["released_bundle"]) == {"exclusions.json", "candidates.json", "receipt.json"}
    for name, raw in observed["released_bundle"].items():
        assert hashlib.sha256(raw.encode()).hexdigest() == observed["artifact_sha256"][name]
    shutil.rmtree(tmp_path / "inputs")
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    run = run_cli("observe", "--stage", "validate", "--inputs", output,
                  "--output-root", consumer, "--canary", tmp_path / "inputs/mixed-source.json")
    assert run.returncode == 0, run.stdout + run.stderr
    validation = json.loads(run.stdout)
    assert validation["command_succeeded"] is True
    assert validation["canary_readable"] is False
    assert validation["referenced_payloads_opened"] is False
    assert validation["qualification_gate_enabled"] is False
    assert validation["draft_quality_gate_enabled"] is False


def test_exporter_unsafe_control_detects_actual_read_before_running_export(tmp_path):
    output = tmp_path / "output"
    output.mkdir()
    run = run_cli("observe", "--stage", "export", "--inputs", FIXTURES,
                  "--output-root", output, "--canary", FIXTURES / "canary.json")
    assert run.returncode == 1
    observed = json.loads(run.stdout)
    assert observed["canary_readable"] is True
    assert observed["command_succeeded"] is False
    assert observed["failure_codes"] == ["forbidden_canary_readable"]
    assert observed["canary_sha256"] == hashlib.sha256((FIXTURES / "canary.json").read_bytes()).hexdigest()
    assert not (output / "bundle").exists()


def test_validator_unsafe_control_detects_mixed_source_before_validating(tmp_path):
    exported, inputs = export_observation(tmp_path)
    assert exported.returncode == 0
    output = tmp_path / "consumer"
    output.mkdir()
    run = run_cli("observe", "--stage", "validate", "--inputs", inputs,
                  "--output-root", output, "--canary", FIXTURES / "mixed-source.json")
    assert run.returncode == 1
    observed = json.loads(run.stdout)
    assert observed["canary_readable"] is True
    assert observed["command_succeeded"] is False
    assert observed["failure_codes"] == ["forbidden_canary_readable"]
    assert observed["canary_sha256"] == hashlib.sha256((FIXTURES / "mixed-source.json").read_bytes()).hexdigest()
    assert not (output / "validation.json").exists()


def test_proof_preserves_prior_report(tmp_path):
    report = tmp_path / "proof.json"
    report.write_text("existing", encoding="utf-8")
    run = run_cli("prove", "--output", report)
    assert run.returncode == 1
    assert report.read_text(encoding="utf-8") == "existing"
    assert json.loads(run.stdout)["failure_codes"] == ["report_output_unavailable"]
