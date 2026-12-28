"""Finish a tested local build. Never contact a remote or install the game plugin."""
import argparse
import hashlib
import json
import re
import shutil
import sys
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from ui_font_corpus import build
from setup_package import compile_setup, loader_files
from release_sources import verified_sources, write_sources

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'plugin'
DIST = ROOT / 'dist'


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def assets():
    folder = PLUGIN / 'Fonts'
    hashes = json.loads((folder / 'bundles.json').read_bytes())
    if set(hashes) != {'maple-bold-ui.bundle', 'rhr-bold-ui.bundle', 'rhr-medium-novel.bundle', 'rhr-bold-novel.bundle'}:
        raise ValueError('Unexpected font selection')
    if hashlib.sha256(build(ROOT).encode()).hexdigest() != (folder / 'corpus.sha256').read_text().strip():
        raise ValueError('TMP corpus changed. Check both static atlases before release.')
    for name, digest in hashes.items():
        bundle = folder / 'Runtime' / name
        if sha(bundle) != digest:
            raise ValueError('Font mismatch: ' + name)
        yield bundle, 'fonts/' + name
        if name.endswith('-ui.bundle'):
            metrics = bundle.with_suffix('.bundle.metrics.json')
            data = json.loads(metrics.read_bytes())
            if data['bundle_sha256'] != digest or data['point_size'] <= 0 or data['asset'] != ('Maple' if name.startswith('maple') else 'RHR'):
                raise ValueError('Invalid metrics: ' + name)
            yield metrics, 'fonts/' + metrics.name
    yield ROOT / 'LICENSE', 'THIRD_PARTY/LICENSE'
    for name in ('GCMod-upstream-LICENSE', 'Maple-notice.txt', 'RHR-OFL.txt', 'README.md'):
        path = PLUGIN / 'THIRD_PARTY' / name
        if not path.stat().st_size:
            raise ValueError('Empty attribution: ' + name)
        yield path, 'THIRD_PARTY/' + name


def release_version():
    version = ET.parse(PLUGIN / 'MonmusuMod/MonmusuMod.csproj').findtext('.//Version')
    core = ET.parse(PLUGIN / 'MonmusuMod.Core/MonmusuMod.Core.csproj').findtext('.//Version')
    readme = (PLUGIN / 'README_KO.md').read_text('utf8')
    if (not version or not re.fullmatch(r'\d+\.\d+\.\d+', version) or core != version or
            f'const string PluginVersion = "{version}"' not in (PLUGIN / 'MonmusuMod/Plugin.cs').read_text('utf8') or
            not re.search(rf'(?m)\bMonmusuMod {re.escape(version)}\.', readme) or f'MonmusuMod-{version}.zip' not in readme):
        raise ValueError('Version mismatch in plugin, Core or README_KO.md')
    notice = (PLUGIN / 'Setup/NOTICE.txt').read_text('utf8')
    pin = json.loads((PLUGIN / 'Setup/loader.json').read_bytes())['BepInEx.zip']['sha256']
    common = (PLUGIN / 'Install.Common.ps1').read_text('utf-8-sig')
    if not notice.startswith(f'MonmusuMod {version} ') or f"(Get-ModDigest $Archive) -ne '{pin}'" not in common:
        raise ValueError('Setup NOTICE version or loader SHA-256 mismatch')
    return version


def publish_local(pairs, previous):
    moved = []
    try:
        for _, dest in pairs:
            if dest.exists():
                previous.mkdir(exist_ok=True)
                saved = previous / dest.name
                dest.rename(saved)
                moved.append((saved, dest))
        for src, dest in pairs:
            src.rename(dest)
            moved.append((dest, src))
    except Exception as exc:
        for src, dest in reversed(moved):
            try:
                src.rename(dest)
            except OSError as error:
                exc.add_note(f'Recovery needed: {src} -> {dest}: {error}')
        raise


def check_binaries(stage):
    # Setup.exe is built after this check. The upstream loader stays in its pinned ZIP.
    for path in stage.rglob('*'):
        name = path.relative_to(stage).as_posix()
        if path.suffix.lower() in {'.exe', '.dll'} and name not in (
                'payload/MonmusuMod.dll', 'payload/MonmusuMod.Core.dll'):
            raise ValueError(f'Unexpected executable in staging directory: {name}')


def finish(stage, published):
    stage = stage.resolve()
    if stage.parent != DIST or not stage.name.startswith('.build-'):
        raise ValueError('Expected a new dist/.build-* directory')
    plugin = stage / 'payload'
    version = release_version()
    for name in ('MonmusuMod.dll', 'MonmusuMod.Core.dll'):
        data = (plugin / name).read_bytes()
        if not data or b'.pdb' in data.lower() or str(ROOT).encode() in data:
            raise ValueError(f'Empty or non-release DLL: {name}')
    for src, rel in assets():
        (plugin / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, plugin / rel)
    for name in ('Install.ps1', 'Restore.ps1', 'Install.Common.ps1', 'README_KO.md'):
        shutil.copyfile(PLUGIN / name, stage / name)
    manifest = plugin / 'data/manifest.json'
    doc = json.loads(manifest.read_bytes())
    images = doc['artwork_v2']['image_files']
    covered = doc['scenarios'] + images + [doc['artwork_v2']['images']] + [doc[k] for k in ('names','ui','master','master_bindings')]
    for src, rel in loader_files():
        (stage / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, stage / rel)
    write_sources(stage / 'notices', version)
    files = {f.relative_to(stage).as_posix(): sha(f) for f in sorted(stage.rglob('*')) if f.is_file() and f.relative_to(stage).parts[0] != 'notices'}
    check_binaries(stage)
    for item in covered:
        if files['payload/data/' + item['path']] != item['sha256']:
            raise ValueError(item['path'])
    report = dict(status='BUILT_STATIC_ONLY', version=version, published_input=published,
                  core_tests='PASSED', image_tests='PASSED', game_execution='NOT_RUN',
                  scenarios=len(doc['scenarios']), pngs=len(images), manifest_sha256=sha(manifest), sha256=files)
    (stage / 'BUILD.json').write_text(json.dumps(report, indent=2) + '\n', 'utf8', newline='\n')
    compile_setup(stage, version)
    files = {**files, 'Setup.exe': sha(stage / 'Setup.exe')}
    files.update({p.relative_to(stage).as_posix(): sha(p) for p in (stage / 'notices').rglob('*') if p.is_file()})
    package = DIST / f'MonmusuMod-{version}.zip'
    tmp = stage.with_name(stage.name + '.zip')
    sums = stage.with_name(stage.name + '.sha256')
    try:
        with ZipFile(tmp, 'x') as archive:
            for name in [*files, 'BUILD.json']:
                archive.write(stage / name, name, ZIP_STORED if name.endswith('.png') else ZIP_DEFLATED, compresslevel=1)
        with ZipFile(tmp) as archive:
            for name, digest in {**files, 'BUILD.json': sha(stage / 'BUILD.json')}.items():
                if hashlib.sha256(archive.read(name)).hexdigest() != digest:
                    raise ValueError('ZIP mismatch: ' + name)
        digest = sha(tmp)
        sums.write_text(f'{digest}  {package.name}\n', encoding='ascii', newline='\n')
        publish_local([(stage, DIST / 'MonmusuMod'), (tmp, package), (sums, DIST / 'SHA256SUMS')],
                      DIST / ('.previous-' + uuid.uuid4().hex))
    finally:
        for path in (tmp, sums):
            try:
                path.unlink(missing_ok=True)
            except OSError as error:
                print(f'Temporary file retained: {error}', file=sys.stderr)
    try:
        print(package, digest, 'files', len(files) + 1, flush=True)
    except (OSError, UnicodeError, ValueError):
        # Output is optional after a successful handoff. Avoid a second flush at exit.
        sys.stdout = None


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', type=Path)
    parser.add_argument('--published', action='store_true')
    parser.add_argument('--check-loader', action='store_true', help='Verify local loader dependencies without downloads')
    args = parser.parse_args()
    if args.check_loader:
        list(loader_files())
    if args.stage:
        finish(args.stage, args.published)
    else:
        print('Verified version, font and attribution files:', release_version(), len(list(assets())))
        print('Verified release sources:', len(verified_sources()))
