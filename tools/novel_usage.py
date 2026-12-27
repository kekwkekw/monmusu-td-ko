"""Usage decomposition without counting reasoning twice or treating unknown as zero."""
from novel_storage import require


def breakdown(response, prices):
    usage = response.get('usage')
    require(isinstance(usage, dict), 'Missing usage')
    i, o = usage['input_tokens'], usage['output_tokens']
    details = usage.get('input_tokens_details') or {}
    output = usage.get('output_tokens_details') or {}
    require(isinstance(details, dict) and isinstance(output, dict), 'Invalid usage details')
    c, w, r = details.get('cached_tokens'), details.get('cache_write_tokens'), output.get('reasoning_tokens')
    ttl = details.get('cache_write_tokens_details') or {}
    require(isinstance(ttl, dict), 'Invalid cache TTL details')
    w12 = ttl.get('ttl_12h_tokens', 0)
    w30 = ttl.get('ttl_30m_tokens')
    require(all(type(v) is int and v >= 0 for v in (i, o, w12)), 'Invalid usage counts')
    require(all(v is None or type(v) is int and v >= 0 for v in (c, w, r, w30)), 'Invalid optional usage counts')
    require(r is None or r <= o, 'Reasoning exceeds total output')
    require((c or 0) + (w or 0) <= i and w12 <= (w if w is not None else i - (c or 0)), 'Negative ordinary input')
    require(w30 is None or w is not None and w30 + w12 == w, 'Inconsistent cache TTL counts')
    unknown = [k for k, v in [('cached_tokens', c), ('cache_write_tokens', w), ('reasoning_tokens', r)] if v is None]
    p12 = prices.get('write_12h', prices['input'] * 5 // 2)
    if c is not None and w is not None:
        ordinary = i - c - w
        low = high = ordinary * prices['input'] + c * prices['cached'] + (w - w12) * prices['write_30m'] + w12 * p12 + o * prices['output']
    else:
        ordinary = None
        known = (c or 0) * prices['cached'] + (w or w12) * prices['write_30m'] + w12 * (p12 - prices['write_30m']) + o * prices['output']
        remaining = i - (c or 0) - (w or w12)
        low_rate = prices['input'] if c is not None else min(prices['input'], prices['cached'])
        high_rate = prices['input'] if w is not None else max(prices['input'], prices['write_30m'])
        low, high = known + remaining * low_rate, known + remaining * high_rate
    return {'input_tokens': i, 'ordinary_input_tokens': ordinary, 'cached_tokens': c,
            'cache_write_tokens': w, 'cache_write_12h_tokens': w12, 'output_tokens': o,
            'reasoning_tokens_included_in_output': r, 'unknown_fields': unknown,
            'billing_status': 'EXACT' if c is not None and w is not None else 'RANGE',
            'minimum_nano': low, 'maximum_nano': high}
