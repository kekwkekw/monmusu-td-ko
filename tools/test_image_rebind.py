"""Local-only atlas rebinding and collision fixtures."""
import argparse
import base64
from dataclasses import replace
import hashlib
from pathlib import Path
import tempfile
import unittest

try:
    from PIL import Image
except ImportError:
    Image = None

import image_rebind as builder
import image_catalog
import image_stage


@unittest.skipUnless(Image is not None, 'Image fixtures require Pillow')
class ImageRebindTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.args = argparse.Namespace(out=self.root / 'bulk', base=None, aliases=None,
                                       ready=[self.root / 'index.json'], cache=self.root / 'cache',
                                       inventory=self.root / 'catalog.sqlite')
        (self.root / 'pixels').mkdir()
        self.source = self.texture('primary', 20)
        out = self.root / 'result.png'
        Image.new('RGBA', (64, 32), 'red').save(out)
        self.item = dict(id='demo', status='local_visual_review_passed', canvas=[64, 32],
                         ready_file=str(out), sha256=hashlib.sha256(out.read_bytes()).hexdigest(),
                         source_pixel_sha256=self.source.pixel)
        self.save_item()

    def save_item(self):
        builder.write(self.args.ready[0], {'snapshot': 'test', 'entries': [self.item]})

    def texture(self, id_, intensity):
        source = Image.new('RGBA', (64, 32), (intensity, 0, 0, 255))
        pixel = builder.pixel_hash(source)
        source.save(self.root / 'pixels' / (pixel + '.png'))
        return builder.Source(id_, 'texture', 'name', 64, 32, pixel, 'name', 64, 32)

    def catalog(self, active, old=()):
        builder.rebind(self.args, active, {'old': old}, {})
        return builder.read(self.args.out / 'images.json')['entries']

    def test_untranslated_collision_requires_sample(self):
        rows = self.catalog([self.source, self.texture('unknown', 240)])
        self.assertEqual(len(rows), 1)
        self.assertIn('source_rgba', rows[0])
        self.assertEqual(rows[0]['review_status'], 'local_visual_review_passed')
        with self.assertRaisesRegex(ValueError, 'Unreviewed image'):
            image_catalog.validate(self.args.out)
        self.assertFalse(self.catalog([self.source, self.texture('near', 23)]))

    def test_numbered_nameplate_always_uses_sampled_texture(self):
        texture = replace(self.source, name='charaname_1', texture='charaname_1')
        sprite = replace(texture, kind='sprite', id='sprite')
        rows = self.catalog([sprite, texture])
        self.assertEqual([row['kind'] for row in rows], ['texture'])
        self.assertEqual(rows[0]['source_ids'], [texture.id])
        self.assertEqual(base64.b64decode(rows[0]['source_rgba']), bytes([20, 0, 0, 255]) * 512)
        self.assertEqual(self.catalog([texture]), rows)
        self.assertFalse(self.catalog([sprite]))
        near = replace(self.texture('near', 23), name=texture.name, texture=texture.name)
        self.assertFalse(self.catalog([sprite, texture, near]))
        distinct = replace(self.texture('other', 240), name=texture.name, texture=texture.name)
        self.assertEqual(self.catalog([sprite, texture, distinct]), rows)

    def test_only_standalone_numbered_nameplates_use_texture_fallback(self):
        sprite = replace(self.source, kind='sprite', name='charaname_10', texture='charaname_10')
        for other in (replace(sprite, tw=128), replace(sprite, texture='sactx-atlas'),
                      replace(sprite, name='charaname_1_fx', texture='charaname_1_fx'), self.source):
            with self.subTest(other=other):
                row, = self.catalog([other])
                self.assertEqual(row['kind'], other.kind)
                self.assertNotIn('source_rgba', row)

    def test_reuse_decoded_inventory_and_detect_stale_index(self):
        self.args.remote = self.root
        self.args.game_data = None
        self.args.extra_bundle = []
        self.args.containers = self.root / 'containers.jsonl'
        self.args.containers.write_text('{"sha256":"x","types":{"Texture2D":1}}\n', encoding='utf-8')
        receipt = self.root / 'acquisition-final.jsonl'
        receipt.write_text('{"sha256":"x","path":"unused"}\n', encoding='utf-8')
        active, stats = builder.current_inventory(self.args, {'x': [self.source]})
        self.assertEqual(active, [self.source])
        self.assertEqual(stats['reused_inventory'], 1)
        with receipt.open('a', encoding='utf-8') as stream:
            stream.write('{"sha256":"new"}\n')
        with self.assertRaisesRegex(ValueError, 'Container index'):
            builder.current_inventory(self.args, {'x': [self.source]})

    def test_no_guess_on_changed_atlas(self):
        old = builder.Source('old', 'sprite', 'Button', 64, 32, self.source.pixel, 'sactx-old', 128, 128)
        new = builder.Source('new', 'sprite', 'Button', 64, 32, 'abc', 'sactx-new', 128, 128)
        self.assertFalse(self.catalog([new], [old]))
        change = builder.read(self.args.out / 'changes.json')['changed'][0]
        self.assertEqual(change['previous'], [old.pixel])
        self.args.aliases = self.root / 'aliases.json'
        builder.write(self.args.aliases, [dict(name=new.name, texture=new.texture, pixel=new.pixel,
                                              source=old.pixel, decision='same_design')])
        self.assertEqual(self.catalog([new], [old])[0]['source_ids'], ['new'])
        self.assertFalse(self.catalog([new, builder.Source('other', 'sprite', 'Button', 64, 32,
                                                          'def', 'sactx-new', 128, 128)], [old]))

    def test_protect_existing_context(self):
        self.args.base = self.root / 'base.json'
        sprite = replace(self.source, kind='sprite', texture='atlas', tw=128, th=128)
        approved = dict(kind='sprite', name='name', width=64, height=32,
                        context_suffixes=['screen/button'],
                        source_textures=[dict(name='extra', width=128, height=128),
                                         dict(name='atlas', width=128, height=128)])
        builder.write(self.args.base, {'entries': [approved]})
        self.assertFalse(self.catalog([sprite]))
        for other in [replace(sprite, texture='other'), replace(sprite, tw=256), replace(sprite, th=256)]:
            with self.subTest(sprite=other):
                self.assertEqual(self.catalog([other])[0]['name'], 'name')
        for contexts in [['screen/button'], ['button'], ['other', 'nested/screen/button']]:
            self.item['context_suffixes'] = contexts
            self.save_item()
            self.assertFalse(self.catalog([sprite]))
        self.item['context_suffixes'] = ['unrelatedscreen/button']
        self.save_item()
        self.assertEqual(self.catalog([sprite])[0]['context_suffixes'], ['unrelatedscreen/button'])

    def test_stage_protects_only_reachable_context_and_matching_texture(self):
        base, combined = self.root / 'base', self.root / 'combined'
        (base / 'images').mkdir(parents=True)
        local = self.catalog([replace(self.source, kind='sprite', texture='atlas')])[0]
        approved = dict(local, id='canonical', context_suffixes=['Main/Btn'],
                        jp='既存', ko='기존', review_status='reviewed')
        builder.write(base / 'images.json', {'schema': 'monmusu-images-v1', 'entries': [approved]})
        (base / local['file']).write_bytes((self.args.out / local['file']).read_bytes())

        def stage(**changes):
            builder.write(self.args.out / 'images.json',
                          {'schema': 'monmusu-images-v1', 'entries': [dict(local, **changes)]})
            return image_stage.stage(base, self.args.out, combined)

        for suffixes in [[], ['Btn'], ['Menu/Main/Btn'], ['Other', 'Main/Btn']]:
            with self.subTest(suffixes=suffixes), self.assertRaisesRegex(ValueError, 'would mask base'):
                stage(context_suffixes=suffixes)
        for suffixes in [['OtherMain/Btn'], ['Other/Btn'], ['Main/btn']]:
            self.assertEqual(stage(context_suffixes=suffixes)['selectors'], 2)
        self.assertEqual(stage(source_textures=[dict(name='other', width=64, height=32)])['selectors'], 2)

    def test_sampled_base_and_new_texture_can_coexist_only_when_disjoint(self):
        self.args.base = self.root / 'base.json'
        source = replace(self.source, name='charaname_1', texture='charaname_1')
        for intensity, allowed in [(20, False), (23, False), (240, True)]:
            original = base64.b64encode(bytes([intensity, 0, 0, 255]) * 512).decode('ascii')
            approved = dict(kind='texture', name=source.name, width=64, height=32,
                            context_suffixes=['Gacha/Banner'], source_rgba=original,
                            source_textures=[dict(name=source.name, width=64, height=32)])
            builder.write(self.args.base, {'entries': [approved]})
            self.assertEqual(bool(self.catalog([source])), allowed)

    def test_review_status_and_sha(self):
        self.item['status'] = 'pending'
        self.save_item()
        self.assertFalse(self.catalog([self.source]))
        self.item['status'] = 'local_visual_review_passed'
        self.item['sha256'] = '0' * 64
        self.save_item()
        with self.assertRaisesRegex(ValueError, 'PNG mismatch'):
            self.catalog([self.source])

    def test_discriminator_accounts_for_both_readback_errors(self):
        def separated(other):
            return builder.separate({'a': bytes(2048), 'b': other}, 'a')
        self.assertFalse(separated(bytes([16]) + bytes(2047)))
        self.assertTrue(separated(bytes([17]) + bytes(2047)))
        self.assertFalse(separated(bytes([3]) * 2048))
        self.assertTrue(separated(bytes([4]) * 2048))

    def test_runtime_sample_origin(self):
        image = Image.new('RGBA', (64, 32), 'black')
        image.putpixel((1, 1), (1, 2, 3, 4))
        image.putpixel((63, 31), (5, 6, 7, 8))
        sample = builder.fingerprint(image)
        self.assertEqual(len(sample), 2048)
        self.assertEqual(sample[:4], bytes([1, 2, 3, 4]))
        self.assertEqual(sample[-4:], bytes([5, 6, 7, 8]))

    def test_combined_keeps_base_first_and_rejects_payload_drift(self):
        base, combined = self.root / 'base', self.root / 'combined'
        (base / 'images').mkdir(parents=True)
        local = self.catalog([self.source])[0]
        approved = dict(local, id='canonical', name='existing', context_suffixes=['A/B'],
                        jp='既存', ko='기존', review_status='reviewed')
        builder.write(base / 'images.json', {'schema': 'monmusu-images-v1', 'entries': [approved]})
        (base / local['file']).write_bytes((self.args.out / local['file']).read_bytes())
        result = image_stage.stage(base, self.args.out, combined)
        self.assertEqual(result['unique_pngs'], 1)
        self.assertEqual(builder.read(combined / 'images.json')['entries'], [approved, local])
        (self.args.out / local['file']).write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'payload mismatch'):
            image_stage.stage(base, self.args.out, combined)


if __name__ == '__main__':
    unittest.main()
