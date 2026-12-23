"""Export seam tests use synthetic proposals, never private review payloads."""

from copy import deepcopy
import json

import pytest

from backend.scripts import consolidate_json_draft_review_batch as subject
from tests.test_json_draft_review_batch import compact_response, completed_response, synthetic_case


def sources():
    originals = []
    for identity, gid in subject.review.TARGETS.items():
        case = synthetic_case()
        case.pop('proposal_sha256')
        case.update(match_id=identity[0], game_no=identity[1], game_id=gid)
        case['proposal_sha256'] = subject.review.sha_json(case)
        originals.append(case)
    additions = []
    for identity, gid in subject.ADDITIONS.items():
        case = synthetic_case()
        case.pop('proposal_sha256')
        case.update(match_id=identity[0], game_no=identity[1], game_id=gid)
        case['complete_evidence_supported_candidate'] = identity[0] == 'MPLIDS18W2_0008'
        case['supported_batch_count'] = 7 if case['complete_evidence_supported_candidate'] else 2
        case['human_verified'] = False
        case['R5_commitment_human_verified'] = False
        case['review_status'] = 'unreviewed_provisional_candidate'
        case['unresolved_batches'] = [] if case['complete_evidence_supported_candidate'] else [
            'B1', 'R1,R2', 'R4', 'B4,B5', 'R5']
        for batch in case['batches']:
            batch['proposed_heroes_unordered'] = batch.pop('heroes')
            batch['source_proposal_sha256'] = batch.pop('proposal_sha256')
            batch['evidence_supported_candidate'] = (
                case['complete_evidence_supported_candidate'] or batch['batch'] in {'B2,B3', 'R3'})
            batch['team'] = 'blue' if batch['batch'] in {'B1', 'B2,B3', 'B4,B5'} else 'red'
            batch['uncertainty'] = 'Human inspection pending.'
            batch['visual_evidence'] = [{'timestamp_sec': 1}]
            if not batch['evidence_supported_candidate'] and batch['batch'] != 'R5':
                batch['proposed_heroes_unordered'] = []
                batch['status'] = 'unresolved'
            elif not batch['evidence_supported_candidate']:
                batch['status'] = 'uncertain_display_candidate'
        additions.append(case)
    return {'cases': originals}, {'cases': additions}


def test_export_preserves_six_cases_and_adapts_seven_complete_one_partial():
    original, incremental = sources()
    before = deepcopy((original, incremental))
    cases = subject.consolidate_cases(json.dumps(original).encode(), json.dumps(incremental).encode(),
                                      {'excluded_matches': []})
    assert cases[:6] == original['cases']
    assert sum(c['complete_candidate'] for c in cases) == 7
    assert sum(c['supported_batches'] for c in cases) == 51
    partial = cases[-1]
    assert [b['batch'] for b in partial['batches'] if b['evidence_supported_candidate']] == ['B2,B3', 'R3']
    assert partial['batches'][-1]['heroes'] == ['Juliet']
    assert partial['batches'][-1]['source_proposal_sha256'] == incremental['cases'][1]['batches'][-1]['source_proposal_sha256']
    assert (original, incremental) == before
    template = subject.review.make_review_template(cases)
    assert subject.review.validate_review_response({'cases': cases}, template, complete=False)['unreviewed'] == 56


def test_export_rejects_excluded_case_before_decoding_its_payload(monkeypatch):
    original, incremental = sources()
    incremental['cases'][0]['secret'] = 'DO_NOT_DECODE'
    raw = json.dumps(incremental).encode()
    original_loads = json.loads

    def guarded(value, *args, **kwargs):
        assert 'DO_NOT_DECODE' not in value
        return original_loads(value, *args, **kwargs)

    monkeypatch.setattr(json, 'loads', guarded)
    with pytest.raises(subject.review.ReviewBatchError, match='incomplete'):
        subject.consolidate_cases(json.dumps(original).encode(), raw,
                                  {'excluded_matches': ['MPLIDS18W2_0008']})


@pytest.mark.parametrize('change', [
    lambda cases: cases[1]['cases'].append(deepcopy(cases[1]['cases'][0])),
    lambda cases: cases[1]['cases'][0]['batches'][3].update(batch='R4'),
    lambda cases: cases[1]['cases'][0]['batches'][0].update(team='red'),
    lambda cases: cases[1]['cases'][0]['phase_aware_bans']['red'][3].update(phase='before_B1'),
    lambda cases: cases[1]['cases'][1].update(human_verified=True),
    lambda cases: cases[1]['cases'][1]['batches'][-1].update(evidence_supported_candidate=True),
])
def test_incremental_source_rejects_conflicting_identity_chronology_or_status(change):
    data = list(sources())
    change(data)
    with pytest.raises(subject.review.ReviewBatchError):
        subject.consolidate_cases(json.dumps(data[0]).encode(), json.dumps(data[1]).encode(),
                                  {'excluded_matches': []})


def test_partial_unresolved_batches_remain_unconfirmable():
    original, incremental = sources()
    cases = subject.consolidate_cases(json.dumps(original).encode(), json.dumps(incremental).encode(),
                                      {'excluded_matches': []})
    partial = cases[-1]
    response = subject.review.make_review_template([partial])
    assert all(batch['decision'] is None for batch in response['cases'][0]['batches'])
    assert response['source_inspection_attested'] is False
    assert partial['batches'][-1]['heroes'] == ['Juliet']
    assert partial['batches'][-1]['evidence_supported_candidate'] is False
    with pytest.raises(subject.review.ReviewBatchError, match='unsupported'):
        subject.review.validate_review_response({'cases': cases}, compact_response(partial), complete=True)


def test_complete_new_case_can_be_reviewed_without_other_cases():
    original, incremental = sources()
    cases = subject.consolidate_cases(json.dumps(original).encode(), json.dumps(incremental).encode(),
                                      {'excluded_matches': []})
    response = completed_response(cases[6])
    assert subject.review.validate_review_response({'cases': cases}, response, complete=True) == {
        'confirm': 7, 'correct': 0, 'uncertain': 0, 'unreviewed': 49}


def test_export_refuses_existing_output_before_reading_inputs(tmp_path):
    output = tmp_path / 'existing.json'
    output.write_text('original', encoding='utf-8')
    with pytest.raises(subject.review.ReviewBatchError, match='overwrite'):
        subject.export(tmp_path, tmp_path / 'missing.json', tmp_path / 'missing2.json',
                       tmp_path / 'missing3.json', output)
    assert output.read_text(encoding='utf-8') == 'original'
