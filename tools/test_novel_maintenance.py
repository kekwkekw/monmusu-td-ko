"""Offline update/restore contracts using benign disposable books only."""
import copy
import hashlib
import json
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch
import zipfile
from datetime import datetime, timezone

import novel_maintenance as maintenance
import novel_storage as storage
import novel_workflow as flow
import test_novel_workflow as fixtures
from core import book_rows


class MaintenanceTests(unittest.TestCase):
    setUp = fixtures.WorkflowTests.setUp
    save = fixtures.WorkflowTests.save
    draft = fixtures.WorkflowTests.draft
    review = fixtures.WorkflowTests.review
    record = fixtures.WorkflowTests.record

    def snapshot_update(self, *, change=False, new_identity=False, replace_scene=False):
        snapshot = self.root / 'extractor/new-snapshot'
        shutil.copytree(self.snapshot, snapshot)
        index_path = snapshot / 'indexes/scenario-variants.jsonl'
        entries = [json.loads(line) for line in index_path.read_text().splitlines()]
        entry = entries[0]
        old_variant = copy.deepcopy(entry['variants'][0])
        variant = entry['variants'][0]
        old_sha, old_object = old_variant['source_id'].split(':')
        folder = snapshot / 'kept/scenario_books' / old_sha[:2] / old_sha / old_object
        book = storage.read_json(folder / 'book.json')
        if change:
            book['importGridList'][0]['rows'][1]['strings'][2] += '追加。'
        if new_identity or replace_scene:
            variant['source_id'] = 'c' * 64 + ':' + old_object
            entry['preferred_source_id'] = variant['source_id']
            folder = snapshot / 'kept/scenario_books/cc' / ('c' * 64) / old_object
        if replace_scene:
            entry['scenario_name'] = 'New_Nml'
            variant['name'] = book['m_Name'] = 'New_Nml.book'
        variant['grid_sha256'] = hashlib.sha256(json.dumps(book['importGridList'], ensure_ascii=True,
            sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        self.save(folder / 'book.json', book)
        (folder / 'rows.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in book_rows(book, variant['source_id'])), encoding='utf-8')
        index_path.write_text(''.join(json.dumps(e) + '\n' for e in entries), encoding='utf-8')
        return snapshot

    def plan(self, **kwargs):
        self.folder = self.root / 'work/novels/source-update'
        result = maintenance.source_plan(self.root, self.snapshot_update(**kwargs), self.folder)
        self.sha = result['plan_sha256']
        return result

    def test_changed_scene_preserves_history_but_needs_pro_again(self):
        self.draft()
        flow.apply_review(self.root, self.batch, self.review())
        original_draft = (self.batch / 'draft.json').read_bytes()
        result = self.plan(change=True, new_identity=True)
        self.assertEqual(result['counts'], {'changed': 1, 'unchanged': 1})
        applied = maintenance.source_apply(self.root, self.folder, self.sha)
        self.assertEqual(flow.verify_all(self.root)['applied_rows'], 0)
        self.assertEqual(original_draft, (self.batch / 'draft.json').read_bytes())
        self.assertEqual(len(applied['continuations']), 1)
        batch = self.root / applied['continuations'][0]
        doc = storage.read_json(batch / 'draft.json')
        self.assertEqual([r['translation_status'] for r in doc['rows']], ['pending', 'drafted', 'drafted'])
        review = self.review(batch, review_id='new-review')
        self.assertEqual(flow.apply_review(self.root, batch, review)['rows'], 2)
        self.assertTrue(any((self.folder / 'before/translations/ko/novels').glob('*.json')))
        self.assertEqual(maintenance.source_apply(self.root, self.folder, self.sha)['status'], 'SOURCE_UPDATE_ALREADY_APPLIED')

    def test_identical_scene_new_provenance_inherits_approval_and_hold(self):
        self.draft(holds=(1,))
        flow.apply_review(self.root, self.batch, self.review())
        self.plan(new_identity=True)
        result = maintenance.source_apply(self.root, self.folder, self.sha)
        current = flow.verify_all(self.root)
        self.assertEqual((current['reviewed_rows'], current['hold_rows']), (2, 1))
        self.assertEqual(result['inherited_review_rows'], 3)
        self.assertTrue(all(r['old_row_id'] != r['new_row_id'] for r in result['row_mappings']))
        self.assertEqual(storage.file_hash(self.root / 'HOLD_POLICY.md'), flow.POLICY_SHA256)

    def test_ordered_draft_reuse_needs_distinct_matching_cells_and_neighbours(self):
        def scene(messages):
            rows = [dict(row_id=f'r{i}', grid_index=0, row_index_0based=i, serialized_row_index=i,
                         physical_line_1based=i+1, message_index_0based=i, grid_message_index_0based=i,
                         kind='dialogue', command='', speaker='A', jp=jp, source_cells=['A', jp])
                    for i, jp in enumerate(messages)]
            return dict(scenario_name='Scene', headers=[{'grid_index': 0}], rows=rows)

        before, after = scene('ABCDE'), scene('AXYCDE')
        match = maintenance.continuation_matches
        result = match(before, after)
        self.assertEqual({rid: (row['row_id'], basis) for rid, (row, basis) in result.items()}, {
            'r0': ('r0', 'same_position'), 'r3': ('r2', 'ordered_shift'),
            'r4': ('r3', 'ordered_shift'), 'r5': ('r4', 'ordered_shift')})
        for changed in [dict(kind='selection', command='Selection'), dict(speaker='B'),
                        dict(source_cells=['A', 'D', 'Next'])]:
            other = copy.deepcopy(after)
            other['rows'][4].update(changed)
            self.assertEqual(set(match(before, other)), {'r0'})
        self.assertEqual(set(match(before, scene('AXYCDD'))), {'r0'})
        self.assertEqual(set(match(before, scene('XXCBA'))), {'r2'})
        self.assertFalse(match(before, dict(after, scenario_name='Other')))
        self.assertEqual(set(match(before, dict(after, headers=[]))), {'r0'})

    def test_added_removed_sources_archive_the_old_approval(self):
        self.draft()
        flow.apply_review(self.root, self.batch, self.review())
        result = self.plan(replace_scene=True)
        self.assertEqual(result['counts'], {'added': 1, 'unchanged': 1, 'removed': 1})
        maintenance.source_apply(self.root, self.folder, self.sha)
        self.assertEqual(flow.verify_all(self.root)['applied_rows'], 0)
        self.assertEqual(flow.catalog(self.root)['scenario_count'], 2)
        self.assertIn(self.names[0], storage.read_json(self.root / 'translation/state/source-history.json')['scenario_names'])
        self.assertTrue(flow.queue(self.root)['batches'][0]['stale_source'])

    def test_source_plan_rejects_new_draft_edits_and_staged_tampering(self):
        self.plan(change=True)
        self.draft()
        with self.assertRaisesRegex(ValueError, 'Work changed'):
            maintenance.source_apply(self.root, self.folder, self.sha)

    def test_staged_tampering_rejected_before_publication(self):
        self.plan(change=True)
        path = next((self.folder / 'input/scenarios').glob('*.json'))
        path.write_bytes(path.read_bytes() + b' ')
        with self.assertRaisesRegex(ValueError, 'Staged source changed'):
            maintenance.source_apply(self.root, self.folder, self.sha)

    def test_migration_transaction_recovers_after_hard_interruption(self):
        self.draft()
        flow.apply_review(self.root, self.batch, self.review())
        self.plan(change=True, new_identity=True)
        original = storage.atomic_write
        writes = []
        def crash(path, raw):
            writes.append(path)
            if len(writes) == 4:
                raise OSError('synthetic interruption')
            return original(path, raw)
        with patch.object(storage, 'atomic_write', side_effect=crash):
            with self.assertRaises(OSError):
                maintenance.source_apply(self.root, self.folder, self.sha)
        with storage.workspace_lock(self.root):
            result = maintenance.source_apply(self.root, self.folder, self.sha)
        self.assertEqual(result['status'], 'SOURCE_UPDATE_ALREADY_APPLIED')
        self.assertEqual(flow.verify_all(self.root)['applied_rows'], 0)

    def test_changed_evidence_becomes_reference_until_new_pro_decision(self):
        self.draft()
        flow.apply_review(self.root, self.batch, self.review())
        record = self.record()
        (self.root / 'translation/knowledge.jsonl').write_bytes(flow.knowledge.dump_knowledge([record]))
        before = (self.root / 'translation/knowledge.jsonl').read_bytes()
        self.plan(change=True)
        result = maintenance.source_apply(self.root, self.folder, self.sha)
        self.assertEqual(before, (self.root / 'translation/knowledge.jsonl').read_bytes())
        batch = self.root / result['continuations'][0]
        context = storage.read_json(batch / 'context.json')
        self.assertEqual(context['knowledge']['effective_authority'][record['id']], 'reference')
        self.assertNotIn(record['id'], context['knowledge']['required_term_ids'])
        path = self.review(batch, review_id='new-review')
        doc = storage.read_json(path)
        changed = copy.deepcopy(record)
        changed['origin']['review_id'] = 'new-review'
        doc['changes'] = [{'kind': 'knowledge', 'id': record['id'], 'old_sha256': flow.knowledge.record_sha256(record),
                           'approved': True, 'value': changed}]
        self.save(path, doc)
        flow.apply_review(self.root, batch, path)
        item = next(s for s in flow.catalog(self.root)['scenarios'] if s['scenario_name'] == self.names[0])
        new_context = flow.context_for(self.root, [flow.get_document(self.root, item)], 40000)
        self.assertEqual(new_context['knowledge']['required_term_ids'], [record['id']])

    def test_backup_restore_preserves_review_state_and_draft(self):
        self.draft()
        flow.apply_review(self.root, self.batch, self.review())
        archive = self.root / 'work/backups/fixture.zip'
        original = storage.file_hash(self.batch / 'draft.json')
        maintenance.backup(self.root, archive)
        destination = self.root / 'restored'
        maintenance.restore(archive, destination)
        self.assertEqual(flow.verify_all(destination)['reviewed_rows'], 3)
        self.assertEqual(storage.file_hash(destination / self.batch.relative_to(self.root) / 'draft.json'), original)
        with self.assertRaisesRegex(ValueError, 'empty directory'):
            maintenance.restore(archive, destination)

    def test_backup_rejects_traversal_before_any_restore_write(self):
        archive = self.root / 'bad.zip'
        files = {'HOLD_POLICY.md': flow.policy(self.root), '../escaped.txt': b'bad'}
        with zipfile.ZipFile(archive, 'w') as z:
            for name, data in files.items():
                z.writestr(name, data)
            z.writestr('BACKUP.json', storage.encode({'schema': 'monmusu-novel-backup-v1', 'policy_sha256': flow.POLICY_SHA256,
                'files': {name: storage.digest(data) for name, data in files.items()}}))
        destination = self.root / 'restore'
        with self.assertRaisesRegex(ValueError, 'Unsafe ZIP'):
            maintenance.restore(archive, destination)
        self.assertFalse(destination.exists())

    def test_unimported_paid_results_become_unreviewed_update_candidates(self):
        import novel_api as api
        from test_novel_api import FakeTransport
        run = self.root / 'work/novels/api'
        planned = api.plan(self.root, run, batch=self.batch, budget='5')
        with patch.object(api, 'datetime') as clock:
            clock.now.return_value = datetime(2026, 11, 4, tzinfo=timezone.utc)
            api.execute(self.root, run, planned['plan_sha256'], transport=FakeTransport())
        old_state = (run / 'state.json').read_bytes()
        self.plan(change=True)
        receipt = maintenance.source_apply(self.root, self.folder, self.sha)
        batch = self.root / receipt['continuations'][0]
        rows = storage.read_json(batch / 'draft.json')['rows']
        self.assertEqual([r['translation_status'] for r in rows], ['pending', 'drafted', 'drafted'])
        self.assertEqual((run / 'state.json').read_bytes(), old_state)
        self.assertEqual(flow.verify_all(self.root)['reviewed_rows'], 0)

    def test_unapplied_pro_correction_and_changes_are_handed_off_as_evidence(self):
        import novel_api as api
        self.draft()
        path = self.review()
        review = storage.read_json(path)
        correction = '<ruby=はな>꽃</ruby><interval=0.4>\r\n새로 고친 문장입니다.'
        review['rows'][1]['ko'] = correction
        review['rows'][1]['review_note'] = '원문 대조 후 표현 수정'
        review['changes'] = [{'kind': 'name', 'jp': '案内人', 'old_ko': None, 'ko': '안내인', 'approved': True}]
        self.save(path, review)
        before = path.read_bytes()
        self.plan(change=True)
        receipt = maintenance.source_apply(self.root, self.folder, self.sha)
        batch = self.root / receipt['continuations'][0]
        draft = storage.read_json(batch / 'draft.json')
        self.assertEqual(draft['rows'][1]['ko'], correction)
        self.assertEqual(draft['changes'], [])
        self.assertEqual(storage.read_json(self.root / 'translations/ko/names.json'), {})
        self.assertEqual(before, path.read_bytes())
        flow.prepare_review(self.root, batch, '001')
        self.assertFalse(storage.read_json(batch / 'reviews/001/review.json')['pro_review_complete'])
        out = batch / 'pro.zip'
        api.handoff(self.root, batch, '001', out)
        with zipfile.ZipFile(out) as z:
            evidence = json.loads(z.read('source-update-candidates.json'))
        previous = next(e for e in evidence['proposal_evidence'] if e['basis'] == 'previous_pro_file')
        self.assertEqual(previous['changes'], review['changes'])
        self.assertEqual(previous['review_id'], review['review_id'])
        self.assertEqual(flow.verify_all(self.root)['reviewed_rows'], 0)

    def test_pending_draft_and_api_knowledge_proposals_survive_source_update(self):
        import novel_api as api
        from test_novel_api import FakeTransport
        path = self.batch / 'draft.json'
        draft = storage.read_json(path)
        name_change = {'kind': 'name', 'jp': '案内人', 'old_ko': None, 'ko': '안내인', 'approved': False}
        draft['changes'] = [name_change]
        self.save(path, draft)
        record = self.record('pending-pro-review')
        change = {'kind': 'knowledge', 'id': record['id'], 'old_sha256': None, 'approved': False, 'value': record}
        def mutate(value, response):
            value['changes_json'] = json.dumps([change])
        run = self.root / 'work/novels/api'
        planned = api.plan(self.root, run, batch=self.batch, budget='5')
        with patch.object(api, 'datetime') as clock:
            clock.now.return_value = datetime(2026, 11, 4, tzinfo=timezone.utc)
            api.execute(self.root, run, planned['plan_sha256'], transport=FakeTransport(mutate=mutate))
        self.plan(change=True)
        receipt = maintenance.source_apply(self.root, self.folder, self.sha)
        evidence = storage.read_json(self.root / receipt['continuations'][0] / 'source-update-candidates.json')
        by_basis = {e['basis']: e for e in evidence['proposal_evidence']}
        self.assertEqual(by_basis['previous_draft']['changes'], [name_change])
        self.assertEqual(by_basis['saved_api']['changes'], [change])
        self.assertEqual(flow.knowledge.load_current(self.root), [])
        self.assertEqual(storage.read_json(self.root / 'translations/ko/names.json'), {})

    def test_revision_preserves_frozen_review_as_evidence_only(self):
        self.draft()
        review = storage.read_json(self.review())
        batch = storage.read_json(self.batch / 'batch.json')
        hashes = {item['document_sha256'] for item in batch['sources']}
        revision = self.root / 'translation/state/policy-revisions/test'
        previous = flow.POLICY_SHA256
        current = storage.digest(b'new test policy')
        with patch.object(flow, 'POLICY_SHA256', current):
            with self.assertRaisesRegex(ValueError, 'Prior PRO binding changed'):
                maintenance.evidence_index(self.root, hashes)
            self.save(revision / 'approval.json', {'schema': 'monmusu-policy-revision-v1',
                      'old_policy_sha256': previous, 'policy_sha256': current})
            shutil.copyfile(self.batch / 'HOLD_POLICY.md', revision / 'policy-before.md')
            drafts, _, _ = maintenance.evidence_index(self.root, hashes)
            entries = drafts[review['rows'][0]['row_id']]
            candidate = next(row for _, row in entries if row['basis'] == 'previous_pro_file')
            self.assertEqual(candidate['policy_sha256'], previous)
            self.assertEqual(candidate['review_id'], review['review_id'])
            (self.batch / 'HOLD_POLICY.md').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'Prior PRO binding changed'):
                maintenance.evidence_index(self.root, hashes)

    def test_tampered_pro_source_is_not_migrated(self):
        self.draft()
        path = self.review()
        review = storage.read_json(path)
        review['rows'][0]['jp'] = '改変。'
        self.save(path, review)
        old_manifest = storage.file_hash(self.root / 'translation/novel/manifest.json')
        self.plan(change=True)
        with self.assertRaisesRegex(ValueError, 'Prior PRO source fields changed'):
            maintenance.source_apply(self.root, self.folder, self.sha)
        self.assertEqual(old_manifest, storage.file_hash(self.root / 'translation/novel/manifest.json'))


if __name__ == '__main__':
    unittest.main()
