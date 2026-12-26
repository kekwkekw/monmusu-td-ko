"""Index the actual Unity containers of a complete Windows acquisition, without unpacking all payloads."""
import argparse
from collections import Counter
import concurrent.futures as futures
import gc
import json
from pathlib import Path
import time

from acquisition import acquisition_rows, asset_name
from core import decrypt, dump, json_line, sha256
from crawl import REMOTE
from run import OUTPUT, hash_input

processed = 0


def inspect_bundle(row):
    import UnityPy
    global processed
    processed += 1
    if processed % 64 == 0:
        gc.collect()
    result = {'name': asset_name(row['asset']), 'sha256': row['sha256']}
    try:
        raw = Path(row['path']).read_bytes()
        if len(raw) != row['bytes'] or sha256(raw) != row['sha256']:
            raise ValueError('Bundle differs from acquisition receipt')
        env = UnityPy.Environment(path=str(Path(row['path']).parent))
        env.load_file(raw if raw.startswith(b'UnityFS') else decrypt(raw), name=result['name'])
        objects = env.objects
        if not objects or not any(o.type.name == 'AssetBundle' for o in objects):
            raise ValueError('No serialized AssetBundle')
        # env.container resolves external preload pointers and can recursively
        # walk the entire workspace per bundle. Only local path keys are needed.
        paths = sorted({str(p) for asset in env.assets for p, _ in asset.container.container})
        result.update(paths=paths, objects=len(objects), types=dict(Counter(o.type.name for o in objects)))
        result['book'] = any(p.lower().endswith('.book.asset') for p in paths)
        result['master'] = any('/mdf_output/' in p.lower() for p in paths)
    except Exception as error:
        result['error'] = f'{type(error).__name__}: {error}'
    return result


def index_remote(remote, out, workers, focus=None):
    out.mkdir(parents=True, exist_ok=True)
    rows = list(acquisition_rows(remote / 'acquisition-final.jsonl'))
    counts = Counter()
    last = time.monotonic()
    targets = []
    staged = out / 'containers.partial.jsonl'
    with staged.open('w', encoding='utf-8', newline='\n') as stream, \
            futures.ProcessPoolExecutor(max_workers=workers) as pool:
        for row, info in zip(rows, pool.map(inspect_bundle, rows, chunksize=16, buffersize=workers*4), strict=True):
            stream.write(json_line(info))
            counts['bundles'] += 1
            if 'error' in info:
                counts['errors'] += 1
            else:
                counts['empty_container'] += int(not info['paths'])
                counts['objects'] += info['objects']
                for key in ('book', 'master'):
                    counts[key] += int(info[key])
                if focus and (info['book'] or info['master']):
                    targets.append(row)
            if time.monotonic() - last >= 20:
                last = time.monotonic()
                stream.flush()
                print(json.dumps(counts), flush=True)
    print(json.dumps(counts), flush=True)
    if counts['errors']:
        raise ValueError(f'Bundle index incomplete. Inspect {staged}')
    staged.replace(out / 'containers.jsonl')
    dump(out / 'containers-summary.json', dict(counts))
    if focus:
        # Keep a scoped inventory physically separate from the all-source pipeline.
        focus.mkdir(parents=True, exist_ok=False)
        with (focus / 'inputs.jsonl').open('w', encoding='utf-8', newline='\n') as stream:
            for entry in targets:
                item = hash_input({'label': 'current_remote', 'path': entry['path'],
                                   'relative_path': asset_name(entry['asset']), 'kind': 'unity',
                                   'generator': 'game', 'remote_asset': entry['asset'],
                                   'expected_sha256': entry['sha256'], 'expected_size': entry['bytes'],
                                   'acquisition_status': entry['status']})
                stream.write(json_line(item))
        dump(focus / 'inventory-summary.json', {'scope': 'book_and_mdf_containers', 'files': len(targets),
                                                'sources': {'current_remote': len(targets)},
                                                'all_bundles': len(rows)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--remote', type=Path, default=REMOTE)
    parser.add_argument('--output', type=Path, default=OUTPUT)
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--focus', type=Path, help='Create a new scoped inventory for books and MDF only')
    args = parser.parse_args()
    index_remote(args.remote, args.output, args.workers, args.focus)


if __name__ == '__main__':
    main()
