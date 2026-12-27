"""Portable, offline Pro packet checks. Never generates semantic approvals."""
import argparse
from collections import Counter
import copy
import json
from pathlib import Path

import novel_workflow as flow
from novel_storage import digest, encode, file_hash, pairs, read_json, require

DELTA_SCHEMA = 'monmusu-pro-review-delta-v1'
EVIDENCE_SCHEMA = 'monmusu-pro-evidence-v1'
DELTA_FIELDS = {'schema', 'export_id', 'batch_sha256', 'context_sha256',
                'stage_a_file_sha256', 'review_id', 'pro_review_complete',
                'knowledge_review', 'notes', 'rows', 'changes'}
ROW_FIELDS = {'row_id', 'ko', 'hold', 'reason', 'review_status', 'review_note'}
EVIDENCE_FIELDS = {'schema', 'export_id', 'input_manifest_sha256', 'stage_a_file_sha256',
                   'row_ids', 'translator', 'reviewer', 'review_mode', 'independent_review',
                   'batch_sha256', 'context_sha256', 'policy_sha256', 'source_hashes',
                   'work_units_sha256', 'units'}


def decode(raw):
    return json.loads(raw, object_pairs_hook=pairs)


def stage_a(baseline, draft):
    require(set(draft) == set(baseline), 'Unknown/missing Stage A header')
    require(draft['schema'] == baseline['schema'] and
            draft['batch_sha256'] == baseline['batch_sha256'], 'Stage A batch binding changed')
    require([r['row_id'] for r in draft['rows']] == [r['row_id'] for r in baseline['rows']],
            'Stage A row order/coverage changed')
    require(isinstance(draft['changes'], list) and all(isinstance(c, dict) and
            c.get('approved') is False for c in draft['changes']), 'Stage A changes must remain unapproved')
    counts, errors = Counter(), []
    for base, row in zip(baseline['rows'], draft['rows']):
        require(set(row) == set(base) and flow.source_row(row) == flow.source_row(base),
                'Source/identity edited in Stage A')
        require(row['translation_status'] in {'pending', 'drafted'}, 'Invalid Stage A status')
        require(row['hold'] is None or type(row['hold']) is bool, 'Invalid HOLD type')
        require(all(isinstance(row[k], str) for k in ('ko', 'reason', 'notes')), 'Invalid Stage A text')
        if row['translation_status'] == 'pending':
            counts['pending'] += 1
            continue
        try:
            flow.check_translation(row)
            counts['hold' if row['hold'] else 'drafted'] += 1
        except ValueError as error:
            counts['technical_errors'] += 1
            errors.append({'row_id': row['row_id'], 'error': str(error)})
    return {'counts': dict(counts), 'errors': errors}


def templates(manifest, manifest_hash, draft, draft_hash, units):
    delta = {k: manifest[k] for k in ('export_id', 'batch_sha256', 'context_sha256')}
    delta.update(schema=DELTA_SCHEMA, stage_a_file_sha256=draft_hash, review_id='',
                 pro_review_complete=False, knowledge_review='', notes='', changes=[], rows=[])
    for row in draft['rows']:
        delta['rows'].append({k: row[k] for k in ('row_id', 'ko', 'hold', 'reason')} |
                             {'review_status': 'pending', 'review_note': ''})
    evidence = {k: manifest[k] for k in ('export_id', 'batch_sha256', 'context_sha256',
                                        'policy_sha256', 'source_hashes', 'work_units_sha256', 'row_ids')}
    evidence.update(schema=EVIDENCE_SCHEMA, input_manifest_sha256=manifest_hash,
                    stage_a_file_sha256=draft_hash, translator='ChatGPT Pro', reviewer='ChatGPT Pro',
                    review_mode='same-model-two-pass', independent_review=False,
                    units=[{'unit_id': u['unit_id'], 'stage_a_row_ids': [], 'stage_b_row_ids': []}
                           for u in units])
    if manifest.get('review_team') == 'codex':
        evidence.update(translator='Codex (parallel Stage A)', reviewer='Codex (Pro reviewer role)')
    return delta, evidence


def evaluate(manifest, manifest_hash, baseline, draft_raw, delta, evidence, units):
    draft = decode(draft_raw)
    result = stage_a(baseline, draft)
    expected_delta, expected_evidence = templates(manifest, manifest_hash, draft, digest(draft_raw), units)
    require(set(delta) == DELTA_FIELDS, 'Unknown/missing review delta header')
    for key in ('schema', 'export_id', 'batch_sha256', 'context_sha256', 'stage_a_file_sha256'):
        require(delta[key] == expected_delta[key], 'Review delta binding mismatch: ' + key)
    require(all(isinstance(delta[k], str) for k in ('review_id', 'knowledge_review', 'notes')) and
            type(delta['pro_review_complete']) is bool and isinstance(delta['changes'], list), 'Invalid review header')
    require([r['row_id'] for r in delta['rows']] == manifest['row_ids'], 'Review row order/coverage changed')
    review_counts, approved = Counter(), []
    for base, row in zip(draft['rows'], delta['rows']):
        require(ROW_FIELDS <= set(row) <= ROW_FIELDS | {'notes'}, 'Unknown/missing review row field')
        require(row['review_status'] in {'approved', 'pending', 'changes_requested'}, 'Invalid review status')
        require(all(isinstance(row[k], str) for k in ('ko', 'reason', 'review_note')) and
                ('notes' not in row or isinstance(row['notes'], str)), 'Invalid review row text')
        require(row['hold'] is None or type(row['hold']) is bool, 'Invalid review HOLD type')
        review_counts[row['review_status']] += 1
        if row['review_status'] == 'approved':
            flow.check_translation(dict(base, **row))
            approved.append(row['row_id'])
            review_counts['approved_hold' if row['hold'] else 'approved_translation'] += 1
    require(set(evidence) == EVIDENCE_FIELDS, 'Unknown/missing evidence field')
    for key, value in expected_evidence.items():
        if key != 'units':
            require(evidence[key] == value and type(evidence[key]) is type(value), 'Evidence binding mismatch: ' + key)
    require([u['unit_id'] for u in evidence['units']] == [u['unit_id'] for u in units], 'Evidence work unit mismatch')
    a_ids, b_ids = [], []
    by_id = {r['row_id']: r for r in draft['rows']}
    for actual, unit in zip(evidence['units'], units):
        require(set(actual) == {'unit_id', 'stage_a_row_ids', 'stage_b_row_ids'}, 'Unknown evidence unit field')
        for key in ('stage_a_row_ids', 'stage_b_row_ids'):
            ids = actual[key]
            require(isinstance(ids, list) and len(ids) == len(set(ids)) and
                    ids == [rid for rid in unit['row_ids'] if rid in ids], 'Evidence row order/coverage mismatch')
        require(all(by_id[rid]['translation_status'] == 'drafted' for rid in actual['stage_a_row_ids']),
                'Evidence claims unfinished Stage A rows')
        a_ids.extend(actual['stage_a_row_ids'])
        b_ids.extend(actual['stage_b_row_ids'])
    require(set(approved) <= set(b_ids), 'Approved rows lack explicit Stage B coverage')
    complete = (not result['errors'] and not result['counts'].get('pending') and
                len(approved) == len(manifest['row_ids']) and delta['pro_review_complete'] is True and
                bool(delta['review_id'].strip()) and bool(delta['knowledge_review'].strip()) and
                a_ids == manifest['row_ids'] and b_ids == manifest['row_ids'])
    result.update(status='COMPLETE_RETURN' if complete else 'PARTIAL', review_counts=dict(review_counts),
                  target_rows=len(manifest['row_ids']), semantic_review='Supplied Pro declaration; not authenticated')
    return result


def verify_packet(packet):
    manifest = read_json(packet / 'INPUT_MANIFEST.json')
    for name, expected in manifest['files'].items():
        path = (packet / name).resolve()
        require(path.is_relative_to(packet.resolve()), 'Invalid packet path')
        require(file_hash(path) == expected, 'Packet file changed: ' + name)
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['freeze', 'status'])
    parser.add_argument('--packet', type=Path, default=Path('.'))
    parser.add_argument('--draft', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        packet = args.packet.resolve()
        manifest = verify_packet(packet)
        draft = read_json(args.draft)
        result = stage_a(read_json(packet / 'draft.json'), draft)
        if args.command == 'freeze':
            require(not result['errors'] and not result['counts'].get('pending'), 'Stage A incomplete or has technical errors')
            output = args.draft.resolve().parent.parent
            require(args.draft.parent.name == 'stageA', 'Use RETURN/stageA/draft.json')
            delta, evidence = templates(manifest, file_hash(packet / 'INPUT_MANIFEST.json'), draft,
                                        file_hash(args.draft), read_json(packet / 'WORK_UNITS.json'))
            targets = {'stageB/review_delta.json': delta, 'EVIDENCE.json': evidence,
                       'STAGE_A_LOCK.json': {'stage_a_file_sha256': file_hash(args.draft)}}
            require(not any((output / n).exists() for n in targets), 'Freeze outputs exist; preserve this version and use a new return directory')
            for name, value in targets.items():
                path = output / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(encode(value))
            result['status'] = 'FROZEN_NOT_REVIEWED'
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, KeyError, TypeError) as error:
        print(json.dumps({'status': 'ERROR', 'reason': str(error)}, ensure_ascii=False))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
