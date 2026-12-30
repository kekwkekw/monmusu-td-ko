"""Validate normalized Novel handoffs. Never open a game snapshot or restore approvals."""
from collections import Counter
from pathlib import Path
import hashlib
import re
import tempfile

from novel_storage import digest, encode, read_json, require

SCHEMA = 'monmusu-novel-input-v1'
EDITABLE = {'ko': '', 'translation_status': 'untranslated', 'review_status': 'unreviewed', 'review_note': ''}


def scenario_file(name):
    hint = re.sub(r'[^A-Za-z0-9_-]+', '_', name)[:60] or 'scenario'
    key = hashlib.sha256(name.encode('utf8', 'surrogatepass')).hexdigest()
    return f'scenarios/{hint}--{key[:16]}.json'


def document(folder, item):
    path = folder / item['file']
    require(path.resolve().is_relative_to(folder.resolve()), 'Source path leaves input folder')
    doc = read_json(path)
    require(doc['schema'] == SCHEMA and all(doc[k] == v for k, v in item.items() if k != 'file'),
            'Scenario metadata mismatch')
    require(len(doc['rows']) == item['row_count'] > 0, 'Invalid row count')
    headers = {(h['grid_index'], h['header_row_index_0based']): h for h in doc['headers']}
    require(len(headers) == len(doc['headers']), 'Duplicate header')
    last = (-1, -1)
    for row in doc['rows']:
        grid, pos = row['grid_index'], row['row_index_0based']
        header = headers.get((grid, row['header_row_index_0based']))
        require(header and (grid, pos) > last and 0 <= row['header_row_index_0based'] < pos,
                'Invalid or repeated row position')
        last = grid, pos
        column = header['text_column_index_0based']
        require(0 <= column < min(len(header['columns']), len(row['source_cells']))
                and header['columns'][column].strip() == 'Text' and row['source_cells'][column] == row['jp']
                and row['jp_sha256'] == digest(row['jp'].encode('utf8', 'surrogatepass'))
                and row['row_id'] == f"{item['source_id']}:g{grid}:r{pos}", 'Source position or text changed')
        require(all(isinstance(row.get(k), str) for k in EDITABLE), 'Invalid editable field')
        row.update(EDITABLE)
    return doc


def validate(source, target=None, *, create=False):
    source = source.resolve()
    require((source/'manifest.json').resolve().parent == source, 'External manifest')
    manifest = read_json(source/'manifest.json')
    entries = manifest['scenarios']
    require(manifest['schema'] == SCHEMA and manifest['source_language'] == 'ja'
            and manifest['target_language'] == 'ko' and len(entries) == manifest['scenario_count'] > 0
            and len({r['scenario_name'] for r in entries}) == len(entries), 'Invalid scene index')
    files = set()
    stats = Counter()
    for item in entries:
        name = item['scenario_name']
        key = item['file']
        require(key == scenario_file(name) and key.casefold() not in files
                and item['book_name'].removesuffix('.book') == name
                and re.fullmatch(r'[0-9a-f]{64}:(?:file|[0-9]+_-?[0-9]+)', item['source_id'])
                and re.fullmatch('[0-9a-f]{64}', item['grid_sha256']), 'Invalid source identity')
        files.add(key.casefold())
        doc = document(source, item)
        rows = doc['rows']
        stats.update(rows=len(rows), inline_tags=sum(len(r['inline_tags']) for r in rows),
                     rows_with_inline_tags=sum(bool(r['inline_tags']) for r in rows),
                     selection_rows=sum(r['kind'] == 'selection' for r in rows))
        if create:
            (target/key).write_bytes(encode(doc))
        elif target is not None:
            require(doc == document(target, item), 'Source fields changed')
    require(dict(stats) == manifest['counts'], 'Unexpected source totals')
    if create:
        (target/'manifest.json').write_bytes(encode(manifest))
    for folder in (source, target):
        if folder is not None:
            actual = list((folder/'scenarios').glob('*.json'))
            require(len(actual) == len(files) and read_json(folder/'manifest.json') == manifest,
                    'Unexpected source files or manifest')
    return manifest


def run(action, snapshot, dest):
    require(action in ('verify', 'generate'), 'Unknown operation')
    if action == 'verify' or dest.exists():
        return validate(snapshot, dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp)/'input'
        (stage/'scenarios').mkdir(parents=True)
        result = validate(snapshot, stage, create=True)
        stage.rename(dest)
        return result
