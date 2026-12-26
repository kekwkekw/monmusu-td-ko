"""Read-only historical 86/226 replay; report contains hashes/metrics, not a corpus copy.

No execute(), count endpoint, API credentials or network. Historical proposals are
checked against the saved context, deliberately separate from current approved Names.
"""
import argparse
import copy
from contextlib import ExitStack
import json
from pathlib import Path
from unittest.mock import patch

import novel_api as api
import novel_wire as wire
from novel_storage import atomic_write, digest, encode, file_hash, pairs, read_json, require


def replay(root):
    runs = [('86', root / 'work/novels/api-trial-20261104'),
            ('226-long', root / 'work/novels/api-chunk-trial-20261104/runs/long'),
            ('226-ranke', root / 'work/novels/api-chunk-trial-20261104/runs/ranke'),
            ('226-synthetic', root / 'work/novels/api-chunk-trial-20261104/synthetic-workspace/work/novels/api-run')]
    totals, unique, generated, metrics, fingerprints, plans = {}, set(), 0, [], {}, []
    with ExitStack() as stack:
        for name in ('socket.socket', 'socket.create_connection', 'http.client.HTTPSConnection', 'novel_api.credential'):
            stack.enter_context(patch(name, side_effect=AssertionError('OFFLINE REPLAY: network/credential forbidden')))
        for label, run in runs:
            p, state = api.load(run)
            jobs = {j['id']: j for j in p['jobs']}
            # Original plan, checkpoint, requests, responses and normalized results are read only.
            for path in (run / 'plan.json', run / 'state.json'):
                fingerprints[path.relative_to(root).as_posix()] = file_hash(path)
            for job in jobs.values():
                require(digest(encode(api.request(job))) == job['payload_sha256'], 'Legacy full-job builder changed')
                compact = copy.deepcopy(job)
                wire.configure(compact)
                options = {}
                for n in (7, 32, 48, 55):
                    cp = wire.chunks(compact, n, api.request)
                    options[str(n)] = {'rows_per_chunk': [len(c['row_ids']) for c in cp],
                                       'overflow_chunks': sum(c['overflow'] for c in cp),
                                       'request_bytes': sum(c['request_utf8_bytes'] for c in cp)}
                plans.append({'cohort': label, 'scene': job['scenario_name'], 'effort': job['effort'], 'options': options})
            for attempt in state['attempts']:
                require(attempt['generation_sent'] and attempt['status'] == 'success', 'Unexpected historical attempt')
                job = jobs[attempt['job_id']]
                paths = {kind: run / kind / (attempt['id'] + '.json') for kind in ('requests', 'responses', 'results')}
                for kind, path in paths.items():
                    fingerprint = file_hash(path)
                    key = {'requests': 'request_sha256', 'responses': 'response_sha256', 'results': 'result_sha256'}[kind]
                    require(fingerprint == attempt[key], 'Historical artifact hash changed')
                    fingerprints[path.relative_to(root).as_posix()] = fingerprint
                expected = attempt['row_ids']
                request = read_json(paths['requests'])
                require(request == api.request(job, expected), 'Legacy per-call request changed')
                response = read_json(paths['responses'])
                saved = read_json(paths['results'])
                compact = copy.deepcopy(job)
                wire.configure(compact)
                original_value = json.loads(''.join(part['text'] for out in response['output'] if out['type'] == 'message'
                                                   for part in out['content'] if part['type'] == 'output_text'), object_pairs_hook=pairs)
                minimal = wire.from_legacy(original_value, compact)
                require(wire.normalize(minimal, compact, expected) == original_value, 'Round-trip fields changed')
                converted = copy.deepcopy(response)
                converted['output'] = [{'type': 'message', 'content': [{'type': 'output_text', 'text': wire.compact_json(minimal)}]}]
                # Restore ONLY the historical validation inputs. No proposal is applied or rebased.
                actual_read = api.read_json
                def historical_read(path):
                    if path == root / 'translations/ko/names.json':
                        return copy.deepcopy(job['context']['names'])
                    return actual_read(path)
                with patch.object(api, 'read_json', side_effect=historical_read), \
                     patch.object(api.flow.knowledge, 'load_current', return_value=copy.deepcopy(job['context']['knowledge']['records'])):
                    legacy_result = api.validate_response(root, response, job, expected)
                    new_result = api.validate_response(root, converted, compact, expected)
                require(legacy_result == new_result == saved, 'Historical normalizer/proposal result changed')
                canonical = {r['row_id']: r for r in job['source']['rows']}
                restored = [dict(canonical[r['row_id']], **{k: v for k, v in r.items() if k != 'row_id'}, translation_status='drafted') for r in new_result['rows']]
                for row in restored:
                    require(all(row[k] == v for k, v in canonical[row['row_id']].items()), 'Canonical source field changed')
                accounting = api.usage_breakdown(response, p['prices'])
                require(accounting['billing_status'] == 'EXACT', 'Unknown historical billing')
                cohort = '86-' + job['effort'] if label == '86' else '226'
                totals[cohort] = totals.get(cohort, 0) + accounting['maximum_nano']
                generated += len(expected)
                unique.update(expected)
                compact_request = api.request(compact, expected)
                compact_t1 = copy.deepcopy(compact); wire.configure(compact_t1, 'compact')
                indices = wire.verify(compact)
                scene = json.loads(compact_request['input'][1]['content'][0]['text'])
                require(len(scene['scene']) == len(job['source']['rows']), 'Scene shortened')
                for source, array in zip(job['source']['rows'], scene['scene']):
                    require(array == [indices[source['row_id']]] + [source[k] for k in wire.COLUMNS[1:]], 'Scene semantics changed')
                binding = wire.binding(compact, expected, compact_request)
                other = api.request(compact, expected[:1])
                require(compact_request['input'][:-1] == other['input'][:-1] and compact_request['text'] == other['text'], 'Unstable prefix/schema')
                metrics.append({'cohort': label, 'scene': job['scenario_name'], 'effort': job['effort'],
                                'attempt_id': attempt['id'], 'rows': len(expected),
                                'old_output_utf8_bytes': len(wire.compact_json(original_value).encode('utf-8')),
                                'compact_output_utf8_bytes': len(wire.compact_json(minimal).encode('utf-8')),
                                'old_request_utf8_bytes': len(wire.compact_json(request).encode('utf-8')),
                                'compact_t1_request_utf8_bytes': len(wire.compact_json(api.request(compact_t1, expected)).encode('utf-8')),
                                'stable_request_utf8_bytes': len(wire.compact_json(compact_request).encode('utf-8')),
                                'binding': binding, 'historical_usage_accounting': accounting,
                                'proposals': len(saved['changes']), 'result_equal': True,
                                'provenance': 'original_saved_response + deterministic_compact_conversion'})
        require(totals == {'86-high': 401726000, '86-xhigh': 629126000, '226': 2139454000}, 'Historical cost total changed')
        require(generated == 398 and len(unique) == 285 and len(metrics) == 18, 'Historical coverage changed')
        require(all(file_hash(root / name) == sha for name, sha in fingerprints.items()), 'Replay modified historical files')
    byte_totals = {key: sum(m[key] for m in metrics) for key in ('old_output_utf8_bytes', 'compact_output_utf8_bytes',
                    'old_request_utf8_bytes', 'compact_t1_request_utf8_bytes', 'stable_request_utf8_bytes')}
    return {'status': 'PASS', 'historical_attempts': 18, 'historical_generated_row_outputs': generated, 'unique_canonical_rows': len(unique),
            'new_api_calls': 0, 'new_api_cost_usd': '0', 'remote_token_count': 0, 'prewarm': 0, 'batch_network_calls': 0,
            'historical_cost_usd': {k: api.usd(v) for k, v in totals.items()}, 'byte_totals': byte_totals,
            'byte_metric_warning': 'UTF-8 serialization only, not tokens, live savings, cache hit or new translation quality',
            'semantic_review_new_model': 'NOT_RUN', 'live_cost_measurement': 'NOT_RUN',
            'historical_context_only': True, 'current_names_injected': False,
            'fingerprints': fingerprints, 'attempts': metrics, 'offline_chunk_plans': plans}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=api.flow.ROOT)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    out = api.local_path(root, args.out)
    require(not out.exists(), 'Replay report requires a new path')
    result = replay(root)
    atomic_write(out, encode(result))
    print(json.dumps({k: v for k, v in result.items() if k not in ('fingerprints', 'attempts', 'offline_chunk_plans')}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
