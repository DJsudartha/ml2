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


def quarantine_transition(tmp_path, *, positive_history=False, old_assertions=None):
    packet = setup_packet(tmp_path)
    if positive_history:
        packet[4]["sources"][0]["assertions"].update(reservation="protected", exposure=["development", "unknown"],
                                                    reason="reserved_evaluation")
        packet = reseal(packet)
    if old_assertions:
        packet[4]["sources"][0]["assertions"].update(old_assertions)
        packet = reseal(packet)
    assert observe(packet).returncode == 0
    previous = Path(packet[3]["output_root"]) / packet[3]["output"]
    original = {path.name: path.read_bytes() for path in previous.iterdir()}
    old = json.loads(original["exclusions.json"])
    previous_authority = hashlib.sha256(original["exclusions.json"]).hexdigest()
    packet[3].update(output="accepted-r2", previous_bundle={"path": str(previous),
        "receipt_sha256": receipt_pin(previous), "authorization_sha256": packet[2]})
    packet[4].update(authority_revision="r2", previous_authority_sha256=previous_authority,
                     currentness="declared_current", coverage_gaps=[])
    packet[4]["sources"][0]["assertions"].update(reservation="protected", exposure=["development"],
                                                    reason="reserved_evaluation", lineage="none")
    packet = accept_fictional_contract(packet)
    acceptance_path = Path(packet[3]["coverage_acceptance"]["path"])
    acceptance = json.loads(acceptance_path.read_bytes())
    acceptance["revisions"] = [{"previous_authority_sha256": previous_authority,
        "previous_contract_sha256": hashlib.sha256((json.dumps(old["envelope"]["contract"], sort_keys=True,
            indent=2) + "\n").encode()).hexdigest(), "authority_revision": "r2",
        "resolutions": [{"record_sha256": hashlib.sha256((json.dumps(old["records"][0], sort_keys=True,
            indent=2) + "\n").encode()).hexdigest()}]}]
    packet[3]["coverage_acceptance"]["sha256"] = write(acceptance_path, acceptance)
    return reseal(packet), previous, original


def test_quarantine_unknowns_can_be_explicitly_resolved_without_discarding_history(tmp_path):
    packet, previous, original = quarantine_transition(tmp_path, positive_history=True)
    result = observe(packet)
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert report["narrow_registry_available"] is True
    assert report["resolved_historical_records"] == 1
    assert report["effective_records"] == 1
    assert report["qualification_gate_enabled"] is False
    assert report["external_authority_authenticated"] is False
    assert report["completeness_established"] is False
    current = Path(packet[3]["output_root"]) / packet[3]["output"]
    records = json.loads((current / "exclusions.json").read_bytes())["records"]
    assert records[0] == json.loads(original["exclusions.json"])["records"][0]
    assert records[0]["assertions"]["exposure"] == ["development", "unknown"]
    assert records[1]["assertions"]["exposure"] == ["development"]
    assert records[1]["assertions"]["reservation"] == "protected"
    assert all((previous / name).read_bytes() == raw for name, raw in original.items())
    registry = tmp_path / "transition-registry.json"
    validated = run_cli("validate-authorized", "--bundle", current, "--authorization-sha256", packet[2],
                       "--receipt-sha256", json.loads(result.stdout)["receipt_sha256"], "--registry-output", registry)
    assert validated.returncode == 0, validated.stdout + validated.stderr
    rows = json.loads(registry.read_bytes())["entries"]
    assert rows[0]["reason"] == "reserved_evaluation"
    assert rows[0]["source"] == "custodian:synthetic-source:r2"
    decision = qualification_preflight(tmp_path, registry, packet[3]["output_root"], protected=True)
    assert decision["metadata_valid"] is True
    assert decision["metadata_blockers"] == ["evaluation_contains_excluded_match"]
    assert decision["empirical_admissibility_established"] is False
    assert decision["qualification_gate_enabled"] is False


@pytest.mark.parametrize("reason,restricted", [
    ("retired_holdout", True), ("reserved_evaluation", True), ("development", False),
])
def test_resolving_candidate_unknowns_cannot_clear_its_positive_reason(tmp_path, reason, restricted):
    packet = setup_packet(tmp_path)
    mapping, package = packet[4], packet[3]
    mapping.update(currentness="declared_current", coverage_gaps=[])
    mapping["contract"]["source_kinds"].append("experimental_candidates")
    mapping["sources"][0]["assertions"].update(reservation="reserved", exposure=["none_declared"],
                                              reason="development", lineage="none")
    candidate_payload = json.loads((ROOT / "tests/fixtures/exporter_isolation/mixed-source.json").read_bytes())
    candidate_payload["kind"] = "original_candidates_for_review"
    candidate_payload["games"][0].update(game_id="synthetic-candidate-game", match_id="synthetic-candidate-match")
    candidate_hash = write(Path(package["source_root"]) / "candidate.json", candidate_payload)
    mapping["sources"].append({"source_id": "synthetic-candidate-source", "kind": "experimental_candidates", "version": 1,
        "path": "candidate.json", "sha256": candidate_hash, "namespace": "synthetic-event", "layout_id": "synthetic-layout",
        "assertions": {"reservation": "unknown", "reason": reason, "exposure": ["none_declared"], "lineage": "unknown",
            "aliases": [], "predecessors": [], "successors": []}})
    package["mounts"].append({"source_id": "synthetic-candidate-source", "path": "candidate.json",
                              "sha256": candidate_hash, "target": "/sources/source-001.json"})
    packet = accept_fictional_contract(packet)
    assert observe(packet).returncode == 0
    previous = Path(package["output_root"]) / package["output"]
    old_candidate_bytes = (previous / "candidates.json").read_bytes()
    old_record = json.loads(old_candidate_bytes)["records"][0]
    previous_authority = hashlib.sha256((previous / "exclusions.json").read_bytes()).hexdigest()
    package.update(output="resolved-candidates-r2", previous_bundle={"path": str(previous),
        "receipt_sha256": receipt_pin(previous), "authorization_sha256": packet[2]})
    mapping.update(authority_revision="r2", previous_authority_sha256=previous_authority)
    mapping["sources"][1]["assertions"].update(reservation="unreserved", lineage="none")
    acceptance_path = Path(package["coverage_acceptance"]["path"])
    acceptance = json.loads(acceptance_path.read_bytes())
    acceptance["revisions"] = [{"previous_authority_sha256": previous_authority,
        "previous_contract_sha256": hashlib.sha256((json.dumps(mapping["contract"], sort_keys=True, indent=2) + "\n").encode()).hexdigest(),
        "authority_revision": "r2", "resolutions": [{"record_sha256": hashlib.sha256(
            (json.dumps(old_record, sort_keys=True, indent=2) + "\n").encode()).hexdigest()}]}]
    package["coverage_acceptance"]["sha256"] = write(acceptance_path, acceptance)
    packet = reseal(packet)
    result = observe(packet)
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert report["resolved_historical_records"] == 1
    assert len(report["candidate_dispositions"]) == 1
    assert report["candidate_dispositions"][0]["blocked"] is restricted
    assert ("historical_reservation" in report["candidate_dispositions"][0]["reasons"]) is restricted
    assert report["narrow_registry_available"] is not restricted
    assert report["qualification_gate_enabled"] is False
    assert report["draft_quality_gate_enabled"] is False
    current = Path(package["output_root"]) / package["output"]
    assert json.loads((current / "candidates.json").read_bytes())["records"][0] == old_record
    assert (previous / "candidates.json").read_bytes() == old_candidate_bytes
    released = run_cli("validate-authorized", "--bundle", current, "--authorization-sha256", packet[2],
                       "--receipt-sha256", report["receipt_sha256"])
    assert released.returncode == 0, released.stdout + released.stderr
    validated = json.loads(released.stdout)
    assert validated["candidate_dispositions"][0]["blocked"] is restricted
    assert validated["narrow_registry_available"] is not restricted


@pytest.mark.parametrize("fault,expected", [
    ("missing_acceptance", "coverage_acceptance_required"),
    ("acceptance_contract", "coverage_acceptance_mismatch"),
    ("wrong_predecessor", "authority_revision_predecessor_mismatch"),
    ("wrong_predecessor_receipt", "source_hash_mismatch"),
    ("wrong_old_contract", "authority_revision_predecessor_mismatch"),
    ("missing_revision", "contract_changed_requires_acceptance"),
    ("missing_record", "resolution_record_not_in_predecessor"),
    ("duplicate_resolution", "ambiguous_authority_resolution"),
    ("unknown_replacement", "unresolved_authority_resolution"),
    ("missing_replacement", "ambiguous_resolution_replacement"),
    ("weaker_reservation", "resolution_weakens_known_restrictions"),
    ("cleared_exposure", "resolution_weakens_known_restrictions"),
    ("weaker_reason", "resolution_weakens_known_restrictions"),
])
def test_authority_revision_rejects_unbound_ambiguous_unresolved_or_weakening_changes(tmp_path, fault, expected):
    packet, _, _ = quarantine_transition(tmp_path, positive_history=True)
    path = Path(packet[3]["coverage_acceptance"]["path"])
    acceptance = json.loads(path.read_bytes())
    revision = acceptance["revisions"][0]
    if fault == "missing_acceptance":
        packet[3]["coverage_acceptance"] = None
    elif fault == "acceptance_contract":
        acceptance["contract_sha256"] = "c" * 64
    elif fault == "wrong_predecessor":
        revision["previous_authority_sha256"] = "c" * 64
    elif fault == "wrong_predecessor_receipt":
        packet[3]["previous_bundle"]["receipt_sha256"] = "c" * 64
    elif fault == "wrong_old_contract":
        revision["previous_contract_sha256"] = "c" * 64
    elif fault == "missing_revision":
        acceptance.pop("revisions")
    elif fault == "missing_record":
        revision["resolutions"][0]["record_sha256"] = "c" * 64
    elif fault == "duplicate_resolution":
        revision["resolutions"].append(dict(revision["resolutions"][0]))
    elif fault == "unknown_replacement":
        packet[4]["sources"][0]["assertions"]["exposure"] = ["development", "unknown"]
    elif fault == "missing_replacement":
        packet[4]["sources"][0]["source_id"] = "synthetic-different-source"
        packet[3]["mounts"][0]["source_id"] = "synthetic-different-source"
    elif fault == "weaker_reservation":
        packet[4]["sources"][0]["assertions"]["reservation"] = "reserved"
    elif fault == "cleared_exposure":
        packet[4]["sources"][0]["assertions"]["exposure"] = ["none_declared"]
    elif fault == "weaker_reason":
        packet[4]["sources"][0]["assertions"]["reason"] = "development"
    if packet[3]["coverage_acceptance"] is not None:
        packet[3]["coverage_acceptance"]["sha256"] = write(path, acceptance)
    packet = reseal(packet)
    result = observe(packet)
    assert result.returncode == 1
    assert json.loads(result.stdout)["failure_codes"] == [expected]
    assert not (Path(packet[3]["output_root"]) / packet[3]["output"]).exists()


@pytest.mark.parametrize("field,value", [
    ("aliases", [{"namespace": "synthetic-event", "match_id": "synthetic-alias"}]),
    ("predecessors", [{"namespace": "synthetic-event", "match_id": "synthetic-before"}]),
    ("successors", [{"namespace": "synthetic-event", "match_id": "synthetic-after"}]),
    ("lineage", "retired"),
    ("reason", "retired_holdout"),
])
def test_unknown_resolution_cannot_erase_known_relationships_or_retirement(tmp_path, field, value):
    packet, _, _ = quarantine_transition(tmp_path, positive_history=True, old_assertions={field: value})
    if field in ("aliases", "predecessors", "successors"):
        packet[4]["sources"][0]["assertions"][field] = []
        packet = reseal(packet)
    result = observe(packet)
    assert result.returncode == 1
    assert json.loads(result.stdout)["failure_codes"] == ["resolution_weakens_known_restrictions"]


def test_resolutions_survive_automatic_refresh_and_cannot_be_dropped(tmp_path):
    packet, _, _ = quarantine_transition(tmp_path, positive_history=True)
    assert observe(packet).returncode == 0
    previous = Path(packet[3]["output_root"]) / packet[3]["output"]
    packet[3].update(output="accepted-r3", previous_bundle={"path": str(previous),
        "receipt_sha256": receipt_pin(previous), "authorization_sha256": packet[2]})
    packet[4].update(authority_revision="r3", previous_authority_sha256=hashlib.sha256(
        (previous / "exclusions.json").read_bytes()).hexdigest())
    packet = reseal(packet)
    result = observe(packet)
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert report["historical_records"] == 3
    assert report["resolved_historical_records"] == 1
    assert report["narrow_registry_available"] is True
    packet[3]["output"] = "refused-r3"
    acceptance_path = Path(packet[3]["coverage_acceptance"]["path"])
    acceptance = json.loads(acceptance_path.read_bytes())
    acceptance.pop("revisions")
    packet[3]["coverage_acceptance"]["sha256"] = write(acceptance_path, acceptance)
    refused = observe(reseal(packet))
    assert refused.returncode == 1
    assert json.loads(refused.stdout)["failure_codes"] == ["resolution_history_removed"]


@pytest.mark.parametrize("mutation,expected", [
    ("erase_history", "invalid_historical_resolution"),
    ("move_replacement", "ambiguous_resolution_replacement"),
])
def test_receipt_pinned_validation_still_rejects_erased_or_reclassified_resolution_history(tmp_path, mutation, expected):
    packet, _, _ = quarantine_transition(tmp_path, positive_history=True)
    assert observe(packet).returncode == 0
    bundle = Path(packet[3]["output_root"]) / packet[3]["output"]
    exclusions = json.loads((bundle / "exclusions.json").read_bytes())
    candidates = json.loads((bundle / "candidates.json").read_bytes())
    if mutation == "erase_history":
        exclusions["records"].pop(0)
    else:
        candidates["records"].append(exclusions["records"].pop())
    projection = {name: hashlib.sha256((json.dumps(value["records"], sort_keys=True, indent=2) + "\n").encode()).hexdigest()
                  for name, value in (("exclusions", exclusions), ("candidates", candidates))}
    for document in (exclusions, candidates):
        document["envelope"]["projection_sha256"] = projection
    receipt = json.loads((bundle / "receipt.json").read_bytes())
    receipt["sha256"]["exclusions.json"] = write(bundle / "exclusions.json", exclusions)
    receipt["sha256"]["candidates.json"] = write(bundle / "candidates.json", candidates)
    new_pin = write(bundle / "receipt.json", receipt)
    rejected = run_cli("validate-authorized", "--bundle", bundle, "--authorization-sha256", packet[2],
                       "--receipt-sha256", new_pin)
    assert rejected.returncode == 1
    assert json.loads(rejected.stdout)["failure_codes"] == [expected]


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


def test_version_two_consistency_fixture_stays_quarantined_without_opening_caller_source(tmp_path):
    packet = setup_packet(tmp_path)
    package, mapping = packet[3:]
    payload = json.loads((ROOT / "tests/fixtures/exporter_isolation/mixed-source.json").read_bytes())
    payload["version"] = 2
    payload["games"][0].update(liquipedia_match_id="synthetic-match", layout_id="synthetic-layout")
    binding = hashlib.sha256((json.dumps(payload, sort_keys=True, indent=2) + "\n").encode()).hexdigest()
    mapping["contract"]["source_kinds"] = ["consistency_selection"]
    mapping["sources"][0].update(kind="consistency_selection", sha256=binding)
    package["mounts"][0]["sha256"] = binding
    packet = reseal(packet)
    source = Path(package["source_root"]) / "mixed.json"
    source.write_bytes(b"WHOLLY_SYNTHETIC_CALLER_FILE_MUST_NOT_BE_OPENED")
    audit = tmp_path / "source-audit.log"
    result = run_cli("observe-fixture", "--package", packet[0], "--authorization", packet[1],
                     "--authorization-sha256", packet[2], audit=audit, watched=[source])
    assert result.returncode == 0, result.stdout + result.stderr
    assert not audit.exists()
    report = json.loads(result.stdout)
    assert report["caller_source_bytes_opened"] is False
    assert report["simulation_only"] is True
    assert report["runtime_isolation_verified"] is False
    assert report["real_source_execution_authorized"] is False
    assert report["narrow_registry_available"] is False
    assert "partial_quarantine" in report["blockers"]
    bundle = Path(package["output_root"]) / package["output"]
    exclusions = json.loads((bundle / "exclusions.json").read_bytes())
    assert [(row["namespace"], row["game_id"], row["match_id"], row["layout_id"])
            for row in exclusions["records"]] == [
        ("synthetic-event", "synthetic-game", "synthetic-match", "synthetic-layout")]
    assert exclusions["envelope"]["qualification_gate_enabled"] is False
    assert exclusions["envelope"]["draft_quality_gate_enabled"] is False
    assert exclusions["envelope"]["custodian_identity_authenticated"] is False
    assert json.loads((bundle / "candidates.json").read_bytes())["records"] == []
    assert not (bundle / "registry.json").exists()
    assert MARKER not in result.stdout + result.stderr + "".join(path.read_text() for path in bundle.iterdir())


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
    decision = qualification_preflight(tmp_path, registry, packet[3]["output_root"])
    assert decision["metadata_valid"] is True
    assert decision["metadata_requirements_satisfied"] is True
    assert decision["empirical_admissibility_established"] is False
    assert decision["human_independence_authenticated"] is False
    assert decision["qualification_gate_enabled"] is False
    assert decision["automatic_acceptance_performed"] is False


def qualification_preflight(tmp_path, registry, output_root, *, protected=False):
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
    if protected:
        metadata["games"][0].update(match_id="synthetic-match", exclusion_status="excluded")
    manifest = tmp_path / "fictional-metadata.json"
    write(manifest, metadata)
    report = Path(output_root) / "fictional-preflight.json"
    preflight = subprocess.run([sys.executable, "-B", "-m", "backend.scripts.replay_order_qualification", "preflight",
        "--metadata-manifest", str(manifest), "--exclusion-registry", str(registry), "--private-root", output_root,
        "--output", str(report)], cwd=ROOT, capture_output=True, text=True, timeout=30, check=False)
    assert preflight.returncode == 0, preflight.stdout + preflight.stderr
    return json.loads(report.read_bytes())["verification"]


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


def projection_failure_cli(tmp_path, observation, *, fault=None):
    """Exercise the public supervisor CLI with only synthetic Git/Docker responses."""
    from backend.scripts.prove_exporter_isolation import SOURCE_NAMES

    packet = setup_packet(tmp_path)
    packet[3]["code_sha256"] = {name: hashlib.sha256(
        (ROOT / name).read_bytes().replace(b"\r\n", b"\n")).hexdigest() for name in SOURCE_NAMES}
    packet = reseal(packet)
    record = json.loads(packet[1].read_bytes())
    record["basis"] = "external_operator"  # Entirely invented negative test record.
    pin = write(packet[1], record)
    launcher = """
import json, runpy, subprocess, sys
from pathlib import Path
from unittest.mock import patch
from backend.scripts.prove_selector_isolation import LIMITS, TMPFS
observation, fault, arguments = json.loads(sys.argv[1]), sys.argv[2], sys.argv[3:]
created = None
def process(command, **kwargs):
    global created
    if command[:2] == ["git", "show"]:
        raw = Path(command[2].split(":", 1)[1]).read_bytes().replace(b"\\r\\n", b"\\n")
        return subprocess.CompletedProcess(command, 0, raw, b"")
    assert command[0] == "synthetic-docker", command
    if fault == "runtime_setup" and command[1] == "version":
        raise OSError("C:/SYNTHETIC_PRIVATE_PATH SYNTHETIC_MIXED_PAYLOAD_DO_NOT_RELEASE")
    if command[1] == "version":
        value = {"Server": {"Os": "linux"}}
    elif command[1:3] == ["image", "inspect"]:
        value = [{"Id": command[3], "RepoDigests": ["synthetic@sha256:" + "b" * 64]}]
    elif command[1] == "create":
        created = command
        value = None
    elif command[1] == "inspect" and "--format" in command:
        value = {"Running": False, "OOMKilled": False, "Error": "", "ExitCode": 1}
    elif command[1] == "inspect":
        image_index = created.index("sha256:" + "b" * 64)
        mounts = []
        for index, part in enumerate(created):
            if part == "--mount":
                fields = dict(item.split("=", 1) for item in created[index + 1].split(",") if "=" in item)
                mounts.append({"Type": "bind", "RW": False, "Source": fields["source"],
                               "Destination": fields["target"]})
        value = [{"HostConfig": {**LIMITS, "Tmpfs": TMPFS, "Binds": None, "Ulimits": [
            {"Name": "fsize", "Soft": 1048576, "Hard": 1048576},
            {"Name": "nofile", "Soft": 64, "Hard": 64}]},
            "Config": {"User": "65534:65534", "Image": created[image_index], "WorkingDir": "/code",
                       "Cmd": created[image_index + 1:], "Entrypoint": ["python"], "Env": []},
            "Mounts": mounts}]
    elif command[1:3] == ["start", "--attach"]:
        if fault == "projection_start":
            raise OSError("C:/SYNTHETIC_PRIVATE_PATH SYNTHETIC_MIXED_PAYLOAD_DO_NOT_RELEASE")
        return subprocess.CompletedProcess(command, 1, json.dumps(observation),
                                           "SYNTHETIC_STDERR_DO_NOT_RELEASE")
    elif command[1] == "rm":
        if fault == "projection_cleanup":
            raise OSError("C:/SYNTHETIC_PRIVATE_PATH SYNTHETIC_MIXED_PAYLOAD_DO_NOT_RELEASE")
        value = None
    else:
        raise AssertionError(command)
    return subprocess.CompletedProcess(command, 0, json.dumps(value), "")
sys.argv = ["custodian", *arguments]
with patch("subprocess.run", process), patch("shutil.which", return_value="synthetic-docker"), patch.object(sys, "platform", "linux"):
    runpy.run_module("backend.scripts.authorized_custodian_execution", run_name="__main__")
"""
    result = subprocess.run([sys.executable, "-B", "-c", launcher, json.dumps(observation), str(fault),
        "project-authorized", "--package", str(packet[0]), "--authorization", str(packet[1]),
        "--authorization-sha256", pin], cwd=ROOT, capture_output=True, text=True, timeout=30, check=False)
    return result, Path(packet[3]["output_root"]) / packet[3]["output"]


def test_supervisor_runtime_setup_failure_reports_a_fixed_phase_without_private_details(tmp_path):
    result, bundle = projection_failure_cli(tmp_path, {}, fault="runtime_setup")
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert report["failure_codes"] == ["execution_input_or_output_invalid"]
    assert report["failure_phase"] == "supervisor_runtime_setup"
    assert report["qualification_gate_enabled"] is False
    assert report["draft_quality_gate_enabled"] is False
    assert "source_read_state" not in report
    assert not bundle.exists()
    assert all(value not in result.stdout + result.stderr for value in (
        MARKER, "SYNTHETIC_PRIVATE_PATH", "Traceback"))


@pytest.mark.parametrize("fault", ["projection_start", "projection_cleanup"])
def test_supervisor_projection_runtime_failure_does_not_claim_source_read_state(tmp_path, fault):
    result, bundle = projection_failure_cli(tmp_path, {"failure_codes": ["source_shape_mismatch"]}, fault=fault)
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert report["failure_codes"] == ["execution_input_or_output_invalid"]
    assert report["failure_phase"] == "supervisor_projection"
    assert report["qualification_gate_enabled"] is False
    assert report["draft_quality_gate_enabled"] is False
    assert "source_read_state" not in report
    assert "worker_failure_code" not in report
    assert not bundle.exists()
    assert all(value not in result.stdout + result.stderr for value in (
        MARKER, "SYNTHETIC_PRIVATE_PATH", "SYNTHETIC_STDERR_DO_NOT_RELEASE", "Traceback"))


def test_projection_rejection_preserves_only_fixed_worker_diagnostics(tmp_path):
    result, bundle = projection_failure_cli(tmp_path, {
        "failure_codes": ["source_shape_mismatch"], "failure_phase": MARKER,
        "path": "C:/SYNTHETIC_PRIVATE_PATH", "payload": MARKER, "exception": MARKER,
        "artifacts": {"exclusions.json": MARKER}})
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert report["failure_codes"] == ["restricted_projection_failed"]
    assert report["failure_phase"] == "restricted_projection"
    assert report["worker_failure_code"] == "source_shape_mismatch"
    assert report["qualification_gate_enabled"] is False
    assert report["draft_quality_gate_enabled"] is False
    assert not bundle.exists()
    assert all(value not in result.stdout + result.stderr for value in (
        MARKER, "SYNTHETIC_PRIVATE_PATH", "SYNTHETIC_STDERR_DO_NOT_RELEASE", "Traceback"))


@pytest.mark.parametrize("codes", [None, [], MARKER, [MARKER], [{"payload": MARKER}],
    ["source_shape_mismatch", MARKER]])
def test_projection_rejection_redacts_unrecognized_or_ambiguous_worker_codes(tmp_path, codes):
    result, bundle = projection_failure_cli(tmp_path, {
        "failure_codes": codes, "failure_phase": MARKER, "source_read_state": MARKER,
        "exception": MARKER, "stdout": MARKER, "stderr": MARKER})
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert report["failure_codes"] == ["restricted_projection_failed"]
    assert report["failure_phase"] == "restricted_projection"
    assert report["worker_failure_code"] == "unavailable_or_unrecognized"
    assert "source_read_state" not in report
    assert set(report) == {"status", "failure_codes", "failure_phase", "worker_failure_code",
        "custodian_identity_authenticated", "completeness_established", "unseen_supersession_detected",
        "real_source_execution_authorized", "exporter_runtime_isolation_proven",
        "qualification_gate_enabled", "draft_quality_gate_enabled"}
    assert not bundle.exists()
    assert MARKER not in result.stdout + result.stderr
    assert "SYNTHETIC_STDERR_DO_NOT_RELEASE" not in result.stdout + result.stderr


def test_projection_source_hash_mismatch_keeps_its_fixed_public_rejection(tmp_path):
    result, bundle = projection_failure_cli(tmp_path, {"failure_codes": ["source_hash_mismatch"], "payload": MARKER})
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert report["failure_codes"] == ["source_hash_mismatch"]
    assert not bundle.exists()
    assert MARKER not in result.stdout + result.stderr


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
