"""Finish a tested local build. Never contact a remote or install the game plugin."""
import argparse
import hashlib
import json
import io
import os
import re
import shutil
import stat
import sys
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile

from ui_font_corpus import build
from setup_package import compile_setup, loader_files
from release_sources import git_state, verified_sources, write_sources

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / 'plugin'
DIST = ROOT / 'dist'


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def plain_path(path, info=None):
    if info is None:
        info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f'Linked or reparse path: {path}')
    return info


def previous_inventory(root):
    plain_path(root)
    inventory = {}
    pending = [root]
    while pending:
        with os.scandir(pending.pop()) as entries:
            for entry in entries:
                path = Path(entry.path)
                info = plain_path(path, entry.stat(follow_symlinks=False))
                key = path.relative_to(root).as_posix()
                if stat.S_ISDIR(info.st_mode):
                    pending.append(path)
                    key += '/'
                elif not stat.S_ISREG(info.st_mode):
                    raise ValueError(f'Unexpected entry: {key}')
                inventory[key] = (info.st_size, info.st_mtime_ns)
    return inventory


def previous_copy(folder):
    """Require a byte-identical ZIP outside the tree, including all extra files."""
    root = folder / 'MonmusuMod'
    for path in (folder, root, root / 'BUILD.json'):
        plain_path(path)
    metadata = json.loads((root / 'BUILD.json').read_bytes())
    version = metadata.get('version') if isinstance(metadata, dict) else None
    if not isinstance(version, str) or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version):
        raise ValueError('Missing release version')
    package = folder / f'MonmusuMod-{version}.zip'
    if not package.exists():
        package = DIST / package.name
    original = plain_path(package)
    inventory = previous_inventory(root)
    with ZipFile(package) as archive:
        names = set(archive.namelist())
        if len(names) != len(archive.infolist()):
            raise ValueError('Duplicate ZIP member')
        dirs = {part.as_posix() + '/' for name in names for part in Path(name).parents if part != Path('.')}
        if inventory.keys() != names | dirs:
            raise ValueError('Extra or missing files or directories')
        size = 0
        for entry in archive.infolist():
            key = entry.filename
            if entry.is_dir() or inventory[key][0] != entry.file_size:
                raise ValueError(f'Invalid file: {key}')
            with archive.open(entry) as stream:
                if hashlib.file_digest(stream, 'sha256').hexdigest() != sha(root / key):
                    raise ValueError(f'Content mismatch: {key}')
            size += entry.file_size
    latest = plain_path(package)
    if (original.st_size, original.st_mtime_ns) != (latest.st_size, latest.st_mtime_ns) or previous_inventory(root) != inventory:
        raise ValueError('Build changed during verification')
    return package, size


def previous_builds(keep=2, prune=False):
    """Keep ZIPs, checksums and unknown directories even on explicit cleanup."""
    if keep < 0:
        raise ValueError('keep must be nonnegative')
    if DIST.resolve() != DIST.absolute():
        raise ValueError('Redirected dist')
    plain_path(DIST)
    folders = []
    for folder in DIST.iterdir():
        if not re.fullmatch(r'\.previous-[0-9a-f]{32}', folder.name):
            continue
        try:
            stamp = plain_path(folder).st_mtime_ns
            if (folder / 'MonmusuMod').is_dir():
                folders.append((stamp, folder))
        except (ValueError, OSError) as error:
            print('SKIP', folder, error)
    for i, (_, folder) in enumerate(sorted(folders, reverse=True)):
        root = folder / 'MonmusuMod'
        if i < keep:
            print('KEEP', root)
            continue
        try:
            package, size = previous_copy(folder)
            if root.resolve(strict=True) != DIST / folder.name / 'MonmusuMod':
                raise ValueError('Redirected build')
        except (OSError, ValueError, BadZipFile, RuntimeError) as error:
            print('SKIP', root, error)
            continue
        if prune:
            shutil.rmtree(root)
        print('PRUNED' if prune else 'CANDIDATE', size, root, 'ZIP', package, flush=True)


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
    changelog = (ROOT / 'CHANGELOG.md').read_text('utf8')
    if not re.search(rf'(?m)^## (?:{re.escape(version)}(?=\s|$)|\[{re.escape(version)}\]\()', changelog):
        raise ValueError('Missing version heading in CHANGELOG.md')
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


def verify_release(package):
    """Offline check against the final clean checkout, before uploading."""
    state = git_state()
    if state['git_dirty']:
        raise ValueError('Verify the release from a clean checkout')
    version = release_version()
    if package.name != f'MonmusuMod-{version}.zip' or (
            package.with_name('SHA256SUMS').read_text('ascii').split() != [sha(package), package.name]):
        raise ValueError('Release ZIP name or checksum mismatch')
    with ZipFile(package) as archive:
        report = json.loads(archive.read('BUILD.json'))
        source = archive.read('notices/MonmusuMod-source.zip')
        manifest = archive.read('payload/data/manifest.json')
    if (report.get('git_dirty') is not False or report.get('git_commit') != state['git_commit']
            or report.get('version') != version or report.get('published_input') is not True
            or report.get('source_archive_sha256') != hashlib.sha256(source).hexdigest()
            or manifest != (ROOT / 'translations/ko/manifest.json').read_bytes()):
        raise ValueError('Release provenance mismatch')
    with ZipFile(io.BytesIO(source)) as archive:
        names = verified_sources()
        if archive.namelist() != names or any(archive.read(n) != (ROOT / n).read_bytes() for n in names):
            raise ValueError('Source differs from release checkout')
    print('Verified release', version, state['git_commit'])


def check_readme_counts(data, manifest, readme):
    def read(entry):
        return json.loads((data / entry['path']).read_bytes())

    scenarios = manifest['scenarios']
    rows = holds = 0
    for entry in scenarios:
        lines = read(entry)['rows']
        rows += len(lines)
        holds += sum(bool(row['hold']) for row in lines)
    art = manifest['artwork_v2']
    pairs = sum(len(pairs) for fields in read(manifest['master']).values() for pairs in fields.values())
    summary = (f"{len(scenarios):,}장면·{rows:,}행(HOLD {holds:,}행), Names {len(read(manifest['names'])):,}건, "
               f"UI {len(read(manifest['ui'])):,}건, Master 번역 키 {pairs:,}건, "
               f"이미지 규칙 {len(read(art['images'])['entries']):,}개(PNG {len(art['image_files']):,}개)")
    if summary not in readme:
        raise ValueError(f'Update plugin/README_KO.md before release. Expected {summary}')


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
    if published:
        check_readme_counts(manifest.parent, doc, (stage / 'README_KO.md').read_text('utf8'))
    images = doc['artwork_v2']['image_files']
    covered = doc['scenarios'] + images + [doc['artwork_v2']['images']] + [doc[k] for k in ('names','ui','master','master_bindings')]
    for src, rel in loader_files():
        (stage / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, stage / rel)
    state = git_state()
    if state['git_dirty']:
        print('WARNING: uncommitted local candidate. Rebuild from the clean release commit before upload.', file=sys.stderr)
    write_sources(stage / 'notices', version)
    files = {f.relative_to(stage).as_posix(): sha(f) for f in sorted(stage.rglob('*')) if f.is_file() and f.relative_to(stage).parts[0] != 'notices'}
    check_binaries(stage)
    for item in covered:
        if files['payload/data/' + item['path']] != item['sha256']:
            raise ValueError(item['path'])
    report = dict(status='BUILT_STATIC_ONLY', version=version, published_input=published,
                  source_archive_sha256=sha(stage / 'notices/MonmusuMod-source.zip'), **state,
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
    parser.add_argument('--verify-release', type=Path, metavar='ZIP')
    parser.add_argument('--stage', type=Path)
    parser.add_argument('--published', action='store_true')
    parser.add_argument('--check-loader', action='store_true', help='Verify local loader dependencies without downloads')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--list-previous', action='store_true', help='List verified redundant unpacked builds')
    mode.add_argument('--prune-previous', action='store_true', help='Remove only verified redundant unpacked builds')
    parser.add_argument('--keep', type=int, help='Newest unpacked previous builds to keep (default 2)')
    args = parser.parse_args()
    if args.verify_release:
        if args.stage or args.published or args.check_loader or args.list_previous or args.prune_previous or args.keep is not None:
            parser.error('Use --verify-release separately')
        verify_release(args.verify_release)
        sys.exit(0)
    if args.list_previous or args.prune_previous:
        if args.stage or args.published or args.check_loader:
            parser.error('Use previous build maintenance separately')
        previous_builds(2 if args.keep is None else args.keep, args.prune_previous)
        sys.exit(0)
    if args.keep is not None:
        parser.error('--keep requires --list-previous or --prune-previous')
    if args.check_loader:
        list(loader_files())
    if args.stage:
        finish(args.stage, args.published)
    else:
        print('Verified version, font and attribution files:', release_version(), len(list(assets())))
        print('Verified release sources:', len(verified_sources()))
