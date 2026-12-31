"""Normalized input and pre-split offline backup compatibility."""
import json
from pathlib import Path
import unittest
from zipfile import ZipFile

from novel_storage import read_json, encode, digest
import novel_input
import novel_maintenance
import test_novel_workflow as fixtures


class InputTests(unittest.TestCase):
    setUp = fixtures.WorkflowTests.setUp
    save = fixtures.WorkflowTests.save

    def test_source_and_editor_are_distinct(self):
        index = read_json(self.snapshot/'manifest.json')
        path = self.input/index['scenarios'][0]['file']
        row = read_json(path)
        row['rows'][0]['ko'] = '진행 중'
        self.save(path, row)
        novel_input.run('generate', self.snapshot, self.input)
        self.assertEqual(read_json(path), row)
        row['rows'][0]['speaker'] = 'changed'
        self.save(path, row)
        with self.assertRaises(ValueError):
            novel_input.run('verify', self.snapshot, self.input)

    def test_corrupt_input_never_installed(self):
        path = next((self.snapshot/'scenarios').glob('*.json'))
        doc = read_json(path)
        doc['rows'][0]['jp'] = 'changed'
        self.save(path, doc)
        with self.assertRaises(ValueError):
            novel_input.run('generate', self.snapshot, self.root/'new')
        self.assertFalse((self.root/'new').exists())

    def test_legacy_restore_is_not_repackaged(self):
        legacy = 'extractor/novel_intake.py'
        archive = self.root/'legacy.zip'
        novel_maintenance.backup(self.root, archive)
        with ZipFile(archive) as z:
            files = {name:z.read(name) for name in z.namelist()}
        meta = json.loads(files['BACKUP.json'])
        files[legacy] = b'# legacy fixture'
        meta['files'][legacy] = digest(files[legacy])
        files['BACKUP.json'] = encode(meta)
        with ZipFile(archive, 'w') as z:
            for key, value in files.items():
                z.writestr(key, value)
        restored = self.root/'restored'
        novel_maintenance.restore(archive, restored)
        self.assertEqual((restored/legacy).read_bytes(), files[legacy])
        novel_maintenance.backup(restored, self.root/'again.zip')
        with ZipFile(self.root/'again.zip') as z:
            self.assertNotIn(legacy, z.namelist())
