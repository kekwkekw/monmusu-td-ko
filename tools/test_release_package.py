"""Exercise local release handoff without game files, credentials or any network."""
from pathlib import Path
from tempfile import TemporaryDirectory
import re
from urllib.parse import unquote
import unittest
from zipfile import ZipFile
from unittest.mock import patch

import release_package as release
import release_sources
import setup_package


class ReleaseTests(unittest.TestCase):
    def test_future_release_inputs_require_tracking(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            required = {'plugin/Setup/Future.cs', 'plugin/NewProject/Sub/New.cs',
                        'plugin/Other.ps1', 'tools/update/next.py', 'tools/test_future.py'}
            for name in required | {'plugin/NewProject/obj/Auto.cs', 'plugin/NewProject/bin/Output.cs'}:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            for name in required:
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, re.escape(name)):
                    release_sources.check_coverage(root, required - {name})
            release_sources.check_coverage(root, required)

    def test_loader_preflight_is_local(self):
        with TemporaryDirectory() as tmp, patch.object(setup_package, 'DEPS', Path(tmp)), \
                patch.object(setup_package.subprocess, 'run') as run:
            (Path(tmp) / 'BepInEx.zip').write_bytes(b'wrong')
            with self.assertRaises(ValueError) as caught:
                list(setup_package.loader_files())
            for expected in ('BepInEx.zip', 'BepInEx-source.zip', 'Il2CppInterop-source.zip',
                             'UnityDoorstop-source.zip', 'setup_package.py --fetch'):
                self.assertIn(expected, str(caught.exception))
            run.assert_not_called()

    def test_public_links(self):
        root = release.ROOT
        readme = (root / 'README.md').read_text('utf8')
        prefix = 'https://github.com/kekwkekw/monmusu-td-ko/releases/download/v'
        urls = re.findall(re.escape(prefix) + r'([\d.]+)/([^\s)]+)', readme)
        self.assertTrue(urls)
        version = urls[0][0]
        self.assertCountEqual(urls, [(version, f'MonmusuMod-{version}.zip'), (version, 'SHA256SUMS')])
        self.assertIn(f'/releases/tag/v{version})', (root / 'CHANGELOG.md').read_text('utf8'))
        for page in [*root.glob('*.md'), *(root / 'docs').glob('*.md'), root / 'plugin/README_KO.md']:
            if page.name == 'HOLD_POLICY.md':
                continue
            for url in re.findall(r'\]\(([^\s)]+)\)', page.read_text('utf-8-sig')):
                path = unquote(url.split('#')[0])
                if path and '://' not in path and not path.startswith('mailto:'):
                    self.assertTrue((page.parent / path).exists(), f'{page.name}: {path}')

    def test_source_and_notices(self):
        with TemporaryDirectory() as tmp:
            notices = Path(tmp) / 'notices'
            release.write_sources(notices, release.release_version())
            license_text = (release.ROOT / 'LICENSE').read_bytes()
            self.assertIn(b'GNU AFFERO GENERAL PUBLIC LICENSE', license_text)
            self.assertIn(b'END OF TERMS AND CONDITIONS', license_text)
            self.assertEqual((notices / 'LICENSE').read_bytes(), license_text)
            payload = {name: src for src, name in release.assets()}
            self.assertEqual(payload['THIRD_PARTY/LICENSE'].read_bytes(), license_text)
            with ZipFile(notices / 'MonmusuMod-source.zip') as archive:
                self.assertIsNone(archive.testzip())
                for name in ('LICENSE', 'THIRD_PARTY.md', 'plugin/Setup/Setup.cs',
                             'plugin/Install.ps1', 'plugin/Fonts/Editor/NovelFontBuilder.cs',
                             'tools/release_sources.py', 'plugin/MonmusuMod.Core/NovelSpeakers.json'):
                    self.assertEqual(archive.read(name), (release.ROOT / name).read_bytes())
                self.assertFalse(any(n.lower().endswith(('.dll', '.exe', '.bundle', '.png'))
                                     for n in archive.namelist()))

    def test_reject_game_binary(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / 'payload'
            folder.mkdir()
            (folder / 'MonmusuMod.dll').touch()
            release.check_binaries(folder.parent)
            (folder / 'Assembly-CSharp.DLL').touch()
            with self.assertRaisesRegex(ValueError, 'Assembly-CSharp'):
                release.check_binaries(folder.parent)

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
