"""Synthetic offline handoff checks, including truncated and stale deliveries."""
import tempfile
from pathlib import Path
import unittest
from novel_storage import digest, encode
from update import round_pipeline as pipeline


class RoundTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        manifest = digest((pipeline.ROOT/pipeline.MANIFEST).read_bytes())
        versions = dict(current='0123456789', previous='9876543210')
        battle = dict(version=versions['current'], exact=31, review=0)
        inputs = dict.fromkeys(pipeline.LANES, {})
        inputs.update(issues=0)
        docs = dict.fromkeys(pipeline.REQUIRED, [])
        docs['report.json'] = dict(**versions, counts={}, manifest_sha256=manifest, status='INPUTS_PREPARED',
                                   inputs=inputs, battle=battle, common={'unchanged':1})
        docs['impact/coverage.json'] = dict(**versions, counts={}, receipt_issues={'current':[], 'previous':[]})
        docs['impact/delta.json'] = {k:dict(version=v, receipt_missing=0, valid_receipts=1, count=1)
                                     for k,v in versions.items()}
        docs['battle/report.json'] = dict(summary=battle)
        files = []
        for key, value in docs.items():
            raw = encode(value)
            path = self.folder/key
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            files.append(dict(path=key, bytes=len(raw), sha256=digest(raw), count=len(value)))
        baseline = {name:digest((pipeline.ROOT/name).read_bytes())
                    for name in (pipeline.MANIFEST, pipeline.DECISIONS, 'HOLD_POLICY.md', pipeline.LOCAL)
                    if (pipeline.ROOT/name).exists()}
        self.doc = dict(**versions, files=files, schema='monmusu-handoff-v1', tool='local-round/1', round_id='fixture',
                        status='complete', missing=0, failed=0, baseline=baseline, review='INPUTS_PREPARED')

    def check(self):
        (self.folder/'handoff.json').write_bytes(encode(self.doc))
        return pipeline.check(self.folder)

    def test_complete(self):
        self.assertEqual(self.check()['current'], '0123456789')

    def test_missing_receipts(self):
        self.doc['missing'] = 1
        with self.assertRaises(ValueError):
            self.check()

    def test_bad_paths(self):
        for name in ('../other', 'C:/file', 'inputs/./ui.json', 'inputs\\ui.json'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                pipeline.within(self.folder, name)

    def test_duplicate(self):
        self.doc['files'].append(self.doc['files'][0])
        with self.assertRaises(ValueError):
            self.check()

    def test_stale(self):
        self.doc['baseline'][pipeline.DECISIONS] = '0'*64
        with self.assertRaises(ValueError):
            self.check()

    def test_missing_queue(self):
        self.doc['files'].pop()
        with self.assertRaises(ValueError):
            self.check()

    def test_drift(self):
        (self.folder/'inputs/ui.json').write_bytes(b'[]')
        with self.assertRaises(ValueError):
            self.check()
