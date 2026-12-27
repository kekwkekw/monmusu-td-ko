"""Local UI selection; Pro receives only the resulting translation targets."""
from collections import Counter, defaultdict
import json
import re

from novel_storage import read_json

# Reviewed against the local code-literal inventory. These are UI wording,
# status/rarity labels or display templates, not a request for Pro to classify.
# Native call sites of code-only literals are not present in the extraction.
CODE_TARGETS = set('''
ステータス
Lv{0}確認
{0:D2}分
{0:D2}秒
{0}分
{0}日まで
{0}時間
{0}秒
※販売期限
あと{0:00}：{1:00}
あと{0}日
あり
いいえ
はい
よろしくお願いします
アンコモン
アンロック
エピック
ガチャを引く
キャッシュを削除しています...
キャッシュクリア
クリスタル
コモン
スキル封印
スタン
スレーブ蘇生
ダウン
ダウンロード中({0}/{1})
ダウンロード待機中
チャームを選択してください。
チーム{0}
トークン付与不可
ノックバック
フレンドポイント
マンスリーパス
モンスター娘選択
レア
ロック
不屈
不明なアイテム.
不死身終了
今後のアップデートをお待ちください。
体力
停止
凍結
分
反射
召喚準備未完了
名称未設定
吸収
吹っ飛ばし
呪い
回復
回復禁止
報酬を選択してください。
対象のモンスター娘がいません
年
必要なデータをダウンロードしています...
怯み
所持ゴールドが不足しています
打ち上げ
持続被害
挑発
挨拶可能なフレンドがいません
挨拶済です
攻撃時回復
時
時間経過
暗闇
月
未発動
未編成
未実装
本アプリは DirectX9 以降でのみ動作します。
本アプリは Windows 7 以降でのみ動作します。
残り{0}回
毒
毒ダメージ
氷
消滅
混乱
火傷
火傷ダメージ
無し
爆弾
爆発
爆破
物理
物防
状態異常
直接回復
直接攻撃
石化
移動不可
移動阻害
編成中
能力値{0}
自動回復
被クリティカル
裂傷
裂傷ダメージ
貫通
誘惑
隠密
飛行
魔法
魔防
麻痺
'''.strip().splitlines())
CODE_TARGETS.update({
    '<indent=-6%><cspace=-3>オ<cspace=-1>プ<cspace=-5>シ<cspace=-6>ョン',
    'ダウンロードしたすべての\nキャッシュデータを削除します。\nよろしいですか ?\n\n※セーブデータには影響ありません。',
})
ENGLISH_TARGETS = {'Auto', 'HEAL', 'Save', 'OK', 'O K', 'Log', 'Skip', 'WEAK!',
                   'OFF', 'Next.', 'Q-Load', 'Back', 'Title', 'Q-Save', 'Config',
                   'COMPLETE', 'Load', 'Enter text...', 'COST', 'GUARD', 'DOWN',
                   'ON', 'Critical!'}
JAPANESE = re.compile(r'[\u3040-\u30ff\u3400-\u9fff]')


def classify(row):
    jp = row['jp']
    plain = re.sub(r'<[^>]*>|\{[^}]*\}', '', jp).strip()
    if row['kind'] == 'code_literal':
        if jp.strip() in CODE_TARGETS:
            return 'translate', 'code_display_wording', '로컬 선정: 메뉴·상태·희귀도·안내 문구/표시 서식. 코드의 실제 표시 호출 위치는 추출 자료에 없음.'
        if re.match(r'(yyyy|M月)', jp):
            return 'keep_source', 'date_formatter', '날짜 포맷 프로그램 값. Text/TMP exact 치환 대상과 분리.'
        if len(jp) > 500 or '\0' in jp or jp in {'゠㄀', '㌀㐀', '㐀䷀', '䷀一', '一ꀀ', '぀゠', '　぀'}:
            return 'keep_source', 'character_table', '문자 범위·문자 처리 테이블로 분류.'
        if re.search(r'null|Null|API|ID|View|Scene|Path|Platform|デバッグ|設定|存在|失敗|座標|開始|終了|未対応|未定義|未ハンドル|呼び出|登録|解析|シリアライズ|が見つか|を期待|引数|クリック|シングルトン|購入処理|購入破棄|購入を残す|決済|トランザクション', jp):
            return 'keep_source', 'internal_diagnostic', '로컬 문구 검토: 개발 로그·오류·내부 상태 문자열. 표시 문구 선정 목록에서 제외.'
        return 'keep_source', 'non_display_code', '로컬 문구 검토: 입력 검사 어휘/내부 문자열. 표시 UI 선정 목록에서 제외. 게임 interop에 cNgWordData·SetNgWord·OnInputPlayerNameWithNgWord가 존재하나 개별 호출 연결은 추출되지 않음.'
    if re.search(r'デバッグ|Debug\.Log|offset sec:|^(?:ab )?ver\s*:', plain):
        return 'keep_source', 'debug_or_version', '개발 표시 또는 버전/에셋 버전 형식.'
    if not plain or (len(plain) >= 4 and (re.fullmatch(r'[あしくaAxX\s]+', plain)
                                         or re.fullmatch(r'(?:あいうえお|\s)+', plain))):
        return 'keep_source', 'layout_sample', '반복 문자·레이아웃 시험값·빈 표시.'
    if not JAPANESE.search(plain) and plain not in ENGLISH_TARGETS:
        return 'keep_source', 'number_symbol_abbreviation', '숫자·기호·고정 약어·고유 표기·시험용 placeholder 원문 유지.'
    if re.fullmatch(r'[ー－―]+', plain):
        return 'keep_source', 'symbol', '구분선 표기.'
    return 'translate', 'serialized_display_text', 'Text/TMP의 text 필드에 직렬화된 표시 문구. 전체 등장 위치를 동봉.'


def selection(root):
    source = root / 'translation/ui/source/ui'
    resources = read_json(source / 'resources.json')['resources']
    locations = defaultdict(list)
    for line in (source / 'bindings.jsonl').read_text(encoding='utf-8').splitlines():
        row = json.loads(line)
        locations[row['resource_id']].append(row)
    rows = []
    for resource in resources:
        decision, category, reason = classify(resource)
        places = locations[resource['id']]
        containers = sorted({path for p in places for path in p.get('containers', [])})
        screens = Counter()
        for path in containers:
            match = re.search(r'assets/resources/(?:ui/)?([^/]+)/', path)
            if match:
                screens[match[1]] += 1
        group = screens.most_common(1)[0][0] if screens else 'code_labels' if resource['kind'] == 'code_literal' else 'ui_common'
        rows.append({'id': resource['id'], 'jp': resource['jp'], 'kind': resource['kind'],
                     'decision': decision, 'category': category, 'reason': reason,
                     'group': group, 'occurrences': len(places), 'context': containers[:8]})
    rows.sort(key=lambda r: (r['group'], r['id']))
    return {'schema': 'monmusu-ui-selection-v1', 'selector': 'Codex local UI selection',
            'source_rows': len(rows), 'target_rows': sum(r['decision'] == 'translate' for r in rows),
            'by_category': dict(Counter(r['category'] for r in rows)), 'rows': rows}, locations
