"""Manifest identity and acquisition receipts shared by download and inventory."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re

from core import decrypt, json_line


def asset_name(asset):
    if not (re.fullmatch(r'[0-9a-f]{32}', asset['hash']) and
            re.fullmatch(r'[0-9a-f]{32}\.bytes', asset['path']) and int(asset['size']) > 0):
        raise ValueError(f'Invalid Windows bundle entry: {asset!r}')
    return asset['hash'] + asset['path']


def manifest_index(manifest):
    if not re.fullmatch(r'[a-zA-Z0-9_-]+', str(manifest['baseVersion'])) or not manifest['data']:
        raise ValueError('Invalid baseVersion or empty Windows asset list')
    result = {}
    for asset in manifest['data']:
        asset_name(asset)
        if asset['path'] in result:
            raise ValueError('Duplicate Windows bundle path: ' + asset['path'])
        result[asset['path']] = asset
    return result


def manifest_changes(old, new):
    previous = manifest_index(old) if old else {}
    current = manifest_index(new)
    changed = {'added': [], 'changed': [], 'metadata_only': [], 'removed': sorted(previous.keys() - current.keys())}
    for path, asset in current.items():
        prior = previous.get(path)
        if not prior:
            changed['added'].append(path)
        elif prior['hash'] != asset['hash'] or prior['crc'] != asset['crc'] or prior['size'] != asset['size']:
            changed['changed'].append(path)
        elif prior != asset:
            changed['metadata_only'].append(path)
    changed['unchanged'] = len(current) - sum(len(changed[k]) for k in ('added', 'changed', 'metadata_only'))
    changed['candidate_bytes'] = sum(int(current[k]['size']) for k in changed['added'] + changed['changed'])
    return changed


def check_bundle(prefix, size):
    # Public Windows bundles include plain and encrypted UnityFS headers.
    if not prefix.startswith(b'UnityFS\0'):
        prefix = decrypt(prefix)
    if not prefix.startswith(b'UnityFS\0'):
        raise ValueError('Missing UnityFS header')
    offset = prefix.index(b'\0', prefix.index(b'\0', 12) + 1) + 1
    if offset + 8 > len(prefix) or int.from_bytes(prefix[offset:offset+8], 'big') != size:
        raise ValueError('Incomplete UnityFS payload')


def file_identity(path):
    with path.open('rb') as stream:
        stat = os.fstat(stream.fileno())
        check_bundle(stream.read(256), stat.st_size)
        stream.seek(0)
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        if os.fstat(stream.fileno()).st_mtime_ns != stat.st_mtime_ns:
            raise ValueError(f'Bundle changed during read: {path}')
    return stat.st_size, digest


def acquisition_rows(path):
    """Check against the actual catalog, including identity, count and duplicates."""
    manifest = path.parent / 'ablist.json'
    assets = manifest_index(json.loads(manifest.read_bytes())) if manifest.exists() else None
    seen = set()
    with path.open(encoding='utf-8') as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            asset = row['asset']
            name = asset_name(asset)
            if (row['status'] == 'failed' or not row.get('path') or name in seen or
                    row.get('bytes') != int(asset['size']) or
                    (assets is not None and assets.get(asset['path']) != asset)):
                raise ValueError(f'Failed, duplicate or stale acquisition: {name}')
            seen.add(name)
            yield row
    if not seen or (assets is not None and len(seen) != len(assets)):
        raise ValueError(f'Incomplete acquisition: {len(seen)} rows in {path}')


@contextmanager
def acquisition_lock(folder):
    folder.mkdir(exist_ok=True, parents=True)
    with (folder / '.crawl.lock').open('a+b') as stream:
        if os.name == 'nt':
            import msvcrt
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def write_rows(path, rows):
    temporary = path.with_name(path.name + '.tmp')
    with temporary.open('w', encoding='utf-8', newline='\n') as output:
        for row in rows:
            output.write(json_line(row))
    temporary.replace(path)
