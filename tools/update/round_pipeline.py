"""Prepare a local update round, or assemble only manifest-approved payloads."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

import impact
from configuration import DEFAULT_CONFIG, load_config
from core import dump
from image_battle import run as battle
from round_inputs import build, read

ROOT = impact.ROOT
BASE = ROOT/'translations/ko'


def command(*args):
    subprocess.run([sys.executable, '-B', '-X', 'utf8', *map(str, args)], cwd=ROOT, check=True)


def input_index(folder):
    for path in (folder/'impact/containers.jsonl', folder/'containers.jsonl'):
        if path.is_file():
            return path
    raise ValueError(f'Missing previous index in {folder}')


def common_changes(folder):
    old = {r['name']: r for r in read(folder/'old.json')['entries']}
    bound = {r['name'] for r in read(folder/'decisions.json')['entries']}
    changes = []
    for entry in read(folder/'new.json')['entries']:
        name = entry['name']
        prior = old.pop(name, {})
        if name not in bound and prior.get('canvas_sha256') != entry['canvas_sha256']:
            changes.append(dict(name=name, decision='changed_canvas' if prior else 'added',
                                old=prior.get('file'), new=entry['file']))
    changes.extend(dict(name=k, decision='removed', old=v['file'], new=None)
                   for k, v in old.items() if k not in bound)
    dump(folder/'unbound.json', changes)
    return len(changes)


def plans(previous, current, index, changes, out):
    targets, common, others = [], [], []
    for row in impact.lines(index):
        key = row['name'][32:]
        if impact.atlas_label(row) == 'common':
            common.append(row)
        if changes.get(key, {}).get('status') not in ('added', 'changed'):
            continue
        if row['types'].get('SpriteAtlas'):
            others.append(dict(name=row['name'], atlas=impact.atlas_label(row), paths=row['paths']))
        prior = changes[key]['previous']
        old = (previous/'bundles'/(prior['hash']+key), changes[key]['old_sha256']) if prior else None
        targets.append((row, current/'bundles'/row['name'], old))
    dump(out/'inputs/atlases.json', others)
    dump(out/'inputs/removed.json', {k: r for k, r in changes.items() if r['status'] == 'removed'})
    if len(common) != 1:
        raise ValueError('Expected one Common atlas')
    row, = common
    key = row['name'][32:]
    prior = changes.get(key, {}).get('previous')
    old = prior['hash'] + key if prior else row['name']
    return targets, previous/'bundles'/old, current/'bundles'/row['name']


def acquisition(args, old, out):
    current = args.current.resolve() if args.current else out/'remote'
    pending = current/'pending.json'
    final = current/'acquisition-final.jsonl'
    if not args.current and (pending.exists() or not final.is_file()):
        # A pending crawl owns a specific snapshot. Let the crawler resume it.
        refresh = [] if pending.exists() else ['--refresh-manifest']
        command('extractor/crawl.py', '--config', args.config, '--remote', current, *refresh,
                '--reuse-inventory', old/'acquisition-final.jsonl')
    if pending.exists() or not final.is_file() or not (current/'ablist.json').is_file():
        raise ValueError(f'Acquisition incomplete: {current}')
    return current


def isolate_interrupted(out, protected):
    if (out/'report.json').exists():
        raise ValueError('Use a new local round folder')
    prior = [out / name for name in ('impact', 'inputs', 'common', 'battle', 'REPORT_KO.md')
             if (out / name).exists()]
    if not prior:
        return
    for item in prior:
        if item.is_symlink() or item.is_junction() or any(
                p and p.resolve().is_relative_to(item) for p in protected):
            raise ValueError(f'Choose a separate output folder to protect round inputs: {item}')
    saved = out / ('.interrupted-' + uuid4().hex)
    saved.mkdir()
    print(f'Preserving interrupted analysis in {saved}', file=sys.stderr)
    for item in prior:
        item.rename(saved / item.name)


def prepare(args):
    previous = args.previous.resolve()
    old_index = input_index(previous)
    out = args.out.resolve()
    if out == previous or (out/'report.json').exists():
        raise ValueError('Use a new local round folder')
    receipt = previous/'report.json'
    old = (Path(read(receipt)['remote']) if receipt.is_file() and old_index.parent.name == 'impact'
           else previous/'remote')
    game = Path(load_config(args.config)['game_root'])/'monster_musume_tdx_Data'
    current = acquisition(args, old, out)
    isolate_interrupted(out, [previous, old, old_index, current, args.reviews, args.config, game, BASE])
    analysis = out/'impact'
    impact.main(['--previous', str(old), '--current', str(current), '--previous-index', str(old_index),
                 '--emit-index', '--out', str(analysis)])
    coverage = read(analysis/'coverage.json')
    delta = read(analysis/'delta.json')
    index = analysis/'containers.jsonl'
    targets, before, after = plans(old, current, index, delta['changes'], out)
    text = build(BASE, out/'inputs', game, targets)
    comparison = None
    if before.name != after.name:
        options = ['--reviews', args.reviews] if args.reviews else []
        command('tools/image_atlas_compare.py', '--old', before, '--new', after, '--builtin',
                game/'sharedassets0.assets', '--catalog', BASE/'images.json', '--out', out/'common', *options)
        comparison = out/'common/decisions.json'
        retired = [r['name'] for r in read(comparison)['entries'] if r.get('retire_fixed')]
        dump(out/'common/retire-fixed.json', retired)
        text['common_retire_fixed'] = len(retired)
        text['common_unbound_changes'] = common_changes(out/'common')
    result = battle(BASE, current, index, game/'sharedassets1.assets', out/'battle',
                    previous=old, atlas=comparison)
    common = read(comparison)['summary']['decisions'] if comparison else {'unchanged': 1}
    inspection = text['issues'] or result['review'] or common.get('review')
    report = dict(previous=coverage['previous'], current=coverage['current'], remote=str(current),
                  manifest_sha256=impact.digest(BASE/'manifest.json'), counts=coverage['counts'],
                  index=coverage['generated_index'], indirect=coverage['indirect_only'],
                  inputs=text, common=common, battle=result, preview='battle/catalog' if not result['review'] else None,
                  status='INSPECTION_REQUIRED' if inspection else 'INPUTS_PREPARED',
                  semantic_review='NOT_RUN', publication='NOT_RUN')
    lines = ['# 업데이트 작업표', '', f"자산 {report['previous']} → {report['current']}", '',
             f"추가 {coverage['counts']['added']}개, 변경 {coverage['counts']['changed']}개, "
             f"삭제 {coverage['counts']['removed']}개, 간접 영향 {coverage['indirect_only']}개",
             '', '| 분야 | 분류 | 작업 입력 |', '|---|---|---|']
    for name, title in [('novel', '시나리오'), ('master', 'Master'), ('ui', 'UI'), ('images', '이미지')]:
        counts = ', '.join(f'{key} {n}' for key, n in text[name].items()) or '없음'
        if name in text['approved_matches']:
            counts = f"승인본 일치 {text['approved_matches'][name]}, " + counts
        todo = len(read(out/'inputs'/(name+'-todo.json')))
        lines.append(f'| [{title}](inputs/{name}.json) | {counts} | [작업 목록 {todo}건](inputs/{name}-todo.json) |')
    lines += ['', f"[전투 판정](battle/report.json) 일치 {result['exact']}건, 재검토 {result['review']}건",
              f"[추출 문제](inputs/issues.json) {text['issues']}건 · [아틀라스](inputs/atlases.json) · "
              "[삭제](inputs/removed.json) · [영향 범위](impact/impact.json)",
              '', '이동 행의 기존 번역은 검토용이다. 이미지 inspect는 문자 유무 확인 전의 원본 후보다. '
              '이번 회차의 변경 번들과 설치된 메타데이터를 조사했다. 승인·게시를 실행하지 않았다.']
    if text['observation_locations']:
        lines += ['', f"[기존 그림과 원본 유지 의견](inputs/image-observations.json) {text['observation_locations']}곳. "
                  "작업 분류용 기록이며 승인 및 사용자 제외 목록에 추가하지 않았다."]
    if comparison:
        lines += ['', f"[Common 비교](common/index.html) · 고정 연결 {common.get('fixed', 0)}건 · 기존 승인 연결 {common.get('registered', 0)}건 · "
                  f"과거 원본 일치 {common.get('history', 0)}건 · [고정 해제 검토](common/retire-fixed.json) {text['common_retire_fixed']}건 · "
                  f"재검토 {common.get('review', 0)}건 · [기존 규칙 밖 캔버스 차이](common/unbound.json) "
                  f"{text['common_unbound_changes']}건. 압축 차이가 포함될 수 있다."]
    (out/'REPORT_KO.md').write_text('\n'.join(lines)+'\n', encoding='utf8')
    # Atomic completion marker comes last, including for inspection-required rounds.
    dump(out/'report.json', report)
    print(json.dumps(report, ensure_ascii=False))
    return 2 if report['status'] == 'INSPECTION_REQUIRED' else 0


def assemble(args):
    from mod_package import export
    out = args.out.resolve()
    report = read(out/'report.json')
    dest = args.destination.resolve()
    if dest.exists() and any(dest.iterdir()):
        raise ValueError('Use an empty candidate folder')
    # Approval may have changed since prepare. No local preview enters a release.
    result = export(ROOT, dest, published=True)
    result.pop('source_books', None)
    result.update(round_asset_version=report['current'], packaged_asset_version=read(dest/'images.json')['asset_version'],
                  approved_data_changed=result['manifest_sha256'] != report['manifest_sha256'],
                  review_inputs_included=False)
    dump(out/'assembly.json', result)
    print(json.dumps(result, ensure_ascii=False))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='action', required=True)
    start = modes.add_parser('prepare')
    start.add_argument('--previous', required=True, type=Path, help='Previous round with remote/ and index')
    start.add_argument('--current', type=Path, help='Use a completed remote folder offline instead of crawling')
    start.add_argument('--config', type=Path, default=DEFAULT_CONFIG)
    start.add_argument('--reviews', type=Path, help='Hash-bound Common decisions')
    finish = modes.add_parser('assemble')
    finish.add_argument('--destination', required=True, type=Path, help='New directory under dist/')
    for sub in (start, finish):
        sub.add_argument('--out', required=True, type=Path, help='Local update round folder')
    args = parser.parse_args()
    try:
        return prepare(args) if args.action == 'prepare' else assemble(args)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    raise SystemExit(main())
