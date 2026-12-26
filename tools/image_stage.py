"""Combine a reviewed base and a local image-rebind result for offline testing."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct

from image_catalog import validate
from image_rebind import overlaps, protected_rules, selectors


def save(path, data):
    if path.is_file() and path.read_bytes() == data:
        return
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_bytes(data)
    temp.replace(path)


def stage(base, bulk, out):
    base = base.parent if base.is_file() else base
    bulk = bulk.parent if bulk.is_file() else bulk
    if out.resolve() in (base.resolve(), bulk.resolve()):
        raise ValueError('Choose a separate staging folder')
    catalog = json.loads(validate(base)['images.json'])
    local = json.loads((bulk / 'images.json').read_bytes())
    if local.get('schema') != catalog['schema']:
        raise ValueError('Image catalog schemas differ')
    protected = protected_rules(catalog['entries'])
    for item in local['entries']:
        if item.get('review_status') != 'local_visual_review_passed':
            raise ValueError('Expected local image-rebind status')
        if any(overlaps(protected.get(key, ()), item['context_suffixes'], item.get('source_rgba'))
               for key in selectors(item)):
            raise ValueError('Local selector would mask base entry: ' + item['id'])
    seen, files = set(), {}
    for folder, rows in [(base, catalog['entries']), (bulk, local['entries'])]:
        for item in rows:
            digest = item['sha256']
            name = item['file']
            if item['id'] in seen:
                raise ValueError('Duplicate image id: ' + item['id'])
            seen.add(item['id'])
            if not re.fullmatch('[0-9a-f]{64}', digest) or name != f'images/{digest}.png':
                raise ValueError('Unexpected image path: ' + name)
            spec = (item['bytes'], item['width'], item['height'])
            if name in files and files[name][1] != spec:
                raise ValueError('Inconsistent image dimensions: ' + name)
            files[name] = (folder, spec)

    (out / 'images').mkdir(parents=True, exist_ok=True)
    total = 0
    for name, (folder, spec) in files.items():
        data = (folder / name).read_bytes()
        if (hashlib.sha256(data).hexdigest() != Path(name).stem or len(data) < 33
                or data[:8] != b'\x89PNG\r\n\x1a\n' or data[12:16] != b'IHDR'
                or (len(data), *struct.unpack('>II', data[16:24])) != spec):
            raise ValueError('Image payload mismatch: ' + name)
        save(out / name, data)
        total += len(data)
    catalog['entries'].extend(local['entries'])
    encoded = json.dumps(catalog, ensure_ascii=False, indent=1).encode()
    save(out / 'images.json', encoded)
    return dict(selectors=len(seen), unique_pngs=len(files), payload_bytes=total,
                sha256=hashlib.sha256(encoded).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', type=Path, required=True, help='Reviewed catalog directory')
    parser.add_argument('--bulk', type=Path, required=True, help='Local image-rebind output directory')
    parser.add_argument('--out', type=Path, required=True, help='Separate combined staging directory')
    args = parser.parse_args()
    print(json.dumps(stage(args.base, args.bulk, args.out)))


if __name__ == '__main__':
    main()
