"""How far back to search each platform, so no opening is missed.

First search of a platform: the last `first_search_days` (7), and `first_search_widen_to` (30) when fewer than
`first_search_min_jobs` (10) suitable jobs were found. After that: everything since its last finished search, so a missed
day, a holiday or a platform that was resting is caught up. Never more than 30 days.

A job found in such a window is not dropped by `max_posting_age_days` (that limit is for daily runs): the window is stored
with the job (`lookback_days`) and its age is counted at the moment it was found.

`jh.py lookback` before searching, `jh.py searched <platform> <days> [jobs found]` after a platform was searched to the end.
"""
import datetime as dt
import math
import db, rules

MAX_DAYS = 30
DEFAULTS = {'first_search_days': 7, 'first_search_widen_to': 30, 'first_search_min_jobs': 10}
REMOTE = {'remotive', 'remoteok', 'himalayas', 'wwr', 'weworkremotely', 'remote_board', 'remote_boards'}

SCHEMA = '''CREATE TABLE IF NOT EXISTS searches(
  id INTEGER PRIMARY KEY AUTOINCREMENT, platform TEXT NOT NULL, at TEXT NOT NULL, days INTEGER NOT NULL, found INTEGER);
CREATE INDEX IF NOT EXISTS searches_platform ON searches(platform, at);'''
COLUMNS = {'jobs': {'lookback_days': 'INTEGER'}}   # the search window this job was found in, when longer than a day


def group(platform):
    p = str(platform or '').lower()
    return 'remote_boards' if p in REMOTE else p


def _conf(prof, key):
    try:
        v = int((prof.get('thresholds') or {}).get(key) or DEFAULTS[key])
    except (TypeError, ValueError):
        v = DEFAULTS[key]
    return max(1, min(v, MAX_DAYS))


def _now():
    return dt.datetime.now(dt.timezone.utc)


def _last(c, platform):
    r = c.execute('SELECT at, days FROM searches WHERE platform=? ORDER BY id DESC LIMIT 1', (platform,)).fetchone()
    if not r:
        return None, None
    at = dt.datetime.fromisoformat(r['at'])
    return (at if at.tzinfo else at.astimezone()).astimezone(dt.timezone.utc), r['days']


def plan(c, platform, prof=None, now=None):
    """{'days', 'first', 'why'} and, for a first search, {'widen_to', 'min_jobs'}."""
    p = prof if prof is not None else rules.profile()
    at, _ = _last(c, group(platform))
    if at is None:
        days = _conf(p, 'first_search_days')
        wide = max(days, _conf(p, 'first_search_widen_to'))
        n = _conf(p, 'first_search_min_jobs')
        return {'days': days, 'first': True, 'widen_to': wide, 'min_jobs': n,
                'why': f'first search of this platform: the last {days} days' + (f', or {wide} if fewer than {n} suitable jobs' if wide > days else '')}
    hours = ((now or _now()) - at).total_seconds() / 3600
    days = max(1, min(MAX_DAYS, math.ceil((hours - 0.25) / 24)))   # 15 minutes' slack: a daily run never starts on the minute
    return {'days': days, 'first': False,
            'why': 'the last 24 hours' if days == 1 else f'last searched {round(hours / 24, 1)} days ago: catching up'}


def window(c, platform, prof=None, now=None):
    """Days back a job of this platform may have been posted when it is added now (the widest window of a first search)."""
    pl = plan(c, platform, prof, now)
    at, days = _last(c, group(platform))
    recent = days if at and (now or _now()) - at < dt.timedelta(hours=12) else 0    # jobs added just after `searched`
    return max(pl.get('widen_to') or pl['days'], recent or 0)


def _platforms(p):
    return [k for k, v in (p.get('platforms') or {}).items() if not isinstance(v, dict) or v.get('enabled', True)]


def _known(name, p):
    k = group(name)
    known = {group(x) for x in (p.get('platforms') or {})} | {'remote_boards', 'direct'}
    if k not in known:
        raise ValueError(f'unknown platform "{name}"; yours are: {", ".join(sorted(known))}')
    return k


def _cmd_lookback(args):
    p = rules.profile()
    with db.connect() as c:
        return {k: plan(c, k, p) for k in ([_known(a, p) for a in args] or _platforms(p))}


def _cmd_searched(args):
    if len(args) < 2:
        raise ValueError('searched needs a platform and the days searched, for example: searched linkedin 7')
    days = int(args[1])
    if not 1 <= days <= MAX_DAYS:
        raise ValueError(f'days must be 1 to {MAX_DAYS}')
    k = _known(args[0], rules.profile())
    with db.connect() as c:
        record(c, k, days, int(args[2]) if len(args) > 2 else None)
    return {'ok': True, 'platform': k, 'days': days}


def record(c, platform, days, found=None):
    c.execute('INSERT INTO searches(platform, at, days, found) VALUES(?,?,?,?)', (group(platform), db.now(), int(days), found))


COMMANDS = {
    'lookback': (_cmd_lookback, 'lookback [platform...]         how many days back to search each platform (first run: a week or more)'),
    'searched': (_cmd_searched, 'searched <platform> <days> [n]  record that a platform was searched to the end'),
}
