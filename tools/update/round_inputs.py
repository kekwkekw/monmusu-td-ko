"""Build local review inputs. Never promote a positional match to a review."""
from collections import Counter, defaultdict
from dataclasses import asdict
import gc
import json

from core import book_rows, decrypt, dump, metadata_literals, sha256
from image_exclusions import excluded_pixels
from image_rebind import scan_file
from image_texture_evidence import visible_hash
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


def texture_index(entries):
    # Only unambiguous, standalone textures can match across changed object IDs.
    by_size = defaultdict(lambda: defaultdict(list))
    for entry in entries:
        if entry['kind'] != 'texture':
            continue
        key = entry['name'], entry['width'], entry['height']
        for src in entry['source_textures']:
            if ((src['name'], src['width'], src['height']) == key
                    and src['region'] == [0, 0, *key[1:], 0, 0, 0]):
                for digest in src['rgba_sha256']:
                    by_size[key][digest].append((entry, src['evidence']))
    return by_size


def texture_matches(choices, raw, rgba):
    candidates = choices.get(rgba, ())
    if len({e['sha256'] for e, _ in candidates}) != 1:
        return []
    return sorted({e['id'] for e, proof in candidates
                   if not e['context_suffixes'] and proof == 'texture:' + raw})


def observations(path):
    if not path.is_file():
        return {}
    doc = read(path)
    if doc['scope'] != 'inventory_only':
        raise ValueError('Invalid image observation scope')
    return {(name, item['width'], item['height'], item['texture_pixel']): item
            for item in doc['observations'] for name in item['names']}


def image_key(row):
    return row['name'], row['width'], row['height'], row['pixel']


def group_added_images(rows, added, protected_names):
    # A new bundle can carry a shared icon that is still present unchanged
    # elsewhere. Never use a different bundle to clear a changed location.
    stable = {(r['kind'], *image_key(r)): r['id'] for r in rows if r['decision'] == 'existing_pixels'}
    grouped = set()
    for row in rows:
        if (row['bundle'] in added and row['name'] not in protected_names
                and row['decision'] in ('inspect', 'inspect_with_texture')):
            source = stable.get((row['kind'], *image_key(row)))
            if source:
                row.update(decision='existing_pixels', same_as=source)
                grouped.add(row['id'])
    for row in rows:
        if row['decision'] == 'inspect_with_texture' and row.get('texture_id') in grouped:
            row['decision'] = 'inspect'


def group_images(rows, previous_pixels, notes=None, protected_names=()):
    # A cropped sprite and its backing texture may hash differently. Never
    # collapse partial atlas regions or infer a binding from a name alone.
    textures = {r['id']: r for r in rows if r['kind'] == 'texture'}
    known = {image_key(r) for r in rows if r['rules'] and r['decision'] != 'excluded'}
    # A dated alias for a repeated icon is useful inventory, not a binding.
    # Only consider the previous revision of this very same logical bundle.
    names = set(protected_names)
    aliases = defaultdict(set)
    for kind, name, w, h, pixel in previous_pixels:
        names.add(name)
        aliases[kind, w, h, pixel].add(name)
    for row in rows:
        if row['decision'] != 'inspect':
            continue
        parent = textures.get(row.get('texture_id'))
        key = image_key(row)
        note = (notes or {}).get(image_key(parent) if parent else key)
        siblings = aliases.get((row['kind'], *key[1:]), set())
        if key in known:
            row['decision'] = 'known_pixels'
        elif note and (row['kind'] == 'texture' or
                       (parent and key[:3] == image_key(parent)[:3] and row['pixel'] == note['sprite_pixel'])):
            row.update(decision='observed_original', note=note['note'])
        elif (row['kind'], *key) in previous_pixels:
            row['decision'] = 'existing_pixels'
        elif row['name'] not in names and len(siblings) > 1 and siblings.isdisjoint(protected_names):
            row.update(decision='existing_alias', previous_example=min(siblings), previous_names=len(siblings))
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
    entries = read(base/'images.json')['entries']
    notes = observations(base.parents[1]/'translation/images/observations.json')
    textures = texture_index(entries)
    protected_names = {e['name'] for e in entries} | {k[0] for k in notes}
    for entry in entries:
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
    added = set()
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
            previous_pixels = set()
            if previous:
                try:
                    previous_pixels.update((item.kind, item.name, item.width, item.height, item.pixel)
                                           for item in scan_file(*previous, pixels, False))
                except Exception as error:
                    issues.append(dict(scope='previous_images', bundle=row['name'], reason=str(error)))
            else:
                added.add(row['name'])
            try:
                parents, matches, locations = {}, {}, []
                def check_texture(src, tex, im):
                    choices = textures.get((src.name, src.width, src.height))
                    if choices and src.pixel not in excluded:
                        raw, rgba = sha256(tex.get_image_data()), visible_hash(im)
                        ids = texture_matches(choices, raw, rgba)
                        if ids:
                            matches[src.id] = dict(rules=ids, raw_sha256=raw, rgba_sha256=rgba)
                for src in scan_file(file, row['sha256'], pixels, False, sprite_textures=parents,
                                     on_texture=check_texture):
                    refs = images.get((*src.id.split(':'), src.name), [])
                    decision = 'excluded' if src.pixel in excluded else 'known_source' if refs else 'inspect'
                    item = dict(asdict(src), bundle=row['name'], decision=decision, rules=refs,
                                texture_id=parents.get(src.id))
                    if decision == 'inspect' and src.id in matches:
                        item.update(matches[src.id], decision='known_texture_hash')
                    locations.append(item)
                group_images(locations, previous_pixels, notes, protected_names)
                queues['images'].extend(locations)
            except Exception as error:
                issues.append(dict(scope='images', bundle=row['name'], reason=str(error)))
    group_added_images(queues['images'], added, protected_names)
    dump(out/'scenes.json', scenes)
    dump(out/'issues.json', issues)
    summary = dict(scenes=len(scenes), issues=len(issues), approved_matches=reused)
    for name, rows in queues.items():
        dump(out/(name+'.json'), rows)
        summary[name] = Counter(item['decision'] for item in rows)
        todo = [item for item in rows if item['decision'] in ('translate', 'moved', 'review_binding', 'inspect')]
        if name == 'images':
            # Preserve every location and the evidence for the operator. Only
            # the manual inspection list is grouped by unique pixel content.
            observations_out = [r for r in rows if r['decision'] in ('existing_alias', 'observed_original')]
            dump(out/'image-observations.json', observations_out)
            summary['observation_locations'] = len(observations_out)
            todo = list({r['pixel']: r for r in todo}.values())
            summary['unique_pixels'] = len({r['pixel'] for r in rows})
            summary['excluded_pixels'] = len({r['pixel'] for r in rows if r['decision'] == 'excluded'})
            summary['new_pixels'] = len(todo)
        dump(out/(name+'-todo.json'), todo)
    return summary
