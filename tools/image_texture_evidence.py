"""Bind standalone image rules to the original Texture2D bytes from a local crawl.

Use the matching image_rebind inventory and acquisition-final.jsonl. Hashes in an
image rule describe its translated PNG, while this report describes its inputs.
UnityPy and Pillow are only needed to decode the original local assets.
"""
from __future__ import annotations

import argparse
import base64
from collections import Counter, defaultdict
import gc
import json
from pathlib import Path
import re

from image_rebind import fingerprint, lines, pixel_hash, read, sha, write


def object_id(key):
    """Both the extractor's sha:index_pathID and rebind's sha:pathID are valid."""
    digest, local = key.split(':', 1)
    if not re.fullmatch('[0-9a-f]{64}', digest) or not re.fullmatch(r'(?:[0-9]+_)?-?[0-9]+', local):
        raise ValueError(f'Invalid source identifier {key!r}')
    return digest, int(local.rsplit('_', 1)[-1])


def visible_hash(rgba):
    """Hash top-down straight RGBA8. Preserve every nonzero alpha and RGB byte."""
    im = rgba.convert('RGBA')
    mask = im.getchannel('A').point([255]+[0]*255)
    im.paste((0, 0, 0, 0), mask=mask)
    return sha(im.tobytes())


def sample_difference(expected, actual):
    """The previous 32x16 matcher, kept here solely for negative controls."""
    if len(expected) != 2048 or len(actual) != 2048:
        raise ValueError('Expected a pair of 32x16 RGBA samples')
    diff = [abs(a-b) for a,b in zip(expected, actual)]
    return dict(peak=max(diff), total=sum(diff), accepted=max(diff)<=8 and sum(diff)*2<=3*len(diff))


def shape(x):
    return x['name'], x['width'], x['height']


def plan(entries, inventory):
    """Resolve texture and standalone sprite input IDs within the same receipt."""
    by_key = defaultdict(list)
    for s in inventory.values():
        if s['kind']=='texture':
            by_key[(s['id'].split(':',1)[0], *shape(s))].append(s['id'])
    textures, sprites, dependencies = {}, {}, {}
    for entry in entries:
        key = entry['id']
        full = [shape(s) for s in entry['source_textures']]
        if entry['kind']=='sprite' and all(name.startswith('sactx-') for name, _, _ in full):
            continue
        if not entry['source_ids'] or not full or key in textures or key in sprites:
            raise ValueError(f'Invalid or duplicate image rule {key}')
        for sid in entry['source_ids']:
            source = inventory[sid]
            bundle, _ = object_id(sid)
            backing = (source['texture'],source['tw'],source['th'])
            if shape(source)!=shape(entry) or entry['kind']!=source['kind'] or backing not in full:
                raise ValueError(f'Source mismatch {sid} for {key}')
            if entry['kind']=='texture':
                if shape(source)!=backing:
                    raise ValueError(f'Inconsistent texture identity {sid}')
                textures.setdefault(key,[]).append(sid)
            elif entry['kind']=='sprite':
                candidates=by_key[(bundle,*backing)]
                if len(candidates)!=1:
                    raise ValueError(f'Expected one backing texture for {sid}, got {candidates}')
                sprites.setdefault(key,[]).append(candidates[0])
                dependencies[sid]=candidates[0]
            else:
                raise ValueError(f'Unknown image kind for {key}')
    return textures, sprites, dependencies


def open_bundle(path, digest=None):
    import UnityPy
    raw=path.read_bytes()
    actual=sha(raw)
    if digest is not None and actual!=digest:
        raise ValueError(f'Bundle SHA-256 mismatch for {path.name}')
    env=UnityPy.Environment()
    env.load_file(raw,name=path.name)
    return env, actual


def texture_record(obj, digest, decoded):
    from UnityPy.enums import TextureFormat
    tex = obj.read()
    raw = tex.get_image_data()  # includes the complete mip chain, inline or in .resS
    if not raw:
        raise ValueError(f'Empty Texture2D {obj.path_id}')
    raw_sha = sha(raw)
    fmt = int(tex.m_TextureFormat)
    transform = (tex.m_Width,tex.m_Height,fmt,raw_sha,tuple(obj.version),int(obj.platform),
                 bytes(tex.m_PlatformBlob or b''))
    if transform not in decoded:
        im = tex.image.convert('RGBA')
        if im.size!=(tex.m_Width,tex.m_Height):
            raise ValueError(f'Unexpected decoded dimensions for {obj.path_id}')
        decoded[transform]=(pixel_hash(im),visible_hash(im),fingerprint(im))
    original,visible,sample = decoded[transform]
    stream = tex.m_StreamData
    rec = dict(bundle_sha256=digest, path_id=str(obj.path_id),
               serialized_file=obj.assets_file.name, name=tex.m_Name, width=tex.m_Width,
               height=tex.m_Height, format=TextureFormat(fmt).name, format_id=fmt,
               mip_count=tex.m_MipCount, color_space=tex.m_ColorSpace, readable=bool(tex.m_IsReadable),
               storage='inline' if tex.image_data else 'stream', raw_bytes=len(raw),
               raw_sha256=raw_sha, rgba_sha256=visible, inventory_pixel=original)
    if stream and stream.size:
        rec['stream'] = dict(name=stream.path,offset=int(stream.offset),size=int(stream.size))
    return rec,sample


def collect(path, digest, wanted, deps, inventory, decoded):
    env,_=open_bundle(path,digest)
    objects={}
    for obj in env.objects:
        if obj.type.name in ('Texture2D','Sprite'):
            if obj.path_id in objects:
                raise ValueError(f'Ambiguous path_id {obj.path_id} in {path.name}')
            objects[obj.path_id]=obj
    result={}
    for sid in sorted(wanted):
        obj=objects[object_id(sid)[1]]
        if obj.type.name!='Texture2D':
            raise ValueError(f'Not a Texture2D {sid}')
        rec,sample=texture_record(obj,digest,decoded)
        src=inventory[sid]
        if shape(rec)!=shape(src) or rec['inventory_pixel']!=src['pixel']:
            raise ValueError(f'Original texture does not match inventory {sid}')
        result[sid]=(rec,sample)
    links={}
    for sprite,tid in deps.items():
        obj=objects[object_id(sprite)[1]]
        if obj.type.name!='Sprite':
            raise ValueError(f'Not a Sprite {sprite}')
        sp=obj.read_typetree()
        rd=sp['m_RD']
        ref=rd['texture']
        rect=sp['m_Rect']
        src=inventory[sprite]
        if (ref['m_FileID'] or ref['m_PathID']!=object_id(tid)[1] or
            obj.assets_file.name!=result[tid][0]['serialized_file'] or
            (sp.get('m_SpriteAtlas') or {}).get('m_PathID') or
            (sp['m_Name'],int(rect['width']),int(rect['height']))!=shape(src) or
            (rd.get('alphaTexture') or {}).get('m_PathID')):
            raise ValueError(f'Sprite does not reference the recorded texture {sprite}')
        links[sprite]=dict(texture_source_id=tid, path_id=str(obj.path_id),
                           rect=rect, texture_rect=rd['textureRect'], settings=rd['settingsRaw'])
    return result, links


def rule_evidence(entry, ids, originals):
    records=[originals[sid][0] for sid in ids]
    rule={k:entry[k] for k in ('name','width','height','source_ids')}
    rule.update(ko_png_sha256=entry['sha256'],
                rgba_sha256=sorted({s['rgba_sha256'] for s in records}),
                raw_sha256=sorted({s['raw_sha256'] for s in records}),
                formats=sorted({s['format'] for s in records}))
    if entry.get('source_rgba'):
        sample=base64.b64decode(entry['source_rgba'],validate=True)
        if any(sample!=originals[sid][1] for sid in ids):
            raise ValueError('Wrong sample for '+entry['id'])
    return rule


def export(catalog, current, acquisition, out, bundles=None):
    import UnityPy
    raw=catalog.read_bytes()
    document=json.loads(raw)
    entries=document['entries']
    index={e['id']:e for e in entries}
    if document.get('schema')!='monmusu-images-v1' or len(entries)!=len(index):
        raise ValueError('Expected an unambiguous v1 catalog')
    inventory={s['id']:s for s in read(current)}
    textures,sprites,deps=plan(entries,inventory)
    by_bundle,refs=defaultdict(set),defaultdict(dict)
    for group in [textures,sprites]:
        for ids in group.values():
            for sid in ids:
                by_bundle[object_id(sid)[0]].add(sid)
    for sprite,tid in deps.items():
        refs[object_id(sprite)[0]][sprite]=tid
    receipts=defaultdict(list)
    for row in lines(acquisition):
        if row['sha256'] in by_bundle:
            receipts[row['sha256']].append(row)
    sources,links,provenance,decoded={},{},{},{}
    for n,(digest,wanted) in enumerate(sorted(by_bundle.items()),1):
        if not receipts[digest]:
            raise ValueError('Missing bundle receipt '+digest)
        rows=receipts[digest]
        path=Path(rows[0]['path'])
        if bundles:
            path=bundles/path.name
        result,mapping=collect(path,digest,wanted,refs[digest],inventory,decoded)
        sources.update(result)
        links.update(mapping)
        provenance[digest]=[dict(file=Path(r['path']).name,path=r['asset']['path'],
                                 hash=r['asset']['hash'],bytes=r['bytes']) for r in rows]
        if n%50==0:
            gc.collect()
            print(f'{n}/{len(by_bundle)} bundles, {len(sources)} sources',flush=True)
    meta=dict(schema='monmusu-texture-evidence-v1',catalog_sha256=sha(raw),
              inventory_sha256=sha(current.read_bytes()),receipt_sha256=sha(acquisition.read_bytes()),
              unitypy=UnityPy.__version__,rgba_layout='mip0 RGBA8 top-left row-major, A=0 -> 00000000, no header',
              raw_layout='stored Texture2D payload, including all mips, no header')
    t_rules={k:rule_evidence(index[k],ids,sources) for k,ids in textures.items()}
    reverse=defaultdict(set)
    for key,ids in textures.items():
        for sid in ids:
            reverse[sid].add(key)
    s_rules={}
    for key,ids in sprites.items():
        rule=rule_evidence(index[key],ids,sources)
        covers=(all(shape(rule)==shape(sources[sid][0]) for sid in ids)
                and all(links[s]['rect']['x']==links[s]['rect']['y']==0 for s in rule['source_ids']))
        rule.update(full_texture=covers,texture_source_ids=sorted(set(ids)),
                    texture_rule_ids=sorted(set().union(*(reverse.get(sid,()) for sid in ids))))
        s_rules[key]=rule
    summary=dict(catalog=len(entries),textures=len(t_rules),sprite_full=sum(e['full_texture'] for e in s_rules.values()),
                 sprite_partial=sum(not e['full_texture'] for e in s_rules.values()),
                 excluded_atlas=len(entries)-len(t_rules)-len(s_rules),bundles=len(provenance),
                 direct_texture_ids=len(reverse),all_texture_ids=len(sources),sprite_ids=len(links),
                 distinct_rgba=len({r['rgba_sha256'] for r,_ in sources.values()}),
                 distinct_raw=len({r['raw_sha256'] for r,_ in sources.values()}),
                 formats=Counter(r['format'] for r,_ in sources.values()),
                 readable=Counter(str(r['readable']) for r,_ in sources.values()),
                 mips=Counter(str(r['mip_count']) for r,_ in sources.values()))
    out.mkdir(parents=True,exist_ok=True)
    write(out/'evidence.json',dict(meta,summary=summary,entries=t_rules,bundles=provenance,
                                     sources={sid:rec for sid,(rec,_) in sources.items()}))
    write(out/'sprite_map.json',dict(meta,entries=s_rules,sources=links))
    print(json.dumps(summary,ensure_ascii=False),flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for arg in ('catalog','current','acquisition','out'):
        parser.add_argument('--'+arg,type=Path,required=True)
    parser.add_argument('--bundles',type=Path,help='Relocated original receipt files')
    export(**vars(parser.parse_args()))


if __name__=='__main__':
    main()
