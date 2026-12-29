"""Optional, revocable Common sprite pins. Never infer permissions from a new atlas."""
from collections import defaultdict
import re

ATLAS = re.compile(r'sactx-.+-Common-[a-fA-F0-9]{8}')
SCHEMA = 'common-fixed-v1'
VARIABLE = frozenset({
    'HomeRanch', 'Home_BtnSeasonPassOff', 'Home_BeginnerPanelMission', 'Beginner_Title2',
    'Quest_BtnTopDungeontOff', 'Quest_BtnTopMainOff', 'Quest_BtnTopSecretOff',
    'Quest_BtnTopSubstoryOff', 'Quest_BtnTopTrainingOff',
})
HOLD = frozenset({'QuestCategory_Growth'})


def pin(entries, ident):
    ref, = [e for e in entries if e['id'] == ident]
    shape = ref['source_textures'][0]['region'][2:]
    for e in entries:
        if (e['kind'] != 'sprite' or e['name'] in VARIABLE | HOLD or
                any(e[k] != ref[k] for k in ('name', 'width', 'height', 'context_suffixes', 'sha256')) or
                not e['source_textures'] or any(not ATLAS.fullmatch(s['name']) or s['region'][2:] != shape
                                               for s in e['source_textures'])):
            raise ValueError('Conflicting Common pin: ' + e['name'])
    return dict(id=ident, review=ref['review_id'], png=ref['sha256'], width=ref['width'],
                height=ref['height'], context=ref['context_suffixes'], shape=shape)


def checked(doc):
    if 'common_policy' not in doc:
        return {}
    policy = doc['common_policy']
    if (doc['schema'] != 'monmusu-images-v2' or policy.get('schema') != SCHEMA or
            not isinstance(policy.get('fixed'), dict)):
        raise ValueError('Invalid Common policy')
    buckets = defaultdict(list)
    for e in doc['entries']:
        if e['kind'] == 'sprite':
            buckets[e['name']].append(e)
    for name, spec in policy['fixed'].items():
        if spec != pin(buckets[name], spec['id']):
            raise ValueError('Stale Common pin: ' + name)
    return policy['fixed']


def historical(entries, target):
    """Existing exact pixels in a differently packed Common. Do not create new evidence."""
    if not target or target.get('error') or not ATLAS.fullmatch(target['texture']):
        return None
    bucket = [e for e in entries if e['kind'] == 'sprite' and
              all(e[k] == target[k] for k in ('name', 'width', 'height'))]
    if any(s['name'] == target['texture'] for e in bucket for s in e['source_textures']):
        return None
    shape = [target[k] for k in ('w','h','offsetX','offsetY','rotation')]
    hits = [e for e in bucket if any(ATLAS.fullmatch(s['name']) and s['region'][2:] == shape
                                    and target['rgba_sha256'] in s['rgba_sha256']
                                    for s in e['source_textures'])]
    if len({(e['sha256'], tuple(e['context_suffixes'])) for e in hits}) == 1:
        return hits[0]
    return None


def watch(row, spec):
    """Triage only. A low score must never add approved evidence to the ledger."""
    old, new = row['old'], row['new']
    if not old or not new or old.get('error') or new.get('error'):
        return '원본 누락 또는 추출 실패'
    if (not ATLAS.fullmatch(new['texture']) or
            not old.get('asset_path') or not old.get('path_id') or
            any(old[k] != new[k] for k in ('asset_path', 'path_id', 'logical_bundle'))):
        return '원본 경로 또는 객체 변경'
    if any(new[k] != spec[k] for k in ('width', 'height')) or [
            new[k] for k in ('w', 'h', 'offsetX', 'offsetY', 'rotation')] != spec['shape']:
        return '캔버스 또는 영역 변경'
    diff = row.get('old_diff')
    if not diff or diff['margin_changed'] or diff['mean'] > 3 or diff['peak'] >= 192 or diff.get('local_change'):
        return '윤곽·국소 색상 또는 도안 변경 의심'
    return None


def retire(doc, names):
    """Explicit local withdrawal. Never edit entries, source evidence or the approval ledger."""
    fixed = checked(doc)
    missing = set(names).difference(fixed)
    if missing:
        raise ValueError(f'Not pinned: {sorted(missing)}')
    for name in set(names):
        del fixed[name]


if __name__ == '__main__':
    import argparse
    from pathlib import Path
    from novel_storage import atomic_write, encode, read_json
    from image_release import verify

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--retire', nargs='+', required=True, metavar='SPRITE')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    path = root / 'translations/ko/images.json'
    catalog = read_json(path)
    retire(catalog, args.retire)
    verify(root, catalog)
    atomic_write(path, encode(catalog))
    print('Local only. Rebuild and check tools/build_manifests.py before publication.')
