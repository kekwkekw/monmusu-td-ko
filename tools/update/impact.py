"""Offline comparison of two Windows bundle snapshots and their reverse dependencies."""
import argparse
from collections import Counter, defaultdict, deque
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'extractor'))
from acquisition import asset_name, manifest_changes, manifest_index
from core import dump, json_line
from image_exclusions import excluded_pixels


def read(file):
    return json.loads(file.read_bytes())


def digest(file):
    with file.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def lines(file):
    with file.open(encoding='utf-8') as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def reference(file, out):
    try:
        path = Path(os.path.relpath(file.resolve(), out.resolve())).as_posix()
    except ValueError:  # different Windows drives
        path = file.resolve().as_posix()
    return {'file': path, 'sha256': digest(file)} if file.is_file() else {'file': path, 'status': 'not_available'}


def consumers(reverse, root):
    """One shortest witness per consumer. Traverse the two graphs separately."""
    queue = deque([root])
    reached = {root: 0}
    paths = {}
    while queue:
        node = queue.popleft()
        for ref in sorted(reverse.get(node, ())):
            if ref not in reached:
                reached[ref] = reached[node] + 1
                paths[ref] = {'via': node, 'distance': reached[ref]}
                queue.append(ref)
    return paths


def atlas_label(item):
    if not item.get('types', {}).get('SpriteAtlas'):
        return None
    paths = item['paths']
    primary = next((name for name in paths if name.endswith('.spriteatlas')), None)
    return Path(primary).stem if primary else (Path(paths[0]).parent.name if paths else item['name'][32:])


class Snapshot:
    def __init__(self, source, out):
        file = source / 'ablist.json' if source.is_dir() else source
        self.data = read(file)
        self.assets = manifest_index(self.data)
        source_file = file.with_name('manifest-source.json')
        details = read(source_file) if source_file.is_file() else {}
        base = str(self.data['baseVersion'])
        if str(details.get('base_version', base)) != base or details.get('platform', 'windows_r18') != 'windows_r18':
            raise ValueError(f'Manifest metadata does not match {file}')
        self.meta = dict(reference(file, out), version=details.get('asset_version'), base=base,
                         client=details.get('client_version'), count=len(self.assets),
                         captured=details.get('captured_utc', details.get('captured_date_kst')))
        self.reverse = defaultdict(set)
        for key, item in self.assets.items():
            for dep in item.get('dependencies', ()):
                self.reverse[dep].add(key)
        self.meta['unresolved_dependencies'] = sorted(self.reverse.keys() - self.assets.keys())
        self.index, self.atlases, self.proofs, self.issues = {}, {}, {}, []
        receipt = file.with_name('acquisition-final.jsonl')
        if receipt.exists():
            self.meta['receipt'] = reference(receipt, out)
            seen = set()
            for row in lines(receipt):
                key = row['asset']['path']
                if key in seen or row['asset'] != self.assets.get(key):
                    raise ValueError(f'Duplicate or stale acquisition row for {key} in {receipt}')
                seen.add(key)
                # Two older snapshots preserve size-mismatched downloads. Never
                # accept these rows as proof or discard the rest of the catalog.
                if (row['status'] == 'failed' or not row.get('path') or row['bytes'] != int(row['asset']['size'])
                        or not re.fullmatch('[0-9a-f]{64}', row.get('sha256', ''))):
                    self.issues.append({'path': key, 'issue': 'invalid_receipt', 'status': row['status']})
                    continue
                self.proofs[key] = row['sha256']
            self.meta['receipt_missing'] = len(self.assets) - len(seen)
        self.meta['valid_receipts'] = len(self.proofs)

    def add(self, key, item):
        if key not in self.assets or item['name'] != asset_name(self.assets[key]):
            raise ValueError(f'Wrong container version for {key}')
        if 'error' in item:
            raise ValueError(f'Container scan failed for {key}: {item["error"]}')
        if not re.fullmatch('[a-f0-9]{64}', item.get('sha256', '')) or (
                key in self.proofs and self.proofs[key] != item['sha256']):
            raise ValueError(f'Container receipt mismatch for {key}')
        if key in self.index and self.index[key] != item:
            raise ValueError(f'Conflicting container evidence for {key}')
        self.index[key] = item

    def load_index(self, file, relevant, out, *, keep=False):
        if not file:
            return
        self.meta['index'] = reference(file, out)
        self.serialized = {}
        seen = set()
        for item in lines(file):
            key = item['name'][32:]
            if key in seen:
                raise ValueError(f'Duplicate index record for {key} in {file}')
            seen.add(key)
            self.add(key, item)
            if keep:
                self.serialized[key] = (item['sha256'], json_line(item).encode('utf-8'))
            label = atlas_label(item)
            if label:
                self.atlases[key] = label
            elif key not in relevant:
                del self.index[key]
        self.meta['indexed'] = len(seen)


def scan_delta(source, new, changes):
    """Only first-time delta extraction requires the existing UnityPy environment."""
    pending = {k for k, status in changes.items() if status in ('added', 'changed') and k not in new.index}
    if not pending:
        return
    file = (source if source.is_dir() else source.parent) / 'acquisition-final.jsonl'
    if not file.exists() or pending - new.proofs.keys():
        raise ValueError('Missing current receipts or delta index for --emit-index')
    from index_remote import inspect_bundle
    for row in lines(file):
        key = row['asset']['path']
        if key in pending:
            new.add(key, inspect_bundle(row))


def emit_index(out, previous_file, old, new, changes, details):
    """Stream the validated previous index plus changed containers. This is not a receipt."""
    target = out / 'containers.jsonl'
    if not previous_file or target.resolve() == previous_file.resolve():
        raise ValueError('--emit-index needs --previous-index and a separate output folder')
    target.parent.mkdir(exist_ok=True, parents=True)
    reused = 0
    with tempfile.TemporaryDirectory(dir=out) as staging:
        temp = Path(staging) / target.name
        with temp.open('wb') as stream:
            # Preserve the new manifest's order even for interleaved additions.
            for key in new.assets:
                if key in old.serialized and changes.get(key) not in ('added', 'changed'):
                    sha, line = old.serialized[key]
                    if any('receipt' in snap.meta and snap.proofs.get(key) != sha for snap in (old, new)):
                        raise ValueError(f'Cannot reuse unverified previous index entry {key}')
                    stream.write(line)
                    reused += 1
                    continue
                local = details.get(key, {}).get('local', {})
                if key not in new.index or (key not in new.proofs and local.get('status') != 'sha256_match'):
                    raise ValueError(f'Missing current receipt or local byte proof for {key}')
                stream.write(json_line(new.index[key]).encode('utf-8'))
        temp.replace(target)
    return {**reference(target, out), 'reused': reused, 'fresh': len(new.assets) - reused}


def read_audit(folder, old, new, changes, out):
    """Reuse the offline delta container index from a prior partial acquisition."""
    manifest = folder / 'manifest'
    summary = read(manifest / 'summary.json')
    if (not old.meta['version'] or not new.meta['version'] or
            (summary['old'], summary['new']) != (old.meta['version'], new.meta['version'])):
        raise ValueError('Audit and requested version pair differ')
    seen = set()
    for entry in read(manifest / 'assets.json'):
        key = entry['path']
        if key in seen or changes.get(key) != entry['status']:
            raise ValueError(f'Duplicate or stale audit entry {key}')
        seen.add(key)
        for snapshot, side in [(old, 'previous'), (new, 'current')]:
            if entry.get(side):
                snapshot.add(key, entry[side])
    new.meta['delta_index'] = reference(manifest / 'assets.json', out)
    copies = {}
    extra = manifest / 'missing3.json'
    if extra.is_file():
        new.meta['supplement'] = reference(extra, out)
        for item in read(extra):
            key = item['asset']['path']
            if item['asset'] != new.assets.get(key) or item['sha256'] != new.index[key]['sha256']:
                raise ValueError(f'Different asset in supplementary receipt {key}')
            copies[key] = manifest / 'missing3' / asset_name(item['asset'])
    return copies


def cache_files(cache, current):
    if not cache:
        return {}
    matching = {}
    for folder in cache.iterdir():
        stem = folder.name
        key = stem[32:] + '.bytes'
        if key in current and stem == current[key]['hash'] + key[:-6]:
            file = folder / current[key]['hash'] / '__data'
            if file.is_file():
                matching[key] = file
    return matching


def local_evidence(snapshot, key, file, source):
    result = {'source': source, 'bytes': file.stat().st_size, 'sha256': digest(file)}
    expected = snapshot.proofs.get(key) or snapshot.index.get(key, {}).get('sha256')
    if result['bytes'] != int(snapshot.assets[key]['size']):
        result['status'] = 'size_mismatch'
    elif not expected:
        result['status'] = 'key_and_size_only'
    elif result['sha256'] != expected:
        result['status'] = 'sha256_mismatch'
    else:
        result['status'] = 'sha256_match'
    return result


def compare_containers(old, new, key):
    a, b = old.index.get(key), new.index.get(key)
    if (a is None and key in old.assets) or (b is None and key in new.assets):
        return {'status': 'index_unavailable'}
    paths_a, paths_b = (set((v or {}).get('paths', [])) for v in (a, b))
    types_a, types_b = ((v or {}).get('types', {}) for v in (a, b))
    return {'status': 'compared', 'paths_added': sorted(paths_b - paths_a),
            'paths_removed': sorted(paths_a - paths_b),
            'object_counts_changed': {t: [types_a.get(t, 0), types_b.get(t, 0)]
                                      for t in sorted(types_a.keys() | types_b.keys())
                                      if types_a.get(t) != types_b.get(t)}}


def reach(old, new, changes, watched):
    roots = {}
    affected = set(changes)
    for key in sorted(changes.keys() | watched):
        before, after = consumers(old.reverse, key), consumers(new.reverse, key)
        if not (before or after or key in watched):
            continue
        if key in changes:
            affected.update(before)
            affected.update(after)
        roots[key] = {
            'status': changes.get(key, 'unchanged'),
            'previous': before, 'current': after,
            'previous_direct': len(old.reverse.get(key, ())), 'current_direct': len(new.reverse.get(key, ())),
            'current_direct_unchanged': len(new.reverse.get(key, set()) - changes.keys()),
            'current_direct_same_hash': sum(old.assets.get(k, {}).get('hash') == new.assets[k]['hash']
                                            for k in new.reverse.get(key, ())),
            'lost': sorted(before.keys() - after.keys()), 'gained': sorted(after.keys() - before.keys())}
    return roots, affected


def inspect_changes(old, new, changes, affected, cache, copies):
    details, screens = {}, {}
    for key in sorted(affected):
        a, b = old.assets.get(key, {}), new.assets.get(key, {})
        paths = {}
        for side, snapshot in [('previous', old), ('current', new)]:
            if key in snapshot.index:
                paths[side] = [p for p in snapshot.index[key]['paths'] if p.endswith(('.prefab', '.unity'))]
        if paths:
            screens[key] = paths
        if key not in changes:
            continue
        item = details[key] = {'status': changes[key], 'previous': a or None, 'current': b or None,
                               'container': compare_containers(old, new, key)}
        for field, first, second in [('dependencies_removed', a, b), ('dependencies_added', b, a)]:
            item[field] = sorted(set(first.get('dependencies', ())) - set(second.get('dependencies', ())))
        if key in cache:
            item['local'] = local_evidence(new, key, cache[key], 'cache')
        elif key in copies and copies[key].is_file():
            item['local'] = local_evidence(new, key, copies[key], 'supplement')
        for side, snapshot in [('old', old), ('new', new)]:
            if key in snapshot.index:
                item[side + '_sha256'] = snapshot.index[key]['sha256']
            elif key in snapshot.proofs:
                item[side + '_sha256'] = snapshot.proofs[key]
    return details, screens


def audited_content(folder, out, new):
    """Summarize supplied comparison evidence, never infer translation from bundle names."""
    text, images = folder / 'text', folder / 'images'
    values = {}
    for section, paths in {
        'novel': [text / 'books.json', text / 'scene-delta.json'],
        'master': [text / 'master-delta.json'],
        'ui': [text / 'ui.json'],
        'images': [images / name for name in ('common.json', 'other-delta.json', 'new33.json')],
    }.items():
        entry = values[section] = {'sources': [reference(file, out) for file in paths]}
        if not all(file.exists() for file in paths):
            entry['status'] = 'not_available'
            continue
        entry['status'] = 'referenced_comparison'
        if section == 'novel':
            books, scene = map(read, paths)
            for book in books:
                stem = book['bundle']
                if asset_name(new.assets[stem[32:] + '.bytes']) != stem + '.bytes':
                    raise ValueError('Mismatched book in audit')
            added_rows = sum(b['live'] for b in books)
            matching = scene['counts']['matched']
            shifted = sum(b-a for op, a, b, c, d in scene['sequence_changes'] if op == 'equal' and a != c)
            entry.update(added_scenes=len(books), added_rows=added_rows, changed_scene=scene['name'],
                         changed_scene_rows=scene['current'], same_slot=matching, shifted=shifted,
                         predicted_unmatched=added_rows + scene['current'] - matching,
                         review_scope=added_rows + scene['current'])
        elif section == 'master':
            data = read(paths[0])
            visible = [r for r in data['add'] if r['reason'] == 'display_field']
            entry.update({k: data[k] for k in ('current', 'used', 'added', 'dropped', 'reasons')})
            entry.update(display_strings=len({r['jp'] for r in visible}), display_uses=sum(r['miss'] for r in visible),
                         added_fields=Counter(r['name'] + '.' + r['field'] for r in data['add']))
        elif section == 'ui':
            data = read(paths[0])
            entry.update({k: data[k] for k in ('source', 'approved', 'seen_approved', 'categories')})
            entry['format_templates'] = len(data['formats'])
        else:
            common, others, additions = map(read, paths)
            excluded = excluded_pixels()
            candidates = [s for s in additions if s.get('pixel') not in excluded]
            entry.update(common_names=len(common['sprites']),
                         other_rules=Counter(s['state'] for s in others),
                         new_source_count=len(additions),
                         excluded_user=[s['pixel'] for s in additions if s.get('pixel') in excluded],
                         new_candidates=Counter(s['classification'] for s in candidates),
                         new_connections=Counter(s['match'] for s in candidates))
    return values


def run(args):
    out = args.out
    if args.emit_index and (not args.previous_index or args.current_index):
        raise ValueError('--emit-index uses --previous-index in place of --current-index')
    old, new = (Snapshot(source, out) for source in (args.previous, args.current))
    delta = manifest_changes(old.data, new.data)
    changes = {path: category for category, rows in delta.items() if isinstance(rows, list) for path in rows}
    watched = set(args.watch)
    unknown = watched - old.assets.keys() - new.assets.keys()
    if unknown:
        raise ValueError(f'Watched paths not found in either catalog: {sorted(unknown)}')
    roots, affected = reach(old, new, changes, watched)
    old.load_index(args.previous_index, affected, out, keep=args.emit_index)
    new.load_index(args.current_index, affected, out)
    copies = read_audit(args.audit, old, new, changes, out) if args.audit else {}
    if args.emit_index:
        scan_delta(args.current, new, changes)
    # An unchanged key can use the previous index when its recorded bytes
    # agree. An observation-only snapshot may have no acquisition receipts.
    reused = set()
    for key, item in old.index.items():
        if key in new.index or key not in new.assets or changes.get(key) in ('added', 'changed'):
            continue
        new.add(key, item)
        reused.add(key)
    for snap in (old, new):
        for key, item in snap.index.items():
            label = atlas_label(item)
            if label:
                snap.atlases[key] = label
    atlases = old.atlases | new.atlases
    # Include stable shared atlas baselines separately from the affected set.
    for key, label in atlases.items():
        if key not in roots:
            roots.update(reach(old, new, {}, {key})[0])
        roots[key]['atlas'] = label
    cache = cache_files(args.cache, new.assets)
    details, screens = inspect_changes(old, new, changes, affected, cache, copies)
    client_versions = old.meta['client'], new.meta['client']
    versions = {'previous': old.meta['version'], 'current': new.meta['version']}
    counts = {name: len(items) if isinstance(items, list) else items for name, items in delta.items()}
    coverage = {
        **versions, 'counts': counts, 'affected': len(affected), 'indirect_only': len(affected - changes.keys()),
        'containers': Counter(item['container']['status'] for item in details.values()),
        'affected_index_reused': len(affected & reused),
        'changed_local_files': Counter(d['local']['source'] + '/' + d['local']['status']
                                       for d in details.values() if 'local' in d),
        'cache_current_keys': len(cache) if args.cache else None,
        'cache_root': str(args.cache) if args.cache else None,
        'receipt_issues': {'previous': old.issues, 'current': new.issues},
        'client_version_changed': client_versions[0] != client_versions[1] if all(client_versions) else None,
        'builtins_and_hooks': 'not_inspected', 'semantic_review': 'not_run', 'game_test': 'not_run',
        'content': audited_content(args.audit, out, new) if args.audit else {},
    }
    if args.image_results:
        summary = args.image_results / 'catalog/summary.json'
        if summary.exists() and read(summary)['version'] != new.meta['version']:
            raise ValueError('Image catalog version differs from current manifest')
        coverage['image_results'] = [reference(args.image_results / name, out) for name in
                                     ('common/decisions.json', 'texture/evidence.json', 'catalog/summary.json',
                                      'catalog/changes.json', 'catalog/bindings.json')]
    if args.comparison:
        coverage['comparisons'] = [reference(path, out) for path in args.comparison]
    if args.emit_index:
        coverage['generated_index'] = emit_index(out, args.previous_index, old, new, changes, details)
    dump(out / 'delta.json', {'previous': old.meta, 'current': new.meta, 'counts': counts, 'changes': details})
    dump(out / 'impact.json', {**versions, 'roots': roots, 'indirect_only': sorted(affected - changes.keys()),
                                'screen_candidates': screens})
    dump(out / 'coverage.json', coverage)
    return {**versions, **counts, 'indirect_only': coverage['indirect_only'], 'out': str(out)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for side in ('previous', 'current'):
        parser.add_argument('--' + side, required=True, type=Path, help='Crawler folder or ablist.json')
        parser.add_argument('--' + side + '-index', type=Path, help='Matching index-remote containers.jsonl')
    parser.add_argument('--watch', action='append', default=[], help='Additional logical bundle path to trace')
    parser.add_argument('--emit-index', action='store_true',
                        help='Merge previous index and verified delta into containers.jsonl instead of a full rescan')
    parser.add_argument('--cache', type=Path, help='Local game Caches folder (read only)')
    parser.add_argument('--audit', type=Path, help='Version-matched offline manifest/assets.json and text/images audit folder')
    parser.add_argument('--image-results', type=Path, help='Round folder containing common/, texture/ and catalog/')
    parser.add_argument('--comparison', type=Path, action='append', help='Additional result file to link, repeatable')
    parser.add_argument('--out', type=Path, required=True, help='Round directory for delta.json, impact.json, coverage.json')
    args = parser.parse_args(argv)
    try:
        result = run(args)
    except (ValueError, KeyError, OSError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
