"""Bound custodian projection supervisor; approval identity remains external."""

from __future__ import annotations

import json
from pathlib import Path
import re
from datetime import datetime
import subprocess
import tempfile
import os
import shutil
import sys

from backend.scripts import prove_exporter_isolation as runtime

from backend.scripts import export_custodian_identities as identities

ROOT = Path(__file__).resolve().parents[2]
ARTIFACTS = ("exclusions.json", "candidates.json", "receipt.json")
MODES = {"partial_quarantine", "accepted_contract"}
WORKER_FAILURE_CODES = {
    "worker_boundary_observation_failed", "runtime_binding_mismatch", "code_binding_mismatch",
    "source_shape_mismatch", "invalid_identifier", "input_too_large", "output_too_large",
    "duplicate_json_key", "invalid_json_constant", "invalid_document", "execution_input_or_output_invalid",
}
SUPERVISOR_FAILURE_PHASES = {
    "supervisor_bindings", "supervisor_runtime_setup", "supervisor_staging", "supervisor_projection",
    "supervisor_metadata_validation", "supervisor_publication", "supervisor_cleanup",
}


class SupervisorFailure(identities.ExportError):
    """Keep unexpected supervisor errors opaque while identifying a fixed operation."""

    def __init__(self, phase):
        super().__init__("execution_input_or_output_invalid")
        self.diagnostics = {"failure_phase": phase if phase in SUPERVISOR_FAILURE_PHASES else "unavailable_or_unrecognized"}


class ProjectionFailure(identities.ExportError):
    """Release fixed diagnostics only; the child response may contain source data."""

    def __init__(self, observed):
        super().__init__("restricted_projection_failed")
        codes = observed.get("failure_codes")
        code = codes[0] if isinstance(codes, list) and len(codes) == 1 else None
        self.diagnostics = {"failure_phase": "restricted_projection", "worker_failure_code": (
            code if isinstance(code, str) and code in WORKER_FAILURE_CODES else "unavailable_or_unrecognized")}


def authorization(path, expected):
    try:
        identities.hash_value(expected)
        value = identities.read_json(Path(path), expected)[0]
        identities.require(identities.digest(identities.encoded(value)) == expected, "noncanonical_authorization")
        return value
    except (OSError, ValueError, TypeError):
        raise identities.ExportError("authorization_unavailable_or_unbound") from None


def accepted_coverage(value, mapping):
    extra = ("revisions",) if isinstance(value, dict) and "revisions" in value else ()
    identities.fields(value, ("schema_version", "kind", "record_id", "contract_sha256", "coverage",
                              "accepted_at", "recorded_at", "provenance", *extra))
    identities.require(type(value["schema_version"]) is int and value["schema_version"] == 1
                       and value["kind"] == "custodian_coverage_acceptance",
                       "invalid_coverage_acceptance")
    identities.identifier(value["record_id"])
    identities.require(value["coverage"] == "comprehensive" and
                       value["contract_sha256"] == identities.digest(identities.encoded(mapping["contract"])),
                       "coverage_acceptance_mismatch")
    identities.require(value["provenance"] in ("external_record", "user_relayed_verbal"), "invalid_coverage_acceptance")
    for key in ("accepted_at", "recorded_at"):
        if value[key] is not None:
            identities.require(datetime.fromisoformat(value[key]).tzinfo is not None, "invalid_coverage_acceptance")
    revisions = value.get("revisions", [])
    identities.require(isinstance(revisions, list), "invalid_authority_revisions")
    seen_revisions, seen_records = set(), set()
    for revision in revisions:
        identities.fields(revision, ("previous_authority_sha256", "previous_contract_sha256", "authority_revision", "resolutions"))
        for key in ("previous_authority_sha256", "previous_contract_sha256"):
            identities.hash_value(revision[key])
        identities.identifier(revision["authority_revision"])
        identities.require(revision["authority_revision"] not in seen_revisions, "ambiguous_authority_revision")
        seen_revisions.add(revision["authority_revision"])
        identities.require(isinstance(revision["resolutions"], list), "invalid_authority_resolutions")
        for resolution in revision["resolutions"]:
            identities.fields(resolution, ("record_sha256",))
            identities.hash_value(resolution["record_sha256"])
            identities.require(resolution["record_sha256"] not in seen_records, "ambiguous_authority_resolution")
            seen_records.add(resolution["record_sha256"])


def unknown_assertions(record):
    value = record["assertions"]
    return "unknown" in (value["reservation"], value["reason"], value["lineage"]) or "unknown" in value["exposure"]


def revision_continuity(mapping, previous, acceptance):
    old = previous["exclusions.json"]["envelope"]
    prior_acceptance = old.get("execution", {}).get("coverage_acceptance") or {}
    prior_revisions = {identities.encoded(item) for item in prior_acceptance.get("revisions", [])}
    revisions = (acceptance or {}).get("revisions", [])
    identities.require(prior_revisions <= {identities.encoded(item) for item in revisions}, "resolution_history_removed")
    added = [item for item in revisions if identities.encoded(item) not in prior_revisions]
    identities.require(len(added) <= 1, "ambiguous_authority_revision")
    if mapping["contract"] != old["contract"]:
        identities.require(bool(added), "contract_changed_requires_acceptance")
    prior_records = {identities.digest(identities.encoded(row)): row for name in ("exclusions.json", "candidates.json")
                     for row in previous[name]["records"]}
    for revision in added:
        identities.require(revision["previous_authority_sha256"] == mapping["previous_authority_sha256"] and
                           revision["previous_authority_sha256"] == previous["receipt.json"]["sha256"]["exclusions.json"] and
                           revision["previous_contract_sha256"] == identities.digest(identities.encoded(old["contract"])) and
                           revision["authority_revision"] == mapping["authority_revision"], "authority_revision_predecessor_mismatch")
        for resolution in revision["resolutions"]:
            old_record = prior_records.get(resolution["record_sha256"])
            identities.require(old_record is not None, "resolution_record_not_in_predecessor")
            identities.require(unknown_assertions(old_record), "resolution_has_no_unknown_assertions")
    identities.continuity(mapping, previous, contract_acceptance=acceptance)


def effective_documents(documents, execution):
    """Remove resolved uncertainty from the view, never from the retained history."""
    names = ("exclusions.json", "candidates.json")
    all_records = [row for name in names for row in documents[name]["records"]]
    by_hash = {}
    for name in names:
        for row in documents[name]["records"]:
            by_hash.setdefault(identities.digest(identities.encoded(row)), []).append((name, row))
    resolved = set()
    identity = ("namespace", "game_id", "match_id", "layout_id", "source_id")
    for revision in (execution["coverage_acceptance"] or {}).get("revisions", []):
        for resolution in revision["resolutions"]:
            number = resolution["record_sha256"]
            historical = by_hash.get(number, [])
            identities.require(len(historical) == 1, "invalid_historical_resolution")
            name, old = historical[0]
            identities.require(unknown_assertions(old), "invalid_historical_resolution")
            replacements = [row for row in documents[name]["records"] if row["authority_revision"] == revision["authority_revision"]
                            and all(row[key] == old[key] for key in identity)]
            identities.require(len(replacements) == 1 and old["authority_revision"] != revision["authority_revision"],
                               "ambiguous_resolution_replacement")
            current = replacements[0]
            identities.require(not unknown_assertions(current), "unresolved_authority_resolution")
            before, after = old["assertions"], current["assertions"]
            if before["reservation"] in ("protected", "reserved"):
                allowed = {"protected"} if before["reservation"] == "protected" else {"reserved", "protected"}
                identities.require(after["reservation"] in allowed and after["reason"] in {
                    "reserved_evaluation", "retired_holdout"}, "resolution_weakens_known_restrictions")
            known_exposure = set(before["exposure"]) - {"unknown", "none_declared"}
            identities.require(known_exposure <= set(after["exposure"]), "resolution_weakens_known_restrictions")
            if before["reason"] in ("reserved_evaluation", "retired_holdout"):
                identities.require(after["reason"] == before["reason"], "resolution_weakens_known_restrictions")
            if before["lineage"] in ("retired", "successor"):
                identities.require(after["lineage"] == before["lineage"], "resolution_weakens_known_restrictions")
            for key in ("aliases", "predecessors", "successors"):
                identities.require({identities.encoded(item) for item in before[key]} <=
                                   {identities.encoded(item) for item in after[key]}, "resolution_weakens_known_restrictions")
            resolved.add(number)
    effective = {name: {**documents[name], "records": [row for row in documents[name]["records"]
                  if identities.digest(identities.encoded(row)) not in resolved]} for name in names}
    return effective, len(resolved), len(all_records)


def metadata_path(value):
    identities.require(isinstance(value, str), "invalid_metadata_path")
    path = Path(value)
    identities.require(path.is_absolute() and ".." not in path.parts, "invalid_metadata_path")
    for component in (path, *path.parents):
        identities.require(not component.is_symlink() and not component.is_junction(), "linked_path")
    return path


def packet(args, *, worker=False):
    record = authorization(args.authorization, args.authorization_sha256)
    identities.fields(record, ("schema_version", "kind", "record_id", "basis", "package_sha256",
                               "source_map_sha256", "mode", "coverage_acceptance_sha256"))
    identities.require(type(record["schema_version"]) is int and record["schema_version"] == 1
                       and record["kind"] == "custodian_execution_authorization", "invalid_authorization_record")
    identities.identifier(record["record_id"])
    identities.require(record["basis"] in ("fictional_fixture", "external_operator"), "invalid_authorization_basis")
    for key in ("package_sha256", "source_map_sha256"):
        identities.hash_value(record[key])
    package, package_hash = identities.read_json(Path(args.package), record["package_sha256"])
    identities.require(identities.digest(identities.encoded(package)) == package_hash, "noncanonical_execution_package")
    identities.fields(package, ("schema_version", "kind", "mode", "source_root", "source_map", "mounts",
                                "code_revision", "code_sha256", "image_id", "output_root", "output",
                                "previous_bundle", "coverage_acceptance"))
    identities.require(type(package["schema_version"]) is int and package["schema_version"] == 1
                       and package["kind"] == "custodian_execution_package", "invalid_execution_package")
    identities.require(package["mode"] in MODES and package["mode"] == record["mode"], "execution_mode_mismatch")
    identities.fields(package["source_map"], ("path", "sha256"))
    identities.require(package["source_map"]["sha256"] == record["source_map_sha256"], "source_map_binding_mismatch")
    map_path = Path("/meta/map.json") if worker else metadata_path(package["source_map"]["path"])
    mapping, mapping_hash = identities.read_json(map_path, record["source_map_sha256"])
    identities.source_map(mapping, origin="real")
    identities.require(len(mapping["sources"]) <= 64, "too_many_sources")
    identities.require(isinstance(package["code_revision"], str)
                       and re.fullmatch(r"[a-f0-9]{40}", package["code_revision"]), "invalid_code_revision")
    identities.require(isinstance(package["code_sha256"], dict) and bool(package["code_sha256"]), "invalid_code_binding")
    for name, value in package["code_sha256"].items():
        identities.require(isinstance(name, str) and name.startswith("backend/") and ".." not in name
                           and "\\" not in name and name.endswith(".py"), "invalid_code_binding")
        identities.hash_value(value)
    identities.require(isinstance(package["image_id"], str)
                       and re.fullmatch(r"sha256:[a-f0-9]{64}", package["image_id"]), "invalid_image_binding")
    expected_mounts = [{"source_id": source["source_id"], "path": source["path"], "sha256": source["sha256"],
                        "target": f"/sources/source-{index:03}.json"} for index, source in enumerate(mapping["sources"])]
    identities.require(package["mounts"] == expected_mounts, "source_mount_binding_mismatch")
    if package["mode"] == "partial_quarantine":
        identities.require(package["coverage_acceptance"] is None and record["coverage_acceptance_sha256"] is None,
                           "quarantine_cannot_claim_coverage_acceptance")
        identities.require(all(source["kind"] in ("experimental_holdout", "consistency_selection")
                               for source in mapping["sources"]), "authority_bootstrap_only")
        acceptance = None
    else:
        identities.require(isinstance(package["coverage_acceptance"], dict), "coverage_acceptance_required")
        identities.fields(package["coverage_acceptance"], ("path", "sha256"))
        identities.require(package["coverage_acceptance"]["sha256"] == record["coverage_acceptance_sha256"],
                           "coverage_acceptance_binding_mismatch")
        acceptance_path = Path("/meta/coverage.json") if worker else metadata_path(package["coverage_acceptance"]["path"])
        acceptance, _ = identities.read_json(acceptance_path, record["coverage_acceptance_sha256"])
        identities.require(identities.digest(identities.encoded(acceptance)) == record["coverage_acceptance_sha256"],
                           "noncanonical_coverage_acceptance")
        accepted_coverage(acceptance, mapping)
    for key in ("source_root", "output_root"):
        identities.require(isinstance(package[key], str) and Path(package[key]).is_absolute()
                           and ".." not in Path(package[key]).parts and "," not in package[key]
                           and not any(character in package[key] for character in "\r\n"), "invalid_approved_root")
    source_root = identities.root_path("/sources" if worker else package["source_root"])
    identities.require(source_root != Path(source_root.anchor), "overbroad_source_root")
    paths = ([Path(mount["target"]) for mount in package["mounts"]] if worker else
             [identities.bounded_path(source_root, source["path"]) for source in mapping["sources"]])
    identities.require(all("," not in str(path) and not any(character in str(path) for character in "\r\n")
                           for path in paths), "invalid_mount_path")
    identities.require(len(set(paths)) == len(paths), "duplicate_source_path")
    output_root = identities.root_path("/output" if worker else package["output_root"])
    target = identities.bounded_path(output_root, "bundle" if worker else package["output"])
    identities.require(not target.exists() and target.parent.is_dir(), "output_already_exists_or_parent_missing")
    return package, package_hash, record, mapping, mapping_hash, acceptance, paths, target


def execution_context(package_hash, record, record_hash, acceptance, runtime_hash, *, scope):
    return {"schema_version": 1, "kind": "custodian_execution_provenance", "package_sha256": package_hash,
            "authorization_sha256": record_hash, "authorization": record, "coverage_acceptance": acceptance,
            "runtime_configuration_sha256": runtime_hash, "runtime_scope": scope, "mode": record["mode"]}


def project_files(package, mapping, mapping_hash, paths, execution, *, previous_directory=None):
    previous = None
    if package["previous_bundle"] is not None:
        previous = previous_bundle(package["previous_bundle"], directory=previous_directory)
        revision_continuity(mapping, previous, execution["coverage_acceptance"])
    else:
        identities.require(mapping["previous_authority_sha256"] is None, "previous_export_required")
    exclusions, candidates = [], []
    for source, path in zip(mapping["sources"], paths):
        payload, _ = identities.read_json(path, source["sha256"])
        rows = identities.project(source, payload, mapping["authority_revision"])
        (candidates if source["kind"] in ("raw_tournament", "experimental_candidates") else exclusions).extend(rows)
    if previous:
        exclusions = previous["exclusions.json"]["records"] + exclusions
        candidates = previous["candidates.json"]["records"] + candidates
    effective_documents({"exclusions.json": {"records": exclusions}, "candidates.json": {"records": candidates}}, execution)
    artifacts = identities.projection_artifacts(mapping, mapping_hash, exclusions, candidates, execution=execution)
    artifacts["execution.json"] = identities.encoded(execution)
    return artifacts


def checked_execution(value, expected):
    identities.fields(value, ("schema_version", "kind", "package_sha256", "authorization_sha256", "authorization",
                              "coverage_acceptance", "runtime_configuration_sha256", "runtime_scope", "mode"))
    identities.require(type(value["schema_version"]) is int and value["schema_version"] == 1
                       and value["kind"] == "custodian_execution_provenance",
                       "invalid_execution_provenance")
    record = value["authorization"]
    identities.require(value["authorization_sha256"] == expected and
                       identities.digest(identities.encoded(record)) == expected, "execution_authorization_binding_mismatch")
    identities.fields(record, ("schema_version", "kind", "record_id", "basis", "package_sha256",
                               "source_map_sha256", "mode", "coverage_acceptance_sha256"))
    identities.require(type(record["schema_version"]) is int and record["schema_version"] == 1
                       and record["kind"] == "custodian_execution_authorization"
                       and record["basis"] in ("fictional_fixture", "external_operator"), "invalid_authorization_record")
    identities.identifier(record["record_id"])
    identities.require(value["mode"] == record["mode"] and value["mode"] in MODES
                       and value["package_sha256"] == record["package_sha256"], "execution_provenance_mismatch")
    for number in (value["package_sha256"], value["runtime_configuration_sha256"], record["source_map_sha256"]):
        identities.hash_value(number)
    identities.require(value["runtime_scope"] in ("fixture_observation", "supervised_container"), "invalid_runtime_scope")
    identities.require(value["runtime_scope"] != "fixture_observation" or record["basis"] == "fictional_fixture",
                       "fixture_observation_only")
    if value["mode"] == "partial_quarantine":
        identities.require(value["coverage_acceptance"] is None and record["coverage_acceptance_sha256"] is None,
                           "quarantine_cannot_claim_coverage_acceptance")
    else:
        identities.require(identities.digest(identities.encoded(value["coverage_acceptance"])) ==
                           record["coverage_acceptance_sha256"], "coverage_acceptance_binding_mismatch")
    return value


def released_documents(root, bundle, expected, receipt_expected):
    identities.hash_value(receipt_expected)
    identities.read_json(identities.bounded_path(root, f"{bundle}/receipt.json"), receipt_expected)
    execution, _ = identities.read_json(identities.bounded_path(root, f"{bundle}/execution.json"))
    checked_execution(execution, expected)
    documents, _ = identities.load_bundle(root, bundle, execution=execution)
    envelope = documents["exclusions.json"]["envelope"]
    identities.require(envelope["source_map_sha256"] == execution["authorization"]["source_map_sha256"],
                       "source_map_binding_mismatch")
    if execution["coverage_acceptance"] is not None:
        accepted_coverage(execution["coverage_acceptance"], {"contract": envelope["contract"]})
    return documents, execution


def previous_bundle(specification, *, directory=None):
    identities.fields(specification, ("path", "receipt_sha256", "authorization_sha256"))
    path = Path(directory) if directory is not None else metadata_path(specification["path"])
    root = identities.root_path(path.parent)
    identities.read_json(identities.bounded_path(root, f"{path.name}/receipt.json"), specification["receipt_sha256"])
    return released_documents(root, path.name, specification["authorization_sha256"], specification["receipt_sha256"])[0]


def metadata_result(documents, execution):
    effective, resolved, history = effective_documents(documents, execution)
    report, registry = identities.metadata_report(effective["exclusions.json"], effective["candidates.json"])
    report.update(resolved_historical_records=resolved, effective_records=history - resolved, historical_records=history)
    report.update(execution_record_binding_verified=True, external_authority_authenticated=False,
                  coverage_acceptance_binding_verified=execution["coverage_acceptance"] is not None,
                  execution_authorization_sha256=execution["authorization_sha256"],
                  execution_package_sha256=execution["package_sha256"],
                  source_map_sha256=documents["exclusions.json"]["envelope"]["source_map_sha256"],
                  coverage_acceptance_sha256=execution["authorization"]["coverage_acceptance_sha256"],
                  projection_configuration_sha256=execution["runtime_configuration_sha256"],
                  simulation_only=execution["authorization"]["basis"] == "fictional_fixture",
                  runtime_scope_declared=execution["runtime_scope"], runtime_isolation_verified=False,
                  current_runtime_inspection_performed=False)
    return report, registry


def consistency_fixture(raw):
    """Fixed version-2 variant of the committed synthetic mixed-source fixture."""
    payload = json.loads(raw)
    payload["version"] = 2
    payload["games"][0].update(liquipedia_match_id="synthetic-match", layout_id="synthetic-layout")
    return identities.encoded(payload)


def observe_fixture(args):
    package, package_hash, record, mapping, mapping_hash, acceptance, paths, target = packet(args)
    identities.require(record["basis"] == "fictional_fixture", "fixture_observation_only")
    execution = execution_context(package_hash, record, args.authorization_sha256, acceptance,
                                  identities.digest(b"unproven-fictional-observation"), scope="fixture_observation")
    # A host observation never opens caller-named privileged files, even with a
    # fictional approval. Only committed, wholly synthetic fixture bytes are used.
    with tempfile.TemporaryDirectory(prefix="custodian-fictional-", dir=target.parent) as directory:
        fixture_root = Path(directory)
        fixture_paths = []
        for source in mapping["sources"]:
            identities.require(source["kind"] in ("experimental_holdout", "experimental_candidates", "consistency_selection"),
                               "unsupported_fixture_kind")
            raw = subprocess.run(["git", "show", "HEAD:tests/fixtures/exporter_isolation/mixed-source.json"],
                                 cwd=ROOT, capture_output=True, check=True, timeout=10).stdout
            if source["kind"] == "experimental_candidates":
                payload = json.loads(raw)
                payload["kind"] = "original_candidates_for_review"
                payload["games"][0].update(game_id="synthetic-candidate-game", match_id="synthetic-candidate-match")
                raw = identities.encoded(payload)
            elif source["kind"] == "consistency_selection":
                raw = consistency_fixture(raw)
            path = identities.bounded_path(fixture_root, source["path"])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            fixture_paths.append(path)
        artifacts = project_files(package, mapping, mapping_hash, fixture_paths, execution)
    target.mkdir()
    for name, raw in artifacts.items():
        (target / name).write_bytes(raw)
    receipt_hash = identities.digest(artifacts["receipt.json"])
    documents, execution = released_documents(target.parent, target.name, args.authorization_sha256, receipt_hash)
    report = metadata_result(documents, execution)[0]
    report["caller_source_bytes_opened"] = False
    report["inputs_replaced_with_committed_synthetic_fixtures"] = True
    report["receipt_sha256"] = receipt_hash
    report["entry_point"] = "observe_fixture"
    return report


def validate_authorized(args):
    path = Path(args.bundle).absolute()
    documents, execution = released_documents(identities.root_path(path.parent), path.name,
                                              args.authorization_sha256, args.receipt_sha256)
    report, registry = metadata_result(documents, execution)
    report.update(receipt_sha256=args.receipt_sha256, released_receipt_binding_verified=True)
    report["entry_point"] = "validate_authorized"
    if args.registry_output:
        identities.require(registry is not None, "narrow_registry_unavailable")
        requested = Path(args.registry_output).absolute()
        output = identities.bounded_path(identities.root_path(requested.parent), requested.name)
        with output.open("xb") as handle:
            handle.write(identities.encoded(registry))
    return report


def verify_code(package):
    identities.require(set(package["code_sha256"]) == set(runtime.SOURCE_NAMES), "code_allowlist_mismatch")
    staged = {}
    for name in runtime.SOURCE_NAMES:
        raw = subprocess.run(["git", "show", f"{package['code_revision']}:{name}"], cwd=ROOT,
                             capture_output=True, check=True, timeout=10).stdout
        expected = package["code_sha256"][name]
        identities.require(identities.digest(raw) == expected and
                           identities.digest((ROOT / name).read_bytes().replace(b"\r\n", b"\n")) == expected,
                           "code_binding_mismatch")
        staged[name] = raw
    return staged


def worker_project(args):
    package, package_hash, record, mapping, mapping_hash, acceptance, paths, _ = packet(args, worker=True)
    context, _ = identities.read_json(Path("/meta/runtime.json"))
    identities.fields(context, ("package_sha256", "authorization_sha256", "runtime_configuration_sha256"))
    identities.require(context["package_sha256"] == package_hash and
                       context["authorization_sha256"] == args.authorization_sha256, "runtime_binding_mismatch")
    identities.hash_value(context["runtime_configuration_sha256"])
    physical = {"unprivileged": sys.platform == "linux" and os.geteuid() == 65534,
                "read_only": all(runtime.read_only(path) for path in (Path(__file__), Path(args.package), *paths)),
                "socket_absent": not Path("/var/run/docker.sock").exists() and not Path("/run/docker.sock").exists(),
                "network_disabled": sorted(path.name for path in Path("/sys/class/net").iterdir()) == ["lo"]}
    identities.require(all(physical.values()), "worker_boundary_observation_failed")
    canary = forbidden_observation("/forbidden/canary.json")
    if canary is not None:
        return {"failure_codes": ["forbidden_canary_readable"], "canary_sha256": canary}
    for name, expected in package["code_sha256"].items():
        identities.require(identities.digest((ROOT / name).read_bytes()) == expected, "code_binding_mismatch")
    execution = execution_context(package_hash, record, args.authorization_sha256, acceptance,
                                  context["runtime_configuration_sha256"], scope="supervised_container")
    artifacts = project_files(package, mapping, mapping_hash, paths, execution,
                              previous_directory="/meta/previous" if package["previous_bundle"] else None)
    return {"artifacts": {name: raw.decode("utf-8") for name, raw in artifacts.items()}, "physical": physical}


def worker_validate(args):
    canary = forbidden_observation("/forbidden/source.json")
    if canary is not None:
        return {"failure_codes": ["forbidden_canary_readable"], "canary_sha256": canary}
    documents, execution = released_documents(identities.root_path(args.input_root), "bundle",
                                              args.authorization_sha256, args.receipt_sha256)
    report, registry = metadata_result(documents, execution)
    report.update(receipt_sha256=args.receipt_sha256, released_receipt_binding_verified=True)
    return {"report": report, "registry": registry}


def forbidden_observation(path):
    try:
        with Path(path).open("rb") as handle:
            raw = handle.read(16 * 1024 * 1024 + 1)
    except (FileNotFoundError, PermissionError):
        return None
    identities.require(len(raw) <= 16 * 1024 * 1024, "canary_too_large")
    return identities.digest(raw)


def stage_bundle(directory, artifacts):
    identities.require(isinstance(artifacts, dict) and set(artifacts) == {*ARTIFACTS, "execution.json"},
                       "unexpected_released_files")
    identities.require(all(isinstance(raw, str) for raw in artifacts.values()) and
                       sum(len(raw.encode()) for raw in artifacts.values()) <= 4 * 1024 * 1024,
                       "released_metadata_too_large")
    directory.mkdir()
    for name, raw in artifacts.items():
        with (directory / name).open("xb") as handle:
            handle.write(raw.encode())


def project_authorized(args, *, fixture_proof=False, unsafe_canary=None, unsafe_stage=None):
    phase = "supervisor_bindings"
    try:
        package, package_hash, record, mapping, _, acceptance, paths, target = packet(args)
        identities.require((record["basis"] == "fictional_fixture") == fixture_proof,
                           "fictional_record_cannot_authorize_execution")
        code = verify_code(package)
        phase = "supervisor_runtime_setup"
        docker = shutil.which("docker")
        identities.require(sys.platform == "linux" and docker is not None, "linux_isolation_runtime_required")
        version = json.loads(runtime.execute([docker, "version", "--format", "{{json .}}"]))
        identities.require(version["Server"]["Os"] == "linux", "linux_isolation_runtime_required")
        image = json.loads(runtime.execute([docker, "image", "inspect", package["image_id"]]))[0]
        identities.require(image["Id"] == package["image_id"] and bool(image.get("RepoDigests")), "image_binding_mismatch")
        # The package and record have already been verified. No source file has been opened.
        phase = "supervisor_staging"
        with tempfile.TemporaryDirectory(prefix="custodian-runtime-", dir=target.parent) as directory:
            staging = Path(directory)
            for name, raw in code.items():
                path = staging / "code" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(raw)
            metadata = staging / "meta"
            metadata.mkdir()
            for name, raw in (("package.json", identities.encoded(package)), ("authorization.json", identities.encoded(record)),
                              ("map.json", Path(package["source_map"]["path"]).read_bytes())):
                (metadata / name).write_bytes(raw)
            if acceptance is not None:
                (metadata / "coverage.json").write_bytes(identities.encoded(acceptance))
            if package["previous_bundle"]:
                previous = previous_bundle(package["previous_bundle"])
                revision_continuity(mapping, previous, acceptance)
                old_path = Path(package["previous_bundle"]["path"])
                (metadata / "previous").mkdir()
                for name in (*ARTIFACTS, "execution.json"):
                    (metadata / "previous" / name).write_bytes((old_path / name).read_bytes())
            else:
                identities.require(mapping["previous_authority_sha256"] is None, "previous_export_required")
            mounts = {"/code": staging / "code", "/meta": metadata}
            for mount, path in zip(package["mounts"], paths):
                identities.require(path.is_file() and path.stat().st_size <= 16 * 1024 * 1024, "source_unavailable_or_too_large")
                mounts[mount["target"]] = path
            if unsafe_stage == "export":
                identities.require(record["basis"] == "fictional_fixture" and unsafe_canary is not None,
                                   "unsafe_control_fixture_only")
                mounts["/forbidden/canary.json"] = unsafe_canary
            command = ["-B", "-m", "backend.scripts.authorized_custodian_execution", "_project",
                       "--package", "/meta/package.json", "--authorization", "/meta/authorization.json",
                       "--authorization-sha256", args.authorization_sha256]

            def inspected(configuration_hash, boundary):
                (metadata / "runtime.json").write_bytes(identities.encoded({"package_sha256": package_hash,
                    "authorization_sha256": args.authorization_sha256, "runtime_configuration_sha256": configuration_hash}))

            phase = "supervisor_projection"
            observed, boundary = runtime.inspected_container(docker, package["image_id"], mounts, command, before_start=inspected)
            if unsafe_stage == "export":
                return checked_unsafe_control(observed, unsafe_canary)
            if observed.get("failure_codes") == ["source_hash_mismatch"]:
                raise identities.ExportError("source_hash_mismatch")
            if not (observed["exit_code"] == 0 and observed["attach_exit_code"] == 0
                    and all(observed.get("physical", {}).values()) and bool(observed.get("physical"))):
                raise ProjectionFailure(observed)
            phase = "supervisor_staging"
            stage_bundle(staging / "bundle", observed["artifacts"])
            receipt_hash = identities.digest(observed["artifacts"]["receipt.json"].encode())
            released_documents(staging, "bundle", args.authorization_sha256, receipt_hash)
            validator_mounts = {"/code": staging / "code", "/inputs/bundle": staging / "bundle"}
            if unsafe_stage == "validate":
                identities.require(record["basis"] == "fictional_fixture" and unsafe_canary is not None,
                                   "unsafe_control_fixture_only")
                validator_mounts["/forbidden/source.json"] = unsafe_canary
            phase = "supervisor_metadata_validation"
            validation, validator_boundary = runtime.inspected_container(docker, package["image_id"], validator_mounts,
                ["-B", "-m", "backend.scripts.authorized_custodian_execution", "_validate", "--input-root", "/inputs",
                 "--authorization-sha256", args.authorization_sha256, "--receipt-sha256", receipt_hash])
            if unsafe_stage == "validate":
                return checked_unsafe_control(validation, unsafe_canary)
            identities.require(validation["exit_code"] == 0 and validation["attach_exit_code"] == 0,
                               "restricted_metadata_validation_failed")
            phase = "supervisor_publication"
            report = validation["report"]
            report.update(current_runtime_inspection_performed=True, runtime_isolation_verified=True,
                          entry_point="project_authorized",
                          source_revision=package["code_revision"], image_id=package["image_id"],
                          runtime={"client_version": version["Client"]["Version"], "server_version": version["Server"]["Version"]},
                          projection_configuration=boundary, validator_configuration=validator_boundary)
            stage_bundle(target, observed["artifacts"])
            (target / "validation.json").write_bytes(identities.encoded(report))
            if validation["registry"] is not None:
                (target / "registry.json").write_bytes(identities.encoded(validation["registry"]))
            phase = "supervisor_cleanup"
        return report
    except identities.ExportError:
        raise
    except (OSError, ValueError, TypeError, KeyError, RecursionError, OverflowError, subprocess.SubprocessError):
        raise SupervisorFailure(phase) from None


def checked_unsafe_control(observed, canary):
    identities.require(observed.get("exit_code") == 1 and observed.get("failure_codes") == ["forbidden_canary_readable"]
                       and observed.get("canary_sha256") == identities.digest(canary.read_bytes()),
                       "unsafe_control_not_detected")
    return {"unsafe_control_detected": True, "canary_sha256": observed["canary_sha256"], **identities.LIMITATIONS}


def prove_fixture(args, report):
    from types import SimpleNamespace

    identities.require(sys.platform == "linux" and shutil.which("docker") is not None, "linux_isolation_runtime_required")
    docker = shutil.which("docker")
    image = json.loads(runtime.execute([docker, "image", "inspect", runtime.IMAGE]))[0]
    revision = runtime.execute(["git", "rev-parse", "HEAD"])
    code_hashes = {name: identities.digest(subprocess.run(["git", "show", f"{revision}:{name}"], cwd=ROOT,
        capture_output=True, check=True, timeout=10).stdout) for name in runtime.SOURCE_NAMES}
    fixture = subprocess.run(["git", "show", "HEAD:tests/fixtures/exporter_isolation/mixed-source.json"], cwd=ROOT,
                             capture_output=True, check=True, timeout=10).stdout
    canary_raw = subprocess.run(["git", "show", "HEAD:tests/fixtures/exporter_isolation/canary.json"], cwd=ROOT,
                                capture_output=True, check=True, timeout=10).stdout
    report.update(source_revision=revision, code_sha256=code_hashes, image_id=image["Id"],
                  synthetic_fixture_sha256=identities.digest(fixture), canary_sha256=identities.digest(canary_raw))
    with tempfile.TemporaryDirectory(prefix="custodian-proof-", dir=Path(args.output).parent) as directory:
        root = Path(directory)
        source_root, output = root / "sources", root / "output"
        source_root.mkdir()
        output.mkdir()
        (source_root / "mixed.json").write_bytes(fixture)
        (source_root / "unmapped.json").write_bytes(canary_raw)
        original_map = json.loads(subprocess.run(["git", "show", "HEAD:tests/fixtures/exporter_isolation/map.json"],
            cwd=ROOT, capture_output=True, check=True, timeout=10).stdout)
        original_map.update(data_origin="real", currentness="unknown", coverage_gaps=["partial-fixture-scope"])
        original_map["contract"]["authority_owner"] = "unknown"
        original_map["sources"][0].update(path="mixed.json", sha256=identities.digest(fixture))
        original_map["sources"][0]["assertions"].update(reservation="unknown", exposure=["unknown"], reason="unknown", lineage="unknown")
        map_path, package_path, record_path = root / "map.json", root / "package.json", root / "record.json"
        package = {"schema_version": 1, "kind": "custodian_execution_package", "mode": "partial_quarantine",
            "source_root": str(source_root), "source_map": {"path": str(map_path), "sha256": ""},
            "mounts": [{"source_id": original_map["sources"][0]["source_id"], "path": "mixed.json",
                        "sha256": identities.digest(fixture), "target": "/sources/source-000.json"}],
            "code_revision": revision, "code_sha256": code_hashes, "image_id": image["Id"],
            "output_root": str(output), "output": "partial", "previous_bundle": None, "coverage_acceptance": None}

        def seal():
            raw = identities.encoded(original_map)
            map_path.write_bytes(raw)
            package["source_map"]["sha256"] = identities.digest(raw)
            package_path.write_bytes(identities.encoded(package))
            record = {"schema_version": 1, "kind": "custodian_execution_authorization", "record_id": "fictional-ci-record",
                "basis": "fictional_fixture", "package_sha256": identities.digest(package_path.read_bytes()),
                "source_map_sha256": package["source_map"]["sha256"], "mode": package["mode"],
                "coverage_acceptance_sha256": package["coverage_acceptance"]["sha256"] if package["coverage_acceptance"] else None}
            record_path.write_bytes(identities.encoded(record))
            return SimpleNamespace(package=str(package_path), authorization=str(record_path),
                                   authorization_sha256=identities.digest(record_path.read_bytes()))

        case = seal()
        report["partial"] = project_authorized(case, fixture_proof=True)
        partial_pin = case.authorization_sha256
        previous_path = output / "partial"
        previous_bytes = {name: (previous_path / name).read_bytes() for name in (*ARTIFACTS, "execution.json")}
        identities.require(report["partial"]["runtime_isolation_verified"] is True and
                           report["partial"]["narrow_registry_available"] is False and
                           "partial_quarantine" in report["partial"]["blockers"], "quarantine_proof_failed")
        package["output"] = "unsafe-export"
        report["unsafe_export"] = project_authorized(seal(), fixture_proof=True,
            unsafe_canary=source_root / "unmapped.json", unsafe_stage="export")
        package["output"] = "unsafe-validator"
        report["unsafe_validator"] = project_authorized(seal(), fixture_proof=True,
            unsafe_canary=source_root / "mixed.json", unsafe_stage="validate")
        package["output"] = "hash-drift"
        original_map["sources"][0]["sha256"] = "f" * 64
        package["mounts"][0]["sha256"] = "f" * 64
        try:
            project_authorized(seal(), fixture_proof=True)
        except identities.ExportError as exc:
            identities.require(str(exc) == "source_hash_mismatch", "hash_drift_not_detected")
            report["source_hash_drift_rejected"] = True
        else:
            raise identities.ExportError("hash_drift_not_detected")
        original_map["sources"][0]["sha256"] = identities.digest(fixture)
        package["mounts"][0]["sha256"] = identities.digest(fixture)
        previous_authority = identities.digest(previous_bytes["exclusions.json"])
        previous_document = json.loads(previous_bytes["exclusions.json"])
        package.update(output="accepted", mode="accepted_contract", previous_bundle={"path": str(previous_path),
            "receipt_sha256": report["partial"]["receipt_sha256"], "authorization_sha256": partial_pin})
        original_map.update(currentness="declared_current", coverage_gaps=[], authority_revision="r2",
                            previous_authority_sha256=previous_authority)
        original_map["contract"]["authority_owner"] = "fictional-custodian"
        original_map["sources"][0]["assertions"].update(reservation="reserved", exposure=["none_declared"],
            reason="reserved_evaluation", lineage="none")
        coverage = {"schema_version": 1, "kind": "custodian_coverage_acceptance", "record_id": "fictional-coverage",
            "contract_sha256": identities.digest(identities.encoded(original_map["contract"])), "coverage": "comprehensive",
            "accepted_at": None, "recorded_at": "2026-01-01T00:00:00+00:00", "provenance": "user_relayed_verbal",
            "revisions": [{"previous_authority_sha256": previous_authority,
                "previous_contract_sha256": identities.digest(identities.encoded(previous_document["envelope"]["contract"])),
                "authority_revision": "r2", "resolutions": [{"record_sha256": identities.digest(
                    identities.encoded(previous_document["records"][0]))}]}]}
        (root / "coverage.json").write_bytes(identities.encoded(coverage))
        package["coverage_acceptance"] = {"path": str(root / "coverage.json"), "sha256": identities.digest(identities.encoded(coverage))}
        report["accepted_contract"] = project_authorized(seal(), fixture_proof=True)
        identities.require(report["accepted_contract"]["narrow_registry_available"] is True and
                           report["accepted_contract"]["simulation_only"] is True and
                           report["accepted_contract"]["resolved_historical_records"] == 1 and
                           all((previous_path / name).read_bytes() == raw for name, raw in previous_bytes.items()),
                           "accepted_contract_proof_failed")
        # Keep the original proof/history cases unchanged; add the public producer's v2 shape.
        fixture = consistency_fixture(fixture)
        (source_root / "mixed.json").write_bytes(fixture)
        original_map.update(currentness="unknown", coverage_gaps=["partial-fixture-scope"],
                            authority_revision="r1", previous_authority_sha256=None)
        original_map["contract"].update(authority_owner="unknown", source_kinds=["consistency_selection"])
        original_map["sources"][0].update(kind="consistency_selection", sha256=identities.digest(fixture))
        original_map["sources"][0]["assertions"].update(reservation="unknown", exposure=["unknown"],
                                                        reason="unknown", lineage="unknown")
        package.update(output="consistency-v2-partial", mode="partial_quarantine",
                       previous_bundle=None, coverage_acceptance=None)
        package["mounts"][0]["sha256"] = identities.digest(fixture)
        report["consistency_v2_fixture_sha256"] = identities.digest(fixture)
        report["consistency_v2_partial"] = project_authorized(seal(), fixture_proof=True)
        v2_report = report["consistency_v2_partial"]
        identities.require(v2_report["runtime_isolation_verified"] is True and
                           v2_report["narrow_registry_available"] is False and
                           "partial_quarantine" in v2_report["blockers"], "consistency_v2_quarantine_proof_failed")
    report.update(status="PASS", failure_codes=[])


def proof_report(args):
    report = {"schema_version": 1, "kind": "synthetic_authorized_custodian_proof", "status": "NOT_PROVEN",
              "data_origin": "synthetic", "simulation_only": True, "failure_codes": [], **identities.LIMITATIONS}
    with Path(args.output).open("x", encoding="utf-8") as handle:
        try:
            prove_fixture(args, report)
        except identities.ExportError as exc:
            report["failure_codes"] = [str(exc)]
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            report["failure_codes"] = ["synthetic_execution_proof_unavailable"]
        handle.write(identities.encoded(report).decode())
    return report


def main():
    parser = identities.MetadataArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for action in ("project-authorized", "observe-fixture", "_project"):
        project = actions.add_parser(action)
        for name in ("package", "authorization", "authorization-sha256"):
            project.add_argument(f"--{name}", required=True)
    validation = actions.add_parser("validate-authorized")
    validation.add_argument("--bundle", required=True)
    validation.add_argument("--authorization-sha256", required=True)
    validation.add_argument("--receipt-sha256", required=True)
    proof = actions.add_parser("prove-fixture")
    proof.add_argument("--output", required=True)
    validation.add_argument("--registry-output")
    validation = actions.add_parser("_validate")
    validation.add_argument("--input-root", required=True)
    validation.add_argument("--authorization-sha256", required=True)
    validation.add_argument("--receipt-sha256", required=True)
    args = parser.parse_args()
    try:
        if args.action == "observe-fixture":
            report = observe_fixture(args)
        elif args.action == "validate-authorized":
            report = validate_authorized(args)
        elif args.action == "_project":
            report = worker_project(args)
        elif args.action == "_validate":
            report = worker_validate(args)
        elif args.action == "prove-fixture":
            report = proof_report(args)
        else:
            report = project_authorized(args)
    except identities.ExportError as exc:
        diagnostics = exc.diagnostics if isinstance(exc, (ProjectionFailure, SupervisorFailure)) else {}
        print(json.dumps({"status": "rejected", "failure_codes": [str(exc)], **diagnostics, **identities.LIMITATIONS}))
        return 1
    except (OSError, ValueError, TypeError, KeyError, RecursionError, OverflowError, subprocess.SubprocessError):
        print(json.dumps({"status": "rejected", "failure_codes": ["execution_input_or_output_invalid"], **identities.LIMITATIONS}))
        return 1
    print(json.dumps(report, sort_keys=True))
    return 1 if report.get("failure_codes") or report.get("status") == "NOT_PROVEN" else 0


if __name__ == "__main__":
    raise SystemExit(main())
