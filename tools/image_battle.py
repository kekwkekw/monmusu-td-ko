"""Rebind verified battle sprites to a captured Windows asset version, offline."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

from image_atlas_compare import inventory, matches
from image_fixed_atlas import identity
from image_rebind import lines, read, sha, write
from image_refresh import refresh


ASSETS = {
    'battle': 'assets/resources/spriteatlas/battle/battle.spriteatlas',
    'result': 'assets/resources/spriteatlas/battleresult/battleresult.spriteatlas',
    'pointers': 'assets/resources/battle/btl_rangetarget/btl_rangetarget.prefab',
}
POINTERS = {'Btl_RangeTarget', 'Btl_EnemyRangeTarget'}


def snapshot(folder):
    version = read(folder/'version.json')['data']['version']
    source = read(folder/'manifest-source.json')
    raw = (folder/'ablist.json').read_bytes()
    manifest = json.loads(raw)
    if (not re.fullmatch('[0-9a-f]{10}', version) or source['asset_version'] != version
            or source['platform'] != 'windows_r18' or str(manifest['baseVersion']) != str(source['base_version'])):
        raise ValueError('Inconsistent Windows R18 snapshot')
    assets = {item['path']: item for item in manifest['data']}
    if len(assets) != len(manifest['data']):
        raise ValueError('Duplicate logical asset key')
    return dict(asset_version=version, sha256=sha(raw), count=len(assets)), assets


def discover(index):
    found = {key: [] for key in ASSETS}
    for row in lines(index):
        for key, path in ASSETS.items():
            if path in row['paths']:
                found[key].append(row)
    return found


def resolve(rows, assets, folders, previous):
    if len(rows) != 1:
        raise ValueError(f'Expected one indexed bundle, found {len(rows)}')
    name = rows[0]['name']
    if not re.fullmatch(r'[a-f0-9]{64}\.bytes', name):
        raise ValueError('Invalid bundle key')
    logical = name[32:]
    item = assets.get(logical)
    if not item or item['hash'] + logical != name:
        raise ValueError('Stale container index: ' + name)
    for folder in folders:
        path = folder/name
        if path.is_file():
            digest = sha(path.read_bytes())
            if path.stat().st_size != item['size'] or digest != rows[0]['sha256']:
                raise ValueError('Index/file mismatch: ' + name)
            old = previous.get(logical)
            return path, dict(key=name, sha256=digest, previous_key=old['hash'] + logical if old else None)
    raise FileNotFoundError('Missing current bundle: ' + name)


def pointer_sprites(path):
    import UnityPy
    env = UnityPy.Environment()
    env.load_file(path.read_bytes(), name=path.name)
    sprites = {}
    for obj in env.objects:
        if obj.type.name != 'Sprite':
            continue
        sprite = obj.read()
        if sprite.m_Name in sprites:
            raise ValueError('Ambiguous range sprite')
        sprites[sprite.m_Name] = dict(path_id=str(obj.path_id), width=sprite.m_Rect.width, height=sprite.m_Rect.height)
    return sprites


def family(rule):
    if rule['name'] in POINTERS:
        return 'pointers'
    if '-BattleResult-' in rule['source_textures'][0]['name']:
        return 'result'
    # Built-in assets use bare path IDs. Bundle inventory IDs include an object index.
    key, = rule['source_ids']
    return 'builtin' if '_' not in key.split(':', 1)[1] else 'battle'


def bind(rule, digest, sprites):
    source, = rule['source_textures']
    prefix, _, original, path_id = source['evidence'].split(':')
    if prefix != 'battle' or digest != original:
        raise ValueError('source_changed')
    if not any(s.startswith(digest + ':') and s.split(':', 1)[1].split('_')[-1] == path_id
               for s in rule['source_ids']):
        raise ValueError('unregistered_source')
    sprite = sprites.get(rule['name'])
    if not sprite or sprite['path_id'] != path_id:
        raise ValueError('sprite_path_changed')
    if (sprite['width'], sprite['height']) != (rule['width'], rule['height']):
        raise ValueError('canvas_changed')
    if rule['name'] in POINTERS:
        return dict(source_sha256=digest, path_id=path_id)
    if not matches([rule], sprite):
        raise ValueError('texture_region_or_pixels_changed')
    return dict(sprite, source_sha256=digest, source_ids=rule['source_ids'])


def run(base, manifest, index, builtin, out, bundles=(), previous=None, atlas=None):
    if out.exists() and any(out.iterdir()):
        raise ValueError('Choose a fresh output directory for this snapshot')
    catalog = base/'images.json'
    raw = catalog.read_bytes()
    doc = json.loads(raw)
    if doc['schema'] != 'monmusu-images-v2':
        raise ValueError('Expected reviewed v2 baseline')
    rules = [e for e in doc['entries'] if any(s['evidence'].startswith('battle:') for s in e['source_textures'])]
    if not rules:
        raise ValueError('No battle rules in baseline')
    current, assets = snapshot(manifest)
    prior, old = snapshot(previous) if previous else (None, {})
    found = discover(index)
    version = current['asset_version']
    out.mkdir(parents=True, exist_ok=True)
    fixed = dict(catalog_sha256=sha(raw), asset_version=version, entries={}, pointers={})
    report = dict(current=current, previous=prior, baseline=sha(raw), baseline_version=doc['asset_version'],
                  index_sha256=sha(index.read_bytes()), sources={}, rules=[])
    for group in (*ASSETS, 'builtin'):
        info = report['sources'][group] = {}
        try:
            if group == 'builtin':
                path = builtin
                info.update(key=path.name, sha256=identity(path))
            else:
                path, evidence = resolve(found[group], assets, [manifest/'bundles', *bundles], old)
                info.update(evidence)
            if group == 'pointers':
                sprites = pointer_sprites(path)
            else:
                sprites = inventory(path, 'BattleResult' if group == 'result' else 'Battle',
                                    out, group, save_canvases=False)
            if identity(path) != info['sha256']:
                raise ValueError('Source changed while reading')
        except Exception as error:
            info['error'] = f'{type(error).__name__}: {error}'
            continue
        for rule in rules:
            if family(rule) != group:
                continue
            try:
                item = bind(rule, info['sha256'], sprites)
            except ValueError as error:
                info.setdefault('reasons', {})[rule['id']] = str(error)
                continue
            fixed['pointers' if group == 'pointers' else 'entries'][rule['id']] = item
    for rule in rules:
        group = family(rule)
        info = report['sources'][group]
        reason = info.get('error') or info.get('reasons', {}).get(rule['id'])
        report['rules'].append(dict(id=rule['id'], name=rule['name'], group=group,
                                    approved=rule['source_textures'][0]['evidence'], png=rule['sha256'],
                                    review=rule['review_id'], decision='review' if reason else 'exact', reason=reason))
    counts = Counter(r['decision'] for r in report['rules'])
    summary = dict(version=version, exact=counts['exact'], review=counts['review'],
                   groups=Counter(r['group'] for r in report['rules']))
    report['summary'] = summary
    write(out/'report.json', report)
    if counts['review']:
        return summary
    write(out/'regions.json', fixed)
    # A battle-only run must preserve every non-battle rule, including Common and Event.
    if atlas is None:
        atlas = out/'unchanged.json'
        write(atlas, dict(summary=dict(catalog_sha256=sha(raw), decisions={}), entries=[]))
    refresh(base, atlas, out/'catalog', version, fixed=out/'regions.json')
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('base', 'manifest', 'index', 'builtin', 'out'):
        parser.add_argument('--'+key, type=Path, required=True)
    parser.add_argument('--bundles', type=Path, action='append', default=[], help='Additional exact-key bundle directory')
    parser.add_argument('--previous', type=Path, help='Previous manifest directory for change analysis')
    parser.add_argument('--atlas', type=Path, help='Optional Common decisions from the same baseline')
    result = run(**vars(parser.parse_args()))
    print(json.dumps(result))
    return 2 if result['review'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
