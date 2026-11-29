from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


def artifact(root, name, payload):
    raw = json.dumps(payload, sort_keys=True).encode("utf-8")
    (root / name).write_bytes(raw)
    return {"path": name, "sha256": hashlib.sha256(raw).hexdigest()}


def bundle(root):
    # All records, names, dates, judgments and numbers below are synthetic test material.
    policy = {
        "schema_version": 1, "kind": "recommendation_quality_policy", "version": "synthetic-policy-v1",
        "metric_version": "match_certified_option_precision_v1", "pair_scoring": "unordered_exact_option_v1",
        "top_k": 1, "precision_target": 0.9, "min_matches": 4, "min_matches_per_stratum": 4,
        "min_response_coverage": 1.0, "min_judgment_coverage": 1.0, "non_regression_margin": 0.05,
        "confidence": 0.8, "bootstrap_replicates": 1000, "bootstrap_seed": 7, "max_interval_width": 0.1,
        "required_strata": {"stage": ["B1"], "side": ["blue"],
                            "patch_evidence": ["verified"], "coverage": ["supported"]},
    }
    cases = [{
        "case_id": f"synthetic-{i}", "match_id": f"synthetic-match-{i}", "stage": "B1", "side": "blue",
        "patch_evidence": "verified", "coverage": "supported",
        "eligible_heroes": ["Alpha", "Beta"], "unavailable_heroes": [],
        "eligibility_evidence_sha256": "2" * 64, "review_provenance": "independent",
        "review_record_sha256": "1" * 64, "reviewed_on": "2000-01-01",
        "options": [{"heroes": ["Alpha"], "judgment": "acceptable", "composition": "pass"},
                    {"heroes": ["Beta"], "judgment": "unacceptable", "composition": "pass"}],
    } for i in range(4)]
    benchmark = {"schema_version": 1, "kind": "expert_draft_quality_benchmark",
                 "version": "synthetic-benchmark-v1", "synthetic": True, "cases": cases}
    policy_ref = artifact(root, "policy.json", policy)
    benchmark_ref = artifact(root, "benchmark.json", benchmark)
    replay = {
        "schema_version": 1, "kind": "recommendation_quality_replay", "version": "synthetic-replay-v1",
        "synthetic": True, "policy_sha256": policy_ref["sha256"],
        "benchmark_sha256": benchmark_ref["sha256"], "results_first_seen_on": "2000-01-02",
        "judgments_hidden_from_recommender": True,
        "cases": [{"case_id": case["case_id"], "candidate": [["Alpha"]], "incumbent": [["Beta"]]}
                  for case in cases],
    }
    replay_ref = artifact(root, "replay.json", replay)
    manifest = {
        "schema_version": 1, "kind": "draft_quality_manifest", "version": "synthetic-selection-v1",
        "synthetic": True, "selection": [{"case_id": c["case_id"], "match_id": c["match_id"]} for c in cases],
        "artifacts": {"policy": policy_ref, "benchmark": benchmark_ref, "replay": replay_ref},
        "freeze": {"policy_before_results": True, "judgments_before_results": True,
                   "benchmark_before_results": True, "excluded_from_development": True,
                   "earlier_result_exposure": "none"},
    }
    return manifest, policy, benchmark, replay


def run_replay(root, manifest, output="report.json", *, preflight=False):
    manifest_ref = artifact(root, "manifest.json", manifest)
    result = subprocess.run(
        [sys.executable, "-m", "backend.scripts.replay_draft_quality_policy",
         "--manifest", str(root / "manifest.json"), "--manifest-sha256", manifest_ref["sha256"],
         "--output", output, *(["--preflight"] if preflight else [])],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    report_path = root / output
    report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.exists() else None
    return result, report


def scenario_bundle(root):
    # These are software fixtures, not authored benchmark evidence or expert sign-off.
    binding = {"record_id": "synthetic-record", "sha256": "1" * 64}
    charter = {
        "schema_version": 1, "kind": "organized_draft_expert_charter", "version": "synthetic-charter-v1",
        "patch": "synthetic-patch", "ruleset": "synthetic-organized-five-player-rules",
        "eligibility_source": binding, "effective_disables_source": binding,
        "expert_signoff_record": binding,
    }
    charter_ref = artifact(root, "charter.json", charter)
    scenarios = {
        "schema_version": 1, "kind": "authored_draft_scenario_set", "version": "synthetic-scenarios-v1",
        "scenario_type": "synthetic_software_fixture", "charter_sha256": charter_ref["sha256"],
        "scenarios": [
            {"scenario_id": "synthetic-base", "author_id": "synthetic-author", "base_family_id": "family-a",
             "split": "development", "judgment_author_id": "synthetic-author"},
            {"scenario_id": "synthetic-variant", "author_id": "synthetic-author", "base_family_id": "family-a",
             "split": "development", "judgment_author_id": None},
        ],
    }
    manifest = {
        "schema_version": 1, "kind": "expert_scenario_preflight_manifest", "version": "synthetic-preflight-v1",
        "synthetic": True, "artifacts": {"charter": charter_ref,
                                           "scenarios": artifact(root, "scenarios.json", scenarios)},
    }
    return manifest, charter, scenarios


def declared_bundle(root):
    manifest, _, scenarios = scenario_bundle(root)
    universe = {"kind": "proposed_expert_scenario_hero_universe", "schema_version": 1,
                "proposed_allowed_heroes": ["Alpha", "Beta"]}
    declaration = {
        "schema_version": 1, "kind": "nonhistorical_benchmark_declaration", "version": "synthetic-declaration-v1",
        "patch": "synthetic-patch", "ruleset": "synthetic-rules-v1",
        "source_authority": "declared_notes_not_publisher_verified",
        "rules": ["Synthetic standard five-player map", "Synthetic parent plus update"],
        "hero_universe": artifact(root, "universe.json", universe), "benchmark_exclusions": [],
        "official_eligibility_status": "unknown", "official_disables_status": "unknown",
        "acceptance_record": artifact(root, "acceptance.json", {"status": "synthetic_review_acceptance"}),
        "source_records": [{"record_id": "synthetic-notes", "sha256": "1" * 64}],
        "historical_restriction_note": "Conditional professional restriction; historical evidence required",
    }
    charter = {"schema_version": 1, "kind": "declared_nonhistorical_expert_charter",
               "version": "synthetic-declared-charter-v1", "patch": "synthetic-patch",
               "ruleset": "synthetic-rules-v1",
               "declaration": artifact(root, "declaration.json", declaration), "expert_signoff": None}
    manifest["artifacts"]["charter"] = artifact(root, "charter.json", charter)
    scenarios["charter_sha256"] = manifest["artifacts"]["charter"]["sha256"]
    manifest["artifacts"]["scenarios"] = artifact(root, "scenarios.json", scenarios)
    return manifest, charter, declaration, scenarios


def test_unsigned_declared_charter_is_pending_signoff_without_opening_scenarios(tmp_path):
    manifest, _, _, _ = declared_bundle(tmp_path)
    (tmp_path / "scenarios.json").write_bytes(b"PRIVATE_UNOPENED_SCENARIOS")
    result, report = run_replay(tmp_path, manifest, preflight=True)
    assert result.returncode == 0, result.stderr or result.stdout
    verification = report["verification"]
    assert verification["status"] == "pending"
    assert verification["pending"] == ["expert_signoff_missing"]
    assert verification["declared_universe_count"] == 2
    assert verification["declared_available_count"] == 2
    assert verification["scenario_bytes_checked"] is False
    assert verification["release_gate"]["enabled"] is False
    assert "PRIVATE_UNOPENED_SCENARIOS" not in json.dumps(report) + result.stdout + result.stderr


def sign_declared(root, manifest, charter, scenarios, *, declaration_hash=None):
    signoff = {"schema_version": 1, "kind": "benchmark_declaration_signoff", "version": "synthetic-signoff-v1",
               "status": "signed", "declaration_sha256": declaration_hash or charter["declaration"]["sha256"],
               "signer_id": "synthetic-expert", "signed_on": "2000-01-01"}
    charter["expert_signoff"] = artifact(root, "signoff.json", signoff)
    manifest["artifacts"]["charter"] = artifact(root, "charter.json", charter)
    scenarios["charter_sha256"] = manifest["artifacts"]["charter"]["sha256"]
    manifest["artifacts"]["scenarios"] = artifact(root, "scenarios.json", scenarios)


def relay_declared(root, manifest, charter, scenarios):
    unsigned = artifact(root, "unsigned.json", charter)
    declaration = json.loads((root / "declaration.json").read_text())
    statement = ("Synthetic approval of declaration " + charter["declaration"]["sha256"]
                 + " for a nonhistorical organized five-player benchmark; no numerical policy or activation approval.")
    statement_hash = hashlib.sha256(statement.encode("utf-8")).hexdigest()
    attestation = {
        "schema_version": 1, "kind": "user_relayed_final_verbal_benchmark_approval",
        "expert_id": "synthetic-expert", "approval_status": "final_verbal_approval_user_relayed",
        "approved_statement_verbatim": statement, "approved_statement_sha256": statement_hash,
        "relay_source": "user_instruction_in_current_chat", "direct_expert_contact": False,
        "independent_identity_authentication": False, "cryptographic_signature": False,
        "verbal_signoff_at": None, "verbal_signoff_day": None,
        "recorded_at": "2000-02-03T04:05:06+08:00", "recorded_timezone": "Synthetic/Zone",
        "source_package_receipt_sha256": "3" * 64, "unsigned_charter_sha256": unsigned["sha256"],
        "approved_declaration_sha256": charter["declaration"]["sha256"],
        "unchanged_hero_universe_sha256": declaration["hero_universe"]["sha256"],
        "numerical_policy_approved": False, "activation_authorized": False,
    }
    signoff = {
        "schema_version": 1, "kind": "benchmark_declaration_relayed_verbal_signoff", "version": "synthetic-relay-v1",
        "scope": "declared_nonhistorical_benchmark_only", "unsigned_charter": unsigned,
        "approval_attestation": artifact(root, "attestation.json", attestation),
        "approved_statement_sha256": statement_hash,
    }
    charter["expert_signoff"] = artifact(root, "signoff.json", signoff)
    manifest["artifacts"]["charter"] = artifact(root, "charter.json", charter)
    scenarios["charter_sha256"] = manifest["artifacts"]["charter"]["sha256"]
    manifest["artifacts"]["scenarios"] = artifact(root, "scenarios.json", scenarios)
    return signoff, attestation


def run_charter(root, charter):
    charter_ref = artifact(root, "charter.json", charter)
    result = subprocess.run(
        [sys.executable, "-m", "backend.scripts.replay_draft_quality_policy",
         "--charter", str(root / "charter.json"), "--charter-sha256", charter_ref["sha256"],
         "--output", "report.json"], cwd=ROOT, capture_output=True, text=True, check=False,
    )
    report_path = root / "report.json"
    return result, json.loads(report_path.read_text()) if report_path.exists() else None


def test_charter_only_validates_relayed_verbal_approval_with_unknown_event_date(tmp_path):
    manifest, charter, _, scenarios = declared_bundle(tmp_path)
    relay_declared(tmp_path, manifest, charter, scenarios)
    (tmp_path / "scenarios.json").unlink()
    result, report = run_charter(tmp_path, charter)
    assert result.returncode == 0, result.stderr or result.stdout
    verification = report["verification"]
    assert verification["status"] == "validated"
    assert verification["approval_method"] == "user_relayed_final_verbal"
    assert verification["approval_structurally_validated"] is True
    assert verification["approval_identity_authenticated"] is False
    assert verification["approval_event_time_known"] is False
    assert verification["scenario_bytes_checked"] is False
    assert verification["scenario_preflight_performed"] is False
    assert verification["release_gate"]["enabled"] is False
    visible = json.dumps(report) + result.stdout + result.stderr
    assert "synthetic-expert" not in visible
    assert "Synthetic approval" not in visible
    assert "2000-02-03T04:05:06+08:00" not in visible
    assert str(tmp_path) not in visible


def test_charter_only_without_approval_remains_pending_without_scenarios(tmp_path):
    _, charter, _, _ = declared_bundle(tmp_path)
    (tmp_path / "scenarios.json").unlink()
    result, report = run_charter(tmp_path, charter)
    assert result.returncode == 0
    assert report["verification"]["status"] == "pending"
    assert report["verification"]["pending"] == ["expert_signoff_missing"]
    assert report["verification"]["approval_structurally_validated"] is False
    assert report["verification"]["scenario_preflight_performed"] is False
    assert report["verification"]["release_gate"]["enabled"] is False


@pytest.mark.parametrize("field,value,code", [
    ("recorded_at", "2000-02-03T04:05:06+99:99", "signoff_recording_time_invalid"),
    ("approved_statement_verbatim", "Synthetic approval of something unrelated", "signoff_content_invalid"),
])
def test_relayed_approval_rejects_invalid_recording_time_or_unrelated_content(tmp_path, field, value, code):
    manifest, charter, _, scenarios = declared_bundle(tmp_path)
    signoff, attestation = relay_declared(tmp_path, manifest, charter, scenarios)
    attestation[field] = value
    statement_hash = hashlib.sha256(attestation["approved_statement_verbatim"].encode()).hexdigest()
    attestation["approved_statement_sha256"] = signoff["approved_statement_sha256"] = statement_hash
    signoff["approval_attestation"] = artifact(tmp_path, "attestation.json", attestation)
    charter["expert_signoff"] = artifact(tmp_path, "signoff.json", signoff)
    result, report = run_charter(tmp_path, charter)
    assert result.returncode == 1
    assert report["verification"]["failure"]["code"] == code
    assert report["verification"]["release_gate"]["enabled"] is False


@pytest.mark.parametrize("field,value,code", [
    ("relay_source", None, "signoff_provenance_invalid"),
    ("direct_expert_contact", True, "signoff_provenance_invalid"),
    ("independent_identity_authentication", True, "signoff_provenance_invalid"),
    ("cryptographic_signature", True, "signoff_provenance_invalid"),
    ("numerical_policy_approved", True, "signoff_scope_invalid"),
    ("activation_authorized", True, "signoff_scope_invalid"),
    ("verbal_signoff_day", "2000-02-03", "signoff_event_time_invalid"),
    ("verbal_signoff_at", "2000-02-03T04:05:06+08:00", "signoff_event_time_invalid"),
    ("recorded_at", "2000-02-03", "signoff_recording_time_invalid"),
    ("recorded_at", "2000-02-03T04:05:06", "signoff_recording_time_invalid"),
    ("approved_statement_sha256", "0" * 64, "signoff_content_mismatch"),
    ("approved_declaration_sha256", "0" * 64, "signoff_lineage_mismatch"),
    ("unsigned_charter_sha256", "0" * 64, "signoff_lineage_mismatch"),
    ("unchanged_hero_universe_sha256", "0" * 64, "signoff_lineage_mismatch"),
])
def test_relayed_approval_rejects_false_provenance_scope_and_lineage(tmp_path, field, value, code):
    manifest, charter, _, scenarios = declared_bundle(tmp_path)
    signoff, attestation = relay_declared(tmp_path, manifest, charter, scenarios)
    attestation[field] = value
    signoff["approval_attestation"] = artifact(tmp_path, "attestation.json", attestation)
    charter["expert_signoff"] = artifact(tmp_path, "signoff.json", signoff)
    result, report = run_charter(tmp_path, charter)
    assert result.returncode == 1
    assert report["verification"]["failure"]["code"] == code
    assert report["verification"]["release_gate"]["enabled"] is False
    visible = json.dumps(report) + result.stdout + result.stderr
    assert "synthetic-expert" not in visible
    assert str(tmp_path) not in visible
    assert "Traceback" not in visible


@pytest.mark.parametrize("field", ["relay_source", "approved_statement_verbatim", "recorded_at", "verbal_signoff_day"])
def test_relayed_approval_requires_provenance_content_and_explicit_time_precision(tmp_path, field):
    manifest, charter, _, scenarios = declared_bundle(tmp_path)
    signoff, attestation = relay_declared(tmp_path, manifest, charter, scenarios)
    attestation.pop(field)
    signoff["approval_attestation"] = artifact(tmp_path, "attestation.json", attestation)
    charter["expert_signoff"] = artifact(tmp_path, "signoff.json", signoff)
    result, report = run_charter(tmp_path, charter)
    assert result.returncode == 1
    assert report["verification"]["failure"]["code"] == "signoff_incomplete"


@pytest.mark.parametrize("changed", ["declaration", "approval_record", "statement"])
def test_relayed_approval_rejects_content_changes_without_new_approval_binding(tmp_path, changed):
    manifest, charter, declaration, scenarios = declared_bundle(tmp_path)
    signoff, attestation = relay_declared(tmp_path, manifest, charter, scenarios)
    if changed == "declaration":
        declaration["rules"] = ["Changed synthetic rule"]
        charter["declaration"] = artifact(tmp_path, "declaration.json", declaration)
        code = "signoff_lineage_mismatch"
    elif changed == "approval_record":
        artifact(tmp_path, "attestation.json", {**attestation, "expert_id": "other-synthetic-expert"})
        code = "input_integrity_mismatch"
    else:
        attestation["approved_statement_verbatim"] += " Altered synthetic statement."
        attestation["approved_statement_sha256"] = hashlib.sha256(
            attestation["approved_statement_verbatim"].encode()).hexdigest()
        signoff["approval_attestation"] = artifact(tmp_path, "attestation.json", attestation)
        charter["expert_signoff"] = artifact(tmp_path, "signoff.json", signoff)
        code = "signoff_content_mismatch"
    result, report = run_charter(tmp_path, charter)
    assert result.returncode == 1
    assert report["verification"]["failure"]["code"] == code


def test_relayed_approval_does_not_supply_missing_scenario_evidence(tmp_path):
    manifest, charter, _, scenarios = declared_bundle(tmp_path)
    relay_declared(tmp_path, manifest, charter, scenarios)
    (tmp_path / "scenarios.json").unlink()
    before = {path.name: path.read_bytes() for path in tmp_path.iterdir()}
    result, report = run_replay(tmp_path, manifest, preflight=True)
    assert result.returncode == 1
    assert report["verification"]["failure"]["code"] == "path_resolution_failed"
    assert report["verification"]["release_gate"]["enabled"] is False
    for name, raw in before.items():
        assert (tmp_path / name).read_bytes() == raw


def test_dated_signoff_cannot_omit_its_event_day(tmp_path):
    manifest, charter, _, scenarios = declared_bundle(tmp_path)
    sign_declared(tmp_path, manifest, charter, scenarios)
    signoff = json.loads((tmp_path / "signoff.json").read_text())
    signoff["signed_on"] = None
    charter["expert_signoff"] = artifact(tmp_path, "signoff.json", signoff)
    result, report = run_charter(tmp_path, charter)
    assert result.returncode == 1
    assert report["verification"]["failure"]["code"] == "date_precision_invalid"


def test_declared_charter_rejects_signoff_for_other_declaration_without_payload_leak(tmp_path):
    manifest, charter, _, scenarios = declared_bundle(tmp_path)
    sign_declared(tmp_path, manifest, charter, scenarios, declaration_hash="0" * 64)
    result, report = run_replay(tmp_path, manifest, preflight=True)
    assert result.returncode == 1
    assert report["verification"]["failure"]["code"] == "signoff_lineage_mismatch"
    assert report["verification"]["release_gate"]["enabled"] is False
    assert "synthetic-expert" not in json.dumps(report) + result.stdout + result.stderr


def test_signed_synthetic_declaration_validates_metadata_but_not_real_readiness(tmp_path):
    manifest, charter, _, scenarios = declared_bundle(tmp_path)
    sign_declared(tmp_path, manifest, charter, scenarios)
    result, report = run_replay(tmp_path, manifest, preflight=True)
    assert result.returncode == 0, result.stderr or result.stdout
    verification = report["verification"]
    assert verification["status"] == "validated"
    assert verification["charter_scope"] == "declared_nonhistorical"
    assert verification["declaration_artifact_bytes_checked"] is True
    assert verification["source_evidence_bytes_checked"] is False
    assert verification["counts"]["scenarios"] == 2
    assert verification["official_disables_status"] == "unknown"
    assert verification["release_gate"]["enabled"] is False
    assert verification["evaluation_performed"] is False
    assert "synthetic-expert" not in json.dumps(report) + result.stdout + result.stderr


@pytest.mark.parametrize("changed", ["rules", "hero_universe", "benchmark_exclusions", "acceptance_record"])
def test_changing_any_signed_declaration_content_requires_a_new_signoff(tmp_path, changed):
    manifest, charter, declaration, scenarios = declared_bundle(tmp_path)
    sign_declared(tmp_path, manifest, charter, scenarios)
    if changed == "rules":
        declaration["rules"] = ["Different synthetic map"]
    elif changed == "benchmark_exclusions":
        declaration["benchmark_exclusions"] = ["Beta"]
    elif changed == "hero_universe":
        declaration[changed] = artifact(tmp_path, "universe.json", {
            "kind": "proposed_expert_scenario_hero_universe", "schema_version": 1,
            "proposed_allowed_heroes": ["Alpha", "Gamma"]})
    else:
        declaration[changed] = artifact(tmp_path, "acceptance.json", {"status": "different_acceptance"})
    charter["declaration"] = artifact(tmp_path, "declaration.json", declaration)
    manifest["artifacts"]["charter"] = artifact(tmp_path, "charter.json", charter)
    result, report = run_replay(tmp_path, manifest, preflight=True)
    assert result.returncode == 1
    assert report["verification"]["failure"]["code"] == "signoff_lineage_mismatch"


@pytest.mark.parametrize("name", ["declaration.json", "universe.json", "acceptance.json", "signoff.json"])
def test_declared_binding_tampering_is_rejected_before_decoding(tmp_path, name):
    manifest, charter, _, scenarios = declared_bundle(tmp_path)
    sign_declared(tmp_path, manifest, charter, scenarios)
    (tmp_path / name).write_bytes(b"PRIVATE_TAMPERED_DECLARATION")
    result, report = run_replay(tmp_path, manifest, preflight=True)
    assert result.returncode == 1
    assert report["verification"]["failure"]["code"] == "input_integrity_mismatch"
    visible = json.dumps(report) + result.stdout + result.stderr
    assert "PRIVATE_TAMPERED_DECLARATION" not in visible
    assert str(tmp_path) not in visible
    assert "Traceback" not in visible


def test_historical_restriction_note_is_inert_in_declared_pool(tmp_path):
    manifest, charter, declaration, _ = declared_bundle(tmp_path)
    declaration["historical_restriction_note"] = "Beta addition has a possible two-week professional restriction"
    charter["declaration"] = artifact(tmp_path, "declaration.json", declaration)
    manifest["artifacts"]["charter"] = artifact(tmp_path, "charter.json", charter)
    result, report = run_replay(tmp_path, manifest, preflight=True)
    assert result.returncode == 0
    verification = report["verification"]
    assert verification["historical_restriction_applied"] is False
    assert verification["declared_universe_count"] == verification["declared_available_count"] == 2


def test_declared_exclusions_do_not_supply_legacy_official_disable_binding(tmp_path):
    manifest, charter, _, scenarios = declared_bundle(tmp_path)
    charter = {"schema_version": 1, "kind": "organized_draft_expert_charter", "version": "synthetic-legacy-v1",
               "patch": "synthetic-patch", "ruleset": "synthetic-rules-v1",
               "eligibility_source": {"record_id": "synthetic", "sha256": "1" * 64},
               "effective_disables_source": None,
               "expert_signoff_record": {"record_id": "synthetic", "sha256": "2" * 64}}
    manifest["artifacts"]["charter"] = artifact(tmp_path, "charter.json", charter)
    scenarios["charter_sha256"] = manifest["artifacts"]["charter"]["sha256"]
    manifest["artifacts"]["scenarios"] = artifact(tmp_path, "scenarios.json", scenarios)
    result, report = run_replay(tmp_path, manifest, preflight=True)
    assert result.returncode == 1
    assert report["verification"]["failure"]["code"] == "evidence_binding_missing"


def test_public_scenario_preflight_reports_family_dependence_without_release_readiness(tmp_path):
    manifest, _, _ = scenario_bundle(tmp_path)
    artifact(tmp_path, "manifest.json", manifest)
    before = {path.name: path.read_bytes() for path in tmp_path.iterdir()}
    result, report = run_replay(tmp_path, manifest, preflight=True)
    assert result.returncode == 0, result.stderr or result.stdout
    verification = report["verification"]
    assert verification["kind"] == "expert_scenario_preflight_report"
    assert verification["status"] == "validated"
    assert verification["counts"] == {"scenarios": 2, "base_families": 1, "authors": 1,
                                      "same_author_judgments": 1, "undeclared_judgment_authors": 1}
    assert verification["dependence"]["same_author_judgments_permitted"] is True
    assert verification["dependence"]["evaluation_unit"] == "unresolved_scenario_family_policy"
    assert verification["source_evidence_bytes_checked"] is False
    assert verification["release_gate"]["enabled"] is False
    assert verification["evaluation_performed"] is False
    assert "metrics" not in verification
    assert report["run"]["entry_point"] == "cli_scenario_preflight"
    for name, raw in before.items():
        assert (tmp_path / name).read_bytes() == raw


def professional_prefix_bundle(root, *, declared=False):
    # Fabricated identities exercise the CLI; no professional draft evidence is loaded.
    if declared:
        manifest, charter, _, scenarios = declared_bundle(root)
        sign_declared(root, manifest, charter, scenarios)
    else:
        manifest, charter, scenarios = scenario_bundle(root)
    scenarios["kind"] = "professional_draft_prefix_scenario_set"
    scenarios["scenario_type"] = "professional_draft_prefix"
    scenarios["synthetic"] = True
    for row in scenarios["scenarios"]:
        row["context_preparation"] = "machine_prepared"
        row["context_review"] = {"status": "unrecorded", "record": None}
        row["source"] = {
            "namespace": "PRIVATE_SYNTHETIC_LEAGUE", "canonical_match_id": "PRIVATE_SYNTHETIC_MATCH",
            "canonical_game_id": "PRIVATE_SYNTHETIC_GAME", "aliases": [],
            "record_id": "PRIVATE_SYNTHETIC_SOURCE", "sha256": "3" * 64,
        }
    manifest["artifacts"]["scenarios"] = artifact(root, "scenarios.json", scenarios)
    return manifest, charter, scenarios


def test_professional_prefix_preflight_preserves_machine_origin_without_quality_claim(tmp_path):
    manifest, _, _ = professional_prefix_bundle(tmp_path)
    result, report = run_replay(tmp_path, manifest, preflight=True)
    assert result.returncode == 0, result.stderr or result.stdout
    verification = report["verification"]
    assert verification["scenario_type"] == "professional_draft_prefix"
    assert verification["provenance"] == {
        "source_matches": 1, "source_games": 1, "machine_prepared_contexts": 2,
        "human_prepared_contexts": 0, "source_match_split_disjoint": True,
        "source_identity_authority_verified": False, "professional_source_verified": False,
        "declared_aliases": 0, "context_reviews": {"unrecorded": 2, "reviewed_as_presented": 0,
                                                    "accepted": 0, "rejected": 0},
        "expert_review_authenticated": False, "payload_legality_checked": False,
        "source_historical_patch_verified": False,
        "judgment_basis": "charter_reference_only", "context_judgments_evaluated": False,
    }
    assert verification["synthetic"] is True
    assert verification["source_evidence_bytes_checked"] is False
    assert verification["evaluation_performed"] is False
    assert verification["release_gate"]["enabled"] is False
    assert "professional_source_evidence_unverified" in verification["release_gate"]["reasons"]
    assert "PRIVATE_" not in json.dumps(report) + result.stdout + result.stderr


def test_professional_prefix_groups_different_games_of_one_match_across_splits(tmp_path):
    manifest, _, scenarios = professional_prefix_bundle(tmp_path)
    variant = scenarios["scenarios"][1]
    variant["base_family_id"] = "different-family"
    variant["source"]["canonical_game_id"] = "PRIVATE_OTHER_GAME"
    variant["split"] = "locked_evaluation"
    manifest["artifacts"]["scenarios"] = artifact(tmp_path, "scenarios.json", scenarios)
    result, report = run_replay(tmp_path, manifest, preflight=True)
    assert result.returncode == 1
    assert report["verification"]["failure"]["code"] == "source_match_split_leakage"
    assert report["verification"]["release_gate"]["enabled"] is False


def test_professional_prefix_rejects_conflicting_declared_alias_mapping(tmp_path):
    manifest, _, scenarios = professional_prefix_bundle(tmp_path)
    alias = {"namespace": "PRIVATE_ALIAS_NAMESPACE", "match_id": "PRIVATE_ALIAS_MATCH",
             "game_id": "PRIVATE_ALIAS_GAME", "record_id": "PRIVATE_ALIAS_RECORD", "sha256": "4" * 64}
    scenarios["scenarios"][0]["source"]["aliases"] = [alias]
    other = scenarios["scenarios"][1]
    other["base_family_id"] = "different-family"
    other["source"]["canonical_match_id"] = "PRIVATE_OTHER_MATCH"
    other["source"]["aliases"] = [alias]
    manifest["artifacts"]["scenarios"] = artifact(tmp_path, "scenarios.json", scenarios)
    result, report = run_replay(tmp_path, manifest, preflight=True)
    assert result.returncode == 1
    assert report["verification"]["failure"]["code"] == "source_identity_mapping_conflict"
    assert "PRIVATE_" not in json.dumps(report) + result.stdout + result.stderr


def test_professional_prefix_cannot_declare_review_without_reviewer_ownership(tmp_path):
    manifest, _, scenarios = professional_prefix_bundle(tmp_path)
    row = scenarios["scenarios"][1]
    row["context_review"] = {"status": "accepted", "record": {"record_id": "PRIVATE_REVIEW", "sha256": "5" * 64}}
    manifest["artifacts"]["scenarios"] = artifact(tmp_path, "scenarios.json", scenarios)
    result, report = run_replay(tmp_path, manifest, preflight=True)
    assert result.returncode == 1
    assert report["verification"]["failure"]["code"] == "context_review_invalid"


def test_professional_prefix_declared_context_adoption_never_certifies_historical_patch(tmp_path):
    manifest, _, scenarios = professional_prefix_bundle(tmp_path, declared=True)
    # These remain fabricated test records even when exercising the real-input declaration.
    manifest["synthetic"] = scenarios["synthetic"] = False
    row = scenarios["scenarios"][0]
    row["context_review"] = {"status": "accepted", "record": {"record_id": "PRIVATE_REVIEW", "sha256": "5" * 64}}
    row["source"]["aliases"] = [{"namespace": "PRIVATE_ALIAS_NAMESPACE", "match_id": "PRIVATE_ALIAS_MATCH",
                                "game_id": "PRIVATE_ALIAS_GAME", "record_id": "PRIVATE_ALIAS_RECORD",
                                "sha256": "4" * 64}]
    manifest["artifacts"]["scenarios"] = artifact(tmp_path, "scenarios.json", scenarios)
    result, report = run_replay(tmp_path, manifest, preflight=True)
    assert result.returncode == 0, result.stderr or result.stdout
    verification = report["verification"]
    assert verification["provenance"]["context_reviews"]["accepted"] == 1
    assert verification["provenance"]["declared_aliases"] == 1
    assert verification["provenance"]["judgment_basis"] == "declared_nonhistorical_charter"
    assert verification["provenance"]["source_historical_patch_verified"] is False
    assert verification["provenance"]["expert_review_authenticated"] is False
    assert verification["counts"]["same_author_judgments"] == 1
    assert verification["evaluation_performed"] is False
    assert verification["release_gate"] == {"enabled": False, "reasons": [
        "scenario_evaluation_policy_unresolved", "professional_source_evidence_unverified"]}
    assert "PRIVATE_" not in json.dumps(report) + result.stdout + result.stderr


@pytest.mark.parametrize("malformation,code", [
    ("missing_namespace", "professional_source_invalid"),
    ("blank_namespace", "professional_source_invalid"),
    ("missing_hash", "professional_source_invalid"),
    ("source_payload", "professional_source_invalid"),
    ("row_payload", "scenario_schema_unsupported"),
    ("synthetic_mismatch", "provenance_mismatch"),
    ("family_source_mismatch", "family_source_mismatch"),
    ("alias_match_conflict", "source_identity_mapping_conflict"),
    ("missing_review_record", "context_review_invalid"),
])
def test_professional_prefix_rejects_ambiguous_or_payload_bearing_metadata(tmp_path, malformation, code):
    manifest, _, scenarios = professional_prefix_bundle(tmp_path)
    row = scenarios["scenarios"][0]
    if malformation == "missing_namespace":
        row["source"].pop("namespace")
    elif malformation == "blank_namespace":
        row["source"]["namespace"] = " "
    elif malformation == "missing_hash":
        row["source"].pop("sha256")
    elif malformation == "source_payload":
        row["source"]["picks"] = ["PRIVATE_HERO"]
    elif malformation == "row_payload":
        row["recommendations"] = ["PRIVATE_HERO"]
    elif malformation == "synthetic_mismatch":
        scenarios["synthetic"] = False
    elif malformation == "family_source_mismatch":
        row["source"]["canonical_game_id"] = "PRIVATE_DIFFERENT_GAME"
    elif malformation == "alias_match_conflict":
        # A namespace/match alias cannot identify different canonical matches through different games.
        for index, current in enumerate(scenarios["scenarios"]):
            current["base_family_id"] = f"family-{index}"
            current["source"]["canonical_match_id"] = f"PRIVATE_MATCH_{index}"
            current["source"]["aliases"] = [{"namespace": "PRIVATE_ALIAS_NAMESPACE",
                "match_id": "PRIVATE_ALIAS_MATCH", "game_id": f"PRIVATE_GAME_{index}",
                "record_id": "PRIVATE_ALIAS_RECORD", "sha256": "4" * 64}]
    else:
        row["context_review"]["status"] = "accepted"
    manifest["artifacts"]["scenarios"] = artifact(tmp_path, "scenarios.json", scenarios)
    result, report = run_replay(tmp_path, manifest, preflight=True)
    assert result.returncode == 1
    assert report["verification"]["failure"]["code"] == code
    assert report["verification"]["release_gate"]["enabled"] is False
    assert "PRIVATE_" not in json.dumps(report) + result.stdout + result.stderr
    assert "Traceback" not in result.stderr


def test_professional_prefix_never_opens_source_alias_or_review_records(tmp_path):
    manifest, _, scenarios = professional_prefix_bundle(tmp_path)
    forbidden = tmp_path / "PRIVATE_SOURCE_ALIAS_REVIEW.json"
    forbidden.write_bytes(b"PRIVATE_UNOPENED_SOURCE_ALIAS_REVIEW")
    row = scenarios["scenarios"][0]
    binding = {"record_id": forbidden.name, "sha256": "5" * 64}
    row["context_review"] = {"status": "reviewed_as_presented", "record": binding}
    row["source"].update(binding)
    row["source"]["aliases"] = [{"namespace": "PRIVATE_ALIAS_NAMESPACE", "match_id": "PRIVATE_ALIAS_MATCH",
                                "game_id": "PRIVATE_ALIAS_GAME", **binding}]
    manifest["artifacts"]["scenarios"] = artifact(tmp_path, "scenarios.json", scenarios)
    reference = artifact(tmp_path, "manifest.json", manifest)
    guard = """
import os, pathlib, runpy, sys
forbidden = pathlib.Path(sys.argv[1]).resolve()
def audit(event, args):
    if event == 'open' and isinstance(args[0], (str, bytes)):
        candidate = pathlib.Path(os.fsdecode(args[0]))
        if candidate.name == forbidden.name:
            raise RuntimeError('prohibited evidence record access')
sys.addaudithook(audit)
sys.argv = ['replay_draft_quality_policy', *sys.argv[2:]]
runpy.run_module('backend.scripts.replay_draft_quality_policy', run_name='__main__')
"""
    result = subprocess.run(
        [sys.executable, "-c", guard, str(forbidden), "--preflight",
         "--manifest", str(tmp_path / "manifest.json"), "--manifest-sha256", reference["sha256"],
         "--output", "report.json"], cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    verification = json.loads((tmp_path / "report.json").read_text())["verification"]
    assert verification["source_evidence_bytes_checked"] is False
    assert verification["provenance"]["context_reviews"]["reviewed_as_presented"] == 1
    assert verification["provenance"]["expert_review_authenticated"] is False
    assert verification["release_gate"]["enabled"] is False
    assert "PRIVATE_" not in json.dumps(verification) + result.stdout + result.stderr
    assert forbidden.read_bytes() == b"PRIVATE_UNOPENED_SOURCE_ALIAS_REVIEW"


def professional_quality_bundle(root):
    # Every identity, approval, judgment, date and numerical value is fabricated software-test material.
    preflight, _, scenarios = professional_prefix_bundle(root, declared=True)
    template = scenarios["scenarios"][0]
    scenarios["scenarios"] = [{**template, "scenario_id": f"case-{i}", "base_family_id": f"family-{i}",
        "split": "locked_evaluation", "source": {**template["source"], "canonical_match_id": f"match-{i}"},
        "context_review": {"status": "accepted", "record": {"record_id": "synthetic-acceptance", "sha256": "5" * 64}}}
        for i in range(4)]
    preflight["artifacts"]["scenarios"] = artifact(root, "scenarios.json", scenarios)
    preflight_ref = artifact(root, "preflight.json", preflight)
    _, policy, _, _ = bundle(root)
    policy.update({"metric_version": "source_match_certified_option_precision_v1",
                   "statistical_unit": "source_match",
                   "uncertainty_method": "paired_source_match_cluster_percentile_bootstrap_v1"})
    policy["required_strata"]["patch_evidence"] = ["declared_nonhistorical"]
    policy_ref = artifact(root, "policy.json", policy)
    benchmark = {"schema_version": 1, "kind": "expert_reviewed_professional_prefix_benchmark",
        "version": "synthetic-professional-benchmark-v1", "synthetic": True,
        "scenario_manifest_sha256": preflight_ref["sha256"],
        "charter_sha256": preflight["artifacts"]["charter"]["sha256"],
        "judgment_basis": "declared_nonhistorical_charter",
        "cases": [{"case_id": row["scenario_id"], "stage": "B1", "side": "blue", "coverage": "supported",
            "unavailable_heroes": [], "context_acceptance_record_sha256": "5" * 64,
            "accepted_assumptions": ["proficient_alpha_player"], "review_record_sha256": "6" * 64,
            "reviewed_on": "2000-01-01", "candidate_result_exposure": "none", "judgment_assistance": "none",
            "options": [{"heroes": ["Alpha"], "judgment": "acceptable", "composition": "pass",
                         "required_assumptions": ["proficient_alpha_player"]}]}
            for row in scenarios["scenarios"]]}
    benchmark_ref = artifact(root, "benchmark.json", benchmark)
    approval = {"schema_version": 1, "kind": "recommendation_quality_policy_approval", "status": "approved",
        "policy_sha256": policy_ref["sha256"], "benchmark_sha256": benchmark_ref["sha256"],
        "approved_on": "2000-01-01", "reference": "synthetic-only-approval", "independent_evidence_verified": True}
    replay = {"schema_version": 1, "kind": "recommendation_quality_replay", "version": "synthetic-professional-replay-v1",
        "synthetic": True, "policy_sha256": policy_ref["sha256"], "benchmark_sha256": benchmark_ref["sha256"],
        "results_first_seen_on": "2000-01-02", "judgments_hidden_from_recommender": True,
        "cases": [{"case_id": row["scenario_id"], "candidate": [["Alpha"]], "incumbent": [["Beta"]]}
                  for row in scenarios["scenarios"]]}
    manifest = {"schema_version": 1, "kind": "professional_prefix_quality_manifest", "version": "synthetic-quality-v1",
        "synthetic": True, "selection": [{"case_id": row["scenario_id"],
            "source_namespace": row["source"]["namespace"], "source_match_id": row["source"]["canonical_match_id"],
            "source_game_id": row["source"]["canonical_game_id"]} for row in scenarios["scenarios"]],
        "freeze": {"contexts_before_results": True, "policy_before_results": True, "judgments_before_results": True,
            "benchmark_before_results": True, "excluded_from_development": True, "earlier_result_exposure": "none"},
        "artifacts": {"scenario_manifest": preflight_ref, "policy": policy_ref, "benchmark": benchmark_ref,
            "approval": artifact(root, "approval.json", approval), "replay": artifact(root, "replay.json", replay)}}
    return manifest, policy, benchmark, replay


def test_professional_quality_replays_reviewed_conditional_options_under_explicit_synthetic_policy(tmp_path):
    manifest, _, _, _ = professional_quality_bundle(tmp_path)
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 0, result.stderr or result.stdout
    verification = report["verification"]
    assert verification["status"] == "evaluated"
    assert verification["evaluation_basis"] == "declared_nonhistorical_professional_prefix"
    assert verification["statistical_unit"] == "source_match"
    assert verification["interval_method"] == "paired_source_match_cluster_percentile_bootstrap_v1"
    assert verification["metrics"]["candidate"]["certified_precision"] == 1.0
    assert verification["metrics"]["incumbent"]["unjudged"] == 4
    assert verification["metrics"]["incumbent"]["unacceptable"] == 0
    assert verification["provenance"]["machine_prepared_contexts"] == 4
    assert verification["provenance"]["context_reviews"]["accepted"] == 4
    assert verification["source_historical_patch_verified"] is False
    assert verification["release_gate"]["enabled"] is False
    assert "synthetic_evidence" in verification["release_gate"]["reasons"]
    assert "declared_nonhistorical" in verification["strata"]["patch_evidence"]


def rebind_professional_quality(root, manifest, policy, benchmark, replay):
    manifest["artifacts"]["policy"] = artifact(root, "policy.json", policy)
    manifest["artifacts"]["benchmark"] = artifact(root, "benchmark.json", benchmark)
    for field in ("policy", "benchmark"):
        replay[field + "_sha256"] = manifest["artifacts"][field]["sha256"]
    manifest["artifacts"]["replay"] = artifact(root, "replay.json", replay)
    approval = json.loads((root / "approval.json").read_text())
    approval.update({"policy_sha256": replay["policy_sha256"], "benchmark_sha256": replay["benchmark_sha256"]})
    manifest["artifacts"]["approval"] = artifact(root, "approval.json", approval)


def test_professional_quality_passes_metric_mechanics_without_enabling_synthetic_gate(tmp_path):
    manifest, policy, benchmark, replay = professional_quality_bundle(tmp_path)
    for row in replay["cases"]:
        row["incumbent"] = [["Alpha"]]
    rebind_professional_quality(tmp_path, manifest, policy, benchmark, replay)
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 0
    verification = report["verification"]
    assert verification["metric_checks_passed"] is True
    assert verification["comparison"]["paired_source_match_difference"] == 0.0
    assert verification["release_gate"] == {"enabled": False, "reasons": ["synthetic_evidence"]}


@pytest.mark.parametrize("field", ["metric_version", "pair_scoring", "statistical_unit", "uncertainty_method",
                                  "precision_target", "min_matches"])
def test_professional_quality_unresolved_policy_disables_before_benchmark_or_results(tmp_path, field):
    manifest, policy, _, _ = professional_quality_bundle(tmp_path)
    policy[field] = None
    manifest["artifacts"]["policy"] = artifact(tmp_path, "policy.json", policy)
    (tmp_path / "benchmark.json").write_bytes(b"PRIVATE_UNOPENED_BENCHMARK")
    (tmp_path / "replay.json").write_bytes(b"PRIVATE_UNOPENED_CANDIDATE")
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 0
    verification = report["verification"]
    assert verification["status"] == "disabled"
    assert verification["missing_policy_fields"] == [field]
    assert verification["replay_bytes_checked"] is False
    assert "benchmark" not in verification["lineage"]
    assert "PRIVATE_" not in json.dumps(report) + result.stdout + result.stderr


def test_professional_quality_unmet_assumption_preserves_unjudged_instead_of_success_or_negative(tmp_path):
    manifest, policy, benchmark, replay = professional_quality_bundle(tmp_path)
    for case in benchmark["cases"]:
        case["accepted_assumptions"] = []
    rebind_professional_quality(tmp_path, manifest, policy, benchmark, replay)
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 0
    verification = report["verification"]
    assert verification["conditional_options_unmet"] == 4
    assert verification["metrics"]["candidate"]["acceptable"] == 0
    assert verification["metrics"]["candidate"]["unacceptable"] == 0
    assert verification["metrics"]["candidate"]["unjudged"] == 4
    assert verification["metrics"]["candidate"]["certified_precision"] == 0.0
    assert verification["release_gate"]["enabled"] is False


@pytest.mark.parametrize("missing,reason", [
    ("approval", "policy_not_approved"),
    ("unapproved", "policy_not_approved"),
    ("unverified", "policy_not_approved"),
    ("candidate_assistance", "candidate_assisted_or_exposed_judgment"),
    ("exposure_unknown", "candidate_assisted_or_exposed_judgment"),
    ("review_time", "expert_review_evidence_missing"),
    ("context_freeze", "result_exposure_or_unfrozen_evidence"),
])
def test_professional_quality_incomplete_authority_disables_before_candidate_access(tmp_path, missing, reason):
    manifest, policy, benchmark, replay = professional_quality_bundle(tmp_path)
    if missing == "candidate_assistance":
        benchmark["cases"][0]["judgment_assistance"] = "candidate_outputs"
    elif missing == "exposure_unknown":
        benchmark["cases"][0]["candidate_result_exposure"] = "unknown"
    elif missing == "review_time":
        benchmark["cases"][0]["reviewed_on"] = None
    elif missing == "context_freeze":
        manifest["freeze"].pop("contexts_before_results")
    rebind_professional_quality(tmp_path, manifest, policy, benchmark, replay)
    if missing == "approval":
        manifest["artifacts"].pop("approval")
    elif missing in ("unapproved", "unverified"):
        approval = json.loads((tmp_path / "approval.json").read_text())
        approval["status" if missing == "unapproved" else "independent_evidence_verified"] = (
            "proposed" if missing == "unapproved" else False)
        manifest["artifacts"]["approval"] = artifact(tmp_path, "approval.json", approval)
    (tmp_path / "replay.json").write_bytes(b"PRIVATE_UNOPENED_CANDIDATE")
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 0
    verification = report["verification"]
    assert verification["status"] == "disabled"
    assert reason in verification["release_gate"]["reasons"]
    assert verification["replay_bytes_checked"] is False
    assert "replay" not in verification["lineage"]
    assert "PRIVATE_" not in json.dumps(report) + result.stdout + result.stderr


def rebind_professional_metadata(root, manifest, benchmark, rows):
    preflight = json.loads((root / "preflight.json").read_text())
    scenarios = json.loads((root / "scenarios.json").read_text())
    scenarios["scenarios"] = rows
    preflight["artifacts"]["scenarios"] = artifact(root, "scenarios.json", scenarios)
    manifest["artifacts"]["scenario_manifest"] = artifact(root, "preflight.json", preflight)
    benchmark["scenario_manifest_sha256"] = manifest["artifacts"]["scenario_manifest"]["sha256"]


def test_professional_quality_review_as_presented_does_not_invent_context_acceptance(tmp_path):
    manifest, policy, benchmark, replay = professional_quality_bundle(tmp_path)
    rows = json.loads((tmp_path / "scenarios.json").read_text())["scenarios"]
    rows[0]["context_review"]["status"] = "reviewed_as_presented"
    rebind_professional_metadata(tmp_path, manifest, benchmark, rows)
    rebind_professional_quality(tmp_path, manifest, policy, benchmark, replay)
    (tmp_path / "replay.json").write_bytes(b"PRIVATE_UNOPENED_CANDIDATE")
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 0
    assert "context_not_accepted" in report["verification"]["release_gate"]["reasons"]
    assert report["verification"]["replay_bytes_checked"] is False


def test_professional_quality_validates_exact_identity_selection_before_benchmark(tmp_path):
    manifest, _, _, _ = professional_quality_bundle(tmp_path)
    manifest["selection"][0]["source_game_id"] = "PRIVATE_UNSELECTED_GAME"
    (tmp_path / "benchmark.json").write_bytes(b"PRIVATE_UNOPENED_BENCHMARK")
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 1
    assert report["verification"]["failure"]["code"] == "selection_mismatch"
    assert "PRIVATE_" not in json.dumps(report) + result.stdout + result.stderr


def test_professional_quality_never_repairs_unsupported_context_heroes(tmp_path):
    manifest, policy, benchmark, replay = professional_quality_bundle(tmp_path)
    benchmark["cases"][0]["unavailable_heroes"] = ["PRIVATE_OUTSIDE_CHARTER"]
    rebind_professional_quality(tmp_path, manifest, policy, benchmark, replay)
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 1
    assert report["verification"]["failure"]["code"] == "context_hero_outside_charter"


def test_professional_quality_source_match_macro_counts_derivatives_once(tmp_path):
    manifest, policy, benchmark, replay = professional_quality_bundle(tmp_path)
    rows = json.loads((tmp_path / "scenarios.json").read_text())["scenarios"]
    for index in range(3):
        rows[index]["source"]["canonical_match_id"] = "shared-source-match"
        manifest["selection"][index]["source_match_id"] = "shared-source-match"
    replay["cases"][3]["candidate"] = [["Beta"]]
    policy["min_matches"] = policy["min_matches_per_stratum"] = 2
    rebind_professional_metadata(tmp_path, manifest, benchmark, rows)
    rebind_professional_quality(tmp_path, manifest, policy, benchmark, replay)
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 0
    candidate = report["verification"]["metrics"]["candidate"]
    assert candidate["source_match_count"] == 2
    assert candidate["acceptable"] == 3
    assert candidate["expected"] == 4
    assert candidate["certified_precision"] == 0.5


def test_professional_quality_exact_unordered_pairs_do_not_receive_individual_credit(tmp_path):
    manifest, policy, benchmark, replay = professional_quality_bundle(tmp_path)
    policy["required_strata"]["stage"] = ["R1,R2"]
    policy["required_strata"]["side"] = ["red"]
    for case in benchmark["cases"]:
        case["stage"], case["side"] = "R1,R2", "red"
        case["options"][0]["heroes"] = ["Alpha", "Beta"]
    for row in replay["cases"]:
        row["candidate"], row["incumbent"] = [["Beta", "Alpha"]], [["Alpha", "Beta"]]
    rebind_professional_quality(tmp_path, manifest, policy, benchmark, replay)
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 0
    assert report["verification"]["metrics"]["candidate"]["certified_precision"] == 1.0
    assert report["verification"]["metric_checks_passed"] is True
    assert report["verification"]["release_gate"]["enabled"] is False


def test_scenario_preflight_requires_expert_signoff_binding_without_echoing_charter(tmp_path):
    manifest, charter, _ = scenario_bundle(tmp_path)
    charter.pop("expert_signoff_record")
    charter["patch"] = "PRIVATE_CHARTER_MARKER"
    manifest["artifacts"]["charter"] = artifact(tmp_path, "charter.json", charter)
    result, report = run_replay(tmp_path, manifest, preflight=True)
    assert result.returncode == 1
    assert report["verification"]["kind"] == "expert_scenario_preflight_report"
    assert report["verification"]["failure"]["code"] == "evidence_binding_missing"
    assert report["verification"]["release_gate"]["enabled"] is False
    assert "PRIVATE_CHARTER_MARKER" not in json.dumps(report) + result.stdout + result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize("field", [
    "patch", "ruleset", "eligibility_source", "effective_disables_source", "expert_signoff_record",
])
@pytest.mark.parametrize("blank", ["   ", "\u00a0"])
def test_scenario_preflight_rejects_blank_required_declarations(tmp_path, field, blank):
    manifest, charter, scenarios = scenario_bundle(tmp_path)
    if field in ("patch", "ruleset"):
        charter[field] = blank
        code = "charter_invalid"
    else:
        charter[field] = {"record_id": blank, "sha256": "1" * 64}
        code = "evidence_binding_missing"
    manifest["artifacts"]["charter"] = artifact(tmp_path, "charter.json", charter)
    scenarios["charter_sha256"] = manifest["artifacts"]["charter"]["sha256"]
    manifest["artifacts"]["scenarios"] = artifact(tmp_path, "scenarios.json", scenarios)
    before = (tmp_path / "charter.json").read_bytes()
    result, report = run_replay(tmp_path, manifest, preflight=True)
    assert result.returncode == 1
    assert report["verification"]["failure"]["code"] == code
    assert report["verification"]["release_gate"]["enabled"] is False
    assert (tmp_path / "charter.json").read_bytes() == before
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize("malformation,code", [
    ("missing_source_hash", "evidence_binding_missing"),
    ("family_leakage", "family_split_leakage"),
    ("duplicate_scenario", "scenario_identity_invalid"),
    ("historical_match", "scenario_type_mismatch"),
    ("schema_version", "schema_invalid"),
    ("match_id_payload", "scenario_schema_unsupported"),
])
def test_scenario_preflight_rejects_unsupported_or_leaking_metadata(tmp_path, malformation, code):
    manifest, charter, scenarios = scenario_bundle(tmp_path)
    if malformation == "missing_source_hash":
        charter["eligibility_source"] = {"record_id": "PRIVATE_SOURCE_MARKER"}
    elif malformation == "family_leakage":
        scenarios["scenarios"][1]["split"] = "locked_evaluation"
    elif malformation == "duplicate_scenario":
        scenarios["scenarios"][1]["scenario_id"] = scenarios["scenarios"][0]["scenario_id"]
    elif malformation == "historical_match":
        scenarios["scenario_type"] = "historical_match"
    elif malformation == "schema_version":
        scenarios["schema_version"] = 2
    else:
        scenarios["scenarios"][0]["match_id"] = "PRIVATE_MATCH_MARKER"
    manifest["artifacts"]["charter"] = artifact(tmp_path, "charter.json", charter)
    scenarios["charter_sha256"] = manifest["artifacts"]["charter"]["sha256"]
    manifest["artifacts"]["scenarios"] = artifact(tmp_path, "scenarios.json", scenarios)
    result, report = run_replay(tmp_path, manifest, preflight=True)
    assert result.returncode == 1
    assert report["verification"]["failure"]["code"] == code
    assert report["verification"]["release_gate"]["enabled"] is False
    visible = json.dumps(report) + result.stdout + result.stderr
    assert "PRIVATE_" not in visible
    assert str(tmp_path) not in visible
    assert "Traceback" not in visible


def test_scenario_preflight_never_opens_referenced_source_or_signoff_records(tmp_path):
    manifest, charter, scenarios = scenario_bundle(tmp_path)
    forbidden = tmp_path / "synthetic-source-record.json"
    forbidden.write_bytes(b"SYNTHETIC_DO_NOT_OPEN")
    for key in ("eligibility_source", "effective_disables_source", "expert_signoff_record"):
        charter[key] = {"record_id": forbidden.name, "sha256": "1" * 64}
    manifest["artifacts"]["charter"] = artifact(tmp_path, "charter.json", charter)
    scenarios["charter_sha256"] = manifest["artifacts"]["charter"]["sha256"]
    manifest["artifacts"]["scenarios"] = artifact(tmp_path, "scenarios.json", scenarios)
    reference = artifact(tmp_path, "manifest.json", manifest)
    # Audit the filesystem boundary in the CLI process; an attempted read fails the run.
    guard = """
import os, pathlib, runpy, sys
forbidden = pathlib.Path(sys.argv[1]).resolve()
def audit(event, args):
    if event == 'open' and isinstance(args[0], (str, bytes)):
        if pathlib.Path(os.fsdecode(args[0])).resolve() == forbidden:
            raise RuntimeError('prohibited source record access')
sys.addaudithook(audit)
sys.argv = ['replay_draft_quality_policy', *sys.argv[2:]]
runpy.run_module('backend.scripts.replay_draft_quality_policy', run_name='__main__')
"""
    result = subprocess.run(
        [sys.executable, "-c", guard, str(forbidden), "--preflight",
         "--manifest", str(tmp_path / "manifest.json"), "--manifest-sha256", reference["sha256"],
         "--output", "report.json"], cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    report = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert report["verification"]["source_evidence_bytes_checked"] is False
    assert forbidden.read_bytes() == b"SYNTHETIC_DO_NOT_OPEN"


def test_scenario_preflight_refuses_to_overwrite_charter_input(tmp_path):
    manifest, _, _ = scenario_bundle(tmp_path)
    before = (tmp_path / "charter.json").read_bytes()
    result, _ = run_replay(tmp_path, manifest, output="charter.json", preflight=True)
    assert result.returncode == 1
    assert json.loads(result.stdout)["failure"]["code"] == "report_output_unavailable"
    assert (tmp_path / "charter.json").read_bytes() == before


def test_public_replay_reports_worked_match_metrics_without_approving_synthetic_evidence(tmp_path):
    manifest, _, _, _ = bundle(tmp_path)
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 0, result.stderr or result.stdout
    verification = report["verification"]
    assert verification["kind"] == "recommendation_quality_policy_report"
    assert verification["status"] == "evaluated"
    assert verification["metric_checks_passed"] is True
    assert verification["metrics"]["candidate"]["match_count"] == 4
    assert verification["metrics"]["candidate"]["judged_precision"] == 1.0
    assert verification["metrics"]["candidate"]["certified_precision"] == 1.0
    assert verification["metrics"]["candidate"]["judgment_coverage"] == 1.0
    assert verification["metrics"]["incumbent"]["judged_precision"] == 0.0
    assert verification["comparison"]["paired_match_difference"] == 1.0
    assert verification["comparison"]["lower_bound"] == 1.0
    assert verification["release_gate"]["enabled"] is False
    assert "synthetic_evidence" in verification["release_gate"]["reasons"]
    assert "policy_not_approved" in verification["release_gate"]["reasons"]
    assert verification["activation"] == "not_attempted"
    assert report["run"]["entry_point"] == "cli_replay"

def test_invalid_identity_selection_is_rejected_before_benchmark_payload_access(tmp_path):
    manifest, _, _, _ = bundle(tmp_path)
    manifest["selection"][1] = manifest["selection"][0].copy()
    manifest["artifacts"]["benchmark"]["sha256"] = "0" * 64
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 1
    assert report["verification"]["failure"]["code"] == "selection_mismatch"

def approval(root, manifest, **changes):
    record = {
        "schema_version": 1, "kind": "recommendation_quality_policy_approval", "status": "approved",
        "policy_sha256": manifest["artifacts"]["policy"]["sha256"],
        "benchmark_sha256": manifest["artifacts"]["benchmark"]["sha256"],
        "approved_on": "2000-01-01", "reference": "synthetic record only; no actual approval",
        "independent_evidence_verified": True,
    }
    record.update(changes)
    manifest["artifacts"]["approval"] = artifact(root, "approval.json", record)


def test_malformed_approval_is_rejected_without_echoing_private_fields(tmp_path):
    manifest, _, _, _ = bundle(tmp_path)
    approval(tmp_path, manifest, reference=["PRIVATE_APPROVAL_MARKER"])
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 1
    assert report["verification"]["failure"]["code"] == "approval_invalid"
    assert "PRIVATE_APPROVAL_MARKER" not in json.dumps(report) + result.stdout + result.stderr

def replace_inputs(root, manifest, policy, benchmark, replay):
    manifest["artifacts"]["policy"] = artifact(root, "policy.json", policy)
    manifest["artifacts"]["benchmark"] = artifact(root, "benchmark.json", benchmark)
    replay["policy_sha256"] = manifest["artifacts"]["policy"]["sha256"]
    replay["benchmark_sha256"] = manifest["artifacts"]["benchmark"]["sha256"]
    manifest["artifacts"]["replay"] = artifact(root, "replay.json", replay)


def test_review_dates_after_results_are_rejected_without_inventing_timestamps(tmp_path):
    manifest, policy, benchmark, replay = bundle(tmp_path)
    benchmark["cases"][0]["reviewed_on"] = "2000-01-03"
    replace_inputs(tmp_path, manifest, policy, benchmark, replay)
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 1
    assert report["verification"]["failure"]["code"] == "chronology_mismatch"

def test_report_versions_metric_denominators_and_bootstrap_assumptions(tmp_path):
    manifest, _, _, _ = bundle(tmp_path)
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 0
    verification = report["verification"]
    assert verification["metric_version"] == "match_certified_option_precision_v1"
    assert verification["pair_scoring"] == "unordered_exact_option_v1"
    assert verification["metric_denominators"]["certified_precision"] == (
        "equal_weight_match_rates_over_frozen_expected_option_slots")
    assert verification["metric_denominators"]["judged_precision"] == "acceptable_plus_unacceptable_emitted_options"
    assert verification["statistical_assumptions"]["resampling_unit"] == "independent_match"
    assert verification["statistical_assumptions"]["within_match_dependence"] == "preserved"
    assert verification["source_evidence_bytes_checked"] is False

def test_unjudged_options_and_abstention_keep_fixed_denominators(tmp_path):
    manifest, policy, benchmark, replay = bundle(tmp_path)
    for case in benchmark["cases"]:
        case["eligible_heroes"].append("Gamma")
    replay["cases"][1]["candidate"] = [["Gamma"]]
    replay["cases"][2]["candidate"] = []
    replay["cases"][3]["candidate"] = [["Beta"]]
    replace_inputs(tmp_path, manifest, policy, benchmark, replay)
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 0
    metrics = report["verification"]["metrics"]["candidate"]
    assert metrics["acceptable"] == 1
    assert metrics["unacceptable"] == 1
    assert metrics["unjudged"] == 1
    assert metrics["judged_precision"] == 0.5
    assert metrics["judgment_coverage"] == 2 / 3
    assert metrics["response_coverage"] == 0.75
    assert metrics["certified_precision"] == 0.25
    assert metrics["expected"] == 4
    assert metrics["abstained_cases"] == 1
    assert report["verification"]["metric_checks_passed"] is False


def test_pair_judgments_are_unordered_exact_options(tmp_path):
    manifest, policy, benchmark, replay = bundle(tmp_path)
    for case in benchmark["cases"]:
        case.update(stage="R1,R2", side="red", eligible_heroes=["Alpha", "Beta", "Gamma"])
        case["options"] = [
            {"heroes": ["Alpha", "Beta"], "judgment": "acceptable", "composition": "pass"},
            {"heroes": ["Beta", "Gamma"], "judgment": "unacceptable", "composition": "pass"},
        ]
    policy["required_strata"]["stage"] = ["R1,R2"]
    policy["required_strata"]["side"] = ["red"]
    for row in replay["cases"]:
        row.update(candidate=[["Beta", "Alpha"]], incumbent=[["Gamma", "Beta"]])
    replace_inputs(tmp_path, manifest, policy, benchmark, replay)
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 0
    assert report["verification"]["metrics"]["candidate"]["acceptable"] == 4
    assert report["verification"]["metrics"]["candidate"]["illegal"] == 0
    assert report["verification"]["strata"]["stage"]["R1,R2"]["metrics"]["candidate"]["match_count"] == 4


def test_unapproved_real_envelope_does_not_open_candidate_results(tmp_path):
    # This is a synthetic guard test shaped as a real-input envelope, not actual expert evidence.
    manifest, policy, benchmark, replay = bundle(tmp_path)
    manifest["synthetic"] = benchmark["synthetic"] = replay["synthetic"] = False
    replace_inputs(tmp_path, manifest, policy, benchmark, replay)
    (tmp_path / "replay.json").write_bytes(b"PRIVATE_RESULT_MARKER")
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 0
    assert report["verification"]["status"] == "disabled"
    assert report["verification"]["replay_bytes_checked"] is False
    assert "policy_not_approved" in report["verification"]["release_gate"]["reasons"]
    assert "metrics" not in report["verification"]
    assert "PRIVATE_RESULT_MARKER" not in json.dumps(report) + result.stdout + result.stderr


def test_proposal_assisted_evidence_is_disclosed_and_cannot_be_independent_gold(tmp_path):
    manifest, policy, benchmark, replay = bundle(tmp_path)
    manifest["synthetic"] = benchmark["synthetic"] = replay["synthetic"] = False
    for case in benchmark["cases"]:
        case["review_provenance"] = "proposal_assisted"
    replace_inputs(tmp_path, manifest, policy, benchmark, replay)
    approval(tmp_path, manifest)
    (tmp_path / "replay.json").write_bytes(b"PRIVATE_RESULT_MARKER")
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 0
    verification = report["verification"]
    assert verification["replay_bytes_checked"] is False
    assert verification["declared_review_provenance"] == {
        "independent": 0, "proposal_assisted": 4, "unreviewed": 0}
    assert "missing_independent_expert_evidence" in verification["release_gate"]["reasons"]


def test_missing_numerical_policy_is_explicitly_disabled_before_payload_evaluation(tmp_path):
    manifest, policy, benchmark, replay = bundle(tmp_path)
    policy.pop("min_matches")
    replace_inputs(tmp_path, manifest, policy, benchmark, replay)
    manifest["artifacts"]["benchmark"]["sha256"] = "0" * 64
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 0
    verification = report["verification"]
    assert verification["status"] == "disabled"
    assert verification["missing_policy_fields"] == ["min_matches"]
    assert verification["release_gate"]["reasons"] == ["numerical_policy_incomplete"]
    assert verification["replay_bytes_checked"] is False


def test_multiple_positions_from_one_match_do_not_inflate_independent_sample_count(tmp_path):
    manifest, policy, benchmark, replay = bundle(tmp_path)
    for identity in manifest["selection"]:
        identity["match_id"] = "synthetic-shared-match"
    for case in benchmark["cases"]:
        case["match_id"] = "synthetic-shared-match"
    replace_inputs(tmp_path, manifest, policy, benchmark, replay)
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 0
    verification = report["verification"]
    assert verification["metrics"]["candidate"]["match_count"] == 1
    assert "insufficient_independent_matches" in verification["metric_failures"]
    assert verification["release_gate"]["enabled"] is False


def test_interval_width_disables_an_imprecise_small_replay(tmp_path):
    manifest, policy, benchmark, replay = bundle(tmp_path)
    replay["cases"][2]["candidate"] = [["Beta"]]
    replay["cases"][3]["candidate"] = [["Beta"]]
    replace_inputs(tmp_path, manifest, policy, benchmark, replay)
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 0
    verification = report["verification"]
    assert verification["metrics"]["candidate"]["precision_interval"]["interval_width"] > 0.1
    assert "uncertainty_too_wide" in verification["metric_failures"]


def test_legality_and_composition_failures_are_distinct_from_expert_judgments(tmp_path):
    manifest, policy, benchmark, replay = bundle(tmp_path)
    for case in benchmark["cases"]:
        case["unavailable_heroes"] = ["Beta"]
        case["options"][1]["composition"] = "fail"
    for row in replay["cases"]:
        row["candidate"] = [["Beta"]]
        row["incumbent"] = [["Alpha"]]
    replace_inputs(tmp_path, manifest, policy, benchmark, replay)
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 0
    metrics = report["verification"]["metrics"]["candidate"]
    assert metrics["illegal"] == 4
    assert metrics["composition_fail"] == 4
    assert metrics["unacceptable"] == 4
    assert report["verification"]["release_gate"]["enabled"] is False


@pytest.mark.parametrize("change,code", [
    ("tamper", "input_integrity_mismatch"),
    ("path", "unsafe_path"),
    ("kind", "policy_kind_mismatch"),
    ("lineage", "replay_lineage_mismatch"),
])
def test_tampered_mismatched_or_wrong_kind_inputs_fail_closed(tmp_path, change, code):
    manifest, policy, benchmark, replay = bundle(tmp_path)
    if change == "tamper":
        (tmp_path / "policy.json").write_bytes(b"PRIVATE_TAMPER_MARKER")
    elif change == "path":
        manifest["artifacts"]["policy"]["path"] = "../outside-private-policy.json"
    elif change == "kind":
        policy["kind"] = "reconstruction_qualification_policy"
        replace_inputs(tmp_path, manifest, policy, benchmark, replay)
    else:
        replay["policy_sha256"] = "0" * 64
        manifest["artifacts"]["replay"] = artifact(tmp_path, "replay.json", replay)
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 1
    assert report["verification"]["failure"]["code"] == code
    assert report["verification"]["release_gate"]["enabled"] is False
    visible = json.dumps(report) + result.stdout + result.stderr
    assert "PRIVATE_TAMPER_MARKER" not in visible
    assert str(tmp_path) not in visible
    assert "Traceback" not in visible


def test_private_path_cannot_be_echoed_as_a_policy_version(tmp_path):
    manifest, policy, benchmark, replay = bundle(tmp_path)
    policy["version"] = "C:/private/PRIVATE_VERSION_MARKER"
    replace_inputs(tmp_path, manifest, policy, benchmark, replay)
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 1
    assert "PRIVATE_VERSION_MARKER" not in json.dumps(report) + result.stdout + result.stderr


def test_repeated_replay_is_stable_and_existing_report_is_never_overwritten(tmp_path):
    manifest, _, _, _ = bundle(tmp_path)
    first_result, first = run_replay(tmp_path, manifest, "first.json")
    second_result, second = run_replay(tmp_path, manifest, "second.json")
    assert first_result.returncode == second_result.returncode == 0
    assert first["verification"] == second["verification"]
    assert first["verification_sha256"] == second["verification_sha256"]
    assert first["run"]["run_id"] != second["run"]["run_id"]
    original = (tmp_path / "first.json").read_bytes()
    collision, _ = run_replay(tmp_path, manifest, "first.json")
    assert collision.returncode == 1
    assert (tmp_path / "first.json").read_bytes() == original
    assert json.loads(collision.stdout)["failure"]["code"] == "report_output_unavailable"

def test_missing_predeclared_stratum_disables_policy_readiness(tmp_path):
    manifest, policy, benchmark, replay = bundle(tmp_path)
    policy["required_strata"]["stage"].append("R5")
    replace_inputs(tmp_path, manifest, policy, benchmark, replay)
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 0
    verification = report["verification"]
    assert "missing_required_stratum" in verification["metric_failures"]
    assert verification["strata"]["stage"]["R5"]["failures"] == ["missing_required_stratum"]
    assert verification["release_gate"]["enabled"] is False

@pytest.mark.parametrize("responding_cases", [0, 1])
def test_empty_or_selectively_emitted_output_cannot_manufacture_precision(tmp_path, responding_cases):
    manifest, policy, benchmark, replay = bundle(tmp_path)
    for row in replay["cases"][responding_cases:]:
        row["candidate"] = []
    replace_inputs(tmp_path, manifest, policy, benchmark, replay)
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 0
    metrics = report["verification"]["metrics"]["candidate"]
    assert metrics["judged_precision"] == (1.0 if responding_cases else None)
    assert metrics["certified_precision"] == responding_cases / 4
    assert metrics["expected"] == 4
    assert report["verification"]["metric_checks_passed"] is False


def test_partial_top_k_is_not_treated_as_complete_output(tmp_path):
    manifest, policy, benchmark, replay = bundle(tmp_path)
    policy["top_k"] = 2
    replace_inputs(tmp_path, manifest, policy, benchmark, replay)
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 0
    metrics = report["verification"]["metrics"]["candidate"]
    assert metrics["expected"] == 8
    assert metrics["emitted"] == 4
    assert metrics["partial"] == 4
    assert report["verification"]["metric_checks_passed"] is False


def test_disclosed_prior_exposure_disables_before_result_payload_access(tmp_path):
    manifest, policy, benchmark, replay = bundle(tmp_path)
    manifest["synthetic"] = benchmark["synthetic"] = replay["synthetic"] = False
    manifest["freeze"]["earlier_result_exposure"] = "disclosed"
    replace_inputs(tmp_path, manifest, policy, benchmark, replay)
    approval(tmp_path, manifest)
    (tmp_path / "replay.json").write_bytes(b"PRIVATE_RESULT_MARKER")
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 0
    verification = report["verification"]
    assert verification["replay_bytes_checked"] is False
    assert "result_exposure_or_unfrozen_evidence" in verification["release_gate"]["reasons"]

def test_malformed_freeze_metadata_produces_a_safe_rejection_report(tmp_path):
    manifest, _, _, _ = bundle(tmp_path)
    manifest["freeze"] = ["PRIVATE_FREEZE_MARKER"]
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 1
    assert report is not None
    assert report["verification"]["failure"]["code"] == "freeze_invalid"
    assert "PRIVATE_FREEZE_MARKER" not in json.dumps(report) + result.stdout + result.stderr
    assert "Traceback" not in result.stderr

def test_primary_certified_precision_weights_matches_equally(tmp_path):
    manifest, policy, benchmark, replay = bundle(tmp_path)
    template = benchmark["cases"][0]
    benchmark["cases"] = [
        {**template, "case_id": f"synthetic-unequal-{i}",
         "match_id": "synthetic-ten-position-match" if i < 10 else "synthetic-one-position-match"}
        for i in range(11)
    ]
    manifest["selection"] = [{"case_id": case["case_id"], "match_id": case["match_id"]}
                             for case in benchmark["cases"]]
    replay["cases"] = [
        {"case_id": case["case_id"], "candidate": [["Alpha" if i < 10 else "Beta"]],
         "incumbent": [["Beta"]]}
        for i, case in enumerate(benchmark["cases"])
    ]
    policy.update(min_matches=2, min_matches_per_stratum=2, precision_target=0.75, max_interval_width=1.0)
    replace_inputs(tmp_path, manifest, policy, benchmark, replay)
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 0
    verification = report["verification"]
    metrics = verification["metrics"]["candidate"]
    assert metrics["case_count"] == 11
    assert metrics["match_count"] == 2
    assert metrics["acceptable"] == 10
    assert metrics["certified_precision"] == 0.5
    assert metrics["precision_interval"]["mean"] == metrics["certified_precision"]
    assert "precision_below_target" in verification["metric_failures"]
    assert verification["release_gate"]["enabled"] is False


@pytest.mark.parametrize("malformation,code", [
    ("huge_integer", "policy_invalid"),
    ("deep_json", "json_nesting_exceeded"),
])
def test_extreme_json_inputs_have_safe_structured_rejections(tmp_path, malformation, code):
    manifest, policy, benchmark, replay = bundle(tmp_path)
    if malformation == "huge_integer":
        policy["precision_target"] = 10**400
        replace_inputs(tmp_path, manifest, policy, benchmark, replay)
    else:
        raw = ("[" * 20000 + "0" + "]" * 20000).encode("utf-8")
        (tmp_path / "policy.json").write_bytes(raw)
        manifest["artifacts"]["policy"]["sha256"] = hashlib.sha256(raw).hexdigest()
    result, report = run_replay(tmp_path, manifest)
    assert result.returncode == 1
    assert report is not None
    assert report["verification"]["status"] == "rejected"
    assert report["verification"]["failure"]["code"] == code
    assert report["verification"]["release_gate"]["enabled"] is False
    assert "Traceback" not in result.stderr
    assert str(tmp_path) not in json.dumps(report) + result.stdout + result.stderr
    assert str(ROOT) not in json.dumps(report) + result.stdout + result.stderr


@pytest.mark.parametrize("boundary", ["artifact", "manifest", "output"])
def test_path_resolution_loops_have_safe_public_rejections(tmp_path, boundary):
    loop = tmp_path / "synthetic-loop"
    try:
        loop.symlink_to(loop.name, target_is_directory=True)
    except (OSError, NotImplementedError):
        if sys.platform != "win32":
            pytest.skip("This filesystem does not support test symlinks")
        junction = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(loop), str(loop)],
            capture_output=True, text=True, check=False,
        )
        if junction.returncode:
            pytest.skip("This filesystem does not support test links")

    manifest, _, _, _ = bundle(tmp_path)
    if boundary == "artifact":
        manifest["artifacts"]["policy"]["path"] = "synthetic-loop/policy.json"
    reference = artifact(tmp_path, "manifest.json", manifest)
    manifest_path = loop / "manifest.json" if boundary == "manifest" else tmp_path / "manifest.json"
    output = "synthetic-loop/report.json" if boundary == "output" else "report.json"
    result = subprocess.run(
        [sys.executable, "-m", "backend.scripts.replay_draft_quality_policy",
         "--manifest", str(manifest_path), "--manifest-sha256", reference["sha256"], "--output", output],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 1
    report_path = tmp_path / "report.json"
    if boundary == "artifact":
        assert report_path.exists()
        rejection = json.loads(report_path.read_text(encoding="utf-8"))["verification"]
        assert rejection["failure"]["code"] == "path_resolution_failed"
    else:
        rejection = json.loads(result.stdout)
        expected = "path_resolution_failed" if boundary == "manifest" else "report_output_unavailable"
        assert rejection["failure"]["code"] == expected
    visible = json.dumps(rejection) + result.stdout + result.stderr
    assert rejection["status"] == "rejected"
    assert "Traceback" not in visible
    assert str(tmp_path) not in visible
    assert str(ROOT) not in visible
