"""Offline source-update planning, conservative state migration, and portable backups."""
import argparse
from collections import Counter, defaultdict
import copy
import json
from pathlib import Path, PurePosixPath
import stat
import zipfile

import novel_workflow as flow
from novel_storage import atomic_write, digest, encode, file_hash, publish, read_json, require, workspace_lock

DATA_DIRS = ('translation/novel', 'translation/state', 'work/novels',
             'translations/ko', 'knowledge-layer/provenance/current-changes')
DATA_FILES = ('HOLD_POLICY.md', 'translation/knowledge.jsonl', 'translation/holds.jsonl')
CODE_FILES = ('tools/novel_workflow.py', 'tools/novel_storage.py', 'tools/novel_api.py',
              'tools/novel_wire.py', 'tools/novel_usage.py', 'tools/novel_batch.py',
              'tools/novel_campaign.py', 'tools/novel_maintenance.py', 'tools/translation_knowledge.py',
              'tools/update/cli.py', 'tools/novel_input.py')


def data_files(root, exclude=None):
    result = {p for name in DATA_FILES if (p := root / name).is_file()}
    for name in DATA_DIRS:
        for p in (root / name).rglob('*'):
            if p.is_file() and p.name != '.workflow.lock' and not p.name.endswith('.tmp'):
                require(p.name != '.env' and not p.name.startswith('.env.') and p.suffix.lower() not in ('.pem', '.key'),
                        'Credential-like file found in workflow data; exclude it before backup/update')
                if exclude is None or not p.is_relative_to(exclude):
                    require(not p.is_symlink(), 'Data symlinks are not portable backup inputs')
                    result.add(p)
    return sorted(result)


def fingerprint(root, paths):
    return {p.relative_to(root).as_posix(): file_hash(p) for p in paths}


def backup(root, out):
    flow.policy(root)
    flow.verify_all(root)
    require(not out.exists() and out.suffix == '.zip', 'Backup requires a new .zip path')
    require(not any(out.is_relative_to(root / d) for d in DATA_DIRS), 'Backup must be outside the backed-up data trees')
    paths = data_files(root) + [root / p for p in CODE_FILES if (root / p).is_file()]
    before = fingerprint(root, paths)
    out.parent.mkdir(parents=True, exist_ok=True)
    temporary = out.with_suffix('.zip.tmp')
    require(not temporary.exists(), 'Unfinished backup exists; preserve and use another output')
    with zipfile.ZipFile(temporary, 'x', zipfile.ZIP_DEFLATED) as archive:
        for p in paths:
            archive.write(p, p.relative_to(root).as_posix())
        archive.writestr('BACKUP.json', encode({'schema': 'monmusu-novel-backup-v1', 'files': before,
            'policy_sha256': flow.POLICY_SHA256, 'secret_environment_exported': False,
            'raw_extractor_snapshot': 'NOT_INCLUDED; preserve the original extracted snapshot separately'}))
    require(before == fingerprint(root, paths) and set(paths) == set(data_files(root) + [root / p for p in CODE_FILES if (root / p).is_file()]),
            'Data changed during backup; unfinished archive retained')
    inspect_backup(temporary)
    temporary.rename(out)
    return {'status': 'BACKUP_VERIFIED', 'path': str(out), 'files': len(paths), 'sha256': file_hash(out)}


def permitted(name):
    # Read-only compatibility for code carried in pre-split offline backups.
    return name in DATA_FILES + CODE_FILES + ('extractor/novel_intake.py', 'extractor/core.py') or any(name.startswith(d + '/') for d in DATA_DIRS)


def inspect_backup(path):
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        names = [p.filename for p in entries]
        require(len(names) == len(set(names)) == len({n.casefold() for n in names}), 'Duplicate/case-colliding ZIP paths')
        manifest = json.loads(archive.read('BACKUP.json'))
        require(manifest['schema'] == 'monmusu-novel-backup-v1' and
                manifest['policy_sha256'] == flow.POLICY_SHA256, 'Invalid backup policy/schema')
        require(set(names) == set(manifest['files']) | {'BACKUP.json'}, 'Unexpected backup entry')
        for info in entries:
            name = info.filename
            parts = PurePosixPath(name).parts
            require(name and '\\' not in name and ':' not in name and not name.startswith('/')
                    and PurePosixPath(name).as_posix() == name
                    and all(p not in ('', '.', '..') and p == p.rstrip(' .') for p in parts)
                    and not any(c in name for c in '*?<>|"') and all(ord(c) >= 32 for c in name), 'Unsafe ZIP path')
            reserved = {'CON', 'PRN', 'AUX', 'NUL'} | {prefix + n for prefix in ('COM', 'LPT') for n in '123456789¹²³'}
            require(not any(p.split('.')[0].upper() in reserved for p in parts), 'Reserved ZIP path')
            require(not any(parent.as_posix() in manifest['files'] for parent in PurePosixPath(name).parents), 'ZIP file/directory collision')
            require(not stat.S_ISLNK(info.external_attr >> 16), 'ZIP symlink not allowed')
            if name != 'BACKUP.json':
                require(permitted(name), 'Backup contains an unexpected file')
                require(digest(archive.read(name)) == manifest['files'][name], 'Backup checksum mismatch: ' + name)
        require(manifest['files'].get('HOLD_POLICY.md') == flow.POLICY_SHA256, 'Backup canonical policy changed')
    return manifest


def restore(path, destination):
    manifest = inspect_backup(path)  # Validate ALL entries before writing anything.
    require(not destination.exists() or not any(destination.iterdir()), 'Restore requires an empty directory')
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path) as archive:
        for name in manifest['files']:
            target = (destination / name).resolve()
            require(target.is_relative_to(destination.resolve()), 'Restore escaped its destination')
            atomic_write(target, archive.read(name))
    flow.verify_all(destination)
    require(all(file_hash(destination / name) == sha for name, sha in manifest['files'].items()), 'Restored file mismatch')
    return {'status': 'RESTORED_VERIFIED', 'destination': str(destination), 'files': len(manifest['files'])}


def semantic_row(row):
    return {k: v for k, v in row.items() if k != 'row_id'}


def same_scene(a, b):
    return a['scenario_name'] == b['scenario_name'] and a['headers'] == b['headers'] and \
        [semantic_row(r) for r in a['rows']] == [semantic_row(r) for r in b['rows']]


def continuation_matches(old, new):
    """Locate draft candidates, never approvals. Keep location checks in the runtime unchanged."""
    if old['scenario_name'] != new['scenario_name']:
        return {}
    before = {(r['grid_index'], r['row_index_0based']): r for r in old['rows']}
    matches = {}
    for row in new['rows']:
        prior = before.get((row['grid_index'], row['row_index_0based']))
        if prior and semantic_row(prior) == semantic_row(row):
            matches[row['row_id']] = (prior, 'same_position')
    if old['headers'] != new['headers']:
        return matches

    # Allow only a single ordered run of unique dialogue matches within a
    # linear grid. Exclude locations, but keep all original fields and tags.
    positions = {'row_id', 'row_index_0based', 'physical_line_1based', 'serialized_row_index',
                 'message_index_0based', 'grid_message_index_0based'}

    def grids(scene):
        by_grid = defaultdict(list)
        for r in scene['rows']:
            by_grid[r['grid_index']].append(r)
        return by_grid

    previous, current = grids(old), grids(new)
    for grid in previous.keys() & current.keys():
        left, right = previous[grid], current[grid]
        if any(r['kind'] != 'dialogue' or r['command'] for r in left + right):
            continue
        a, b = (Counter(r['jp'] for r in rows) for rows in (left, right))
        unique = {r['jp']: i for i, r in enumerate(left) if a[r['jp']] == b[r['jp']] == 1}
        pairs = {}
        for i, row in enumerate(right):
            j = unique.get(row['jp'])
            if j is not None and set(left[j]) == set(row) and all(
                    row[k] == left[j][k] for k in row.keys() - positions):
                pairs[i] = j
        # Do not choose a side of a reorder, nor trust an isolated short line.
        if list(pairs.values()) != sorted(pairs.values()):
            continue
        for i, j in pairs.items():
            if pairs.get(i-1) == j-1 or pairs.get(i+1) == j+1:
                matches.setdefault(right[i]['row_id'], (left[j], 'ordered_shift'))
    return matches


def source_plan(root, snapshot, folder):
    flow.verify_all(root)
    flow.batch_relative(root, folder)
    require(not folder.exists(), 'Use a new source-update plan directory')
    old = flow.catalog(root)
    manifest = flow.intake.run('generate', snapshot, folder / 'input')
    old_by_name = {s['scenario_name']: s for s in old['scenarios']}
    new_by_name = {s['scenario_name']: s for s in manifest['scenarios']}
    differences = []
    for name in sorted(old_by_name.keys() | new_by_name.keys()):
        previous, new = old_by_name.get(name), new_by_name.get(name)
        kind = 'added' if previous is None else 'removed' if new is None else 'changed'
        if previous and new:
            a = flow.source_document(flow.get_document(root, previous))
            b = flow.source_document(read_json(folder / 'input' / new['file']))
            if same_scene(a, b):
                kind = 'unchanged'
        differences.append({'scenario_name': name, 'kind': kind,
                            'previous_rows': previous['row_count'] if previous else 0,
                            'next_rows': new['row_count'] if new else 0})
    value = {'schema': 'monmusu-source-update-plan-v1', 'snapshot': str(snapshot),
             'policy_sha256': flow.POLICY_SHA256, 'differences': differences,
             'before': fingerprint(root, data_files(root, exclude=folder)),
             'staged': fingerprint(folder, sorted((folder / 'input').rglob('*.json'))),
             'implementation': {name: file_hash(root / name) for name in CODE_FILES},
             'approval_rule': 'Only whole-scene identical source/control/position context inherits reviewed state; changed scenes require PRO again'}
    atomic_write(folder / 'plan.json', encode(value))
    return {'status': 'SOURCE_UPDATE_PLANNED', 'plan_sha256': file_hash(folder / 'plan.json'),
            'counts': dict(__import__('collections').Counter(d['kind'] for d in differences)),
            'plan': str(folder / 'plan.json')}


def evidence_index(root, source_hashes):
    """Read each draft/run once, even when thousands of source scenes change."""
    drafts, api_rows, proposals = {}, {}, {}
    # Historical files are candidate evidence only. Never use a retired policy for apply.
    evidence_policies = {flow.POLICY_SHA256}
    for revision in (root / 'translation/state/policy-revisions').glob('*/approval.json'):
        record = read_json(revision)
        if (record.get('schema') == 'monmusu-policy-revision-v1'
                and record.get('policy_sha256') == flow.POLICY_SHA256
                and record.get('old_policy_sha256')
                and record['old_policy_sha256'] == file_hash(revision.parent / 'policy-before.md')):
            evidence_policies.add(record['old_policy_sha256'])
    for path in sorted((root / 'work/novels').glob('*/draft.json')):
        if flow.batch_fixture(root, path.parent):
            continue  # Fixture observations never become source-update evidence.
        batch = read_json(path.parent / 'batch.json')
        matching_hashes = {s['document_sha256'] for s in batch['sources']} & source_hashes
        if not matching_hashes:
            continue
        draft = read_json(path)
        context = read_json(path.parent / 'context.json')
        require(file_hash(path.parent / 'context.json') == batch['context_sha256'], 'Prior batch context changed')
        if draft['changes']:
            for sha in matching_hashes:
                proposals.setdefault(sha, []).append({'basis': 'previous_draft', 'file': path.relative_to(root).as_posix(),
                    'file_sha256': file_hash(path), 'context': context, 'changes': draft['changes']})
        for row in draft['rows']:
            if any(row.get(k) for k in ('ko', 'reason', 'notes')):
                value = {k: row[k] for k in ('ko', 'hold', 'reason', 'notes')}
                value.update(basis='previous_draft', batch=path.parent.relative_to(root).as_posix())
                drafts.setdefault(row['row_id'], []).append((digest(encode(flow.source_row(row))), value))
        # A returned PRO file can contain corrections not yet applied locally.
        for review_path in sorted((path.parent / 'reviews').glob('*/review.json')):
            review = read_json(review_path)
            binding = read_json(review_path.parent / 'binding.json')
            frozen = read_json(review_path.parent / 'draft.json')['rows']
            require(review['batch_sha256'] == file_hash(path.parent / 'batch.json') == binding['batch_sha256']
                    and review['binding_sha256'] == file_hash(review_path.parent / 'binding.json')
                    and review['policy_sha256'] == batch['policy_sha256'] == file_hash(path.parent / 'HOLD_POLICY.md')
                    and review['policy_sha256'] in evidence_policies, 'Prior PRO binding changed')
            require({r['row_id']: digest(encode(r)) for r in frozen} == binding['draft_rows']
                    and [r['row_id'] for r in review['rows']] == binding['row_ids'], 'Prior PRO coverage changed')
            originals = {r['row_id']: flow.source_row(r) for r in frozen}
            for row in review['rows']:
                protected = {k: v for k, v in row.items() if k not in flow.REVIEW_FIELDS}
                require(protected == originals[row['row_id']], 'Prior PRO source fields changed')
                candidate = {k: row[k] for k in ('ko', 'hold', 'reason', 'notes')}
                candidate.update(basis='previous_pro_file', file=review_path.relative_to(root).as_posix(),
                    review_id=review['review_id'], policy_sha256=review['policy_sha256'], review_status=row['review_status'],
                    pro_review_complete=review['pro_review_complete'], review_note=row['review_note'])
                drafts.setdefault(row['row_id'], []).append((digest(encode(protected)), candidate))
            if review['changes']:
                for sha in matching_hashes:
                    proposals.setdefault(sha, []).append({'basis': 'previous_pro_file',
                        'file': review_path.relative_to(root).as_posix(), 'file_sha256': file_hash(review_path),
                        'review_id': review['review_id'], 'pro_review_complete': review['pro_review_complete'],
                        'knowledge_review': review['knowledge_review'], 'context': context, 'changes': review['changes']})
    # Paid results may not have been imported before the source update.
    import novel_api as api
    for path in sorted((root / 'work/novels').glob('*/plan.json')):
        saved = read_json(path)
        if saved.get('schema') not in {'monmusu-api-plan-v1', 'monmusu-api-plan-v2'}:
            continue
        flow.guard_fixture(root, saved)
        if saved.get('offline_fixture'):
            continue
        matching = [j for j in saved['jobs'] if digest(encode(j['source'])) in source_hashes]
        if not matching:
            continue
        _, run_state = api.load(path.parent)
        for job in matching:
            source_hash = digest(encode(job['source']))
            rows, changes, _ = api.results(path.parent, run_state, job)
            if changes:
                proposals.setdefault(source_hash, []).append({'basis': 'saved_api', 'run': path.parent.relative_to(root).as_posix(),
                    'plan_sha256': run_state['plan_sha256'], 'job_id': job['id'], 'context': job['context'], 'changes': changes})
            for attempt in run_state['attempts']:
                if attempt['job_id'] == job['id'] and attempt.get('response_sha256'):
                    require(file_hash(path.parent / 'responses' / (attempt['id'] + '.json')) == attempt['response_sha256'], 'Saved API response changed')
            for rid, row in rows.items():
                value = {k: row[k] for k in ('ko', 'hold', 'reason', 'notes')}
                value.update(basis='saved_api', run=path.parent.relative_to(root).as_posix(), job_id=job['id'])
                api_rows.setdefault(source_hash, {}).setdefault(rid, []).append(value)
    return drafts, api_rows, proposals


def source_candidates(item, source, state, evidence):
    """Match exact protected row fields; repeated JP is never an identity key."""
    drafts, api_rows, _ = evidence
    candidates = {}
    for rid, row in state['rows'].items():
        candidates.setdefault(rid, []).append({'ko': row['ko'] or '', 'hold': row['hold'], 'reason': row['reason'],
            'notes': row['review_note'], 'basis': 'previous_review', 'review_id': row['review_id']})
    for row in source['rows']:
        expected = digest(encode(dict(row, scenario_name=item['scenario_name'], source_id=item['source_id'])))
        for row_hash, value in drafts.get(row['row_id'], []):
            if row_hash == expected:
                candidates.setdefault(row['row_id'], []).append(value)
    for rid, values in api_rows.get(digest(encode(source)), {}).items():
        candidates.setdefault(rid, []).extend(values)
    return candidates


def source_apply(root, folder, approved_sha):
    flow.policy(root)
    flow.batch_relative(root, folder)
    require(file_hash(folder / 'plan.json') == approved_sha, 'Exact source-update plan approval required')
    plan = read_json(folder / 'plan.json')
    require(plan['schema'] == 'monmusu-source-update-plan-v1' and plan['policy_sha256'] == flow.POLICY_SHA256, 'Invalid source-update plan')
    if (folder / 'receipt.json').exists():
        receipt = read_json(folder / 'receipt.json')
        require(receipt['plan_sha256'] == approved_sha, 'Receipt binding changed')
        flow.verify_all(root)
        return dict(receipt, status='SOURCE_UPDATE_ALREADY_APPLIED')
    require(plan['before'] == fingerprint(root, data_files(root, exclude=folder)), 'Work changed since update plan; preserve this plan and prepare another')
    require(plan['staged'] == fingerprint(folder, sorted((folder / 'input').rglob('*.json'))), 'Staged source changed')
    require(all(file_hash(root / name) == sha for name, sha in plan['implementation'].items()), 'Migration code changed; prepare another plan')
    flow.verify_all(root)
    manifest = flow.intake.run('verify', Path(plan['snapshot']), folder / 'input')
    old_catalog = flow.catalog(root)
    old_by_name = {s['scenario_name']: s for s in old_catalog['scenarios']}
    kinds = {d['scenario_name']: d['kind'] for d in plan['differences']}
    updates, next_items, next_states, documents, continuations, mappings = {}, [], {}, {}, [], []
    evidence, references = None, {}
    for entry in manifest['scenarios']:
        name = entry['scenario_name']
        raw = read_json(folder / 'input' / entry['file'])
        source = flow.source_document(raw)
        item = dict(entry, document_sha256=digest(encode(source)))
        next_items.append(item)
        documents[name] = source
        old_item = old_by_name.get(name)
        old_source = flow.source_document(flow.get_document(root, old_item)) if old_item else None
        old_state = flow.load_state(root, old_item) if old_item else {'rows': {}}
        state = {'schema': 'monmusu-novel-row-state-v1', 'scenario_name': name,
                 'source_id': item['source_id'], 'document_sha256': item['document_sha256'], 'rows': {}}
        if kinds[name] == 'unchanged':
            require(same_scene(old_source, source), 'Unchanged scene proof failed')
            for a, b in zip(old_source['rows'], source['rows'], strict=True):
                if a['row_id'] in old_state['rows']:
                    state['rows'][b['row_id']] = dict(old_state['rows'][a['row_id']], row_id=b['row_id'], jp_sha256=b['jp_sha256'])
                    mappings.append({'old_row_id': a['row_id'], 'new_row_id': b['row_id'],
                                     'review_id': state['rows'][b['row_id']]['review_id']})
        if old_item:
            previous_raw = flow.get_document(root, old_item)
            previous_at = {(r['grid_index'], r['row_index_0based']): r for r in previous_raw['rows']}
            for row in raw['rows']:
                previous = previous_at.get((row['grid_index'], row['row_index_0based']))
                if previous and semantic_row({k: v for k, v in previous.items() if k not in flow.intake.EDITABLE}) == semantic_row({k: v for k, v in row.items() if k not in flow.intake.EDITABLE}):
                    for field in flow.intake.EDITABLE:
                        require(isinstance(previous[field], str), 'Invalid existing intake edit; preserve and repair it first')
                        row[field] = previous[field]
        raw_staged = read_json(folder / 'input' / entry['file'])
        updates['translation/novel/' + entry['file']] = (folder / 'input' / entry['file']).read_bytes() if raw == raw_staged else encode(raw)
        next_states[name] = state
        state_name = flow.state_path(item)
        updates[state_name] = encode(state) if state['rows'] else None
        target = 'translations/ko/novels/' + Path(item['file']).name
        updates[target] = encode(flow.reviewed_payload(item, source, state)) if state['rows'] else None
        if old_item and old_item != item:
            if evidence is None:
                evidence = evidence_index(root, {s['document_sha256'] for s in old_catalog['scenarios']})
            candidates = source_candidates(old_item, old_source, old_state, evidence)
            pending_changes = evidence[2].get(old_item['document_sha256'], [])
            if candidates or pending_changes:
                references[name] = {'previous_source': old_source, 'candidates': candidates,
                                    'proposal_evidence': pending_changes, 'semantic_review': 'NOT_RUN'}
                continuations.append((item, source, raw, state, old_source, candidates, pending_changes))
    next_names = {s['scenario_name'] for s in next_items}
    for name, old_item in old_by_name.items():
        if name not in next_names:
            for relative in ('translation/novel/' + old_item['file'], flow.state_path(old_item),
                             'translations/ko/novels/' + Path(old_item['file']).name):
                updates[relative] = None
    updates['translation/novel/manifest.json'] = (folder / 'input/manifest.json').read_bytes()
    new_catalog = {'schema': old_catalog['schema'], 'policy_sha256': flow.POLICY_SHA256,
                   'manifest_sha256': digest(updates['translation/novel/manifest.json']),
                   'scenario_count': len(next_items), 'row_count': sum(s['row_count'] for s in next_items), 'scenarios': next_items}
    updates['translation/state/catalog.json'] = encode(new_catalog)
    history_path = root / 'translation/state/source-history.json'
    historical = set(read_json(history_path)['scenario_names']) if history_path.exists() else set()
    updates['translation/state/source-history.json'] = encode({'scenario_names': sorted(historical | old_by_name.keys() | next_names)})
    override_path = root / 'translation/state/knowledge-scope-overrides.json'
    overrides = read_json(override_path) if override_path.exists() else {}
    affected = {name for name, kind in kinds.items() if kind in ('changed', 'removed')}
    for record in flow.knowledge.load_current(root):
        if affected.intersection(record['source_ids']):
            overrides[record['id']] = flow.knowledge.record_sha256(record)
    updates['translation/state/knowledge-scope-overrides.json'] = encode(overrides)
    held = []
    for item in next_items:
        for row in documents[item['scenario_name']]['rows']:
            saved = next_states[item['scenario_name']]['rows'].get(row['row_id'])
            if saved and saved['hold']:
                held.append({k: row[k] for k in ('row_id', 'jp_sha256', 'grid_index', 'row_index_0based', 'physical_line_1based', 'message_index_0based')} |
                            {'scenario_name': item['scenario_name'], 'source_id': item['source_id'], 'reason': saved['reason'],
                             'review_id': saved['review_id'], 'policy_sha256': flow.POLICY_SHA256,
                             'placeholder': f"[{item['scenario_name']} - {row['message_index_0based'] + 1}행 HOLD]"})
    updates['translation/holds.jsonl'] = ''.join(json.dumps(r, ensure_ascii=False, sort_keys=True) + '\n' for r in sorted(held, key=lambda r: r['row_id'])).encode('utf-8')
    # Build continuation drafts now, in the same recoverable transaction as the source switch.
    continuation_paths = []
    for item, source, raw, state, old_source, candidates, pending_changes in continuations:
        rel = 'work/novels/update-' + approved_sha[:12] + '-' + digest(item['scenario_name'].encode())[:12]
        require(not (root / rel).exists(), 'Continuation destination already exists')
        positions = continuation_matches(old_source, source)
        rows, matched, correspondences = [], {}, []
        for row in source['rows']:
            if row['row_id'] in state['rows']:
                continue
            previous, basis = positions.get(row['row_id'], (None, None))
            choices = candidates.get(previous['row_id'], []) if previous else []
            if previous:
                correspondences.append(dict(old_row_id=previous['row_id'], new_row_id=row['row_id'],
                                            jp_sha256=row['jp_sha256'], basis=basis))
            ready = []
            for candidate in choices:
                try:
                    require(all(isinstance(candidate[k], str) for k in ('ko', 'reason', 'notes')), 'Invalid candidate fields')
                    flow.check_translation(dict(row, ko=candidate['ko'], hold=candidate['hold'], reason=candidate['reason']))
                    if not any(all(c[k] == candidate[k] for k in ('ko', 'hold', 'reason')) for c in ready):
                        ready.append(candidate)
                except (ValueError, KeyError, TypeError):
                    pass
            original_raw = next(r for r in raw['rows'] if r['row_id'] == row['row_id'])
            draft_row = dict(row, scenario_name=item['scenario_name'], source_id=item['source_id'], ko=original_raw['ko'],
                             hold=None, reason='', notes=original_raw['review_note'], translation_status='pending')
            reviewed = [c for c in ready if c['basis'] == 'previous_review']
            pro_candidates = [c for c in ready if c['basis'] == 'previous_pro_file' and c.get('review_status') == 'approved'
                              and c.get('pro_review_complete') is True and c.get('review_id')]
            selected = reviewed if len(reviewed) == 1 else pro_candidates if len(pro_candidates) == 1 else ready
            if len(selected) == 1:
                draft_row.update({k: selected[0][k] for k in ('ko', 'hold', 'reason', 'notes')}, translation_status='drafted')
            elif choices:
                draft_row['notes'] = '이전 초벌 후보를 source-update-candidates.json에서 확인하고 초벌 선택 후 PRO 검수 필요.'
            if choices:
                matched[row['row_id']] = choices
            rows.append(draft_row)
        if not rows:
            continue
        context = flow.context_for(root, [source], 40000)
        # The projection must also reflect the migration's newly invalidated evidence.
        refs = [r['id'] for r in context['knowledge']['records'] if overrides.get(r['id']) == flow.knowledge.record_sha256(r)]
        context['knowledge']['reference_only_ids'] = sorted(refs)
        for identity in refs:
            context['knowledge']['effective_authority'][identity] = 'reference'
        context['knowledge']['required_term_ids'] = [i for i in context['knowledge']['required_term_ids'] if i not in refs]
        ids = [r['row_id'] for r in rows]
        document = {'schema': flow.SCHEMA, 'policy_sha256': flow.POLICY_SHA256, 'sources': [item], 'target_preimages': dict.fromkeys(ids),
                    'context_sha256': digest(encode(context)), 'row_ids': ids, 'text_rules': 'monmusu-exact-controls-v1'}
        updates.update({rel + '/batch.json': encode(document), rel + '/context.json': encode(context), rel + '/HOLD_POLICY.md': flow.policy(root),
            rel + '/TASK.md': flow.TASK.encode('utf-8'), rel + '/source/' + Path(item['file']).name: encode(source),
            rel + '/draft.json': encode({'schema': 'monmusu-novel-draft-v1', 'batch_sha256': digest(encode(document)), 'rows': rows, 'changes': []}),
            rel + '/position-matches.json': encode({'scenario_name': item['scenario_name'], 'plan_sha256': approved_sha,
                                                    'matches': correspondences, 'semantic_review': 'NOT_RUN'}),
            rel + '/source-update-candidates.json': encode({'plan_sha256': approved_sha, 'previous_source': old_source, 'candidates': candidates,
                'proposal_evidence': pending_changes,
                'matched_candidates': matched, 'semantic_review': 'NOT_RUN', 'note': 'Changed scene context invalidates old approval; all suggestions need PRO again.'})})
        continuation_paths.append(rel)
    base = folder.relative_to(root).as_posix()
    updates[base + '/reference-evidence.json'] = encode({'schema': 'monmusu-source-update-evidence-v1',
        'plan_sha256': approved_sha, 'scenes': references, 'semantic_review': 'NOT_RUN',
        'note': 'Historical approvals and changes are evidence only. Reconcile current preimages and obtain a new PRO decision.'})
    for name, raw in list(updates.items()):
        old_hash = file_hash(root / name)
        if old_hash is not None and old_hash != (digest(raw) if raw is not None else None):
            updates[base + '/before/' + name] = (root / name).read_bytes()
    receipt = {'status': 'SOURCE_UPDATE_APPLIED_LOCAL', 'plan_sha256': approved_sha, 'differences': plan['differences'],
               'inherited_review_rows': len(mappings), 'row_mappings': mappings, 'continuations': continuation_paths,
               'reference_evidence': base + '/reference-evidence.json',
               'knowledge_reference_only_ids': sorted(overrides), 'git_cdn': 'NOT_RUN'}
    updates[base + '/receipt.json'] = encode(receipt)
    require(plan['before'] == fingerprint(root, data_files(root, exclude=folder)), 'Work changed during migration')
    previous = {name: file_hash(root / name) for name in updates}
    publish(root, updates, previous)
    flow.verify_all(root)
    return receipt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=flow.ROOT)
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('backup')
    p.add_argument('--out', type=Path, required=True)
    p = sub.add_parser('restore')
    p.add_argument('--archive', type=Path, required=True)
    p.add_argument('--destination', type=Path, required=True)
    p = sub.add_parser('update-plan')
    p.add_argument('--snapshot', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p = sub.add_parser('update-apply')
    p.add_argument('--plan', type=Path, required=True)
    p.add_argument('--approve-plan', required=True)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    try:
        with workspace_lock(root):
            if args.command == 'backup':
                result = backup(root, (root / args.out).resolve())
            elif args.command == 'restore':
                result = restore((root / args.archive).resolve(), (root / args.destination).resolve())
            elif args.command == 'update-plan':
                result = source_plan(root, (root / args.snapshot).resolve(), (root / args.out).resolve())
            else:
                result = source_apply(root, (root / args.plan).resolve(), args.approve_plan)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, KeyError, TypeError, zipfile.BadZipFile) as error:
        print(json.dumps({'status': 'ERROR', 'reason': str(error)}, ensure_ascii=False))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
