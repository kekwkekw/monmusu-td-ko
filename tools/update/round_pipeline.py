"""Check an explicit review handoff and assemble already approved data only."""
import argparse
from collections import Counter
import json
from pathlib import Path, PurePosixPath
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'tools'))
from novel_storage import digest, encode, read_json, require, atomic_write, pairs
from novel_workflow import policy

LANES = ('novel', 'master', 'ui', 'images')
MANIFEST = 'translations/ko/manifest.json'
DECISIONS = 'translation/images/exclusions.json'
LOCAL = 'translation/state/image-exclusions.json'
REQUIRED = {'report.json', 'impact/coverage.json', 'impact/delta.json', 'impact/impact.json', 'battle/report.json',
            'inputs/issues.json', 'inputs/scenes.json', 'inputs/removed.json', 'inputs/atlases.json',
            'inputs/image-observations.json'} | {
                'inputs/'+lane+suffix for lane in LANES for suffix in ('.json','-todo.json')}


def within(folder, key):
    rel = PurePosixPath(key)
    require(rel.parts and key == rel.as_posix() and not rel.is_absolute()
            and '..' not in rel.parts and '\\' not in key and ':' not in key
            and not any(x.rstrip(' .') != x for x in rel.parts), 'Invalid handoff path')
    path = folder
    for part in rel.parts:
        path /= part
        require(not path.is_symlink() and not path.is_junction(), 'Linked handoff input')
    require(path.is_file() and path.resolve().is_relative_to(folder), 'Missing handoff input: '+key)
    return path


def check(out, root=ROOT):
    policy(root)
    out = out.resolve()
    hand = read_json(within(out, 'handoff.json'))
    require(hand['schema'] == 'monmusu-handoff-v1' and hand['tool'] == 'local-round/1'
            and hand['round_id'] and hand['status'] == 'complete'
            and hand['missing'] == hand['failed'] == 0, 'Incomplete handoff')
    bases = hand['baseline']
    required = {MANIFEST, DECISIONS, 'HOLD_POLICY.md'}
    require(required <= bases.keys() <= required | {LOCAL}, 'Missing baseline')
    for name in required | ({LOCAL} if (root/LOCAL).exists() else set()):
        require(digest((root/name).read_bytes()) == bases.get(name), 'Stale baseline: '+name)
    seen, docs = set(), {}
    for entry in hand['files']:
        key = entry['path']
        require(key.casefold() not in seen and (key in REQUIRED or key == 'battle/regions.json'
                or key.startswith(('common/', 'inputs/fingerprints/'))), 'Unexpected or duplicate input: '+key)
        seen.add(key.casefold())
        raw = within(out, key).read_bytes()
        require(len(raw) == entry['bytes'] and digest(raw) == entry['sha256'], 'Changed input: '+key)
        if key.endswith('.json'):
            value = json.loads(raw, object_pairs_hook=pairs)
            require(len(value) == entry['count'], 'Unexpected record count: '+key)
            docs[key] = value
    require(REQUIRED <= docs.keys(), 'Missing required files')
    report = docs['report.json']
    coverage = docs['impact/coverage.json']
    require(report['manifest_sha256'] == bases[MANIFEST] and report['status'] == hand['review']
            and report['status'] in ('INPUTS_PREPARED', 'INSPECTION_REQUIRED')
            and report['counts'] == coverage['counts'] and not any(coverage['receipt_issues'].values())
            and not docs['inputs/issues.json'] and report['inputs']['issues'] == 0, 'Unresolved acquisition errors')
    for name in ('previous', 'current'):
        meta = docs['impact/delta.json'][name]
        require(meta['receipt_missing'] == 0 and meta['valid_receipts'] == meta['count']
                and meta['version'] == hand[name], 'Missing acquisition receipts')
        require(re.fullmatch('[0-9a-f]{10}', hand[name])
                and hand[name] == report[name] == coverage[name], 'Inconsistent asset versions')
    require(docs['battle/report.json']['summary'] == report['battle']
            and report['battle']['version'] == hand['current'], 'Battle evidence mismatch')
    if 'unchanged' not in report['common']:
        require('common/decisions.json' in docs and 'common/retire-fixed.json' in docs
                and 'common/unbound.json' in docs, 'Missing Common evidence')
    for lane in LANES:
        rows = docs[f'inputs/{lane}.json']
        require(Counter(r['decision'] for r in rows) == report['inputs'][lane], 'Lane summary mismatch')
        todo = [r for r in rows if r['decision'] in ('translate','moved','review_binding','inspect')]
        if lane == 'images':
            todo = list({r['pixel']: r for r in todo}.values())
        require(todo == docs[f'inputs/{lane}-todo.json'], 'Review queue mismatch: '+lane)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='action', required=True)
    verify = modes.add_parser('check')
    finish = modes.add_parser('assemble')
    finish.add_argument('--destination', required=True, type=Path, help='New directory under dist/')
    for sub in (verify, finish):
        sub.add_argument('--out', required=True, type=Path, help='Explicit handoff directory')
    args = parser.parse_args()
    try:
        report = check(args.out)
        result = dict(asset_version=report['current'], status=report['status'], publication='NOT_RUN')
        if args.action == 'assemble':
            from mod_package import export
            dest = args.destination.resolve()
            if dest.exists() and any(dest.iterdir()):
                raise ValueError('Use an empty candidate folder')
            result.update(export(ROOT, dest, published=True))
            result.pop('source_books', None)
            result.update(packaged_asset_version=read_json(dest/'images.json')['asset_version'],
                          review_inputs_included=False)
            atomic_write(args.out/'assembly.json', encode(result))
        print(json.dumps(result, ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
