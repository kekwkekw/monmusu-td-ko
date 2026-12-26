"""Benign synthetic two-pass transport tests; not evidence of semantic review."""
import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

import novel_workflow as flow
import novel_storage as storage
import pro_batch as bridge
import pro_packet as packet
import test_novel_workflow as fixtures


class ProBatchTests(unittest.TestCase):
    save = fixtures.WorkflowTests.save
    draft = fixtures.WorkflowTests.draft
    review = fixtures.WorkflowTests.review

    def setUp(self):
        fixtures.WorkflowTests.setUp(self)
        # Only the test's newly created native batch is removed, inside its isolated root.
        assert self.batch.resolve().is_relative_to(self.root.resolve())
        shutil.rmtree(self.batch)
        (self.root / 'OFFLINE_FIXTURE_ONLY').write_text('Benign synthetic transport test', encoding='utf-8')
        self.plan_folder = self.root / 'work/novels/test-plan'
        self.plan_path = self.plan_folder / 'plan.json'
        self.plan = bridge.make_plan(self.root, self.plan_folder, target=3)
        self.export = bridge.export_batch(self.root, self.plan_path)
        self.batch = self.root / self.export['batch']
        self.packet = self.batch / 'pro-export/packet'
        self.manifest = storage.read_json(self.packet / 'INPUT_MANIFEST.json')

    def returned(self, holds=(), changes=None):
        stage = storage.read_json(self.packet / 'draft.json')
        for i, row in enumerate(stage['rows']):
            row.update(translation_status='drafted', hold=i in holds, reason='합성 HOLD 검증' if i in holds else '',
                       ko='' if i in holds else ('전진' if row['kind'] == 'selection' else '<ruby=はな>초안 꽃</ruby><interval=0.4>\r\n꽃입니다.'))
        raw = storage.encode(stage)
        delta, evidence = packet.templates(self.manifest, storage.file_hash(self.packet / 'INPUT_MANIFEST.json'),
                                           stage, storage.digest(raw), storage.read_json(self.packet / 'WORK_UNITS.json'))
        delta.update(review_id='synthetic-pro-1', pro_review_complete=True, knowledge_review='합성 fixture 지식 검사',
                     notes='Synthetic supplied decisions, not real semantic review', changes=changes or [])
        for row in delta['rows']:
            row.update(review_status='approved', ko=row['ko'].replace('초안 꽃', '최종 꽃'))
        for unit in evidence['units']:
            ids = next(u['row_ids'] for u in storage.read_json(self.packet / 'WORK_UNITS.json') if u['unit_id'] == unit['unit_id'])
            unit.update(stage_a_row_ids=ids, stage_b_row_ids=ids)
        return {'stageA/draft.json': raw, 'stageB/review_delta.json': storage.encode(delta),
                'EVIDENCE.json': storage.encode(evidence), 'REPORT_KO.txt': '합성 시험: 실제 의미검수 아님'.encode('utf-8')}

    def write_return(self, files):
        path = self.root / 'RETURN.zip'
        path.write_bytes(bridge.zipped(files))
        return path

    def change(self, files, name, callback):
        value = packet.decode(files[name])
        callback(value)
        files[name] = storage.encode(value)
        if name == 'stageA/draft.json':
            for linked in ('stageB/review_delta.json', 'EVIDENCE.json'):
                self.change(files, linked, lambda v: v.update(stage_a_file_sha256=storage.digest(files[name])))

    def imported(self, files):
        return bridge.import_return(self.root, self.batch, self.write_return(files))

    def apply(self):
        return flow.apply_review(self.root, self.batch, self.batch / 'reviews/pro001/review.json')

    def knowledge_change(self, scope='global'):
        record = {'id': 'term:flower', 'kind': 'term', 'status': 'approved', 'content_available': True,
                  'scope': scope, 'source_ids': [self.names[0]], 'value': {'source_text': '花', 'ko': '꽃'},
                  'origin': {'review_id': 'synthetic-pro-1', 'evidence': self.names[0] + ' / ' + self.manifest['row_ids'][0]}}
        return {'kind': 'knowledge', 'id': record['id'], 'old_sha256': None, 'value': record, 'approved': True}

    def test_two_pass_hold_idempotency_and_latest_knowledge(self):
        files = self.returned(holds=(1,), changes=[self.knowledge_change(),
                              {'kind': 'name', 'jp': '案内人', 'old_ko': None, 'ko': '안내인', 'approved': True}])
        result = self.imported(files)
        self.assertEqual((result['status'], result['rows'], result['hold_rows']), ('READY_TO_APPLY', 3, 1))
        self.assertEqual((self.batch / 'draft.json').read_bytes(), files['stageA/draft.json'])
        self.assertIn('초안 꽃', storage.read_json(self.batch / 'draft.json')['rows'][0]['ko'])
        self.assertEqual(flow.queue(self.root)['reviewed_rows'], 0)
        self.apply()
        state = flow.load_state(self.root, flow.catalog(self.root)['scenarios'][0])['rows']
        self.assertIn('최종 꽃', state[self.manifest['row_ids'][0]]['ko'])
        self.assertIsNone(state[self.manifest['row_ids'][1]]['ko'])
        self.assertEqual(self.imported(files)['status'], 'ALREADY_APPLIED')
        self.assertEqual(self.apply()['status'], 'ALREADY_APPLIED')
        self.assertEqual(len(flow.knowledge.load_current(self.root)), 1)
        self.assertEqual(len(list((self.root / 'translation/state/receipts').glob('*.json'))), 1)
        second = bridge.export_batch(self.root, self.plan_path)
        context = storage.read_json(self.root / second['batch'] / 'context.json')
        self.assertEqual(context['names']['案内人'], '안내인')
        self.assertIn('term:flower', context['knowledge']['required_term_ids'])
        self.assertEqual(flow.verify_all(self.root)['hold_rows'], 1)

    def test_source_identity_order_headers_and_unknown_fields_blocked(self):
        mutations = [lambda v: v['rows'][0].update(jp='changed'),
                     lambda v: v['rows'][0].update(row_id='foreign'),
                     lambda v: v['rows'].reverse(),
                     lambda v: v['rows'][0].update(translated_by='Pro'),
                     lambda v: v.update(batch_sha256='bad'),
                     lambda v: v.update(changes=[{'approved': True}])]
        before = (self.batch / 'draft.json').read_bytes()
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                files = self.returned()
                self.change(files, 'stageA/draft.json', mutate)
                with self.assertRaises(ValueError):
                    self.imported(files)
                self.assertEqual((self.batch / 'draft.json').read_bytes(), before)

    def test_review_missing_duplicate_foreign_order_and_unknown_fields_blocked(self):
        for mutate in [lambda v: v['rows'].pop(), lambda v: v['rows'].append(v['rows'][0]),
                       lambda v: v['rows'][0].update(row_id='foreign'), lambda v: v['rows'].reverse(),
                       lambda v: v['rows'][0].update(translation_status='translated'),
                       lambda v: v.update(stage_a_file_sha256='bad')]:
            files = self.returned()
            self.change(files, 'stageB/review_delta.json', mutate)
            with self.assertRaises(ValueError):
                self.imported(files)
        self.assertFalse((self.batch / 'reviews').exists())

    def test_partial_and_bad_stage_a_controls_never_install(self):
        before = (self.batch / 'draft.json').read_bytes()
        for status in ('pending', 'changes_requested'):
            files = self.returned()
            self.change(files, 'stageB/review_delta.json', lambda v: v['rows'][1].update(review_status=status))
            result = self.imported(files)
            self.assertEqual((result['status'], result['review_counts'][status]), ('PARTIAL', 1))
            self.assertEqual((self.batch / 'draft.json').read_bytes(), before)
        files = self.returned()
        self.change(files, 'stageA/draft.json', lambda v: v['rows'][0].update(ko='missing tags'))
        result = self.imported(files)
        self.assertEqual((result['status'], result['counts']['technical_errors']), ('PARTIAL', 1))
        self.assertFalse((self.batch / 'reviews').exists())
        self.assertEqual(flow.queue(self.root)['hold_rows'], 0)

    def test_pending_stage_a_and_false_completion_count_as_partial(self):
        files = self.returned()
        self.change(files, 'stageA/draft.json', lambda v: v['rows'][0].update(translation_status='pending', hold=None, ko=''))
        self.change(files, 'stageB/review_delta.json', lambda v: v['rows'][0].update(review_status='pending'))
        self.change(files, 'EVIDENCE.json', lambda v: v['units'][0].update(stage_a_row_ids=v['row_ids'][1:], stage_b_row_ids=v['row_ids'][1:]))
        result = self.imported(files)
        self.assertEqual((result['status'], result['counts']['pending']), ('PARTIAL', 1))
        files = self.returned()
        self.change(files, 'stageB/review_delta.json', lambda v: v.update(pro_review_complete=False))
        self.assertEqual(self.imported(files)['status'], 'PARTIAL')

    def test_stage_a_only_checkpoint_is_saved_and_not_installed(self):
        files = {'stageA/draft.json': (self.packet / 'draft.json').read_bytes()}
        result = self.imported(files)
        self.assertEqual((result['status'], result['counts']['pending']), ('PARTIAL', 3))
        self.assertIn('stageB/review_delta.json', result['missing_files'])
        self.assertTrue((self.root / result['saved'] / 'RETURN.zip').exists())
        self.assertFalse((self.batch / 'pro-import.json').exists())

    def test_unexported_local_draft_edit_is_preserved(self):
        draft = storage.read_json(self.batch / 'draft.json')
        draft['rows'][0]['notes'] = 'local work after export'
        self.save(self.batch / 'draft.json', draft)
        with self.assertRaisesRegex(ValueError, 'Local draft edited'):
            self.imported(self.returned())
        self.assertEqual(storage.read_json(self.batch / 'draft.json'), draft)

    def test_oversized_scene_and_no_duplicate_knowledge_scope(self):
        result = bridge.make_plan(self.root, self.root / 'work/novels/oversized-plan', target=2, prefix='big-b')
        plan = storage.read_json(self.root / result['plan'])
        self.assertEqual((len(plan['batches']), plan['batches'][0]['target_rows']), (1, 3))
        files = self.returned(changes=[self.knowledge_change({'source_ids': ['not-a-scenario']})])
        with self.assertRaisesRegex(ValueError, 'scope names not found'):
            self.imported(files)

    def test_final_controls_and_evidence_binding_blocked(self):
        for name, mutate in [('stageB/review_delta.json', lambda v: v['rows'][0].update(ko='missing tags')),
                             ('EVIDENCE.json', lambda v: v.update(independent_review=True)),
                             ('EVIDENCE.json', lambda v: v.update(input_manifest_sha256='bad')),
                             ('EVIDENCE.json', lambda v: v['units'][0].update(stage_b_row_ids=[]))]:
            files = self.returned()
            self.change(files, name, mutate)
            with self.assertRaises(ValueError):
                self.imported(files)

    def test_resume_after_stage_a_install_and_review_creation(self):
        files = self.returned()
        path = self.write_return(files)
        with patch.object(flow, 'prepare_review', side_effect=RuntimeError('simulated crash')):
            with self.assertRaises(RuntimeError):
                bridge.import_return(self.root, self.batch, path)
        self.assertEqual((self.batch / 'draft.json').read_bytes(), files['stageA/draft.json'])
        original = flow.prepare_review
        def crash_after_round(*args):
            original(*args)
            raise RuntimeError('crash after native round')
        with patch.object(flow, 'prepare_review', side_effect=crash_after_round):
            with self.assertRaises(RuntimeError):
                bridge.import_return(self.root, self.batch, path)
        self.assertEqual(bridge.import_return(self.root, self.batch, path)['status'], 'READY_TO_APPLY')

    def test_conflicting_draft_return_round_and_applied_review_id(self):
        files = self.returned()
        self.imported(files)
        altered = copy.deepcopy(files)
        self.change(altered, 'stageB/review_delta.json', lambda v: v.update(notes='another return'))
        with self.assertRaisesRegex(ValueError, 'Another return'):
            self.imported(altered)
        review_path = self.batch / 'reviews/pro001/review.json'
        doc = storage.read_json(review_path)
        doc['notes'] = 'external edit'
        self.save(review_path, doc)
        with self.assertRaisesRegex(ValueError, 'native review was edited'):
            self.imported(files)

    def test_used_names_and_new_term_stale_rejected_by_native_check(self):
        files = self.returned()
        self.save(self.root / 'translations/ko/names.json', {'案内人': 'changed'})
        with self.assertRaisesRegex(ValueError, 'Used Names'):
            self.imported(files)
        self.save(self.root / 'translations/ko/names.json', {})
        record = self.knowledge_change()['value']
        (self.root / 'translation/knowledge.jsonl').write_bytes(flow.knowledge.dump_knowledge([record]))
        with self.assertRaisesRegex(ValueError, 'New applicable terms'):
            self.imported(files)
        self.assertEqual(flow.queue(self.root)['reviewed_rows'], 0)

    def test_applied_target_stale_never_overwritten(self):
        other = self.root / 'work/novels/external'
        flow.prepare(self.root, other, [self.names[0]])
        self.draft(other)
        flow.apply_review(self.root, other, self.review(other, review_id='external-reviewed'))
        item = flow.catalog(self.root)['scenarios'][0]
        before = (self.root / flow.state_path(item)).read_bytes()
        with self.assertRaisesRegex(ValueError, 'Native review cannot'):
            self.imported(self.returned())
        self.assertEqual((self.root / flow.state_path(item)).read_bytes(), before)

    def test_scoped_knowledge_is_reference_in_next_scene(self):
        self.imported(self.returned(changes=[self.knowledge_change({'source_ids': [self.names[0]]})]))
        self.apply()
        second = bridge.export_batch(self.root, self.plan_path)
        context = storage.read_json(self.root / second['batch'] / 'context.json')
        self.assertNotIn('term:flower', context['knowledge']['required_term_ids'])
        serialized = json.dumps(context['knowledge'], ensure_ascii=False)
        self.assertIn('reference', serialized)
        self.assertEqual(flow.knowledge.load_current(self.root)[0]['source_ids'], [self.names[0]])

    def test_partition_existing_assignments_sequential_exports_and_native_depth(self):
        plan = storage.read_json(self.plan_path)
        ids = [rid for b in plan['batches'] for rid in b['row_ids']]
        self.assertEqual((len(ids), len(set(ids)), plan['counts']['source']), (6, 6, 6))
        self.assertEqual(plan['batches'][0]['scenes'][0]['source']['scenario_name'], self.names[0])
        with self.assertRaisesRegex(ValueError, 'preceding batch'):
            bridge.export_batch(self.root, self.plan_path, 'pro-b002')
        self.assertFalse((self.root / 'work/novels/pro-b002').exists())
        again = bridge.export_batch(self.root, self.plan_path)
        self.assertEqual(again['status'], 'EXPORT_PRESERVED')
        new = bridge.make_plan(self.root, self.root / 'work/novels/new-plan', target=3, prefix='new-b')
        self.assertEqual((new['existing_pending'], new['new_pending']), (3, 3))
        self.assertIn(str(self.batch), [b['batch'] for b in flow.queue(self.root)['batches']])
        units = bridge.work_units(storage.read_json(self.batch / 'draft.json'), preferred=2)
        self.assertEqual([rid for u in units for rid in u['row_ids']], self.manifest['row_ids'])

    def test_zip_paths_and_duplicate_json_keys_rejected(self):
        files = self.returned()
        files['../outside'] = b'bad'
        with self.assertRaisesRegex(ValueError, 'Unsafe ZIP'):
            self.imported(files)
        files = self.returned()
        files['EVIDENCE.json'] = b'{"schema":1,"schema":2}'
        with self.assertRaisesRegex(ValueError, 'Duplicate JSON'):
            self.imported(files)

    def test_portable_freeze_uses_bundled_validator_without_approvals(self):
        path = self.packet / 'RETURN/stageA/draft.json'
        path.parent.mkdir(parents=True)
        path.write_bytes(self.returned()['stageA/draft.json'])
        command = [sys.executable, '-X', 'utf8', 'tools/pro_packet.py', 'freeze', '--packet', '.',
                   '--draft', 'RETURN/stageA/draft.json']
        result = subprocess.run(command, cwd=self.packet, capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        delta = storage.read_json(self.packet / 'RETURN/stageB/review_delta.json')
        self.assertIs(delta['pro_review_complete'], False)
        self.assertEqual({r['review_status'] for r in delta['rows']}, {'pending'})
        self.assertEqual(delta['stage_a_file_sha256'], storage.file_hash(path))
        again = subprocess.run(command, cwd=self.packet, capture_output=True)
        self.assertEqual(again.returncode, 2)


if __name__ == '__main__':
    unittest.main()
