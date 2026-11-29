"""Public execution seam with wholly invented files and fictional authorization."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import shutil
import os

import pytest


ROOT = Path(__file__).resolve().parents[1]
MARKER = "SYNTHETIC_MIXED_PAYLOAD_DO_NOT_RELEASE"


def write(path, value):
    path.write_bytes((json.dumps(value, sort_keys=True, indent=2) + "\n").encode())
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_cli(*args, audit=None, watched=(), env=None):
    command = [sys.executable, "-B", "-m", "backend.scripts.authorized_custodian_execution", *map(str, args)]
    if audit is not None:
        launcher = """
import os, runpy, sys, json
audit = sys.argv[1]
watched = {os.path.normcase(os.path.abspath(path)) for path in json.loads(sys.argv[2])}
def hook(event, args):
    if event == "open" and isinstance(args[0], (str, bytes, os.PathLike)):
        if os.path.normcase(os.path.abspath(args[0])) in watched:
            with open(audit, "a") as handle:
                handle.write("mapped_source_open_attempted\\n")
            raise PermissionError("synthetic_source_guard")
sys.argv = ["custodian", *sys.argv[3:]]
sys.addaudithook(hook)
runpy.run_module("backend.scripts.authorized_custodian_execution", run_name="__main__")
"""
        command = [sys.executable, "-B", "-c", launcher, str(audit), json.dumps(list(map(str, watched))), *map(str, args)]
    return subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=30, check=False)


def setup_packet(tmp_path, *, mode="partial_quarantine"):
    sources, output = tmp_path / "sources", tmp_path / "output"
    sources.mkdir()
    output.mkdir()
    source_raw = (ROOT / "tests/fixtures/exporter_isolation/mixed-source.json").read_bytes()
    (sources / "mixed.json").write_bytes(source_raw)
    source_hash = hashlib.sha256(source_raw).hexdigest()
    write(sources / "unmapped-secret.json", {"payload": MARKER})
    mapping = {"schema_version": 1, "kind": "custodian_identity_source_map", "data_origin": "real",
        "contract": {"contract_id": "fictional-contract", "authority_owner": "unknown",
            "namespaces": ["synthetic-event"], "source_kinds": ["experimental_holdout"],
            "coverage": ["fictional-partial-scope"], "acceptance": "custodian_declared"},
        "authority_revision": "r1", "previous_authority_sha256": None,
        "as_of": "2026-01-01T00:00:00+00:00", "currentness": "unknown", "coverage_gaps": ["unknown-scope"],
        "sources": [{"source_id": "synthetic-source", "kind": "experimental_holdout", "version": 1,
            "path": "mixed.json", "sha256": source_hash, "namespace": "synthetic-event", "layout_id": "synthetic-layout",
            "assertions": {"reservation": "unknown", "exposure": ["unknown"], "reason": "unknown",
                "lineage": "unknown", "aliases": [], "predecessors": [], "successors": []}}]}
    map_path = tmp_path / "map.json"
    map_hash = write(map_path, mapping)
    code_names = ["backend/scripts/authorized_custodian_execution.py"]
    package = {"schema_version": 1, "kind": "custodian_execution_package", "mode": mode,
        "source_root": str(sources), "source_map": {"path": str(map_path), "sha256": map_hash},
        "mounts": [{"source_id": "synthetic-source", "path": "mixed.json", "sha256": source_hash,
                    "target": "/sources/source-000.json"}],
        "code_revision": "a" * 40, "code_sha256": {name: hashlib.sha256(
            (ROOT / name).read_bytes().replace(b"\r\n", b"\n")).hexdigest() for name in code_names},
        "image_id": "sha256:" + "b" * 64, "output_root": str(output), "output": "quarantine-r1",
        "previous_bundle": None, "coverage_acceptance": None}
    package_path, record_path = tmp_path / "package.json", tmp_path / "authorization.json"
    package_hash = write(package_path, package)
    record = {"schema_version": 1, "kind": "custodian_execution_authorization", "record_id": "fictional-approval",
              "basis": "fictional_fixture", "package_sha256": package_hash, "source_map_sha256": map_hash,
              "mode": mode, "coverage_acceptance_sha256": None}
    record_hash = write(record_path, record)
    return package_path, record_path, record_hash, package, mapping


def observe(packet):
    return run_cli("observe-fixture", "--package", packet[0], "--authorization", packet[1],
                   "--authorization-sha256", packet[2])


def receipt_pin(bundle):
    return hashlib.sha256((bundle / "receipt.json").read_bytes()).hexdigest()


def reseal(packet):
    package_path, record_path, _, package, mapping = packet
    map_hash = write(Path(package["source_map"]["path"]), mapping)
    package["source_map"]["sha256"] = map_hash
    record = json.loads(record_path.read_bytes())
    record.update(package_sha256=write(package_path, package), source_map_sha256=map_hash,
                  mode=package["mode"], coverage_acceptance_sha256=(
                      package["coverage_acceptance"]["sha256"] if package["coverage_acceptance"] else None))
    return package_path, record_path, write(record_path, record), package, mapping


def accept_fictional_contract(packet):
    package, mapping = packet[3:]
    package["mode"] = "accepted_contract"
    mapping["contract"]["authority_owner"] = "fictional-custodian"
    acceptance_path = packet[0].parent / "fictional-coverage.json"
    acceptance_hash = write(acceptance_path, {"schema_version": 1, "kind": "custodian_coverage_acceptance",
        "record_id": "fictional-coverage-acceptance", "contract_sha256": hashlib.sha256(
            (json.dumps(mapping["contract"], sort_keys=True, indent=2) + "\n").encode()).hexdigest(),
        "coverage": "comprehensive", "accepted_at": None, "recorded_at": "2026-01-01T00:00:00+00:00",
        "provenance": "user_relayed_verbal"})
    package["coverage_acceptance"] = {"path": str(acceptance_path), "sha256": acceptance_hash}
    return reseal(packet)


def test_fictional_privileged_projection_preserves_real_origin_and_quarantines_metadata(tmp_path):
    packet = setup_packet(tmp_path)
    result = observe(packet)
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert report["simulation_only"] is True
    assert report["runtime_isolation_verified"] is False
    assert report["real_source_execution_authorized"] is False
    bundle = Path(packet[3]["output_root"]) / packet[3]["output"]
    exclusions = json.loads((bundle / "exclusions.json").read_bytes())
    assert exclusions["envelope"]["data_origin"] == "real"
    assert [row["match_id"] for row in exclusions["records"]] == ["synthetic-match"]
    assert json.loads((bundle / "candidates.json").read_bytes())["records"] == []
    assert "partial_quarantine" in report["blockers"]
    assert report["narrow_registry_available"] is False
    assert "registry.json" not in [path.name for path in bundle.iterdir()]
    assert all(MARKER not in path.read_text(encoding="utf-8") for path in bundle.iterdir())
    assert str(tmp_path / "sources") not in result.stdout + result.stderr


def test_execution_requires_separately_pinned_authorization_before_any_source_access(tmp_path):
    output = tmp_path / "output"
    output.mkdir()
    package = tmp_path / "package.json"
    write(package, {"untrusted": MARKER})
    run = run_cli("project-authorized", "--package", package,
                  "--authorization", tmp_path / "absent-approval.json",
                  "--authorization-sha256", "a" * 64)
    assert run.returncode == 1
    report = json.loads(run.stdout)
    assert report["failure_codes"] == ["authorization_unavailable_or_unbound"]
    assert report["qualification_gate_enabled"] is False
    assert report["real_source_execution_authorized"] is False
    assert MARKER not in run.stdout + run.stderr
    assert list(output.iterdir()) == []


@pytest.mark.parametrize("fault,code", [
    ("record_pin", "authorization_unavailable_or_unbound"),
    ("mounts", "source_mount_binding_mismatch"), ("image", "invalid_image_binding"),
    ("code", "code_allowlist_mismatch"), ("traversal", "invalid_path"),
    ("coverage", "coverage_acceptance_required"), ("candidate", "authority_bootstrap_only"),
])
def test_invalid_execution_bindings_deny_before_any_caller_source_open(tmp_path, fault, code):
    packet = setup_packet(tmp_path)
    if fault == "mounts":
        packet[3]["mounts"][0]["target"] = "/sources"
    elif fault == "image":
        packet[3]["image_id"] = "unbound-image-tag"
    elif fault == "code":
        packet[3]["code_sha256"] = {"backend/unapproved.py": "d" * 64}
    elif fault == "traversal":
        packet[4]["sources"][0]["path"] = "../mixed.json"
        packet[3]["mounts"][0]["path"] = "../mixed.json"
    elif fault == "coverage":
        packet[3]["mode"] = "accepted_contract"
    elif fault == "candidate":
        packet[4]["contract"]["source_kinds"] = ["experimental_candidates"]
        packet[4]["sources"][0]["kind"] = "experimental_candidates"
    packet = reseal(packet)
    record = json.loads(packet[1].read_bytes())
    record["basis"] = "external_operator"  # Fictional negative fixture, never an actual approval.
    packet = (*packet[:2], write(packet[1], record), *packet[3:])
    pin = "f" * 64 if fault == "record_pin" else packet[2]
    audit = tmp_path / "audit.log"
    result = run_cli("project-authorized", "--package", packet[0], "--authorization", packet[1],
                     "--authorization-sha256", pin, audit=audit,
                     watched=[Path(packet[3]["source_root"]) / "mixed.json"])
    assert result.returncode == 1
    assert not audit.exists()
    assert json.loads(result.stdout)["failure_codes"] == [code]
    assert MARKER not in result.stdout + result.stderr
    assert not (Path(packet[3]["output_root"]) / packet[3]["output"]).exists()


def test_accepted_contract_has_an_executable_adaptation_path_but_cannot_clear_unknowns(tmp_path):
    packet = accept_fictional_contract(setup_packet(tmp_path))
    run = observe(packet)
    assert run.returncode == 0, run.stdout + run.stderr
    report = json.loads(run.stdout)
    assert report["coverage_acceptance_binding_verified"] is True
    assert report["narrow_registry_available"] is False
    assert "identity_authority_unresolved" in report["blockers"]
    assert report["completeness_established"] is False


def test_accepted_contract_allows_legacy_adaptation_only_with_resolved_declared_metadata(tmp_path):
    packet = accept_fictional_contract(setup_packet(tmp_path))
    packet[4].update(currentness="declared_current", coverage_gaps=[])
    packet[4]["sources"][0]["assertions"].update(reservation="reserved", exposure=["none_declared"],
        reason="reserved_evaluation", lineage="none")
    packet = reseal(packet)
    run = observe(packet)
    assert run.returncode == 0, run.stdout + run.stderr
    report = json.loads(run.stdout)
    assert report["narrow_registry_available"] is True
    assert report["simulation_only"] is True
    assert report["external_authority_authenticated"] is False
    assert report["completeness_established"] is False
    assert report["qualification_gate_enabled"] is False
    bundle = Path(packet[3]["output_root"]) / packet[3]["output"]
    acceptance = json.loads((bundle / "execution.json").read_bytes())["coverage_acceptance"]
    assert acceptance["accepted_at"] is None
    assert acceptance["recorded_at"] == "2026-01-01T00:00:00+00:00"
    assert acceptance["provenance"] == "user_relayed_verbal"
    registry = tmp_path / "fictional-registry.json"
    validated = run_cli("validate-authorized", "--bundle", bundle, "--authorization-sha256", packet[2],
                        "--receipt-sha256", receipt_pin(bundle),
                        "--registry-output", registry)
    assert validated.returncode == 0, validated.stdout + validated.stderr
    assert [row["liquipedia_match_id"] for row in json.loads(registry.read_bytes())["entries"]] == ["synthetic-match"]


def test_versioned_quarantine_refresh_preserves_restrictions_and_unknown_history(tmp_path):
    packet = setup_packet(tmp_path)
    assert observe(packet).returncode == 0
    previous = Path(packet[3]["output_root"]) / packet[3]["output"]
    old_records = json.loads((previous / "exclusions.json").read_bytes())["records"]
    packet[3].update(output="quarantine-r2", previous_bundle={"path": str(previous),
        "receipt_sha256": hashlib.sha256((previous / "receipt.json").read_bytes()).hexdigest(),
        "authorization_sha256": packet[2]})
    packet[4].update(authority_revision="r2", previous_authority_sha256=hashlib.sha256(
        (previous / "exclusions.json").read_bytes()).hexdigest())
    packet[4]["sources"][0]["assertions"].update(exposure=["development"])
    packet = reseal(packet)
    run = observe(packet)
    assert run.returncode == 0, run.stdout + run.stderr
    current = Path(packet[3]["output_root"]) / packet[3]["output"]
    records = json.loads((current / "exclusions.json").read_bytes())["records"]
    assert records[0] == old_records[0]
    assert [row["assertions"]["exposure"] for row in records] == [["unknown"], ["development"]]
    assert "partial_quarantine" in json.loads(run.stdout)["blockers"]


def test_real_origin_metadata_validation_needs_external_record_pin_and_no_source_files(tmp_path):
    packet = setup_packet(tmp_path)
    assert observe(packet).returncode == 0
    shutil.rmtree(Path(packet[3]["source_root"]))
    bundle = Path(packet[3]["output_root"]) / packet[3]["output"]
    run = run_cli("validate-authorized", "--bundle", bundle, "--authorization-sha256", packet[2],
                  "--receipt-sha256", receipt_pin(bundle))
    assert run.returncode == 0, run.stdout + run.stderr
    report = json.loads(run.stdout)
    assert report["execution_record_binding_verified"] is True
    assert report["external_authority_authenticated"] is False
    assert report["runtime_isolation_verified"] is False
    assert report["referenced_payloads_opened"] is False
    assert report["narrow_registry_available"] is False
    refused_registry = tmp_path / "refused-registry.json"
    refused = run_cli("validate-authorized", "--bundle", bundle, "--authorization-sha256", packet[2],
                      "--receipt-sha256", receipt_pin(bundle),
                      "--registry-output", refused_registry)
    assert refused.returncode == 1
    assert json.loads(refused.stdout)["failure_codes"] == ["narrow_registry_unavailable"]
    assert not refused_registry.exists()
    refused = run_cli("validate-authorized", "--bundle", bundle, "--authorization-sha256", "c" * 64,
                      "--receipt-sha256", receipt_pin(bundle))
    assert refused.returncode == 1
    assert MARKER not in refused.stdout + refused.stderr


def test_genuine_input_approval_cannot_authenticate_fabricated_rehashed_projection(tmp_path):
    packet = setup_packet(tmp_path)
    result = observe(packet)
    assert result.returncode == 0
    bundle = Path(packet[3]["output_root"]) / packet[3]["output"]
    trusted_receipt = json.loads(result.stdout)["receipt_sha256"]
    exclusions = json.loads((bundle / "exclusions.json").read_bytes())
    exclusions["records"][0]["match_id"] = "fabricated-synthetic-match"
    exclusions["envelope"]["projection_sha256"]["exclusions"] = hashlib.sha256(
        (json.dumps(exclusions["records"], sort_keys=True, indent=2) + "\n").encode()).hexdigest()
    write(bundle / "exclusions.json", exclusions)
    receipt = json.loads((bundle / "receipt.json").read_bytes())
    receipt["sha256"]["exclusions.json"] = hashlib.sha256((bundle / "exclusions.json").read_bytes()).hexdigest()
    write(bundle / "receipt.json", receipt)
    rejected = run_cli("validate-authorized", "--bundle", bundle, "--authorization-sha256", packet[2],
                       "--receipt-sha256", trusted_receipt)
    assert rejected.returncode == 1
    assert json.loads(rejected.stdout)["failure_codes"] == ["source_hash_mismatch"]


def test_accepted_real_origin_fixture_reaches_existing_qualification_metadata_consumer(tmp_path):
    packet = accept_fictional_contract(setup_packet(tmp_path))
    packet[4].update(currentness="declared_current", coverage_gaps=[])
    packet[4]["sources"][0]["assertions"].update(reservation="reserved", exposure=["none_declared"],
        reason="reserved_evaluation", lineage="none")
    packet = reseal(packet)
    assert observe(packet).returncode == 0
    bundle = Path(packet[3]["output_root"]) / packet[3]["output"]
    registry = tmp_path / "fictional-released-registry.json"
    validation = run_cli("validate-authorized", "--bundle", bundle, "--authorization-sha256", packet[2],
                         "--receipt-sha256", receipt_pin(bundle), "--registry-output", registry)
    assert validation.returncode == 0, validation.stdout + validation.stderr
    metadata = {"schema_version": 1, "kind": "order_qualification_metadata_manifest", "version": "fictional-v1",
        "data_origin": "real", "exclusion_registry_sha256": hashlib.sha256(registry.read_bytes()).hexdigest(),
        "roles": {"custodian": "fictional-custodian", "policy_selector": "fictional-selector",
                  "independent_evaluator": "fictional-evaluator", "reference_reviewer": "fictional-reviewer"},
        "custodian_overlap_audits": [], "games": [{"game_id": "fictional-other-game", "match_id": "fictional-other-match",
            "layout_id": "synthetic-layout", "partition": "qualification_evaluation", "exclusion_status": "not_listed",
            "historical_holdout_lineage": "none", "reference_provenance": "independent_blind",
            "custody_record": {"record_id": "fictional-custody", "sha256": "e" * 64}, "payload_references": [],
            "exposure": {"capture": "none", "proposal_generation": "no", "developer_inspection": "no",
                "policy_selection_access": "clear", "evaluator_prefreeze_result_access": "clear",
                "blind_reviewer_answer_exposure": "clear"}}]}
    manifest = tmp_path / "fictional-metadata.json"
    write(manifest, metadata)
    report = Path(packet[3]["output_root"]) / "fictional-preflight.json"
    preflight = subprocess.run([sys.executable, "-B", "-m", "backend.scripts.replay_order_qualification", "preflight",
        "--metadata-manifest", str(manifest), "--exclusion-registry", str(registry), "--private-root", packet[3]["output_root"],
        "--output", str(report)], cwd=ROOT, capture_output=True, text=True, timeout=30, check=False)
    assert preflight.returncode == 0, preflight.stdout + preflight.stderr
    decision = json.loads(report.read_bytes())["verification"]
    assert decision["metadata_valid"] is True
    assert decision["metadata_requirements_satisfied"] is True
    assert decision["empirical_admissibility_established"] is False
    assert decision["human_independence_authenticated"] is False
    assert decision["qualification_gate_enabled"] is False
    assert decision["automatic_acceptance_performed"] is False


@pytest.mark.parametrize("document", ["package", "map"])
def test_changed_package_or_map_cannot_open_named_sources_under_old_approval(tmp_path, document):
    packet = setup_packet(tmp_path)
    path = packet[0] if document == "package" else Path(packet[3]["source_map"]["path"])
    path.write_bytes(path.read_bytes() + b" ")
    audit = tmp_path / "source-audit.log"
    run = run_cli("project-authorized", "--package", packet[0], "--authorization", packet[1],
                  "--authorization-sha256", packet[2], audit=audit,
                  watched=[Path(packet[3]["source_root"]) / "mixed.json"])
    assert run.returncode == 1
    assert json.loads(run.stdout)["failure_codes"] == ["source_hash_mismatch"]
    assert not audit.exists()


def test_host_fixture_observation_never_reads_caller_named_privileged_files(tmp_path):
    packet = setup_packet(tmp_path)
    source = Path(packet[3]["source_root"]) / "mixed.json"
    source.write_bytes(b"WHOLLY_SYNTHETIC_CALLER_FILE_MUST_NOT_BE_OPENED")
    audit = tmp_path / "source-audit.log"
    run = run_cli("observe-fixture", "--package", packet[0], "--authorization", packet[1],
                  "--authorization-sha256", packet[2], audit=audit, watched=[source])
    assert run.returncode == 0, run.stdout + run.stderr
    assert not audit.exists()
    report = json.loads(run.stdout)
    assert report["caller_source_bytes_opened"] is False
    assert report["inputs_replaced_with_committed_synthetic_fixtures"] is True
    assert report["runtime_isolation_verified"] is False


def test_external_operator_record_cannot_use_host_fixture_observation(tmp_path):
    packet = setup_packet(tmp_path)
    record = json.loads(packet[1].read_bytes())
    record["basis"] = "external_operator"
    pin = write(packet[1], record)
    audit = tmp_path / "source-audit.log"
    run = run_cli("observe-fixture", "--package", packet[0], "--authorization", packet[1],
                  "--authorization-sha256", pin, audit=audit,
                  watched=[Path(packet[3]["source_root"]) / "mixed.json"])
    assert run.returncode == 1
    assert json.loads(run.stdout)["failure_codes"] == ["fixture_observation_only"]
    assert not audit.exists()


def test_fictional_record_cannot_authorize_public_real_execution(tmp_path):
    packet = setup_packet(tmp_path)
    audit = tmp_path / "source-audit.log"
    run = run_cli("project-authorized", "--package", packet[0], "--authorization", packet[1],
                  "--authorization-sha256", packet[2], audit=audit,
                  watched=[Path(packet[3]["source_root"]) / "mixed.json"])
    assert run.returncode == 1
    assert json.loads(run.stdout)["failure_codes"] == ["fictional_record_cannot_authorize_execution"]
    assert not audit.exists()


def test_proof_without_linux_runtime_is_not_a_successful_skip(tmp_path):
    report = tmp_path / "proof.json"
    run = run_cli("prove-fixture", "--output", report, env={**os.environ, "PATH": ""})
    assert run.returncode == 1
    proof = json.loads(report.read_bytes())
    assert proof["status"] == "NOT_PROVEN"
    assert proof["failure_codes"] == ["linux_isolation_runtime_required"]
    assert proof["data_origin"] == "synthetic"
    assert proof["real_source_execution_authorized"] is False
    assert proof["qualification_gate_enabled"] is False
