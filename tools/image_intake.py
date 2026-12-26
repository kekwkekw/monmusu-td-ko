"""Resumable image inventory/decoding from the preserved extraction snapshot.

No game/network/publication writes. Pixel exports are original evidence; Sprite
bounding crops are for text discovery, not production replacement geometry.
"""
import argparse
import concurrent.futures
import functools
import gzip
import hashlib
import json
import re
import sqlite3
import struct
import threading
import time
from collections import Counter
from pathlib import Path, PureWindowsPath

ROOT = Path(__file__).resolve().parents[1]
IMAGE_TYPES = {'Texture2D', 'Sprite', 'SpriteAtlas', 'Cubemap', 'RenderTexture'}
IMAGE_EXT = {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp', '.tga'}


def js(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def lines(path):
    with path.open(encoding='utf-8') as stream:
        for line in stream:
            yield json.loads(line)


def database(out):
    out.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(out / 'catalog.sqlite')
    db.execute('pragma journal_mode=WAL')
    db.executescript('''
        create table if not exists objects(id text primary key, kind text, sha text, name text, record text);
        create index if not exists objects_kind on objects(kind);
        create table if not exists resources(key text primary key, path text);
        create table if not exists sources(sha text primary key, provenance text);
        create table if not exists decoded(id text primary key, pixel text, width integer, height integer, details text, error text);
        create table if not exists ocr(pixel text primary key, result text);
        create table if not exists metadata(key text primary key, value text);
    ''')
    return db


def inventory(snapshot, out):
    db = database(out)
    if db.execute("select value from metadata where key='inventory_complete_v2'").fetchone():
        print('Inventory already complete', flush=True)
        return
    count = Counter()
    for row in lines(snapshot / 'indexes/provenance.jsonl'):
        db.execute('insert or replace into sources values(?,?)', (row['sha256'], js(row['sources'])))
    for n, row in enumerate(lines(snapshot / 'classification.jsonl'), 1):
        folder = Path(row['output_path'])
        typ = row.get('type', '')
        sha = row['source_sha256']
        if typ == 'BundleResource':
            key = sha + ':' + row['name'].replace('\\', '/').rsplit('/', 1)[-1]
            db.execute('insert or replace into resources values(?,?)', (key, str(folder / 'payload.bin')))
        elif row.get('kind') == 'binary' and row.get('folder') == 'file':
            suffix = PureWindowsPath(row['source_path']).suffix
            source_file = folder / ('source' + suffix if suffix else 'source.bin')
            db.execute('insert or replace into resources values(?,?)', (row['source_path'].lower(), str(source_file)))
            if suffix.lower() in IMAGE_EXT:
                typ = 'ImageFile'
        if typ in IMAGE_TYPES or typ == 'ImageFile':
            # Keep complete container provenance in the immutable original record.
            compact = {k: v for k, v in row.items() if k != 'containers'}
            compact['container_count'] = len(row.get('containers', []))
            compact['container_examples'] = row.get('containers', [])[:4]
            db.execute('insert or replace into objects values(?,?,?,?,?)', (row['id'], typ, sha, row.get('name', ''), js(compact)))
            count[typ] += 1
            if typ == 'Cubemap':
                for face in range(6):
                    child = {**compact, 'id': row['id'] + '#face' + str(face), 'type': 'CubemapFace',
                             'name': row.get('name', '') + ' [face ' + str(face) + ']',
                             'parent_id': row['id'], 'face_index': face}
                    db.execute('insert or replace into objects values(?,?,?,?,?)', (child['id'], 'CubemapFace', sha, child['name'], js(child)))
                    count['CubemapFace'] += 1
        if n % 50000 == 0:
            db.commit()
            print(js({'stage': 'inventory', 'records': n, 'images': count}), flush=True)
    db.execute('insert or replace into metadata values(?,?)', ('inventory_complete_v2', js({'snapshot': str(snapshot), 'counts': count})))
    db.execute("delete from metadata where key='decode_complete'")
    db.commit()
    print(js({'stage': 'inventory_complete', 'counts': count}), flush=True)


def tree(row):
    with gzip.open(Path(row['output_path']) / 'tree.json.gz', 'rt', encoding='utf-8') as stream:
        return json.load(stream)


def binary_value(value, folder):
    if isinstance(value, dict) and '$binary' in value:
        return (Path(folder) / value['$binary']).read_bytes()
    if isinstance(value, list):
        return bytes(value)
    return value or b''


class Decoder:
    def __init__(self, db, out):
        self.out = out
        (out / 'pixels').mkdir(exist_ok=True)
        self.resources = dict(db.execute('select key,path from resources'))
        # A deduplicated resource may have been emitted under another source's
        # first path. Restore every provenance alias, including retired folders.
        for _, raw in db.execute('select sha,provenance from sources'):
            sources = json.loads(raw)
            path = next((self.resources[s['path'].lower()] for s in sources if s['path'].lower() in self.resources), None)
            if path:
                for s in sources:
                    self.resources[s['path'].lower()] = path
        self.objects = {r[0]: json.loads(r[1]) for r in db.execute('select id,record from objects')}
        self.refs = {(r['source_sha256'], r.get('serialized_file'), r.get('path_id')): r for r in self.objects.values() if 'path_id' in r and 'face_index' not in r}
        self.done = {r[0]: (r[1], r[2], r[3]) for r in db.execute("select id,pixel,width,height from decoded where error is null")}
        self.atlases = {}
        for r in self.objects.values():
            if r.get('type') == 'SpriteAtlas':
                t = tree(r)
                self.atlases[r['id']] = {js(key): value for key, value in t['m_RenderDataMap']}
        self.encoded = {}
        self.lock = threading.Lock()

    def save(self, im):
        im = im.convert('RGBA')
        digest = hashlib.sha256(struct.pack('>II', *im.size) + im.tobytes()).hexdigest()
        target = self.out / 'pixels' / (digest + '.png')
        if not target.exists():
            temporary = target.with_suffix('.' + str(threading.get_ident()) + '.tmp')
            im.save(temporary, format='PNG', compress_level=1)
            try:
                temporary.replace(target)
            except PermissionError:
                # Another worker/OCR reader may have opened the identical
                # content-addressed output between exists() and replace().
                if not target.exists():
                    raise
                temporary.unlink(missing_ok=True)
        return digest, im.width, im.height

    def texture(self, r):
        from UnityPy.export.Texture2DConverter import parse_image_data
        t = tree(r)
        if t['m_Width'] == 0 or t['m_Height'] == 0:
            return (None, t['m_Width'], t['m_Height']), {'disposition': 'excluded_empty_texture', 'reason': 'Serialized engine placeholder has zero pixel dimensions.'}
        raw = binary_value(t.get('image data'), r['output_path'])
        stream = t.get('m_StreamData') or {}
        if not raw and stream.get('size'):
            name = stream['path'].replace('\\', '/').rsplit('/', 1)[-1]
            source = self.resources.get(r['source_sha256'] + ':' + name)
            if source is None:
                source = self.resources.get(str(PureWindowsPath(r['source_path']).parent / name).lower())
            if source is None:
                raise FileNotFoundError('Preserved stream not found: ' + stream['path'])
            with open(source, 'rb') as f:
                f.seek(stream['offset'])
                raw = f.read(stream['size'])
            if len(raw) != stream['size']:
                raise ValueError('Truncated preserved texture stream')
        if 'face_index' in r:
            face_bytes = t['m_CompleteImageSize']
            if t['m_ImageCount'] != 6 or face_bytes * 6 != len(raw):
                raise ValueError('Unexpected Cubemap face layout')
            start = r['face_index'] * face_bytes
            raw = raw[start:start + face_bytes]
        version = tuple(int(v) for v in re.findall(r'\d+', r.get('unity_version', '2022.3.62.2'))[:4])
        fmt = t['m_TextureFormat']
        settings = [t['m_Width'], t['m_Height'], fmt, version if fmt in (28, 29, 64, 65) else None]
        key = hashlib.sha256(js(settings).encode() + raw).hexdigest()
        with self.lock:
            cached = self.encoded.get(key)
        if cached is None:
            im = parse_image_data(raw, t['m_Width'], t['m_Height'], fmt, version, 5, t.get('m_PlatformBlob'))
            cached = self.save(im)
            with self.lock:
                self.encoded[key] = cached
        return cached, {'encoding_sha256': key, 'format': fmt, 'source_dimensions': settings[:2], 'face_index': r.get('face_index'), 'font_atlas': bool(re.search(r'\bSDF\b.*\bAtlas\b', r.get('name', ''), re.I))}

    def reference(self, r, pointer):
        if pointer.get('m_FileID') != 0:
            raise ValueError('External serialized-file pointer requires source resolver: ' + js(pointer))
        return self.refs[(r['source_sha256'], r['serialized_file'], pointer['m_PathID'])]

    @functools.lru_cache(maxsize=12)
    def bitmap(self, pixel):
        from PIL import Image
        with Image.open(self.out / 'pixels' / (pixel + '.png')) as im:
            return im.convert('RGBA')

    def sprite(self, r):
        from PIL import Image
        t = tree(r)
        rd = t['m_RD']
        atlas_pointer = t.get('m_SpriteAtlas') or {}
        if atlas_pointer.get('m_PathID'):
            atlas = self.reference(r, atlas_pointer)
            rd = self.atlases[atlas['id']][js(t['m_RenderDataKey'])]
        tex = self.reference(r, rd['texture'])
        pix, width, height = self.done[tex['id']]
        im = self.bitmap(pix)
        alpha = rd.get('alphaTexture') or {}
        if alpha.get('m_PathID'):
            ap = self.done[self.reference(r, alpha)['id']][0]
            im = im.copy()
            im.putalpha(self.bitmap(ap).getchannel('R'))
        rect = rd['textureRect']
        # Unity's coordinates are bottom-up. Follow SpriteHelper's crop/rotate
        # order; deliberately retain the bounding box for conservative OCR.
        im = im.transpose(Image.Transpose.FLIP_TOP_BOTTOM).crop((rect['x'], rect['y'], rect['x'] + rect['width'], rect['y'] + rect['height']))
        settings = rd['settingsRaw']
        if settings & 1:
            rotation = (settings >> 2) & 15
            if rotation in (1, 2, 3, 4):
                op = {1: Image.Transpose.FLIP_LEFT_RIGHT, 2: Image.Transpose.FLIP_TOP_BOTTOM, 3: Image.Transpose.ROTATE_180, 4: Image.Transpose.ROTATE_270}[rotation]
                im = im.transpose(op)
        im = im.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        return self.save(im), {'texture_id': tex['id'], 'texture_pixel': pix, 'rect': t['m_Rect'], 'texture_rect': rect, 'texture_rect_offset': rd.get('textureRectOffset'), 'pivot': t.get('m_Pivot'), 'border': t.get('m_Border'), 'pixels_per_unit': t['m_PixelsToUnits'], 'settings_raw': settings, 'crop_method': 'atlas_bbox_for_discovery', 'polygon_mask_applied': False}

    def decode(self, r):
        try:
            kind = r.get('type')
            if kind in ('Texture2D', 'CubemapFace'):
                result, details = self.texture(r)
            elif kind == 'Sprite':
                result, details = self.sprite(r)
            else:
                from PIL import Image
                suffix = PureWindowsPath(r['source_path']).suffix
                path = Path(r['output_path']) / ('source' + suffix)
                with Image.open(path) as im:
                    result = self.save(im)
                details = {'source_file': str(path)}
            return (r['id'], *result, js(details), None)
        except Exception as exc:
            return (r['id'], None, None, None, '{}', type(exc).__name__ + ': ' + str(exc))


def decode(out, workers):
    db = database(out)
    dec = Decoder(db, out)
    for stage, types in [('textures', ('Texture2D', 'CubemapFace', 'ImageFile')), ('sprites', ('Sprite',))]:
        pending = [dec.objects[r[0]] for r in db.execute('select o.id from objects o left join decoded d on d.id=o.id where o.kind in (' + ','.join('?' for _ in types) + ') and (d.id is null or d.error is not null)', types)]
        started = time.monotonic()
        failures = 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            for n, result in enumerate(pool.map(dec.decode, pending, buffersize=workers * 3), 1):
                db.execute('insert or replace into decoded values(?,?,?,?,?,?)', result)
                if result[-1] is None:
                    dec.done[result[0]] = result[1:4]
                else:
                    failures += 1
                    if failures <= 8:
                        print(js({'error': result[-1], 'id': result[0]}), flush=True)
                if n % 200 == 0:
                    db.commit()
                    print(js({'stage': stage, 'completed': n, 'total': len(pending), 'errors': failures, 'seconds': round(time.monotonic() - started)}), flush=True)
        db.commit()
        print(js({'stage': stage + '_complete', 'completed': len(pending), 'errors': failures}), flush=True)
    db.execute('insert or replace into metadata values(?,?)', ('decode_complete', js({'errors': db.execute('select count(*) from decoded where error is not null').fetchone()[0]})))
    db.commit()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['inventory', 'decode', 'status'])
    parser.add_argument('--snapshot', type=Path, default=ROOT / 'extractor/output')
    parser.add_argument('--out', type=Path, default=ROOT / 'work/images/20261028')
    parser.add_argument('--workers', type=int, default=6)
    args = parser.parse_args()
    if args.command == 'inventory':
        inventory(args.snapshot, args.out)
    elif args.command == 'decode':
        decode(args.out, args.workers)
    else:
        db = database(args.out)
        screen = sqlite3.connect(args.out / 'screen.sqlite') if (args.out / 'screen.sqlite').exists() else None
        print(js({'objects': dict(db.execute('select kind,count(*) from objects group by kind')), 'decoded': db.execute('select count(*),count(distinct pixel),sum(error is not null) from decoded').fetchone(), 'screened': screen.execute('select count(*) from ocr').fetchone()[0] if screen else 0}))


if __name__ == '__main__':
    main()
