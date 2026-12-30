"""Prepare a local Master-only increment in an isolated copy of an existing plan."""
from collections import Counter, defaultdict
import gzip
import json
import re
import shutil

from novel_storage import atomic_write, digest, encode, read_json, require, workspace_lock
import master_selection as selection

JP = re.compile(r'[\u3040-\u30ff\u3400-\u9fff]')

def strings(value, pointer=''):
    if isinstance(value, str):
        yield pointer, value
    elif isinstance(value, dict):
        for key, child in value.items():
            yield from strings(child, pointer + '/' + key.replace('~', '~0').replace('/', '~1'))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from strings(child, pointer + '/' + str(index))


def field_path(pointer):
    """Serialized field path; [] means every array item, never an ID substitution."""
    parts = pointer.strip('/').split('/')
    result = []
    for part in parts:
        if part.isdigit() and result:
            result[-1] += '[]'
        else:
            result.append(part.replace('~1', '/').replace('~0', '~'))
    return '.'.join(result)




SOURCE = 'translation/ui/source'
PLAN = 'work/master/pro-plan'


def records(path):
    """Verified, offline table records from an explicit local export."""
    with gzip.open(path, 'rt', encoding='utf8') as stream:
        rows = json.load(stream)
    require(isinstance(rows, list) and rows, 'Missing Master records')
    for tree, cls, sid in rows:
        require(isinstance(tree, dict) and isinstance(tree.get('m_Name'), str)
                and isinstance(cls, str) and re.fullmatch(r'[0-9a-f]{64}:[0-9]+_-?[0-9]+', sid),
                'Invalid Master record')
        yield tree, cls, sid


def extracted(rows, known):
    """Collect current identities separately from the historical authoring union."""
    active, tables, added, contexts = set(), {}, {}, {}
    bindings = defaultdict(list)
    for tree, cls, sid in rows:
        table = tree['m_Name']
        require(table not in tables, 'Duplicate Master table ' + table)
        tables[table] = {'table': table, 'class': cls, 'preferred_source_id': sid}
        values = list(strings(tree))
        paths = {field_path(p) for p, j in values if JP.search(j)
                 and not p.startswith(('/m_Name', '/m_Script', '/m_GameObject'))}
        for pointer, jp in values:
            if not jp:
                continue
            field = field_path(pointer)
            if field not in paths:
                continue
            key = (table, field, jp)
            active.add(key)
            if known is None or key in known:
                continue
            added.setdefault(table, {}).setdefault(field, {})[jp] = ''
            bindings[key].append(dict(table=table, field=field, jp=jp, pointer=pointer, source_id=sid))
            if sid not in contexts:
                contexts[sid] = gzip.compress(encode(tree), compresslevel=1, mtime=0)
    return active, tables, added, contexts, bindings


def pairs(data):
    return {(t, f, j) for t, fields in data.items() for f, values in fields.items() for j in values}


def merge(root, stage, previous, current, version):
    """Preserve applied batches, their source references, and any retired pairs."""
    def put(name, value):
        atomic_write(stage / name, value if isinstance(value, bytes) else encode(value))

    def copy(name):
        dest = stage / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / name, dest)

    plan = read_json(root / PLAN / 'plan.json')
    original = (root / SOURCE / 'master.json').read_bytes()
    require(plan['source_sha256'] == digest(original), 'Master plan and authoring source disagree')
    master = json.loads(original)
    known = pairs(master)
    require(len(known) == plan['source_rows'], 'Master history count disagrees with plan')
    require(not (previous - known), 'Previous Master snapshot contains unplanned input')
    active, now, added, contexts, bindings = extracted(current, known)
    doc = read_json(root / SOURCE / 'master-sources.json')
    tables = {r['table']: r for r in doc['tables']}
    for table, meta in now.items():
        if table in tables:
            require(tables[table]['class'] == meta['class'], 'Changed Master class ' + table)
    for table, fields in added.items():
        meta = now[table]
        dest = tables.setdefault(table, dict(meta, variants=[]))
        dest.update(meta, current=True)
        sid = meta['preferred_source_id']
        if not any(r['source_id'] == sid for r in dest['variants']):
            dest['variants'].append({'source_id': sid, 'labels': ['current_remote']})
        for field, values in fields.items():
            master.setdefault(table, {}).setdefault(field, {}).update(values)
    doc['tables'] = list(tables.values())
    counts, selected, excluded, _ = selection.select_pairs(added, tables, bindings)
    for name in ('HOLD_POLICY.md', 'translations/ko/ui/decisions.json', 'translations/ko/ui.json',
                 'translations/ko/master.json', 'translations/ko/master-bindings.json',
                 'translations/ko/names.json', 'translation/knowledge.jsonl', SOURCE + '/ui.json',
                 PLAN + '/PREVIOUS_LOCAL_STATE.zip'):
        copy(name)
    for batch in plan['batches']:
        copy('translation/state/master-batches/' + batch['batch'] + '.json')
    if (root / 'translation/state/master.json').exists():
        copy('translation/state/master.json')
    for history in (root / PLAN / 'increments').glob('*.json'):
        copy(history.relative_to(root))
    for sid, raw in contexts.items():
        sha, suffix = sid.split(':', 1)
        put(f'work/master/context/{sha}/{suffix}/tree.json.gz', raw)
    updated = encode(master)
    put(SOURCE + '/master.json', updated)
    put(SOURCE + '/master-sources.json', doc)
    locs = [row for group in bindings.values() for row in group]
    original_bindings = (root / SOURCE / 'master-bindings.jsonl').read_bytes()
    if original_bindings and not original_bindings.endswith(b'\n'):
        original_bindings += b'\n'
    put(SOURCE + '/master-bindings.jsonl', original_bindings +
        b''.join((json.dumps(r, ensure_ascii=False) + '\n').encode() for r in locs))
    for file, rows in (('selection.json', selected), ('SOURCE_ONLY.json', excluded)):
        put(PLAN + '/' + file, read_json(root / PLAN / file) + rows)
    for key in ('source_rows', 'source_only_rows', 'target_rows'):
        plan[key] += counts[key]
    plan['source_only_reasons'] = dict(Counter(plan['source_only_reasons']) + Counter(counts['source_only_reasons']))
    plan['source_sha256'] = digest(updated)
    name = None
    if selected:
        number = 1 + max((int(b['batch'][6:]) for b in plan['batches']), default=0)
        name = f'MASTER{number:03d}'
        plan['batches'].append({'batch': name, 'row_ids': [r['id'] for r in selected]})
        plan['batch_count'] = len(plan['batches'])
        plan.setdefault('batch_details', {})[name] = {
            'purpose': version + ' 변경분', 'characters': sum(len(r['jp']) for r in selected),
            'tables': sorted({r['table'] for r in selected})}
    summary = dict(version=version, batch=name, previous=len(previous), current=len(active),
                   added=len(active - previous), dropped=len(previous - active),
                   reactivated=len((active - previous) & known), cumulative=plan['source_rows'],
                   inactive=plan['source_rows'] - len(active), tables=len(now),
                   target_rows=len(selected), source_only_rows=len(excluded),
                   target_locations=sum(r['occurrences'] for r in selected))
    put(PLAN + '/active.json', dict(summary, inactive_ids=sorted(selection.row_id(*k) for k in known - active),
                                   tables=now))
    put(PLAN + '/increments/' + version + '.json', dict(summary, additions=sorted(active - previous),
        retirements=sorted(previous - active), selected=selected, excluded=excluded, locations=locs))
    put(PLAN + '/plan.json', plan)
    return summary


def prepare(root, stage, previous, manifest):
    from master_workflow import status
    require(not stage.exists(), 'Choose a new Master staging directory')
    version = manifest.parent.name.split('_')[0]
    require(re.fullmatch('[A-Za-z0-9-]+', version), 'Expected a versioned manifest directory')
    prior, *_ = extracted(records(previous), None)
    with workspace_lock(root):
        require(status(root)['status'] == 'MASTER_COMPLETE', 'Finish the preceding Master batch first')
        summary = merge(root, stage, prior, records(manifest), version)
        return {'status': 'MASTER_STAGED', 'stage': str(stage), **summary}
