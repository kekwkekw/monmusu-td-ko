"""Apply explicitly reviewed Master/UI pairs; preserve pending/HOLD independently."""
import argparse
from collections import Counter
import hashlib
import json
import re
from pathlib import Path
from zipfile import ZipFile, BadZipFile

from novel_storage import encode, pairs, read_json, require, publish, workspace_lock
from novel_workflow import policy, POLICY_SHA256
from ui_packet import numbers, structure

ROOT = Path(__file__).resolve().parents[1]
LOOKUP_FIELDS = {
    ('help_window_data', 'table[].helpId'),
    ('mission_data', 'table[].target'),
    ('ability_data', 'table[].talentList[].activeData[].option[]'),
    ('ability_data', 'table[].talentList[].triggerData[].option[]'),
    ('charm_ability_meta_data', 'table[].searchName'),
}


def structural(table, field):
    leaf = field.split('.')[-1].replace('[]', '').lower()
    return ((table, field) in LOOKUP_FIELDS
            or leaf in {'id', 'key', 'code', 'kana', 'scenario_name', 'm_name', 'm_script'}
            or leaf.endswith(('_id', '_ids', '_rid')))


def date_format(value):
    token = r'(?:yyyy|yy|MM|M|dd|d|HH|H|hh|h|mm|m|ss|s)'
    return re.fullmatch(token + r'(?:[/ :.-]' + token + r')+', value) is not None


def identity(row):
    return json.dumps([row['lane'], row.get('table'), row.get('field'), row['jp']], ensure_ascii=False, separators=(',', ':'))


def sources(root):
    source = root / 'translation/ui/source'
    return (read_json(source / 'master.json'), read_json(source / 'ui.json'),
            {r['table']: r for r in read_json(source / 'master-sources.json')['tables']})


def outputs(root, decisions):
    original_master, original_ui, source_tables = sources(root)
    master, ui, bindings = {}, {}, {}
    ids = set()
    counts = Counter()
    for row in decisions:
        key = identity(row)
        require(key not in ids, 'Duplicate Master/UI decision')
        ids.add(key)
        require(row['lane'] in {'master', 'ui'} and row['jp'], 'Invalid lane/source')
        require(row.get('reviewer') and row.get('evidence') and row.get('review_id') and row.get('approved') is True,
                'Explicit review evidence/approval required')
        if row['lane'] == 'ui':
            require(row['jp'] in original_ui, 'UI source is absent; collect it before reviewing')
        else:
            table, field = row['table'], row['field']
            require(row['jp'] in original_master.get(table, {}).get(field, {}), 'Master source is absent')
        disposition = row['disposition']
        require(disposition in {'translate', 'hold', 'keep_source'}, 'Only reviewed decisions are applied')
        counts[disposition] += 1
        if disposition != 'translate':
            require(not row.get('ko'), 'HOLD/keep_source cannot contain a runtime translation')
            if disposition == 'hold':
                require(row.get('reason'), 'HOLD requires a row-specific reason')
            continue
        if row['lane'] == 'master':
            require(not structural(table, field), f'Identifier/lookup field is source-only: {table}/{field}')
        require(not date_format(row['jp']), 'Executable date/time format is source-only; use keep_source')
        ko = row['ko']
        require(isinstance(ko, str) and ko.strip() and ko != row['jp'] and '\0' not in ko, 'Invalid Korean translation')
        require(structure(row['jp']) == structure(ko), 'Control tags/placeholders/newlines changed')
        require(numbers(row['jp']) == numbers(ko), 'Numeric content changed')
        if row['lane'] == 'ui':
            ui[row['jp']] = ko
        else:
            master.setdefault(table, {}).setdefault(field, {})[row['jp']] = ko
            bindings[table] = {'class': source_tables[table]['class'],
                               'source_id': source_tables[table]['preferred_source_id']}
    return {'master.json': master, 'ui.json': ui,
            'master-bindings.json': {'schema_version': 1, 'tables': bindings}}, dict(counts)


def current(root):
    path = root / 'translations/ko/ui/decisions.json'
    if not path.exists():
        return {'schema': 'monmusu-ui-decisions-v1', 'policy_sha256': POLICY_SHA256, 'rows': []}
    doc = read_json(path)
    require(doc['schema'] == 'monmusu-ui-decisions-v1' and doc['policy_sha256'] == POLICY_SHA256, 'Invalid decisions/policy')
    return doc


def verify(root):
    policy(root)
    doc = current(root)
    expected, counts = outputs(root, doc['rows'])
    for name, value in expected.items():
        require((root / 'translations/ko' / name).read_bytes() == encode(value), 'Runtime export differs: ' + name)
    return {'status': 'VERIFIED', 'decisions': len(doc['rows']), **counts}


def apply(root, review_path, check=False, *, return_zip=None):
    policy(root)
    if return_zip is None:
        review = read_json(review_path)
    else:
        with ZipFile(return_zip) as archive:
            if 'stageB/review.json' in archive.namelist():
                from ui_pro_workflow import apply_return
                return apply_return(root, return_zip, check)
            review = json.loads(archive.read('review.json'), object_pairs_hook=pairs)
    require(review['schema'] == 'monmusu-ui-review-v1' and review['policy_sha256'] == POLICY_SHA256, 'Invalid review/policy')
    require(review.get('review_id') and review.get('reviewer'), 'Review identity required')
    with workspace_lock(root):
        doc = current(root)
        existing = {identity(row): row for row in doc['rows']}
        seen = set()
        for entry in review['rows']:
            key = identity(entry)
            require(key not in seen, 'Duplicate review entry')
            seen.add(key)
            if entry['disposition'] == 'pending':
                continue
            row = {k: v for k, v in entry.items() if k != 'previous_sha256'}
            row.update(review_id=review['review_id'], reviewer=review['reviewer'])
            previous = existing.get(key)
            if previous and previous != row:
                require(entry.get('previous_sha256') == hashlib.sha256(encode(previous)).hexdigest(), 'Stale or unreviewed overwrite')
            existing[key] = row
        doc['rows'] = [existing[key] for key in sorted(existing)]
        generated, counts = outputs(root, doc['rows'])
        changes = {'translations/ko/' + name: encode(value) for name, value in generated.items()}
        changes['translations/ko/ui/decisions.json'] = encode(doc)
        changes['translation/state/ui.json'] = encode({'schema': 'monmusu-ui-state-v1', 'last_review': review['review_id'],
                                                       'decisions_sha256': hashlib.sha256(encode(doc)).hexdigest(), **counts})
        if not check:
            publish(root, changes)
        return {'status': 'CHECKED' if check else 'APPLIED_LOCAL', 'decisions': len(doc['rows']), **counts}


def export_ui(root, batch='UI_RESTART001'):
    from ui_pro_workflow import export_ui as export_restart
    return export_restart(root, batch)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['apply', 'check', 'verify', 'status', 'export'])
    parser.add_argument('--root', type=Path, default=ROOT)
    review_input = parser.add_mutually_exclusive_group()
    review_input.add_argument('--review', type=Path)
    review_input.add_argument('--return-zip', type=Path)
    parser.add_argument('--batch', default='UI_RESTART001')
    args = parser.parse_args()
    root = args.root.resolve()
    if args.action in {'apply', 'check'}:
        if args.review is None and args.return_zip is None:
            parser.error('check/apply requires --review or --return-zip')
        result = apply(root, args.review, args.action == 'check', return_zip=args.return_zip)
    elif args.action == 'export':
        result = export_ui(root, args.batch)
    elif args.action == 'status':
        from ui_pro_workflow import status
        result = status(root)
    else:
        result = verify(root)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result['status'] in {'ERROR', 'PARTIAL'} else 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (ValueError, OSError, KeyError, TypeError, BadZipFile) as error:
        print(json.dumps({'status': 'ERROR', 'reason': str(error)}, ensure_ascii=False, indent=2))
        raise SystemExit(1)
