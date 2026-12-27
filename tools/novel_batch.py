"""LOCAL ONLY Batch JSONL adapter. No upload, submit, poll, cancel, or credential code.

R1 imports are explicitly fixture/replay evidence, isolated from the production ledger.
Canonical results can be exercised through PRO in a marked synthetic workspace only.
"""
import argparse
import copy
import json
from pathlib import Path
import uuid

import novel_api as api
from novel_storage import atomic_write, digest, encode, file_hash, pairs, publish, read_json, require, workspace_lock


def export(root, run, out):
    require(not out.exists(), 'Batch export requires a new directory')
    api.local_path(root, out)
    p, state = api.load(run)
    api.check_inputs(root, p, state['imports'])
    require(not any(a.get('status') in ('running', 'unknown', 'usage_unverified') for a in state['attempts']),
            'Resolve outstanding requests before Batch export')
    jobs = {j['id']: j for j in p['jobs']}
    entries, lines, artifacts = [], [], {}
    run_identity = digest(encode([api.relative(root, run), state['plan_sha256']]))
    for work in state['work_items']:
        if work.get('superseded') or work.get('blocked_reason') or work['job_id'] in state['imports']:
            continue
        job = jobs[work['job_id']]
        good, _, _ = api.results(run, state, job)
        targets = [rid for rid in work['row_ids'] if rid not in good]
        if not targets:
            continue
        custom = 'mm-' + uuid.uuid4().hex
        body = api.request(job, targets)
        entry = {'custom_id': custom, 'job_id': job['id'], 'work_id': work['id'], 'row_ids': targets,
                 'request_sha256': digest(encode(body)), 'reservation_nano': p['reservation_nano']}
        if job.get('wire_format') == 'compact_v2':
            entry['wire_binding'] = api.wire.binding(job, targets, body)
        entries.append(entry)
        lines.append({'custom_id': custom, 'method': 'POST', 'url': '/v1/responses', 'body': body})
        artifacts['requests/' + custom + '.json'] = encode(body)
    require(entries, 'No unfinished eligible Batch work')
    jsonl = ''.join(json.dumps(v, ensure_ascii=False, separators=(',', ':')) + '\n' for v in lines).encode('utf-8')
    manifest = {'schema': 'monmusu-offline-batch-r1', 'run': api.relative(root, run), 'run_identity': run_identity,
                'plan_sha256': state['plan_sha256'], 'jsonl_sha256': digest(jsonl), 'entries': entries,
                'fixture_only': True, 'live_enabled': False, 'actual_api_cost_nano': 0,
                'planned_worst_case_nano': sum(e['reservation_nano'] for e in entries),
                'discount_assumed': False, 'cache_hit_assumed': False}
    artifacts.update({'manifest.json': encode(manifest), 'requests.jsonl': jsonl,
                      'ledger.json': encode({'manifest_sha256': digest(encode(manifest)), 'phase': 'prepared',
                                             'records': {}, 'network_calls': 0, 'actual_api_cost_nano': 0})})
    publish(root, {api.relative(root, out) + '/' + path: raw for path, raw in artifacts.items()})
    return {'status': 'OFFLINE_BATCH_EXPORTED', 'requests': len(entries), 'out': str(out),
            'manifest_sha256': digest(encode(manifest)), 'network_calls': 0, 'live_enabled': False}


def load(root, out):
    m, ledger = read_json(out / 'manifest.json'), read_json(out / 'ledger.json')
    require(m['schema'] == 'monmusu-offline-batch-r1' and m['fixture_only'] is True, 'Unknown Batch manifest')
    require(file_hash(out / 'manifest.json') == ledger['manifest_sha256'] and
            file_hash(out / 'requests.jsonl') == m['jsonl_sha256'], 'Batch manifest/JSONL changed')
    run = api.local_path(root, Path(m['run']))
    p, state = api.load(run)
    require(state['plan_sha256'] == m['plan_sha256'] and
            m['run_identity'] == digest(encode([api.relative(root, run), state['plan_sha256']])), 'Foreign/stale Batch run')
    api.check_inputs(root, p, state['imports'])
    jobs = {j['id']: j for j in p['jobs']}
    for e in m['entries']:
        body = read_json(out / 'requests' / (e['custom_id'] + '.json'))
        require(digest(encode(body)) == e['request_sha256'] and body == api.request(jobs[e['job_id']], e['row_ids']), 'Batch request changed')
        if jobs[e['job_id']].get('wire_format') == 'compact_v2':
            require(e['wire_binding'] == api.wire.binding(jobs[e['job_id']], e['row_ids'], body), 'Batch map binding changed')
    return m, ledger, p


def import_files(root, out, files=(), *, phase='completed'):
    require(phase in ('pending', 'completed', 'expired', 'cancelled', 'failed'), 'Invalid Batch phase')
    m, ledger, p = load(root, out)
    require(ledger['phase'] in ('prepared', 'pending', phase), 'Terminal Batch phase cannot change')
    entries = {e['custom_id']: e for e in m['entries']}
    jobs = {j['id']: j for j in p['jobs']}
    records = {}
    for file in files:
        for line in file.read_text(encoding='utf-8').splitlines():
            if not line.strip():
                continue
            value = json.loads(line, object_pairs_hook=pairs)
            require(isinstance(value, dict) and value.get('custom_id') in entries, 'Unknown/missing/foreign Batch custom_id')
            cid = value['custom_id']
            require(cid not in records, 'Duplicate Batch custom_id in import')
            records[cid] = value
    # Validate the entire file identity before durable import. Raw is written first for crash recovery.
    for cid, value in records.items():
        raw = out / 'responses' / (cid + '.json')
        require(not raw.exists() or file_hash(raw) == digest(encode(value)), 'Batch result replacement refused')
        if cid in ledger['records']:
            require(ledger['records'][cid]['raw_sha256'] == digest(encode(value)), 'Imported Batch result changed')
    for cid, value in records.items():
        atomic_write(out / 'responses' / (cid + '.json'), encode(value))
    # Saved raw without a ledger entry is replayed after interruption, never regenerated.
    for cid, e in entries.items():
        raw = out / 'responses' / (cid + '.json')
        if not raw.exists():
            continue
        if cid in ledger['records']:
            old = ledger['records'][cid]
            require(file_hash(raw) == old['raw_sha256'] and
                    (not old.get('result_sha256') or file_hash(out / 'results' / (cid + '.json')) == old['result_sha256']), 'Saved Batch result changed')
            continue
        value = read_json(raw)
        require(value.get('custom_id') == cid, 'Raw Batch identity changed')
        record = {'raw_sha256': file_hash(raw), 'status': 'error', 'provenance': 'OFFLINE_FIXTURE_OR_REPLAY',
                  'actual_api_cost_nano': 0, 'simulated_reserved_nano': e['reservation_nano']}
        response = value.get('response')
        if response and response.get('status_code') == 200 and not value.get('error'):
            body = response.get('body')
            require(isinstance(body, dict), 'Missing Batch response body')
            job = jobs[e['job_id']]
            try:
                accounting = api.usage_breakdown(body, p['prices'])
                require(accounting['billing_status'] == 'EXACT' and accounting['maximum_nano'] <= e['reservation_nano']
                        and accounting['cache_write_12h_tokens'] == 0
                        and body['usage']['input_tokens'] <= p['max_input_tokens']
                        and body['usage']['output_tokens'] <= job['max_output_tokens'], 'Batch usage unverified')
                require(body.get('model') == api.MODEL or body.get('model', '').startswith(api.MODEL + '-'), 'Unexpected Batch model')
                require(body.get('service_tier', 'default') in ('default', None)
                        and (body.get('reasoning') or {}).get('mode', 'standard') == 'standard'
                        and (body.get('reasoning') or {}).get('effort', job['effort']) == job['effort'], 'Unexpected Batch mode')
                result = api.validate_response(root, body, job, e['row_ids'])
                atomic_write(out / 'results' / (cid + '.json'), encode(result))
                record.update(status=result['status'], result_sha256=file_hash(out / 'results' / (cid + '.json')),
                              usage_accounting=accounting, simulated_reserved_nano=0,
                              simulated_accounted_nano=accounting['maximum_nano'])
            except (ValueError, TypeError, KeyError) as error:
                record.update(status='usage_unverified', error=str(error))
        else:
            # Error/expiry/cancellation does not prove that no billable work occurred.
            record['error'] = value.get('error') or {'status_code': response.get('status_code') if response else None}
        ledger['records'][cid] = record
        atomic_write(out / 'ledger.json', encode(ledger))
    ledger['phase'] = phase
    ledger['unfinished'] = [cid for cid in entries if ledger['records'].get(cid, {}).get('status') != 'success']
    ledger['missing'] = [cid for cid in entries if cid not in ledger['records']]
    ledger['simulated_outstanding_nano'] = sum(ledger['records'].get(cid, {}).get('simulated_reserved_nano', entries[cid]['reservation_nano']) for cid in entries)
    atomic_write(out / 'ledger.json', encode(ledger))
    return ledger


def stage_fixture(root, out, destination):
    """Exercise existing import/review/check in synthetic workspaces only; never production."""
    require(root.resolve() != api.flow.ROOT.resolve() and (root / 'OFFLINE_FIXTURE_ONLY').is_file(),
            'Fixture staging is restricted to a marked isolated workspace')
    require(not destination.exists(), 'Fixture stage requires a new run')
    m, ledger, p = load(root, out)
    value = copy.deepcopy(p)
    value.update(offline_fixture=True, live_enabled=False, budget_nano=0, campaign=None, campaign_sha256=None)
    state = {'schema': 'monmusu-api-state-v1', 'plan_sha256': digest(encode(value)), 'attempts': [],
             'imports': {}, 'work_items': p['work_items']}
    artifacts = {'plan.json': encode(value)}
    for job in p['jobs']:
        if job.get('wire_format') == 'compact_v2':
            artifacts['maps/' + job['id'] + '.json'] = encode(job['wire_map'])
    for e in m['entries']:
        cid = e['custom_id']
        record = ledger['records'].get(cid, {})
        if not record.get('result_sha256'):
            continue
        raw = (out / 'results' / (cid + '.json')).read_bytes()
        require(digest(raw) == record['result_sha256'], 'Fixture result changed')
        artifacts['results/' + cid + '.json'] = raw
        state['attempts'].append(dict(e, id=cid, result_sha256=digest(raw), status=record['status'],
                                     accounted_nano=0, generation_sent=False, http_calls=0,
                                     provenance='OFFLINE_FIXTURE_OR_REPLAY'))
    artifacts['state.json'] = encode(state)
    publish(root, {api.relative(root, destination) + '/' + path: raw for path, raw in artifacts.items()})
    return api.summary(destination)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=api.flow.ROOT)
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('export')
    p.add_argument('--run', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p = sub.add_parser('import-fixture')
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--file', type=Path, action='append', default=[])
    p.add_argument('--phase', choices=('pending', 'completed', 'expired', 'cancelled', 'failed'), default='completed')
    p = sub.add_parser('stage-fixture')
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--destination', type=Path, required=True)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    try:
        with workspace_lock(root):
            out = api.local_path(root, args.out)
            if args.command == 'export':
                result = export(root, api.local_path(root, args.run), out)
            elif args.command == 'stage-fixture':
                result = stage_fixture(root, out, api.local_path(root, args.destination))
            else:
                result = import_files(root, out, args.file, phase=args.phase)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, KeyError, TypeError) as error:
        print(json.dumps({'status': 'ERROR', 'reason': str(error)}, ensure_ascii=False))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
