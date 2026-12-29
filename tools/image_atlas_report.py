"""Render the atlas evidence as an offline Korean review page."""

from html import escape
from pathlib import Path

import image_rebind as ir

STATES = {"exclude": "재사용 제외", "review": "대조 필요", "same_design": "도안 확인", "exact": "원본 일치",
          "registered": "승인본 유지", "fixed": "고정 연결", "history": "과거 원본 일치"}
VERSIONS = {"old": "이전 원격", "new": "최신 원격", "builtin": "내장"}

HEAD = """<!doctype html>
<html lang="ko"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
*{box-sizing:border-box}body{margin:0;color:#262f39;background:#f1f4f6;font:15px/1.6 system-ui,"Malgun Gothic",sans-serif;word-break:keep-all}
header{background:#162738;color:#fff;padding:30px max(4vw,20px)}
header p{color:#d0e1ed;margin:4px 0}h1{font-size:29px;letter-spacing:-1px;margin:0}
a{color:inherit}nav{display:flex;flex-wrap:wrap;gap:8px;align-items:center;padding:12px max(4vw,20px);background:#fff;
position:sticky;top:0;z-index:1;box-shadow:0 3px 14px #18203210}
input,button,select{font:inherit;background:white;padding:6px 13px;border-radius:8px;border:1px solid #c8d4db}
input{min-width:180px;flex:1}button{cursor:pointer}button.active{background:#154c70;color:#fff;border-color:#154c70}
main{max-width:1700px;margin:auto;padding:16px max(2vw,14px)}article{background:#fff;padding:19px;border:1px solid #d7e1e9;border-radius:13px;margin:0 0 18px}
h2{font-size:18px;margin:0;overflow-wrap:anywhere}small,summary{color:#637789;font-size:14px}
b{font-size:13px;color:#246754;background:#e3f6ed;padding:4px 9px;border-radius:7px;margin-right:10px}
.exclude b,.review b{color:#a9391d;background:#ffe7df}
p{margin:10px 0}.pics{display:grid;gap:10px;grid-template-columns:repeat(auto-fit,minmax(min(235px,100%),1fr))}
figure{margin:0;min-width:0}figure a{display:grid;place-items:center;min-height:145px;border-radius:9px;
padding:8px;background-color:var(--bg,#596574);background-image:var(--grid,conic-gradient(#0001 0 25%,transparent 25% 50%,#0001 50% 75%,transparent 75%));background-size:24px 24px}
figcaption{font-size:14px;font-weight:600;margin-bottom:4px}img{max-width:100%;max-height:305px;object-fit:contain}
details{margin-top:12px}summary{cursor:pointer}code{overflow-wrap:anywhere;color:#405469;font-size:13px}
@media(max-width:720px){nav{position:static}.pics{grid-template-columns:repeat(2,minmax(0,1fr))}article{padding:12px}h1{font-size:24px}}
</style>"""

SCRIPT = """<script>
const query=document.querySelector('input'), cards=[...document.querySelectorAll('article')];
const buttons=[...document.querySelectorAll('button')];
function filter(){
  const state=document.querySelector('button.active').value, word=query.value.trim().toLowerCase();
  let shown=0;
  for (const card of cards) {
    card.hidden=!!((state&&card.className!==state)||!card.textContent.toLowerCase().includes(word));
    if (!card.hidden) shown++;
  }
  document.querySelector('output').textContent=shown+'종';
}
buttons.forEach(button=>button.onclick=()=>{ buttons.forEach(b=>b.classList.toggle('active',b===button));filter() });
query.oninput=filter;
document.querySelector('select').onchange=e=>{
  const bg=e.target.value;
  document.body.style.setProperty('--bg',bg||'#596574');
  document.body.style.setProperty('--grid',bg?'none':'initial');
};
filter();
</script></html>"""


def panel(title, path):
    label = escape(title)
    if not path:
        return f"<figure><figcaption>{label}</figcaption>자료 없음</figure>"
    src = escape(path, quote=True)
    return (
        f'<figure><figcaption>{label}</figcaption><a href="{src}" target="_blank" rel="noopener">'
        f'<img loading="lazy" alt="{label}" src="{src}"></a></figure>'
    )


def card(index, r):
    status = r["decision"]
    origin = r["origin"]
    title = r[(origin or "old") + "_ko"] or r["builtin_ko"] or r["name"]
    main = [
        f'<article class="{status}" id="row-{index}"><h2><b>{STATES[status]}</b>'
        f"{index:03d} · {escape(title)}</h2><small>{escape(r['name'])}</small>"
        f'<p>{escape(r["reason"])}</p><div class="pics">'
    ]
    info = []
    for k, label in VERSIONS.items():
        v = r[k]
        desc = label
        if v:
            desc += f" · {v['width']}×{v['height']}"
        if origin == k:
            desc += "  ✓"
        main.append(panel(desc, v.get("file") if v else None))
        if v and "error" not in v:
            region = f"({v['x']}, {v['y']}) · {v['w']}×{v['h']} · 여백 {v['margins']}"
            info.append(
                f"<p>{label} · {escape(v['texture'])} · {region}<br><code>{v['canvas_sha256']}</code></p>"
            )
    shown = set()
    for k in ("new", "old", "builtin", "history"):
        digest = r.get(k + "_png")
        if not digest or digest in shown:
            continue
        shown.add(digest)
        good = origin and digest == r[origin + "_png"]
        label = ("재사용 한글" if good else "기존 한글") + " · " + VERSIONS.get(k, "과거 승인")
        main.append(panel(label, "ko/" + digest + ".png"))
    return "".join(
        main
        + [
            "</div><details><summary>원본 영역과 캔버스 해시</summary>",
            "<small>왼쪽 아래가 원점이며 여백은 왼쪽, 아래, 오른쪽, 위 순서입니다.</small>",
            *info,
            "</details></article>",
        ]
    )


def render(out):
    doc = ir.read(out / "decisions.json")
    rows = doc["entries"]
    summary = doc["summary"]
    totals = summary["decisions"]
    title = escape(summary["atlas"]) + " 원본 대조"
    page = [
        HEAD,
        f"<title>{title}</title><header><h1>{title}</h1>",
        f"<p>최신 원본 {summary['inventory']['new']}종 · 기존 한글 연결 대상 {len(rows)}종 · "
        f"승인본 유지 {totals.get('registered', 0)}종 · 재사용 {totals.get('same_design', 0) + totals.get('exact', 0)}종</p>",
        "<p>✓ 표시는 채택한 원본입니다. 그림을 누르면 원래 크기로 열립니다. "
        '<a href="decisions.json">판정 기록 보기</a></p></header>',
        '<nav><button value="" class="active">전체</button>',
    ]
    for k, label in STATES.items():
        if totals.get(k):
            page.append(f'<button value="{k}">{label} {totals[k]}</button>')
    page.append(
        '<input type="search" aria-label="이름 검색" placeholder="한글 또는 원본 이름 검색">'
        '<select aria-label="배경"><option value="">격자 배경</option><option value="#191d22">어둡게</option>'
        '<option value="#f4f2ea">밝게</option></select><output></output></nav><main>'
    )
    page.extend(card(i, r) for i, r in enumerate(rows, 1))
    page.extend(["</main>", SCRIPT])
    (out / "index.html").write_text("\n".join(page), encoding="utf-8")


if __name__ == "__main__":
    import sys

    render(Path(sys.argv[1]))
