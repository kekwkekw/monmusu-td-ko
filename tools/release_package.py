"""Finish a tested local build. Never contact a remote or install the game plugin."""
import argparse
import hashlib
import json
import shutil
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from ui_font_corpus import build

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
    for name in ('GCMod-upstream-LICENSE', 'Maple-notice.txt', 'RHR-OFL.txt', 'README.md'):
        path = PLUGIN / 'THIRD_PARTY' / name
        if not path.stat().st_size:
            raise ValueError('Empty attribution: ' + name)
        yield path, 'THIRD_PARTY/' + name


def finish(stage, published):
    stage = stage.resolve()
    if stage.parent != DIST or not stage.name.startswith('.build-'):
        raise ValueError('Expected a new dist/.build-* directory')
    plugin = stage / 'BepInEx/plugins/MonmusuMod'
    version = ET.parse(PLUGIN / 'MonmusuMod/MonmusuMod.csproj').findtext('.//Version')
    if f'const string PluginVersion = "{version}"' not in (PLUGIN / 'MonmusuMod/Plugin.cs').read_text('utf8'):
        raise ValueError('Version mismatch')
    for name in ('MonmusuMod.dll', 'MonmusuMod.Core.dll'):
        if not (plugin / name).stat().st_size:
            raise ValueError(name)
    for src, rel in assets():
        (plugin / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, plugin / rel)
    for name in ('Install.ps1', 'Restore.ps1', 'README_KO.md'):
        shutil.copyfile(PLUGIN / name, stage / name)
    manifest = plugin / 'data/manifest.json'
    doc = json.loads(manifest.read_bytes())
    images = doc['artwork_v2']['image_files']
    covered = doc['scenarios'] + images + [doc['artwork_v2']['images']] + [doc[k] for k in ('names','ui','master','master_bindings')]
    files = {f.relative_to(stage).as_posix(): sha(f) for f in sorted(stage.rglob('*')) if f.is_file()}
    for item in covered:
        if files['BepInEx/plugins/MonmusuMod/data/' + item['path']] != item['sha256']:
            raise ValueError(item['path'])
    report = dict(status='BUILT_STATIC_ONLY', version=version, published_input=published,
                  core_tests='PASSED', image_tests='PASSED', game_execution='NOT_RUN',
                  scenarios=len(doc['scenarios']), pngs=len(images), manifest_sha256=sha(manifest), sha256=files)
    (stage / 'BUILD.json').write_text(json.dumps(report, indent=2) + '\n', 'utf8', newline='\n')
    tmp = stage.with_suffix('.zip') if stage.suffix else stage.with_name(stage.name + '.zip')
    with ZipFile(tmp, 'x') as archive:
        for name in [*files, 'BUILD.json']:
            archive.write(stage / name, name, ZIP_STORED if name.endswith('.png') else ZIP_DEFLATED, compresslevel=1)
    with ZipFile(tmp) as archive:
        for name, digest in {**files, 'BUILD.json': sha(stage / 'BUILD.json')}.items():
            if hashlib.sha256(archive.read(name)).hexdigest() != digest:
                raise ValueError('ZIP mismatch: ' + name)
    previous = DIST / ('.previous-' + uuid.uuid4().hex)
    target = DIST / 'MonmusuMod'
    package = DIST / f'MonmusuMod-{version}.zip'
    moved = []
    try:
        for old in (target, package):
            if old.exists():
                previous.mkdir(exist_ok=True)
                old.rename(previous / old.name)
                moved.append((previous / old.name, old))
        stage.rename(target)
        moved.append((target, stage))
        tmp.rename(package)
    except Exception:
        for src, dest in reversed(moved):
            src.rename(dest)
        raise
    print(package, sha(package), 'files', len(files) + 1)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', type=Path)
    parser.add_argument('--published', action='store_true')
    args = parser.parse_args()
    if args.stage:
        finish(args.stage, args.published)
    else:
        print('Verified font and attribution files:', len(list(assets())))
