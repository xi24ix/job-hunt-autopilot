"""Learning loop: which sources, resumes and fit bands lead to replies and interviews.

Reads applied jobs (applied_at set) and what happened next (outcome, and the pipeline `stage` when present):
  reply      = any human answer: rejected, screening/assessment, interview, offer
  interview  = interview, assessment/screening, offer, also when a rejection came later (stats.reached_interview, the same
               definition as the dashboard's interview rate)
Applications sent less than WAIT_DAYS ago with no answer yet are left out of the rates (`waiting`): too early to judge.
Segments: source platform, role family, resume variant, resume template, fit band (>= 85, 75-84, < 75),
requirement-coverage band (ats_after: >= 80, 60-79, < 60), posting age at apply time (< 24 h, 1-3 days, > 3 days),
weekday applied.
A segment is flagged when it has at least MIN_N applications and its rate differs from the rest by at least
MIN_DIFF points and by a factor of at least 1.5, and there is enough to go on (at least MIN_HITS answers behind it). Suggestions (3-5, plain English) need MIN_TOTAL applications.
Nothing here changes a setting: suggestions name the setting and a proposed value; the user decides.

CLI: learn [--days N] [--due] [--mark-shown]      GET /api/learning?days=N
`--due` answers whether the fortnightly suggestion step should run (>= 14 days since the last one shown and
>= 15 applications); `--mark-shown` records that suggestions were shown today (data/learning.json).
"""
import datetime as dt, json, math

import db, paths, rules, stats

MIN_N = 5            # applications in a segment before it can be flagged
MIN_TOTAL = 15       # applications before suggestions are made
MIN_DIFF = 10        # percentage points
MIN_RATIO = 1.5
MIN_HITS = 2         # one lucky interview is not a pattern
WAIT_DAYS = 7
EVERY_DAYS = 14

REPLY_OUT = ('rejected', 'interview', 'assessment', 'offer')
INTERVIEW_OUT = ('interview', 'assessment', 'offer')
REPLY_STAGE = ('screening', 'interview', 'final', 'offer', 'accepted', 'rejected')
INTERVIEW_STAGE = ('screening', 'interview', 'final', 'offer', 'accepted')

DIMENSIONS = [('platform', 'Source'), ('family', 'Role family'), ('variant', 'Resume variant'),
              ('template', 'Resume template'), ('fit_band', 'Fit band'), ('coverage_band', 'Requirement coverage'),
              ('age_band', 'Posting age at apply'), ('weekday', 'Weekday applied')]
PLATFORM_NAMES = {'linkedin': 'LinkedIn', 'indeed': 'Indeed', 'bayt': 'Bayt', 'gulftalent': 'GulfTalent',
                  'naukrigulf': 'Naukri Gulf', 'remotive': 'Remotive', 'remoteok': 'RemoteOK', 'himalayas': 'Himalayas',
                  'wwr': 'We Work Remotely', 'greenhouse': 'Greenhouse', 'lever': 'Lever', 'ashby': 'Ashby',
                  'direct': 'employer sites', 'manual': 'jobs you added'}


def _parse(s):
    if not s:
        return None
    try:
        d = dt.datetime.fromisoformat(str(s).replace('Z', '+00:00'))
    except ValueError:
        return None
    return d if d.tzinfo else d.astimezone()


def fit_band(fit):
    if fit is None:
        return None
    return '>= 85' if fit >= 85 else '75-84' if fit >= 75 else '< 75'


def coverage_band(cov):
    if cov is None:
        return None
    return '>= 80' if cov >= 80 else '60-79' if cov >= 60 else '< 60'


def age_band(posted_at, applied_at, found_at=None):
    a, p = _parse(applied_at), _parse(posted_at) or _parse(found_at)
    if not a or not p:
        return None
    h = (a - p).total_seconds() / 3600
    return '< 24 h' if h < 24 else '1-3 days' if h < 72 else '> 3 days'


def _rows(c, since=None):
    cols = {r[1] for r in c.execute('PRAGMA table_info(jobs)')}
    stage = 'j.stage' if 'stage' in cols else 'NULL'
    sql = (f'SELECT j.id, j.platform, j.family, j.variant, j.fit_score, j.ats_after, j.posted_at, j.found_at, j.applied_at, '
           f'j.outcome, {stage} AS stage, r.template FROM jobs j LEFT JOIN resumes r ON r.id = j.resume_id '
           f'WHERE j.applied_at IS NOT NULL')
    args = ()
    if since:
        sql += ' AND j.applied_at >= ?'; args = (since,)
    out, itv = [], stats.reached_interview(c)
    for r in c.execute(sql, args).fetchall():
        r = dict(r)
        oc, st = r['outcome'], r['stage']
        a = _parse(r['applied_at'])
        out.append({'id': r['id'], 'platform': r['platform'], 'family': r['family'], 'variant': r['variant'],
                    'template': r['template'] or ('classic' if r['variant'] else None),
                    'fit_band': fit_band(r['fit_score']), 'coverage_band': coverage_band(r['ats_after']),
                    'age_band': age_band(r['posted_at'], r['applied_at'], r['found_at']),
                    'weekday': a.strftime('%A') if a else None,
                    'reply': oc in REPLY_OUT or st in REPLY_STAGE or r['id'] in itv,
                    'interview': oc in INTERVIEW_OUT or st in INTERVIEW_STAGE or r['id'] in itv,
                    'days': (dt.datetime.now().astimezone() - a).days if a else None})
    return out


def _waiting(r):
    return not r['reply'] and r['days'] is not None and r['days'] < WAIT_DAYS


def _pct(k, n):
    return round(100 * k / n, 1) if n else None


def _flag(rate, rest_rate, n):
    """'better' | 'worse' | None, comparing a segment with every other application."""
    if n < MIN_N or rate is None or rest_rate is None:
        return None
    diff = rate - rest_rate
    if abs(diff) < MIN_DIFF:
        return None
    hi, lo = max(rate, rest_rate), min(rate, rest_rate)
    if lo > 0 and hi / lo < MIN_RATIO:
        return None
    if hi / 100 * n < MIN_HITS:       # answers behind a good rate, or expected from an average one
        return None
    return 'better' if diff > 0 else 'worse'


def segments(rows):
    total = len(rows)
    tr, ti = sum(r['reply'] for r in rows), sum(r['interview'] for r in rows)
    out = {}
    for key, label in DIMENSIONS:
        groups = {}
        for r in rows:
            v = r.get(key)
            if v is not None:
                groups.setdefault(v, []).append(r)
        segs = []
        for v, rs in groups.items():
            n, rep, itv = len(rs), sum(r['reply'] for r in rs), sum(r['interview'] for r in rs)
            rn = total - n
            s = {'value': v, 'n': n, 'replies': rep, 'interviews': itv,
                 'reply_rate': _pct(rep, n), 'interview_rate': _pct(itv, n),
                 'rest_reply_rate': _pct(tr - rep, rn), 'rest_interview_rate': _pct(ti - itv, rn)}
            s['reply_flag'] = _flag(s['reply_rate'], s['rest_reply_rate'], n) if rn >= MIN_N else None
            s['interview_flag'] = _flag(s['interview_rate'], s['rest_interview_rate'], n) if rn >= MIN_N else None
            segs.append(s)
        segs.sort(key=lambda s: (-s['n'], str(s['value'])))
        out[key] = {'label': label, 'segments': segs}
    return out


def _name(dim, v):
    if dim == 'platform':
        return PLATFORM_NAMES.get(v, v)
    if dim == 'fit_band':
        return f'fit {v}'
    if dim == 'coverage_band':
        return f'requirement coverage {v}'
    if dim == 'age_band':
        return f'jobs applied to {v} after posting' if v != '< 24 h' else 'jobs applied to within 24 hours of posting'
    if dim == 'weekday':
        return f'applications sent on {v}'
    if dim == 'variant':
        return f'the {v} resume'
    if dim == 'template':
        return f'the {v} template'
    return f'{v} roles' if dim == 'family' else str(v)


def _score(s, metric):
    return abs(s[f'{metric}_rate'] - s[f'rest_{metric}_rate']) * math.sqrt(s['n'])


def suggestions(segs, total, prof=None):
    """3-5 plain-English suggestions from the flagged segments. Never applied automatically."""
    if total < MIN_TOTAL:
        return []
    p = prof or {}
    thr = p.get('thresholds') or {}
    caps = (p.get('caps') or {}).get('per_platform_per_day') or {}
    flagged = []
    for dim, d in segs.items():
        for s in d['segments']:
            for metric in ('interview', 'reply'):
                if s[f'{metric}_flag']:
                    flagged.append((dim, metric, s))
    # one entry per segment: prefer the interview signal
    seen, best = set(), []
    for dim, metric, s in sorted(flagged, key=lambda x: (x[1] != 'interview', -_score(x[2], x[1]))):
        if (dim, s['value']) in seen:
            continue
        seen.add((dim, s['value'])); best.append((dim, metric, s))
    out = []

    def add(text, dims, setting=None, current=None, proposed=None):
        out.append({'text': text, 'segments': dims,
                    **({'setting': setting, 'current': current, 'proposed': proposed} if setting else {})})

    good = {dim: [(m, s) for d2, m, s in best if d2 == dim and s[f'{m}_flag'] == 'better'] for dim, _ in DIMENSIONS}
    bad = {dim: [(m, s) for d2, m, s in best if d2 == dim and s[f'{m}_flag'] == 'worse'] for dim, _ in DIMENSIONS}
    word = lambda m: 'interviews' if m == 'interview' else 'replies'  # noqa: E731

    # 1. where interviews come from (platform + fit band) -> shortlist threshold
    gp, gf = good['platform'][:1], [x for x in good['fit_band'] if x[1]['value'] == '>= 85'][:1]
    low_fit_bad = [x for x in bad['fit_band'] if x[1]['value'] in ('< 75', '75-84')]
    sf = thr.get('shortlist_fit')
    if gf or low_fit_bad:
        parts = []
        gp = gp if gf else []
        if gp:
            parts.append(PLATFORM_NAMES.get(gp[0][1]['value'], gp[0][1]['value']))
        m, s = (gf or low_fit_bad)[0]
        lead = f"Jobs with fit >= 85{' and jobs from ' + parts[0] if parts else ''} lead to {word(m)} more often" if gf else \
            f"Jobs with {_name('fit_band', s['value'])} rarely lead to {word(m)}"
        rate = (f" (fit {s['value']}: {s[f'{m}_rate']:g}% of {s['n']} applications vs {s[f'rest_{m}_rate']:g}% for the rest)")
        proposed = 80 if gf else (75 if s['value'] == '< 75' else 85)
        if isinstance(sf, (int, float)) and sf < proposed:
            add(lead + rate + f'; consider raising shortlist_fit to {proposed} (now {sf}).',
                ['fit_band'] + (['platform'] if gp else []), 'thresholds.shortlist_fit', sf, proposed)
        else:
            add(lead + rate + '.', ['fit_band'] + (['platform'] if gp else []))
        if gp:
            good['platform'] = good['platform'][1:]
    # 2. platforms
    for m, s in good['platform'][:1]:
        k = s['value']
        g = rules.platform_group(k)
        cur = caps.get(g)
        txt = (f"{PLATFORM_NAMES.get(k, k)} works best for you: {s[f'{m}_rate']:g}% {word(m)} from {s['n']} applications "
               f"vs {s[f'rest_{m}_rate']:g}% elsewhere")
        if isinstance(cur, int):
            add(txt + f'; consider giving it more of the daily cap (caps.per_platform_per_day.{g} is {cur}).', ['platform'],
                f'caps.per_platform_per_day.{g}', cur, cur + 2)
        else:
            add(txt + '.', ['platform'])
    for m, s in bad['platform'][:1]:
        k = s['value']
        g = rules.platform_group(k)
        cur = caps.get(g)
        txt = (f"{PLATFORM_NAMES.get(k, k)} gives few {word(m)} ({s[f'{m}_rate']:g}% of {s['n']} vs "
               f"{s[f'rest_{m}_rate']:g}% elsewhere)")
        if isinstance(cur, int) and cur > 1:
            add(txt + f'; consider lowering caps.per_platform_per_day.{g} (now {cur}) or searching it with narrower queries.',
                ['platform'], f'caps.per_platform_per_day.{g}', cur, max(1, cur // 2))
        else:
            add(txt + '; consider narrower queries there.', ['platform'])
    # 3. posting age
    for m, s in (good['age_band'] + bad['age_band'])[:1]:
        mx = thr.get('max_posting_age_days')
        if s['value'] == '< 24 h' and s[f'{m}_flag'] == 'better' or s['value'] != '< 24 h' and s[f'{m}_flag'] == 'worse':
            txt = (f"Early applications pay off: {_name('age_band', s['value'])} got {s[f'{m}_rate']:g}% {word(m)} "
                   f"vs {s[f'rest_{m}_rate']:g}% otherwise")
            if isinstance(mx, int) and mx > 2:
                add(txt + f'; consider max_posting_age_days 2 (now {mx}) and applying the same day.', ['age_band'],
                    'thresholds.max_posting_age_days', mx, 2)
            else:
                add(txt + '; keep applying the same day the job is posted.', ['age_band'])
    # 4. requirement coverage
    for m, s in (good['coverage_band'] + bad['coverage_band'])[:1]:
        mn = thr.get('min_ats_after')
        if s['value'] == '>= 80' and s[f'{m}_flag'] == 'better' or s['value'] == '< 60' and s[f'{m}_flag'] == 'worse':
            txt = (f"Resumes covering more of the stated requirements do better ({_name('coverage_band', s['value'])}: "
                   f"{s[f'{m}_rate']:g}% {word(m)} vs {s[f'rest_{m}_rate']:g}%)")
            if isinstance(mn, int) and mn < 70:
                add(txt + f'; consider min_ats_after 70 (now {mn}).', ['coverage_band'], 'thresholds.min_ats_after', mn, 70)
            else:
                add(txt + '.', ['coverage_band'])
    # 5. role families, resumes, templates, weekdays
    for dim in ('family', 'variant', 'template', 'weekday'):
        for m, s in good[dim][:1]:
            tail = {'family': '; consider giving this family priority 1 and more queries.',
                    'variant': '; consider using it as the base for close families.',
                    'template': '; consider it as your default template.',
                    'weekday': '; if you can, keep apply sessions for that day.'}[dim]
            add(f"{_name(dim, s['value']).capitalize()} get {s[f'{m}_rate']:g}% {word(m)} ({s['n']} applications) vs "
                f"{s[f'rest_{m}_rate']:g}% for the rest" + tail, [dim])
        for m, s in bad[dim][:1]:
            if dim == 'weekday':
                continue
            tail = {'family': '; consider fewer of these, or check whether your resume shows enough evidence for them.',
                    'variant': '; consider reviewing that variant in Resume Studio.',
                    'template': '; consider a simpler template for those jobs.'}[dim]
            add(f"{_name(dim, s['value']).capitalize()} get only {s[f'{m}_rate']:g}% {word(m)} ({s['n']} applications) vs "
                f"{s[f'rest_{m}_rate']:g}% for the rest" + tail, [dim])
    if len(out) < 3:   # not enough clear patterns: say so rather than invent one
        add('No other clear pattern yet: keep applying to well-fitting jobs early, and record every reply and interview '
            'on the dashboard so the next review has more to go on.', [])
    return out[:5]


def _state_file():
    return paths.home() / 'data' / 'learning.json'


def _state():
    p = _state_file()
    try:
        return json.loads(p.read_text()) if p.exists() else {}
    except ValueError:
        return {}


def due(c=None, now=None, n=None):
    """Should the fortnightly suggestion step run? (>= 14 days since last shown and >= MIN_TOTAL applications)."""
    if n is None:
        with db.connect() as c2:
            n = sum(not _waiting(r) for r in _rows(c2))
    last = _parse(_state().get('last_shown'))
    now = now or dt.datetime.now().astimezone()
    days = (now - last).days if last else None
    if n < MIN_TOTAL:
        return {'due': False, 'applications': n, 'days_since_last': days,
                'reason': f'{n} applications answered or older than {WAIT_DAYS} days so far; suggestions start at {MIN_TOTAL}'}
    if days is not None and days < EVERY_DAYS:
        return {'due': False, 'applications': n, 'days_since_last': days,
                'reason': f'last suggestions {days} days ago; next after {EVERY_DAYS}'}
    return {'due': True, 'applications': n, 'days_since_last': days, 'reason': 'ready'}


def mark_shown(now=None):
    st = _state()
    st['last_shown'] = (now or dt.datetime.now().astimezone()).isoformat(timespec='seconds')
    p = _state_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(st, indent=1))
    return st


def report(days=None, prof=None):
    since = None
    if days:
        since = (dt.datetime.now().astimezone() - dt.timedelta(days=int(days))).isoformat(timespec='seconds')
    with db.connect() as c:
        rows = _rows(c, since)
    try:
        p = prof or rules.profile()
    except Exception:
        p = {}
    waiting = [r for r in rows if _waiting(r)]
    rows = [r for r in rows if not _waiting(r)]
    total = len(rows)
    segs = segments(rows)
    flagged = [{'dimension': k, 'label': d['label'], 'value': s['value'], 'n': s['n'],
                'metric': m, 'flag': s[f'{m}_flag'], 'rate': s[f'{m}_rate'], 'rest_rate': s[f'rest_{m}_rate']}
               for k, d in segs.items() for s in d['segments'] for m in ('interview', 'reply') if s[f'{m}_flag']]
    return {'applications': total, 'waiting': len(waiting), 'days': int(days) if days else None,
            'overall': {'replies': sum(r['reply'] for r in rows), 'interviews': sum(r['interview'] for r in rows),
                        'reply_rate': _pct(sum(r['reply'] for r in rows), total),
                        'interview_rate': _pct(sum(r['interview'] for r in rows), total)},
            'segments': segs, 'flagged': flagged,
            'suggestions': suggestions(segs, total, p),
            'thresholds': {'min_segment': MIN_N, 'min_applications': MIN_TOTAL, 'min_diff_points': MIN_DIFF,
                           'min_ratio': MIN_RATIO},
            'schedule': due(),
            'note': 'Suggestions only: nothing is changed automatically. Change a setting on the Settings page if you agree.'}


def _cli(args):
    days, i, flags = None, 0, set()
    while i < len(args):
        if args[i] == '--days' and i + 1 < len(args):
            days = args[i + 1]; i += 2; continue
        flags.add(args[i]); i += 1
    if '--due' in flags:
        return due()
    if '--mark-shown' in flags:
        return {'ok': True, **mark_shown()}
    return report(days)


def _route(params, body):
    return report(params.get('days'))


COMMANDS = {'learn': (_cli, 'learn [--days N] [--due] [--mark-shown]   reply/interview rates by segment + targeting suggestions')}
ROUTES = [('GET', r'^/api/learning$', _route)]
