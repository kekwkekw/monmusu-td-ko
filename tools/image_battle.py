"""Match battle IDs, reviewed regions and pixels using offline observations."""
from image_atlas_compare import matches

POINTERS = {'Btl_RangeTarget', 'Btl_EnemyRangeTarget'}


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
