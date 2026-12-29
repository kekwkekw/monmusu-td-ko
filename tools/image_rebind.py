"""Reconcile a crawled image inventory with locally reviewed PNGs. Never publishes."""
import argparse
import base64
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
import gc
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import struct


def read(path):
    return json.loads(path.read_bytes())


def write(path, data):
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temp.replace(path)


def lines(path):
    with path.open(encoding='utf-8') as f:
        for line in f:
            yield json.loads(line)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def pixel_hash(im):
    return sha(struct.pack('>II', *im.size) + im.convert('RGBA').tobytes())


def fingerprint(im):
    src = im.convert('RGBA')
    return bytes(channel for row in range(16) for col in range(32)
                 for channel in src.getpixel(((2 * col + 1) * src.width // 64,
                                              (2 * row + 1) * src.height // 32)))


@dataclass(frozen=True)
class Source:
    id: str
    kind: str
    name: str
    width: int
    height: int
    pixel: str
    texture: str
    tw: int
    th: int

    @property
    def key(self):
        return self.kind, self.name, self.width, self.height, self.texture, self.tw, self.th


def old_inventory(db):
    """Resolve Sprite.rect (full canvas), not the possibly trimmed pixel crop."""
    inventory = defaultdict(list)
    with sqlite3.connect(db.resolve().as_uri() + '?mode=ro', uri=True) as con:
        rows = {r[0]: r for r in con.execute(
            "select id,kind,sha,name,pixel,width,height,details from objects join decoded using(id) "
            "where pixel is not null and kind in ('Texture2D','Sprite')")}
    for row in rows.values():
        i, kind, bundle, name, pixel, w, h, details = row
        if kind == 'Sprite':
            detail = json.loads(details)
            rect = detail['rect']
            w, h = int(rect['width']), int(rect['height'])
            texture = rows[detail['texture_id']]
        else:
            texture = row
        inventory[bundle].append(Source(i, 'sprite' if kind == 'Sprite' else 'texture', name,
                                        w, h, pixel, texture[3], texture[5], texture[6]))
    return inventory


def crop_sprite(flipped, rd):
    from PIL import Image
    # Same bottom-up crop/packing convention as image_intake.Decoder.sprite.
    r = rd['textureRect']
    im = flipped.crop((r['x'], r['y'], r['x'] + r['width'], r['y'] + r['height']))
    flags = rd['settingsRaw']
    rotation = (flags >> 2) & 15
    if flags & 1 and 1 <= rotation <= 4:
        op = (Image.Transpose.FLIP_LEFT_RIGHT, Image.Transpose.FLIP_TOP_BOTTOM,
              Image.Transpose.ROTATE_180, Image.Transpose.ROTATE_270)[rotation - 1]
        im = im.transpose(op)
    return im.transpose(Image.Transpose.FLIP_TOP_BOTTOM)


def scan_file(path, digest, pixels, standalone, *, sprite_textures=None, on_texture=None):
    import UnityPy
    from PIL import Image
    if standalone:
        env = UnityPy.load(str(path))
    else:
        raw = path.read_bytes()
        if sha(raw) != digest:
            raise ValueError(f'Crawler receipt mismatch for {path}')
        env = UnityPy.Environment()
        env.load_file(raw, name=path.name)
    textures, atlases, sprites, sources = {}, {}, [], []
    for obj in env.objects:
        if obj.type.name == 'Texture2D':
            tex = obj.read()
            if not tex.m_Width or not tex.m_Height:
                continue
            im = tex.image.convert('RGBA')
            pixel = pixel_hash(im)
            textures[obj.path_id] = (tex.m_Name, im.transpose(Image.Transpose.FLIP_TOP_BOTTOM))
            sources.append(Source(f'{digest}:{obj.path_id}', 'texture', tex.m_Name, *im.size, pixel, tex.m_Name, *im.size))
            if on_texture is not None:
                on_texture(sources[-1], tex, im)
            if not (pixels / (pixel + '.bin')).exists():
                (pixels / (pixel + '.bin')).write_bytes(fingerprint(im))
        elif obj.type.name == 'SpriteAtlas':
            atlases[obj.path_id] = {json.dumps(k, sort_keys=True): v for k, v in obj.read_typetree()['m_RenderDataMap']}
        elif obj.type.name == 'Sprite':
            sprites.append((obj.path_id, obj.read_typetree()))
    for path_id, sprite in sprites:
        rd = sprite['m_RD']
        ptr = sprite.get('m_SpriteAtlas') or {}
        if ptr.get('m_PathID'):
            rd = atlases[ptr['m_PathID']][json.dumps(sprite['m_RenderDataKey'], sort_keys=True)]
        if rd['texture']['m_FileID'] or (rd.get('alphaTexture') or {}).get('m_PathID'):
            raise ValueError(f'External or split-alpha texture: {path} / {path_id}')
        tex, flipped = textures[rd['texture']['m_PathID']]
        if sprite_textures is not None:
            sprite_textures[f'{digest}:{path_id}'] = f"{digest}:{rd['texture']['m_PathID']}"
        im = crop_sprite(flipped, rd)
        pixel = pixel_hash(im)
        if ptr.get('m_PathID') and not (pixels / (pixel + '.png')).exists():
            im.save(pixels / (pixel + '.png'), compress_level=1)
        rect = sprite['m_Rect']
        sources.append(Source(f'{digest}:{path_id}', 'sprite', sprite['m_Name'],
                              int(rect['width']), int(rect['height']), pixel, tex, *flipped.size))
    return sources


def game_extras(data, remote):
    """Supplement the crawler with installed atlases and newly cached local bundles.

    mtime only narrows the set to scan. Cached copies never replace the remote
    receipt. The same collision checks apply to both sources.
    """
    yield from data.glob("sharedassets*.assets")
    since = (remote / 'version.json').stat().st_mtime
    root = data / 'Caches'
    if root.is_dir():
        for folder in root.iterdir():
            if len(folder.name) == 64 and folder.stat().st_mtime >= since:
                yield from folder.glob('*/__data')


def current_inventory(args, old):
    indexed, targets = set(), {}
    for row in lines(args.containers):
        indexed.add(row['sha256'])
        if row['types'].get('Texture2D'):
            targets[row['sha256']] = row
    acquired, paths = set(), {}
    for row in lines(args.remote / 'acquisition-final.jsonl'):
        acquired.add(row['sha256'])
        if row['sha256'] in targets:
            paths[row['sha256']] = Path(row['path'])
    if indexed != acquired:
        raise ValueError("Container index does not describe this acquisition")
    extra = {}
    game_paths = list(game_extras(args.game_data, args.remote)) if args.game_data else []
    for path in sorted(set(args.extra_bundle + game_paths)):
        digest = sha(path.read_bytes())
        stream = path.with_suffix(path.suffix + '.resS')
        if stream.exists():
            digest = sha(bytes.fromhex(digest) + bytes.fromhex(sha(stream.read_bytes())))
        if digest not in paths:
            extra[digest] = path
    stats = Counter(texture_bundles=len(paths), extra_bundles=len(extra))
    pixels = args.cache / 'pixels'
    pixels.mkdir(parents=True, exist_ok=True)
    active = []
    for digest, path in (paths | extra).items():
        record = args.cache / ('v1-' + digest + '.json')
        cached = old.get(digest)
        if cached and digest in targets and Counter(s.kind for s in cached) == Counter(
                texture=targets[digest]['types']['Texture2D'], sprite=targets[digest]['types'].get('Sprite', 0)):
            stats['reused_inventory'] += 1
        elif record.exists():
            cached = [Source(**obj) for obj in read(record)]
            stats['reused_delta'] += 1
        else:
            cached = scan_file(path, digest, pixels, path.suffix == '.assets')
            write(record, [asdict(s) for s in cached])
            stats['decoded'] += 1
            if stats['decoded'] % 32 == 0:
                print('Newly indexed', stats['decoded'], flush=True)
                gc.collect()
        active.extend(cached)
    write(args.cache / 'game-sources.json', {k: str(v) for k, v in extra.items()})
    return active, stats


def options():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--containers', type=Path, required=True)
    p.add_argument('--remote', type=Path, required=True)
    p.add_argument('--inventory', type=Path, required=True)
    p.add_argument('--extra-bundle', type=Path, action='append', default=[])
    p.add_argument('--game-data', type=Path)
    p.add_argument('--cache', type=Path, required=True)
    p.add_argument('--ready', type=Path, action='append', required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--base', type=Path)
    p.add_argument('--aliases', type=Path)
    return p.parse_args()


def load_ready(indices):
    ready = {}
    for index in indices:
        doc = read(index)
        for item in doc['entries']:
            if item['status'] != 'local_visual_review_passed':
                continue
            pixel = item['source_pixel_sha256']
            if pixel in ready and item['sha256'] != ready[pixel]['sha256']:
                raise ValueError('Multiple translations for source ' + pixel)
            ready[pixel] = dict(item, snapshot=doc['snapshot'],
                                file=index.parent / Path(item['ready_file']).name)
    return ready


def sample_for(args, pixel):
    from PIL import Image
    cached = args.cache / 'pixels' / (pixel + '.bin')
    if cached.is_file():
        sample = cached.read_bytes()
        if len(sample) != 2048:
            raise ValueError(f'Incomplete sample {pixel}')
        return sample
    with Image.open(args.inventory.parent / 'pixels' / (pixel + '.png')) as im:
        if pixel_hash(im) != pixel:
            raise ValueError(f'Pixel source mismatch {pixel}')
        return fingerprint(im)


def separate(samples, pixel):
    # ImageCatalog.SamePixels allows peak error 8 and mean error 1.5.
    # By the triangle inequality, exceeding twice either limit proves that
    # no readback can match both originals, even if one is untranslated.
    def disjoint(sample):
        total = 0
        for a, b in zip(samples[pixel], sample, strict=True):
            diff = abs(a - b)
            if diff > 16:
                return True
            total += diff
        return total > len(sample) * 3
    return all(disjoint(sample) for other, sample in samples.items() if other != pixel)


def selectors(entry):
    """v1 ImageCatalog.Match uses both the sprite canvas and its source texture."""
    for texture in entry['source_textures']:
        yield (entry['kind'], entry['name'], entry['width'], entry['height'],
               texture['name'], texture['width'], texture['height'])


def protected_rules(entries):
    result = defaultdict(list)
    for entry in entries:
        for key in selectors(entry):
            result[key].append(entry)
    return result


def overlaps(previous, contexts, sample):
    # Either suffix may be more specific. Match whole path components, so
    # "Home/Button" and "OtherHome/Button" can coexist. Empty means any path.
    for entry in previous:
        suffixes = entry['context_suffixes']
        if contexts and suffixes and not any(a == b or a.endswith('/' + b) or b.endswith('/' + a)
                                           for a in contexts for b in suffixes):
            continue
        saved = entry.get('source_rgba')
        if saved and sample:
            values = [base64.b64decode(value, validate=True) for value in (saved, sample)]
            if any(len(value) != 2048 for value in values):
                raise ValueError('Expected 32 by 16 RGBA samples')
            if separate(dict(enumerate(values)), 0):
                continue
        return True
    return False


def stage_png(out, item):
    digest = item['sha256']
    payload = item['file'].read_bytes()
    if (sha(payload) != digest or len(payload) < 33 or payload[:8] != b'\x89PNG\r\n\x1a\n'
            or payload[12:16] != b'IHDR' or list(struct.unpack('>II', payload[16:24])) != item['canvas']):
        raise ValueError('Ready PNG mismatch ' + item['id'])
    dest = out / 'images' / (digest + '.png')
    if not dest.is_file() or sha(dest.read_bytes()) != digest:
        temp = dest.with_suffix('.tmp')
        temp.write_bytes(payload)
        temp.replace(dest)
    return len(payload)


def rebind(args, active, old, stats):
    out = args.out
    (out / 'images').mkdir(parents=True, exist_ok=True)
    ready = load_ready(args.ready)
    base = read(args.base)['entries'] if args.base else []
    protected = protected_rules(base)
    aliases = {}
    if args.aliases:
        for row in read(args.aliases):
            if row.get('decision') == 'same_design':
                aliases[row['name'], row['texture'], row['pixel']] = row['source']

    # Compare at the granularity of actual runtime selectors. Include even
    # untranslated objects when testing for conflicts.
    groups = defaultdict(lambda: defaultdict(list))
    by_label = defaultdict(set)
    by_asset = defaultdict(list)
    for rows in old.values():
        for s in rows:
            if s.pixel in ready:
                by_label[s.key[:4]].add(s.pixel)
    for s in active:
        groups[s.key][s.pixel].append(s.id)
        if s.kind == 'sprite' and s.texture.startswith('sactx'):
            by_asset[s.name].append(s)
    decisions = defaultdict(set)
    rows, sizes, changes, bindings = [], {}, [], []
    for key, variants in sorted(groups.items()):
        kind, name, width, height, texture, tw, th = key
        if not name or not texture:
            continue
        # Numbered gacha labels are reused across banners. A full-size Sprite
        # selector would preempt the v1 runtime's sampled Texture fallback.
        nameplate = (name == texture and (width, height) == (tw, th)
                     and re.fullmatch(r'charaname_[0-9]+', name) is not None)
        if nameplate and kind == 'sprite':
            for pixel in variants:
                decisions[pixel].add('requires_sampled_texture')
            continue
        samples = None
        for pixel, ids in sorted(variants.items()):
            source = pixel
            if kind == 'sprite' and pixel not in ready and by_label.get(key[:4]):
                source = aliases.get((name, texture, pixel))
                changed = sorted(by_label[key[:4]])
                changes.append(dict(name=name, texture=texture, pixel=pixel, previous=changed,
                                    source_ids=sorted(ids), selected=source if source in changed else None))
                if not source or source not in changed:
                    for previous in changed:
                        decisions[previous].add('changed_source')
                    continue
            if source not in ready:
                continue
            item = ready[source]
            if item['canvas'] != [width, height]:
                decisions[source].add('canvas_mismatch')
                continue
            discriminator = None
            if nameplate or len(variants) > 1:
                if kind == 'sprite':
                    decisions[source].add('ambiguous_sprite')
                    continue
                if samples is None:
                    samples = {p: sample_for(args, p) for p in variants}
                if not separate(samples, pixel):
                    decisions[source].add('ambiguous_sample')
                    continue
                discriminator = base64.b64encode(samples[pixel]).decode('ascii')
            contexts = item.get('context_suffixes', [])
            if overlaps(protected.get(key, ()), contexts, discriminator):
                decisions[source].add('covered_by_base')
                continue
            digest = item['sha256']
            if digest not in sizes:
                sizes[digest] = stage_png(out, item), item['canvas']
            if sizes[digest][1] != item['canvas']:
                raise ValueError('Conflicting PNG dimensions for ' + digest)
            identifier = 'local-' + kind + '-' + sha(json.dumps([key, pixel]).encode())[:20]
            row = dict(id=identifier, kind=kind, name=name, width=width, height=height,
                       file=f'images/{digest}.png', sha256=digest, bytes=sizes[digest][0],
                       source_ids=sorted(set(ids)), context_suffixes=contexts,
                       source_textures=[dict(name=texture, width=tw, height=th)],
                       jp=item.get('jp') or '', ko=item.get('ko') or '',
                       review_status=item['status'], review_id=f"ready-{item['snapshot']}-{item['id']}")
            if discriminator:
                row['source_rgba'] = discriminator
            rows.append(row)
            decisions[source].add('linked')
            bindings.append(dict(id=identifier, ready_id=item['id'], source=source, pixel=pixel,
                                 basis='pixel' if pixel == source else 'visual_comparison'))
    excluded = [dict(id=item['id'], source=p, reasons=sorted(decisions[p]) or ['absent_from_snapshot'])
                for p, item in ready.items() if 'linked' not in decisions[p]]
    summary = dict(stats, ready=len(ready), linked=len(ready) - len(excluded),
                   excluded=len(excluded), selectors=len(rows), kinds=dict(Counter(r['kind'] for r in rows)),
                   visual_aliases=sum(x['basis'] == 'visual_comparison' for x in bindings),
                   sampled_textures=sum('source_rgba' in r for r in rows),
                   unique_pngs=len(sizes), payload_bytes=sum(size for size, _ in sizes.values()))
    base_changes = [dict(name=e['name'], context_suffixes=e['context_suffixes'],
                         known_textures=e['source_textures'], observed=[asdict(s) for s in by_asset[e['name']]])
                    for e in base]
    write(out / 'bindings.json', bindings)
    write(out / 'changes.json', dict(changed=changes, base=base_changes, excluded=excluded))
    write(out / 'summary.json', summary)
    write(out / 'images.json', dict(schema='monmusu-images-v1', entries=rows))
    return summary


def main():
    args = options()
    old = old_inventory(args.inventory)
    active, stats = current_inventory(args, old)
    print(json.dumps(rebind(args, active, old, stats), ensure_ascii=False))


if __name__ == '__main__':
    main()
