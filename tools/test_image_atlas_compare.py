"""Fixtures for original-art comparison and runtime region digests."""

import hashlib
from pathlib import Path
import tempfile
import unittest

try:
    from PIL import Image
except ImportError:
    Image = None

import image_atlas_compare as cmp
import image_rebind as ir


def region(x=0, y=0, w=2, h=2, ox=0, oy=0, rotation=0):
    return dict(
        textureRect=dict(x=x, y=y, width=w, height=h),
        textureRectOffset=dict(x=ox, y=oy),
        settingsRaw=3 | (rotation << 2),
    )


@unittest.skipUnless(Image is not None, "Image fixtures require Pillow")
class AtlasTests(unittest.TestCase):
    def test_invisible_rgb_only(self):
        a = Image.new("RGBA", (2, 1), (8, 9, 10, 0))
        b = Image.new("RGBA", (2, 1), (55, 66, 77, 0))
        self.assertEqual(cmp.canvas_hash(a), cmp.canvas_hash(b))
        self.assertEqual(cmp.normalized_rgba(a), bytes(8))
        self.assertNotEqual(ir.pixel_hash(a), ir.pixel_hash(b))
        for im in (a, b):
            im.putpixel((1, 0), im.getpixel((1, 0))[:3] + (1,))
        self.assertNotEqual(cmp.canvas_hash(a), cmp.canvas_hash(b))
        self.assertNotEqual(cmp.canvas_hash(a), cmp.canvas_hash(Image.new("RGBA", (1, 2), (8, 9, 10, 0))))

    def test_packed_hash_is_unheaded_and_top_first_with_bottom_left_origin(self):
        flipped = Image.new("RGBA", (6, 5))
        for xy, value in [((1, 1), 3), ((2, 1), 4), ((1, 2), 1), ((2, 2), 2)]:
            flipped.putpixel(xy, (value, 0, 0, 255))
        g, canvas = cmp.recover(flipped, region(1.07, 1.07, 1.86, 1.86, 1.07, 2.07), 4, 5)
        self.assertEqual(g["margins"], [1, 2, 1, 1])
        self.assertEqual(g["alpha_bounds"], (1, 1, 3, 3))
        self.assertEqual(canvas.getpixel((1, 1)), (1, 0, 0, 255))
        raw = bytes(c for v in (1, 2, 3, 4) for c in (v, 0, 0, 255))
        self.assertEqual(g["rgba_sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(g["pixel"], ir.pixel_hash(canvas.crop((1, 1, 3, 3))))
        moved, _ = cmp.recover(flipped, region(1, 1), 4, 5)
        self.assertEqual(g["pixel"], moved["pixel"])
        self.assertNotEqual(g["canvas_sha256"], moved["canvas_sha256"])

    def test_rotation_applies_only_to_restored_canvas(self):
        flipped = Image.new("RGBA", (3, 2))
        flipped.putpixel((0, 0), (255, 255, 255, 255))
        plain, _ = cmp.recover(flipped, region(w=3), 3, 2)
        rotated, canvas = cmp.recover(flipped, region(w=3, rotation=4), 2, 3)
        self.assertEqual(rotated["rgba_sha256"], plain["rgba_sha256"])
        self.assertEqual(canvas.size, (2, 3))
        self.assertEqual(canvas.getbbox(), (1, 2, 2, 3))
        self.assertNotEqual(rotated["pixel"], plain["pixel"])

    def test_invalid_geometry_cannot_be_clipped(self):
        for rd in [
            region(x=-1),
            region(ox=1),
            region(oy=1),
            region(rotation=5),
            region(h=3),
            dict(region(), downscaleMultiplier=0.5),
        ]:
            with self.subTest(rd=rd), self.assertRaises(ValueError):
                cmp.geometry(rd, 2, 2, 2, 2)

    def test_builtin_without_multiplier_and_ambiguous_selectors(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory)
            (out / "images").mkdir()
            entries = []
            variants = {}
            for tag, width, color in [("old", 3, "red"), ("builtin", 2, "yellow"), ("new", 2, "yellow")]:
                pic = Image.new("RGBA", (width, 1), color)
                pic.save(out / (tag + ".png"))
                variants[tag] = {
                    "item": dict(
                        name="item",
                        texture=tag,
                        tw=8,
                        th=8,
                        width=width,
                        height=1,
                        file=tag + ".png",
                        canvas_sha256=cmp.canvas_hash(pic),
                        margins=[0, 0, 0, 0],
                    )
                }
                if tag == "new":
                    continue
                data = (out / (tag + ".png")).read_bytes()
                digest = ir.sha(data)
                file = "images/" + digest + ".png"
                (out / file).write_bytes(data)
                entries.append(
                    dict(
                        name="item",
                        id=tag,
                        kind="sprite",
                        width=width,
                        height=1,
                        ko=tag,
                        sha256=digest,
                        file=file,
                        source_textures=[dict(name=tag, width=8, height=8)],
                    )
                )

            def result():
                ir.write(out / "catalog.json", dict(entries=entries))
                return cmp.compare(**variants, catalog=out / "catalog.json", approvals={}, out=out)[0]

            self.assertEqual(result()["id"], "builtin")
            self.assertEqual(result()["decision"], "exact")
            entries.append(dict(entries[-1], id="other"))
            self.assertEqual(result()["decision"], "exclude")


class AtlasReviewTests(unittest.TestCase):
    def test_stale_or_incompatible_review_cannot_approve(self):
        old = dict(name="price", width=160, height=60, canvas_sha256="old", asset_path="a")
        new = dict(old, canvas_sha256="new")
        review = dict(origin="old", source="old", target="new", approved_png="ko", decision="same_design")

        def check(row, proof=review):
            return cmp.relation(old, row, "old", proof, dict(sha256="ko"))

        self.assertEqual(check(new), "same_design")
        self.assertEqual(check(dict(new, canvas_sha256="other")), "review")
        self.assertEqual(check(new, dict(review, approved_png="changed")), "review")
        self.assertEqual(check(new, dict(review, decision="exact")), "review")
        self.assertEqual(check(new, None), "review")
        self.assertEqual(check(dict(old, asset_path="b")), "exclude")
        self.assertEqual(check(dict(new, error="missing rectangle")), "exclude")
        self.assertEqual(check(dict(new, width=159)), "exclude")
        self.assertEqual(check(old), "exact")
        self.assertEqual(check(new, dict(review, decision="exclude")), "exclude")
