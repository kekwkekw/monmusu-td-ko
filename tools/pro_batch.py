"""Offline Pro two-pass bridge: plan -> export -> import -> native apply.

Public functions expect one caller-owned workspace_lock; no nested locking.
"""
import argparse
from collections import Counter, defaultdict
import copy
from datetime import datetime, timezone
import io
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import uuid
import zipfile

import novel_workflow as flow
import pro_packet as packet
from novel_storage import digest, encode, file_hash, owned, publish, read_json, require, workspace_lock

ROOT = Path(__file__).resolve().parents[1]
CODE_FILES = ['tools/pro_batch.py', 'tools/pro_packet.py', 'tools/novel_workflow.py',
              'tools/novel_storage.py', 'tools/translation_knowledge.py',
              'extractor/novel_intake.py', 'extractor/core.py']


def stamp():
    return datetime.now(timezone.utc).isoformat()


def code_basis():
    try:
        commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, stderr=subprocess.DEVNULL).decode().strip()
    except (OSError, subprocess.CalledProcessError):
        commit = None
    return {'commit': commit, 'files': {p: file_hash(ROOT / p) for p in CODE_FILES}}


def relative(root, path):
    path = path.resolve()
    rel = path.relative_to(root).as_posix()
    require(rel.startswith('work/novels/'), 'Pro artifacts must be under work/novels/')
    owned(root, rel)
    return rel


def native_batches(root, entries):
    """Include older nested production batches, but never isolated fixture workspaces."""
    current = {s['scenario_name']: s for s in entries}
    result, excluded = [], []
    base = root / 'work/novels'
    for path in sorted(base.rglob('batch.json')):
        rel = path.parent.relative_to(root).as_posix()
        if any(part in {'pro-export', 'pro-returns', 'before', 'backups'} for part in path.relative_to(base).parts):
            excluded.append({'path': rel, 'reason': 'preserved packet/backup, not an active native batch'})
            continue
        if any((p / 'OFFLINE_FIXTURE_ONLY').exists() or (p / 'translation/state/catalog.json').exists()
               for p in path.parents if p != root and p.is_relative_to(base)):
            excluded.append({'path': rel, 'reason': 'isolated workspace/fixture'})
            continue
        value = read_json(path)
        if value.get('schema') != flow.SCHEMA:
            continue
        if any(current.get(s['scenario_name']) != s for s in value['sources']):
            excluded.append({'path': rel, 'reason': 'different source catalog',
                             'row_ids': value['row_ids']})
            continue
        flow.batch_fixture(root, path.parent)
        result.append((rel, value))
    return result, excluded


def inventory(root):
    catalog = flow.catalog(root)
    batches, excluded = native_batches(root, catalog['scenarios'])
    owners = defaultdict(list)
    for path, batch in batches:
        for rid in batch['row_ids']:
            owners[rid].append(path)
    scenes, seen, counts = [], set(), Counter()
    for item in catalog['scenarios']:
        source = flow.get_document(root, item)
        state = flow.load_state(root, item)
        flow.verify_target(root, item, flow.source_document(source), state)
        ids = [r['row_id'] for r in source['rows']]
        require(len(ids) == len(set(ids)) and not seen.intersection(ids), 'Duplicate source row identity')
        seen.update(ids)
        pending = [rid for rid in ids if rid not in state['rows']]
        assigned = {rid: owners[rid] for rid in pending if owners[rid]}
        held = sum(r['hold'] for r in state['rows'].values())
        counts.update(source=len(ids), translated=len(state['rows']) - held, hold=held,
                      existing_pending=len(assigned),
                      reserved_unassigned=len(pending) - len(assigned) if assigned else 0,
                      new_pending=0 if assigned else len(pending))
        scenes.append({'source': item, 'row_ids': pending,
                       'context_row_ids': [rid for rid in ids if rid in state['rows']],
                       'existing_owners': assigned})
    require(counts['source'] == sum(counts[k] for k in
            ('translated', 'hold', 'existing_pending', 'reserved_unassigned', 'new_pending')), 'Inventory coverage mismatch')
    return catalog, scenes, dict(counts), excluded


def make_plan(root, folder, target=3000, prefix='pro-b'):
    require(target > 0 and re.fullmatch(r'[A-Za-z0-9_-]+', prefix), 'Invalid plan size/prefix')
    out = relative(root, folder) + '/plan.json'
    require(not (root / out).exists(), 'Plan exists; preserve it and select a new plan directory')
    catalog, scenes, counts, excluded = inventory(root)
    batches, buffer, size = [], [], 0

    def flush():
        nonlocal buffer, size
        if not buffer:
            return
        name = f'{prefix}{len(batches)+1:03d}'
        batches.append({'id': name, 'batch': 'work/novels/' + name, 'scenes': buffer,
                        'row_ids': [rid for s in buffer for rid in s['row_ids']], 'target_rows': size,
                        'context_rows': sum(len(s['context_row_ids']) for s in buffer)})
        buffer, size = [], 0

    for scene in scenes:
        if not scene['row_ids'] or scene['existing_owners']:
            continue
        n = len(scene['row_ids'])
        if size and size + n > target:
            flush()
        buffer.append(scene)
        size += n
        if size >= target:
            flush()
    flush()
    ids = [rid for b in batches for rid in b['row_ids']]
    expected = {rid for s in scenes if not s['existing_owners'] for rid in s['row_ids']}
    require(len(ids) == len(set(ids)) and set(ids) == expected and len(ids) == counts['new_pending'], 'Plan partition mismatch')
    value = {'schema': 'monmusu-pro-plan-v1', 'plan_id': uuid.uuid4().hex, 'created_at': stamp(),
             'code': code_basis(), 'catalog_sha256': file_hash(root / 'translation/state/catalog.json'),
             'manifest_sha256': catalog['manifest_sha256'], 'policy_sha256': flow.POLICY_SHA256,
             'target_size': target, 'counts': counts, 'batches': batches,
             'existing_resume': [s for s in scenes if s['existing_owners']], 'excluded_batches': excluded,
             'names_sha256': file_hash(root / 'translations/ko/names.json'),
             'knowledge_sha256': file_hash(root / 'translation/knowledge.jsonl'),
             'translation': 'NOT_RUN', 'semantic_review': 'NOT_RUN'}
    publish(root, {out: encode(value)})
    return {'status': 'PLANNED', 'plan': out, 'batches': len(batches), **counts}


def work_units(draft, preferred=200):
    require(1 <= preferred <= 300, 'Unit size must be between 1 and 300')
    scenes = []
    for row in draft['rows']:
        if not scenes or scenes[-1][0] != row['scenario_name']:
            scenes.append((row['scenario_name'], []))
        scenes[-1][1].append(row['row_id'])
    units, ids, names = [], [], []

    def flush():
        nonlocal ids, names
        if ids:
            units.append({'unit_id': f'U{len(units)+1:03d}', 'row_ids': ids, 'scenario_names': names,
                          'read_full_scenes': True})
        ids, names = [], []

    for name, rows in scenes:
        if ids and len(ids) + len(rows) > preferred:
            flush()
        if len(rows) > preferred:
            for start in range(0, len(rows), preferred):
                ids, names = rows[start:start+preferred], [name]
                flush()
        else:
            ids.extend(rows)
            names.append(name)
    flush()
    return units


def zipped(files):
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, raw in sorted(files.items()):
            archive.writestr(name, raw)
    return output.getvalue()


def export_batch(root, plan_path, selection=None, unit_size=200, *, codex_team=False):
    plan = read_json(plan_path)
    require(plan['schema'] == 'monmusu-pro-plan-v1' and
            plan['catalog_sha256'] == file_hash(root / 'translation/state/catalog.json'), 'Plan source catalog changed')
    entries = {s['scenario_name']: s for s in flow.catalog(root)['scenarios']}
    applied = {rid for s in entries.values() for rid in flow.load_state(root, s)['rows']}
    unfinished = [b for b in plan['batches'] if not set(b['row_ids']) <= applied]
    if selection is None:
        require(unfinished, 'All planned batches are already applied')
        selected = unfinished[0]
    else:
        choices = [b for b in plan['batches'] if b['id'] == selection]
        require(len(choices) == 1, 'Unknown planned batch')
        selected = choices[0]
    earlier = plan['batches'][:plan['batches'].index(selected)]
    require(all(set(b['row_ids']) <= applied for b in earlier), 'Apply the preceding batch before exporting the next one')
    batch = root / selected['batch']
    require(batch.parent == root / 'work/novels', 'Native batch must be directly under work/novels')
    export_rel = relative(root, batch) + '/pro-export'
    receipt_path = root / export_rel / 'export.json'
    if receipt_path.exists():
        receipt = read_json(receipt_path)
        require(receipt['plan_sha256'] == file_hash(plan_path), 'Existing export belongs to another plan')
        packet.verify_packet(root / export_rel / 'packet')
        require(file_hash(root / receipt['zip']) == receipt['zip_sha256'], 'Saved input ZIP changed')
        return dict(receipt, status='EXPORT_PRESERVED')
    require(not set(selected['row_ids']) & applied, 'Plan target state changed; preserve work and make a new plan')
    batches, _ = native_batches(root, list(entries.values()))
    for path, value in batches:
        if path != selected['batch']:
            require(not set(value['row_ids']) & set(selected['row_ids']), 'Targets already assigned to: ' + path)
    names = [s['source']['scenario_name'] for s in selected['scenes']]
    flow.prepare(root, batch, names)
    document, draft, originals = flow.load_batch(root, batch)
    require(document['row_ids'] == selected['row_ids'], 'Prepared targets differ from plan')
    context = read_json(batch / 'context.json')
    flow.knowledge.check_context(context, flow.knowledge.load_current(root), read_json(root / 'translations/ko/names.json'),
                                 source_ids=names, jp_texts=[r['jp'] for r in originals.values()])
    files = {n: (batch / n).read_bytes() for n in ('batch.json', 'context.json', 'draft.json', 'TASK.md', 'HOLD_POLICY.md')}
    for path in sorted((batch / 'source').glob('*.json')):
        files['source/' + path.name] = path.read_bytes()
    files['current/names.json'] = (root / 'translations/ko/names.json').read_bytes()
    files['current/knowledge.jsonl'] = (root / 'translation/knowledge.jsonl').read_bytes()
    files['current/knowledge-hashes.json'] = encode({r['id']: flow.knowledge.record_sha256(r)
                                                   for r in flow.knowledge.load_current(root)})
    targets = set(document['row_ids'])
    for item in document['sources']:
        source = read_json(batch / 'source' / Path(item['file']).name)
        view = [{k: r[k] for k in ('row_id', 'jp', 'kind', 'speaker', 'command', 'voice', 'page_ctrl')} |
                {'target': r['row_id'] in targets, 'scenario_name': item['scenario_name']} for r in source['rows']]
        files['views/' + Path(item['file']).stem + '.jsonl'] = ''.join(
            json.dumps(r, ensure_ascii=False) + '\n' for r in view).encode('utf-8')
        files['reference/' + Path(item['file']).name] = encode(flow.load_state(root, item))
    units = work_units(draft, unit_size)
    files['WORK_UNITS.json'] = encode(units)
    for name in CODE_FILES:
        if name != 'tools/pro_batch.py':
            files[name] = (ROOT / name).read_bytes()
    files['START_HERE_KO.txt'] = (ROOT / 'docs/PRO_START_KO.txt').read_bytes()
    files['RETURN_CONTRACT_KO.md'] = (ROOT / 'docs/PRO_RETURN_KO.md').read_bytes()
    manifest = {'schema': 'monmusu-pro-input-v1', 'export_id': uuid.uuid4().hex, 'created_at': stamp(),
                'batch': selected['batch'], 'plan_id': plan['plan_id'], 'plan_sha256': file_hash(plan_path),
                'code': code_basis(), 'batch_sha256': file_hash(batch / 'batch.json'),
                'context_sha256': file_hash(batch / 'context.json'), 'policy_sha256': flow.POLICY_SHA256,
                'draft_baseline_sha256': file_hash(batch / 'draft.json'), 'row_ids': document['row_ids'],
                'target_rows': len(document['row_ids']), 'source_scenes': len(document['sources']),
                'context_rows': len(originals) - len(targets), 'work_units_sha256': digest(files['WORK_UNITS.json']),
                'names_sha256': digest(files['current/names.json']), 'knowledge_sha256': digest(files['current/knowledge.jsonl']),
                'source_hashes': {k: digest(v) for k, v in files.items() if k.startswith('source/')},
                'files': {k: digest(v) for k, v in files.items()}}
    if codex_team:
        manifest['review_team'] = 'codex'
    files['INPUT_MANIFEST.json'] = encode(manifest)
    raw = zipped(files)
    receipt = {'status': 'EXPORTED', 'export_id': manifest['export_id'], 'batch': selected['batch'],
               'plan_sha256': file_hash(plan_path), 'zip': export_rel + '/INPUT.zip', 'zip_sha256': digest(raw),
               'input_manifest_sha256': digest(files['INPUT_MANIFEST.json']), 'target_rows': len(targets),
               'source_scenes': len(document['sources']), 'work_units': len(units), 'semantic_review': 'NOT_RUN'}
    updates = {export_rel + '/packet/' + n: raw for n, raw in files.items()}
    updates.update({receipt['zip']: raw, export_rel + '/export.json': encode(receipt)})
    publish(root, updates)
    return receipt


def read_return(raw):
    require(len(raw) <= 100_000_000, 'Return ZIP exceeds 100 MB')
    files, folded, total = {}, set(), 0
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        for info in archive.infolist():
            name = info.filename
            path = PurePosixPath(name)
            require(not path.is_absolute() and '\\' not in name and ':' not in name and
                    all(p not in ('', '.', '..') for p in name.rstrip('/').split('/')), 'Unsafe ZIP path')
            require(name.casefold() not in folded, 'Duplicate ZIP path')
            folded.add(name.casefold())
            require((info.external_attr >> 16) & 0o170000 != 0o120000, 'ZIP symlink forbidden')
            total += info.file_size
            require(total <= 100_000_000 and len(folded) <= 5000, 'Return ZIP too large')
            if not info.is_dir():
                files[name] = archive.read(info)
    require('stageA/draft.json' in files or 'CHECKPOINT.json' in files,
            'ZIP must have stageA/draft.json or CHECKPOINT.json at its root (no enclosing RETURN/ directory)')
    if 'REPORT_KO.txt' in files:
        require(files['REPORT_KO.txt'].decode('utf-8-sig').strip(), 'Return report is empty')
    return files


def same_file(root, updates, name, raw):
    path = root / name
    if path.exists():
        require(path.read_bytes() == raw, 'Preserved import file changed: ' + name)
    else:
        updates[name] = raw


def import_return(root, batch, return_path, round_name='pro001'):
    rel = relative(root, batch)
    require(re.fullmatch(r'[A-Za-z0-9_-]+', round_name), 'Invalid round name')
    export = batch / 'pro-export'
    receipt = read_json(export / 'export.json')
    manifest_path = export / 'packet/INPUT_MANIFEST.json'
    require(file_hash(manifest_path) == receipt['input_manifest_sha256'], 'Input manifest changed')
    manifest = packet.verify_packet(export / 'packet')
    require(manifest['batch'] == rel, 'Foreign batch export')
    for name, expected in {'batch.json': manifest['batch_sha256'], 'context.json': manifest['context_sha256'],
                           'HOLD_POLICY.md': manifest['policy_sha256'], **manifest['source_hashes']}.items():
        require(file_hash(batch / name) == expected, 'Native input changed: ' + name)
    raw = return_path.read_bytes()
    return_hash = digest(raw)
    imported = rel + '/pro-returns/' + return_hash
    updates = {}
    same_file(root, updates, imported + '/RETURN.zip', raw)
    publish(root, updates)  # Preserve even malformed/partial returns before inspection.
    files = read_return(raw)
    baseline = read_json(export / 'packet/draft.json')
    required = {'stageA/draft.json', 'stageB/review_delta.json', 'EVIDENCE.json', 'REPORT_KO.txt'}
    if not required <= files.keys():
        partial = (packet.stage_a(baseline, packet.decode(files['stageA/draft.json']))
                   if 'stageA/draft.json' in files else {'counts': {'pending': len(manifest['row_ids'])}, 'errors': []})
        result = dict(partial, status='PARTIAL', missing_files=sorted(required - files.keys()),
                      target_rows=len(manifest['row_ids']), review_status='INCOMPLETE_RETURN_NOT_BOUND',
                      saved=imported, applied=False)
        publish(root, {imported + '/assessment.json': encode(result)})
        return result
    stage_raw = files['stageA/draft.json']
    stage = packet.decode(stage_raw)
    delta = packet.decode(files['stageB/review_delta.json'])
    evidence = packet.decode(files['EVIDENCE.json'])
    assessment = packet.evaluate(manifest, file_hash(manifest_path), baseline, stage_raw, delta, evidence,
                                 read_json(export / 'packet/WORK_UNITS.json'))
    publish(root, {imported + '/assessment.json': encode(assessment)})
    if assessment['status'] != 'COMPLETE_RETURN':
        return dict(assessment, saved=imported, applied=False)
    import_path = batch / 'pro-import.json'
    # Repacking may change ZIP timestamps. Bind to the exact bytes of every contained file.
    content_hash = digest(encode({name: digest(content) for name, content in files.items()}))
    identity = {'schema': 'monmusu-pro-import-v1', 'return_content_sha256': content_hash, 'export_id': manifest['export_id'],
                'input_manifest_sha256': file_hash(manifest_path), 'stage_a_file_sha256': digest(stage_raw),
                'round': round_name, 'review_id': delta['review_id']}
    if import_path.exists():
        require(read_json(import_path)['identity'] == identity, 'Another return/round already owns this batch import; preserve it')
    else:
        require(file_hash(batch / 'draft.json') == manifest['draft_baseline_sha256'], 'Local draft edited since export')
        require(not (batch / 'reviews' / round_name).exists(), 'Round already exists outside this import')
        require(not (root / flow.receipt_path(delta['review_id'])).exists(), 'Review ID already used by another import')
        publish(root, {rel + '/pro-import.json': encode({'identity': identity}),
                       imported + '/draft-before.json': (batch / 'draft.json').read_bytes()})
    require(file_hash(batch / 'draft.json') in {manifest['draft_baseline_sha256'], digest(stage_raw)},
            'Local draft conflicts with this return')
    updates = {}
    for name, content in files.items():
        same_file(root, updates, imported + '/files/' + name, content)
    publish(root, updates)
    # One recoverable transaction installs Stage A. Its journal/identity survives interruptions.
    publish(root, {rel + '/draft.json': stage_raw}, {rel + '/draft.json': file_hash(batch / 'draft.json')})
    prepared = flow.prepare_review(root, batch, round_name)
    require(prepared['status'] in {'PRO_REVIEW_READY', 'REVIEW_PRESERVED'},
            'Native review cannot include these rows: ' + json.dumps(prepared, ensure_ascii=False))
    review_path = batch / 'reviews' / round_name / 'review.json'
    binding = read_json(review_path.parent / 'binding.json')
    frozen = read_json(review_path.parent / 'draft.json')
    require(binding['row_ids'] == manifest['row_ids'] and frozen['rows'] == stage['rows'] and
            binding['draft_rows'] == {r['row_id']: digest(encode(r)) for r in stage['rows']},
            'Native snapshot differs from the Stage A actually reviewed')
    pending = {'schema': 'monmusu-novel-pro-review-v1', 'batch_sha256': manifest['batch_sha256'],
               'policy_sha256': flow.POLICY_SHA256, 'binding_sha256': file_hash(review_path.parent / 'binding.json'),
               'review_id': '', 'pro_review_complete': False, 'knowledge_review': '', 'notes': '',
               'rows': [dict(r, review_status='pending', review_note='') for r in stage['rows']],
               'changes': copy.deepcopy(stage['changes'])}
    final = copy.deepcopy(pending)
    for key in ('review_id', 'pro_review_complete', 'knowledge_review', 'notes', 'changes'):
        final[key] = delta[key]
    for row, reviewed in zip(final['rows'], delta['rows']):
        row.update(reviewed)  # Only explicitly supplied review fields; Stage A remains unchanged.
    current = read_json(review_path)
    require(current == pending or current == final, 'Existing native review was edited; refusing overwrite')
    # Check preimages again on resumed imports through the same native gate.
    publish(root, {review_path.relative_to(root).as_posix(): encode(final)},
            {review_path.relative_to(root).as_posix(): file_hash(review_path)})
    result = flow.apply_review(root, batch, review_path, check_only=True)
    flow.checkpoint(root, batch)
    publish(root, {imported + '/check.json': encode(result)})
    return dict(result, imported=imported, round=round_name, apply_command=
                f'python -X utf8 tools/update/cli.py novel apply --batch {rel} --round {round_name}')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    actions = parser.add_subparsers(dest='command', required=True)
    plan = actions.add_parser('plan')
    plan.add_argument('--out', type=Path, required=True)
    plan.add_argument('--target', type=int, default=3000)
    plan.add_argument('--prefix', default='pro-b')
    export = actions.add_parser('export')
    export.add_argument('--plan', type=Path, required=True)
    export.add_argument('--batch-id')
    export.add_argument('--unit-size', type=int, default=200)
    imp = actions.add_parser('import')
    imp.add_argument('--batch', type=Path, required=True)
    imp.add_argument('--return-zip', type=Path, required=True)
    imp.add_argument('--round', default='pro001')
    args = parser.parse_args(argv)
    root = args.root.resolve()
    try:
        flow.policy(root)
        with workspace_lock(root):
            if args.command == 'plan':
                result = make_plan(root, root / args.out, args.target, args.prefix)
            elif args.command == 'export':
                result = export_batch(root, root / args.plan, args.batch_id, args.unit_size)
            else:
                result = import_return(root, (root / args.batch).resolve(), root / args.return_zip, args.round)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 3 if result['status'] == 'PARTIAL' else 0
    except (ValueError, OSError, KeyError, TypeError, zipfile.BadZipFile) as error:
        print(json.dumps({'status': 'ERROR', 'reason': str(error)}, ensure_ascii=False))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
