"""R1.1 regressions with real project dependencies and network-denied synthetic workspaces."""
import copy
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch
import zipfile

import novel_api as api
import novel_campaign as campaign
import novel_maintenance as maintenance
import novel_wire as wire
import novel_workflow as flow
import test_novel_efficiency as ef
from test_novel_api import FakeTransport
from novel_storage import digest, encode, file_hash, read_json

PARITY_RESULTS = []


class R11Tests(unittest.TestCase):
    setUp = ef.EfficiencyTests.setUp
    save = ef.EfficiencyTests.save
    plan = ef.EfficiencyTests.plan
    value = ef.EfficiencyTests.value
    response = ef.EfficiencyTests.response

    def execute(self, run, transport, retry=()):
        with patch.object(api, 'datetime') as clock:
            clock.now.return_value = datetime(2026, 11, 5, tzinfo=timezone.utc)
            return api.execute(self.root, run, api.load(run)[1]['plan_sha256'], retry, transport)

    def fake_compact(self, mutation=None):
        case = self
        class Compact:
            offline_fixture = True
            def __init__(self): self.calls = []
            def post(self, path, payload, request_id):
                self.calls.append(path)
                if path.endswith('input_tokens'): return {'input_tokens': 1000}
                targets = set(json.loads(payload['input'][-1]['content'][0]['text'])['target_i'])
                value = case.value()
                value['rows'] = [r for r in value['rows'] if r['i'] in targets]
                response = case.response(value)
                if mutation: mutation(response, targets)
                return response
        return Compact()

    def mark_run(self):
        p, state = api.load(self.run)
        p['offline_fixture'] = True
        state['plan_sha256'] = digest(encode(p))
        self.save(self.run / 'plan.json', p)
        self.save(self.run / 'state.json', state)

    def fingerprints(self, path):
        return {p.relative_to(path).as_posix(): file_hash(p) for p in path.rglob('*') if p.is_file()}

    def crash(self, fixture=False):
        self.plan(budget='5')
        if fixture: self.mark_run()
        with patch.object(api, 'finish', side_effect=OSError('raw persisted, result not yet validated')), self.assertRaises(OSError):
            self.execute(self.run, self.fake_compact())

    def test_f01_null_empty_nontext_names_only_approved_text_warns_without_mutation(self):
        self.plan()
        source = {'rows': [{'row_id': 'r', 'jp': '案内人 花 ご主人くん'}]}
        rows = [{'row_id': 'r', 'ko': '안내인이 꽃을 주인 군에게', 'hold': False, 'notes': '관찰', 'reason': ''}]
        changes = [{'kind': 'name', 'jp': '案内人', 'ko': '안내인', 'old_ko': None, 'approved': False}]
        for val in (None, '', ' ', 1, [], {}):
            names = {'案内人': val, '花': '꽃'}
            before = encode([source, rows, names, changes])
            result = wire.review_warnings(source, rows, names, changes)
            self.assertFalse(result['warnings'])
            self.assertEqual(before, encode([source, rows, names, changes]))
        result = wire.review_warnings(source, rows, {'案内人': '길잡이'}, changes)
        self.assertEqual(result['warnings'][0]['kind'], 'approved_name_not_literal')

    def test_f01_legacy_and_compact_import_accept_null_name_in_jp(self):
        for fmt in ('legacy', 'compact_v2'):
            with self.subTest(format=fmt):
                batch = self.root / ('work/novels/import-' + fmt)
                flow.prepare(self.root, batch, [self.names[0]])
                context = read_json(batch / 'context.json'); context['names']['花'] = None
                self.save(batch / 'context.json', context)
                doc = read_json(batch / 'batch.json'); doc['context_sha256'] = file_hash(batch / 'context.json')
                self.save(batch / 'batch.json', doc)
                draft = read_json(batch / 'draft.json'); draft['batch_sha256'] = file_hash(batch / 'batch.json')
                self.save(batch / 'draft.json', draft)
                run = self.root / ('work/novels/run-' + fmt)
                api.plan(self.root, run, batch=batch, wire_format=fmt, budget='5')
                self.job = api.load(run)[0]['jobs'][0]; self.ids = self.job['row_ids']
                self.assertIsNone(self.job['context']['names']['花'])
                self.execute(run, FakeTransport() if fmt == 'legacy' else self.fake_compact())
                result = api.import_job(self.root, run, self.job['id'], batch)
                self.assertEqual(result['rows'], 3)
                self.assertEqual(read_json(self.root / 'translations/ko/names.json'), {})
                self.assertTrue(all(r['translation_status'] == 'drafted' for r in read_json(batch / 'draft.json')['rows']))

    def test_f02_import_recovery_and_raw_recovery_share_isolation_guard(self):
        self.crash(fixture=True)
        before = self.fingerprints(self.run)
        for production_identity in (False, True):
            marker = self.root / 'OFFLINE_FIXTURE_ONLY'
            if not production_identity: marker.unlink()
            with patch.object(flow, 'ROOT', self.root if production_identity else flow.ROOT):
                for function in (api.import_job, api.recover_job):
                    with self.assertRaisesRegex(ValueError, 'Offline fixtures'):
                        function(self.root, self.run, self.job['id'], self.root / 'work/novels/blocked')
            if not production_identity: marker.write_text('synthetic only')
        self.assertEqual(before, self.fingerprints(self.run))
        self.assertFalse((self.root / 'work/novels/blocked').exists())

    def test_f02_recovery_marker_survives_repeat_handoff_and_new_plan(self):
        self.crash(fixture=True)
        before = self.fingerprints(self.run)
        destination = self.root / 'work/novels/recovered'
        self.assertEqual(api.recover_job(self.root, self.run, self.job['id'], destination)['rows'], 3)
        self.assertTrue(read_json(destination / 'api-recovery.json')['offline_fixture'])
        self.assertEqual(api.recover_job(self.root, self.run, self.job['id'], destination)['status'], 'RECOVERY_PRESERVED')
        another = self.root / 'work/novels/recovered-again'
        api.recover_job(self.root, self.run, self.job['id'], another)
        self.assertTrue(read_json(another / 'api-recovery.json')['offline_fixture'])
        flow.prepare_review(self.root, destination, '001')
        out = self.root / 'work/novels/recovered-pro.zip'
        api.handoff(self.root, destination, '001', out)
        with zipfile.ZipFile(out) as archive:
            self.assertTrue(json.loads(archive.read('api-recovery.json'))['offline_fixture'])
            self.assertFalse(json.loads(archive.read('reviews/001/review.json'))['pro_review_complete'])
        # A new plan from a remaining blank fixture row must not launder its origin.
        draft = read_json(another / 'draft.json')
        draft['rows'][0].update(ko='', hold=None, reason='', notes='', translation_status='pending')
        self.save(another / 'draft.json', draft)
        new_run = self.root / 'work/novels/from-fixture'
        api.plan(self.root, new_run, batch=another)
        self.assertTrue(api.load(new_run)[0]['offline_fixture'])
        self.assertEqual(before, self.fingerprints(self.run))
        (self.root / 'OFFLINE_FIXTURE_ONLY').unlink()
        for function in (lambda: flow.load_batch(self.root, destination),
                         lambda: api.recover_job(self.root, self.run, self.job['id'], destination),
                         lambda: api.handoff(self.root, destination, '001', self.root / 'work/novels/blocked.zip')):
            with self.assertRaisesRegex(ValueError, 'Offline fixtures'): function()

    def test_f02_direct_import_marks_batch_and_source_update_excludes_fixture(self):
        self.plan(budget='5'); self.mark_run()
        self.execute(self.run, self.fake_compact())
        api.import_job(self.root, self.run, self.job['id'], self.batch)
        self.assertTrue(read_json(self.batch / 'api-provenance.json')['offline_fixture'])
        # Neither pending draft nor saved run becomes source-update translation evidence.
        evidence = maintenance.evidence_index(self.root, {self.job['item']['document_sha256'], digest(encode(self.job['source']))})
        self.assertEqual(evidence, ({}, {}, {}))
        (self.root / 'OFFLINE_FIXTURE_ONLY').unlink()
        with self.assertRaisesRegex(ValueError, 'Offline fixtures'):
            api.import_job(self.root, self.run, self.job['id'], self.batch)

    def test_f03_finish_recovery_parity_matrix_and_original_run_immutable(self):
        self.crash()
        base_hashes = self.fingerprints(self.run)
        cases = ['valid', 'foreign_binding', 'missing_request', 'changed_request', 'payload_with_updated_hash',
                 'missing_request_hash', 'missing_map', 'changed_map', 'source_changed', 'cache_range', 'cache_12h',
                 'wrong_model', 'wrong_effort', 'wrong_mode', 'wrong_tier', 'input_cap', 'output_cap',
                 'response_hash', 'missing_reasoning', 'missing_tier', 'refusal', 'incomplete']
        for case in cases:
            with self.subTest(case=case):
                run = self.root / ('work/novels/matrix-' + case)
                shutil.copytree(self.run, run)
                p, state = api.load(run); job = p['jobs'][0]; attempt = state['attempts'][0]
                req = run / 'requests' / (attempt['id'] + '.json')
                resp = run / 'responses' / (attempt['id'] + '.json')
                response = read_json(resp)
                if case == 'foreign_binding': attempt['wire_binding']['job_id'] = 'foreign'
                elif case == 'missing_request': req.unlink()
                elif case in ('changed_request', 'payload_with_updated_hash'):
                    payload = read_json(req); payload['max_output_tokens'] -= 1; self.save(req, payload)
                    if case == 'payload_with_updated_hash':
                        attempt['request_sha256'] = file_hash(req)
                        attempt['wire_binding'] = wire.binding(job, attempt['row_ids'], payload)
                elif case == 'missing_request_hash': attempt.pop('request_sha256')
                elif case == 'missing_map': (run / 'maps' / (job['id'] + '.json')).unlink()
                elif case == 'changed_map': self.save(run / 'maps' / (job['id'] + '.json'), {'foreign': True})
                elif case == 'source_changed':
                    job['source']['rows'][0]['jp'] += 'changed'
                    self.save(run / 'plan.json', p); state['plan_sha256'] = file_hash(run / 'plan.json')
                elif case == 'cache_range': response['usage']['input_tokens_details'] = {}
                elif case == 'cache_12h': response['usage']['input_tokens_details'] = {'cached_tokens': 0, 'cache_write_tokens': 1000, 'cache_write_tokens_details': {'ttl_12h_tokens': 1000}}
                elif case == 'wrong_model': response['model'] = 'wrong-model'
                elif case == 'wrong_effort': response['reasoning']['effort'] = 'high'
                elif case == 'wrong_mode': response['reasoning']['mode'] = 'pro'
                elif case == 'wrong_tier': response['service_tier'] = 'priority'
                elif case == 'input_cap': response['usage']['input_tokens'] = 20001
                elif case == 'output_cap': response['usage']['output_tokens'] = 25001
                elif case == 'response_hash': attempt['response_sha256'] = '0' * 64
                elif case == 'missing_reasoning': response.pop('reasoning')
                elif case == 'missing_tier': response.pop('service_tier')
                elif case == 'refusal': response['output'][0]['content'] = [{'type': 'refusal', 'refusal': 'fixture'}]
                elif case == 'incomplete': response.update(status='incomplete', incomplete_details={'reason': 'max_output_tokens'})
                self.save(resp, response); self.save(run / 'state.json', state)
                before = self.fingerprints(run)
                destination = self.root / ('work/novels/recovery-' + case)
                if case == 'valid':
                    self.assertEqual(api.recover_job(self.root, run, job['id'], destination)['status'], 'RECOVERED_UNREVIEWED')
                    recovery_status = 'RECOVERED_UNREVIEWED'
                else:
                    with self.assertRaises(ValueError): api.recover_job(self.root, run, job['id'], destination)
                    self.assertFalse(destination.exists())
                    recovery_status = 'REJECTED_NO_DRAFT'
                self.assertEqual(before, self.fingerprints(run))
                finished = copy.deepcopy(attempt)
                api.finish(self.root, run, p, finished, response, job)
                expected = 'success' if case == 'valid' else case if case in ('refusal', 'incomplete') else 'usage_unverified'
                if expected == 'refusal': expected = 'refused'
                self.assertEqual(finished['status'], expected)
                if expected == 'usage_unverified':
                    self.assertGreaterEqual(finished['accounted_nano'], attempt['reservation_nano'])
                PARITY_RESULTS.append({'case': case, 'finish': finished['status'], 'recovery': recovery_status,
                                       'original_run_unchanged_by_recovery': True, 'new_api_calls': 0})
        self.assertEqual(base_hashes, self.fingerprints(self.run))

    def test_f03_legacy_raw_and_completed_recovery_remain_compatible(self):
        api.plan(self.root, self.run, batch=self.batch, budget='5')
        job = api.load(self.run)[0]['jobs'][0]
        with patch.object(api, 'finish', side_effect=OSError('crash')), self.assertRaises(OSError):
            self.execute(self.run, FakeTransport())
        before = self.fingerprints(self.run)
        self.assertEqual(api.recover_job(self.root, self.run, job['id'], self.root / 'work/novels/raw-legacy')['rows'], 3)
        self.assertEqual(before, self.fingerprints(self.run))
        self.execute(self.run, FakeTransport())
        before = self.fingerprints(self.run)
        self.assertEqual(api.recover_job(self.root, self.run, job['id'], self.root / 'work/novels/done-legacy')['rows'], 3)
        self.assertEqual(before, self.fingerprints(self.run))

    def test_f04_span_selection_and_old_compact_overflow_block_replan(self):
        self.plan()
        job = copy.deepcopy(self.job)
        original = job['source']['rows'][0]
        job['source']['rows'] = [dict(original, row_id='r' + str(i), kind='dialogue') for i in range(1, 5)]
        job['row_ids'] = [r['row_id'] for r in job['source']['rows']]
        wire.configure(job)
        span = ['r2', 'r3']
        for mode in ('explicit_span', 'selection', 'missing_boundary_metadata'):
            if mode == 'selection':
                for row in job['source']['rows'][1:3]: row['kind'] = 'selection'
                wire.configure(job)
            chunks = wire.chunks(job, 32, api.request, spans=[span] if mode == 'explicit_span' else [])
            self.assertTrue(any(set(span) <= set(c['row_ids']) for c in chunks))
            work = {'id': 'w', 'job_id': job['id'], 'row_ids': job['row_ids']}
            state = {'work_items': [work], 'attempts': [{'accounted_nano': 600000000, 'generation_sent': True, 'http_calls': 2}]}
            old_attempts = copy.deepcopy(state['attempts'])
            api.split_work(state, work, job['row_ids'], 'output_limit', job)
            self.assertEqual(len(state['work_items']), 1)
            self.assertIn('blocked/replan', work['blocked_reason'])
            self.assertEqual(old_attempts, state['attempts'])
            self.assertNotIn('hold', work)

    def test_f04_runtime_output_overflow_preserves_charge_other_success_and_no_retry(self):
        self.plan(budget='5', chunk_rows=1)
        def overflow(response, targets):
            if 2 in targets: response.update(status='incomplete', incomplete_details={'reason': 'max_output_tokens'})
        transport = self.fake_compact(overflow)
        first = self.execute(self.run, transport)
        self.assertEqual(first['jobs'][0]['valid_rows'], 2)
        self.assertEqual(first['generation_calls'], 3)
        self.assertEqual(len(first['blocked_work']), 1)
        state = api.load(self.run)[1]
        before = encode(state['attempts'])
        self.execute(self.run, transport, [self.job['id']])
        self.assertEqual(len(transport.calls), 6)
        self.assertEqual(encode(api.load(self.run)[1]['attempts']), before)
        self.assertTrue(all(a['accounted_nano'] > 0 for a in state['attempts']))

    def test_f04_runtime_count_overflow_never_generates_or_splits(self):
        self.plan(budget='5')
        transport = FakeTransport(count=20001)
        result = self.execute(self.run, transport)
        self.assertEqual(result['http_calls'], 1)
        self.assertEqual(result['generation_calls'], 0)
        self.assertEqual(len(result['blocked_work']), 1)
        self.assertEqual(len(api.load(self.run)[1]['work_items']), 1)

    def test_shared_campaign_generation_and_http_caps_across_variant_runs(self):
        folder = self.root / 'work/novels/campaign'
        campaign.create(self.root, folder, api.money('4'), max_generation_calls=6, max_http_calls=12)
        for index, fmt in enumerate(('legacy', 'compact_v2', 'legacy')):
            run = self.root / ('work/novels/variant-' + str(index))
            api.plan(self.root, run, batch=self.batch, budget='4', wire_format=fmt, chunk_rows=1, campaign=folder)
            self.job = api.load(run)[0]['jobs'][0]; self.ids = self.job['row_ids']
            transport = FakeTransport() if fmt == 'legacy' else self.fake_compact()
            result = self.execute(run, transport)
            if index == 2:
                self.assertEqual(transport.calls, [])
                self.assertEqual(result['stop_reason'], 'CAMPAIGN_BUDGET_LIMIT')
        status = campaign.status(self.root, folder)
        self.assertEqual((status['generation_calls'], status['http_calls']), (6, 12))
        self.assertLess(status['accounted_nano'], api.money('4'))

    def test_shared_http_cap_counts_count_failures_and_unknown_generations(self):
        folder = self.root / 'work/novels/campaign'
        campaign.create(self.root, folder, api.money('4'), max_generation_calls=6, max_http_calls=3)
        for index in range(2):
            run = self.root / ('work/novels/count-' + str(index))
            api.plan(self.root, run, batch=self.batch, budget='4', wire_format='compact_v2', campaign=folder)
            transport = FakeTransport(count=20001) if index == 0 else FakeTransport(fail=api.TransportError())
            result = self.execute(run, transport)
            if index == 1: self.assertEqual(result['reserved_or_spent_usd'], '0.6')
        status = campaign.status(self.root, folder)
        self.assertEqual((status['generation_calls'], status['http_calls']), (1, 3))
        self.assertFalse(campaign.can_reserve(self.root, folder, 600000000))

    def test_h01_rollback_default_and_optimized_preflight_all_files_and_idempotence(self):
        script = Path(api.__file__).with_name('novel_rollback.py')
        for optimized in (False, True):
            base = self.root / ('rollback-' + str(optimized)); target = base / 'workspace'; bundle = base / 'bundle'
            manifest = {}
            for i in range(13):
                name = 'tools/file' + str(i) + '.py'; old, new = ('old'+str(i)).encode(), ('new'+str(i)).encode()
                p = target / name; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(new)
                q = bundle / 'rollback_before' / name; q.parent.mkdir(parents=True, exist_ok=True); q.write_bytes(old)
                manifest[name] = {'before': digest(old), 'after': digest(new)}
            self.save(bundle / 'CHANGE_MANIFEST.json', manifest)
            edited = target / 'tools/file12.py'; edited.write_bytes(b'later edit')
            args = [sys.executable] + (['-O'] if optimized else []) + [str(script), '--root', str(target), '--bundle', str(bundle), '--apply']
            before = self.fingerprints(target)
            failed = subprocess.run(args, capture_output=True, text=True)
            self.assertEqual(failed.returncode, 2, failed.stdout + failed.stderr)
            self.assertEqual(self.fingerprints(target), before)
            edited.write_bytes(b'new12')
            restored = subprocess.run(args, capture_output=True, text=True)
            self.assertEqual(restored.returncode, 0, restored.stdout + restored.stderr)
            self.assertEqual(json.loads(restored.stdout)['files'], 13)
            again = subprocess.run(args, capture_output=True, text=True)
            self.assertEqual(json.loads(again.stdout)['files'], 0)
            self.assertTrue(all(file_hash(target / n) == v['before'] for n, v in manifest.items()))


if __name__ == '__main__':
    unittest.main()
