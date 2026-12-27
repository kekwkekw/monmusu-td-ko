"""Local cumulative budget over immutable API runs; no network or credentials."""
from novel_storage import encode, file_hash, publish, read_json, require


def create(root, folder, budget_nano, *, max_generation_calls=None, max_http_calls=None):
    import novel_workflow as flow
    flow.batch_relative(root, folder)
    require(not folder.exists(), 'Campaign already exists; its budget is immutable')
    require(type(budget_nano) is int and budget_nano > 0, 'Invalid campaign budget')
    require((max_generation_calls is None and max_http_calls is None) or
            all(type(v) is int and v > 0 for v in (max_generation_calls, max_http_calls)), 'Provide both positive campaign call caps')
    base = folder.relative_to(root).as_posix()
    config = {'schema': 'monmusu-api-campaign-v1', 'budget_nano': budget_nano}
    if max_generation_calls is not None:
        config.update(max_generation_calls=max_generation_calls, max_http_calls=max_http_calls)
    publish(root, {base + '/campaign.json': encode(config),
                   base + '/runs.json': encode({})})
    return status(root, folder)


def register(root, folder, run, plan_sha):
    import novel_workflow as flow
    flow.batch_relative(root, folder)
    status(root, folder)
    registry = read_json(folder / 'runs.json')
    key = run.relative_to(root).as_posix()
    require(key not in registry, 'Run already registered')
    registry[key] = plan_sha
    return {(folder.relative_to(root) / 'runs.json').as_posix(): encode(registry)}


def status(root, folder):
    import novel_workflow as flow
    flow.batch_relative(root, folder)
    config = read_json(folder / 'campaign.json')
    require(config['schema'] == 'monmusu-api-campaign-v1', 'Invalid campaign')
    total = calls = http_calls = 0
    cap_g, cap_h = config.get('max_generation_calls'), config.get('max_http_calls')
    require((cap_g is None and cap_h is None) or all(type(v) is int and v > 0 for v in (cap_g, cap_h)), 'Invalid campaign caps')
    for relative, sha in read_json(folder / 'runs.json').items():
        run = (root / relative).resolve()
        flow.batch_relative(root, run)
        require(file_hash(run / 'plan.json') == sha, 'Campaign run missing/changed; budget remains blocked')
        plan = read_json(run / 'plan.json')
        require(plan.get('campaign') == folder.relative_to(root).as_posix() and
                plan.get('campaign_sha256') == file_hash(folder / 'campaign.json'), 'Campaign binding changed')
        state = read_json(run / 'state.json')
        require(state['plan_sha256'] == sha, 'Campaign state binding changed')
        for attempt in state['attempts']:
            value = attempt.get('accounted_nano', 0)
            require(type(value) is int and value >= 0, 'Invalid campaign usage')
            total += value
            calls += bool(attempt.get('generation_sent'))
            http = attempt.get('http_calls', 0)
            require(type(http) is int and http >= 0, 'Invalid campaign HTTP usage')
            http_calls += http
    return {'status': 'CAMPAIGN_STATUS', 'budget_nano': config['budget_nano'], 'accounted_nano': total,
            'remaining_nano': max(0, config['budget_nano'] - total), 'generation_calls': calls,
            'http_calls': http_calls, 'max_generation_calls': cap_g, 'max_http_calls': cap_h,
            'campaign_sha256': file_hash(folder / 'campaign.json')}


def can_reserve(root, folder, reserve, *, next_generation_calls=1, next_http_calls=2):
    current = status(root, folder)
    require(all(type(v) is int and v >= 0 for v in (reserve, next_generation_calls, next_http_calls)), 'Invalid reservation')
    return (current['accounted_nano'] + reserve <= current['budget_nano']
            and (current['max_generation_calls'] is None or current['generation_calls'] + next_generation_calls <= current['max_generation_calls'])
            and (current['max_http_calls'] is None or current['http_calls'] + next_http_calls <= current['max_http_calls']))
