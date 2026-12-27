"""Standalone image evidence fixtures. Optional hardware tests use MM_D3D11_TEST_DLL."""
import hashlib
import os
import struct
import unittest

try:
    from PIL import Image
except ImportError:
    Image = None

import image_texture_evidence as evidence
from image_texture_d3d11 import D3D11Decoder


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.bundle = '1' * 64
        self.tex = dict(id=self.bundle + ':0_-231', kind='texture', name='banner',
                        width=120, height=60, texture='banner', tw=120, th=60)
        self.sprite = dict(self.tex, id=self.bundle + ':176', kind='sprite')
        self.partial = dict(self.sprite, id=self.bundle + ':177', name='title', width=42)
        self.inventory = {x['id']: x for x in (self.tex, self.sprite, self.partial)}

    def rule(self, source):
        return dict(source, id='rule' + source['id'], source_ids=[source['id']],
                    source_textures=[dict(name='banner', width=120, height=60)])

    def test_identifier_variants(self):
        self.assertEqual(evidence.object_id(self.tex['id']), (self.bundle, -231))
        self.assertEqual(evidence.object_id(self.sprite['id']), (self.bundle, 176))
        with self.assertRaises(ValueError):
            evidence.object_id(self.bundle + ':0_1_2')

    def test_texture_and_sprite_paths_share_backing(self):
        a, b, c = map(self.rule, (self.tex, self.sprite, self.partial))
        textures, sprites, deps = evidence.plan([a, b, c], self.inventory)
        self.assertEqual(textures, {a['id']: [self.tex['id']]})
        self.assertEqual(sprites, {b['id']: [self.tex['id']], c['id']: [self.tex['id']]})
        self.assertEqual(deps, {self.sprite['id']: self.tex['id'], self.partial['id']: self.tex['id']})

    def test_sprite_only_and_unrelated_bundle(self):
        other = dict(self.tex, id='2' * 64 + ':0_-231')
        self.inventory[other['id']] = other
        rule = self.rule(self.sprite)
        textures, sprites, _ = evidence.plan([rule], self.inventory)
        self.assertFalse(textures)
        self.assertEqual(sprites[rule['id']], [self.tex['id']])
        del self.inventory[self.tex['id']]
        with self.assertRaisesRegex(ValueError, 'one backing'):
            evidence.plan([rule], self.inventory)

    def test_same_bundle_ambiguous_backing(self):
        other = dict(self.tex, id=self.bundle + ':9')
        self.inventory[other['id']] = other
        with self.assertRaisesRegex(ValueError, 'one backing'):
            evidence.plan([self.rule(self.sprite)], self.inventory)


@unittest.skipUnless(Image is not None, 'Requires Pillow')
class DigestTests(unittest.TestCase):
    def test_hash_order_and_alpha_normalization(self):
        data = bytes([3, 5, 9, 0, 2, 4, 6, 1, 100, 200, 120, 232, 13, 17, 23, 255])
        image = Image.frombytes('RGBA', (2, 2), data)
        self.assertEqual(evidence.visible_hash(image), hashlib.sha256(bytes(4) + data[4:]).hexdigest())
        self.assertEqual(image.tobytes(), data)

    def test_small_edit_between_sample_locations(self):
        # Synthetic date stroke one pixel wide, hidden from the original 32x16 grid.
        data = bytearray([32, 32, 32, 255] * (64 * 32))
        original = Image.frombytes('RGBA', (64, 32), bytes(data))
        for y in range(5, 13):
            data[(64 * y + 8) * 4] = 217
        changed = Image.frombytes('RGBA', (64, 32), bytes(data))
        diff = evidence.sample_difference(evidence.fingerprint(original), evidence.fingerprint(changed))
        self.assertEqual(diff, {'peak': 0, 'total': 0, 'accepted': True})
        self.assertNotEqual(evidence.visible_hash(original), evidence.visible_hash(changed))


@unittest.skipUnless(os.environ.get('MM_D3D11_TEST_DLL') and Image is not None, 'Optional D3D11')
class HardwareTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        vendor = int(os.getenv('MM_D3D11_TEST_VENDOR', '0'), 0)
        cls.gpu = D3D11Decoder(os.environ['MM_D3D11_TEST_DLL'], vendor)
        cls.addClassCleanup(cls.gpu.close)

    def test_rgba_row_order_with_mip_tail(self):
        data = bytes(range(20))
        actual = self.gpu.decode(data, 2, 2, 4).tobytes()
        self.assertEqual(actual, data[8:16] + data[:8])

    def test_dxt1_dxt5_non_multiple_of_four(self):
        red = struct.pack('<HHI', 0xf800, 0, 0)
        alpha = bytes([127, 0]) + bytes(6)
        for fmt, raw, a in [(10, red, 255), (12, alpha + red, 127)]:
            actual = self.gpu.decode(raw, 3, 2, fmt).tobytes()
            self.assertEqual(actual, bytes([255, 0, 0, a]) * 6)

    def test_invalid_input(self):
        with self.assertRaises(OSError):
            self.gpu.decode(bytes(7), 4, 4, 10)
        with self.assertRaises(OSError):
            self.gpu.decode(bytes(128), 4, 4, 999)


if __name__ == '__main__':
    unittest.main()
