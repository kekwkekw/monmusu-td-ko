"""Offline regression tests for identity, cache eviction, and interrupted acquisition."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import Mock, patch

from acquisition import (acquisition_rows, asset_name, check_bundle, manifest_changes,
                         manifest_index, write_rows)
from core import dump
from crawl import acquire, download, run
from finish_acquisition import finish
from run import enumerate_source, hash_input, resume_result


def payload(body=b'fixture'):
    start = b'UnityFS\0\0\0\0\x06' + b'5.x.x\0' + b'2022.3.62f2\0'
    return start + (len(start) + len(body) + 8).to_bytes(8, 'big') + body


def entry(key='a', revision='1'):
    return {'path': key * 32 + '.bytes', 'hash': revision * 32, 'size': len(payload()), 'crc': 3}


def catalog(*entries):
    return {'baseVersion': '10004', 'data': list(entries)}


class AcquisitionTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.remote = self.root / 'remote'
        self.remote.mkdir()
        self.game = self.root / 'game'
        self.asset = entry()
        self.bundle = self.remote / asset_name(self.asset)
        self.bundle.write_bytes(payload())
        self.row = {'asset': self.asset, 'status': 'downloaded', 'path': str(self.bundle),
                    'bytes': len(payload()), 'sha256': sha256(payload()).hexdigest()}

    def test_catalog(self):
        diff = manifest_changes(catalog(entry(), entry('b'), entry('c')),
                                catalog(entry('a', '2'), entry('b'), entry('e')))
        self.assertEqual(diff['added'], [entry('e')['path']])
        self.assertEqual(diff['removed'], [entry('c')['path']])
        self.assertEqual(diff['changed'], [entry()['path']])
        self.assertEqual(diff['unchanged'], 1)
        with self.assertRaises(ValueError):
            manifest_index(catalog(entry(), entry('a', '2')))

    def test_invalid_payloads(self):
        for data in (b'html', payload()[:-1], payload()+b'!'):
            with self.assertRaises(ValueError):
                check_bundle(data, len(data))

    def test_eviction_and_corruption(self):
        target = self.remote / 'stored.bytes'
        cache = self.root / '__data'
        cache.write_bytes(payload())
        row = acquire((entry(), target, '/base', {}, cache))
        cache.unlink()
        self.assertEqual(row['status'], 'local_reuse')
        self.assertEqual(target.read_bytes(), payload())
        target.write_bytes(payload(b'altered'))
        with patch('crawl.download', return_value={'status': 'failed'}) as download:
            self.assertEqual(acquire((entry(), target, '/base', row, cache))['status'], 'failed')
            download.assert_called_once()

    def test_legacy_mismatch_is_refetched_even_with_matching_digest(self):
        asset = dict(entry(), size=999)
        row = dict(self.row, asset=asset, status='downloaded_size_mismatch')
        with patch('crawl.download') as download:
            acquire((asset, self.bundle, '/base', row, None))
            download.assert_called_once_with(asset, self.bundle, '/base')
        journal = self.remote / 'acquisition-final.jsonl'
        write_rows(journal, [row])
        with self.assertRaises(ValueError):
            list(acquisition_rows(journal))

    def test_valid_unity_header_does_not_override_server_length(self):
        response = Mock(status=200)
        response.getheader.return_value = str(len(payload()))
        response.read.return_value = payload()
        connection = Mock()
        connection.getresponse.return_value = response
        original = self.bundle.read_bytes()
        with patch('crawl.http.client.HTTPSConnection', return_value=connection), patch('crawl.time.sleep'):
            result = download(dict(entry(), size=999), self.bundle, '/base')
        self.assertEqual(result['status'], 'failed')
        self.assertIn('Length differs from catalog', result['error'])
        self.assertEqual(self.bundle.read_bytes(), original)

    def test_receipt_mismatch_and_atomic_output(self):
        manifest = self.remote / 'ablist.json'
        final = self.remote / 'acquisition-final.jsonl'
        dump(manifest, catalog(entry()))
        for invalid in [[], [self.row, self.row], [dict(self.row, status='failed')],
                        [dict(self.row, asset=entry('a', '2'))]]:
            write_rows(final, invalid)
            with self.assertRaises(ValueError):
                list(acquisition_rows(final))
        write_rows(final, [self.row])
        source = {'root': final, 'mode': 'acquisition', 'label': 'current_remote'}
        candidate = next(enumerate_source(source))
        hash_input(candidate)
        self.bundle.write_bytes(payload(b'changed'))
        with self.assertRaises(ValueError):
            hash_input(candidate)
        dump(manifest, catalog(entry(), entry('b')))
        with self.assertRaises(ValueError):
            list(acquisition_rows(final))

    def test_failed_refresh_preserves_final_and_resumes(self):
        dump(self.remote / 'ablist.json', catalog(entry()))
        final = self.remote / 'acquisition-final.jsonl'
        write_rows(final, [self.row])
        old = final.read_bytes()
        snap = self.root / 'snapshot'
        snap.mkdir()
        for name in ('app-info', 'version', 'manifest-source'):
            dump(snap / (name + '.json'), {})
        dump(snap / 'ablist.json', catalog(entry(), entry('b')))
        with patch('crawl.refresh_manifest', return_value=snap), \
                patch('crawl.download', return_value={'asset': entry('b'), 'status': 'failed'}):
            self.assertEqual(run(self.remote, self.game, 1, observe=True), 0)
            self.assertFalse((self.remote / 'pending.json').exists())
            self.assertEqual(run(self.remote, self.game, 1, refresh=True), 1)
        self.assertEqual(final.read_bytes(), old)
        self.assertEqual(len(list(acquisition_rows(final))), 1)
        new = entry('b')
        cache = self.game / 'monster_musume_tdx_Data/Caches' / asset_name(new)[:-6] / new['hash']
        cache.mkdir(parents=True)
        (cache / '__data').write_bytes(payload())
        with patch('crawl.download', side_effect=AssertionError('unexpected fetch')):
            finish(self.remote, self.root / 'out', self.game, 2)
        self.assertEqual(len(list(acquisition_rows(final))), 2)
        self.assertFalse((self.remote / 'pending.json').exists())
        lines = (self.root / 'out/remote-inputs.jsonl').read_text().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertTrue(all(json.loads(line)['sha256'] == self.row['sha256'] for line in lines))

    def test_failed_extraction_is_not_reused(self):
        marker = self.root / 'complete.json'
        (self.root / 'records.jsonl').write_bytes(b'')
        dump(marker, {'sha256': 'abc', 'version': 1, 'errors': 1})
        self.assertIsNone(resume_result(marker, {'sha256': 'abc'}))

    def test_evicted_versions_do_not_become_live_sources(self):
        cache = self.game / 'Caches' / 'old'
        cache.mkdir(parents=True)
        (cache / '__data').write_bytes(payload())
        (self.game / 'resources.assets').write_bytes(b'game')
        source = {'mode': 'game_data', 'root': self.game, 'label': 'game'}
        labels = {Path(r['path']).name: r['label'] for r in enumerate_source(source)}
        self.assertEqual(labels, {'__data': 'game_cache', 'resources.assets': 'game'})


if __name__ == '__main__':
    unittest.main()
