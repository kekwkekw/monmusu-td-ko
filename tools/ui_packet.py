"""Portable UI/Master Stage A freeze and Stage B check (standard library only)."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import unicodedata


def require(ok, message):
    if not ok:
        raise ValueError(message)


def encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + '\n').encode('utf-8')


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def pairs(items):
    result = {}
    for key, value in items:
        require(key not in result, 'Duplicate JSON key: ' + key)
        result[key] = value
    return result


def parse(raw):
    return json.loads(raw, object_pairs_hook=pairs)


# Same ordered controls as Novel. Both local UI application and this portable
# checker use this implementation, including quoted '>' inside a tag.
TOKEN = re.compile(r'\r\n|\r|\n|\\[nr]|\$\{[^{}\r\n]+\}|\{[A-Za-z_0-9][^{}\r\n]*\}|%(?:[0-9]+\$)?[sdif]|\$[A-Za-z_][A-Za-z_0-9]*|■+')
TAG_START = re.compile(r'</?[A-Za-z][A-Za-z0-9_:-]*(?=[\s=/>]|$)')


def structure(text):
    tokens, index = [], 0
    while index < len(text):
        if TAG_START.match(text, index):
            end, quote = index + 1, None
            while end < len(text):
                char = text[end]
                if quote:
                    if char == quote:
                        quote = None
                elif char in ('"', "'"):
                    quote = char
                elif char in '<>':
                    break
                end += 1
            require(end < len(text) and text[end] == '>' and quote is None, 'Malformed markup')
            tokens.append(text[index:end + 1])
            index = end + 1
        else:
            match = TOKEN.match(text, index)
            if match:
                tokens.append(match.group())
                index = match.end()
            else:
                index += 1
    return tokens


def numbers(value):
    return re.findall(r'\d+(?:[.,]\d+)*', unicodedata.normalize('NFKC', value))


RETURN_FILES = ('stageA/draft.json', 'stageB/review.json', 'EVIDENCE.json', 'REPORT_KO.txt')


def inputs(files):
    manifest = parse(files['INPUT_MANIFEST.json'])
    require(manifest['schema'] in {'monmusu-ui-pro-input-v2', 'monmusu-master-pro-input-v2'}, 'UI/Master v2 input required')
    for name, expected in manifest['files'].items():
        require(digest(files[name]) == expected, 'Input file changed: ' + name)
    require(digest(files['HOLD_POLICY.md']) == manifest['policy_sha256'], 'Policy mismatch')
    source = parse(files['MASTER_SOURCE.json' if lane(manifest) == 'master' else 'UI_SOURCE.json'])
    require(len(source) == manifest['target_rows'] > 0, 'Invalid target count')
    require(len({r['id'] for r in source}) == len(source), 'Duplicate input row ID')
    return manifest, source


def lane(manifest):
    return 'master' if manifest['schema'] == 'monmusu-master-pro-input-v2' else 'ui'


def check_rows(rows, source, stage):
    errors, counts = [], Counter()
    expected_ids = [r['id'] for r in source]
    if [r.get('id') for r in rows] != expected_ids:
        actual = [r.get('id') for r in rows]
        errors.append({'stage': stage, 'error': 'Row IDs/order differ',
                       'missing': [i for i in expected_ids if i not in actual],
                       'unexpected': [i for i in actual if i not in expected_ids]})
    by_id = {r['id']: r for r in source}
    for row in rows:
        rid = row.get('id')
        original = by_id.get(rid)
        if original is None:
            continue
        if row.get('jp') != original['jp']:
            errors.append({'stage': stage, 'id': rid, 'error': 'Source JP changed'})
        disposition = row.get('disposition')
        counts[disposition or 'invalid'] += 1
        if disposition == 'pending':
            continue
        if disposition not in {'translate', 'hold'}:
            errors.append({'stage': stage, 'id': rid, 'error': 'Use translate, hold or unfinished pending'})
            continue
        ko = row.get('ko')
        if disposition == 'hold':
            if ko != '' or not isinstance(row.get('reason'), str) or not row['reason'].strip():
                errors.append({'stage': stage, 'id': rid, 'error': 'HOLD needs empty KO and row reason'})
        elif not isinstance(ko, str) or not ko.strip() or ko == original['jp'] or '\0' in ko:
            errors.append({'stage': stage, 'id': rid, 'error': 'Empty, unchanged or invalid KO'})
        else:
            for label, extractor in [('controls', structure), ('numbers', numbers)]:
                try:
                    before, after = extractor(original['jp']), extractor(ko)
                    if before != after:
                        errors.append({'stage': stage, 'id': rid, 'error': label + ' changed',
                                       'expected': before, 'actual': after})
                except ValueError as error:
                    errors.append({'stage': stage, 'id': rid, 'error': str(error)})
        if stage == 'Stage B' and (row.get('approved') is not True or not str(row.get('evidence', '')).strip()):
            errors.append({'stage': stage, 'id': rid, 'error': 'Explicit review approval/evidence required'})
    return dict(counts), errors


def check_draft(files, raw):
    manifest, source = inputs(files)
    draft = parse(raw)
    require(draft['schema'] == f'monmusu-{lane(manifest)}-draft-v2' and draft['batch'] == manifest['batch'], 'Wrong draft/batch')
    counts, errors = check_rows(draft['rows'], source, 'Stage A')
    return manifest, source, draft, counts, errors


def validate(files, returned):
    manifest, source, draft, a_counts, errors = check_draft(files, returned['stageA/draft.json'])
    review = parse(returned['stageB/review.json'])
    require(review['schema'] == f'monmusu-{lane(manifest)}-review-v2' and review['batch'] == manifest['batch'], 'Wrong review/batch')
    binding = {'batch': manifest['batch'], 'review_id': manifest['review_id'],
               'input_manifest_sha256': digest(files['INPUT_MANIFEST.json']),
               'draft_sha256': digest(returned['stageA/draft.json']),
               'policy_sha256': manifest['policy_sha256']}
    for key, value in binding.items():
        require(review.get(key) == value, 'Review binding mismatch: ' + key)
    require(review.get('reviewer'), 'Reviewer is required')
    evidence = parse(returned['EVIDENCE.json'])
    for key, value in binding.items():
        require(evidence.get(key) == value, 'Evidence binding mismatch: ' + key)
    require(returned['REPORT_KO.txt'].strip(), 'Report is empty')
    b_counts, b_errors = check_rows(review['rows'], source, 'Stage B')
    errors.extend(b_errors)
    approved = sum(r.get('approved') is True and r.get('disposition') in {'translate', 'hold'} for r in review['rows'])
    pending = len(source) - approved
    complete = (not errors and not a_counts.get('pending', 0) and pending == 0
                and review.get('pro_review_complete') is True
                and evidence.get('stage_a_author') and evidence.get('stage_b_reviewer')
                and evidence.get('review_method') == 'Pro translation + Pro self-review')
    return {'status': 'READY_TO_APPLY' if complete else 'ERROR' if errors else 'PARTIAL',
            'batch': manifest['batch'], 'target_rows': len(source), 'stage_a': a_counts,
            'translate': b_counts.get('translate', 0), 'hold': b_counts.get('hold', 0),
            'approved': approved, 'pending': pending, 'errors': errors,
            'error_count': len(errors), 'pro_review_complete': review.get('pro_review_complete') is True}


def directory_inputs(root):
    raw = (root / 'INPUT_MANIFEST.json').read_bytes()
    manifest = parse(raw)
    return {'INPUT_MANIFEST.json': raw,
            **{name: (root / name).read_bytes() for name in manifest['files']}}


def freeze(root):
    files = directory_inputs(root)
    raw = (root / 'stageA/draft.json').read_bytes()
    manifest, source, draft, counts, errors = check_draft(files, raw)
    if errors or counts.get('pending', 0):
        return {'status': 'ERROR' if errors else 'PARTIAL', 'stage_a': counts, 'errors': errors,
                'pending': counts.get('pending', 0)}
    binding = {'batch': manifest['batch'], 'review_id': manifest['review_id'],
               'policy_sha256': manifest['policy_sha256'],
               'input_manifest_sha256': digest(files['INPUT_MANIFEST.json']), 'draft_sha256': digest(raw)}
    path = root / 'stageB/review.json'
    if path.exists():
        existing = parse(path.read_bytes())
        require(all(existing.get(k) == v for k, v in binding.items()), 'Draft changed after freeze; restore the frozen draft before continuing')
        return {'status': 'FROZEN', **binding, 'existing_review_preserved': True}
    review = {'schema': f'monmusu-{lane(manifest)}-review-v2', **binding, 'reviewer': 'ChatGPT Pro',
              'pro_review_complete': False,
              'rows': [{'id': r['id'], 'jp': r['jp'], 'ko': r['ko'], 'disposition': r['disposition'],
                        'reason': r.get('reason', ''), 'approved': False, 'evidence': ''} for r in draft['rows']]}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(encode(review))
    (root / 'EVIDENCE.json').write_bytes(encode({'schema': f'monmusu-{lane(manifest)}-evidence-v2', **binding,
        'stage_a_author': '', 'stage_b_reviewer': '', 'review_method': 'Pro translation + Pro self-review'}))
    return {'status': 'FROZEN', **binding, 'target_rows': len(source)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['draft-check', 'freeze', 'check'])
    parser.add_argument('--root', type=Path, default=Path('.'))
    args = parser.parse_args()
    try:
        if args.action == 'freeze':
            result = freeze(args.root)
        elif args.action == 'draft-check':
            _, source, _, counts, errors = check_draft(directory_inputs(args.root), (args.root / 'stageA/draft.json').read_bytes())
            result = {'status': 'ERROR' if errors else 'PARTIAL' if counts.get('pending') else 'DRAFT_READY',
                      'target_rows': len(source), 'stage_a': counts, 'errors': errors}
        else:
            result = validate(directory_inputs(args.root), {n: (args.root / n).read_bytes() for n in RETURN_FILES})
    except (ValueError, OSError, KeyError, TypeError) as error:
        result = {'status': 'ERROR', 'reason': str(error)}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result['status'] == 'ERROR' else 0


if __name__ == '__main__':
    raise SystemExit(main())
