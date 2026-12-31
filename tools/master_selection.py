"""Select Master display fields locally; retain exact table/field/JP identity."""
from collections import Counter, defaultdict
import gzip
import hashlib
import json
from pathlib import Path
import re
import unicodedata

from novel_storage import encode, read_json
from ui_workflow import date_format, structural

IDENTITY_FIELDS = re.compile(r'id$|^id$|^(charaName|nickname|name|title|type|rarity|level|rank|category|tribe)$', re.I)
JP = re.compile(r'[\u3040-\u30ff\u3400-\u9fff]')


def row_id(table, field, jp):
    return 'master.' + hashlib.sha256(encode([table, field, jp])).hexdigest()[:24]


def classify(table, field, jp):
    if structural(table, field):
        return 'source_only', 'identifier_lookup_or_logic'
    if date_format(jp):
        return 'source_only', 'executable_date_format'
    if table == 'property_sheet' and jp not in {'ログインボーナス', '専用武器機能は\r\nメインストーリー6章\r\nクリアで開放されます'}:
        return 'source_only', 'system_property'
    try:
        payload = json.loads(jp)
        if isinstance(payload, (dict, list)):
            return 'source_only', 'structured_payload'
    except (ValueError, TypeError):
        pass
    normalized = unicodedata.normalize('NFKC', jp)
    plain = re.sub(r'<[^>]*>|\{[^}]*\}', '', normalized).strip()
    if not plain or re.fullmatch(r'[\W\d_]+', plain) or re.fullmatch(r'(?:[あaＡxX]+\s*)+', plain):
        return 'source_only', 'number_symbol_or_sample'
    if not JP.search(plain) and (re.fullmatch(r'(?:HP|MP|ATK|DEF|EXP|SP|Lv\.?|LV\.?|EP|wave|MAX|CC|[\W\d])+', plain, re.I)
                                or plain in {'TOWER', 'HP', 'L', 'R'}):
        return 'source_only', 'fixed_abbreviation_or_value'
    if re.match(r'https?://|(?:Assets|Voice)/', jp):
        return 'source_only', 'resource_path'
    return 'translate', 'display_field'


def priority(table, class_name):
    if class_name in {'ntd.database.cUnitCard', 'ntd.database.cEnemyData'}:
        return 0
    if table in {'tribe_list', 'trait_tag', 'trait_group_table', 'job_data', 'job_weapon_data',
                 'unit_rarity', 'gear_rarity', 'charm_rarity', 'attr_list', 'weather_list'}:
        return 1
    if any(word in table for word in ('ability', 'skill', 'weapon', 'equipment', 'charm')):
        return 2
    if table in {'unit_emote_data', 'login_bonus_cell', 'picturebook_data', 'unit_skin_data'}:
        return 5
    if table == 'mission_data':
        return 4
    return 3


def pointer_order(pointer):
    return tuple((0, int(p)) if p.isdigit() else (1, p) for p in pointer.split('/'))


def record_pointer(pointer):
    parts = pointer.strip('/').split('/')
    for i, part in enumerate(parts):
        if part.isdigit():
            return '/' + '/'.join(parts[:i + 1])
    return '/'


def select(root):
    base = root / 'translation/ui/source'
    master = read_json(base / 'master.json')
    tables = {r['table']: r for r in read_json(base / 'master-sources.json')['tables']}
    bindings = defaultdict(list)
    with (base / 'master-bindings.jsonl').open(encoding='utf-8') as stream:
        for line in stream:
            row = json.loads(line)
            bindings[(row['table'], row['field'], row['jp'])].append(row)
    return select_pairs(master, tables, bindings)


def select_pairs(master, tables, bindings):
    """Select a full inventory or the newly added subset using the same rules."""
    selected, excluded = [], []
    for table, fields in master.items():
        for field, values in fields.items():
            for jp in values:
                decision, reason = classify(table, field, jp)
                locations = bindings[(table, field, jp)]
                first = min((r['pointer'] for r in locations), key=pointer_order, default='/')
                row = {'id': row_id(table, field, jp), 'table': table, 'field': field, 'jp': jp,
                       'class': tables[table]['class'], 'source_id': tables[table]['preferred_source_id'],
                       'first_pointer': first, 'record': record_pointer(first), 'occurrences': len(locations),
                       'selection_reason': reason}
                (selected if decision == 'translate' else excluded).append(row)
    selected.sort(key=lambda r: (priority(r['table'], r['class']),
        (0, int(r['table'])) if r['table'].isdigit() else (1, r['table']), pointer_order(r['first_pointer']), r['field'], r['jp']))
    summary = {'schema': 'monmusu-master-selection-v1', 'selector': 'Codex local Master field selection',
               'source_rows': len(selected) + len(excluded), 'target_rows': len(selected),
               'source_only_rows': len(excluded), 'source_only_reasons': dict(Counter(r['selection_reason'] for r in excluded))}
    return summary, selected, excluded, bindings


def context_rows(root, source_rows, bindings):
    """Supplied offline context records supply IDs/names without exposing an entire tree."""
    trees, result = {}, []
    for row in source_rows:
        sid = row['source_id']
        if sid not in trees:
            sha, suffix = sid.split(':', 1)
            if not all(re.fullmatch(r'[A-Za-z0-9_-]+', part) for part in (sha, suffix)):
                raise ValueError('Invalid Master context ID')
            path = root / 'work/master/context' / sha / suffix / 'tree.json.gz'
            if path.exists():
                with gzip.open(path, 'rt', encoding='utf-8') as stream:
                    trees[sid] = json.load(stream)
            else:
                trees[sid] = {}
        contexts = []
        for location in bindings[(row['table'], row['field'], row['jp'])][:3]:
            node, parents = trees[sid], []
            for part in location['pointer'].strip('/').split('/'):
                if isinstance(node, dict):
                    identity = {k: v for k, v in node.items() if IDENTITY_FIELDS.search(k)
                                and isinstance(v, (str, int, float)) and not isinstance(v, bool)}
                    if identity:
                        parents.append(identity)
                    node = node.get(part.replace('~1', '/').replace('~0', '~'), {})
                elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
                    node = node[int(part)]
                else:
                    break
            contexts.append({'pointer': location['pointer'], 'parents': parents})
        result.append({'id': row['id'], 'table': row['table'], 'field': row['field'], 'contexts': contexts})
    return result
