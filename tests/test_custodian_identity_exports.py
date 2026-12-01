"""Public CLI checks using invented mixed producer inputs only."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
CANARY = "SYNTHETIC_FORBIDDEN_HERO_LABEL_OCR_PAYLOAD"


def write_json(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_cli(*args, fixed_clock=False):
    command = [sys.executable, "-B", "-m", "backend.scripts.export_custodian_identities", *map(str, args)]
    if fixed_clock:
        launcher = """
import datetime, runpy, sys
class FixedClock(datetime.datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 1, 2, 3, 4, 5, 123456, tzinfo=tz)
datetime.datetime = FixedClock
sys.argv = ["custodian-export", *sys.argv[1:]]
runpy.run_module("backend.scripts.export_custodian_identities", run_name="__main__")
"""
        command = [sys.executable, "-B", "-c", launcher, *map(str, args)]
    return subprocess.run(
        command,
        cwd=ROOT, capture_output=True, text=True, check=False,
    )


def setup_source(tmp_path):
    (tmp_path / "outputs").mkdir()
    source = {"schema_version": 1, "kind": "prediction_free_holdout_cases", "games": [{
        "game_id": "event::match-1::game1", "match_id": "match-1", "game_no": 1,
        "known_heroes": {"blue": [CANARY], "red": [CANARY]},
        "batches": [{"heroes": CANARY}], "source_metadata": {"title": CANARY},
        "frame": "DO_NOT_FOLLOW.json",
    }]}
    binding = write_json(tmp_path / "source.json", source)
    assertions = {"reservation": "reserved", "exposure": ["development"],
                  "reason": "development", "lineage": "none", "aliases": [],
                  "predecessors": [], "successors": []}
    source_map = {
        "schema_version": 1, "kind": "custodian_identity_source_map", "data_origin": "synthetic",
        "contract": {"contract_id": "synthetic-contract", "authority_owner": "synthetic-custodian",
                     "namespaces": ["event"], "source_kinds": ["experimental_holdout"],
                     "coverage": ["synthetic-reservations"], "acceptance": "custodian_declared"},
        "authority_revision": "r1", "previous_authority_sha256": None,
        "as_of": "2026-01-01T00:00:00+00:00", "currentness": "declared_current",
        "coverage_gaps": [], "sources": [{
            "source_id": "source-1", "kind": "experimental_holdout", "version": 1,
            "path": "source.json", "sha256": binding, "namespace": "event",
            "layout_id": "synthetic-layout", "assertions": assertions,
        }],
    }
    write_json(tmp_path / "map.json", source_map)
    return source_map


def export(tmp_path, name="bundle", *extra, fixed_clock=False):
    return run_cli("export", "--input-root", tmp_path, "--source-map", "map.json",
                   "--output-root", tmp_path / "outputs", "--output", name, *extra, fixed_clock=fixed_clock)


def read_bundle(tmp_path, name="bundle"):
    return json.loads(
        (tmp_path / "outputs" / name / "exclusions.json").read_text(encoding="utf-8"))


def test_cli_derives_identity_from_mixed_holdout_without_emitting_payload(tmp_path):
    source_map = setup_source(tmp_path)
    result = export(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    exclusions = read_bundle(tmp_path)
    assert exclusions["records"] == [{
        "namespace": "event", "game_id": "event::match-1::game1", "match_id": "match-1",
        "layout_id": "synthetic-layout", "whole_match": True, "source_id": "source-1",
        "source_sha256": source_map["sources"][0]["sha256"], "pointer": "/games/0",
        "authority_revision": "r1", "assertions": {
            "reservation": "reserved", "exposure": ["development"], "reason": "development",
            "lineage": "none", "aliases": [], "predecessors": [], "successors": [],
        },
    }]
    visible = result.stdout + result.stderr
    for filename in ("exclusions.json", "candidates.json", "receipt.json"):
        visible += (tmp_path / "outputs" / "bundle" / filename).read_text(encoding="utf-8")
    assert CANARY not in visible
    assert exclusions["envelope"]["data_origin"] == "synthetic"
    assert exclusions["envelope"]["qualification_gate_enabled"] is False


@pytest.mark.parametrize("extra_byte", [0, 1])
@pytest.mark.parametrize("artifact", ["exclusions.json", "candidates.json"])
def test_serialized_bundle_artifacts_respect_the_exact_reader_byte_boundary(tmp_path, extra_byte, artifact):
    mapping = setup_source(tmp_path)
    if artifact == "candidates.json":
        add_explicit_candidate(tmp_path, mapping, "first", "event", "candidate-game", "candidate-match")
        add_explicit_candidate(tmp_path, mapping, "second", "event", "other-game", "other-match")
        write_json(tmp_path / "map.json", mapping)
    assert export(tmp_path, "sample", fixed_clock=True).returncode == 0
    sample = tmp_path / "outputs/sample" / artifact
    original = sample.read_bytes()
    document = json.loads(original)
    contract = document["envelope"]["contract"]
    contract["coverage"] = []

    def serialized_size():
        return len((json.dumps(document, sort_keys=True, indent=2) + "\n").encode("utf-8"))

    target = 16 * 1024 * 1024 + extra_byte
    item_length = len("scope-000000-" + "x" * 220)
    count = (target - serialized_size()) // (item_length + 12)
    contract["coverage"] = [f"scope-{index:06d}-" + "x" * 220 for index in range(count)]
    while serialized_size() > target:
        contract["coverage"].pop()
    gap = target - serialized_size()
    while gap > (256 - len(contract["contract_id"])) + (256 - len(contract["coverage"][0])):
        contract["coverage"].append(f"extra-{len(contract['coverage']):06d}-" + "x" * 220)
        gap = target - serialized_size()
    contract_padding = min(gap, 256 - len(contract["contract_id"]))
    contract["contract_id"] += "x" * contract_padding
    contract["coverage"][0] += "x" * (gap - contract_padding)
    assert serialized_size() == target
    mapping["contract"] = contract
    write_json(tmp_path / "map.json", mapping)
    assert (tmp_path / "map.json").stat().st_size < 16 * 1024 * 1024

    result = export(tmp_path, "boundary", fixed_clock=True)

    if extra_byte:
        assert result.returncode == 1
        assert json.loads(result.stdout)["failure_codes"] == ["output_too_large"]
        assert not (tmp_path / "outputs/boundary").exists()
    else:
        assert result.returncode == 0, result.stdout + result.stderr
        bundle = tmp_path / "outputs/boundary"
        assert (bundle / artifact).stat().st_size == target
        assert all(path.stat().st_size <= 16 * 1024 * 1024 for path in bundle.iterdir())
        assert validate(tmp_path, "outputs/boundary").returncode == 0
    assert sample.read_bytes() == original


@pytest.mark.parametrize(("kind", "payload", "expected_id", "pointer", "artifact"), [
    ("consistency_selection", {"version": 1, "games": [{"game_id": "positional::1",
        "liquipedia_match_id": "match-2", "layout_id": "synthetic-layout",
        "blue_picks": [CANARY], "red_picks": [CANARY]}]},
     "positional::1", "/games/0", "exclusions.json"),
    ("experimental_candidates", {"schema_version": 1, "kind": "original_candidates_for_review",
        "candidate_source": "DO_NOT_FOLLOW.json", "games": [{"game_id": "proposal::2",
        "match_id": "match-2", "game_no": 2, "known_heroes": CANARY, "batches": CANARY}]},
     "proposal::2", "/games/0", "candidates.json"),
    ("raw_tournament", {"series": [{"date": CANARY, "games": [{
        "liquipedia_match_id": "match-2", "game_no": 2, "blue_team": CANARY, "red_team": CANARY}]}]},
     "source.json::series1::game1::2", "/series/0/games/0", "candidates.json"),
])
def test_cli_projects_each_fixed_producer_shape(tmp_path, kind, payload, expected_id, pointer, artifact):
    mapping = setup_source(tmp_path)
    mapping["contract"]["source_kinds"] = [kind]
    mapping["sources"][0].update(kind=kind, sha256=write_json(tmp_path / "source.json", payload))
    write_json(tmp_path / "map.json", mapping)
    result = export(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    output = json.loads((tmp_path / "outputs" / "bundle" / artifact).read_text())
    assert [(r["game_id"], r["match_id"], r["pointer"]) for r in output["records"]] == [
        (expected_id, "match-2", pointer)]
    assert CANARY not in result.stdout + result.stderr + json.dumps(output)


def test_current_producer_and_legacy_selection_release_equivalent_mixed_layout_identities(tmp_path):
    from backend.services.data.pick_order_consistency import select_holdout

    # Entirely invented producer inputs: this public seam performs no file/network reads.
    payload = select_holdout([
        {"game_id": "synthetic-a", "liquipedia_match_id": "match-a",
         "pagename": "M7_World_Championship/Knockout", "vod": "https://youtu.be/SYNTHETIC01",
         "blue_picks": [f"{CANARY}-{i}" for i in range(5)], "red_picks": list("ABCDE")},
        {"game_id": "synthetic-b", "liquipedia_match_id": "match-b",
         "pagename": "MPL_Indonesia_Season_18", "vod": "https://youtu.be/SYNTHETIC02",
         "blue_picks": list("ABCDE"), "red_picks": [f"{CANARY}-{i}" for i in range(5)]},
    ], {"entries": [], "exclusion_registry_id": "synthetic-registry"}, games_per_layout=1)
    assert payload["version"] == 2
    mapping = setup_source(tmp_path)
    mapping["contract"]["source_kinds"] = ["consistency_selection"]
    source = mapping["sources"][0]
    source.update(kind="consistency_selection", layout_ids=["m7_world_v1", "mpl_id_v1", "unused-permitted"])
    del source["layout_id"]
    identities = []
    for version in (1, 2):
        payload["version"] = version
        source["sha256"] = write_json(tmp_path / "source.json", payload)
        write_json(tmp_path / "map.json", mapping)
        result = export(tmp_path, f"bundle-{version}")
        assert result.returncode == 0, result.stdout + result.stderr
        records = read_bundle(tmp_path, f"bundle-{version}")["records"]
        identities.append([(row["namespace"], row["game_id"], row["match_id"], row["layout_id"], row["pointer"])
                           for row in records])
        visible = result.stdout + result.stderr + "".join(
            path.read_text() for path in (tmp_path / "outputs" / f"bundle-{version}").iterdir())
        assert CANARY not in visible
    assert identities == [[("event", "synthetic-a", "match-a", "m7_world_v1", "/games/0"),
                           ("event", "synthetic-b", "match-b", "mpl_id_v1", "/games/1")]] * 2


@pytest.mark.parametrize("version", [1, 2])
@pytest.mark.parametrize("layout", ["synthetic-undeclared", None])
def test_consistency_layout_coverage_rejects_the_whole_export_for_uncovered_rows(tmp_path, layout, version):
    mapping = setup_source(tmp_path)
    mapping["contract"]["source_kinds"] = ["consistency_selection"]
    source = mapping["sources"][0]
    source.update(kind="consistency_selection", layout_ids=["synthetic-layout"])
    del source["layout_id"]
    source["sha256"] = write_json(tmp_path / "source.json", {"version": version, "games": [
        {"game_id": "synthetic-covered", "liquipedia_match_id": "match-a", "layout_id": "synthetic-layout"},
        {"game_id": "synthetic-uncovered", "liquipedia_match_id": "match-b", "layout_id": layout},
    ]})
    write_json(tmp_path / "map.json", mapping)

    result = export(tmp_path)

    assert result.returncode == 1
    assert json.loads(result.stdout)["failure_codes"] == ["source_shape_mismatch"]
    assert not (tmp_path / "outputs/bundle").exists()


@pytest.mark.parametrize("version", [True, False, 1.0, 2.0, "1", "2", None, 0, 3, [], {}])
def test_consistency_selection_rejects_noninteger_and_unsupported_versions(tmp_path, version):
    mapping = setup_source(tmp_path)
    mapping["contract"]["source_kinds"] = ["consistency_selection"]
    mapping["sources"][0].update(kind="consistency_selection", sha256=write_json(tmp_path / "source.json", {
        "version": version, "games": [{"game_id": "synthetic-a", "liquipedia_match_id": "match-a",
                                      "layout_id": "synthetic-layout", "blue_picks": [CANARY]}]}))
    write_json(tmp_path / "map.json", mapping)
    result = export(tmp_path)
    assert result.returncode == 1
    assert json.loads(result.stdout)["failure_codes"] == ["source_shape_mismatch"]
    assert CANARY not in result.stdout + result.stderr
    assert not (tmp_path / "outputs/bundle").exists()


@pytest.mark.parametrize("games", [None, {}, [None], [{"layout_id": "synthetic-layout"}]])
def test_consistency_version_two_rejects_malformed_game_shapes(tmp_path, games):
    mapping = setup_source(tmp_path)
    mapping["contract"]["source_kinds"] = ["consistency_selection"]
    mapping["sources"][0].update(kind="consistency_selection", sha256=write_json(
        tmp_path / "source.json", {"version": 2, "games": games, "payload": CANARY}))
    write_json(tmp_path / "map.json", mapping)
    result = export(tmp_path)
    assert result.returncode == 1
    assert json.loads(result.stdout)["failure_codes"][0] in {"source_shape_mismatch", "invalid_identifier"}
    assert CANARY not in result.stdout + result.stderr
    assert not (tmp_path / "outputs/bundle").exists()


def validate(tmp_path, bundle="outputs/bundle", *extra):
    return run_cli("validate", "--input-root", tmp_path, "--bundle", bundle,
                   "--output-root", tmp_path / "outputs", "--output", "validation.json", *extra)


def test_released_validator_works_after_mixed_sources_removed_and_adapts_registry(tmp_path):
    setup_source(tmp_path)
    assert export(tmp_path).returncode == 0
    (tmp_path / "source.json").unlink()
    (tmp_path / "map.json").unlink()
    result = validate(tmp_path, "outputs/bundle", "--registry-output", "registry.json")
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads((tmp_path / "outputs" / "validation.json").read_text())
    assert report["status"] == "metadata_checked"
    assert report["blockers"] == []
    assert report["referenced_payloads_opened"] is False
    registry = json.loads((tmp_path / "outputs" / "registry.json").read_text())
    assert registry["entries"] == [{
        "game_id": "event::match-1::game1", "liquipedia_match_id": "match-1",
        "layout_id": "synthetic-layout", "reason": "development", "source": "custodian:source-1:r1",
    }]


def add_candidate(tmp_path, mapping, match="candidate-match"):
    payload = {"series": [{"games": [{"liquipedia_match_id": match, "game_no": 1,
                                      "blue_team": CANARY, "red_team": CANARY}]}]}
    mapping["contract"]["source_kinds"].append("raw_tournament")
    mapping["sources"].append({
        "source_id": "candidate-source", "kind": "raw_tournament", "version": 1,
        "path": "candidate.json", "sha256": write_json(tmp_path / "candidate.json", payload),
        "namespace": "event", "layout_id": "synthetic-layout",
        "assertions": {"reservation": "unreserved", "exposure": ["development"],
                       "reason": "development", "lineage": "none", "aliases": [],
                       "predecessors": [], "successors": []},
    })


def test_alias_and_successor_block_the_whole_candidate_match(tmp_path):
    mapping = setup_source(tmp_path)
    mapping["sources"][0]["assertions"].update(
        lineage="retired", reason="retired_holdout",
        aliases=[{"namespace": "event", "match_id": "old-alias"}],
        successors=[{"namespace": "event", "match_id": "candidate-match"}])
    add_candidate(tmp_path, mapping)
    write_json(tmp_path / "map.json", mapping)
    result = export(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert validate(tmp_path).returncode == 0
    report = json.loads((tmp_path / "outputs" / "validation.json").read_text())
    assert report["candidate_dispositions"] == [{
        "namespace": "event", "match_id": "candidate-match", "game_id": "candidate.json::series1::game1::1",
        "blocked": True, "reasons": ["historical_reservation"],
    }]
    assert "narrow_registry_lineage_unrepresentable" in report["blockers"]
    assert read_bundle(tmp_path)["records"][0]["assertions"]["exposure"] == ["development"]


@pytest.mark.parametrize("field", ["reservation", "lineage", "exposure", "authority_owner", "currentness"])
def test_unknowns_never_clear_candidate_use(tmp_path, field):
    mapping = setup_source(tmp_path)
    add_candidate(tmp_path, mapping)
    if field == "authority_owner":
        mapping["contract"][field] = "unknown"
    elif field == "currentness":
        mapping[field] = "unknown"
    else:
        mapping["sources"][1]["assertions"][field] = ["unknown"] if field == "exposure" else "unknown"
    write_json(tmp_path / "map.json", mapping)
    assert export(tmp_path).returncode == 0
    assert validate(tmp_path).returncode == 0
    report = json.loads((tmp_path / "outputs" / "validation.json").read_text())
    assert report["candidate_dispositions"][0]["blocked"] is True
    assert report["blockers"]


def test_versioned_refresh_retains_old_reservation_and_exposure(tmp_path):
    mapping = setup_source(tmp_path)
    assert export(tmp_path).returncode == 0
    old = read_bundle(tmp_path)["records"][0]
    mapping.update(authority_revision="r2", as_of="2026-01-02T00:00:00+00:00",
                   previous_authority_sha256=hashlib.sha256(
                       (tmp_path / "outputs/bundle/exclusions.json").read_bytes()).hexdigest())
    payload = {"schema_version": 1, "kind": "prediction_free_holdout_cases", "games": [{
        "game_id": "event::match-2::game1", "match_id": "match-2", "game_no": 1, "batches": CANARY,
    }]}
    mapping["sources"][0]["sha256"] = write_json(tmp_path / "source.json", payload)
    mapping["sources"][0]["assertions"].update(lineage="retired", reason="retired_holdout",
                                             exposure=["review"])
    write_json(tmp_path / "map.json", mapping)
    result = export(tmp_path, "refresh", "--previous-bundle", "outputs/bundle")
    assert result.returncode == 0, result.stdout + result.stderr
    assert old in read_bundle(tmp_path, "refresh")["records"]
    assert [(r["match_id"], r["assertions"]["exposure"]) for r in read_bundle(tmp_path, "refresh")["records"]] == [
        ("match-1", ["development"]), ("match-2", ["review"])]
    assert validate(tmp_path, "outputs/refresh", "--previous-bundle", "outputs/bundle").returncode == 0


def test_refresh_cannot_silently_change_accepted_contract(tmp_path):
    mapping = setup_source(tmp_path)
    assert export(tmp_path).returncode == 0
    mapping.update(authority_revision="r2", previous_authority_sha256=hashlib.sha256(
        (tmp_path / "outputs/bundle/exclusions.json").read_bytes()).hexdigest())
    mapping["contract"]["coverage"].append("material-new-authority")
    write_json(tmp_path / "map.json", mapping)
    result = export(tmp_path, "refresh", "--previous-bundle", "outputs/bundle")
    assert result.returncode != 0
    assert "contract_changed_requires_acceptance" in result.stdout
    assert not (tmp_path / "outputs/refresh").exists()


@pytest.mark.parametrize("fault", [
    "hash", "kind", "version", "real", "duplicate_source", "duplicate_game", "duplicate_game_number", "extra_map_field",
    "conflicting_exposure", "conflicting_lineage", "self_alias", "unreserved_exclusion", "ambiguous_alias",
])
def test_cli_rejects_invalid_declared_inputs_without_payload_in_failures(tmp_path, fault):
    mapping = setup_source(tmp_path)
    source = mapping["sources"][0]
    payload = json.loads((tmp_path / "source.json").read_text())
    if fault == "hash":
        source["sha256"] = "0" * 64
    elif fault == "kind":
        source["kind"] = "not_supported"
    elif fault == "version":
        source["version"] = 2
    elif fault == "real":
        mapping["data_origin"] = "real"
    elif fault == "duplicate_source":
        mapping["sources"].append(dict(source))
    elif fault == "duplicate_game":
        payload["games"].append(payload["games"][0])
        source["sha256"] = write_json(tmp_path / "source.json", payload)
    elif fault == "duplicate_game_number":
        payload["games"].append({**payload["games"][0], "game_id": "different-id-same-game"})
        source["sha256"] = write_json(tmp_path / "source.json", payload)
    elif fault == "extra_map_field":
        mapping["review_contents"] = CANARY
    elif fault == "conflicting_exposure":
        source["assertions"]["exposure"] = ["none_declared", "development"]
    elif fault == "conflicting_lineage":
        source["assertions"]["predecessors"] = [{"namespace": "event", "match_id": "other"}]
    elif fault == "self_alias":
        source["assertions"]["aliases"] = [{"namespace": "event", "match_id": "match-1"}]
    elif fault == "unreserved_exclusion":
        source["assertions"]["reservation"] = "unreserved"
    elif fault == "ambiguous_alias":
        payload["games"].append({"game_id": "event::match-2::game1", "match_id": "match-2", "game_no": 1})
        source["sha256"] = write_json(tmp_path / "source.json", payload)
        source["assertions"]["aliases"] = [{"namespace": "event", "match_id": "alias"}]
    write_json(tmp_path / "map.json", mapping)
    result = export(tmp_path)
    assert result.returncode != 0
    assert CANARY not in result.stdout + result.stderr
    assert "Traceback" not in result.stdout + result.stderr
    assert not (tmp_path / "outputs/bundle").exists()


def test_argument_errors_do_not_echo_untrusted_values(tmp_path):
    result = run_cli("export", "--unknown", CANARY)
    assert result.returncode != 0
    assert CANARY not in result.stdout + result.stderr


@pytest.mark.parametrize("where", ["map", "source"])
def test_duplicate_json_keys_are_rejected_without_value_disclosure(tmp_path, where):
    mapping = setup_source(tmp_path)
    path = tmp_path / ("map.json" if where == "map" else "source.json")
    raw = path.read_text()
    path.write_text(raw[:-1] + ', "duplicate": "' + CANARY + '", "duplicate": 1}')
    if where == "source":
        mapping["sources"][0]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        write_json(tmp_path / "map.json", mapping)
    result = export(tmp_path)
    assert result.returncode != 0
    assert "duplicate_json_key" in result.stdout
    assert CANARY not in result.stdout + result.stderr


@pytest.mark.parametrize("path", ["../outside.json", "/absolute.json", "C:/outside.json", "nested/../source.json"])
def test_source_paths_cannot_escape_explicit_root(tmp_path, path):
    mapping = setup_source(tmp_path)
    mapping["sources"][0]["path"] = path
    write_json(tmp_path / "map.json", mapping)
    result = export(tmp_path)
    assert result.returncode != 0
    assert "invalid_path" in result.stdout
    assert not (tmp_path / "outputs/bundle").exists()


def test_output_traversal_and_overwrites_are_rejected(tmp_path):
    setup_source(tmp_path)
    assert export(tmp_path, "../escape").returncode != 0
    assert export(tmp_path).returncode == 0
    original = (tmp_path / "outputs/bundle/exclusions.json").read_bytes()
    assert export(tmp_path).returncode != 0
    assert (tmp_path / "outputs/bundle/exclusions.json").read_bytes() == original
    assert validate(tmp_path).returncode == 0
    report = (tmp_path / "outputs/validation.json").read_bytes()
    assert validate(tmp_path).returncode != 0
    assert (tmp_path / "outputs/validation.json").read_bytes() == report


@pytest.mark.parametrize("where", ["source", "output", "bundle"])
def test_symlink_components_are_refused(tmp_path, where):
    mapping = setup_source(tmp_path)
    if where == "bundle":
        assert export(tmp_path).returncode == 0
        link, target, is_directory = tmp_path / "linked-bundle", tmp_path / "outputs/bundle", True
    elif where == "source":
        link, target, is_directory = tmp_path / "linked-source.json", tmp_path / "source.json", False
    else:
        link, target, is_directory = tmp_path / "outputs/linked", tmp_path / "outputs", True
    try:
        link.symlink_to(target, target_is_directory=is_directory)
    except OSError:
        pytest.skip("OS does not permit creating synthetic symlinks")
    if where == "source":
        mapping["sources"][0]["path"] = "linked-source.json"
        write_json(tmp_path / "map.json", mapping)
        result = export(tmp_path)
    elif where == "output":
        result = export(tmp_path, "linked/bundle")
    else:
        result = validate(tmp_path, "linked-bundle")
    assert result.returncode != 0
    assert "linked_path" in result.stdout


def replace_projection(tmp_path, name, edit):
    directory = tmp_path / "outputs" / name
    projection = json.loads((directory / "exclusions.json").read_text())
    edit(projection)
    binding = write_json(directory / "exclusions.json", projection)
    receipt = json.loads((directory / "receipt.json").read_text())
    receipt["sha256"]["exclusions.json"] = binding
    write_json(directory / "receipt.json", receipt)


def test_hashes_do_not_make_extra_payload_fields_valid_metadata(tmp_path):
    setup_source(tmp_path)
    assert export(tmp_path).returncode == 0
    replace_projection(tmp_path, "bundle", lambda projection: projection["records"][0].update(labels=CANARY))
    result = validate(tmp_path)
    assert result.returncode != 0
    assert CANARY not in result.stdout + result.stderr
    assert not (tmp_path / "outputs/validation.json").exists()


@pytest.mark.parametrize("initial_exposure", ["development", "none_declared"])
def test_refresh_with_same_identity_keeps_history_and_produces_usable_narrow_registry(tmp_path, initial_exposure):
    mapping = setup_source(tmp_path)
    mapping["sources"][0]["assertions"]["exposure"] = [initial_exposure]
    write_json(tmp_path / "map.json", mapping)
    assert export(tmp_path).returncode == 0
    mapping.update(authority_revision="r2", previous_authority_sha256=hashlib.sha256(
        (tmp_path / "outputs/bundle/exclusions.json").read_bytes()).hexdigest())
    mapping["sources"][0]["assertions"]["exposure"] = ["review"]
    write_json(tmp_path / "map.json", mapping)
    assert export(tmp_path, "refresh", "--previous-bundle", "outputs/bundle").returncode == 0
    result = validate(tmp_path, "outputs/refresh", "--previous-bundle", "outputs/bundle",
                      "--registry-output", "registry.json")
    assert result.returncode == 0, result.stdout + result.stderr
    assert [r["assertions"]["exposure"] for r in read_bundle(tmp_path, "refresh")["records"]] == [
        [initial_exposure], ["review"]]
    assert len(json.loads((tmp_path / "outputs/registry.json").read_text())["entries"]) == 1


@pytest.mark.parametrize("reason", ["development", "reserved_evaluation"])
def test_existing_metadata_preflight_accepts_the_adapted_registry(tmp_path, reason):
    mapping = setup_source(tmp_path)
    mapping["sources"][0]["assertions"].update(reason=reason, reservation="protected")
    write_json(tmp_path / "map.json", mapping)
    assert export(tmp_path).returncode == 0
    assert validate(tmp_path, "outputs/bundle", "--registry-output", "registry.json").returncode == 0
    manifest = {
        "schema_version": 1, "kind": "order_qualification_metadata_manifest", "version": "synthetic-v1",
        "data_origin": "synthetic", "exclusion_registry_sha256": hashlib.sha256(
            (tmp_path / "outputs/registry.json").read_bytes()).hexdigest(),
        "roles": {"custodian": "custodian", "policy_selector": "selector",
                  "independent_evaluator": "evaluator", "reference_reviewer": "reviewer"},
        "custodian_overlap_audits": [], "games": [{
            "game_id": "candidate", "match_id": "match-1", "layout_id": "synthetic-layout",
            "partition": "qualification_evaluation", "exclusion_status": "excluded",
            "historical_holdout_lineage": "protected", "custody_record": {"record_id": "synthetic", "sha256": "a" * 64},
            "exposure": {"capture": "none", "proposal_generation": "no", "developer_inspection": "yes",
                         "policy_selection_access": "unknown", "evaluator_prefreeze_result_access": "unknown",
                         "blind_reviewer_answer_exposure": "unknown"},
            "payload_references": [], "reference_provenance": "missing",
        }],
    }
    write_json(tmp_path / "manifest.json", manifest)
    result = subprocess.run([
        sys.executable, "-B", "-m", "backend.scripts.replay_order_qualification", "preflight",
        "--metadata-manifest", str(tmp_path / "manifest.json"), "--exclusion-registry",
        str(tmp_path / "outputs/registry.json"), "--private-root", str(tmp_path / "outputs"),
        "--output", str(tmp_path / "outputs/preflight.json"),
    ], cwd=ROOT, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    verification = json.loads((tmp_path / "outputs/preflight.json").read_text())["verification"]
    assert verification["metadata_valid"] is True
    assert "evaluation_contains_excluded_match" in verification["metadata_blockers"]
    assert verification["qualification_gate_enabled"] is False


def test_refresh_cannot_erase_a_candidate_sources_reservation_or_exposure(tmp_path):
    mapping = setup_source(tmp_path)
    add_candidate(tmp_path, mapping)
    mapping["sources"][1]["assertions"]["reservation"] = "protected"
    write_json(tmp_path / "map.json", mapping)
    assert export(tmp_path).returncode == 0
    mapping.update(authority_revision="r2", previous_authority_sha256=hashlib.sha256(
        (tmp_path / "outputs/bundle/exclusions.json").read_bytes()).hexdigest())
    mapping["sources"].pop()
    write_json(tmp_path / "map.json", mapping)
    assert export(tmp_path, "refresh", "--previous-bundle", "outputs/bundle").returncode == 0
    result = validate(tmp_path, "outputs/refresh", "--previous-bundle", "outputs/bundle")
    assert result.returncode == 0, result.stdout + result.stderr
    index = json.loads((tmp_path / "outputs/refresh/candidates.json").read_text())
    assert [(r["match_id"], r["assertions"]["exposure"]) for r in index["records"]] == [
        ("candidate-match", ["development"])]
    report = json.loads((tmp_path / "outputs/validation.json").read_text())
    assert report["candidate_dispositions"][0]["blocked"] is True


def test_contradictory_successor_cycle_is_rejected(tmp_path):
    mapping = setup_source(tmp_path)
    add_candidate(tmp_path, mapping)
    mapping["sources"][0]["assertions"].update(
        lineage="retired", successors=[{"namespace": "event", "match_id": "candidate-match"}])
    mapping["sources"][1]["assertions"].update(
        lineage="retired", successors=[{"namespace": "event", "match_id": "match-1"}])
    write_json(tmp_path / "map.json", mapping)
    result = export(tmp_path)
    assert result.returncode != 0
    assert "conflicting_succession" in result.stdout


def test_refresh_cannot_silently_reassign_a_positional_candidate_identity(tmp_path):
    mapping = setup_source(tmp_path)
    add_candidate(tmp_path, mapping)
    write_json(tmp_path / "map.json", mapping)
    assert export(tmp_path).returncode == 0
    mapping.update(authority_revision="r2", previous_authority_sha256=hashlib.sha256(
        (tmp_path / "outputs/bundle/exclusions.json").read_bytes()).hexdigest())
    payload = {"series": [{"games": [{"liquipedia_match_id": "different-match", "game_no": 1}]}]}
    mapping["sources"][1]["sha256"] = write_json(tmp_path / "candidate.json", payload)
    write_json(tmp_path / "map.json", mapping)
    result = export(tmp_path, "refresh", "--previous-bundle", "outputs/bundle")
    assert result.returncode != 0
    assert "conflicting_historical_identity" in result.stdout


@pytest.mark.parametrize("same_match_layout", [True, False])
def test_namespace_collision_preserves_rich_report_without_narrow_registry(tmp_path, same_match_layout):
    mapping = setup_source(tmp_path)
    mapping["contract"]["namespaces"].append("other")
    payload = json.loads((tmp_path / "source.json").read_text())
    if not same_match_layout:
        payload["games"][0]["match_id"] = "other-match"
    source = {**mapping["sources"][0], "source_id": "other-source", "path": "other.json",
              "namespace": "other", "sha256": write_json(tmp_path / "other.json", payload)}
    if not same_match_layout:
        source["layout_id"] = "other-layout"
    mapping["sources"].append(source)
    write_json(tmp_path / "map.json", mapping)
    assert export(tmp_path).returncode == 0
    result = validate(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads((tmp_path / "outputs/validation.json").read_text())
    assert "narrow_registry_namespace_unrepresentable" in report["blockers"]
    assert report["narrow_registry_available"] is False
    assert not (tmp_path / "outputs/registry.json").exists()


def add_explicit_candidate(tmp_path, mapping, source_id, namespace, game, match, *, reason="development",
                           protected=False, aliases=()):
    if namespace not in mapping["contract"]["namespaces"]:
        mapping["contract"]["namespaces"].append(namespace)
    if "experimental_candidates" not in mapping["contract"]["source_kinds"]:
        mapping["contract"]["source_kinds"].append("experimental_candidates")
    payload = {"schema_version": 1, "kind": "original_candidates_for_review",
               "games": [{"game_id": game, "match_id": match, "game_no": 1, "labels": CANARY}]}
    path = f"{source_id}.json"
    mapping["sources"].append({
        "source_id": source_id, "kind": "experimental_candidates", "version": 1,
        "path": path, "sha256": write_json(tmp_path / path, payload), "namespace": namespace,
        "layout_id": f"{source_id}-layout", "assertions": {
            "reservation": "protected" if protected else "unreserved", "exposure": ["development"],
            "reason": reason, "lineage": "none", "aliases": list(aliases), "predecessors": [], "successors": [],
        },
    })


@pytest.mark.parametrize("pair", ["exclusion_candidate", "candidate_candidate"])
@pytest.mark.parametrize("field", ["game_id", "match_id"])
@pytest.mark.parametrize("already_blocked", [False, True])
def test_bare_identity_collisions_include_both_projections_before_filtering(tmp_path, pair, field, already_blocked):
    mapping = setup_source(tmp_path)
    if pair == "exclusion_candidate":
        first_game, first_match = "event::match-1::game1", "match-1"
    else:
        first_game, first_match = "candidate-game", "candidate-match"
        add_explicit_candidate(tmp_path, mapping, "first", "event", first_game, first_match)
    add_explicit_candidate(tmp_path, mapping, "second", "other",
                           first_game if field == "game_id" else "other-game",
                           first_match if field == "match_id" else "other-match", protected=already_blocked)
    write_json(tmp_path / "map.json", mapping)
    result = export(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    result = validate(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads((tmp_path / "outputs/validation.json").read_text())
    assert "narrow_registry_namespace_unrepresentable" in report["blockers"]
    assert report["narrow_registry_available"] is False
    assert all(row["blocked"] for row in report["candidate_dispositions"])
    rows = read_bundle(tmp_path)["records"] + json.loads(
        (tmp_path / "outputs/bundle/candidates.json").read_text())["records"]
    assert {(row["namespace"], row[field]) for row in rows if row[field] == (
        first_game if field == "game_id" else first_match)} == {
            ("event", first_game if field == "game_id" else first_match),
            ("other", first_game if field == "game_id" else first_match),
        }
    result = run_cli("validate", "--input-root", tmp_path, "--bundle", "outputs/bundle",
                     "--output-root", tmp_path / "outputs", "--output", "registry-check.json",
                     "--registry-output", "registry.json")
    assert result.returncode != 0 and "narrow_registry_unavailable" in result.stdout
    assert not (tmp_path / "outputs/registry.json").exists()


@pytest.mark.parametrize("same_match", [False, True])
def test_noncolliding_candidate_identities_keep_narrow_output_usable(tmp_path, same_match):
    mapping = setup_source(tmp_path)
    add_explicit_candidate(tmp_path, mapping, "first", "event", "candidate-game", "candidate-match")
    add_explicit_candidate(tmp_path, mapping, "second", "event" if same_match else "other",
                           "other-game", "candidate-match" if same_match else "other-match")
    write_json(tmp_path / "map.json", mapping)
    assert export(tmp_path).returncode == 0
    result = validate(tmp_path, "outputs/bundle", "--registry-output", "registry.json")
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads((tmp_path / "outputs/validation.json").read_text())
    assert report["blockers"] == []
    assert report["narrow_registry_available"] is True
    assert all(not row["blocked"] for row in report["candidate_dispositions"])


@pytest.mark.parametrize("reason", ["retired_holdout", "reserved_evaluation", "development"])
@pytest.mark.parametrize("connected", [False, True])
def test_candidate_positive_reasons_restrict_the_whole_connected_identity(tmp_path, reason, connected):
    mapping = setup_source(tmp_path)
    add_explicit_candidate(tmp_path, mapping, "first", "event", "candidate-game", "candidate-match", reason=reason)
    if connected:
        add_explicit_candidate(tmp_path, mapping, "second", "event", "other-game", "other-match",
                               aliases=[{"namespace": "event", "match_id": "candidate-match"}])
    write_json(tmp_path / "map.json", mapping)
    result = export(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert validate(tmp_path).returncode == 0
    report = json.loads((tmp_path / "outputs/validation.json").read_text())
    restricted = reason != "development"
    assert all(row["blocked"] is restricted for row in report["candidate_dispositions"])
    assert all(("historical_reservation" in row["reasons"]) is restricted
               for row in report["candidate_dispositions"])
    assert ("narrow_registry_candidate_restriction_unrepresentable" in report["blockers"]) is restricted
    assert report["narrow_registry_available"] is (not restricted and not connected)
    rows = json.loads((tmp_path / "outputs/bundle/candidates.json").read_text())["records"]
    assert rows[0]["assertions"]["reason"] == reason
    assert rows[0]["assertions"]["reservation"] == "unreserved"
    assert rows[0]["assertions"]["lineage"] == "none"


def test_same_namespace_historical_layout_conflict_is_still_rejected(tmp_path):
    mapping = setup_source(tmp_path)
    assert export(tmp_path).returncode == 0
    mapping.update(authority_revision="r2", previous_authority_sha256=hashlib.sha256(
        (tmp_path / "outputs/bundle/exclusions.json").read_bytes()).hexdigest())
    mapping["sources"][0]["layout_id"] = "different-layout"
    write_json(tmp_path / "map.json", mapping)
    assert export(tmp_path, "refresh", "--previous-bundle", "outputs/bundle").returncode == 0
    result = validate(tmp_path, "outputs/refresh", "--previous-bundle", "outputs/bundle")
    assert result.returncode != 0
    assert "conflicting_historical_identity" in result.stdout


@pytest.mark.parametrize("restriction", ["protected", "aliases", "predecessors", "successors"])
def test_candidate_restrictions_cannot_be_omitted_from_requested_registry(tmp_path, restriction):
    mapping = setup_source(tmp_path)
    add_candidate(tmp_path, mapping)
    assertion = mapping["sources"][1]["assertions"]
    if restriction == "protected":
        assertion["reservation"] = "protected"
    else:
        assertion[restriction] = [{"namespace": "event", "match_id": "match-1"}]
        if restriction != "aliases":
            assertion["lineage"] = "successor" if restriction == "predecessors" else "retired"
    write_json(tmp_path / "map.json", mapping)
    assert export(tmp_path).returncode == 0
    result = validate(tmp_path, "outputs/bundle", "--registry-output", "registry.json")
    assert result.returncode != 0
    assert "narrow_registry_unavailable" in result.stdout
    assert validate(tmp_path).returncode == 0
    report = json.loads((tmp_path / "outputs/validation.json").read_text())
    assert report["candidate_dispositions"][0]["blocked"] is True
    assert "historical_reservation" in report["candidate_dispositions"][0]["reasons"]
    assert report["narrow_registry_available"] is False
    assert not (tmp_path / "outputs/registry.json").exists()


@pytest.mark.parametrize("reason,restricted", [
    ("retired_holdout", True), ("reserved_evaluation", True), ("development", False),
])
def test_candidate_reason_independently_restricts_fresh_contradictory_declarations(tmp_path, reason, restricted):
    mapping = setup_source(tmp_path)
    add_candidate(tmp_path, mapping)
    mapping["sources"][1]["assertions"].update(reservation="unreserved", reason=reason, lineage="none")
    write_json(tmp_path / "map.json", mapping)
    assert export(tmp_path).returncode == 0
    assert validate(tmp_path).returncode == 0
    report = json.loads((tmp_path / "outputs/validation.json").read_bytes())
    candidate = report["candidate_dispositions"][0]
    assert candidate["blocked"] is restricted
    assert ("historical_reservation" in candidate["reasons"]) is restricted
    assert report["narrow_registry_available"] is not restricted
    assert ("narrow_registry_candidate_restriction_unrepresentable" in report["blockers"]) is restricted
    result = run_cli("validate", "--input-root", tmp_path, "--bundle", "outputs/bundle",
                     "--output-root", tmp_path / "outputs", "--output", "registry-attempt.json",
                     "--registry-output", "registry.json")
    assert (result.returncode != 0) is restricted
    assert (tmp_path / "outputs/registry.json").exists() is not restricted


@pytest.mark.parametrize("reason", ["retired_holdout", "reserved_evaluation"])
def test_candidate_reason_restrictions_propagate_to_connected_identities(tmp_path, reason):
    mapping = setup_source(tmp_path)
    add_candidate(tmp_path, mapping, match="restricted-match")
    restricted = mapping["sources"][1]
    restricted["assertions"].update(reason=reason, aliases=[{"namespace": "event", "match_id": "connected-match"}])
    other = json.loads(json.dumps(restricted))
    other.update(source_id="connected-source", path="connected.json")
    other["assertions"].update(reason="development", aliases=[])
    other["sha256"] = write_json(tmp_path / "connected.json", {"series": [{"games": [{
        "liquipedia_match_id": "connected-match", "game_no": 1, "blue_team": CANARY}]}]})
    mapping["sources"].append(other)
    write_json(tmp_path / "map.json", mapping)
    assert export(tmp_path).returncode == 0
    assert validate(tmp_path).returncode == 0
    report = json.loads((tmp_path / "outputs/validation.json").read_bytes())
    assert len(report["candidate_dispositions"]) == 2
    assert all(row["blocked"] and "historical_reservation" in row["reasons"] for row in report["candidate_dispositions"])
    assert report["narrow_registry_available"] is False


@pytest.mark.parametrize("candidate_source", [True, False])
@pytest.mark.parametrize("contradiction", [True, False])
def test_concurrent_match_exposure_assertions_are_reconciled(tmp_path, candidate_source, contradiction):
    mapping = setup_source(tmp_path)
    mapping["sources"][0]["assertions"]["exposure"] = ["none_declared" if contradiction else "development"]
    if candidate_source:
        add_candidate(tmp_path, mapping, match="match-1")
    else:
        payload = json.loads((tmp_path / "source.json").read_text())
        payload["games"][0].update(game_id="event::match-1::game2", game_no=2)
        mapping["sources"].append({**mapping["sources"][0], "source_id": "second-source",
                                   "path": "second.json", "sha256": write_json(tmp_path / "second.json", payload),
                                   "assertions": {**mapping["sources"][0]["assertions"]}})
    mapping["sources"][1]["assertions"]["exposure"] = ["review"]
    write_json(tmp_path / "map.json", mapping)
    result = export(tmp_path)
    if contradiction:
        assert result.returncode != 0
        assert "conflicting_exposure" in result.stdout
        assert not (tmp_path / "outputs/bundle").exists()
    else:
        assert result.returncode == 0, result.stdout + result.stderr
        assert validate(tmp_path).returncode == 0
