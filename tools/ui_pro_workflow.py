"""UI-only restart packets and native application; Master remains separate."""
from collections import Counter
from io import BytesIO
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile

from novel_storage import atomic_write, digest, encode, publish, read_json, require, workspace_lock
from novel_workflow import policy, POLICY_SHA256
import ui_packet
from ui_selection import selection

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BATCH = 'UI_RESTART001'
CAMPAIGN = 'translation/state/ui-campaign.json'


def zip_bytes(files):
    buffer = BytesIO()
    with ZipFile(buffer, 'w', compression=ZIP_DEFLATED) as archive:
        for name, raw in files.items():
            archive.writestr(name, raw)
    return buffer.getvalue()


def read_zip(raw):
    with ZipFile(BytesIO(raw)) as archive:
        names = archive.namelist()
        require(len(names) == len(set(names)), 'Duplicate ZIP entry')
        return {name: archive.read(name) for name in names if not name.endswith('/')}


def folder(root, batch):
    require(re.fullmatch(r'UI_RESTART[0-9]{3}', batch), 'Use a UI-only restart ID such as UI_RESTART001')
    return root / 'work/ui' / batch


def export_ui(root, batch=DEFAULT_BATCH, *, incremental=False):
    import ui_workflow as native
    frozen = policy(root)
    destination = folder(root, batch) / f'INPUT_{batch}.zip'
    with workspace_lock(root):
        if destination.exists():
            files = read_zip(destination.read_bytes())
            manifest, _ = ui_packet.inputs(files)
            if not (root / CAMPAIGN).exists():
                publish(root, {CAMPAIGN: encode({'schema': 'monmusu-ui-campaign-v2', 'batch': batch})})
            progress = status(root)
            return {**progress, 'status': 'UI_COMPLETE' if progress['status'] == 'UI_COMPLETE' else 'EXPORTED_EXISTING',
                    'zip': str(destination), 'return_zip': manifest['return_zip']}
        selected, locations = selection(root)
        previous_ui = [r for r in native.current(root)['rows'] if r['lane'] == 'ui']
        targets = [{k: v for k, v in r.items() if k not in {'decision', 'category'}}
                   for r in selected['rows'] if r['decision'] == 'translate']
        require(targets, 'No selected UI translation targets')
        for row in targets:
            row['expected_controls'] = ui_packet.structure(row['jp'])
            row['expected_numbers'] = ui_packet.numbers(row['jp'])
        groups = []
        for row in targets:
            if not groups or groups[-1]['group'] != row['group'] or len(groups[-1]['row_ids']) >= 200:
                groups.append({'id': f'U{len(groups) + 1:03d}', 'group': row['group'], 'row_ids': []})
            groups[-1]['row_ids'].append(row['id'])
        draft = {'schema': 'monmusu-ui-draft-v2', 'batch': batch,
                 'rows': [{'id': r['id'], 'jp': r['jp'], 'ko': '', 'disposition': 'pending',
                           'reason': '', 'notes': ''} for r in targets]}
        files = {'HOLD_POLICY.md': frozen, 'UI_SOURCE.json': encode(targets),
                 'UI_LOCATIONS.jsonl': b''.join(encode(p).replace(b'\n', b'') + b'\n'
                     for r in targets for p in locations[r['id']]),
                 'WORK_UNITS.json': encode(groups),
                 'reference/previous_ui_decisions.json': encode(previous_ui),
                 'reference/names.json': (root / 'translations/ko/names.json').read_bytes(),
                 'reference/knowledge.jsonl': (root / 'translation/knowledge.jsonl').read_bytes(),
                 'FONT_SELECTION_KO.md': (ROOT / 'docs/FONT_SELECTION_KO.md').read_bytes(),
                 'START_HERE_KO.txt': (ROOT / 'docs/PRO_START_UI_KO.txt').read_bytes(),
                 'ui_packet.py': (ROOT / 'tools/ui_packet.py').read_bytes()}
        manifest = {'schema': 'monmusu-ui-pro-input-v2', 'batch': batch,
                    'review_id': 'pro-' + batch.lower() + '-001', 'policy_sha256': POLICY_SHA256,
                    'source_rows': selected['source_rows'], 'target_rows': len(targets),
                    'source_only_rows': selected['source_rows'] - len(targets),
                    'selection_sha256': digest(encode(selected)),
                    'by_kind': dict(Counter(r['kind'] for r in targets)), 'work_units': len(groups),
                    'return_zip': f'RETURN_{batch}.zip', 'master_included': False,
                    'files': {name: digest(raw) for name, raw in files.items()}}
        if incremental:
            manifest['incremental'] = True
        files['INPUT_MANIFEST.json'] = encode(manifest)
        files['stageA/draft.json'] = encode(draft)
        snapshot = {}
        for name in ('translations/ko/ui.json', 'translations/ko/ui/decisions.json', 'translation/state/ui.json'):
            if (root / name).exists():
                snapshot[name] = (root / name).read_bytes()
        atomic_write(destination.parent / 'PREVIOUS_LOCAL_STATE.zip', zip_bytes(snapshot))
        atomic_write(destination.parent / 'selection.json', encode(selected))
        atomic_write(destination.parent / 'SOURCE_ONLY.json', encode([r for r in selected['rows'] if r['decision'] == 'keep_source']))
        raw = zip_bytes(files)
        atomic_write(destination, raw)
        atomic_write(destination.parent / 'PRO_START_UI_KO.txt', files['START_HERE_KO.txt'])
        publish(root, {CAMPAIGN: encode({'schema': 'monmusu-ui-campaign-v2', 'batch': batch})})
        return {'status': 'EXPORTED', 'batch': batch, 'source_rows': selected['source_rows'],
                'target_rows': len(targets), 'source_only_rows': manifest['source_only_rows'],
                'by_kind': manifest['by_kind'], 'work_units': len(groups),
                'zip': str(destination), 'return_zip': manifest['return_zip'], 'sha256': digest(raw)}


def apply_return(root, return_zip, check=False):
    import ui_workflow as native
    policy(root)
    raw = Path(return_zip).read_bytes()
    returned = read_zip(raw)
    review = ui_packet.parse(returned['stageB/review.json'])
    batch = review['batch']
    batch_folder = folder(root, batch)
    files = read_zip((batch_folder / f'INPUT_{batch}.zip').read_bytes())
    manifest = ui_packet.parse(files['INPUT_MANIFEST.json'])
    require(manifest['policy_sha256'] == POLICY_SHA256, 'Input policy mismatch')
    result = ui_packet.validate(files, returned)
    return_sha = digest(raw)
    archive_base = f'translation/state/ui-returns/{batch}/{return_sha}/'
    with workspace_lock(root):
        # Preserve the actual draft, final review and report even for a partial
        # return; only READY_TO_APPLY can publish runtime output.
        archive = {archive_base + 'RETURN.zip': raw, archive_base + 'check.json': encode(result)}
        archive.update({archive_base + name: returned[name] for name in ui_packet.RETURN_FILES})
        publish(root, archive)
        if result['status'] != 'READY_TO_APPLY':
            return result
        require(digest((batch_folder / 'selection.json').read_bytes()) == manifest['selection_sha256'], 'Local UI selection changed')
        doc = native.current(root)
        old_ui = [r for r in doc['rows'] if r['lane'] == 'ui']
        next_ui = [{'lane': 'ui', 'id': r['id'], 'jp': r['jp'], 'ko': r['ko'],
                    'disposition': r['disposition'], 'reason': r.get('reason', ''),
                    'approved': True, 'evidence': r['evidence'],
                    'review_id': review['review_id'], 'reviewer': review['reviewer']} for r in review['rows']]
        normalize = lambda rows: sorted(rows, key=native.identity)
        baseline = ui_packet.parse(files['reference/previous_ui_decisions.json'])
        if manifest.get('incremental') is True:
            # The packet contains only added/changed display strings. Keep the
            # reviewed baseline for every identity outside this selection.
            keys = {native.identity(r) for r in next_ui}
            next_ui.extend(r for r in baseline if native.identity(r) not in keys)
        require(normalize(old_ui) in (normalize(baseline), normalize(next_ui)), 'UI decisions changed since this input; use the current reviewed revision')
        doc['rows'] = normalize([r for r in doc['rows'] if r['lane'] != 'ui'] + next_ui)
        generated, _ = native.outputs(root, doc['rows'])
        receipt_path = f'translation/state/ui-batches/{batch}.json'
        prior = read_json(root / receipt_path) if (root / receipt_path).exists() else {}
        already = prior.get('return_sha256') == return_sha and normalize(old_ui) == normalize(next_ui)
        result.update(already_applied=already, archive=archive_base, master_changed=False)
        if check:
            return result
        changes = {'translations/ko/' + name: encode(value) for name, value in generated.items()}
        changes['translations/ko/ui/decisions.json'] = encode(doc)
        receipt = {**result, 'status': 'UI_COMPLETE', 'return_sha256': return_sha,
                   'review_id': review['review_id'], 'ui_decisions_sha256': digest(encode(normalize(next_ui))),
                   'source_only_rows': manifest['source_only_rows']}
        changes[receipt_path] = encode(receipt)
        changes['translation/state/ui.json'] = encode({'schema': 'monmusu-ui-state-v2', 'scope': 'ui',
            'last_review': review['review_id'], 'batch': batch, 'status': 'UI_COMPLETE',
            'translate': result['translate'], 'hold': result['hold'], 'pending': 0,
            'decisions_sha256': digest(encode(doc))})
        publish(root, changes)
        return {**result, 'status': 'ALREADY_APPLIED' if already else 'APPLIED_LOCAL', 'ui_status': 'UI_COMPLETE'}


def status(root):
    import ui_workflow as native
    policy(root)
    if not (root / CAMPAIGN).exists():
        return {'status': 'UI_NOT_EXPORTED', 'scope': 'ui', 'master': 'SEPARATE_WORKFLOW'}
    campaign = read_json(root / CAMPAIGN)
    batch = campaign['batch']
    files = read_zip((folder(root, batch) / f'INPUT_{batch}.zip').read_bytes())
    manifest = ui_packet.parse(files['INPUT_MANIFEST.json'])
    receipt = root / f'translation/state/ui-batches/{batch}.json'
    result = {'status': 'AWAITING_PRO_RETURN', 'scope': 'ui', 'batch': batch,
              'source_rows': manifest['source_rows'], 'target_rows': manifest['target_rows'],
              'source_only_rows': manifest['source_only_rows'],
              'translate': 0, 'hold': 0, 'pending': manifest['target_rows'], 'master': 'SEPARATE_WORKFLOW'}
    if receipt.exists():
        applied = read_json(receipt)
        rows = sorted([r for r in native.current(root)['rows'] if r['lane'] == 'ui'], key=native.identity)
        if digest(encode(rows)) == applied['ui_decisions_sha256']:
            result.update(status='UI_COMPLETE', translate=applied['translate'], hold=applied['hold'], pending=0)
    return result
