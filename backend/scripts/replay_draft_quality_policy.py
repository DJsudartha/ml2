"""Replay a frozen draft-quality policy; never trains, promotes or activates a model."""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import date, datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import random
import re
import statistics
import uuid

STAGES = {"B1": ("blue", 1), "R1,R2": ("red", 2), "B2,B3": ("blue", 2),
          "R3": ("red", 1), "R4": ("red", 1), "B4,B5": ("blue", 2), "R5": ("red", 1)}
STRATA = ("stage", "side", "patch_evidence", "coverage")
NUMBERS = ("top_k", "precision_target", "min_matches", "min_matches_per_stratum",
           "min_response_coverage", "min_judgment_coverage", "non_regression_margin",
           "confidence", "bootstrap_replicates", "bootstrap_seed", "max_interval_width")
FAILURE_ACTION = "Check the pinned input versions, hashes, selection and policy; keep the gate disabled."


class InvalidInput(ValueError):
    pass


def require(condition, code="schema_invalid"):
    if not condition:
        raise InvalidInput(code)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def is_hash(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def text(value):
    require(isinstance(value, str) and 0 < len(value) <= 200 and not any(ord(c) < 32 for c in value))
    return value


def day(value):
    require(isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value), "date_precision_invalid")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise InvalidInput("date_precision_invalid") from exc


def header(payload, kind):
    require(isinstance(payload, dict) and type(payload.get("schema_version")) is int
            and payload["schema_version"] == 1)
    require(payload.get("kind") == kind, "policy_kind_mismatch")
    require(isinstance(payload.get("version"), str)
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", payload["version"]), "version_invalid")


def resolve_path(path, *, strict=False):
    try:
        return path.resolve(strict=strict)
    except (OSError, RuntimeError) as exc:
        raise InvalidInput("path_resolution_failed") from exc


def local_path(root, name, *, must_exist=False):
    require(isinstance(name, str) and name and not Path(name).is_absolute(), "unsafe_path")
    target = resolve_path(root / name)
    require(target != root and target.is_relative_to(root), "unsafe_path")
    return resolve_path(target, strict=True) if must_exist else target


def read_json(path, expected):
    require(is_hash(expected), "input_integrity_mismatch")
    with path.open("rb") as handle:
        raw = handle.read(10 * 1024 * 1024 + 1)
    require(len(raw) <= 10 * 1024 * 1024, "input_too_large")
    require(digest(raw) == expected, "input_integrity_mismatch")

    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result)
            result[key] = value
        return result

    def reject_constant(_):
        raise InvalidInput("schema_invalid")

    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=reject_constant)
    except RecursionError as exc:
        raise InvalidInput("json_nesting_exceeded") from exc


def read_artifact(root, references, name, checked):
    ref = references[name]
    require(isinstance(ref, dict) and set(ref) == {"path", "sha256"})
    payload = read_json(local_path(root, ref["path"], must_exist=True), ref["sha256"])
    checked[name] = ref["sha256"]
    return payload


def option(heroes, size):
    require(isinstance(heroes, list) and len(heroes) == size)
    normalized = tuple(sorted(text(hero) for hero in heroes))
    require(len(set(normalized)) == size)
    return normalized


def validate_policy(policy, *, professional=False):
    header(policy, "recommendation_quality_policy")
    if professional:
        undefined = [key for key in ("metric_version", "pair_scoring") if policy.get(key) is None]
        if undefined:
            return undefined
    require(policy.get("metric_version") == ("source_match_certified_option_precision_v1" if professional else
                                             "match_certified_option_precision_v1"), "metric_version_mismatch")
    require(policy.get("pair_scoring") == "unordered_exact_option_v1", "metric_version_mismatch")
    required = (*NUMBERS, "required_strata", *(("statistical_unit", "uncertainty_method") if professional else ()))
    missing = [key for key in required if key not in policy or (professional and policy[key] is None)]
    if missing:
        return missing
    if professional:
        require(policy["statistical_unit"] == "source_match"
                and policy["uncertainty_method"] == "paired_source_match_cluster_percentile_bootstrap_v1",
                "unsupported_statistical_policy")
    allowed = {"stage": set(STAGES), "side": {"blue", "red"},
               "patch_evidence": {"declared_nonhistorical"} if professional else {"verified", "patch_neutral", "unknown"},
               "coverage": {"supported", "limited", "fallback"}}
    require(isinstance(policy["required_strata"], dict) and set(policy["required_strata"]) == set(STRATA),
            "policy_invalid")
    for key, values in policy["required_strata"].items():
        require(isinstance(values, list) and values and all(isinstance(value, str) for value in values)
                and len(values) == len(set(values)) and set(values) <= allowed[key], "policy_invalid")
    for key in ("top_k", "min_matches", "min_matches_per_stratum", "bootstrap_replicates", "bootstrap_seed"):
        require(type(policy[key]) is int, "policy_invalid")
    require(1 <= policy["top_k"] <= 20 and policy["min_matches"] >= 2
            and policy["min_matches_per_stratum"] >= 2 and 1000 <= policy["bootstrap_replicates"] <= 100000
            and 0 <= policy["bootstrap_seed"] <= 2**32 - 1, "policy_invalid")
    for key in ("precision_target", "min_response_coverage", "min_judgment_coverage",
                "non_regression_margin", "confidence", "max_interval_width"):
        try:
            require(type(policy[key]) in (int, float) and math.isfinite(policy[key]), "policy_invalid")
        except OverflowError as exc:
            raise InvalidInput("policy_invalid") from exc
    require(0 < policy["precision_target"] <= 1 and 0 < policy["min_response_coverage"] <= 1
            and 0 < policy["min_judgment_coverage"] <= 1 and 0 <= policy["non_regression_margin"] < 1
            and 0.5 < policy["confidence"] < 1 and 0 < policy["max_interval_width"] <= 1, "policy_invalid")
    return []


def identity_selection(selection):
    require(isinstance(selection, list), "selection_mismatch")
    selected = {}
    for identity in selection:
        require(isinstance(identity, dict) and set(identity) == {"case_id", "match_id"}, "selection_mismatch")
        case_id, match_id = text(identity["case_id"]), text(identity["match_id"])
        require(case_id not in selected, "selection_mismatch")
        selected[case_id] = match_id
    return selected


def validate_cases(benchmark, selected, synthetic):
    header(benchmark, "expert_draft_quality_benchmark")
    require(type(benchmark.get("synthetic")) is bool and benchmark["synthetic"] == synthetic, "provenance_mismatch")
    require(isinstance(benchmark.get("cases"), list))
    cases = {}
    for case in benchmark["cases"]:
        require(isinstance(case, dict))
        case_id, match_id = text(case.get("case_id")), text(case.get("match_id"))
        require(case_id not in cases and selected.get(case_id) == match_id, "selection_mismatch")
        require(case.get("stage") in STAGES and case.get("side") == STAGES[case["stage"]][0])
        require(case.get("patch_evidence") in ("verified", "patch_neutral", "unknown"))
        require(case.get("coverage") in ("supported", "limited", "fallback"))
        for key in ("eligible_heroes", "unavailable_heroes"):
            require(isinstance(case.get(key), list))
            names = [text(hero) for hero in case[key]]
            require(len(names) == len(set(names)))
        available = set(case["eligible_heroes"]) - set(case["unavailable_heroes"])
        require(len(available) >= STAGES[case["stage"]][1], "legality_universe_invalid")
        require(case.get("review_provenance") in ("independent", "proposal_assisted", "unreviewed"))
        require(case.get("review_record_sha256") is None or is_hash(case["review_record_sha256"]))
        require(case.get("eligibility_evidence_sha256") is None or is_hash(case["eligibility_evidence_sha256"]))
        if case.get("reviewed_on") is not None:
            day(case["reviewed_on"])
        require(isinstance(case.get("options"), list))
        seen = set()
        for judged in case["options"]:
            require(isinstance(judged, dict) and set(judged) == {"heroes", "judgment", "composition"})
            heroes = option(judged["heroes"], STAGES[case["stage"]][1])
            require(heroes not in seen)
            seen.add(heroes)
            require(judged["judgment"] in ("acceptable", "unacceptable", "unjudged"))
            require(judged["composition"] in ("pass", "fail", "unjudged"))
            require(judged["judgment"] != "acceptable" or
                    (set(heroes) <= available and judged["composition"] != "fail"), "benchmark_inconsistent")
        cases[case_id] = case
    require(set(cases) == set(selected), "selection_mismatch")
    return cases


def interval(values, policy):
    mean = statistics.fmean(values)
    if min(values) == max(values):
        low = high = lower = mean
    else:
        rng = random.Random(policy["bootstrap_seed"])
        samples = sorted(statistics.fmean(rng.choices(values, k=len(values)))
                         for _ in range(policy["bootstrap_replicates"]))

        def quantile(probability):
            position = probability * (len(samples) - 1)
            index = int(position)
            return samples[index] + (samples[min(index + 1, len(samples) - 1)] - samples[index]) * (position - index)

        lower = quantile(1 - policy["confidence"])
        low = quantile((1 - policy["confidence"]) / 2)
        high = quantile((1 + policy["confidence"]) / 2)
    return {"mean": mean, "lower_bound": lower, "central_interval": [low, high], "interval_width": high - low}


def score(case, emitted, policy):
    require(isinstance(emitted, list))
    size = STAGES[case["stage"]][1]
    available = set(case["eligible_heroes"]) - set(case["unavailable_heroes"])
    expected = min(policy["top_k"], math.comb(len(available), size))
    options = [option(heroes, size) for heroes in emitted]
    require(len(options) == len(set(options)) and len(options) <= expected, "replay_invalid")
    judgments = {option(row["heroes"], size): row for row in case["options"]}
    row = {"match_id": case["match_id"], "expected": expected, "emitted": len(options),
           "acceptable": 0, "unacceptable": 0, "unjudged": 0, "illegal": 0,
           "composition_fail": 0, "composition_unjudged": 0, "responded": int(bool(options)),
           "partial": int(0 < len(options) < expected)}
    for heroes in options:
        judged = judgments.get(heroes, {"judgment": "unjudged", "composition": "unjudged"})
        row[judged["judgment"]] += 1
        row["illegal"] += int(not set(heroes) <= available)
        row["composition_fail"] += int(judged["composition"] == "fail")
        row["composition_unjudged"] += int(judged["composition"] == "unjudged")
    return row


def summarize(rows, policy):
    counts = {key: sum(row[key] for row in rows) for key in
              ("expected", "emitted", "acceptable", "unacceptable", "unjudged", "illegal",
               "composition_fail", "composition_unjudged", "responded", "partial")}
    matches = defaultdict(lambda: [0, 0])
    for row in rows:
        matches[row["match_id"]][0] += row["acceptable"]
        matches[row["match_id"]][1] += row["expected"]
    scores = {key: value[0] / value[1] for key, value in matches.items()}
    judged = counts["acceptable"] + counts["unacceptable"]
    precision_interval = interval(list(scores.values()), policy)
    return {
        "case_count": len(rows), "match_count": len(matches), **counts,
        "abstained_cases": len(rows) - counts["responded"],
        "response_coverage": counts["responded"] / len(rows),
        "judgment_coverage": judged / counts["emitted"] if counts["emitted"] else 0.0,
        "judged_precision": counts["acceptable"] / judged if judged else None,
        "certified_precision": precision_interval["mean"],
        "precision_interval": precision_interval,
    }, scores


def evaluate_group(cases, outputs, policy, minimum):
    metrics, scores = {}, {}
    for arm in ("candidate", "incumbent"):
        rows = [score(case, outputs.get(case_id, {}).get(arm, []), policy) for case_id, case in cases.items()]
        metrics[arm], scores[arm] = summarize(rows, policy)
    paired = interval([scores["candidate"][key] - scores["incumbent"][key] for key in scores["candidate"]], policy)
    reasons = []
    if metrics["candidate"]["match_count"] < minimum:
        reasons.append("insufficient_independent_matches")
    for arm in ("candidate", "incumbent"):
        m = metrics[arm]
        if m["response_coverage"] < policy["min_response_coverage"]:
            reasons.append(arm + "_response_coverage")
        if m["judgment_coverage"] < policy["min_judgment_coverage"]:
            reasons.append(arm + "_judgment_coverage")
        if m["illegal"] or m["composition_fail"] or m["composition_unjudged"] or m["partial"]:
            reasons.append(arm + "_legality_or_composition")
    if metrics["candidate"]["precision_interval"]["lower_bound"] < policy["precision_target"]:
        reasons.append("precision_below_target")
    if paired["lower_bound"] < -policy["non_regression_margin"]:
        reasons.append("non_regression_not_established")
    if (metrics["candidate"]["precision_interval"]["interval_width"] > policy["max_interval_width"]
            or paired["interval_width"] > policy["max_interval_width"]):
        reasons.append("uncertainty_too_wide")
    return metrics, {"paired_match_difference": paired["mean"], **paired}, sorted(set(reasons))


def replay(manifest_path, expected):
    root = resolve_path(manifest_path, strict=True).parent
    manifest = read_json(manifest_path, expected)
    if isinstance(manifest, dict) and manifest.get("kind") == "professional_prefix_quality_manifest":
        return professional_quality_replay(root, manifest, expected)
    header(manifest, "draft_quality_manifest")
    require(type(manifest.get("synthetic")) is bool)
    synthetic = manifest["synthetic"]
    require(isinstance(manifest.get("artifacts"), dict) and "policy" in manifest["artifacts"]
            and "benchmark" in manifest["artifacts"])
    refs, checked = manifest["artifacts"], {"manifest": expected}
    # Validate identity-only selection before opening any corresponding benchmark payload.
    selection = identity_selection(manifest.get("selection"))
    policy = read_artifact(root, refs, "policy", checked)
    missing = validate_policy(policy)
    base = {"kind": "recommendation_quality_policy_report", "lineage": checked, "synthetic": synthetic,
            "policy_version": policy["version"], "metric_version": policy["metric_version"],
            "pair_scoring": policy["pair_scoring"], "activation": "not_attempted",
            "source_evidence_bytes_checked": False, "scope": "recommendation_quality_only",
            "metric_denominators": {
                "judged_precision": "acceptable_plus_unacceptable_emitted_options",
                "certified_precision": "equal_weight_match_rates_over_frozen_expected_option_slots",
                "response_coverage": "frozen_benchmark_cases", "judgment_coverage": "all_emitted_options"},
            "statistical_assumptions": {
                "resampling_unit": "independent_match", "within_match_dependence": "preserved",
                "interval_scope": "approximate_observed_between_match_variation",
                "unseen_rare_failures": "not_ruled_out_by_degenerate_bootstrap",
                "strata": "all_observed_one_dimensional_categories_from_frozen_selection"}}
    reasons = ["synthetic_evidence"] if synthetic else []
    if missing:
        return {**base, "status": "disabled", "missing_policy_fields": missing, "replay_bytes_checked": False,
                "release_gate": {"enabled": False, "reasons": [
                    "policy_definition_incomplete" if "required_strata" in missing else "numerical_policy_incomplete"]}}
    benchmark = read_artifact(root, refs, "benchmark", checked)
    cases = validate_cases(benchmark, selection, synthetic)
    base["benchmark_version"] = benchmark["version"]
    base["benchmark_counts"] = {"cases": len(cases), "matches": len({c["match_id"] for c in cases.values()})}
    base["declared_review_provenance"] = {
        value: sum(c["review_provenance"] == value for c in cases.values())
        for value in ("independent", "proposal_assisted", "unreviewed")}
    approval = None
    if "approval" in refs:
        approval = read_artifact(root, refs, "approval", checked)
        require(isinstance(approval, dict) and set(approval) == {
            "schema_version", "kind", "status", "policy_sha256", "benchmark_sha256",
            "approved_on", "reference", "independent_evidence_verified"
        } and approval.get("schema_version") == 1
            and approval.get("kind") == "recommendation_quality_policy_approval", "approval_invalid")
        require(approval["status"] in ("proposed", "approved", "rejected")
                and type(approval["independent_evidence_verified"]) is bool, "approval_invalid")
        reference = approval["reference"]
        require(reference is None or (isinstance(reference, str) and 0 < len(reference) <= 200
                                      and not any(ord(c) < 32 for c in reference)), "approval_invalid")
        require(approval.get("policy_sha256") == checked["policy"] and
                approval.get("benchmark_sha256") == checked["benchmark"], "approval_lineage_mismatch")
        if approval["status"] == "approved":
            require(isinstance(approval["approved_on"], str) and isinstance(reference, str), "approval_invalid")
    approved = bool(approval and approval.get("status") == "approved"
                    and approval.get("reference") and approval.get("independent_evidence_verified") is True)
    if approved:
        day(approval["approved_on"])
    else:
        reasons.append("policy_not_approved")
    freeze = manifest.get("freeze", {})
    require(isinstance(freeze, dict), "freeze_invalid")
    if (not all(freeze.get(key) is True for key in ("policy_before_results", "judgments_before_results",
                                                   "benchmark_before_results", "excluded_from_development"))
            or freeze.get("earlier_result_exposure") != "none"):
        reasons.append("result_exposure_or_unfrozen_evidence")
    if not cases or any(case["review_provenance"] != "independent" or not case.get("review_record_sha256")
                        or not case.get("reviewed_on") for case in cases.values()):
        reasons.append("missing_independent_expert_evidence")
    if any(not case.get("eligibility_evidence_sha256") or case["patch_evidence"] == "unknown"
           for case in cases.values()):
        reasons.append("unverified_case_evidence")
    if "replay" not in refs:
        reasons.append("missing_replay")
    if not cases or "replay" not in refs or (reasons and not synthetic):
        return {**base, "status": "disabled", "replay_bytes_checked": False,
                "release_gate": {"enabled": False, "reasons": sorted(set(reasons))}}
    results = read_artifact(root, refs, "replay", checked)
    header(results, "recommendation_quality_replay")
    require(type(results.get("synthetic")) is bool and results["synthetic"] == synthetic
            and results.get("policy_sha256") == checked["policy"]
            and results.get("benchmark_sha256") == checked["benchmark"], "replay_lineage_mismatch")
    seen_on = day(results["results_first_seen_on"])
    if approved:
        require(day(approval["approved_on"]) <= seen_on, "chronology_mismatch")
    require(all(not case.get("reviewed_on") or day(case["reviewed_on"]) <= seen_on
                for case in cases.values()), "chronology_mismatch")
    if results.get("judgments_hidden_from_recommender") is not True:
        reasons.append("recommender_exposed_to_judgments")
    outputs = {}
    require(isinstance(results.get("cases"), list))
    for row in results["cases"]:
        require(isinstance(row, dict) and set(row) == {"case_id", "candidate", "incumbent"})
        require(row["case_id"] in cases and row["case_id"] not in outputs, "selection_mismatch")
        outputs[row["case_id"]] = row
    metrics, comparison, failures = evaluate_group(cases, outputs, policy, policy["min_matches"])
    strata = {}
    for dimension in STRATA:
        strata[dimension] = {}
        values = set(policy["required_strata"][dimension]) | {case[dimension] for case in cases.values()}
        for value in sorted(values):
            subset = {key: case for key, case in cases.items() if case[dimension] == value}
            if not subset:
                strata[dimension][value] = {"failures": ["missing_required_stratum"]}
                failures.append("missing_required_stratum")
                continue
            group_metrics, group_comparison, group_failures = evaluate_group(
                subset, outputs, policy, policy["min_matches_per_stratum"])
            strata[dimension][value] = {"metrics": group_metrics, "comparison": group_comparison,
                                       "failures": group_failures}
            failures.extend(group_failures)
    failures = sorted(set(failures))
    return {**base, "status": "evaluated", "replay_bytes_checked": True,
            "metric_checks_passed": not failures, "metric_failures": failures,
            "metrics": metrics, "comparison": comparison, "strata": strata,
            "statistical_unit": "independent_match", "interval_method": "paired_match_cluster_percentile_bootstrap_v1",
            "confidence": policy["confidence"], "bootstrap_replicates": policy["bootstrap_replicates"],
            "bootstrap_seed": policy["bootstrap_seed"],
            "release_gate": {"enabled": not reasons and not failures, "reasons": sorted(set(reasons + failures))}}


def relayed_verbal_signoff(root, signoff, charter, checked):
    header(signoff, "benchmark_declaration_relayed_verbal_signoff")
    require(set(signoff) == {"schema_version", "kind", "version", "scope", "unsigned_charter",
                             "approval_attestation", "approved_statement_sha256"}, "signoff_invalid")
    require(signoff["scope"] == "declared_nonhistorical_benchmark_only", "signoff_scope_invalid")
    unsigned = read_artifact(root, signoff, "unsigned_charter", checked)
    require(unsigned == {**charter, "expert_signoff": None}, "signoff_lineage_mismatch")
    approval = read_artifact(root, signoff, "approval_attestation", checked)
    require(isinstance(approval, dict) and approval.get("schema_version") == 1
            and type(approval["schema_version"]) is int
            and approval.get("kind") == "user_relayed_final_verbal_benchmark_approval"
            and approval.get("approval_status") == "final_verbal_approval_user_relayed", "signoff_invalid")
    required = {"expert_id", "approved_statement_verbatim", "approved_statement_sha256", "relay_source",
                "direct_expert_contact", "independent_identity_authentication", "cryptographic_signature",
                "verbal_signoff_at", "verbal_signoff_day", "recorded_at", "recorded_timezone",
                "source_package_receipt_sha256", "unsigned_charter_sha256", "approved_declaration_sha256",
                "unchanged_hero_universe_sha256", "numerical_policy_approved", "activation_authorized"}
    require(required <= set(approval), "signoff_incomplete")
    require(text(approval["expert_id"]).strip()
            and approval["relay_source"] == "user_instruction_in_current_chat", "signoff_provenance_invalid")
    require(all(approval[key] is False for key in ("direct_expert_contact", "independent_identity_authentication",
                                                 "cryptographic_signature")), "signoff_provenance_invalid")
    require(approval["numerical_policy_approved"] is False and approval["activation_authorized"] is False,
            "signoff_scope_invalid")
    require(approval["verbal_signoff_at"] is None and approval["verbal_signoff_day"] is None,
            "signoff_event_time_invalid")
    require(text(approval["recorded_timezone"]).strip(), "signoff_recording_time_invalid")
    recorded = approval["recorded_at"]
    require(isinstance(recorded, str) and re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})", recorded),
        "signoff_recording_time_invalid")
    try:
        require(datetime.fromisoformat(recorded).utcoffset() is not None, "signoff_recording_time_invalid")
    except ValueError as exc:
        raise InvalidInput("signoff_recording_time_invalid") from exc
    statement = approval["approved_statement_verbatim"]
    require(isinstance(statement, str) and len(statement) <= 10000
            and checked["declaration"] in statement
            and "nonhistorical organized five-player benchmark" in statement,
            "signoff_content_invalid")
    statement_hash = digest(statement.encode("utf-8"))
    require(is_hash(signoff["approved_statement_sha256"])
            and statement_hash == signoff["approved_statement_sha256"] == approval["approved_statement_sha256"],
            "signoff_content_mismatch")
    require(is_hash(approval["source_package_receipt_sha256"]), "signoff_lineage_mismatch")
    require(approval["unsigned_charter_sha256"] == checked["unsigned_charter"]
            and approval["approved_declaration_sha256"] == checked["declaration"]
            and approval["unchanged_hero_universe_sha256"] == checked["hero_universe"], "signoff_lineage_mismatch")
    return {"approval_method": "user_relayed_final_verbal", "approval_structurally_validated": True,
            "approval_identity_authenticated": False, "approval_event_time_known": False}


def declared_charter(root, charter, checked):
    header(charter, "declared_nonhistorical_expert_charter")
    require(set(charter) == {"schema_version", "kind", "version", "patch", "ruleset",
                             "declaration", "expert_signoff"}, "charter_invalid")
    require(text(charter["patch"]).strip() and text(charter["ruleset"]).strip(), "charter_invalid")
    declaration = read_artifact(root, charter, "declaration", checked)
    header(declaration, "nonhistorical_benchmark_declaration")
    require(set(declaration) == {"schema_version", "kind", "version", "patch", "ruleset",
                                "source_authority", "rules", "hero_universe", "benchmark_exclusions",
                                "official_eligibility_status", "official_disables_status", "acceptance_record",
                                "source_records", "historical_restriction_note"}, "declaration_invalid")
    require(declaration["patch"] == charter["patch"] and declaration["ruleset"] == charter["ruleset"],
            "declaration_lineage_mismatch")
    require(declaration["source_authority"] == "declared_notes_not_publisher_verified"
            and declaration["official_eligibility_status"] == "unknown"
            and declaration["official_disables_status"] == "unknown", "declaration_authority_invalid")
    require(isinstance(declaration["rules"], list) and declaration["rules"]
            and all(text(rule).strip() for rule in declaration["rules"]), "declaration_invalid")
    text(declaration["historical_restriction_note"])
    sources = declaration["source_records"]
    require(isinstance(sources, list) and sources, "evidence_binding_missing")
    for reference in sources:
        require(isinstance(reference, dict) and set(reference) == {"record_id", "sha256"}
                and text(reference["record_id"]).strip() and is_hash(reference["sha256"]),
                "evidence_binding_missing")
    universe = read_artifact(root, declaration, "hero_universe", checked)
    require(isinstance(universe, dict) and universe.get("kind") == "proposed_expert_scenario_hero_universe"
            and type(universe.get("schema_version")) is int and universe["schema_version"] == 1,
            "declared_universe_invalid")
    heroes = universe.get("proposed_allowed_heroes")
    require(isinstance(heroes, list) and heroes and all(text(hero).strip() for hero in heroes)
            and len(set(heroes)) == len(heroes), "declared_universe_invalid")
    excluded = declaration["benchmark_exclusions"]
    require(isinstance(excluded, list) and all(text(hero).strip() for hero in excluded)
            and len(set(excluded)) == len(excluded) and set(excluded) <= set(heroes), "declared_exclusions_invalid")
    acceptance = read_artifact(root, declaration, "acceptance_record", checked)
    require(isinstance(acceptance, dict), "acceptance_record_invalid")
    approval_metadata = {"approval_structurally_validated": False}
    if charter["expert_signoff"] is not None:
        signoff = read_artifact(root, charter, "expert_signoff", checked)
        if isinstance(signoff, dict) and signoff.get("kind") == "benchmark_declaration_relayed_verbal_signoff":
            approval_metadata = relayed_verbal_signoff(root, signoff, charter, checked)
        else:
            header(signoff, "benchmark_declaration_signoff")
            require(set(signoff) == {"schema_version", "kind", "version", "status", "declaration_sha256",
                                "signer_id", "signed_on"} and signoff["status"] == "signed", "signoff_invalid")
            require(signoff["declaration_sha256"] == checked["declaration"], "signoff_lineage_mismatch")
            require(text(signoff["signer_id"]).strip(), "signoff_invalid")
            day(signoff["signed_on"])
            approval_metadata = {"approval_method": "dated_declaration_signoff",
                                 "approval_structurally_validated": True, "approval_identity_authenticated": False}
    return {**approval_metadata, "charter_scope": "declared_nonhistorical", "declaration_artifact_bytes_checked": True,
            "source_evidence_bytes_checked": False, "declared_universe_count": len(heroes),
            "declared_available_count": len(heroes) - len(excluded),
            "official_eligibility_status": "unknown", "official_disables_status": "unknown",
            "historical_restriction_applied": False}


def charter_preflight(charter_path, expected):
    checked = {"charter": expected}
    charter = read_json(charter_path, expected)
    metadata = declared_charter(charter_path.parent, charter, checked)
    pending = ["expert_signoff_missing"] if charter["expert_signoff"] is None else []
    return {"kind": "declared_charter_preflight_report", "status": "pending" if pending else "validated",
            "lineage": checked, **metadata, "pending": pending, "charter_version": charter["version"],
            "scenario_bytes_checked": False, "scenario_preflight_performed": False, "evaluation_performed": False,
            "activation": "not_attempted", "release_gate": {"enabled": False, "reasons": pending +
                ["scenario_preflight_not_performed", "scenario_evaluation_policy_unresolved"]}}


def professional_prefix_provenance(rows):
    matches, games, families, aliases, alias_matches = {}, set(), {}, {}, {}
    preparations = {"machine_prepared": 0, "human_prepared": 0}
    reviews = dict.fromkeys(("unrecorded", "reviewed_as_presented", "accepted", "rejected"), 0)
    alias_count = 0
    for row in rows:
        require(row["context_preparation"] in preparations, "context_preparation_invalid")
        preparations[row["context_preparation"]] += 1
        review = row["context_review"]
        require(isinstance(review, dict) and set(review) == {"status", "record"}
                and review["status"] in reviews, "context_review_invalid")
        reviews[review["status"]] += 1
        if review["status"] == "unrecorded":
            require(review["record"] is None, "context_review_invalid")
        else:
            record = review["record"]
            require(row["judgment_author_id"] is not None
                    and isinstance(record, dict) and set(record) == {"record_id", "sha256"}
                    and text(record["record_id"]).strip() and is_hash(record["sha256"]), "context_review_invalid")
        source = row["source"]
        require(isinstance(source, dict) and set(source) == {
            "namespace", "canonical_match_id", "canonical_game_id", "aliases", "record_id", "sha256"},
            "professional_source_invalid")
        require(all(text(source[key]).strip() for key in
                    ("namespace", "canonical_match_id", "canonical_game_id", "record_id"))
                and is_hash(source["sha256"]), "professional_source_invalid")
        match = (source["namespace"], source["canonical_match_id"])
        game = (*match, source["canonical_game_id"])
        require(matches.get(match, row["split"]) == row["split"], "source_match_split_leakage")
        matches[match] = row["split"]
        games.add(game)
        family = row["base_family_id"]
        require(families.get(family, game) == game, "family_source_mismatch")
        families[family] = game
        require(isinstance(source["aliases"], list), "professional_source_invalid")
        identities = [game]
        for alias in source["aliases"]:
            require(isinstance(alias, dict) and set(alias) == {
                "namespace", "match_id", "game_id", "record_id", "sha256"}, "professional_source_invalid")
            require(all(text(alias[key]).strip() for key in ("namespace", "match_id", "game_id", "record_id"))
                    and is_hash(alias["sha256"]), "professional_source_invalid")
            identities.append((alias["namespace"], alias["match_id"], alias["game_id"]))
        require(len(identities) == len(set(identities)), "source_identity_mapping_conflict")
        alias_count += len(source["aliases"])
        for identity in identities:
            require(aliases.get(identity, game) == game and alias_matches.get(identity[:2], match) == match,
                    "source_identity_mapping_conflict")
            aliases[identity], alias_matches[identity[:2]] = game, match
    return {"source_matches": len(matches), "source_games": len(games),
            "machine_prepared_contexts": preparations["machine_prepared"],
            "human_prepared_contexts": preparations["human_prepared"], "declared_aliases": alias_count,
            "context_reviews": reviews, "source_match_split_disjoint": True,
            "source_identity_authority_verified": False, "professional_source_verified": False,
            "expert_review_authenticated": False, "payload_legality_checked": False,
            "source_historical_patch_verified": False}


def professional_quality_replay(root, manifest, expected):
    header(manifest, "professional_prefix_quality_manifest")
    require(set(manifest) == {"schema_version", "kind", "version", "synthetic", "selection", "freeze", "artifacts"})
    require(type(manifest["synthetic"]) is bool)
    synthetic, refs, checked = manifest["synthetic"], manifest["artifacts"], {"manifest": expected}
    require(isinstance(refs, dict) and {"scenario_manifest", "policy", "benchmark"} <= set(refs)
            and set(refs) <= {"scenario_manifest", "policy", "benchmark", "approval", "replay"})
    require(isinstance(manifest["selection"], list) and manifest["selection"], "selection_mismatch")
    selected = {}
    for identity in manifest["selection"]:
        require(isinstance(identity, dict) and set(identity) == {
            "case_id", "source_namespace", "source_match_id", "source_game_id"}, "selection_mismatch")
        case_id = text(identity["case_id"])
        require(case_id not in selected, "selection_mismatch")
        selected[case_id] = tuple(text(identity[key]) for key in
                                 ("source_namespace", "source_match_id", "source_game_id"))
        require(all(value.strip() for value in selected[case_id]), "selection_mismatch")
    policy = read_artifact(root, refs, "policy", checked)
    missing = validate_policy(policy, professional=True)
    base = {"kind": "recommendation_quality_policy_report", "lineage": checked, "synthetic": synthetic,
            "policy_version": policy["version"], "metric_version": policy.get("metric_version"),
            "pair_scoring": policy.get("pair_scoring"), "evaluation_basis": "declared_nonhistorical_professional_prefix",
            "source_historical_patch_verified": False, "source_evidence_bytes_checked": False,
            "activation": "not_attempted", "scope": "recommendation_quality_only",
            "statistical_assumptions": {"source_match_dependence": "preserved",
                "between_source_matches_independence": "requires_external_evidence",
                "author_reviewer_effects": "not_removed_by_source_match_clustering",
                "unseen_rare_failures": "not_ruled_out_by_degenerate_bootstrap"}}

    def disabled(reasons, **extra):
        return {**base, **extra, "status": "disabled", "replay_bytes_checked": False,
                "release_gate": {"enabled": False, "reasons": sorted(set(reasons))}}

    def evaluate_source_matches(group, outputs, minimum):
        metrics, comparison, failures = evaluate_group(group, outputs, policy, minimum)
        for arm in metrics.values():
            arm["source_match_count"] = arm.pop("match_count")
        comparison["paired_source_match_difference"] = comparison.pop("paired_match_difference")
        failures = ["insufficient_source_matches" if reason == "insufficient_independent_matches" else reason
                    for reason in failures]
        return metrics, comparison, failures

    if missing:
        return disabled(["professional_policy_incomplete"], missing_policy_fields=missing)
    preflight_ref = refs["scenario_manifest"]
    preflight = read_artifact(root, refs, "scenario_manifest", checked)
    preflight_path = local_path(root, preflight_ref["path"], must_exist=True)
    metadata = scenario_preflight(preflight_path, preflight_ref["sha256"])
    require(preflight["synthetic"] == synthetic, "provenance_mismatch")
    if metadata["status"] != "validated":
        return disabled(["scenario_metadata_not_accepted"])
    require(metadata.get("scenario_type") == "professional_draft_prefix"
            and metadata.get("charter_scope") == "declared_nonhistorical"
            and metadata.get("approval_structurally_validated") is True, "professional_charter_required")
    base["provenance"] = metadata["provenance"]
    preflight_root = preflight_path.parent
    scenarios = read_artifact(preflight_root, preflight["artifacts"], "scenarios", checked)
    rows = {row["scenario_id"]: row for row in scenarios["scenarios"]}
    require(set(rows) == set(selected), "selection_mismatch")
    for case_id, row in rows.items():
        source = row["source"]
        require(selected[case_id] == (source["namespace"], source["canonical_match_id"], source["canonical_game_id"]),
                "selection_mismatch")
    charter = read_artifact(preflight_root, preflight["artifacts"], "charter", checked)
    declaration = read_artifact(preflight_root, charter, "declaration", checked)
    universe = read_artifact(preflight_root, declaration, "hero_universe", checked)
    eligible = set(universe["proposed_allowed_heroes"]) - set(declaration["benchmark_exclusions"])
    benchmark = read_artifact(root, refs, "benchmark", checked)
    header(benchmark, "expert_reviewed_professional_prefix_benchmark")
    require(set(benchmark) == {"schema_version", "kind", "version", "synthetic", "scenario_manifest_sha256",
                              "charter_sha256", "judgment_basis", "cases"})
    require(type(benchmark["synthetic"]) is bool and benchmark["synthetic"] == synthetic, "provenance_mismatch")
    require(benchmark["scenario_manifest_sha256"] == checked["scenario_manifest"]
            and benchmark["charter_sha256"] == checked["charter"]
            and benchmark["judgment_basis"] == "declared_nonhistorical_charter", "benchmark_lineage_mismatch")
    require(isinstance(benchmark["cases"], list))
    cases, review_days, reasons, unmet = {}, [], [], 0
    for case in benchmark["cases"]:
        require(isinstance(case, dict) and set(case) == {"case_id", "stage", "side", "coverage", "unavailable_heroes",
            "context_acceptance_record_sha256", "accepted_assumptions", "review_record_sha256", "reviewed_on",
            "candidate_result_exposure", "judgment_assistance", "options"}, "professional_case_invalid")
        case_id = text(case["case_id"])
        require(case_id in selected and case_id not in cases, "selection_mismatch")
        row = rows[case_id]
        if row["context_review"]["status"] != "accepted":
            reasons.append("context_not_accepted")
        else:
            require(case["context_acceptance_record_sha256"] == row["context_review"]["record"]["sha256"],
                    "context_acceptance_lineage_mismatch")
        if row["split"] != "locked_evaluation":
            reasons.append("development_context_not_independent")
        require(case["stage"] in STAGES and case["side"] == STAGES[case["stage"]][0])
        require(case["coverage"] in ("supported", "limited", "fallback"))
        require(case["candidate_result_exposure"] in ("none", "disclosed", "unknown")
                and case["judgment_assistance"] in ("none", "candidate_outputs", "unknown"))
        if case["candidate_result_exposure"] != "none" or case["judgment_assistance"] != "none":
            reasons.append("candidate_assisted_or_exposed_judgment")
        if not is_hash(case["review_record_sha256"]) or case["reviewed_on"] is None:
            reasons.append("expert_review_evidence_missing")
        if case["reviewed_on"] is not None:
            review_days.append(day(case["reviewed_on"]))
        for field in ("accepted_assumptions", "unavailable_heroes"):
            require(isinstance(case[field], list) and all(text(value).strip() for value in case[field])
                    and len(case[field]) == len(set(case[field])), "professional_case_invalid")
        require(set(case["unavailable_heroes"]) <= eligible, "context_hero_outside_charter")
        available, options, seen = eligible - set(case["unavailable_heroes"]), [], set()
        require(len(available) >= STAGES[case["stage"]][1], "legality_universe_invalid")
        require(isinstance(case["options"], list))
        for judged in case["options"]:
            require(isinstance(judged, dict) and set(judged) == {
                "heroes", "judgment", "composition", "required_assumptions"}, "professional_case_invalid")
            heroes = option(judged["heroes"], STAGES[case["stage"]][1])
            require(heroes not in seen, "professional_case_invalid")
            seen.add(heroes)
            require(judged["judgment"] in ("acceptable", "unacceptable", "unjudged")
                    and judged["composition"] in ("pass", "fail", "unjudged"))
            assumptions = judged["required_assumptions"]
            require(isinstance(assumptions, list) and all(text(value).strip() for value in assumptions)
                    and len(assumptions) == len(set(assumptions)), "professional_case_invalid")
            applies = set(assumptions) <= set(case["accepted_assumptions"])
            unmet += int(not applies)
            judgment, composition = (judged["judgment"], judged["composition"]) if applies else ("unjudged", "unjudged")
            require(judgment != "acceptable" or (set(heroes) <= available and composition != "fail"),
                    "benchmark_inconsistent")
            options.append({"heroes": judged["heroes"], "judgment": judgment, "composition": composition})
        # Reuse option math with an opaque source-match group; it is not a historical match claim.
        cases[case_id] = {"match_id": digest(json.dumps(selected[case_id][:2]).encode("utf-8")),
            "stage": case["stage"], "side": case["side"], "coverage": case["coverage"],
            "patch_evidence": "declared_nonhistorical", "eligible_heroes": sorted(eligible),
            "unavailable_heroes": case["unavailable_heroes"], "options": options}
    require(set(cases) == set(selected), "selection_mismatch")
    base.update({"benchmark_version": benchmark["version"], "conditional_options_unmet": unmet,
                 "benchmark_counts": {"cases": len(cases), "source_matches": len({c["match_id"] for c in cases.values()})}})
    approval = read_artifact(root, refs, "approval", checked) if "approval" in refs else None
    approved = False
    if approval is not None:
        require(isinstance(approval, dict) and set(approval) == {"schema_version", "kind", "status", "policy_sha256",
            "benchmark_sha256", "approved_on", "reference", "independent_evidence_verified"}
            and type(approval["schema_version"]) is int and approval["schema_version"] == 1
            and approval["kind"] == "recommendation_quality_policy_approval", "approval_invalid")
        require(approval["status"] in ("proposed", "approved", "rejected")
                and type(approval["independent_evidence_verified"]) is bool, "approval_invalid")
        require(approval["policy_sha256"] == checked["policy"]
                and approval["benchmark_sha256"] == checked["benchmark"], "approval_lineage_mismatch")
        approved = approval["status"] == "approved" and approval["independent_evidence_verified"] is True
        if approved:
            require(text(approval["reference"]).strip(), "approval_invalid")
            day(approval["approved_on"])
    if not approved:
        reasons.append("policy_not_approved")
    freeze = manifest["freeze"]
    require(isinstance(freeze, dict), "freeze_invalid")
    if not all(freeze.get(key) is True for key in ("contexts_before_results", "policy_before_results", "judgments_before_results",
            "benchmark_before_results", "excluded_from_development")) or freeze.get("earlier_result_exposure") != "none":
        reasons.append("result_exposure_or_unfrozen_evidence")
    if "replay" not in refs:
        reasons.append("missing_replay")
    if reasons:
        return disabled(reasons)
    results = read_artifact(root, refs, "replay", checked)
    header(results, "recommendation_quality_replay")
    require(type(results.get("synthetic")) is bool and results["synthetic"] == synthetic
            and results.get("policy_sha256") == checked["policy"]
            and results.get("benchmark_sha256") == checked["benchmark"], "replay_lineage_mismatch")
    seen_on = day(results["results_first_seen_on"])
    require(day(approval["approved_on"]) <= seen_on and all(value <= seen_on for value in review_days), "chronology_mismatch")
    if results.get("judgments_hidden_from_recommender") is not True:
        reasons.append("recommender_exposed_to_judgments")
    require(isinstance(results.get("cases"), list))
    outputs = {}
    for row in results["cases"]:
        require(isinstance(row, dict) and set(row) == {"case_id", "candidate", "incumbent"})
        require(row["case_id"] in cases and row["case_id"] not in outputs, "selection_mismatch")
        outputs[row["case_id"]] = row
    metrics, comparison, failures = evaluate_source_matches(cases, outputs, policy["min_matches"])
    strata = {}
    for dimension in STRATA:
        strata[dimension] = {}
        for value in sorted(set(policy["required_strata"][dimension]) | {case[dimension] for case in cases.values()}):
            subset = {key: case for key, case in cases.items() if case[dimension] == value}
            if not subset:
                strata[dimension][value] = {"failures": ["missing_required_stratum"]}
                failures.append("missing_required_stratum")
                continue
            group_metrics, group_comparison, group_failures = evaluate_source_matches(subset, outputs,
                                                                                    policy["min_matches_per_stratum"])
            strata[dimension][value] = {"metrics": group_metrics, "comparison": group_comparison, "failures": group_failures}
            failures.extend(group_failures)
    reasons.extend(failures)
    if synthetic:
        reasons.append("synthetic_evidence")
    return {**base, "status": "evaluated", "replay_bytes_checked": True, "metrics": metrics,
            "comparison": comparison, "strata": strata, "metric_checks_passed": not failures,
            "metric_failures": sorted(set(failures)), "statistical_unit": policy["statistical_unit"],
            "interval_method": policy["uncertainty_method"], "confidence": policy["confidence"],
            "bootstrap_replicates": policy["bootstrap_replicates"], "bootstrap_seed": policy["bootstrap_seed"],
            "release_gate": {"enabled": not reasons, "reasons": sorted(set(reasons))}}


def scenario_preflight(manifest_path, expected):
    root = resolve_path(manifest_path, strict=True).parent
    manifest = read_json(manifest_path, expected)
    header(manifest, "expert_scenario_preflight_manifest")
    require(set(manifest) == {"schema_version", "kind", "version", "synthetic", "artifacts"})
    require(type(manifest["synthetic"]) is bool)
    refs = manifest["artifacts"]
    require(isinstance(refs, dict) and set(refs) == {"charter", "scenarios"})
    checked = {"manifest": expected}
    charter = read_artifact(root, refs, "charter", checked)
    declared = isinstance(charter, dict) and charter.get("kind") == "declared_nonhistorical_expert_charter"
    declaration_metadata = declared_charter(root, charter, checked) if declared else {}
    if declared and charter["expert_signoff"] is None:
        return {"kind": "expert_scenario_preflight_report", "status": "pending", "lineage": checked,
                "synthetic": manifest["synthetic"], "charter_version": charter["version"],
                **declaration_metadata, "pending": ["expert_signoff_missing"], "scenario_bytes_checked": False,
                "metadata_validated": False, "evaluation_performed": False, "activation": "not_attempted",
                "release_gate": {"enabled": False, "reasons": ["expert_signoff_missing",
                                                                    "scenario_evaluation_policy_unresolved"]}}
    if not declared:
        header(charter, "organized_draft_expert_charter")
        require(all(name in charter for name in
                ("eligibility_source", "effective_disables_source", "expert_signoff_record")),
            "evidence_binding_missing")
        require(set(charter) == {"schema_version", "kind", "version", "patch", "ruleset",
                             "eligibility_source", "effective_disables_source", "expert_signoff_record"},
            "charter_invalid")
        require(text(charter["patch"]).strip(), "charter_invalid")
        require(text(charter["ruleset"]).strip(), "charter_invalid")
        for name in ("eligibility_source", "effective_disables_source", "expert_signoff_record"):
            reference = charter[name]
            require(isinstance(reference, dict) and set(reference) == {"record_id", "sha256"},
                "evidence_binding_missing")
            require(text(reference["record_id"]).strip(), "evidence_binding_missing")
            require(is_hash(reference["sha256"]), "evidence_binding_missing")
    scenarios = read_artifact(root, refs, "scenarios", checked)
    professional = isinstance(scenarios, dict) and scenarios.get("kind") == "professional_draft_prefix_scenario_set"
    header(scenarios, "professional_draft_prefix_scenario_set" if professional else "authored_draft_scenario_set")
    fields = {"schema_version", "kind", "version", "scenario_type", "charter_sha256", "scenarios"}
    require(set(scenarios) == fields | ({"synthetic"} if professional else set()),
            "scenario_schema_unsupported")
    expected_type = ("professional_draft_prefix" if professional else
                     "synthetic_software_fixture" if manifest["synthetic"] else "expert_authored_nonhistorical")
    if professional:
        require(type(scenarios["synthetic"]) is bool and scenarios["synthetic"] == manifest["synthetic"],
                "provenance_mismatch")
    require(scenarios["scenario_type"] == expected_type, "scenario_type_mismatch")
    require(scenarios["charter_sha256"] == checked["charter"], "charter_lineage_mismatch")
    require(isinstance(scenarios["scenarios"], list) and scenarios["scenarios"], "scenario_identity_invalid")
    identities, authors, families = set(), set(), {}
    same_author, unknown_author = 0, 0
    for row in scenarios["scenarios"]:
        fields = {"scenario_id", "author_id", "base_family_id", "split", "judgment_author_id"}
        require(isinstance(row, dict) and set(row) == fields | (
            {"context_preparation", "context_review", "source"} if professional else set()),
            "scenario_schema_unsupported")
        scenario_id, author_id, family_id = (text(row[key]) for key in
                                              ("scenario_id", "author_id", "base_family_id"))
        require(scenario_id not in identities, "scenario_identity_invalid")
        identities.add(scenario_id)
        authors.add(author_id)
        require(row["split"] in ("development", "locked_evaluation"), "scenario_split_invalid")
        require(families.get(family_id, row["split"]) == row["split"], "family_split_leakage")
        families[family_id] = row["split"]
        judge = row["judgment_author_id"]
        if judge is None:
            unknown_author += 1
        else:
            text(judge)
            same_author += int(judge == author_id)
    return {
        "kind": "expert_scenario_preflight_report", "status": "validated", "lineage": checked,
        **declaration_metadata,
        "synthetic": manifest["synthetic"], "charter_version": charter["version"],
        "scenario_set_version": scenarios["version"], "scenario_type": expected_type,
        "counts": {"scenarios": len(identities), "base_families": len(families), "authors": len(authors),
                   "same_author_judgments": same_author, "undeclared_judgment_authors": unknown_author},
        "dependence": {"same_author_judgments_permitted": True, "family_split_disjoint": True,
                       "evaluation_unit": "unresolved_scenario_family_policy", "author_effects": "not_evaluated"},
        **({"provenance": {**professional_prefix_provenance(scenarios["scenarios"]),
                           "judgment_basis": "declared_nonhistorical_charter" if declared else "charter_reference_only",
                           "context_judgments_evaluated": False}} if professional else {}),
        "metadata_validated": True, "source_evidence_bytes_checked": False, "evaluation_performed": False,
        "activation": "not_attempted", "release_gate": {"enabled": False, "reasons":
            ["scenario_evaluation_policy_unresolved"] + (["synthetic_evidence"] if manifest["synthetic"] else [])
            + (["professional_source_evidence_unverified"] if professional else [])},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--manifest", type=Path)
    inputs.add_argument("--charter", type=Path, help="Check only a declared charter, without scenario inputs")
    parser.add_argument("--manifest-sha256")
    parser.add_argument("--charter-sha256")
    parser.add_argument("--output", required=True, help="New report path relative to the private input directory")
    parser.add_argument("--preflight", action="store_true", help="Validate charter/scenario metadata without evaluation")
    args = parser.parse_args()
    if (args.charter and (not args.charter_sha256 or args.manifest_sha256 or args.preflight)
            or args.manifest and (not args.manifest_sha256 or args.charter_sha256)):
        parser.error("Supply only the matching input hash; --charter is a separate metadata-only mode.")
    run = {"run_id": str(uuid.uuid4()), "entry_point": "cli_charter_preflight" if args.charter else
           "cli_scenario_preflight" if args.preflight else "cli_replay",
           "started_at": datetime.now(timezone.utc).isoformat()}
    manifest_path = None
    try:
        manifest_path = resolve_path(args.charter or args.manifest, strict=True)
        verification = (charter_preflight(manifest_path, args.charter_sha256) if args.charter else
                        (scenario_preflight if args.preflight else replay)(manifest_path, args.manifest_sha256))
    except (OSError, ValueError, KeyError, TypeError, ZeroDivisionError, OverflowError, RecursionError) as exc:
        code = str(exc) if isinstance(exc, InvalidInput) else "input_unavailable"
        verification = {"kind": "declared_charter_preflight_report" if args.charter else
                        "expert_scenario_preflight_report" if args.preflight else "recommendation_quality_policy_report",
                        "status": "rejected",
                        "release_gate": {"enabled": False, "reasons": [code]},
                        "failure": {"code": code, "action": FAILURE_ACTION}, "activation": "not_attempted"}
    if manifest_path is None:
        print(json.dumps({"status": "rejected", "run_id": run["run_id"], "failure": verification["failure"]}))
        return 1
    encoded = json.dumps(verification, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    report = {"schema_version": 1, "event": "draft_quality_charter_preflight" if args.charter else
              "draft_quality_scenario_preflight" if args.preflight else "draft_quality_policy_replay", "run": run,
              "verification": verification, "verification_sha256": digest(encoded)}
    try:
        output = local_path(manifest_path.parent, args.output)
        with output.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n")
    except (OSError, InvalidInput):
        print(json.dumps({"status": "rejected", "run_id": run["run_id"],
                          "failure": {"code": "report_output_unavailable", "action": "Choose a new private report filename."}}))
        return 1
    print(json.dumps({"status": verification["status"], "run_id": run["run_id"],
                      "verification_sha256": report["verification_sha256"],
                      "release_gate_enabled": verification["release_gate"]["enabled"]}, sort_keys=True))
    return 1 if verification["status"] == "rejected" else 0


if __name__ == "__main__":
    raise SystemExit(main())
