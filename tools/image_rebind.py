"""Reconcile an offline image inventory with locally reviewed PNGs. Never publishes."""
import base64
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import re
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
