"""Consolidate two pinned proposal files without migrating any human review."""

from __future__ import annotations

import argparse
from copy import deepcopy
import json
from pathlib import Path

from backend.scripts import build_json_draft_review_batch as review


ADDITIONS = {
    ('MPLIDS18W2_0008', 1): 'MPL_Indonesia_Season_18_Regular_Season_games.json::series27::game1::1',
    ('MPLIDS18W4_0002', 2): 'MPL_Indonesia_Season_18_Regular_Season_games.json::series43::game1::2',
}
INPUT_PINS = {
    'original': '8c8c0852725b98ae948742952df4977840c83d4c4d315953817f380275c411d1',
    'incremental': 'a2f55cb58d0728333152c674046a4b208143e1e6cdbea86ab70a776cde040dab',
    'manifest': '965fd3837dd35ee64ebb3e50da2c740a179164e3c1c99b6bf439ec963b6e4622',
    'receipt': 'd020d74bf453322454688c268eecfc32f8df91dfa93a55a463d44b548aea945a',
}


def consolidate_cases(original_raw: bytes, incremental_raw: bytes, freeze: dict) -> list:
    """Apply identity exclusions before decoding either file's selected case payloads."""
    originals = review.selected_objects(original_raw, 'cases', freeze)
    additions = review.selected_objects(incremental_raw, 'cases', freeze, ADDITIONS)
    cases = []
    for identity in review.TARGETS:
        case = originals[identity]
        unhashed = {key: value for key, value in case.items() if key != 'proposal_sha256'}
        review.require(review.sha_json(unhashed) == case['proposal_sha256'], 'original case hash mismatch')
        review.validate_case(case)
        cases.append(case)
    for identity in ADDITIONS:
        source = additions[identity]
        review.require(source['human_verified'] is False
                       and source['R5_commitment_human_verified'] is False
                       and source['review_status'] == 'unreviewed_provisional_candidate',
                       'incremental source was marked reviewed')
        case = deepcopy(source)
        case['source_case_sha256'] = review.sha_json(source)
        case['complete_candidate'] = source['complete_evidence_supported_candidate']
        case['supported_batches'] = source['supported_batch_count']
        review.require([b['batch'] for b in case['batches']] == list(review.BATCHES),
                       'incremental batch identity mismatch')
        roster = case['known_heroes']
        review.require(set(roster) == {'blue', 'red'}
                       and all(isinstance(roster[side], list) and len(roster[side]) == 5
                               for side in roster)
                       and len(set(roster['blue'] + roster['red'])) == 10,
                       'invalid incremental roster')
        supported = set()
        picked = []
        for index, batch in enumerate(case['batches']):
            heroes = batch['proposed_heroes_unordered']
            side = 'blue' if index in (0, 2, 5) else 'red'
            review.require(batch['team'] == side and isinstance(batch['uncertainty'], str)
                           and batch['uncertainty'].strip(), 'incremental batch team or uncertainty mismatch')
            review.require(isinstance(heroes, list) and len(heroes) == len(set(heroes))
                           and set(heroes) <= set(case['known_heroes'][side]), 'invalid incremental heroes')
            batch['heroes'] = deepcopy(heroes)
            batch['proposal_sha256'] = review.sha_json({'batch': batch['batch'], 'heroes': sorted(heroes)})
            review.require(type(batch['evidence_supported_candidate']) is bool, 'invalid evidence support')
            if batch['evidence_supported_candidate']:
                review.require(len(heroes) == review.SIZES[index]
                               and batch['status'] in {'roster_carryover_candidate',
                                                       'post_roster_reorder_candidate'}
                               and isinstance(batch['visual_evidence'], (dict, list))
                               and batch['visual_evidence'], 'unsupported batch evidence or size')
                supported.add(batch['batch'])
                picked.extend(heroes)
            else:
                review.require(batch['status'] in {'unresolved', 'uncertain_display_candidate'},
                               'unsupported batch marked as candidate')
        expected = set(review.BATCHES) if identity[0] == 'MPLIDS18W2_0008' else {'B2,B3', 'R3'}
        review.require(supported == expected and case['supported_batches'] == len(expected)
                       and case['complete_candidate'] is (len(expected) == 7)
                       and case['unresolved_batches'] == [b for b in review.BATCHES if b not in supported],
                       'incremental coverage mismatch')
        review.require(len(picked) == len(set(picked)), 'conflicting supported heroes')
        bans = case['phase_aware_bans']
        for side in ('blue', 'red'):
            review.require([b['source_position'] for b in bans[side]] == [1, 2, 3, 4, 5]
                           and [b['phase'] for b in bans[side]] == ['before_B1'] * 3 + ['between_R3_R4'] * 2,
                           'incremental ban phase mismatch')
        all_bans = [b['hero'] for side in ('blue', 'red') for b in bans[side]]
        review.require(len(set(all_bans)) == 10
                       and not set(all_bans) & set(sum(case['known_heroes'].values(), [])), 'invalid incremental bans')
        case['proposal_sha256'] = review.sha_json(case)
        cases.append(case)
    return cases


def export(historical: Path, original: Path, incremental: Path, freeze_path: Path, output: Path) -> dict:
    review.require(not output.exists(), 'refusing to overwrite review batch')
    freeze = review.identity_freeze(historical, freeze_path)
    paths = {'original': original, 'incremental': incremental,
             'manifest': incremental.parent / 'evidence-manifest-v2.json',
             'receipt': incremental.parent / 'collection-receipt.json'}
    inputs = {name: review.pinned(path, INPUT_PINS[name]) for name, path in paths.items()}
    cases = consolidate_cases(inputs['original'], inputs['incremental'], freeze)
    original_root = historical / 'private/candidate_expansion_20261022/review_package'
    for case in cases[:6]:
        review.validate_evidence(original_root, case['batches'])
    manifest = review.parse_review_response(inputs['manifest'])
    receipt = review.parse_review_response(inputs['receipt'])
    review.require(manifest['proposal_sha256'] == INPUT_PINS['incremental']
                   and receipt['source_hashes']['provisional_proposals_v2'] == INPUT_PINS['incremental']
                   and receipt['source_hashes']['evidence_manifest_v2'] == INPUT_PINS['manifest'],
                   'companion provenance mismatch')
    assets = manifest['assets']
    for digest, asset in assets.items():
        rel = Path(asset['asset'])
        path = (incremental.parent / rel).resolve()
        review.require(not rel.is_absolute() and '..' not in rel.parts
                       and path.is_relative_to(incremental.parent.resolve())
                       and asset['sha256'] == digest, 'unsafe evidence manifest asset')
        review.pinned(path, digest)
    for evidence in review.evidence_frames(cases[6:]):
        digest = evidence['sha256']
        review.require(digest in assets and evidence['frame'] == assets[digest]['asset'],
                       'evidence reference not bound to manifest')
    result = {
        'schema_version': 1, 'kind': 'candidate_only_json_draft_review_batch',
        'status': 'unreviewed_proposals', 'proposal_assisted': True,
        'independent_blind_evaluation': False, 'production_approved': False,
        'training_approved': False, 'finalization_performed': False,
        'scope': {'selected_games': 8, 'selected_matches': 8, 'complete_proposals': 7,
                  'partial_proposals': 1, 'supported_batches': 51, 'total_batches': 56},
        'input_hashes': {**INPUT_PINS, 'identity_freeze': review.sha_bytes(freeze_path.read_bytes())},
        'input_paths': {name: str(path.resolve()) for name, path in paths.items()},
        'evidence_roots': {
            'original_six': str(original_root.resolve()),
            'incremental_two': str(incremental.parent.resolve()),
        },
        'exclusion_match_ids': freeze['excluded_matches'],
        'limitations': receipt['limitations'],
        'cases': cases, 'review_response_template': review.make_review_template(cases),
    }
    review.validate_review_response(result, result['review_response_template'], complete=False)
    for name, path in paths.items():
        review.pinned(path, INPUT_PINS[name])
    digest = review.write_output(output, result)
    return {'output': str(output.resolve()), 'sha256': digest, **result['scope']}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('historical', 'original', 'incremental', 'freeze', 'output'):
        parser.add_argument(f'--{name}', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(export(args.historical, args.original, args.incremental, args.freeze, args.output), indent=2))


if __name__ == '__main__':
    main()
