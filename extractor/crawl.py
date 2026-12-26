"""Acquire the full public windows_r18 asset manifest, with exact local reuse."""
import argparse
import concurrent.futures as futures
import hashlib
import http.client
import json
import re
import os
import shutil
import threading
import time
import urllib.request
from datetime import datetime, timezone
from collections import Counter
from pathlib import Path

from core import dump, json_line
from acquisition import (acquisition_lock, asset_name, check_bundle, file_identity,
                         manifest_changes, manifest_index)
from configuration import DEFAULT_CONFIG, load_config

ROOT = Path(__file__).resolve().parent
REMOTE = ROOT / 'remote'
HOST = 'assets.game-monmusu-td.net'
LOCAL = threading.local()


def refresh_manifest(remote=REMOTE):
    def fetch(url, payload=None):
        request = urllib.request.Request(url, data=json.dumps(payload).encode() if payload else None,
                                         headers={'Content-Type': 'application/json', 'User-Agent': 'MonmusuWorkspaceExtractor/1.0'})
        with urllib.request.urlopen(request, timeout=45) as response:
            return json.load(response)
    app_url = 'https://api.store.games.dmm.com/freeapp/688044'
    version_url = 'https://gapi.game-monmusu-td.net/api/asset_bundle/version'
    app = fetch(app_url)
    version = fetch(version_url, {'cvr': app['free_appinfo']['app_version_name'], 'provider': 'dmm'})
    version_id = str(version['data']['version'])
    if not re.fullmatch(r'[a-zA-Z0-9_-]+', version_id):
        raise ValueError('Unexpected asset version identifier')
    url = f'https://{HOST}/assetbundles/ver_{version_id}/windows_r18/ablist.json'
    manifest = fetch(url)
    manifest_index(manifest)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    snapshot = remote / 'manifests' / (version_id + '_' + stamp)
    snapshot.mkdir(parents=True)
    source = {'captured_utc': stamp, 'client_version': app['free_appinfo']['app_version_name'],
              'asset_version': version_id, 'base_version': manifest['baseVersion'],
              'platform': 'windows_r18', 'app_url': app_url, 'version_api': version_url,
              'manifest_url': url, 'snapshot_path': str(snapshot)}
    for name, value in [('app-info.json', app), ('version.json', version), ('manifest-source.json', source),
                        ('ablist.json', manifest)]:
        dump(snapshot / name, value)
    return snapshot


def download(asset, path, base):
    url_path = base + '/' + asset_name(asset)
    for attempt in range(5):
        try:
            conn = getattr(LOCAL, 'connection', None)
            if conn is None:
                conn = http.client.HTTPSConnection(HOST, timeout=45)
                LOCAL.connection = conn
            conn.request('GET', url_path, headers={'User-Agent': 'MonmusuWorkspaceExtractor/2.0'})
            response = conn.getresponse()
            if response.status != 200:
                raise ValueError(f'HTTP {response.status} {response.reason}')
            raw = response.read()
            content_length = response.getheader('Content-Length')
            if content_length is not None and len(raw) != int(content_length):
                raise ValueError('Truncated HTTP response')
            check_bundle(raw[:256], len(raw))
            if len(raw) != int(asset['size']):
                raise ValueError(f"Length differs from catalog: {len(raw)} vs {asset['size']}")
            temporary = path.with_suffix('.partial')
            temporary.write_bytes(raw)
            temporary.replace(path)
            return {'asset': asset, 'path': str(path), 'status': 'downloaded',
                    'bytes': len(raw), 'manifest_size': int(asset['size']),
                    'sha256': hashlib.sha256(raw).hexdigest(), 'url': 'https://' + HOST + url_path}
        except (ValueError, OSError, http.client.HTTPException) as exc:
            error = f'{type(exc).__name__}: {exc}'
            if conn:
                conn.close()
            LOCAL.connection = None
            if attempt < 4:
                time.sleep(2 ** attempt)
    return {'asset': asset, 'status': 'failed', 'error': error, 'url': 'https://' + HOST + url_path}


def acquire(task):
    asset, path, base, previous, game_file = task
    # Old receipts may point directly at an evictable Unity cache. Always materialize
    # those bytes in the crawler's own store before recording a successful result.
    expected_hash = previous.get('sha256')
    prior = Path(previous['path']) if previous.get('path') else None
    candidates = [(path, 'download_present'), (prior, 'inventory_reuse'), (game_file, 'local_reuse')]
    checked = set()
    for source, status in candidates:
        if source is None or source in checked:
            continue
        checked.add(source)
        try:
            if not source.is_file():
                continue
            size, digest = file_identity(source)
            if size != int(asset['size']):
                continue
            if expected_hash:
                if digest != expected_hash:
                    continue
            elif source != game_file:
                # Neither a receipt nor a matching Unity cache identity.
                continue
            if source != path:
                temp = path.with_suffix('.partial')
                temp.unlink(missing_ok=True)
                if source.name == path.name and source.parent.name == 'bundles':
                    try:
                        os.link(source, temp)
                    except OSError:
                        shutil.copyfile(source, temp)
                else:
                    shutil.copyfile(source, temp)
                if file_identity(temp) != (size, digest):
                    raise ValueError('Source changed during copy')
                temp.replace(path)
            return {'asset': asset, 'path': str(path), 'status': status, 'bytes': size,
                    'manifest_size': int(asset['size']), 'sha256': digest}
        except (OSError, ValueError):
            continue
    return download(asset, path, base)


def previous_files(paths):
    previous = {}
    for path in paths:
        if not path or not path.exists():
            continue
        with path.open('rb') as stream:
            for line in stream:
                if not line.strip():
                    continue
                if not line.endswith(b'\n') and path.suffix == '.partial':
                    break
                record = json.loads(line)
                asset = record.get('remote_asset') or record.get('asset')
                if asset and record.get('sha256') and record.get('path'):
                    previous[asset_name(asset)] = {'asset': asset, 'sha256': record['sha256'],
                                                   'path': record['path']}
    return previous


def run(remote, game_root, workers, *, refresh=False, observe=False, reuse_inventory=None):
    remote = remote.resolve()
    with acquisition_lock(remote):
        ablist = remote / 'ablist.json'
        old = json.loads(ablist.read_bytes()) if ablist.exists() else None
        pending = remote / 'pending.json'
        if observe or refresh or (not old and not pending.exists()):
            snapshot = refresh_manifest(remote)
        elif pending.exists():
            snapshot = Path(json.loads(pending.read_bytes())['snapshot'])
        else:
            snapshot = remote
        manifest = json.loads((snapshot / 'ablist.json').read_bytes())
        if reuse_inventory:
            prior = previous_files([reuse_inventory])
            old = {'baseVersion': manifest['baseVersion'], 'data': [r['asset'] for r in prior.values()]}
        changes = manifest_changes(old, manifest)
        summary = {k: len(v) if isinstance(v, list) else v for k, v in changes.items()}
        if snapshot != remote and not (snapshot / 'changes.json').exists():
            dump(snapshot / 'changes.json', changes)
        print(json_line({'stage': 'catalog', 'snapshot': str(snapshot), 'total': len(manifest['data']),
                         **summary}), end='', flush=True)
        if observe:
            return 0
        dump(pending, {'snapshot': str(snapshot)})
        final = remote / 'acquisition-final.jsonl'
        journal = remote / 'acquisition.jsonl'
        partial = remote / 'acquisition.jsonl.partial'
        previous = previous_files([reuse_inventory, final, journal, partial])
        dest = remote / 'bundles'
        dest.mkdir(exist_ok=True)
        base = f'/assetbundles/ver_{manifest["baseVersion"]}/windows_r18'
        cache = game_root / 'monster_musume_tdx_Data/Caches'
        tasks = []
        for asset in manifest['data']:
            name = asset_name(asset)
            prior = previous.get(name, {})
            local = cache / name[:-6] / asset['hash'] / '__data'
            if prior and prior['asset'] != asset and any(prior['asset'][k] != asset[k] for k in ('size', 'crc')):
                prior, local = {}, None
            tasks.append((asset, dest / name, base, prior, local))
        previous.clear()
        counts = Counter()
        total = mismatch = 0
        start = last = time.monotonic()
        with partial.open('w', encoding='utf-8', newline='\n') as report, \
                futures.ThreadPoolExecutor(max_workers=workers) as pool:
            for i, result in enumerate(pool.map(acquire, tasks, buffersize=workers * 8), 1):
                report.write(json_line(result))
                counts[result['status']] += 1
                total += result.get('bytes', 0)
                mismatch += int('bytes' in result and result['bytes'] != int(result['asset']['size']))
                if time.monotonic() - last > 15 or i == len(tasks):
                    report.flush()
                    last = time.monotonic()
                    progress = {'completed': i, 'total': len(tasks), 'counts': dict(counts),
                                'bytes_available': total, 'size_mismatches': mismatch,
                                'manifest_bytes': sum(int(a['size']) for a in manifest['data']),
                                'elapsed_seconds': round(last - start)}
                    dump(remote / 'progress.json', progress)
                    print(json_line(progress), end='', flush=True)
        partial.replace(journal)
        if counts['failed']:
            # Save the attempted list for resume, never label an earlier final list as this version.
            return 1
        if snapshot != remote:
            # The first upgrade can start from a pre-snapshot installation.
            if old is not None and ablist.exists():
                previous_catalog = remote / 'manifests' / ('prior_' + hashlib.sha256(ablist.read_bytes()).hexdigest())
                previous_catalog.mkdir(parents=True, exist_ok=True)
                for name in ('ablist.json', 'app-info.json', 'version.json', 'manifest-source.json',
                             'acquisition-summary.json', 'acquisition-final.jsonl'):
                    source = remote / name
                    target = previous_catalog / name
                    if source.is_file() and not target.exists():
                        staging = target.with_suffix('.copying')
                        shutil.copyfile(source, staging)
                        staging.replace(target)
            for name in ['app-info.json', 'version.json', 'manifest-source.json', 'changes.json', 'ablist.json']:
                dump(remote / name, json.loads((snapshot / name).read_bytes()))
        # Finalization is also the normal CLI path. Standalone repair uses this same code.
        staging = final.with_suffix('.tmp')
        shutil.copyfile(journal, staging)
        staging.replace(final)
        dump(remote / 'acquisition-summary.json', progress)
        (remote / 'pending.json').unlink(missing_ok=True)
        return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workers', type=int, default=16)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--refresh-manifest', action='store_true')
    mode.add_argument('--observe-only', action='store_true', help='Save a fresh catalog and diff without acquiring bundles')
    parser.add_argument('--config', type=Path, default=DEFAULT_CONFIG)
    parser.add_argument('--remote', type=Path, default=REMOTE)
    parser.add_argument('--reuse-inventory', type=Path, help='Prior remote-inputs.jsonl or acquisition journal with SHA-256')
    args = parser.parse_args()
    if args.workers < 1:
        parser.error('--workers must be positive')
    config = load_config(args.config)
    return run(args.remote, Path(config['game_root']), args.workers, refresh=args.refresh_manifest,
               observe=args.observe_only, reuse_inventory=args.reuse_inventory)


if __name__ == '__main__':
    raise SystemExit(main())
