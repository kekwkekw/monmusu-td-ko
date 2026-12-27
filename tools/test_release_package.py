"""Exercise local release handoff without game files, credentials or any network."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import release_package as release


class ReleaseTests(unittest.TestCase):
    def test_version(self):
        self.assertTrue(release.release_version())
        with patch.object(Path, 'read_text', return_value='x\ny\nMonmusuMod 0.0.0.'):
            with self.assertRaises(ValueError):
                release.release_version()

    def test_handoff(self):
        for fail_at in range(7):
            with self.subTest(fail_at=fail_at), TemporaryDirectory() as temp:
                root = Path(temp)
                pairs = [(root / ('new-' + name), root / name) for name in ('payload', 'mod.zip', 'SHA256SUMS')]
                for src, dest in pairs:
                    src.write_text('new')
                    dest.write_text('old')
                rename = Path.rename
                count = 0

                def move(src, dest):
                    nonlocal count
                    count += 1
                    if count == fail_at:
                        raise PermissionError('locked fixture')
                    return rename(src, dest)

                backup = root / 'previous'
                with patch.object(Path, 'rename', move):
                    if fail_at:
                        with self.assertRaises(PermissionError):
                            release.publish_local(pairs, backup)
                    else:
                        release.publish_local(pairs, backup)
                for src, dest in pairs:
                    if fail_at:
                        self.assertEqual((src.read_text(), dest.read_text()), ('new', 'old'))
                    else:
                        self.assertEqual((dest.read_text(), (backup / dest.name).read_text()), ('new', 'old'))
