"""Cost page backend: Claude usage per Studio task, and how many daily runs happened.

Studio tasks run `claude -p --output-format stream-json`; its final `result` event carries `usage` (input/output/cache
tokens), `total_cost_usd`, `duration_ms` and `num_turns`. studio.py calls record_task() after each task, and the values
are stored in table task_usage. Daily and apply runs happen in your own Claude Code session, where the plugin cannot
see token counts: they are counted (table runs), not measured.

total_cost_usd is what the same usage would cost at API prices. On a Claude subscription (Pro / Max) you are not billed
per token: the figure shows the relative weight of each task against your plan's usage limits.

GET /api/cost?days=30 -> {days, totals, by_day: [{day, tasks, input_tokens, output_tokens, cost_usd, runs}],
                          by_kind: [{kind, tasks, avg_cost_usd, ...}], runs_by_kind, note}
CLI: cost [days]
"""
import datetime as dt, json

import db

SCHEMA = '''
CREATE TABLE IF NOT EXISTS task_usage(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id INTEGER, kind TEXT, ts TEXT NOT NULL,
  input_tokens INTEGER, output_tokens INTEGER, cache_read_tokens INTEGER, cache_creation_tokens INTEGER,
  cost_usd REAL, duration_ms INTEGER, num_turns INTEGER, is_error INTEGER, model TEXT
);
CREATE INDEX IF NOT EXISTS task_usage_ts ON task_usage(ts);
'''
NOTE = ('Costs are what the same usage would cost at Anthropic API prices, as reported by Claude Code. With a Claude '
        'subscription you are not billed per token; use these numbers to see which tasks use most of your plan\'s limits. '
        'Daily and apply runs in your own Claude Code session are counted but not measured.')


def _int(v):
    try:
        return int(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def parse_result(msg):
    """Usage fields from a stream-json `result` event (None when it has none)."""
    if not isinstance(msg, dict) or msg.get('type') != 'result':
        return None
    u = msg.get('usage') or {}
    out = {'input_tokens': _int(u.get('input_tokens')), 'output_tokens': _int(u.get('output_tokens')),
           'cache_read_tokens': _int(u.get('cache_read_input_tokens')),
           'cache_creation_tokens': _int(u.get('cache_creation_input_tokens')),
           'cost_usd': float(msg['total_cost_usd']) if isinstance(msg.get('total_cost_usd'), (int, float)) else None,
           'duration_ms': _int(msg.get('duration_ms')), 'num_turns': _int(msg.get('num_turns')),
           'is_error': 1 if msg.get('is_error') else 0,
           'model': ','.join(sorted((msg.get('modelUsage') or {}).keys())) or None}
    if all(out[k] is None for k in ('input_tokens', 'output_tokens', 'cost_usd')):
        return None
    return out


def record_task(task_id, kind, result_msg, c=None):
    """Called by studio.py after a `claude -p` task. Returns the stored row id, or None when nothing was reported."""
    u = parse_result(result_msg)
    if not u:
        return None
    own = c is None
    c = c or db.connect()
    try:
        rid = c.execute('INSERT INTO task_usage(task_id,kind,ts,input_tokens,output_tokens,cache_read_tokens,'
                        'cache_creation_tokens,cost_usd,duration_ms,num_turns,is_error,model) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                        (task_id, kind, db.now(), u['input_tokens'], u['output_tokens'], u['cache_read_tokens'],
                         u['cache_creation_tokens'], u['cost_usd'], u['duration_ms'], u['num_turns'], u['is_error'],
                         u['model'])).lastrowid
        if own:
            c.commit()
        return rid
    finally:
        if own:
            c.close()


def summary(days=30):
    try:
        days = min(max(1, int(days or 30)), 3650)
    except ValueError:
        raise ValueError(f'days must be a whole number such as 30, not "{days}"') from None
    since = (dt.datetime.now().astimezone() - dt.timedelta(days=days - 1)).replace(
        hour=0, minute=0, second=0, microsecond=0).isoformat(timespec='seconds')
    with db.connect() as c:
        agg = ('COUNT(*) AS tasks, COALESCE(SUM(input_tokens),0) AS input_tokens, COALESCE(SUM(output_tokens),0) AS output_tokens, '
               'COALESCE(SUM(cache_read_tokens),0) AS cache_read_tokens, COALESCE(SUM(cache_creation_tokens),0) AS cache_creation_tokens, '
               'ROUND(COALESCE(SUM(cost_usd),0),4) AS cost_usd, COALESCE(SUM(duration_ms),0) AS duration_ms')
        by_day = {r['day']: dict(r) for r in c.execute(
            f'SELECT substr(ts,1,10) AS day, {agg} FROM task_usage WHERE ts>=? GROUP BY day', (since,))}
        by_kind = [dict(r) for r in c.execute(
            f'SELECT kind, {agg}, ROUND(AVG(cost_usd),4) AS avg_cost_usd, ROUND(AVG(input_tokens+output_tokens)) AS avg_tokens '
            f'FROM task_usage WHERE ts>=? GROUP BY kind ORDER BY cost_usd DESC', (since,))]
        tot = dict(c.execute(f'SELECT {agg} FROM task_usage WHERE ts>=?', (since,)).fetchone())
        runs = [dict(r) for r in c.execute(
            'SELECT substr(started,1,10) AS day, kind, COUNT(*) AS n FROM runs WHERE started>=? GROUP BY day, kind', (since,))]
        tasks_all = {r[0]: r[1] for r in c.execute(
            "SELECT kind, COUNT(*) FROM tasks WHERE created_at>=? GROUP BY kind", (since,))}
    for r in runs:
        d = by_day.setdefault(r['day'], {'day': r['day'], 'tasks': 0, 'input_tokens': 0, 'output_tokens': 0,
                                         'cache_read_tokens': 0, 'cache_creation_tokens': 0, 'cost_usd': 0, 'duration_ms': 0})
        d.setdefault('runs', {})[r['kind']] = r['n']
    runs_by_kind = {}
    for r in runs:
        runs_by_kind[r['kind']] = runs_by_kind.get(r['kind'], 0) + r['n']
    measured = tot['tasks']
    return {'days': days, 'since': since[:10], 'totals': {**tot, 'runs': sum(runs_by_kind.values())},
            'by_day': [by_day[k] for k in sorted(by_day)], 'by_kind': by_kind, 'runs_by_kind': runs_by_kind,
            'studio_tasks': tasks_all, 'unmeasured_tasks': max(0, sum(tasks_all.values()) - measured),
            'avg_cost_per_task_usd': round(tot['cost_usd'] / measured, 4) if measured else None,
            'note': NOTE}


def _cli(a):
    return summary(a[0] if a else 30)


def _route(params, body):
    return summary(params.get('days') or 30)


COMMANDS = {'cost': (_cli, 'cost [days]                        Claude usage per Studio task kind and day; daily runs counted')}
ROUTES = [('GET', r'^/api/cost$', _route)]
