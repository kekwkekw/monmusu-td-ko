"""Network-blocked R1 contracts and failure/recovery integration, benign fixtures only."""
import copy
import json
import socket
import unittest
from unittest.mock import patch
import zipfile

import novel_api as api
import novel_batch as batch_api
import novel_wire as wire
import novel_workflow as flow
from novel_storage import digest, encode, file_hash, read_json
import test_novel_workflow as fixtures


class EfficiencyTests(unittest.TestCase):
    save = fixtures.WorkflowTests.save
    record = fixtures.WorkflowTests.record

    def setUp(self):
        self.blockers = [patch(target, side_effect=AssertionError('NETWORK/KEY FORBIDDEN')) for target in
                         ('socket.socket', 'socket.create_connection', 'http.client.HTTPSConnection', 'novel_api.credential')]
        for blocker in self.blockers:
            blocker.start()
            self.addCleanup(blocker.stop)
        fixtures.WorkflowTests.setUp(self)
        self.run = self.root / 'work/novels/compact-run'
        self.out = self.root / 'work/novels/batch-export'
        (self.root / 'OFFLINE_FIXTURE_ONLY').write_text('Synthetic fixtures only', encoding='utf-8')

    def plan(self, **kwargs):
        api.plan(self.root, self.run, batch=self.batch, wire_format='compact_v2', **kwargs)
        self.p, self.state = api.load(self.run)
        self.job = self.p['jobs'][0]
        self.ids = self.job['row_ids']
        return self.job

    def value(self):
        return {'rows': [{'i': i, 'ko': '앞으로' if r['kind'] == 'selection' else '<ruby=はな>꽃</ruby><interval=0.4>\r\n꽃입니다.'}
                         for i, r in enumerate(self.job['source']['rows'], 1)], 'holds': [], 'notes': [], 'changes_json': '[]'}

    def response(self, value=None):
        return {'id': 'resp_offline_fixture', 'model': api.MODEL, 'status': 'completed',
                'service_tier': 'default', 'reasoning': {'mode': 'standard', 'effort': 'xhigh'},
                'usage': {'input_tokens': 1000, 'output_tokens': 200, 'input_tokens_details': {'cached_tokens': 0, 'cache_write_tokens': 0},
                          'output_tokens_details': {'reasoning_tokens': 100}},
                'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': json.dumps(self.value() if value is None else value, ensure_ascii=False)}]}]}

    def jsonl(self, records, name='batch-results.jsonl'):
        path = self.root / name
        path.write_text(''.join(json.dumps(v, ensure_ascii=False) + '\n' for v in records), encoding='utf-8')
        return path

    def export_records(self, **kwargs):
        self.plan(**kwargs)
        batch_api.export(self.root, self.run, self.out)
        m = read_json(self.out / 'manifest.json')
        values = []
        for e in m['entries']:
            ids = {self.ids.index(rid) + 1 for rid in e['row_ids']}
            v = self.value()
            v['rows'] = [r for r in v['rows'] if r['i'] in ids]
            values.append({'custom_id': e['custom_id'], 'response': {'status_code': 200, 'request_id': 'mock-only', 'body': self.response(v)}, 'error': None})
        return values

    def test_minimal_roundtrip_reorder_duplicate_choices_and_hold(self):
        self.plan()
        value = self.value()
        value['rows'].reverse()
        value['holds'] = [{'i': 2, 'reason': '검수용 행별 보류'}]
        value['rows'] = [r for r in value['rows'] if r['i'] != 2]
        value['notes'] = [{'i': 1, 'text': '장면 관찰, 전역 규칙 아님'}]
        result = api.validate_response(self.root, self.response(value), self.job, self.ids)
        self.assertEqual(result['status'], 'success')
        self.assertEqual([r['row_id'] for r in result['rows']], self.ids)
        self.assertTrue(result['rows'][1]['hold'])
        self.assertEqual(wire.normalize(wire.from_legacy({'rows': result['rows'], 'changes_json': '[]'}, self.job), self.job, self.ids)['rows'], result['rows'])
        self.assertNotEqual(self.ids[0], self.ids[1])

    def test_invalid_ids_partition_notes_types_and_properties(self):
        self.plan()
        cases = []
        for bad_id in (0, 4, True, '1', 1.0):
            v = self.value(); v['rows'][0]['i'] = bad_id; cases.append(v)
        v = self.value(); v['rows'].pop(); cases.append(v)
        v = self.value(); v['rows'].append(v['rows'][0]); cases.append(v)
        v = self.value(); v['holds'] = [{'i': 1, 'reason': '충돌'}]; cases.append(v)
        for note in ([{'i': 4, 'text': 'x'}], [{'i': 1, 'text': 'x'}, {'i': 1, 'text': 'y'}]):
            v = self.value(); v['notes'] = note; cases.append(v)
        for bad in ('', ' ', None, 3):
            v = self.value(); v['rows'][0]['ko'] = bad; cases.append(v)
        v = self.value(); v['rows'][0]['approved'] = True; cases.append(v)
        v = self.value(); v['unknown'] = []; cases.append(v)
        for v in cases:
            with self.subTest(value=v), self.assertRaises(ValueError):
                wire.normalize(v, self.job, self.ids)
        with self.assertRaisesRegex(ValueError, 'context-only'):
            wire.normalize(self.value(), self.job, self.ids[:2])

    def test_refusal_incomplete_truncated_json_and_bad_proposals_are_not_hold(self):
        self.plan()
        r = self.response(); r['status'] = 'incomplete'
        self.assertEqual(api.validate_response(self.root, r, self.job, self.ids)['status'], 'incomplete')
        r = self.response(); r['output'][0]['content'] = [{'type': 'refusal', 'refusal': 'service'}]
        self.assertEqual(api.validate_response(self.root, r, self.job, self.ids)['status'], 'refused')
        r = self.response(); r['output'][0]['content'][0]['text'] = '{'
        self.assertFalse(api.validate_response(self.root, r, self.job, self.ids)['rows'])
        v = self.value(); v['changes_json'] = '{'
        result = api.validate_response(self.root, self.response(v), self.job, self.ids)
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(len(result['rows']), 3)
        self.assertFalse(any(r['hold'] for r in result['rows']))
        v['changes_json'] = json.dumps([{'kind': 'name', 'jp': '案内人', 'ko': '안내인', 'old_ko': None, 'approved': True}])
        self.assertTrue(api.validate_response(self.root, self.response(v), self.job, self.ids)['errors'])

    def test_stable_prefix_full_semantics_schema_untrusted_and_snapshot_change(self):
        self.plan()
        a, b = api.request(self.job, self.ids[:1]), api.request(self.job, self.ids[1:])
        self.assertEqual(a['input'][:-1], b['input'][:-1])
        self.assertEqual(a['text'], b['text'])
        self.assertNotEqual(a['input'][-1], b['input'][-1])
        self.assertEqual(a['prompt_cache_options'], {'mode': 'explicit', 'ttl': '30m'})
        scene = json.loads(a['input'][1]['content'][0]['text'])
        for original, array in zip(self.job['source']['rows'], scene['scene']):
            for field, val in zip(scene['scene_columns'][1:], array[1:]):
                self.assertEqual(val, original[field])
        self.assertEqual(a['input'][1]['role'], 'user')
        mutated = copy.deepcopy(self.job); mutated['context']['names']['案内人'] = '새 안내인'
        with self.assertRaisesRegex(ValueError, 'snapshot'):
            api.request(mutated)
        wire.configure(mutated)
        self.assertNotEqual(api.request(mutated)['input'][:-1], a['input'][:-1])
        self.assertNotIn('enum', json.dumps(wire.SCHEMA))

    def test_source_policy_map_and_attempt_binding_tamper(self):
        self.plan()
        for section in ('source', 'policy', 'map'):
            job = copy.deepcopy(self.job)
            if section == 'source': job['source']['rows'][0]['jp'] += 'x'
            elif section == 'policy': job['prompt']['policy'] += 'x'
            else: job['wire_map']['job_id'] = 'foreign'
            with self.assertRaises(ValueError): api.request(job)
        self.save(self.run / 'maps' / (self.job['id'] + '.json'), {'foreign': True})
        with self.assertRaisesRegex(ValueError, 'wire map'): api.load(self.run)

    def test_scoped_knowledge_projection_and_candidate_not_promoted(self):
        record = self.record()
        (self.root / 'translation/knowledge.jsonl').write_bytes(flow.knowledge.dump_knowledge([record]))
        both = self.root / 'work/novels/both'
        flow.prepare(self.root, both, self.names)
        api.plan(self.root, self.run, batch=both, wire_format='compact_v2')
        p, state = api.load(self.run)
        contexts = [json.loads(api.request(j)['input'][1]['content'][0]['text'])['context'] for j in p['jobs']]
        self.assertEqual(contexts[0]['knowledge']['required_term_ids'], ['term:flower'])
        self.assertEqual(contexts[1]['knowledge']['required_term_ids'], [])
        self.assertEqual(contexts[1]['knowledge']['effective_authority']['term:flower'], 'reference')
        self.job = p['jobs'][0]; self.ids = self.job['row_ids']
        before = encode(api.request(self.job))
        value = self.value()
        value['changes_json'] = json.dumps([{'kind': 'name', 'jp': '案内人', 'ko': '안내인', 'old_ko': None, 'approved': False}])
        result = api.validate_response(self.root, self.response(value), self.job, self.ids)
        self.assertEqual(len(result['changes']), 1)
        self.assertEqual(before, encode(api.request(self.job)))
        self.assertEqual(read_json(self.root / 'translations/ko/names.json'), {})
        changed = copy.deepcopy(record); changed['value']['ko'] = '바뀐 꽃'
        (self.root / 'translation/knowledge.jsonl').write_bytes(flow.knowledge.dump_knowledge([changed]))
        with self.assertRaises(ValueError): api.check_inputs(self.root, p, state['imports'])

    def test_foreign_attempt_binding_is_rejected_before_rows(self):
        self.plan()
        payload = api.request(self.job)
        attempt = {'id': 'fixture', 'job_id': self.job['id'], 'request_sha256': digest(encode(payload)),
                   'row_ids': self.ids, 'reservation_nano': self.p['reservation_nano'],
                   'wire_binding': dict(wire.binding(self.job, self.ids, payload), job_id='foreign')}
        self.save(self.run / 'requests/fixture.json', payload)
        self.save(self.run / 'responses/fixture.json', self.response())
        api.finish(self.root, self.run, self.p, attempt, self.response(), self.job)
        self.assertEqual(attempt['status'], 'usage_unverified')
        self.assertFalse((self.run / 'results/fixture.json').exists())

    def test_missing_billing_detail_retains_upper_range_and_reservation(self):
        self.plan()
        payload = api.request(self.job)
        attempt = {'id': 'fixture', 'job_id': self.job['id'], 'request_sha256': digest(encode(payload)),
                   'row_ids': self.ids, 'reservation_nano': self.p['reservation_nano'],
                   'wire_binding': wire.binding(self.job, self.ids, payload)}
        response = self.response()
        response['usage']['input_tokens'] = 200000
        response['usage']['input_tokens_details'] = {}
        self.save(self.run / 'requests/fixture.json', payload)
        self.save(self.run / 'responses/fixture.json', response)
        api.finish(self.root, self.run, self.p, attempt, response, self.job)
        self.assertEqual(attempt['status'], 'usage_unverified')
        self.assertGreater(attempt['accounted_nano'], attempt['reservation_nano'])
        self.assertEqual(attempt['usage_accounting']['billing_status'], 'RANGE')

    def test_chunk_sizes_spans_boundaries_and_overflow(self):
        self.plan()
        source = self.job['source']['rows'][0]
        job = copy.deepcopy(self.job)
        job['source']['rows'] = [dict(source, row_id='fixture-' + str(i), jp='文' * 20) for i in range(175)]
        job['row_ids'] = [r['row_id'] for r in job['source']['rows']]
        job['prompt']['source_rows'] = copy.deepcopy(job['source']['rows'])
        wire.configure(job)
        plans = {n: wire.chunks(job, n, api.request) for n in (7, 32, 48, 55)}
        for n, chunks in plans.items():
            self.assertEqual([r for c in chunks for r in c['row_ids']], job['row_ids'])
            self.assertTrue(all(len(c['row_ids']) <= n for c in chunks))
        self.assertLess(max(len(c['row_ids']) for c in plans[55]), 55)  # Output headroom guard, not forced 55.
        span = job['row_ids'][30:34]
        chunks = wire.chunks(job, 32, api.request, spans=[span])
        self.assertTrue(any(set(span) <= set(c['row_ids']) for c in chunks))
        job['source']['rows'][0]['jp'] = '長' * 17000
        wire.configure(job)
        self.assertTrue(wire.chunks(job, 32, api.request)[0]['overflow'])
        with self.assertRaises(ValueError): wire.chunks(job, 32, api.request, spans=[span, span])

    def test_usage_ranges_reasoning_and_ttl(self):
        self.plan()
        r = self.response()
        exact = api.usage_breakdown(r, api.PRICES)
        self.assertEqual(exact['maximum_nano'], 8000000)
        r['usage']['input_tokens_details'] = {}
        result = api.usage_breakdown(r, api.PRICES)
        self.assertEqual(result['billing_status'], 'RANGE')
        self.assertIsNone(result['ordinary_input_tokens'])
        self.assertLess(result['minimum_nano'], result['maximum_nano'])
        r = self.response(); r['usage']['output_tokens_details']['reasoning_tokens'] = 201
        with self.assertRaises(ValueError): api.usage_cost(r)
        r = self.response(); r['usage']['input_tokens_details'] = {'cached_tokens': 900, 'cache_write_tokens': 200}
        with self.assertRaises(ValueError): api.usage_cost(r)
        r = self.response(); r['usage']['input_tokens_details'] = {'cached_tokens': 0, 'cache_write_tokens': 1000,
            'cache_write_tokens_details': {'ttl_12h_tokens': 1000, 'ttl_30m_tokens': 0}}
        self.assertEqual(api.usage_cost(r), 14000000)

    def test_zero_default_and_live_gate_before_credential_or_count(self):
        self.plan()
        self.assertEqual(self.p['budget_nano'], 0)
        self.assertFalse(self.p['live_enabled'])
        for live in (False, True):
            with self.assertRaisesRegex(ValueError, 'Live disabled'):
                api.execute(self.root, self.run, self.state['plan_sha256'], live=live)
        self.assertFalse(api.load(self.run)[1]['attempts'])

    def test_compact_standard_saved_raw_crash_recovery_and_resume(self):
        self.plan(budget='1')
        fixture_response = self.response()
        class Transport:
            offline_fixture = True
            calls = []
            def post(inner, path, payload, request_id):
                inner.calls.append(path)
                return {'input_tokens': 1000} if path.endswith('input_tokens') else fixture_response
        transport = Transport()
        from datetime import datetime, timezone
        with patch.object(api, 'datetime') as clock:
            clock.now.return_value = datetime(2026, 11, 4, tzinfo=timezone.utc)
            with patch.object(api, 'finish', side_effect=OSError('crash after raw')), self.assertRaises(OSError):
                api.execute(self.root, self.run, self.state['plan_sha256'], transport=transport)
            self.assertEqual(api.execute(self.root, self.run, self.state['plan_sha256'], transport=transport)['outcome'], 'complete')
            self.assertEqual(api.execute(self.root, self.run, self.state['plan_sha256'], transport=transport)['outcome'], 'complete')
        self.assertEqual(len(transport.calls), 2)
        result = api.results(self.run, api.load(self.run)[1], self.job)[0]
        expected = api.validate_response(self.root, fixture_response, self.job, self.ids)
        self.assertEqual(list(result.values()), expected['rows'])

    def test_batch_out_of_order_idempotent_and_existing_pro_apply(self):
        records = self.export_records(chunk_rows=1)
        path = self.jsonl(list(reversed(records)))
        first = batch_api.import_files(self.root, self.out, [path])
        self.assertEqual(first, batch_api.import_files(self.root, self.out, [path]))
        self.assertEqual(len(first['records']), 3)
        stage = self.root / 'work/novels/staged'
        batch_api.stage_fixture(self.root, self.out, stage)
        api.import_job(self.root, stage, self.job['id'], self.batch)
        self.assertEqual(api.import_job(self.root, stage, self.job['id'], self.batch)['status'], 'ALREADY_IMPORTED')
        flow.prepare_review(self.root, self.batch, '001')
        review = read_json(self.batch / 'reviews/001/review.json')
        self.assertFalse(review['pro_review_complete'])
        self.assertTrue(all(r['review_status'] == 'pending' for r in review['rows']))
        original = {r['row_id']: r for r in self.job['source']['rows']}
        for row in review['rows']:
            for k, v in original[row['row_id']].items(): self.assertEqual(row[k], v)
        handoff = self.root / 'work/novels/fixture-pro.zip'
        api.handoff(self.root, self.batch, '001', handoff)
        with zipfile.ZipFile(handoff) as z:
            self.assertIn('api-review-warnings.json', z.namelist())
            self.assertIn('context.json', z.namelist())
        # Synthetic local semantic approval exercises the existing check/apply contract only.
        review.update(review_id='synthetic-fixture-only', pro_review_complete=True, knowledge_review='시험 전용')
        for row in review['rows']: row['review_status'] = 'approved'
        self.save(self.batch / 'reviews/001/review.json', review)
        flow.apply_review(self.root, self.batch, self.batch / 'reviews/001/review.json', check_only=True)
        flow.apply_review(self.root, self.batch, self.batch / 'reviews/001/review.json')
        self.assertEqual(flow.verify_all(self.root)['applied_rows'], 3)

    def test_batch_partial_error_pending_expired_and_cancelled(self):
        records = self.export_records(chunk_rows=1)
        first = batch_api.import_files(self.root, self.out, [self.jsonl(records[:1])], phase='pending')
        self.assertEqual(len(first['unfinished']), 2)
        records[1]['response'] = None; records[1]['error'] = {'code': 'batch_expired'}
        final = batch_api.import_files(self.root, self.out, [self.jsonl(records[1:2])], phase='expired')
        self.assertEqual(final['records'][records[0]['custom_id']]['status'], 'success')
        self.assertEqual(len(final['unfinished']), 2)
        self.assertEqual(final['simulated_outstanding_nano'], self.p['reservation_nano'] * 2)
        with self.assertRaisesRegex(ValueError, 'Terminal'): batch_api.import_files(self.root, self.out, phase='cancelled')

    def test_batch_rejects_duplicate_unknown_missing_foreign_or_replaced_records(self):
        records = self.export_records(chunk_rows=1)
        for bad in (records + records[:1], [dict(records[0], custom_id='foreign')], [{'response': {}}]):
            with self.assertRaises(ValueError): batch_api.import_files(self.root, self.out, [self.jsonl(bad)])
        self.assertFalse(read_json(self.out / 'ledger.json')['records'])
        batch_api.import_files(self.root, self.out, [self.jsonl(records)])
        records[0]['response']['body']['id'] = 'replacement'
        with self.assertRaisesRegex(ValueError, 'replacement'): batch_api.import_files(self.root, self.out, [self.jsonl(records)])

    def test_batch_crash_after_raw_save_replays_without_network(self):
        records = self.export_records()
        original = batch_api.atomic_write
        def crash(path, data):
            if path.name == 'ledger.json': raise OSError('simulated crash after raw/result save')
            original(path, data)
        with patch.object(batch_api, 'atomic_write', side_effect=crash), self.assertRaises(OSError):
            batch_api.import_files(self.root, self.out, [self.jsonl(records)])
        recovered = batch_api.import_files(self.root, self.out)
        self.assertFalse(recovered['unfinished'])
        self.assertEqual(recovered['network_calls'], 0)

    def test_batch_cancelled_and_no_production_fixture_staging(self):
        self.export_records()
        result = batch_api.import_files(self.root, self.out, phase='cancelled')
        self.assertEqual(len(result['unfinished']), 1)
        (self.root / 'OFFLINE_FIXTURE_ONLY').unlink()
        with self.assertRaisesRegex(ValueError, 'isolated'): batch_api.stage_fixture(self.root, self.out, self.root / 'work/novels/staged')

    def test_warnings_leave_text_hold_and_candidates_unchanged(self):
        self.plan()
        rows = wire.normalize(self.value(), self.job, self.ids)['rows']
        changes = [{'kind': 'name', 'jp': '案内人', 'ko': k, 'approved': False} for k in ('안내인', '길잡이')]
        before = encode([rows, changes])
        warnings = wire.review_warnings(self.job['source'], rows, {'花': '꽃님'}, changes)
        self.assertTrue(warnings['warnings'])
        self.assertEqual(before, encode([rows, changes]))
        self.assertEqual(warnings['semantic_review'], 'NOT_RUN')


if __name__ == '__main__':
    unittest.main()
