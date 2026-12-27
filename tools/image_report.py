"""Export image screening evidence and a local searchable review gallery."""
import argparse
import html
import json
import os
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

from image_intake import ROOT, js
from image_exclusions import excluded_pixels
from image_screen import HINT

GROUPS = {
    'text_candidate': ('selected/ocr', 'OCR text detected; wording and image presence await visual review.'),
    'visual_candidate': ('selected/visual', 'Asset naming suggests text, including OCR misses.'),
    'no_text_detected': ('review/no-text-detected', 'OCR found no text. Retained for false-negative review; not confirmed text-free.'),
    'excluded_font_atlas': ('excluded/font-atlas', 'Font glyph atlas used by dynamic text, not a localized image label.'),
    'excluded_empty': ('excluded/empty', 'Fully transparent or constant-color image.'),
    'excluded_user': ('excluded/user', 'Original bitmap excluded by user decision. No review or design inference.'),
    'screen_error': ('review/screen-errors', 'OCR failed; retry or visually inspect.'),
    'pending': ('review/pending', 'Not screened yet.'),
}


def report(out, preview=False):
    out = out.resolve()
    db = sqlite3.connect(out / 'catalog.sqlite')
    screen = sqlite3.connect(out / 'screen.sqlite')
    results = {p: json.loads(r) for p, r in screen.execute('select pixel,result from ocr')}
    sources = {sha: sorted({s['label'] for s in json.loads(raw)}) for sha, raw in db.execute('select sha,provenance from sources')}
    by_pixel = defaultdict(list)
    structural, failed, empty, cubes, render_targets = [], [], [], [], []
    for ident, kind, sha, name, raw, pixel, width, height, details, error in db.execute('''select o.id,o.kind,o.sha,o.name,o.record,d.pixel,d.width,d.height,d.details,d.error
            from objects o left join decoded d on d.id=o.id'''):
        record = json.loads(raw)
        item = {'id': ident, 'kind': kind, 'name': name, 'source_sha256': sha, 'source_labels': sources[sha],
                'record_path': record['output_path'] + '/record.json', 'containers': record.get('container_examples', []),
                'container_count': record.get('container_count', 0), 'bitmap_size': [width, height]}
        if kind == 'SpriteAtlas':
            structural.append({**item, 'reason': 'Atlas metadata; backing Texture2D and all Sprite regions are inventoried separately.'})
        elif kind == 'Cubemap':
            cubes.append({**item, 'reason': 'All six baked faces are inventoried as CubemapFace records and screened separately.'})
        elif kind == 'RenderTexture':
            render_targets.append({**item, 'reason': 'Runtime render target descriptor; no baked pixels exist in the serialized record.'})
        elif error:
            failed.append({**item, 'reason': error})
        elif pixel is None:
            empty.append({**item, 'details': json.loads(details or '{}')})
        else:
            by_pixel[pixel].append(item)
    category_counts = Counter()
    linked_objects = Counter()
    galleries = []
    excluded = excluded_pixels()
    for disposition, (relative, reason) in ({} if preview else GROUPS).items():
        folder = out / relative
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'REASONS.json').write_text(json.dumps({'disposition': disposition, 'reason': reason, 'originals': 'Source snapshot and pixels/ remain unchanged; PNGs here are immutable hard-linked copies.'}, ensure_ascii=False, indent=2), encoding='utf-8')
    files = {} if preview else {key: (out / value[0] / 'index.jsonl').open('w', encoding='utf-8') for key, value in GROUPS.items()}
    try:
        for pixel, objects in by_pixel.items():
            result = dict(results.get(pixel, {'disposition': 'pending', 'texts': [], 'scores': [], 'reason': 'Not yet screened.'}))
            # Decoder and OCR can run concurrently. Reconcile names from every
            # final alias, including Sprite names discovered after OCR ran.
            if result['disposition'] in ('no_text_detected', 'visual_candidate'):
                hint = any(HINT.search(o['name'] + ' ' + ' '.join(o['containers'])) for o in objects)
                result['ocr_disposition'] = result['disposition']
                result.update(disposition='visual_candidate' if hint else 'no_text_detected', hint=hint,
                              reason='Final asset aliases suggest text despite no OCR recognition.' if hint else
                              'No OCR result or specific text-label name hint; visual recheck remains pending.')
            if pixel in excluded:
                result.update(screen_disposition=result['disposition'], disposition='excluded_user',
                              visual_review='not_requested', reason=GROUPS['excluded_user'][1])
            disposition = result['disposition']
            relative = GROUPS[disposition][0]
            target = out / relative / (pixel + '.png')
            if not preview and not target.exists():
                original = out / 'pixels' / (pixel + '.png')
                # Reclassification moves only our generated hard link. The
                # immutable pixels/ copy and historical source are retained.
                previous = next((out / rel / target.name for rel, _ in GROUPS.values()
                                 if (out / rel / target.name).exists()), None)
                if previous:
                    if not previous.resolve().is_relative_to(out) or not target.resolve().is_relative_to(out) or not os.path.samefile(previous, original):
                        raise ValueError('Unexpected partition link; refusing to move: ' + str(previous))
                    previous.rename(target)
                else:
                    os.link(original, target)
            item = {'pixel_sha256': pixel, 'image': relative + '/' + pixel + '.png', 'screen': result, 'sources': objects}
            if not preview:
                files[disposition].write(js(item) + '\n')
            category_counts[disposition] += 1
            linked_objects[disposition] += len(objects)
            galleries.append({'p': pixel, 'd': disposition, 'n': sorted({o['name'] for o in objects}), 't': result.get('texts', []),
                              's': sorted({label for o in objects for label in o['source_labels']}), 'count': len(objects)})
    finally:
        for f in files.values():
            f.close()
    for name, rows in [('atlas-metadata', structural), ('decode-errors', failed), ('empty-textures', empty), ('cubemap-metadata', cubes), ('render-targets', render_targets)]:
        if preview:
            continue
        folder = out / 'excluded' / name if name != 'decode-errors' else out / 'review' / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'index.jsonl').write_text(''.join(js(r) + '\n' for r in rows), encoding='utf-8')
    summary = {'schema': 'monmusu-image-screen-summary-v1', 'snapshot': '2026-10-28',
               'object_counts': dict(db.execute('select kind,count(*) from objects group by kind')),
               'source_image_objects': db.execute("select count(*) from objects where kind<>'CubemapFace'").fetchone()[0],
               'derived_cubemap_faces': db.execute("select count(*) from objects where kind='CubemapFace'").fetchone()[0],
               'distinct_decoded_bitmaps': len(by_pixel), 'screened_bitmaps': sum(p in results for p in by_pixel),
               'bitmap_dispositions': category_counts, 'linked_object_dispositions': linked_objects,
               'atlas_metadata_records': len(structural), 'empty_texture_records': len(empty), 'decode_errors': len(failed),
               'cubemap_metadata_records': len(cubes), 'runtime_render_target_records': len(render_targets),
               'all_bitmap_objects_accounted': sum(linked_objects.values()) + len(empty) + len(failed) == db.execute("select count(*) from objects where kind not in ('SpriteAtlas','Cubemap','RenderTexture')").fetchone()[0],
               'visual_review': 'Only individually documented samples are visually reviewed; OCR positives and negatives are machine-screened candidates.'}
    summary['partitioned'] = not preview
    (out / ('preview-summary.json' if preview else 'summary.json')).write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    data = js(galleries).replace('<', '\\u003c')
    page = r'''<!doctype html><meta charset="utf-8"><title>몬타디 이미지 선별</title>
<style>body{font:15px system-ui;background:#16191e;color:#eee;margin:24px}header{position:sticky;top:0;background:#16191ef0;padding:12px;z-index:2}input,select,button{padding:10px;margin:4px;font:inherit}#grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:14px}.card{background:#252b34;border:1px solid #465264;padding:12px;border-radius:8px;overflow:hidden}.card img{width:100%;height:180px;object-fit:contain;background:repeating-conic-gradient(#999 0% 25%,#ccc 0% 50%) 0/16px 16px}.name{overflow-wrap:anywhere;font-weight:bold}.text{color:#ffe6a3;white-space:pre-wrap}small{color:#abb8cb}a{color:#9bc5ff}p{margin:8px 0}</style>
<header><h2>몬타디 이미지 전량 선별</h2><p>OCR 후보 목록입니다. 미검출은 글자 없음 확정이 아닙니다. 원본 PNG를 클릭해 확대할 수 있습니다.</p>
<input id="q" placeholder="에셋 이름 / OCR 문구 검색"><select id="filter"><option value="candidates">문자 후보 전체</option><option value="text_candidate">OCR 검출</option><option value="visual_candidate">이름 기반 재검토</option><option value="no_text_detected">OCR 미검출</option><option value="excluded_user">사용자 지정 제외</option><option value="excluded_font_atlas">폰트 아틀라스</option><option value="excluded_empty">빈 이미지</option><option value="screen_error">검사 오류</option><option value="all">전체</option></select>
<select id="source"><option value="all">전체 출처</option><option value="current_remote">공개 목록</option><option value="game">실제 게임 자료·캐시</option><option value="legacy_bundles">보관 번들</option><option value="archived_player">옛 플레이어</option></select>
<button id="prev">이전</button><button id="next">다음</button><span id="count"></span></header><div id="grid"></div>
<script>const items=DATA;let page=0;const byId=x=>document.getElementById(x);function render(){const q=byId('q').value.toLowerCase(),f=byId('filter').value,s=byId('source').value;const a=items.filter(x=>(f==='all'||(f==='candidates'?['text_candidate','visual_candidate'].includes(x.d):x.d===f))&&(s==='all'||x.s.includes(s))&&(!q||[...x.n,...x.t].join(' ').toLowerCase().includes(q)));page=Math.min(page,Math.max(0,Math.ceil(a.length/60)-1));byId('count').textContent=`${a.length}개 · ${page+1}/${Math.max(1,Math.ceil(a.length/60))} 페이지`;const g=byId('grid');g.replaceChildren();for(const x of a.slice(page*60,page*60+60)){const c=document.createElement('div');c.className='card';const link=document.createElement('a');link.href='pixels/'+x.p+'.png';link.target='_blank';const img=document.createElement('img');img.loading='lazy';img.src=link.href;link.append(img);c.append(link);for(const [cls,text]of [['name',x.n.join(' / ')],['text',x.t.join('\n')],['info',x.d+' · '+x.count+' 원본 연결 · '+x.s.join(', ')],['info',x.p]]){const p=document.createElement('p');p.className=cls;p.textContent=text;c.append(p)}g.append(c)}}for(const id of ['q','filter','source'])byId(id).oninput=()=>{page=0;render()};byId('prev').onclick=()=>{page=Math.max(0,page-1);render()};byId('next').onclick=()=>{page++;render()};render();</script>'''
    page = page.replace('render();</script>', "byId('q').value=new URLSearchParams(location.search).get('q')||'';render();</script>")
    (out / ('preview-gallery.html' if preview else 'gallery.html')).write_text(page.replace('DATA', data), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=ROOT / 'work/images/20261028')
    parser.add_argument('--preview', action='store_true', help='Write only a provisional gallery/summary while screening continues; do not partition files.')
    args = parser.parse_args()
    report(args.out, args.preview)
