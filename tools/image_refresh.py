"""Build a local v2 image catalog from an approved baseline and observed game material."""
import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from image_catalog import validate
from image_atlas_compare import matches, registered_source
from image_stage import save


def read(path):
    return json.loads(path.read_bytes())


def emit(path, doc):
    save(path, (json.dumps(doc, ensure_ascii=False, indent=1) + '\n').encode())


def rect(source):
    return [source[k] for k in ('x', 'y', 'w', 'h', 'offsetX', 'offsetY', 'rotation')]


def sprite_region(record):
    box, crop = record['rect'], record['texture_rect']
    x, y = round(crop['x']), round(crop['y'])
    return [x, y, round(crop['x']+crop['width'])-x, round(crop['y']+crop['height'])-y,
            x-round(box['x']), y-round(box['y']), (record['settings'] >> 2) & 15]


def refresh(base, atlas, out, version, texture=None, gpu=None, fixed=None):
    if out.resolve() == base.resolve():
        raise ValueError('Use a separate output folder')
    before = hashlib.sha256((base/'images.json').read_bytes()).hexdigest()
    catalog = read(base/'images.json')
    entries = catalog['entries']
    cumulative = catalog['schema'] == 'monmusu-images-v2'
    decisions = read(atlas)
    refs = [decisions['summary']]
    other = read(fixed) if fixed else None
    if other:
        if other.get('asset_version', version) != version:
            raise ValueError('Battle evidence belongs to a different asset version')
        if 'asset_version' in other:
            expected = {e['id'] for e in entries if any(
                s['evidence'].startswith('battle:') for s in e['source_textures'])}
            if (set(other['entries']) | set(other['pointers'])) != expected:
                raise ValueError('Incomplete battle evidence')
        refs.append(other)
    if cumulative:
        if gpu or texture:
            raise ValueError('For a v2 atlas refresh omit --texture and --gpu. Existing texture evidence is retained.')
    else:
        if catalog['schema'] != 'monmusu-images-v1' or not texture:
            raise ValueError('Initial v1 conversion requires --texture')
        textures = read(texture/'evidence.json')
        sprites = read(texture/'sprite_map.json')
        refs.extend([textures, sprites])
    for ref in refs:
        if ref['catalog_sha256'] != before:
            raise ValueError('Source evidence is for a different catalog')
    extras = defaultdict(set)
    for profile in gpu or ():
        observed = read(profile)
        if (observed['catalog_sha256'] != before or
                observed['evidence_sha256'] != hashlib.sha256((texture/'evidence.json').read_bytes()).hexdigest() or
                observed['sprite_map_sha256'] != hashlib.sha256((texture/'sprite_map.json').read_bytes()).hexdigest()):
            raise ValueError('Hardware profile is for different source evidence')
        for raw, digest in observed['by_raw'].items():
            extras[raw].add(digest)
    by_id = {e['id']: e for e in entries}
    if len(by_id) != len(entries):
        raise ValueError('Duplicate baseline rule')
    additions = defaultdict(list)
    changes, bindings = [], []
    for row in decisions['entries']:
        if row['decision'] == 'history':
            from common_policy import historical
            previous = historical(entries, row['new'])
            if previous is None or previous['id'] != row['id'] or previous['sha256'] != row['history_png']:
                raise ValueError('Stale Common source history')
            continue
        if row['decision'] == 'fixed':
            spec = catalog['common_policy']['fixed'][row['name']]
            if spec['id'] != row['fixed_id']:
                raise ValueError('Stale Common policy decision')
            continue
        if row.get('retire_fixed'):
            catalog['common_policy']['fixed'].pop(row['name'], None)
        for phase in ('old', 'builtin', 'new'):
            if phase == 'new' and row['decision'] not in ('registered', 'exact', 'same_design'):
                changes.append(dict(name=row['name'], reason=row['reason'], source=(row['new'] or {}).get('rgba_sha256')))
                continue
            image_id = row['id' if phase == 'new' else phase+'_id']
            if phase != 'new' and not image_id:
                continue  # removed, previously withheld or ambiguous
            e = by_id[image_id]
            s = row[phase]
            if (s['name'], s['width'], s['height']) != (e['name'], e['width'], e['height']):
                raise ValueError('Mismatched sprite ' + image_id)
            origin = row['origin'] if phase == 'new' else phase
            if image_id != row[origin+'_id'] or e['sha256'] != row[origin+'_png']:
                raise ValueError('Review selects another PNG ' + image_id)
            if phase != 'new':
                if not matches([e], s):
                    raise ValueError('Origin is not bound to this art ' + image_id)
            reason = row['decision'] if phase == 'new' else phase
            evidence = reason + ':' + s['bundle_sha256'] + ':' + str(s['path_id'])
            if reason == 'registered':
                source = registered_source(e, s)
                if not cumulative or origin != 'new' or not source or matches(entries, s) != [e]:
                    raise ValueError('Invalid existing binding ' + image_id)
                evidence = source['evidence']
            else:
                additions[image_id].append(dict(name=s['texture'], width=s['tw'], height=s['th'],
                                              region=rect(s), rgba_sha256=[s['rgba_sha256']], evidence=evidence))
            bindings.append(dict(phase=phase, name=s['name'], id=image_id, png=e['sha256'],
                                 texture=s['texture'], region=rect(s), evidence=evidence,
                                 canvas_sha256=s['canvas_sha256'], review=e['review_id']))
    counts = Counter()
    for e in entries:
        ident = e['id']
        e.pop('source_rgba', None)
        if (other and e['kind'] == 'sprite' and e['name'] in ('Btl_RangeTarget', 'Btl_EnemyRangeTarget')
                and e['source_textures'][0].get('evidence', '').startswith('battle:')):
            item = other.get('pointers', {}).get(ident)
            source, = e['source_textures']
            _, _, original, path_id = source['evidence'].split(':')
            if not item or item['source_sha256'] != original or item['path_id'] != path_id:
                raise ValueError('Missing or changed range pointer. Regenerate --fixed with --pointers: ' + ident)
            source['evidence'] = f'battle:{version}:{original}:{path_id}'
            counts['battle'] += 1
            continue
        if other and ident in other['entries']:
            item = other['entries'][ident]
            if (not matches([e], item) or len(e['source_textures']) != 1 or
                    not set(item['source_ids']).intersection(e['source_ids'])):
                raise ValueError('Fixed atlas origin mismatch ' + ident)
            battle = any(k in item['texture'] for k in ('-Battle-', '-BattleResult-'))
            origin = ('battle:' + version + ':' if battle else 'event:') + item['source_sha256'] + ':' + str(item['path_id'])
            source = e['source_textures'][0]
            if cumulative and battle:
                if source['evidence'].split(':')[2:] != [item['source_sha256'], str(item['path_id'])]:
                    raise ValueError('Changed battle evidence ' + ident)
                source['evidence'] = origin
            else:
                source.update(region=rect(item), rgba_sha256=[item['rgba_sha256']], evidence=origin)
            counts['battle' if battle else 'event'] += 1
            continue
        if cumulative:
            # Do not forget a formerly reviewed drawing when a campaign ends.
            allowed = e['source_textures']
            for item in additions.get(ident, ()):
                if not any(all(src.get(k) == item[k] for k in ('name', 'width', 'height', 'region'))
                           and set(item['rgba_sha256']).issubset(src['rgba_sha256'])
                           for src in allowed):
                    allowed.append(item)
            source = allowed[0]['evidence'].split(':')[0]
            counts[{'texture':'full_source', 'battle':'battle', 'event':'event'}.get(source, 'atlas')] += 1
            continue
        if ident in additions:
            e['source_textures'] = additions[ident]
            counts['atlas'] += 1
            continue
        sources = textures if e['kind'] == 'texture' else sprites
        data = sources['entries'].get(ident)
        if not data:
            raise ValueError('Missing evidence for ' + ident + ' (supply --fixed for battle/event atlases)')
        if len(e['source_textures']) != 1 or data['ko_png_sha256'] != e['sha256'] or len(data['raw_sha256']) != 1:
            raise ValueError('Ambiguous image evidence ' + ident)
        raw = data['raw_sha256'][0]
        s = e['source_textures'][0]
        region = [0, 0, s['width'], s['height'], 0, 0, 0]
        if e['kind'] == 'sprite':
            regions = {tuple(sprite_region(sources['sources'][k])) for k in data['source_ids']}
            if len(regions) != 1:
                raise ValueError('Ambiguous geometry ' + ident)
            region = list(regions.pop())
        digests = set(data['rgba_sha256'])
        digests.update(extras.get(raw, ()))
        s.update(region=region, rgba_sha256=sorted(digests), evidence='texture:'+raw)
        counts['full_source'] += 1
    (out/'images').mkdir(parents=True, exist_ok=True)
    for path in sorted({e['file'] for e in entries}):
        if not path.startswith('images/') or not Path(path).name == path[7:] or not path.endswith('.png'):
            raise ValueError('Invalid relative PNG path')
        save(out/path, (base/path).read_bytes())
    result = dict(schema='monmusu-images-v2', asset_version=version, entries=entries)
    if 'common_policy' in catalog:
        result['common_policy'] = catalog['common_policy']
    emit(out/'images.json', result)
    validate(out, local=True)
    emit(out/'changes.json', changes)
    emit(out/'bindings.json', bindings)
    summary = dict(version=version, baseline=before, schema='monmusu-images-v2',
                   catalog=hashlib.sha256((out/'images.json').read_bytes()).hexdigest(),
                   rules=len(entries), pngs=len({e['file'] for e in entries}), rules_by_kind=counts,
                   decisions=decisions['summary']['decisions'], withheld=len(changes), gpu_sources=len(extras))
    summary['stale_battle_ids'] = [
        e['id'] for e in entries if any(s['evidence'].startswith('battle:') and
        not s['evidence'].startswith(f'battle:{version}:') for s in e['source_textures'])]
    emit(out/'summary.json', summary)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('base', 'atlas', 'out'):
        parser.add_argument('--'+key, type=Path, required=True)
    parser.add_argument('--texture', type=Path, help='Offline texture evidence for the initial v1 migration')
    parser.add_argument('--fixed', type=Path, help='Battle, BattleResult and Event evidence from image_fixed_atlas.py')
    parser.add_argument('--version', required=True)
    parser.add_argument('--gpu', type=Path, action='append', help='Hardware decoder evidence, repeat for each adapter')
    print(json.dumps(refresh(**vars(parser.parse_args())), ensure_ascii=False))


if __name__ == '__main__':
    main()
