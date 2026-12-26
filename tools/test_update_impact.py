"""Small offline replay fixtures. No Unity, game cache or live endpoints required."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from update import impact


def path(n):
    return f'{n:032x}.bytes'


def asset(n, *deps, revision=1):
    return dict(path=path(n), hash=f'{revision:032x}', size=3, crc=revision, dependencies=list(map(path, deps)))


def container(item):
    return {'name': impact.asset_name(item), 'sha256': sha256(b'abc').hexdigest(),
            'paths': ['assets/resources/menu.prefab'], 'types': {'GameObject': 3}}


class ImpactTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / 'out'
        self.old, self.new = self.root / 'old', self.root / 'new'

    def snapshot(self, folder, rows, receipts=False):
        impact.dump(folder / 'ablist.json', {'baseVersion': '1', 'data': rows})
        impact.dump(folder / 'manifest-source.json', {'asset_version': folder.name})
        if receipts:
            entries = [dict(asset=a, path='test', bytes=a['size'], sha256=container(a)['sha256'],
                            status='download_present') for a in rows]
            self.write(folder / 'acquisition-final.jsonl', entries)

    @staticmethod
    def write(file, entries):
        file.write_text(''.join(map(impact.json_line, entries)), encoding='utf-8')
        return str(file)

    def run_comparison(self, *flags):
        with redirect_stdout(StringIO()):
            impact.main(['--previous', str(self.old), '--current', str(self.new), '--out', str(self.out), *flags])
        return tuple(impact.read(self.out / f'{name}.json') for name in ('delta', 'impact', 'coverage'))

    def test_deleted_parent_old_chain_cycle_and_disjoint_current_chain(self):
        self.snapshot(self.old, [asset(1), asset(2, 1, 3), asset(3, 2), asset(4)])
        self.snapshot(self.new, [asset(2, 3), asset(3, 2), asset(4, 2)])
        delta, graph, _ = self.run_comparison()
        self.assertEqual(delta['changes'][path(1)]['status'], 'removed')
        self.assertEqual(delta['changes'][path(2)]['dependencies_removed'], [path(1)])
        self.assertEqual(delta['changes'][path(4)]['status'], 'metadata_only')
        root = graph['roots'][path(1)]
        self.assertEqual(root['previous'][path(3)], {'distance': 2, 'via': path(2)})
        self.assertEqual(set(root['previous']), {path(2), path(3)})
        self.assertFalse(root['current'])
        self.assertEqual(graph['indirect_only'], [path(3)])

    def test_shared_diamond_and_unrelated_stable_atlas(self):
        old = [asset(1), asset(2, 1), asset(3, 1), asset(4, 3, 2), asset(5), asset(6, 5)]
        self.snapshot(self.old, old)
        self.snapshot(self.new, [asset(1, revision=2), *old[1:], asset(7, 1)])
        entry = dict(container(old[4]), types={'SpriteAtlas': 1}, paths=['battle.spriteatlas'])
        index = self.write(self.root / 'containers.jsonl', [entry])
        delta, graph, coverage = self.run_comparison('--previous-index', index)
        self.assertEqual(set(graph['indirect_only']), {path(2), path(3), path(4)})
        self.assertEqual(graph['roots'][path(1)]['current'][path(4)], {'via': path(2), 'distance': 2})
        self.assertEqual(graph['roots'][path(5)]['atlas'], 'battle')
        self.assertEqual(coverage['affected'], 5)
        self.assertEqual(delta['counts']['candidate_bytes'], 6)

    def test_hash_is_not_content_proof_and_wrong_version_cache_is_ignored(self):
        old = [asset(1), asset(2, 1)]
        new = [asset(1, revision=2), dict(old[1], crc=2)]
        self.snapshot(self.old, old)
        self.snapshot(self.new, new, receipts=True)
        cache = self.root / 'cache'
        for item in (old[0], new[1]):
            file = cache / impact.asset_name(item)[:-6] / item['hash'] / '__data'
            file.parent.mkdir(parents=True)
            file.write_bytes(b'xyz')
        delta, graph, coverage = self.run_comparison('--cache', str(cache))
        self.assertNotIn('local', delta['changes'][path(1)])
        self.assertEqual(delta['changes'][path(2)]['local']['status'], 'sha256_mismatch')
        self.assertEqual(coverage['cache_current_keys'], 1)
        self.assertEqual(graph['roots'][path(1)]['current_direct_unchanged'], 0)
        self.assertEqual(graph['roots'][path(1)]['current_direct_same_hash'], 1)

    def test_reuse_index_and_scan_only_direct_payloads(self):
        old, new = [asset(1), asset(2), asset(3)], [asset(1, revision=2), asset(2, 1), asset(4)]
        self.snapshot(self.old, old, receipts=True)
        self.snapshot(self.new, new, receipts=True)
        index = self.write(self.root / 'containers.jsonl', map(container, old))
        with patch('index_remote.inspect_bundle', side_effect=lambda r: dict(
                container(r['asset']), paths=['new.prefab'], types={'GameObject': 2})) as inspect:
            delta, _, coverage = self.run_comparison('--previous-index', index, '--emit-index')
        self.assertEqual([call.args[0]['asset']['path'] for call in inspect.call_args_list], [path(1), path(4)])
        self.assertEqual(coverage['generated_index']['reused'], 1)
        self.assertEqual([r['name'] for r in impact.lines(self.out / 'containers.jsonl')],
                         [impact.asset_name(a) for a in new])
        self.assertEqual(delta['changes'][path(1)]['container']['object_counts_changed'], {'GameObject': [3, 2]})
        self.assertEqual(delta['changes'][path(3)]['container']['paths_removed'], ['assets/resources/menu.prefab'])

    def test_stale_inputs_and_incomplete_evidence_do_not_publish_index(self):
        self.snapshot(self.old, [asset(1)])
        self.snapshot(self.new, [asset(1, revision=2)])
        index = self.write(self.root / 'old.jsonl', [container(asset(1))])
        impact.dump(self.root / 'manifest/summary.json', {'old': 'unrelated', 'new': 'new'})
        for args in [('--audit', str(self.root)), ('--current-index', index), ('--previous-index', index, '--emit-index')]:
            with self.subTest(args=args), patch('sys.stderr', StringIO()), self.assertRaises(SystemExit):
                self.run_comparison(*args)
        self.assertFalse((self.out / 'containers.jsonl').exists())

    def test_audit_delta_merge_requires_actual_game_bytes_and_matching_catalog(self):
        old, new = asset(1), asset(1, revision=2)
        self.snapshot(self.old, [old])
        self.snapshot(self.new, [new])
        index = self.write(self.root / 'old.jsonl', [container(old)])
        impact.dump(self.root / 'manifest/summary.json', {'old': 'old', 'new': 'new'})
        impact.dump(self.root / 'manifest/assets.json', [dict(path=new['path'], status='changed',
                                                               previous=container(old), current=container(new))])
        file = self.root / 'cache' / impact.asset_name(new)[:-6] / new['hash'] / '__data'
        file.parent.mkdir(parents=True)
        args = ['--audit', str(self.root), '--cache', str(self.root / 'cache'), '--emit-index',
                '--previous-index', index, '--image-results', str(self.root)]
        file.write_bytes(b'abc')
        _, _, coverage = self.run_comparison(*args)
        self.assertEqual(coverage['changed_local_files'], {'cache/sha256_match': 1})
        target = self.out / 'containers.jsonl'
        previous = target.read_bytes()
        file.write_bytes(b'bad')
        with patch('sys.stderr', StringIO()), self.assertRaises(SystemExit):
            self.run_comparison(*args)
        self.assertEqual(target.read_bytes(), previous)
        file.write_bytes(b'abc')
        impact.dump(self.root / 'catalog/summary.json', {'version': 'stale'})
        with patch('sys.stderr', StringIO()), self.assertRaises(SystemExit):
            self.run_comparison(*args)
