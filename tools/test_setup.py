"""Windows integration checks with the pinned loader or a CI-only test archive and a synthetic game."""
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
import zipfile

from setup_package import DEPS, ROOT, compile_setup, digest
from release_package import release_version


@unittest.skipUnless(os.name == 'nt', 'Windows installer')
class SetupTests(unittest.TestCase):
    def setUp(self):
        DEPS.parent.mkdir(parents=True, exist_ok=True)
        temp = TemporaryDirectory(dir=DEPS.parent)
        self.addCleanup(temp.cleanup)
        self.game = Path(temp.name) / '게임 [테스트]'
        self.game.mkdir()
        (self.game / 'monster_musume_tdx.exe').touch()
        self.bep = self.game / 'BepInEx'
        self.cfg = self.bep / 'config/kekwkekw.monmusu.ko.cfg'
        self.receipt = self.bep / 'plugins/MonmusuMod/installation.id'
        stage = self.game.parent / '설치'
        (stage / 'loader').mkdir(parents=True)
        self.setup = stage / 'Setup.exe'
        self.pe = (Path(os.environ['SystemRoot'])/'System32/where.exe').read_bytes()
        self.loader = stage / 'loader/BepInEx.zip'
        for name in ['Install.ps1','Restore.ps1','Install.Common.ps1','README_KO.md']:
            shutil.copyfile(ROOT / 'plugin' / name, stage / name)
        if (DEPS / 'BepInEx.zip').is_file() and not os.environ.get('MONMUSU_MOCK_LOADER'):
            shutil.copyfile(DEPS / 'BepInEx.zip', self.loader)
        else:
            # Keep CI offline. Only the disposable fixture gets the test archive pin.
            with zipfile.ZipFile(self.loader, 'w') as z:
                z.writestr('doorstop_config.ini', '[General]\nenabled = true\ntarget_assembly=BepInEx/core/BepInEx.Unity.IL2CPP.dll\n'
                           '[Il2Cpp]\ncoreclr_path=dotnet/coreclr.dll\ncorlib_dir=dotnet\n')
                for name in ['winhttp.dll','.doorstop_version','BepInEx/core/BepInEx.Core.dll',
                             'BepInEx/core/BepInEx.Core.xml',
                             'BepInEx/core/BepInEx.Unity.IL2CPP.dll','dotnet/System.Private.CoreLib.dll',
                             'dotnet/coreclr.dll','dotnet/Microsoft.Extensions.DependencyInjection.Abstractions.dll']:
                    z.writestr(name, self.pe)
            pin = json.loads((ROOT/'plugin/Setup/loader.json').read_bytes())['BepInEx.zip']['sha256']
            script = stage/'Install.Common.ps1'
            script.write_bytes(script.read_bytes().replace(pin.encode(), digest(self.loader).encode()))
        for name in ['MonmusuMod.dll','MonmusuMod.Core.dll','data/manifest.json',
                     'data/images.json','fonts/rhr-medium-novel.bundle','fonts/rhr-bold-ui.bundle',
                     'fonts/rhr-bold-novel.bundle','fonts/maple-bold-ui.bundle',
                     'fonts/rhr-bold-ui.bundle.metrics.json','fonts/maple-bold-ui.bundle.metrics.json']:
            item = stage / 'payload' / name
            item.parent.mkdir(parents=True, exist_ok=True)
            item.write_bytes(b'test')
        files = {p.relative_to(stage).as_posix(): digest(p) for p in stage.rglob('*') if p.is_file()}
        version = release_version()
        (stage / 'BUILD.json').write_text(json.dumps(dict(version=version, sha256=files,
            manifest_sha256=files['payload/data/manifest.json'])), encoding='utf8')
        compile_setup(stage, version)

    def invoke(self, verb, fail=False):
        proc = subprocess.run([self.setup, verb, self.game], capture_output=True,
                              text=True, encoding='utf8', timeout=90)
        if fail:
            self.assertNotEqual(proc.returncode, 0, proc.stdout)
            return proc.stderr
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_full_update_restore(self):
        self.assertEqual(self.invoke('plan')['loader'], 'new')
        original = self.invoke('apply')
        self.assertEqual(original['loader'], 'new')
        self.assertTrue((self.bep / 'core/BepInEx.Unity.IL2CPP.dll').is_file())
        self.cfg.write_bytes(self.cfg.read_bytes() + b'\r\n[Personal]\r\nPreferred = 1\r\n')
        saved = digest(self.cfg)
        self.assertEqual(self.invoke('apply')['loader'], 'existing')
        self.assertIn('Preferred = 1', self.cfg.read_text('utf8'))
        self.assertFalse(self.invoke('restore')['loader_removed'])
        self.assertEqual(self.receipt.read_text(), original['id'])
        self.assertEqual(digest(self.cfg), saved)
        self.assertTrue(self.invoke('restore')['loader_removed'])
        self.assertEqual(self.invoke('plan')['loader'], 'new')
        self.assertFalse(self.receipt.exists())
        self.assertFalse((self.game / 'winhttp.dll').exists())

    def test_legacy_empty_owner_and_version_marker(self):
        original = self.invoke('apply')
        update = self.invoke('apply')
        log = Path(update['backup'])/'install.json'
        meta = json.loads(log.read_bytes())
        meta['loader_origin'] = {}
        log.write_text(json.dumps(meta), encoding='utf8')
        prior = log.read_bytes()
        marker = self.game/'.doorstop_version'
        saved = marker.read_bytes()
        marker.write_bytes(b'')
        self.assertEqual(self.invoke('plan')['loader'], 'repair')
        result = self.invoke('repair')
        self.assertEqual(result['loader_origin'], original['id'])
        self.assertEqual((Path(result['backup'])/marker.name).read_bytes(), b'')
        self.assertEqual(marker.read_bytes(), saved)
        self.assertEqual(prior, log.read_bytes())
        marker.write_bytes(b'custom')
        (self.game/'winhttp.dll').write_bytes(b'')
        self.assertIn('.doorstop_version', self.invoke('repair', fail=True))
        self.assertEqual(marker.read_bytes(), b'custom')

    def test_repair_across_updates(self):
        original = self.invoke('apply')
        update = self.invoke('apply')
        # A pre-origin update still links back via previous/installation.id.
        log = Path(update['backup'])/'install.json'
        meta = json.loads(log.read_bytes())
        self.assertIsNone(meta['loader'])
        self.assertEqual(meta.pop('loader_origin'), original['id'])
        log.write_text(json.dumps(meta), encoding='utf8')
        last = self.invoke('apply')
        settings = self.cfg.read_bytes()
        for name in ['winhttp.dll','doorstop_config.ini','dotnet/coreclr.dll','dotnet']:
            item = self.game/name
            item.rename(self.game.parent/('missing-'+item.name))
            self.assertEqual(self.invoke('plan')['loader'], 'repair')
            self.assertIn('복구', self.invoke('apply', fail=True))
            self.assertEqual(self.invoke('repair')['loader_origin'], original['id'])
            self.assertTrue(item.exists())
        ini = self.game/'doorstop_config.ini'
        ini.write_bytes(ini.read_bytes().replace(b'enabled = true', b'enabled = false'))
        disabled = ini.read_bytes()
        repair = self.invoke('repair')
        self.assertEqual((Path(repair['backup'])/ini.name).read_bytes(), disabled)
        self.assertEqual(self.receipt.read_text(), last['id'])
        self.assertEqual(self.cfg.read_bytes(), settings)
        for prev in [update, original]:
            self.assertFalse(self.invoke('restore')['loader_removed'])
            self.assertEqual(self.receipt.read_text(), prev['id'])
            self.assertEqual(self.invoke('plan')['loader'], 'existing')
        self.assertTrue(self.invoke('restore')['loader_removed'])

    def test_damaged_restore_and_reinstall(self):
        self.invoke('apply')
        (self.game/'winhttp.dll').rename(self.game.parent/'missing')
        self.assertTrue(self.invoke('restore')['loader_removed'])
        self.assertEqual(self.invoke('apply')['loader'], 'new')

    def test_embedded_only_and_custom_ini(self):
        for script in self.setup.parent.glob('*.ps1'):
            script.rename(script.with_suffix('.unused'))
        self.invoke('apply')
        ini = self.game/'doorstop_config.ini'
        custom = ini.read_bytes()+b'\r\n; custom setting\r\n'
        ini.write_bytes(custom)
        core = self.game/'dotnet/coreclr.dll'
        original = digest(core)
        for broken in [b'', b'MZ'+bytes(256), self.pe[:-512]]:
            core.write_bytes(broken)
            self.assertEqual(self.invoke('plan')['loader'], 'repair')
            self.assertEqual(self.invoke('repair')['files'], 1)
            self.assertEqual(ini.read_bytes(), custom)
            self.assertEqual(digest(core), original)
        self.invoke('apply')
        self.invoke('restore')
        self.assertFalse(self.invoke('restore')['loader_removed'])
        self.assertEqual(ini.read_bytes(), custom)

    def test_loader_diagnostics_and_metadata(self):
        original = self.invoke('apply')
        log = Path(original['backup'])/'install.json'
        before = log.read_bytes()
        meta = json.loads(before)
        (self.game/'winhttp.dll').unlink()
        for directory in ('plugins','patchers'):
            for name in ('desktop.ini','Thumbs.db'):
                f = self.bep/directory/name
                f.parent.mkdir(exist_ok=True)
                f.mkdir()
                self.assertIn(name, self.invoke('plan', fail=True))
                f.rmdir()
                f.write_bytes(b'metadata')
                plan = self.invoke('plan')
                self.assertEqual(plan['loader'], 'repair')
                self.assertIn('winhttp.dll', plan['reason'])
        meta['loader']['winhttp.dll'] = '0'*64
        for version, expected in [('0.9.9','ZIP (MonmusuMod 0.9.9)으로'), (None,'ZIP으로')]:
            meta['version'] = version
            log.write_text(json.dumps(meta), encoding='utf8')
            self.assertIn(expected, self.invoke('repair', fail=True))
        log.write_bytes(before)
        self.assertEqual(self.invoke('repair')['files'], 1)
        self.assertTrue(self.invoke('restore')['loader_removed'])
        for directory in ('plugins','patchers'):
            for name in ('desktop.ini','Thumbs.db'):
                self.assertEqual((self.bep/directory/name).read_bytes(), b'metadata')

    def test_optional_docs_and_shared_loader(self):
        self.invoke('apply')
        doc = self.bep/'core/BepInEx.Core.xml'
        doc.rename(self.game.parent/doc.name)
        self.assertEqual(self.invoke('plan')['loader'], 'existing')
        note = self.bep/'plugins/README (AutoTranslator).md'
        note.write_bytes(b'guide')
        self.assertEqual(self.invoke('apply')['loader'], 'existing')
        (self.game/'dotnet/coreclr.dll').write_bytes(b'')
        self.assertEqual(self.invoke('plan')['loader'], 'repair')
        for entry in ['plugins/README.md', 'plugins/Other.dll', 'patchers/README.md', 'plugins/Other.exe']:
            path = self.bep/entry
            path.parent.mkdir(exist_ok=True)
            if entry == 'plugins/README.md':
                path.mkdir()
            else:
                path.touch()
            self.assertIn('덮어쓰지', self.invoke('plan', fail=True))
            path.rename(self.game.parent/entry.replace('/', '-'))
        self.invoke('repair')
        self.assertEqual(self.invoke('plan')['loader'], 'existing')
        self.invoke('restore')
        self.assertTrue(self.invoke('restore')['loader_removed'])
        self.assertEqual(note.read_bytes(), b'guide')

    def test_changed_loader(self):
        self.invoke('apply')
        (self.game/'winhttp.dll').rename(self.game/'version.dll')
        self.assertEqual(self.invoke('apply')['loader'], 'existing')
        (self.game/'version.dll').rename(self.game/'winhttp.dll')
        dll = self.bep/'core/BepInEx.Core.dll'
        changed = dll.read_bytes()+b'build'
        dll.write_bytes(changed)
        self.assertEqual(self.invoke('apply')['loader'], 'existing')
        self.assertEqual(dll.read_bytes(), changed)
        (self.game/'dotnet/coreclr.dll').write_bytes(b'')
        self.assertIn('덮어쓰지',self.invoke('repair',fail=True))

    def test_external_runtime(self):
        (self.game/'winhttp.dll').write_bytes(self.pe)
        for name in ['BepInEx/core/BepInEx.Core.dll','BepInEx/core/BepInEx.Unity.IL2CPP.dll',
                     'custom/coreclr.dll','custom/System.Private.CoreLib.dll']:
            f = self.game/name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(self.pe)
        ini = self.game/'doorstop_config.ini'
        ini.write_text('[General]\nenabled=true\ntarget_assembly=BepInEx/core/BepInEx.Unity.IL2CPP.dll\n'
                       '[Il2Cpp]\ncoreclr_path=custom/coreclr.dll\ncorlib_dir=custom\n')
        self.assertEqual(self.invoke('apply')['loader'], 'existing')
        ini.write_text('[Il2Cpp]\ncorlib_dir=custom\n[General]\ntarget_assembly=custom/coreclr.dll\n')
        self.assertIn('coreclr_path', self.invoke('repair', fail=True))
        self.assertFalse(self.invoke('restore')['loader_removed'])
        self.assertEqual((self.game/'winhttp.dll').read_bytes(), self.pe)

    def test_boundaries(self):
        for length in [134,135,139,140,150,151,155,185]:
            with self.subTest(length=length):
                base = self.game.parent
                self.game = base/('g'*(length-len(str(base))-1))
                self.game.mkdir()
                (self.game/'monster_musume_tdx.exe').touch()
                self.assertEqual(self.invoke('apply')['loader'], 'new')
                if length == 185:
                    self.assertEqual(self.invoke('apply')['loader'], 'existing')
                    self.assertFalse(self.invoke('restore')['loader_removed'])
                self.assertTrue(self.invoke('restore')['loader_removed'])
                self.assertFalse(list(self.game.glob('.ml-*')))
                print('Setup.exe path',length,'OK', flush=True)

    def test_unpacked(self):
        self.setup = Path(shutil.copyfile(self.setup, self.game.parent/'Setup.exe'))
        self.assertIn('압축 해제', self.invoke('apply', fail=True))

    def test_repair_failure_rollback(self):
        self.invoke('apply')
        proxy = self.game/'winhttp.dll'
        core = self.game/'dotnet/coreclr.dll'
        core.write_bytes(b'old-core')
        proxy.write_bytes(b'old-proxy')
        with proxy.open('rb'):
            self.assertIn('잠금', self.invoke('repair', fail=True))
        self.assertEqual(core.read_bytes(), b'old-core')
        self.assertEqual(proxy.read_bytes(), b'old-proxy')
        self.assertEqual(self.invoke('repair')['files'], 2)
        self.assertTrue(self.invoke('restore')['loader_removed'])

    def test_shared_loader(self):
        self.invoke('apply')
        other = self.bep / 'plugins/Other.dll'
        other.write_bytes(b'unchanged')
        (self.game/'winhttp.dll').write_bytes(b'changed')
        message = self.invoke('repair', fail=True)
        self.assertIn('공유', message)
        self.assertIn('Other.dll', message)
        self.assertFalse(self.invoke('restore')['loader_removed'])
        self.assertEqual(other.read_bytes(), b'unchanged')
        self.assertTrue((self.game / 'winhttp.dll').exists())

    def test_conflict_and_bad_package(self):
        proxy = self.game / 'winhttp.dll'
        proxy.write_bytes(b'foreign')
        self.assertIn('덮어쓰지', self.invoke('apply', fail=True))
        self.assertEqual(proxy.read_bytes(), b'foreign')
        proxy.unlink()
        self.loader.write_bytes(b'broken')
        self.assertIn('BepInEx', self.invoke('apply', fail=True))
        self.assertFalse(proxy.exists())
        self.assertFalse(self.receipt.exists())
        (self.setup.parent / 'BUILD.json').write_bytes(b'{}')
        self.assertIn('일치하지', self.invoke('apply', fail=True))


if __name__ == '__main__':
    unittest.main()
