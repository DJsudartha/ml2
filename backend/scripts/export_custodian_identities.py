"""Project explicitly mapped synthetic producer inputs into bounded identity metadata.

The ordinary CLI stays synthetic-only. Bound privileged execution is supervised
by authorized_custodian_execution; declared authority is never authenticated here.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path, PureWindowsPath
import re

from backend.services.data.pick_order_exclusions import EXCLUSION_REASONS, validate_exclusion_registry


KINDS = {"experimental_holdout", "experimental_candidates", "consistency_selection", "raw_tournament"}
MAX_DOCUMENT_BYTES = 16 * 1024 * 1024
LIMITATIONS = {
    "custodian_identity_authenticated": False,
    "completeness_established": False,
    "unseen_supersession_detected": False,
    "real_source_execution_authorized": False,
    "exporter_runtime_isolation_proven": False,
    "qualification_gate_enabled": False,
    "draft_quality_gate_enabled": False,
}


class ExportError(ValueError):
    """Only fixed, non-payload error codes may cross the CLI boundary."""


class MetadataArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, json.dumps({"status": "rejected", "failure_codes": ["invalid_cli_arguments"], **LIMITATIONS}) + "\n")


def require(condition, code):
    if not condition:
        raise ExportError(code)


def encoded(value):
    raw = (json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")
    require(len(raw) <= MAX_DOCUMENT_BYTES, "output_too_large")
    return raw


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def fields(value, names):
    require(isinstance(value, dict) and set(value) == set(names), "invalid_fields")


def identifier(value):
    require(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,255}", value),
            "invalid_identifier")
    return value


def hash_value(value):
    require(isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value), "invalid_hash")


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate_json_key")
        result[key] = value
    return result


def read_json(path, expected=None, *, return_raw=False):
    # Bound the read itself, not just the allocation after reading a whole file.
    with path.open("rb") as handle:
        raw = handle.read(MAX_DOCUMENT_BYTES + 1)
    require(len(raw) <= MAX_DOCUMENT_BYTES, "input_too_large")
    actual = digest(raw)
    require(expected is None or actual == expected, "source_hash_mismatch")
    value = json.loads(raw, object_pairs_hook=unique_object,
                       parse_constant=lambda _: require(False, "invalid_json_constant"))
    require(isinstance(value, dict), "invalid_document")
    return value, raw if return_raw else actual


def root_path(value):
    path = Path(value).absolute()
    for component in (path, *path.parents):
        require(not component.is_symlink() and not component.is_junction(), "linked_path")
    require(path.is_dir(), "root_unavailable")
    return path.resolve(strict=True)


def bounded_path(root, value):
    require(isinstance(value, str) and value and "\\" not in value and ":" not in value
            and not value.startswith("/") and not PureWindowsPath(value).is_absolute()
            and all(part not in {"", ".", ".."} for part in value.split("/")), "invalid_path")
    path = root / value
    for component in (path, *path.parents):
        if component == root:
            break
        require(not component.is_symlink() and not component.is_junction(), "linked_path")
    require(path.resolve().is_relative_to(root) and path != root, "path_outside_root")
    return path


def identifiers(values):
    require(isinstance(values, list) and len(set(map(str, values))) == len(values), "invalid_identifiers")
    for value in values:
        identifier(value)


def assertions(value):
    fields(value, ("reservation", "exposure", "reason", "lineage", "aliases", "predecessors", "successors"))
    require(value["reservation"] in ("protected", "reserved", "unreserved", "unknown"), "invalid_reservation")
    identifiers(value["exposure"])
    require(bool(value["exposure"]) and set(value["exposure"]) <= {
        "none_declared", "development", "review", "policy_selection", "evaluation_result", "unknown",
    }, "invalid_exposure")
    require("none_declared" not in value["exposure"] or len(value["exposure"]) == 1, "conflicting_exposure")
    require(value["reason"] in ("calibration", "development", "gallery_source", "retired_holdout",
                                "smoke_test", "reserved_evaluation", "unknown"), "invalid_reason")
    require(value["lineage"] in ("none", "retired", "successor", "unknown"), "invalid_lineage")
    for key in ("aliases", "predecessors", "successors"):
        require(isinstance(value[key], list), "invalid_relationships")
        seen = set()
        for reference in value[key]:
            fields(reference, ("namespace", "match_id"))
            pair = (identifier(reference["namespace"]), identifier(reference["match_id"]))
            require(pair not in seen, "duplicate_relationship")
            seen.add(pair)
    require(value["lineage"] != "none" or not (value["predecessors"] or value["successors"]), "conflicting_lineage")


def contract_fields(contract):
    fields(contract, ("contract_id", "authority_owner", "namespaces", "source_kinds", "coverage", "acceptance"))
    for key in ("contract_id", "authority_owner"):
        identifier(contract[key])
    for key in ("namespaces", "source_kinds", "coverage"):
        identifiers(contract[key])
        require(bool(contract[key]), "empty_contract_scope")
    require(set(contract["source_kinds"]) <= KINDS, "unsupported_source_kind")
    require(contract["acceptance"] == "custodian_declared", "contract_acceptance_missing")


def source_map(value, *, origin="synthetic"):
    fields(value, ("schema_version", "kind", "data_origin", "contract", "authority_revision",
                   "previous_authority_sha256", "as_of", "currentness", "coverage_gaps", "sources"))
    require(type(value["schema_version"]) is int and value["schema_version"] == 1
            and value["kind"] == "custodian_identity_source_map", "invalid_source_map")
    require(value["data_origin"] == origin, "synthetic_only" if origin == "synthetic" else "real_origin_required")
    contract = value["contract"]
    contract_fields(contract)
    identifier(value["authority_revision"])
    if value["previous_authority_sha256"] is not None:
        hash_value(value["previous_authority_sha256"])
    require(datetime.fromisoformat(value["as_of"]).tzinfo is not None, "invalid_as_of")
    require(value["currentness"] in ("declared_current", "unknown", "superseded"), "invalid_currentness")
    identifiers(value["coverage_gaps"])
    require(isinstance(value["sources"], list) and bool(value["sources"]), "sources_required")
    seen = set()
    for source in value["sources"]:
        layout_field = "layout_ids" if isinstance(source, dict) and "layout_ids" in source else "layout_id"
        fields(source, ("source_id", "kind", "version", "path", "sha256", "namespace", layout_field, "assertions"))
        for key in ("source_id", "namespace"):
            identifier(source[key])
        if layout_field == "layout_ids":
            require(source["kind"] == "consistency_selection", "layout_coverage_not_supported")
            identifiers(source["layout_ids"])
            require(bool(source["layout_ids"]), "empty_layout_coverage")
        else:
            identifier(source["layout_id"])
        require(source["source_id"] not in seen, "duplicate_source")
        seen.add(source["source_id"])
        require(source["kind"] in contract["source_kinds"] and type(source["version"]) is int
                and source["version"] == 1, "unsupported_source_kind_or_version")
        require(source["namespace"] in contract["namespaces"], "source_outside_contract")
        hash_value(source["sha256"])
        assertions(source["assertions"])


def project(source, payload, revision):
    kind = source["kind"]
    observed_games = set()
    if kind == "raw_tournament":
        require(isinstance(payload.get("series"), list), "source_shape_mismatch")
        rows = []
        for si, series in enumerate(payload["series"], 1):
            require(isinstance(series, dict) and isinstance(series.get("games"), list), "source_shape_mismatch")
            for gi, game in enumerate(series["games"], 1):
                require(isinstance(game, dict) and type(game.get("game_no")) is int
                        and game["game_no"] > 0, "source_shape_mismatch")
                identity = (identifier(game.get("liquipedia_match_id")), game["game_no"])
                require(identity not in observed_games, "duplicate_game_number")
                observed_games.add(identity)
                gid = f"{Path(source['path']).name}::series{si}::game{gi}::{game['game_no']}"
                rows.append((gid, game.get("liquipedia_match_id"), f"/series/{si - 1}/games/{gi - 1}",
                             source["layout_id"]))
    else:
        if kind == "consistency_selection":
            require(type(payload.get("version")) is int and payload["version"] in (1, 2), "source_shape_mismatch")
        else:
            expected = ("prediction_free_holdout_cases" if kind == "experimental_holdout"
                        else "original_candidates_for_review")
            require(type(payload.get("schema_version")) is int and payload["schema_version"] == 1
                    and payload.get("kind") == expected, "source_shape_mismatch")
        require(isinstance(payload.get("games"), list), "source_shape_mismatch")
        rows = []
        for index, game in enumerate(payload["games"]):
            require(isinstance(game, dict), "source_shape_mismatch")
            if kind == "consistency_selection":
                layout = game.get("layout_id")
                declared_layouts = source["layout_ids"] if "layout_ids" in source else [source["layout_id"]]
                require(layout in declared_layouts, "source_shape_mismatch")
                match = game.get("liquipedia_match_id")
            else:
                require(type(game.get("game_no")) is int and game["game_no"] > 0, "source_shape_mismatch")
                match = game.get("match_id")
                identity = (identifier(match), game["game_no"])
                require(identity not in observed_games, "duplicate_game_number")
                observed_games.add(identity)
                layout = source["layout_id"]
            rows.append((game.get("game_id"), match, f"/games/{index}", layout))
    result = []
    for gid, match, pointer, layout in rows:
        identifier(gid)
        identifier(match)
        result.append({"namespace": source["namespace"], "game_id": gid, "match_id": match,
                       "layout_id": layout, "whole_match": True,
                       "source_id": source["source_id"], "source_sha256": source["sha256"],
                       "pointer": pointer, "authority_revision": revision,
                       "assertions": source["assertions"]})
    return result


def export(args):
    inputs, outputs = root_path(args.input_root), root_path(args.output_root)
    target = bounded_path(outputs, args.output)
    require(not target.exists() and target.parent.is_dir(), "output_already_exists_or_parent_missing")
    mapping, mapping_hash = read_json(bounded_path(inputs, args.source_map))
    source_map(mapping)
    previous = None
    if args.previous_bundle:
        previous, _ = load_bundle(inputs, args.previous_bundle)
        continuity(mapping, previous)
    else:
        require(mapping["previous_authority_sha256"] is None, "previous_export_required")
    paths = [bounded_path(inputs, source["path"]) for source in mapping["sources"]]
    require(len(set(paths)) == len(paths), "duplicate_source_path")
    records, candidate_records = [], []
    for source, path in zip(mapping["sources"], paths):
        payload, _ = read_json(path, source["sha256"])
        projected = project(source, payload, mapping["authority_revision"])
        destination = candidate_records if source["kind"] in ("raw_tournament", "experimental_candidates") else records
        destination.extend(projected)
    if previous:
        records = previous["exclusions.json"]["records"] + records
        candidate_records = previous["candidates.json"]["records"] + candidate_records
    artifacts = projection_artifacts(mapping, mapping_hash, records, candidate_records)
    target.mkdir()
    for name, raw in artifacts.items():
        with (target / name).open("xb") as handle:
            handle.write(raw)


def projection_artifacts(mapping, mapping_hash, records, candidate_records, *, execution=None):
    envelope = {key: mapping[key] for key in ("data_origin", "contract", "authority_revision",
                "previous_authority_sha256", "as_of", "currentness", "coverage_gaps")}
    envelope.update(source_map_sha256=mapping_hash, created_at=datetime.now(timezone.utc).isoformat(), **LIMITATIONS)
    envelope["projection_sha256"] = {"exclusions": digest(encoded(records)), "candidates": digest(encoded(candidate_records))}
    if execution is not None:
        envelope["execution"] = execution
    exclusions = {"schema_version": 1, "kind": "custodian_exclusion_authority", "envelope": envelope, "records": records}
    candidates = {"schema_version": 1, "kind": "custodian_candidate_index", "envelope": envelope, "records": candidate_records}
    artifacts = {"exclusions.json": encoded(exclusions), "candidates.json": encoded(candidates)}
    receipt = {"schema_version": 1, "kind": "custodian_export_receipt",
               "sha256": {name: digest(raw) for name, raw in artifacts.items()}, **LIMITATIONS}
    artifacts["receipt.json"] = encoded(receipt)
    check_documents(exclusions, candidates, receipt, artifacts, execution=execution)
    return artifacts


def check_documents(exclusions, candidates, receipt, raw, *, execution=None):
    """Validate released metadata only; never inspect any source or embedded reference."""
    fields(receipt, ("schema_version", "kind", "sha256", *LIMITATIONS))
    require(type(receipt["schema_version"]) is int and receipt["schema_version"] == 1
            and receipt["kind"] == "custodian_export_receipt", "invalid_receipt")
    fields(receipt["sha256"], ("exclusions.json", "candidates.json"))
    require(all(receipt[key] is False for key in LIMITATIONS), "invalid_limitations")
    for name in ("exclusions.json", "candidates.json"):
        hash_value(receipt["sha256"][name])
        require(digest(raw[name]) == receipt["sha256"][name], "export_hash_mismatch")
    envelope = exclusions.get("envelope")
    extra = ("execution",) if execution is not None else ()
    fields(envelope, ("data_origin", "contract", "authority_revision", "previous_authority_sha256",
                      "as_of", "currentness", "coverage_gaps", "source_map_sha256", "created_at", "projection_sha256", *LIMITATIONS, *extra))
    if execution is None:
        require(envelope["data_origin"] == "synthetic", "synthetic_only")
    else:
        require(envelope["data_origin"] == "real" and envelope["execution"] == execution,
                "execution_provenance_required")
    require(all(envelope[key] is False for key in LIMITATIONS), "invalid_limitations")
    contract_fields(envelope["contract"])
    identifier(envelope["authority_revision"])
    hash_value(envelope["source_map_sha256"])
    if envelope["previous_authority_sha256"] is not None:
        hash_value(envelope["previous_authority_sha256"])
    for key in ("as_of", "created_at"):
        require(isinstance(envelope[key], str) and datetime.fromisoformat(envelope[key]).tzinfo is not None,
                "invalid_timestamp")
    require(envelope["currentness"] in ("declared_current", "unknown", "superseded"), "invalid_currentness")
    identifiers(envelope["coverage_gaps"])
    fields(envelope["projection_sha256"], ("exclusions", "candidates"))
    require(envelope["projection_sha256"] == {
        "exclusions": digest(encoded(exclusions.get("records"))),
        "candidates": digest(encoded(candidates.get("records"))),
    }, "projection_hash_mismatch")
    stable_games = {}
    for document, kind in ((exclusions, "custodian_exclusion_authority"), (candidates, "custodian_candidate_index")):
        fields(document, ("schema_version", "kind", "envelope", "records"))
        require(type(document["schema_version"]) is int and document["schema_version"] == 1
                and document["kind"] == kind and document["envelope"] == envelope, "invalid_projection")
        require(isinstance(document["records"], list), "invalid_records")
        seen = set()
        source_matches = {}
        for record in document["records"]:
            fields(record, ("namespace", "game_id", "match_id", "layout_id", "whole_match", "source_id",
                            "source_sha256", "pointer", "authority_revision", "assertions"))
            for key in ("namespace", "game_id", "match_id", "layout_id", "source_id", "authority_revision"):
                identifier(record[key])
            require(record["namespace"] in envelope["contract"]["namespaces"] and record["whole_match"] is True,
                    "invalid_scope")
            hash_value(record["source_sha256"])
            require(isinstance(record["pointer"], str) and re.fullmatch(
                r"/(?:games/\d+|series/\d+/games/\d+)", record["pointer"]), "invalid_locator")
            assertions(record["assertions"])
            if kind == "custodian_exclusion_authority":
                require(record["assertions"]["reservation"] != "unreserved", "unreserved_exclusion")
            identity = (record["namespace"], record["game_id"], record["authority_revision"])
            require(identity not in seen, "duplicate_game_identity")
            seen.add(identity)
            game = (record["namespace"], record["game_id"])
            require(game not in stable_games or stable_games[game] == record["match_id"],
                    "conflicting_historical_identity")
            stable_games[game] = record["match_id"]
            group = (record["source_id"], record["source_sha256"], record["authority_revision"])
            source_matches.setdefault(group, set()).add((record["namespace"], record["match_id"]))
            for key in ("aliases", "predecessors", "successors"):
                require(all(ref["namespace"] in envelope["contract"]["namespaces"]
                            for ref in record["assertions"][key]), "relationship_outside_contract")
                require(all((ref["namespace"], ref["match_id"]) != (record["namespace"], record["match_id"])
                            for ref in record["assertions"][key]), "self_relationship")
        for record in document["records"]:
            if any(record["assertions"][key] for key in ("aliases", "predecessors", "successors")):
                group = (record["source_id"], record["source_sha256"], record["authority_revision"])
                require(len(source_matches[group]) == 1, "ambiguous_source_relationships")
    records = exclusions["records"] + candidates["records"]
    match_exposures = {}
    for record in records:
        match_revision = (record["namespace"], record["match_id"], record["authority_revision"])
        exposure = match_exposures.setdefault(match_revision, set())
        exposure.update(record["assertions"]["exposure"])
        require("none_declared" not in exposure or not exposure - {"none_declared", "unknown"},
                "conflicting_exposure")
    check_succession(records)


def check_succession(records):
    """Reject cycles, including a succession edge between declared aliases."""
    aliases = {}

    def canonical(match):
        aliases.setdefault(match, match)
        while aliases[match] != match:
            match = aliases[match]
        return match

    for record in records:
        match = (record["namespace"], record["match_id"])
        for ref in record["assertions"]["aliases"]:
            other = (ref["namespace"], ref["match_id"])
            aliases[canonical(other)] = canonical(match)
    edges = {}
    for record in records:
        match = canonical((record["namespace"], record["match_id"]))
        edges.setdefault(match, set())
        for key in ("predecessors", "successors"):
            for ref in record["assertions"][key]:
                other = canonical((ref["namespace"], ref["match_id"]))
                before, after = (other, match) if key == "predecessors" else (match, other)
                edges.setdefault(before, set()).add(after)
                edges.setdefault(after, set())
    incoming = {match: 0 for match in edges}
    for following in edges.values():
        for match in following:
            incoming[match] += 1
    ready = [match for match, count in incoming.items() if count == 0]
    visited = 0
    while ready:
        visited += 1
        for match in edges[ready.pop()]:
            incoming[match] -= 1
            if incoming[match] == 0:
                ready.append(match)
    require(visited == len(edges), "conflicting_succession")


def load_bundle(inputs, name, *, execution=None):
    directory = bounded_path(inputs, name)
    documents, raw = {}, {}
    # Fixed filenames only, never directory enumeration or receipt-supplied paths.
    for filename in ("exclusions.json", "candidates.json", "receipt.json"):
        path = bounded_path(inputs, f"{name}/{filename}")
        documents[filename], raw[filename] = read_json(path, return_raw=True)
    check_documents(documents["exclusions.json"], documents["candidates.json"], documents["receipt.json"], raw,
                    execution=execution)
    return documents, directory


def continuity(envelope, previous, records=None, candidates=None, *, contract_acceptance=None):
    old = previous["exclusions.json"]
    old_envelope = old["envelope"]
    require(envelope["previous_authority_sha256"] == previous["receipt.json"]["sha256"]["exclusions.json"],
            "previous_export_hash_mismatch")
    if envelope["contract"] != old_envelope["contract"]:
        require(isinstance(contract_acceptance, dict) and
                contract_acceptance.get("contract_sha256") == digest(encoded(envelope["contract"])) and
                any(revision.get("previous_authority_sha256") == envelope["previous_authority_sha256"] and
                    revision.get("previous_contract_sha256") == digest(encoded(old_envelope["contract"])) and
                    revision.get("authority_revision") == envelope["authority_revision"]
                    for revision in contract_acceptance.get("revisions", [])), "contract_changed_requires_acceptance")
    require(envelope["authority_revision"] != old_envelope["authority_revision"], "revision_not_advanced")
    require(datetime.fromisoformat(envelope["as_of"]) >= datetime.fromisoformat(old_envelope["as_of"]),
            "as_of_moved_backwards")
    if records is not None:
        require({encoded(record) for record in old["records"]} <= {encoded(record) for record in records},
                "historical_restrictions_removed")
    if candidates is not None:
        require({encoded(record) for record in previous["candidates.json"]["records"]}
                <= {encoded(record) for record in candidates}, "historical_exposure_removed")


def has_known_restriction(assertion):
    return (assertion["reservation"] in ("protected", "reserved")
            or assertion["lineage"] == "retired"
            or assertion["reason"] in ("retired_holdout", "reserved_evaluation"))


def metadata_report(exclusions, candidates):
    envelope = exclusions["envelope"]
    blockers = set()
    if envelope.get("execution", {}).get("mode") == "partial_quarantine":
        blockers.add("partial_quarantine")
    if envelope["currentness"] != "declared_current":
        blockers.add("authority_currentness_unresolved")
    if envelope["coverage_gaps"]:
        blockers.add("coverage_incomplete")
    if envelope["contract"]["authority_owner"] == "unknown":
        blockers.add("authority_owner_unknown")
    for record in exclusions["records"] + candidates["records"]:
        assertion = record["assertions"]
        if ("unknown" in (assertion["reservation"], assertion["reason"], assertion["lineage"])
                or "unknown" in assertion["exposure"]):
            blockers.add("identity_authority_unresolved")
    # The legacy consumer compares bare game and match IDs. Check the complete
    # rich projections before filtering: layouts and revisions do not distinguish
    # qualified identities, but namespaces do. Never invent a flattened alias.
    legacy_identities = {}
    for record in exclusions["records"] + candidates["records"]:
        for key in ("game_id", "match_id"):
            bare_key = (key, record[key])
            qualified = (record["namespace"], record[key])
            if bare_key in legacy_identities and legacy_identities[bare_key] != qualified:
                blockers.add("narrow_registry_namespace_unrepresentable")
            legacy_identities[bare_key] = qualified
    # Restrictions propagate to the whole connected match identity, across aliases
    # and historical succession. These are identity edges, never filesystem paths.
    graph = {}
    restricted = {(record["namespace"], record["match_id"]) for record in exclusions["records"]}
    for record in exclusions["records"] + candidates["records"]:
        match = (record["namespace"], record["match_id"])
        graph.setdefault(match, set())
        assertion = record["assertions"]
        if has_known_restriction(assertion):
            restricted.add(match)
        for key in ("aliases", "predecessors", "successors"):
            for reference in assertion[key]:
                other = (reference["namespace"], reference["match_id"])
                graph[match].add(other)
                graph.setdefault(other, set()).add(match)
    dispositions = []
    for record in candidates["records"]:
        pending, seen = [(record["namespace"], record["match_id"])], set()
        while pending:
            match = pending.pop()
            if match not in seen:
                seen.add(match)
                pending.extend(graph.get(match, set()) - seen)
        reasons = set(blockers)
        if seen & restricted:
            reasons.add("historical_reservation")
        dispositions.append({key: record[key] for key in ("namespace", "match_id", "game_id")}
                            | {"blocked": bool(reasons), "reasons": sorted(reasons)})
    registry = None
    entries = {}
    # Candidate-source restrictions are not entries in the exclusion projection.
    # Withhold the narrow output rather than silently dropping their protection.
    for record in candidates["records"]:
        assertion = record["assertions"]
        if has_known_restriction(assertion):
            blockers.add("narrow_registry_candidate_restriction_unrepresentable")
        if any(assertion[key] for key in ("aliases", "predecessors", "successors")):
            blockers.add("narrow_registry_lineage_unrepresentable")
    for record in exclusions["records"]:
        assertion = record["assertions"]
        if assertion["reason"] not in EXCLUSION_REASONS:
            blockers.add("narrow_registry_reason_unrepresentable")
        if any(assertion[key] for key in ("aliases", "predecessors", "successors")):
            blockers.add("narrow_registry_lineage_unrepresentable")
        entry = {"game_id": record["game_id"], "liquipedia_match_id": record["match_id"],
                 "layout_id": record["layout_id"], "reason": assertion["reason"],
                 "source": f"custodian:{record['source_id']}:{record['authority_revision']}"}
        gid = record["game_id"]
        identity = (record["namespace"], gid)
        if identity in entries:
            require(all(entries[identity][key] == entry[key] for key in ("liquipedia_match_id", "layout_id")),
                    "conflicting_historical_identity")
        else:
            # One truthful historical reason suffices for the narrow match block;
            # the richer artifact retains every reservation/exposure record.
            entries[identity] = entry
    if not entries:
        blockers.add("narrow_registry_empty")
    if not blockers:
        registry = validate_exclusion_registry({"version": 1, "entries": list(entries.values())})
    return {"status": "metadata_checked", "blockers": sorted(blockers),
            "referenced_payloads_opened": False, "narrow_registry_available": registry is not None,
            "candidate_dispositions": dispositions, **LIMITATIONS}, registry


def validate(args):
    inputs, outputs = root_path(args.input_root), root_path(args.output_root)
    output = bounded_path(outputs, args.output)
    require(not output.exists() and output.parent.is_dir(), "output_already_exists_or_parent_missing")
    registry_path = bounded_path(outputs, args.registry_output) if args.registry_output else None
    if registry_path:
        require(registry_path != output and not registry_path.exists() and registry_path.parent.is_dir(),
                "output_already_exists_or_parent_missing")
    documents, _ = load_bundle(inputs, args.bundle)
    if args.previous_bundle:
        previous, _ = load_bundle(inputs, args.previous_bundle)
        continuity(documents["exclusions.json"]["envelope"], previous,
                   documents["exclusions.json"]["records"], documents["candidates.json"]["records"])
    report, registry = metadata_report(documents["exclusions.json"], documents["candidates.json"])
    if documents["exclusions.json"]["envelope"]["previous_authority_sha256"] and not args.previous_bundle:
        report["blockers"] = sorted(set(report["blockers"]) | {"previous_export_not_checked"})
        report["narrow_registry_available"], registry = False, None
        for disposition in report["candidate_dispositions"]:
            disposition["blocked"] = True
            disposition["reasons"] = sorted(set(disposition["reasons"]) | {"previous_export_not_checked"})
    require(registry_path is None or registry is not None, "narrow_registry_unavailable")
    if registry_path:
        with registry_path.open("xb") as handle:
            handle.write(encoded(registry))
    with output.open("xb") as handle:
        handle.write(encoded(report))


def main():
    parser = MetadataArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    command = actions.add_parser("export")
    for name in ("input-root", "source-map", "output-root", "output"):
        command.add_argument(f"--{name}", required=True)
    command.add_argument("--previous-bundle")
    command = actions.add_parser("validate")
    for name in ("input-root", "bundle", "output-root", "output"):
        command.add_argument(f"--{name}", required=True)
    command.add_argument("--registry-output")
    command.add_argument("--previous-bundle")
    args = parser.parse_args()
    try:
        if args.action == "export":
            export(args)
        else:
            validate(args)
    except ExportError as exc:
        print(json.dumps({"status": "rejected", "failure_codes": [str(exc)], **LIMITATIONS}))
        return 1
    except (OSError, ValueError, TypeError, KeyError, RecursionError, OverflowError):
        print(json.dumps({"status": "rejected", "failure_codes": ["input_or_output_invalid"], **LIMITATIONS}))
        return 1
    print(json.dumps({"status": "synthetic_exported" if args.action == "export" else "metadata_checked", **LIMITATIONS}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
