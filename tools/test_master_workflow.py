import gzip
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from novel_storage import encode, digest
from novel_workflow import POLICY_SHA256
import master_selection as selection
import master_workflow as master
import master_increment
import ui_packet
import ui_workflow as native

ROOT = Path(__file__).resolve().parents[1]


class MasterWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='.test-ui-master-', dir=ROOT)
        self.root = Path(self.temp.name)
        self.put('HOLD_POLICY.md', (ROOT / 'HOLD_POLICY.md').read_bytes())
        data = {'sample': {'table[].id': {'内部ID': ''}, 'table[].name': {'名前': '', '次の名前': ''},
                           'table[].text': {'<b>残り2</b>\r\n{0}': '', '次の説明': ''}}}
        self.put('translation/ui/source/master.json', data)
        self.put('translation/ui/source/master-sources.json', {'tables': [
            {'table': 'sample', 'class': 'Game.Sample', 'preferred_source_id': 'fixture:record'}]})
        bindings = [{'table': 'sample', 'field': field, 'jp': jp, 'source_id': 'fixture:record', 'pointer': pointer}
                    for field, jp, pointer in [('table[].id', '内部ID', '/table/0/id'),
                        ('table[].name', '名前', '/table/0/name'), ('table[].text', '<b>残り2</b>\r\n{0}', '/table/0/text'),
                        ('table[].name', '次の名前', '/table/1/name'), ('table[].text', '次の説明', '/table/1/text')]]
        self.put('translation/ui/source/master-bindings.jsonl', ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in bindings).encode('utf-8'))
        tree = {'table': [{'id': '内部ID', 'name': '名前', 'text': '<b>残り2</b>\r\n{0}'},
                          {'id': 2, 'name': '次の名前', 'text': '次の説明'}]}
        self.put('extractor/output/kept/masterdata/fi/fixture/record/tree.json.gz', gzip.compress(encode(tree)))
        self.put('translation/ui/source/ui.json', {'確認': ''})
        self.put('translations/ko/names.json', {})
        self.put('translation/knowledge.jsonl', b'')
        old = {'schema': 'monmusu-ui-review-v1', 'policy_sha256': POLICY_SHA256, 'review_id': 'old',
               'reviewer': 'synthetic', 'rows': [
                   {'lane': 'ui', 'jp': '確認', 'ko': '확인', 'disposition': 'translate', 'approved': True, 'evidence': 'synthetic'},
                   {'lane': 'master', 'table': 'sample', 'field': 'table[].name', 'jp': '名前', 'ko': '이전 이름',
                    'disposition': 'translate', 'approved': True, 'evidence': 'synthetic'}]}
        native.apply(self.root, self.put('old.json', old))
        self.ui_bytes = (self.root / 'translations/ko/ui.json').read_bytes()
        self.ui_state = (self.root / 'translation/state/ui.json').read_bytes()
        self.initial_master = (self.root / 'translations/ko/master.json').read_bytes()
        self.planned = master.plan(self.root, 2)

    def tearDown(self):
        self.temp.cleanup()

    def put(self, relative, value):
        p = self.root / relative
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(value if isinstance(value, bytes) else encode(value))
        return p

    def packet(self):
        result = master.export(self.root)
        folder = self.root / ('packet-' + result['batch'])
        with ZipFile(result['zip']) as archive:
            archive.extractall(folder)  # Only this test's own generated packet.
        return result, folder

    def complete(self, folder):
        draft = json.loads((folder / 'stageA/draft.json').read_bytes())
        ko = {'名前': '이름', '<b>残り2</b>\r\n{0}': '<b>남음2</b>\r\n{0}',
              '次の名前': '다음 이름', '次の説明': '다음 설명'}
        for row in draft['rows']:
            row.update(disposition='translate', ko=ko[row['jp']])
        (folder / 'stageA/draft.json').write_bytes(encode(draft))
        self.assertEqual(ui_packet.freeze(folder)['status'], 'FROZEN')
        review = json.loads((folder / 'stageB/review.json').read_bytes())
        review['reviewer'] = 'synthetic-test'
        review['pro_review_complete'] = True
        for row in review['rows']:
            row.update(approved=True, evidence='synthetic fixture review')
        (folder / 'stageB/review.json').write_bytes(encode(review))
        evidence = json.loads((folder / 'EVIDENCE.json').read_bytes())
        evidence.update(stage_a_author='synthetic-test', stage_b_reviewer='synthetic-test')
        (folder / 'EVIDENCE.json').write_bytes(encode(evidence))
        (folder / 'REPORT_KO.txt').write_text('Synthetic fixture, not real translation.', encoding='utf-8')
        return review

    def returned(self, folder):
        return self.put('RETURN.zip', master.zip_bytes({n: (folder / n).read_bytes() for n in ui_packet.RETURN_FILES}))

    def test_two_batches_preserve_ui_and_carry_approved_master(self):
        self.assertEqual((self.planned['target_rows'], self.planned['source_only_rows'], self.planned['batch_count']), (4, 1, 2))
        first, folder = self.packet()
        self.assertEqual(master.export(self.root)['status'], 'EXPORTED_EXISTING')
        context = json.loads((folder / 'MASTER_CONTEXT.json').read_bytes())
        self.assertTrue(any(p.get('name') == '名前' for c in context for loc in c['contexts'] for p in loc['parents']))
        self.complete(folder)
        path = self.returned(folder)
        self.assertEqual(master.apply(self.root, path, True)['status'], 'READY_TO_APPLY')
        self.assertEqual((self.root / 'translations/ko/master.json').read_bytes(), self.initial_master)
        self.assertEqual(master.apply(self.root, path)['status'], 'APPLIED_LOCAL')
        self.assertEqual(master.apply(self.root, path)['status'], 'ALREADY_APPLIED')
        second, folder2 = self.packet()
        self.assertEqual(second['batch'], 'MASTER002')
        approved = json.loads((folder2 / 'reference/approved_master.json').read_bytes())
        self.assertEqual(len(approved), 2)
        self.complete(folder2)
        master.apply(self.root, self.returned(folder2))
        self.assertEqual(master.status(self.root)['pending'], 0)
        self.assertEqual(master.export(self.root)['status'], 'MASTER_COMPLETE')
        self.assertEqual((self.root / 'translations/ko/ui.json').read_bytes(), self.ui_bytes)
        self.assertEqual((self.root / 'translation/state/ui.json').read_bytes(), self.ui_state)
        self.assertEqual(native.verify(self.root)['translate'], 5)

    def test_partial_missing_and_structural_failure_do_not_apply(self):
        _, folder = self.packet()
        review = self.complete(folder)
        review['pro_review_complete'] = False
        (folder / 'stageB/review.json').write_bytes(encode(review))
        self.assertEqual(master.apply(self.root, self.returned(folder))['status'], 'PARTIAL')
        review['rows'] = []
        (folder / 'stageB/review.json').write_bytes(encode(review))
        self.assertEqual(master.apply(self.root, self.returned(folder))['status'], 'ERROR')
        self.assertEqual((self.root / 'translations/ko/master.json').read_bytes(), self.initial_master)
        self.assertEqual(master.export(self.root)['batch'], 'MASTER001')

    def test_portable_checker_and_master_identity(self):
        _, folder = self.packet()
        review = self.complete(folder)
        run = subprocess.run([sys.executable, '-X', 'utf8', 'master_packet.py', 'check'], cwd=folder,
                             encoding='utf-8', capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr + run.stdout)
        self.assertEqual(json.loads(run.stdout)['status'], 'READY_TO_APPLY')
        # Returning an extra table field cannot retarget the protected source ID.
        for row in review['rows']:
            row['table'] = 'invented'
        (folder / 'stageB/review.json').write_bytes(encode(review))
        master.apply(self.root, self.returned(folder))
        self.assertNotIn('invented', json.loads((self.root / 'translations/ko/master.json').read_bytes()))
        self.assertNotEqual(selection.row_id('a', 'name', '同じ'), selection.row_id('b', 'name', '同じ'))

    def test_lookup_payload_and_halfwidth_kana_classification(self):
        self.assertEqual(selection.classify('message_data', 'table[].text', 'yyyy/MM/dd')[0], 'source_only')
        self.assertEqual(selection.classify('ability_data', 'table[].talentList[].activeData[].option[]', '解除')[0], 'source_only')
        self.assertEqual(selection.classify('help_window_data', 'table[].body', '{"local_image":"HelpWindow/画像.png"}')[0], 'source_only')
        self.assertEqual(selection.classify('header_message_data', 'table[].title', 'ﾐｯｼｮﾝﾊﾟｽ')[0], 'translate')
        self.assertEqual(selection.classify('property_sheet', 'm_propertyString[].m_value', 'battle_result_ｔ2')[0], 'source_only')

    def test_increment_keeps_history_and_exports_only_unseen_display_keys(self):
        for _ in range(2):
            _, folder = self.packet()
            self.complete(folder)
            master.apply(self.root, self.returned(folder))
        snapshot = (self.root / master.PLAN_PATH).read_bytes()
        old = [({'m_Name': 'sample', 'table': [{'name': '名前'}, {'name': '次の名前'}]},
                'Game.Sample', 'old:sample')]
        now = [({'m_Name': 'sample', 'table': [{'name': '次の名前'}]}, 'Game.Sample', 'new:sample'),
               ({'m_Name': 'bonus', 'table': [{'id': 17, 'name': '名前', 'kana': 'なまえ'},
                                              {'id': 18, 'name': '名前'}]}, 'Game.Bonus', 'new:bonus')]
        stage = self.root / 'isolated'
        with patch.object(master_increment, 'records', side_effect=[old, now]):
            report = master_increment.prepare(self.root, stage, Path('a/ablist.json'), Path('b/ablist.json'), [])
        self.assertEqual(report['status'], 'MASTER_STAGED')
        self.assertEqual((report['added'], report['dropped'], report['target_rows'],
                          report['source_only_rows'], report['target_locations']), (2, 1, 1, 1, 2))
        self.assertEqual((self.root / master.PLAN_PATH).read_bytes(), snapshot)
        with ZipFile(master.export(stage)['zip']) as packet:
            only, = json.loads(packet.read('MASTER_SOURCE.json'))
            self.assertEqual((only['table'], only['field'], only['jp']), ('bonus', 'table[].name', '名前'))
            ctx, = json.loads(packet.read('MASTER_CONTEXT.json'))
            self.assertEqual([r['parents'][0]['id'] for r in ctx['contexts']], [17, 18])
            folder = stage / 'packet'
            packet.extractall(folder)
        self.complete(folder)
        result = master.apply(stage, self.returned(folder))
        self.assertEqual(result['status'], 'APPLIED_LOCAL')
        self.assertEqual(result['batch'], 'MASTER003')
        self.assertEqual(native.verify(stage)['translate'], 6)
        self.assertEqual((stage / 'translations/ko/ui.json').read_bytes(), self.ui_bytes)
        self.assertEqual((stage / master.receipt_path('MASTER001')).read_bytes(),
                         (self.root / master.receipt_path('MASTER001')).read_bytes())
        # Reintroducing an older key preserves its reviewed result without a new batch.
        again = self.root / 'reactivated'
        with patch.object(master_increment, 'records', side_effect=[now, old]):
            report = master_increment.prepare(stage, again, Path('b/ablist.json'), Path('c/ablist.json'), [])
        self.assertEqual((report['reactivated'], report['batch']), (1, None))
        self.assertTrue((again / master.PLAN_DIR / 'increments/b.json').exists())
        self.assertEqual(master.export(again)['status'], 'MASTER_COMPLETE')


if __name__ == '__main__':
    unittest.main()
