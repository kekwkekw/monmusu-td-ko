"""Assemble an explicitly selected, hash-bound image edition without rewriting reviews."""
import argparse
import hashlib
import json
from pathlib import Path

from novel_storage import atomic_write, encode, read_json
from image_exclusions import excluded_pixels

ROOT = Path(__file__).resolve().parents[1]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def verify(root, catalog):
    from common_policy import checked
    checked(catalog)
    ledger = read_json(root / 'translation/images/reviews.json')
    if (ledger['schema'] != 'monmusu-visual-reviews-v1' or
            ledger['asset_version'] != catalog['asset_version'] or
            digest(encode(ledger)) != catalog.get('release_id')):
        raise ValueError('Image release does not match the review ledger')
    entries = catalog['entries']
    if not entries or set(ledger['rules']) != {e['id'] for e in entries}:
        raise ValueError('Unexpected selection of reviewed images')
    exclusions = read_json(root / 'translation/images/exclusions.json')
    if exclusions.get('scope') != 'exact_bitmap_only' or exclusions.get('decision') != 'user_excluded':
        raise ValueError('Invalid exclusion scope')
    source_ids = {e['source_id'] for e in exclusions['excluded']}
    blocked = excluded_pixels(root, include_variants=True)
    for entry in entries:
        ref = ledger['rules'][entry['id']]
        if (not ref.get('basis') or ref['entry_sha256'] != digest(encode(entry)) or
                ref['review_id'] != entry['review_id'] or ref['png'] != entry['sha256']):
            raise ValueError('Image review mismatch: ' + entry['id'])
        for value in entry['source_ids']:
            bundle, _, key = value.partition(':')
            if value in source_ids or bundle + ':' + key.rsplit('_', 1)[-1] in source_ids:
                raise ValueError('Excluded original: ' + entry['id'])
        for src in entry['source_textures']:
            if blocked.intersection(src['rgba_sha256']) or src['evidence'].split(':')[-1] in blocked:
                raise ValueError('Excluded original: ' + entry['id'])


def stage(root, folder):
    from image_catalog import validate
    files = validate(folder, local=True)
    ledger = read_json(root / 'translation/images/reviews.json')
    catalog = json.loads(files['images.json'])
    if catalog['schema'] != 'monmusu-images-v2':
        raise ValueError('Expected v2 source catalog')
    # Selection is by existing record, never by display name or local status alone.
    catalog['entries'] = [e for e in catalog['entries'] if e['id'] in ledger['rules']]
    catalog['release_id'] = digest(encode(ledger))
    verify(root, catalog)
    target = root / 'translations/ko'
    for key in sorted({e['file'] for e in catalog['entries']}):
        path = target / key
        if not path.exists() or digest(path.read_bytes()) != digest(files[key]):
            atomic_write(path, files[key])
    atomic_write(target / 'images.json', encode(catalog))
    return catalog['release_id']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalog', type=Path, required=True, help='Reviewed local directory containing images.json')
    print(stage(ROOT, parser.parse_args().catalog))
