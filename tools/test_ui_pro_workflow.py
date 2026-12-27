import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from novel_storage import digest, encode
from novel_workflow import POLICY_SHA256, structure as novel_structure
import ui_packet
import ui_pro_workflow as pro
import ui_workflow as native
from ui_selection import classify

ROOT = Path(__file__).resolve().parents[1]


class UiProTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='.test-ui-', dir=ROOT)
        self.root = Path(self.temp.name)
        self.put('HOLD_POLICY.md', (ROOT / 'HOLD_POLICY.md').read_bytes())
        self.rows = [{'id': 'ui.confirm', 'jp': '確認', 'kind': 'literal'},
                     {'id': 'ui.count', 'jp': '<b>残り2</b>\r\n{0}', 'kind': 'literal'},
                     {'id': 'ui.status', 'jp': '麻痺', 'kind': 'code_literal'},
                     {'id': 'ui.number', 'jp': '999', 'kind': 'literal'}]
        self.put('translation/ui/source/ui/resources.json', {'resources': self.rows})
        self.put('translation/ui/source/ui.json', {r['jp']: '' for r in self.rows})
        self.put('translation/ui/source/ui/bindings.jsonl', b''.join(
            (json.dumps({'resource_id': r['id'], 'pointer': '/m_text', 'class': 'TMPro.TextMeshProUGUI',
                        'containers': ['assets/resources/ui/menu/test.prefab']}) + '\n').encode()
            for r in self.rows))
        self.put('translation/ui/source/master.json', {'test': {'table[].name': {'名前': ''}}})
        self.put('translation/ui/source/master-sources.json', {'tables': [
            {'table': 'test', 'class': 'Game.Test', 'preferred_source_id': 'fixture'}]})
        self.put('translations/ko/names.json', {})
        self.put('translation/knowledge.jsonl', b'')
        old = {'schema': 'monmusu-ui-review-v1', 'policy_sha256': POLICY_SHA256,
               'review_id': 'old-fixture', 'reviewer': 'synthetic-test', 'rows': [
                   {'lane': 'ui', 'jp': '確認', 'ko': '기존 확인', 'approved': True,
                    'disposition': 'translate', 'evidence': 'synthetic'},
                   {'lane': 'master', 'table': 'test', 'field': 'table[].name', 'jp': '名前', 'ko': '이름',
                    'approved': True, 'disposition': 'translate', 'evidence': 'synthetic'}]}
        native.apply(self.root, self.put('old.json', old))
        self.before_ui = (self.root / 'translations/ko/ui.json').read_bytes()
        self.before_master = (self.root / 'translations/ko/master.json').read_bytes()
        self.export = pro.export_ui(self.root)
        self.packet = self.root / 'packet'
        with ZipFile(self.export['zip']) as archive:
            archive.extractall(self.packet)  # Only the input built in this test.

    def tearDown(self):
        self.temp.cleanup()

    def put(self, relative, value):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value if isinstance(value, bytes) else encode(value))
        return path

    def complete(self):
        path = self.packet / 'stageA/draft.json'
        draft = json.loads(path.read_bytes())
        translations = {'ui.confirm': '확인', 'ui.count': '<b>남음2</b>\r\n{0}', 'ui.status': '마비'}
        for row in draft['rows']:
            row.update(disposition='translate', ko=translations[row['id']])
        path.write_bytes(encode(draft))
        self.assertEqual(ui_packet.freeze(self.packet)['status'], 'FROZEN')
        review_path = self.packet / 'stageB/review.json'
        review = json.loads(review_path.read_bytes())
        for row in review['rows']:
            row.update(approved=True, evidence='synthetic source comparison')
            if row['id'] == 'ui.confirm':
                row['ko'] = '확인하기'
        review['pro_review_complete'] = True
        review['reviewer'] = 'synthetic-test'
        review_path.write_bytes(encode(review))
        ep = self.packet / 'EVIDENCE.json'
        evidence = json.loads(ep.read_bytes())
        evidence.update(stage_a_author='synthetic-test', stage_b_reviewer='synthetic-test')
        ep.write_bytes(encode(evidence))
        (self.packet / 'REPORT_KO.txt').write_text('Synthetic fixture; no real semantic review.', encoding='utf-8')
        return review

    def returned(self):
        return self.put('RETURN_UI_RESTART001.zip', pro.zip_bytes(
            {name: (self.packet / name).read_bytes() for name in ui_packet.RETURN_FILES}))

    def test_complete_check_apply_preserves_master_and_draft(self):
        self.complete()
        frozen = (self.packet / 'stageA/draft.json').read_bytes()
        returned = self.returned()
        result = native.apply(self.root, None, True, return_zip=returned)
        self.assertEqual((result['status'], result['target_rows'], result['translate']), ('READY_TO_APPLY', 3, 3))
        self.assertEqual((self.root / 'translations/ko/ui.json').read_bytes(), self.before_ui)
        result = native.apply(self.root, None, return_zip=returned)
        self.assertEqual(result['ui_status'], 'UI_COMPLETE')
        self.assertEqual((self.root / 'translations/ko/master.json').read_bytes(), self.before_master)
        self.assertEqual(json.loads((self.root / 'translations/ko/ui.json').read_bytes())['確認'], '확인하기')
        self.assertEqual((self.root / result['archive'] / 'stageA/draft.json').read_bytes(), frozen)
        self.assertEqual(pro.status(self.root)['pending'], 0)
        self.assertEqual(native.apply(self.root, None, return_zip=returned)['status'], 'ALREADY_APPLIED')
        input_hash = digest(Path(self.export['zip']).read_bytes())
        self.assertEqual(pro.export_ui(self.root)['status'], 'UI_COMPLETE')
        self.assertEqual(digest(Path(self.export['zip']).read_bytes()), input_hash)
        self.assertFalse((self.root / 'work/ui/UI002').exists())

    def test_empty_or_missing_review_is_not_complete(self):
        review = self.complete()
        for rows in ([], review['rows'][:-1]):
            self.put('packet/stageB/review.json', {**review, 'rows': rows})
            result = native.apply(self.root, None, return_zip=self.returned())
            self.assertEqual(result['status'], 'ERROR')
            self.assertEqual((self.root / 'translations/ko/ui.json').read_bytes(), self.before_ui)

    def test_structure_error_has_row_and_expected_actual(self):
        review = self.complete()
        row = next(r for r in review['rows'] if r['id'] == 'ui.count')
        row['ko'] = '<b>남음3</b>\n{0}'
        self.put('packet/stageB/review.json', review)
        result = native.apply(self.root, None, True, return_zip=self.returned())
        self.assertEqual(result['status'], 'ERROR')
        self.assertTrue(any(e.get('id') == 'ui.count' and 'expected' in e and 'actual' in e for e in result['errors']))

    def test_frozen_draft_and_unfinished_review(self):
        review = self.complete()
        review['pro_review_complete'] = False
        self.put('packet/stageB/review.json', review)
        self.assertEqual(native.apply(self.root, None, return_zip=self.returned())['status'], 'PARTIAL')
        draft = self.packet / 'stageA/draft.json'
        draft.write_bytes(draft.read_bytes() + b' ')
        with self.assertRaisesRegex(ValueError, 'binding mismatch'):
            native.apply(self.root, None, True, return_zip=self.returned())
        with self.assertRaisesRegex(ValueError, 'Draft changed'):
            ui_packet.freeze(self.packet)

    def test_hold_is_counted_separately(self):
        review = self.complete()
        review['rows'][0].update(disposition='hold', ko='', reason='synthetic hold')
        self.put('packet/stageB/review.json', review)
        result = native.apply(self.root, None, return_zip=self.returned())
        self.assertEqual((result['translate'], result['hold'], result['pending']), (2, 1, 0))
        self.assertEqual(pro.status(self.root)['status'], 'UI_COMPLETE')

    def test_local_selection_and_shared_control_contract(self):
        self.assertEqual(self.export['target_rows'], 3)
        self.assertEqual(self.export['source_only_rows'], 1)
        self.assertEqual(classify({'jp': '<cspace=2>いいえ', 'kind': 'literal'})[0], 'translate')
        self.assertEqual(classify({'jp': 'ああああ\nああああ', 'kind': 'literal'})[0], 'keep_source')
        for sample in ('<link="a>b">確認</link>\r\n{0}', '${x} %1$s \\n ■■', '<cspace=-3>いいえ'):
            self.assertEqual(ui_packet.structure(sample), novel_structure(sample))


if __name__ == '__main__':
    unittest.main()
