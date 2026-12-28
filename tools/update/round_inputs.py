"""Build local review inputs. Never promote a positional match to a review."""
from collections import Counter, defaultdict
from dataclasses import asdict
import gc
import json

from core import book_rows, decrypt, dump, metadata_literals, sha256
from image_exclusions import excluded_pixels
from image_rebind import scan_file
import master_selection
from ui_intake import JP, TEXT_FIELDS, strings, field_path
import ui_selection


def read(path):
    return json.loads(path.read_bytes())


def scene_rows(tree, source, approved):
    """Match once within the same scene and header. Keep moved KO as a suggestion."""
    headers = {(h['grid_index'], h['header_row_index_0based']): h for h in approved.get('headers', [])}
    def key(name, columns, cells):
        return name, tuple(columns), tuple(cells)

    old = defaultdict(list)
    for row in approved.get('rows', []):
        h = headers[row['grid_index'], row['header_row_index_0based']]
        old[key(h['grid_name'], h['columns'], row['source_cells'])].append(row)
    live = list(book_rows(tree, source))
    keys = []
    for row in live:
        raw = tree['importGridList'][row['grid_index']]['rows'][row['header_row_index_0based']]
        keys.append(key(row['grid_name'], raw['strings'] if isinstance(raw, dict) else raw, row['cells']))
    counts = Counter(keys)
    for row, k in zip(live, keys):
        matches = old[k]
        prior = next((m for m in matches if all(m[f] == row[f] for f in
                      ('grid_index', 'row_index_0based', 'header_row_index_0based')) and
                      m['serialized_row_index'] in (None, row['serialized_row_index'])), None)
        state = 'exact' if prior else 'translate'
        if not prior and len(matches) == counts[k] == 1:
            prior, state = matches[0], 'moved'
        if prior:
            row.update(previous_row=prior['row_id'], previous_review=prior['review_id'], ko=prior['ko'])
            if prior['hold']:
                state = 'hold'
        row['decision'] = state
    return live


def components(file, row):
    import UnityPy
    raw = file.read_bytes()
    if sha256(raw) != row['sha256']:
        raise ValueError('Changed source ' + row['name'])
    env = UnityPy.Environment()
    env.load_file(raw if raw.startswith(b'UnityFS') else decrypt(raw), name=row['name'])
    paths = {}
    for asset in env.assets:
        items = asset.container.container
        for path, entry in (items.items() if hasattr(items, 'items') else items):
            if entry.asset.m_FileID == 0:
                paths[entry.asset.m_PathID] = path
    objects = env.objects
    scripts = {o.path_id: o.read_typetree() for o in objects if o.type.name == 'MonoScript'}
    for obj in objects:
        if obj.type.name != 'MonoBehaviour':
            continue
        tree = obj.read_typetree()
        script = scripts.get(tree.get('m_Script', {}).get('m_PathID'), {})
        cls = '.'.join(filter(None, [script.get('m_Namespace'), script.get('m_ClassName')]))
        yield paths.get(obj.path_id, ''), cls, tree, f"{row['sha256']}:{obj.path_id}"


def group_images(rows, previous_pixels):
    # A cropped sprite and its backing texture may hash differently. Never
    # collapse partial atlas regions or infer a binding from a name alone.
    textures = {r['id']: r for r in rows if r['kind'] == 'texture'}
    known = {r['pixel'] for r in rows if r['rules']}
    for row in rows:
        if row['decision'] != 'inspect':
            continue
        parent = textures.get(row.get('texture_id'))
        if row['pixel'] in known:
            row['decision'] = 'known_pixels'
        elif row['pixel'] in previous_pixels:
            row['decision'] = 'existing_pixels'
        elif (parent and row['width'] == parent['width'] and row['height'] == parent['height']
              and row['name'] == parent['name']):
            if parent['rules']:
                row['decision'] = 'known_texture'
            elif parent['decision'] == 'inspect':
                row['decision'] = 'inspect_with_texture'


def display_fields(tree):
    for pointer, value in strings(tree):
        if pointer.rsplit('/', 1)[-1].lower() in TEXT_FIELDS and value.strip():
            yield pointer, value


def build(base, out, data, targets):
    out.mkdir(parents=True, exist_ok=True)
    pixels = out/'fingerprints'
    pixels.mkdir(exist_ok=True)
    books = {r['scenario_name']: r['path'] for r in read(base/'manifest.json')['scenarios']}
    master = read(base/'master.json')
    bindings = read(base/'master-bindings.json')['tables']
    ui = read(base/'ui.json')
    excluded = excluded_pixels(include_variants=True)
    images = defaultdict(list)
    for entry in read(base/'images.json')['entries']:
        for sid in entry['source_ids']:
            images[(sid.split(':')[0], sid.split('_')[-1].split(':')[-1], entry['name'])].append(entry['id'])
    queues = {k: [] for k in ('novel', 'master', 'ui', 'images')}
    issues, scenes = [], []
    ui_seen, master_seen = set(), set()
    reused = Counter()
    def literal(value, kind, source, pointer):
        if (kind == 'code_literal' and not JP.search(value)) or (kind, value) in ui_seen:
            return
        ui_seen.add((kind, value))
        if value in ui:
            reused['ui'] += 1
            return
        item = dict(jp=value, kind=kind, source_id=source, pointer=pointer)
        action, reason, _ = ui_selection.classify(item)
        queues['ui'].append(dict(item, decision=action, reason=reason))

    def table(tree, cls, source):
        name = tree['m_Name']
        fields = {field_path(p) for p, value in strings(tree)
                  if JP.search(value) and not p.startswith(('/m_Name', '/m_Script', '/m_GameObject'))}
        binding = bindings.get(name, {}).get('class')
        for pointer, value in strings(tree):
            if not value:
                continue
            field = field_path(pointer)
            ident = name, cls, field, value
            if field not in fields or ident in master_seen:
                continue
            master_seen.add(ident)
            prior = master.get(name, {}).get(field, {}).get(value)
            if binding and cls == binding and prior is not None:
                reused['master'] += 1
                continue
            action, reason = master_selection.classify(name, field, value)
            if action == 'translate' and cls != binding:
                action, reason = 'review_binding', 'missing_or_changed_class'
            queues['master'].append(dict(table=name, field=field, jp=value, ko=prior, class_name=cls,
                                         source_id=source, pointer=pointer, decision=action, reason=reason))

    meta = data/'il2cpp_data/Metadata/global-metadata.dat'
    if meta.is_file():
        raw = meta.read_bytes()
        identity = sha256(raw)
        for i, r in enumerate(metadata_literals(raw)):
            literal(r['text'], 'code_literal', identity, i)
    else:
        issues.append(dict(scope='ui', reason='metadata_missing'))
    previous_pixels = set()
    for i, (row, file, previous) in enumerate(targets):
        if i % 12 == 0:
            gc.collect()
        if row['types'].get('MonoBehaviour'):
            try:
                for logical, cls, tree, source in components(file, row):
                    if 'importGridList' in tree:
                        name = tree['m_Name'].removesuffix('.book')
                        prior = read(base/books[name]) if name in books else {}
                        rows = scene_rows(tree, source, prior)
                        scenes.append(dict(name=name, source_id=source, rows=len(rows),
                                           prior=len(prior.get('rows', [])), decisions=Counter(r['decision'] for r in rows)))
                        queues['novel'].extend(rows)
                    elif '/mdf_output/' in logical.lower():
                        table(tree, cls, source)
                    else:
                        for pointer, value in display_fields(tree):
                            literal(value, 'literal', source, pointer)
            except Exception as error:
                issues.append(dict(scope='text', bundle=row['name'], reason=str(error)))
        if row['types'].get('Texture2D') and not row['types'].get('SpriteAtlas'):
            if previous:
                try:
                    previous_pixels.update(item.pixel for item in scan_file(*previous, pixels, False))
                except Exception as error:
                    issues.append(dict(scope='previous_images', bundle=row['name'], reason=str(error)))
            try:
                parents = {}
                for src in scan_file(file, row['sha256'], pixels, False, sprite_textures=parents):
                    refs = images.get((*src.id.split(':'), src.name), [])
                    decision = 'excluded' if src.pixel in excluded else 'known_source' if refs else 'inspect'
                    queues['images'].append(dict(asdict(src), bundle=row['name'], decision=decision, rules=refs,
                                                 texture_id=parents.get(src.id)))
            except Exception as error:
                issues.append(dict(scope='images', bundle=row['name'], reason=str(error)))
    # Count art once across aliases and sprite/texture pairs. Keep every location
    # for routing; equal pixels alone cannot authorize a replacement.
    group_images(queues['images'], previous_pixels)
    dump(out/'scenes.json', scenes)
    dump(out/'issues.json', issues)
    summary = dict(scenes=len(scenes), issues=len(issues), approved_matches=reused)
    for name, rows in queues.items():
        dump(out/(name+'.json'), rows)
        summary[name] = Counter(item['decision'] for item in rows)
        todo = [item for item in rows if item['decision'] in ('translate', 'moved', 'review_binding', 'inspect')]
        if name == 'images':
            todo = list({r['pixel']: r for r in todo}.values())
            summary['unique_pixels'] = len({r['pixel'] for r in rows})
            summary['excluded_pixels'] = len({r['pixel'] for r in rows if r['decision'] == 'excluded'})
            summary['new_pixels'] = len(todo)
        dump(out/(name+'-todo.json'), todo)
    return summary
