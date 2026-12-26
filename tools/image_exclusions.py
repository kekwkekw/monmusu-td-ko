"""User-selected exact originals only. A shared character or asset name never qualifies."""
import json
from pathlib import Path


def excluded_pixels(root=None, *, include_variants=False):
    root = root or Path(__file__).resolve().parents[1]
    keys = set()
    for file in (root / 'translation/images/exclusions.json', root / 'translation/state/image-exclusions.json'):
        if not file.is_file():
            continue
        for row in json.loads(file.read_bytes())['excluded']:
            keys.add(row['pixel_sha256'])
            if include_variants:
                keys.update(row.get('decoded_sha256', []))
    return frozenset(keys)
