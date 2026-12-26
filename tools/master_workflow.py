"""Offline Master plan/export/check/apply, separate from the completed UI lane."""
import argparse
from collections import Counter
from itertools import groupby
import json
from pathlib import Path
import re
from zipfile import BadZipFile

from novel_storage import atomic_write, digest, encode, publish, read_json, require, workspace_lock
from novel_workflow import policy, POLICY_SHA256
import master_selection
import ui_packet
import ui_workflow as native
from ui_pro_workflow import read_zip, zip_bytes

ROOT = Path(__file__).resolve().parents[1]
PLAN_DIR = 'work/master/pro-plan'
PLAN_PATH = PLAN_DIR + '/plan.json'


def batch_folder(root, batch):
    require(re.fullmatch(r'MASTER[0-9]{3}', batch), 'Use a batch ID such as MASTER001')
    return root / 'work/master' / batch


def batch_summary(plan, batch):
    details = plan.get('batch_details', {}).get(batch['batch'], {})
    return {'batch': batch['batch'], 'target_rows': len(batch['row_ids']),
            **{key: details[key] for key in ('purpose', 'characters') if key in details}}


def plan(root, batch_size=10000):
    policy(root)
    if (root / PLAN_PATH).exists():
        value = read_json(root / PLAN_PATH)
        return {'status': 'PLANNED_EXISTING', **{k: v for k, v in value.items() if k not in {'batches', 'batch_details'}},
                'batches': [batch_summary(value, b) for b in value['batches']]}
    require(batch_size > 0, 'Batch size must be positive')
    summary, selected, excluded, _ = master_selection.select(root)
    batches = []
    for _, rows in groupby(selected, key=lambda r: (r['table'], r['record'])):
        chunk = list(rows)
        if not batches or (batches[-1]['row_ids'] and len(batches[-1]['row_ids']) + len(chunk) > batch_size):
            batches.append({'batch': f'MASTER{len(batches) + 1:03d}', 'row_ids': []})
        batches[-1]['row_ids'].extend(r['id'] for r in chunk)
    value = {**summary, 'schema': 'monmusu-master-plan-v1', 'batch_size': batch_size, 'batch_count': len(batches),
             'source_sha256': digest((root / 'translation/ui/source/master.json').read_bytes()), 'batches': batches}
    folder = root / PLAN_DIR
    atomic_write(folder / 'selection.json', encode(selected))
    atomic_write(folder / 'SOURCE_ONLY.json', encode(excluded))
    atomic_write(folder / 'plan.json', encode(value))
    snapshot = {name: (root / name).read_bytes() for name in
                ('translations/ko/master.json', 'translations/ko/master-bindings.json', 'translations/ko/ui/decisions.json')
                if (root / name).exists()}
    atomic_write(folder / 'PREVIOUS_LOCAL_STATE.zip', zip_bytes(snapshot))
    return {'status': 'PLANNED', **summary, 'batch_size': batch_size, 'batch_count': len(batches),
            'batches': [{'batch': b['batch'], 'target_rows': len(b['row_ids'])} for b in batches],
            'plan': str(folder / 'plan.json')}


def receipt_path(batch):
    return f'translation/state/master-batches/{batch}.json'


def status(root):
    policy(root)
    if not (root / PLAN_PATH).exists():
        return {'status': 'MASTER_NOT_PLANNED', 'scope': 'master'}
    p = read_json(root / PLAN_PATH)
    counts, batches = Counter(), []
    for batch in p['batches']:
        path = root / receipt_path(batch['batch'])
        if path.exists():
            receipt = read_json(path)
            counts.update({k: receipt[k] for k in ('translate', 'hold', 'approved')})
            state = 'APPLIED'
        else:
            state = 'AWAITING_PRO_RETURN' if (batch_folder(root, batch['batch']) / f"INPUT_{batch['batch']}.zip").exists() else 'PLANNED'
        batches.append({**batch_summary(p, batch), 'status': state})
    pending = p['target_rows'] - counts['approved']
    return {'status': 'MASTER_COMPLETE' if pending == 0 else 'MASTER_IN_PROGRESS', 'scope': 'master',
            'source_rows': p['source_rows'], 'target_rows': p['target_rows'], 'source_only_rows': p['source_only_rows'],
            'translate': counts['translate'], 'hold': counts['hold'], 'pending': pending,
            **{key: p[key] for key in ('batch_size', 'partition_strategy', 'split_characters') if key in p},
            'batches': batches}


def export(root):
    frozen = policy(root)
    if not (root / PLAN_PATH).exists():
        plan(root)
    with workspace_lock(root):
        p = read_json(root / PLAN_PATH)
        batch = next((b for b in p['batches'] if not (root / receipt_path(b['batch'])).exists()), None)
        if batch is None:
            return status(root)
        name = batch['batch']
        destination = batch_folder(root, name) / f'INPUT_{name}.zip'
        if destination.exists():
            manifest, _ = ui_packet.inputs(read_zip(destination.read_bytes()))
            return {'status': 'EXPORTED_EXISTING', **batch_summary(p, batch), 'batch_count': p['batch_count'],
                    'zip': str(destination), 'return_zip': manifest['return_zip']}
        selected = {r['id']: r for r in read_json(root / PLAN_DIR / 'selection.json')}
        targets = [dict(selected[rid]) for rid in batch['row_ids']]
        ids = set(batch['row_ids'])
        locations, bindings = [], {}
        with (root / 'translation/ui/source/master-bindings.jsonl').open(encoding='utf-8') as stream:
            for line in stream:
                r = json.loads(line)
                rid = master_selection.row_id(r['table'], r['field'], r['jp'])
                if rid in ids:
                    locations.append({'id': rid, **r})
                    bindings.setdefault((r['table'], r['field'], r['jp']), []).append(r)
        for row in targets:
            row['expected_controls'] = ui_packet.structure(row['jp'])
            row['expected_numbers'] = ui_packet.numbers(row['jp'])
        units = []
        for _, grouped in groupby(targets, key=lambda r: (r['table'], r['record'])):
            chunk = list(grouped)
            group = chunk[0]['class'] if chunk[0]['table'].isdigit() else chunk[0]['table']
            if not units or units[-1]['group'] != group or len(units[-1]['row_ids']) + len(chunk) > 200:
                units.append({'id': f'U{len(units) + 1:03d}', 'group': group, 'row_ids': []})
            units[-1]['row_ids'].extend(r['id'] for r in chunk)
        doc = native.current(root)
        previous = [r for r in doc['rows'] if r['lane'] == 'master']
        baseline = [r for r in previous if master_selection.row_id(r['table'], r['field'], r['jp']) in ids]
        master = read_json(root / 'translation/ui/source/master.json')
        classes = {r['table']: r['class'] for r in read_json(root / 'translation/ui/source/master-sources.json')['tables']}
        characters = {t: {'class': classes[t], **{f: list(v) for f, v in fs.items() if f in {'charaName', 'nickname'}}}
                      for t, fs in master.items() if t.isdigit()}
        files = {'HOLD_POLICY.md': frozen, 'MASTER_SOURCE.json': encode(targets),
                 'MASTER_LOCATIONS.jsonl': b''.join((json.dumps(r, ensure_ascii=False) + '\n').encode('utf-8') for r in locations),
                 'MASTER_CONTEXT.json': encode(master_selection.context_rows(root, targets, bindings)),
                 'WORK_UNITS.json': encode(units), 'reference/characters.json': encode(characters),
                 'reference/previous_batch_decisions.json': encode(baseline),
                 'reference/approved_master.json': encode(previous),
                 'reference/approved_ui.json': (root / 'translations/ko/ui.json').read_bytes(),
                 'reference/names.json': (root / 'translations/ko/names.json').read_bytes(),
                 'reference/knowledge.jsonl': (root / 'translation/knowledge.jsonl').read_bytes(),
                 'FONT_SELECTION_KO.md': (ROOT / 'docs/FONT_SELECTION_KO.md').read_bytes(),
                 'START_HERE_KO.txt': (ROOT / 'docs/PRO_START_MASTER_KO.txt').read_bytes(),
                 'master_packet.py': (ROOT / 'tools/master_packet.py').read_bytes(),
                 'ui_packet.py': (ROOT / 'tools/ui_packet.py').read_bytes()}
        ui_receipt = root / 'translation/state/ui-batches/UI_RESTART001.json'
        if ui_receipt.exists():
            report = root / read_json(ui_receipt)['archive'] / 'REPORT_KO.txt'
            if report.exists():
                files['reference/UI_TERMS_REPORT_KO.txt'] = report.read_bytes()
        manifest = {'schema': 'monmusu-master-pro-input-v2', 'batch': name, 'review_id': 'pro-' + name.lower() + '-001',
                    'policy_sha256': POLICY_SHA256, 'target_rows': len(targets), 'work_units': len(units),
                    'plan_source_rows': p['source_rows'], 'plan_target_rows': p['target_rows'],
                    'batch_index': p['batches'].index(batch) + 1, 'batch_count': len(p['batches']),
                    'return_zip': f'RETURN_{name}.zip', 'ui_included': False,
                    'files': {key: digest(raw) for key, raw in files.items()}}
        detail = p.get('batch_details', {}).get(name, {})
        if detail:
            manifest.update(purpose=detail['purpose'], source_characters=detail['characters'])
        files['INPUT_MANIFEST.json'] = encode(manifest)
        files['stageA/draft.json'] = encode({'schema': 'monmusu-master-draft-v2', 'batch': name,
            'rows': [{'id': r['id'], 'jp': r['jp'], 'ko': '', 'disposition': 'pending', 'reason': '', 'notes': ''} for r in targets]})
        raw = zip_bytes(files)
        atomic_write(destination, raw)
        atomic_write(destination.parent / 'PRO_START_MASTER_KO.txt', files['START_HERE_KO.txt'])
        return {'status': 'EXPORTED', **batch_summary(p, batch), 'work_units': len(units),
                'batch_count': len(p['batches']), 'zip': str(destination), 'return_zip': manifest['return_zip'], 'sha256': digest(raw)}


def apply(root, return_zip, check=False):
    policy(root)
    raw = Path(return_zip).read_bytes()
    returned = read_zip(raw)
    review = ui_packet.parse(returned['stageB/review.json'])
    name = review['batch']
    files = read_zip((batch_folder(root, name) / f'INPUT_{name}.zip').read_bytes())
    manifest, source = ui_packet.inputs(files)
    require(ui_packet.lane(manifest) == 'master' and manifest['policy_sha256'] == POLICY_SHA256, 'Master input/policy required')
    result = ui_packet.validate(files, returned)
    return_sha = digest(raw)
    archive_base = f'translation/state/master-returns/{name}/{return_sha}/'
    with workspace_lock(root):
        archived = {archive_base + 'RETURN.zip': raw, archive_base + 'check.json': encode(result)}
        archived.update({archive_base + file: returned[file] for file in ui_packet.RETURN_FILES})
        publish(root, archived)
        if result['status'] != 'READY_TO_APPLY':
            return result
        originals = {r['id']: r for r in source}
        next_rows = [{'lane': 'master', 'id': row['id'], 'table': originals[row['id']]['table'],
                      'field': originals[row['id']]['field'], 'jp': row['jp'], 'ko': row['ko'],
                      'disposition': row['disposition'], 'reason': row.get('reason', ''),
                      'approved': True, 'evidence': row['evidence'], 'review_id': review['review_id'],
                      'reviewer': review['reviewer']} for row in review['rows']]
        keys = {native.identity(r) for r in next_rows}
        doc = native.current(root)
        old_rows = [r for r in doc['rows'] if native.identity(r) in keys]
        norm = lambda rows: sorted(rows, key=native.identity)
        baseline = ui_packet.parse(files['reference/previous_batch_decisions.json'])
        require(norm(old_rows) in (norm(baseline), norm(next_rows)), 'Batch decisions changed since export; use the current reviewed revision')
        doc['rows'] = norm([r for r in doc['rows'] if native.identity(r) not in keys] + next_rows)
        generated, _ = native.outputs(root, doc['rows'])
        receipt = root / receipt_path(name)
        prior = read_json(receipt) if receipt.exists() else {}
        already = prior.get('return_sha256') == return_sha and norm(old_rows) == norm(next_rows)
        result.update(already_applied=already, ui_changed=False, archive=archive_base)
        if check:
            return result
        updates = {'translations/ko/' + file: encode(value) for file, value in generated.items()}
        updates['translations/ko/ui/decisions.json'] = encode(doc)
        applied = {**result, 'status': 'MASTER_BATCH_COMPLETE', 'return_sha256': return_sha, 'review_id': review['review_id']}
        updates[receipt_path(name)] = encode(applied)
        updates['translation/state/master.json'] = encode(applied)
        publish(root, updates)
        return {**result, 'status': 'ALREADY_APPLIED' if already else 'APPLIED_LOCAL', 'batch_status': 'MASTER_BATCH_COMPLETE'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['plan', 'increment', 'export', 'check', 'apply', 'status'])
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--batch-size', type=int, default=10000)
    parser.add_argument('--return-zip', type=Path)
    parser.add_argument('--stage', type=Path, help='New isolated copy for a Master increment')
    parser.add_argument('--previous-manifest', type=Path, help='Preceding ablist.json')
    parser.add_argument('--manifest', type=Path, help='Current ablist.json')
    parser.add_argument('--bundles', type=Path, action='append', help='Local bundle directory (repeatable)')
    args = parser.parse_args()
    root = args.root.resolve()
    if args.action in {'check', 'apply'}:
        if args.return_zip is None:
            parser.error('--return-zip is required')
        result = apply(root, args.return_zip, args.action == 'check')
    elif args.action == 'increment':
        if not all((args.stage, args.previous_manifest, args.manifest, args.bundles)):
            parser.error('increment requires --stage, --previous-manifest, --manifest and --bundles')
        import master_increment
        result = master_increment.prepare(root, args.stage.resolve(), args.previous_manifest.resolve(),
                                          args.manifest.resolve(), args.bundles)
    elif args.action == 'plan':
        result = plan(root, args.batch_size)
    elif args.action == 'export':
        result = export(root)
    else:
        result = status(root)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result['status'] in {'ERROR', 'PARTIAL'} else 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (ValueError, OSError, KeyError, TypeError, BadZipFile) as error:
        print(json.dumps({'status': 'ERROR', 'reason': str(error)}, ensure_ascii=False, indent=2))
        raise SystemExit(1)
