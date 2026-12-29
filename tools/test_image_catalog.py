"""Publication checks: reviewed graphics, exact source bindings and PNG integrity."""
import base64
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from image_catalog import validate
from image_atlas_compare import compare, matches
from image_battle import bind, resolve
from image_refresh import refresh

ROOT = Path(__file__).resolve().parents[1]


class ImageCatalogTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='.test-images-', dir=ROOT)
        self.root = Path(self.temp.name)
        self.png = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jY9sAAAAASUVORK5CYII=')
        digest = hashlib.sha256(self.png).hexdigest()
        self.entry = dict(id='label', kind='sprite', name='label', width=1, height=1,
                          file='images/' + digest + '.png', sha256=digest, bytes=len(self.png),
                          source_ids=['fixture:1'], context_suffixes=['Footer/Label'],
                          source_textures=[dict(name='atlas', width=4096, height=4096)],
                          jp='原文', ko='번역', review_status='reviewed', review_id='synthetic-review')
        (self.root / 'images').mkdir()
        (self.root / self.entry['file']).write_bytes(self.png)

    def tearDown(self):
        self.temp.cleanup()

    def test_common_policy_is_opt_in_and_pinned(self):
        import common_policy as cp
        e = self.entry
        src = e['source_textures'][0]
        src.update(name='sactx-0-4096x4096-BC7-Common-1234abcd', region=[0,0,1,1,0,0,0])
        doc = dict(schema='monmusu-images-v2', entries=[e])
        self.assertEqual(cp.checked(doc), {})
        spec = cp.pin([e], e['id'])
        doc['common_policy'] = dict(schema=cp.SCHEMA, fixed={'label':spec})
        self.assertEqual(cp.checked(doc)['label'], spec)
        for field, value in [('sha256', 'a'*64), ('context_suffixes', []), ('review_id', 'different')]:
            other = copy.deepcopy(doc)
            other['entries'][0][field] = value
            with self.assertRaises(ValueError):
                cp.checked(other)
        for name in cp.VARIABLE | cp.HOLD:
            with self.assertRaises(ValueError):
                cp.pin([dict(e, name=name)], e['id'])
        row = dict(texture=src['name'], asset_path='sprite', logical_bundle='common', path_id='123',
                   width=1, height=1, w=1, h=1, offsetX=0, offsetY=0, rotation=0)
        record = dict(old=row, new=row.copy(), old_diff=dict(margin_changed=False, mean=1, peak=38))
        self.assertIsNone(cp.watch(record, spec))
        record['old_diff']['local_change'] = True
        self.assertTrue(cp.watch(record, spec))
        record['old_diff']['local_change'] = False
        record['new']['path_id'] = '456'
        self.assertTrue(cp.watch(record, spec))
        detached = copy.deepcopy(doc)
        cp.retire(detached, ['label'])
        self.assertEqual(cp.checked(detached), {})
        self.assertEqual(detached['entries'], doc['entries'])
        with self.assertRaises(ValueError):
            cp.retire(detached, ['label'])

    def test_common_history_requires_known_pixels_and_unique_result(self):
        from common_policy import historical
        e = self.entry
        src = e['source_textures'][0]
        src.update(name='sactx-0-4096x4096-BC7-Common-1234abcd', region=[0,0,1,1,0,0,0],
                   rgba_sha256=['a'*64])
        target = dict(name='label', width=1, height=1, w=1, h=1, offsetX=0, offsetY=0, rotation=0,
                      texture='sactx-0-4096x4096-BC7-Common-bbbbbbbb', rgba_sha256='a'*64)
        self.assertIs(historical([e], target), e)
        for change in (dict(texture=src['name']), dict(rgba_sha256='c'*64), dict(w=2), dict(texture='other')):
            self.assertIsNone(historical([e], dict(target, **change)))
        self.assertIsNone(historical([e, dict(e, sha256='f'*64)], target))

    def write(self, entry):
        (self.root / 'images.json').write_text(json.dumps(dict(schema='monmusu-images-v1', entries=[entry])), encoding='utf-8')

    def test_reviewed_catalog_validates_and_drift_is_rejected(self):
        self.write(self.entry)
        self.assertEqual(validate(self.root)[self.entry['file']], self.png)
        (self.root / self.entry['file']).write_bytes(self.png[:-1] + b'!')
        with self.assertRaisesRegex(ValueError, 'checksum'):
            validate(self.root)

    def test_unreviewed_or_unbound_images_cannot_publish(self):
        for key, value in [('review_status', 'pending'), ('review_id', ''), ('source_ids', []),
                           ('context_suffixes', []), ('source_textures', []), ('file', '../escape.png')]:
            with self.subTest(key=key):
                entry = copy.deepcopy(self.entry); entry[key] = value; self.write(entry)
                with self.assertRaises(ValueError):
                    validate(self.root)

    def test_full_original_canvas_is_required(self):
        entry = copy.deepcopy(self.entry); entry['width'] = 2; self.write(entry)
        with self.assertRaisesRegex(ValueError, 'dimensions'):
            validate(self.root)

    def test_public_v2_requires_the_review_and_respects_exact_exclusions(self):
        from image_release import stage, digest, encode
        self.entry.update(review_status='local_visual_review_passed', context_suffixes=[])
        self.entry['source_textures'][0].update(region=[0,0,1,1,0,0,0], rgba_sha256=['a'*64], evidence='fixture')
        self.root.joinpath('images.json').write_bytes(encode(dict(
            schema='monmusu-images-v2', asset_version='test', entries=[self.entry])))
        evidence = self.root / 'translation/images'
        evidence.mkdir(parents=True)
        reviews = dict(label=dict(entry_sha256=digest(encode(self.entry)), review_id=self.entry['review_id'],
                                  png=self.entry['sha256'], basis='fixture'))
        (evidence / 'reviews.json').write_bytes(encode(dict(
            schema='monmusu-visual-reviews-v1', asset_version='test', rules=reviews)))
        excluded = dict(pixel_sha256='b'*64, name='label', source_id='fixture:2')
        def save():
            (evidence / 'exclusions.json').write_bytes(encode(dict(
                scope='exact_bitmap_only', decision='user_excluded', excluded=[excluded])))
        save()
        stage(self.root, self.root)
        out = self.root / 'translations/ko'
        self.assertIn(self.entry['file'], validate(out))
        excluded['decoded_sha256'] = ['a'*64]
        save()
        with self.assertRaisesRegex(ValueError, 'Excluded'):
            validate(out)
        excluded.update(decoded_sha256=[], source_id='fixture:1')
        save()
        with self.assertRaisesRegex(ValueError, 'Excluded'):
            validate(out)
        changed = json.loads((out / 'images.json').read_bytes())
        changed['entries'][0]['ko'] = '변경'
        (out / 'images.json').write_bytes(encode(changed))
        with self.assertRaisesRegex(ValueError, 'review mismatch'):
            validate(out)

    def test_v2_evidence_is_local_and_requires_a_complete_region(self):
        source = self.entry['source_textures'][0]
        source.update(name='sactx-0-2048x2048-BC7-Common-abcd1234', width=2048, height=2048,
                      region=[50,70,1,1,0,0,0], rgba_sha256=['a'*64, 'b'*64], evidence='fixture')
        def write():
            (self.root / 'images.json').write_text(json.dumps(dict(
                schema='monmusu-images-v2', asset_version='test', entries=[self.entry])), encoding='utf-8')
        write()
        self.assertIn(self.entry['file'], validate(self.root, local=True))
        with self.assertRaises(ValueError):
            validate(self.root)
        for field, invalid in [('region', [2048,70,1,1,0,0,0]), ('region', [50,70,1,1,0,1,0]),
                               ('rgba_sha256', []), ('rgba_sha256', ['x'*64]), ('evidence', '')]:
            original, source[field] = source[field], invalid
            write()
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate(self.root, local=True)
            source[field] = original
        source.update(region=None, rgba_sha256=None, evidence='pinned-atlas')
        write()
        with self.assertRaises(ValueError):
            validate(self.root, local=True)
        source['name'] = source['name'].replace('Common', 'Battle')
        source.update(region=[50,70,1,1,0,0,0], rgba_sha256=['a'*64], evidence='battle:fixture')
        write()
        validate(self.root, local=True)
        source['name'] = source['name'].replace('Battle', 'Event')
        write()
        with self.assertRaises(ValueError):
            validate(self.root, local=True)

    def test_next_refresh_requires_a_registered_origin(self):
        entry = self.entry
        region = [20, 30, 1, 1, 0, 0, 0]
        source = entry['source_textures'][0]
        source.update(region=region, rgba_sha256=['c'*64], evidence='verified')
        probe = dict(name='label', width=1, height=1, texture='atlas', tw=4096, th=4096,
                     x=20, y=30, w=1, h=1, offsetX=0, offsetY=0, rotation=0, rgba_sha256='c'*64)
        self.assertEqual(matches([entry], probe), [entry])
        for change in [dict(x=21), dict(texture='other'), dict(rgba_sha256='d'*64), dict(rotation=2)]:
            self.assertEqual(matches([entry], dict(probe, **change)), [])

    def test_replay_registered_target_preserves_proof_and_rechecks_identity(self):
        sha = 'a'*64
        source = self.entry['source_textures'][0]
        source.update(region=[20,30,1,1,0,0,0], rgba_sha256=['c'*64, 'b'*64],
                      evidence=f'same_design:{sha}:1')
        target = dict(name='label', width=1, height=1, texture='atlas', tw=4096, th=4096,
                      x=20, y=30, w=1, h=1, offsetX=0, offsetY=0, rotation=0, rgba_sha256='c'*64,
                      canvas_sha256='canvas', bundle_sha256=sha, path_id='1')
        catalog = self.root/'images.json'
        decisions = self.root/'common.json'
        document = dict(schema='monmusu-images-v2', asset_version='test', entries=[self.entry])
        catalog.write_bytes(json.dumps(document).encode())
        def replay(row):
            return compare({}, {'label':row}, {}, catalog, {}, self.root)
        def apply(record):
            summary = dict(catalog_sha256=hashlib.sha256(catalog.read_bytes()).hexdigest(),
                           decisions={'registered':1})
            decisions.write_bytes(json.dumps(dict(summary=summary, entries=[record])).encode())
            refresh(self.root, decisions, self.root/'out', 'test')
        record, = replay(target)
        self.assertEqual((record['decision'], record['origin']), ('registered','new'))
        apply(record)
        self.assertEqual(json.loads((self.root/'out/images.json').read_bytes()), document)
        for change in [dict(x=21), dict(path_id='2'), dict(rgba_sha256='d'*64), dict(bundle_sha256='f'*64)]:
            changed = dict(target, **change)
            self.assertFalse(replay(changed))
            with self.assertRaisesRegex(ValueError, 'Invalid existing binding'):
                apply(dict(record, new=changed))
        document['entries'].append(dict(self.entry, id='ambiguous'))
        catalog.write_bytes(json.dumps(document).encode())
        self.assertEqual(replay(target)[0]['decision'], 'review')

    def test_battle_discovery_rejects_stale_index_ambiguous_or_modified_bundle(self):
        logical = 'a'*32 + '.bytes'
        name = 'b'*32 + logical
        row = dict(name=name, sha256=hashlib.sha256(self.png).hexdigest())
        assets = {logical: dict(hash='b'*32, size=len(self.png))}
        path = self.root/name
        path.write_bytes(self.png)
        self.assertEqual(resolve([row], assets, [self.root], {})[0], path)
        for entries, manifest in (([], assets), ([row, row], assets), ([row], {logical: dict(hash='c'*32)})):
            with self.assertRaises(ValueError):
                resolve(entries, manifest, [self.root], {})
        path.write_bytes(self.png[:-1] + b'!')
        with self.assertRaisesRegex(ValueError, 'mismatch'):
            resolve([row], assets, [self.root], {})

    def test_battle_rebind_preserves_approvals_and_binds_target_version(self):
        entry = self.entry
        sha = 'a'*64
        entry['source_ids'] = [sha + ':000001_-42']
        source = entry['source_textures'][0]
        source.update(name='sactx-0-4096x4096-DXT5-Battle-abcd1234', region=[0,0,1,1,0,0,0],
                      rgba_sha256=['c'*64, 'd'*64], evidence=f'battle:old:{sha}:-42')
        probe = dict(name='label', path_id='-42', width=1, height=1, texture=source['name'], tw=4096, th=4096,
                     x=0, y=0, w=1, h=1, offsetX=0, offsetY=0, rotation=0, rgba_sha256='c'*64)
        for digest, change in [(sha, dict(path_id='43')), (sha, dict(x=4)), (sha, dict(rgba_sha256='e'*64)),
                               ('b'*64, {})]:
            with self.assertRaises(ValueError):
                bind(entry, digest, {'label': dict(probe, **change)})
        evidence = bind(entry, sha, {'label': probe})
        raw = json.dumps(dict(schema='monmusu-images-v2', asset_version='old', entries=[entry])).encode()
        (self.root/'images.json').write_bytes(raw)
        baseline = hashlib.sha256(raw).hexdigest()
        decisions, fixed, out = self.root/'common.json', self.root/'regions.json', self.root/'out'
        decisions.write_text(json.dumps(dict(summary=dict(catalog_sha256=baseline, decisions={}), entries=[])))
        fixed.write_text(json.dumps(dict(catalog_sha256=baseline, asset_version='new',
                                         entries={'label': evidence}, pointers={})))
        with self.assertRaisesRegex(ValueError, 'different asset version'):
            refresh(self.root, decisions, out, 'wrong', fixed=fixed)
        refresh(self.root, decisions, out, 'new', fixed=fixed)
        source['evidence'] = f'battle:new:{sha}:-42'
        self.assertEqual(json.loads((out/'images.json').read_bytes())['entries'], [entry])

    def test_both_standalone_range_sprites_need_their_own_id_and_exact_bundle(self):
        for name in ('Btl_RangeTarget', 'Btl_EnemyRangeTarget'):
            digest = 'f'*64
            entry = dict(self.entry, name=name, width=80, height=36, source_ids=[digest+':000006_22'],
                         source_textures=[dict(evidence=f'battle:old:{digest}:22')])
            sprite = dict(path_id='22', width=80, height=36)
            self.assertEqual(bind(entry, digest, {name: sprite})['path_id'], '22')
            for key, sprites in [('e'*64, {name: sprite}), (digest, {name: dict(sprite, path_id='23')}), (digest, {})]:
                with self.assertRaises(ValueError):
                    bind(entry, key, sprites)


if __name__ == '__main__':
    unittest.main()
