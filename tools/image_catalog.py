"""Validate reviewed image descriptors and exact-size content-addressed PNGs."""
import hashlib
import json
import re
import struct
from pathlib import Path


def evidence(item):
    if item.get('source_rgba') is not None:
        raise ValueError('Legacy sample on v2 entry')
    for s in item['source_textures']:
        area, hashes = s.get('region'), s.get('rgba_sha256')
        if not str(s.get('evidence') or '').strip():
            raise ValueError('Missing provenance')
        if s['evidence'].startswith('battle:'):
            pointer = (s['name'] in ('Btl_RangeTarget', 'Btl_EnemyRangeTarget') and
                       item['name'] == s['name'] and area == [0, 0, 80, 36, 0, 0, 0] and
                       item['width'] == s['width'] == 80 and item['height'] == s['height'] == 36)
            if item['kind'] != 'sprite' or not (pointer or re.fullmatch(
                    r'sactx-.+-(?:Battle|BattleResult)-[0-9a-fA-F]{8}', s['name'])):
                raise ValueError('Invalid battle atlas ' + item['id'])
        if (not isinstance(area, list) or len(area) != 7 or any(type(k) != int or k < 0 for k in area)
                or not isinstance(hashes, list) or not hashes or any(len(h) != 64 or h.strip('0123456789abcdef') for h in hashes)):
            raise ValueError('Missing or invalid region/digest ' + item['id'])
        x, y, w, h, ox, oy, rot = area
        tw, th = s['width'], s['height']
        if (not w or not h or rot > 4 or x+w > tw or y+h > th
                or ox+(h if rot == 4 else w) > item['width'] or oy+(w if rot == 4 else h) > item['height']
                or item['kind'] == 'texture' and (area != [0,0,tw,th,0,0,0] or (tw,th) != (item['width'],item['height']))):
            raise ValueError('Invalid image geometry ' + item['id'])


def validate(folder, local=False):
    folder = Path(folder)
    raw = (folder / 'images.json').read_bytes()
    doc = json.loads(raw)
    v2 = doc.get('schema') == 'monmusu-images-v2'
    release = v2 and bool(re.fullmatch('[0-9a-f]{64}', str(doc.get('release_id'))))
    if (doc.get('schema') != 'monmusu-images-v1' and not ((local or release) and v2 and str(doc.get('asset_version') or '').strip())) or not isinstance(doc.get('entries'), list):
        raise ValueError('Invalid image catalog')
    files = {'images.json': raw}
    ids = set()
    for item in doc['entries']:
        if item['id'] in ids or not item['id'] or item['kind'] not in ('sprite', 'texture'):
            raise ValueError('Duplicate/invalid image identity')
        ids.add(item['id'])
        if not item.get('name') or item.get('width', 0) <= 0 or item.get('height', 0) <= 0:
            raise ValueError('Missing image name or canvas: ' + item['id'])
        preview = (local or release) and item.get('review_status') == 'local_visual_review_passed'
        if release and (not item.get('jp') or not item.get('ko')):
            raise ValueError('Missing image copy: ' + item['id'])
        if not item.get('review_id') or not preview and (item.get('review_status') != 'reviewed' or not item.get('jp') or not item.get('ko')):
            raise ValueError('Unreviewed image: ' + item['id'])
        if not preview and not item.get('context_suffixes') or not item.get('source_textures') or not item.get('source_ids'):
            raise ValueError('Missing source/context binding: ' + item['id'])
        if any(not s.strip() or s.startswith('/') or '\\' in s for s in item['context_suffixes']):
            raise ValueError('Invalid component context: ' + item['id'])
        if any(not s.get('name') or s.get('width', 0) <= 0 or s.get('height', 0) <= 0 for s in item['source_textures']):
            raise ValueError('Invalid source texture identity: ' + item['id'])
        if v2:
            evidence(item)
        digest = item['sha256']
        if len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest) or item['file'] != f'images/{digest}.png':
            raise ValueError('Invalid content-addressed image path')
        payload = files.get(item['file']) or (folder / item['file']).read_bytes()
        if len(payload) != item['bytes'] or hashlib.sha256(payload).hexdigest() != digest:
            raise ValueError('Image checksum mismatch: ' + item['id'])
        if len(payload) < 33 or payload[:8] != b'\x89PNG\r\n\x1a\n' or payload[12:16] != b'IHDR' or struct.unpack('>II', payload[16:24]) != (item['width'], item['height']):
            raise ValueError('Image dimensions/header mismatch: ' + item['id'])
        files[item['file']] = payload
    if release and not local:
        from image_release import verify
        verify(folder.parent.parent, doc)
    from common_policy import checked
    checked(doc)
    return files
