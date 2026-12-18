"""Apply safety: application receipts and platform health with a trust ramp.

Receipts (out/<job>/receipt/): a local record of exactly what was sent for each application.
  job.json          the posting as it was at apply time (title, company, urls, location, salary, posted_at, description)
  fields.json       every form field label -> value sent, with its source (bank | learned | drafted | facts | ...)
  <resume>.pdf      copy of the resume that was uploaded; cover_letter.txt if one was written
  confirmation.txt  the confirmation text seen after submit; screenshot copy (+ original path in receipt.json)
  receipt.json      status (in_progress | complete), timestamps, file names
Passwords, one-time codes and similar secrets are never stored: such fields are saved as "[redacted]".

Platform health (table platform_events): discovery and applying record every stop signal per platform (captcha,
verification, rate limit, Easy Apply limit, login wall, warning). Rules (profile.yaml `safety:`, defaults below):
  - trust ramp: for the first 14 days after the first application on a platform, its daily cap is
    min(configured cap, ramp cap): LinkedIn 3/day (days 1-3), 5 (4-7), 8 (8-14); other platforms 4, 6, 10.
  - any captcha / verification / warning / easy_apply_limit / rate_limit -> cooling_down until the next local midnight.
  - 2 such signals within 7 days -> paused for 48 h, and the platform's cap is halved for 7 days.
  - login_wall -> needs_login until an `ok_session` (or the user's manual resume).
The gate (rules.gate -> gate_check) refuses submits on a blocked platform or above the lowered cap.
"""
import datetime as dt, json, math, os, re, shutil, urllib.parse
from pathlib import Path

import db, paths, rules

KINDS = ['captcha', 'verification', 'rate_limit', 'easy_apply_limit', 'login_wall', 'warning', 'error', 'ok_session',
         'resume']   # resume = the user cleared pauses by hand (dashboard / health-resume --all)
SOURCES = ['bank', 'learned', 'drafted', 'facts', 'profile', 'resume', 'upload', 'needs_you', 'you', 'other']

SCHEMA = '''
CREATE TABLE IF NOT EXISTS platform_events(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  platform TEXT NOT NULL,         -- platform group (linkedin, indeed, bayt, ..., direct, remote_board)
  ts TEXT NOT NULL,
  kind TEXT NOT NULL,             -- captcha | verification | rate_limit | easy_apply_limit | login_wall | warning | error | ok_session | resume
  detail TEXT
);
CREATE INDEX IF NOT EXISTS platform_events_p ON platform_events(platform, id);
'''

DEFAULTS = {
    'trust_ramp': {'enabled': True,
                   'linkedin': [[3, 3], [7, 5], [14, 8]],    # [up to day N, max applications per day]
                   'default': [[3, 4], [7, 6], [14, 10]],
                   'exempt': ['direct', 'remote_board', 'manual']},
    'cooldown_on': ['captcha', 'verification', 'warning', 'easy_apply_limit', 'rate_limit'],
    'repeat_signals': 2,
    'repeat_window_days': 7,
    'repeat_pause_hours': 48,
    'repeat_cap_factor': 0.5,
    'repeat_cap_days': 7,
}


# ---------------------------------------------------------------- helpers

def _now():
    return dt.datetime.now().astimezone()


def _ts(s):
    t = dt.datetime.fromisoformat(str(s).replace('Z', '+00:00'))
    return (t if t.tzinfo else t.astimezone()).astimezone()


def _iso(t):
    return t.isoformat(timespec='seconds') if t else None


def _opts(a):
    args, opt, i = [], {}, 0
    while i < len(a):
        if a[i].startswith('--'):
            nxt = a[i + 1] if i + 1 < len(a) else ''
            if nxt.startswith('--') or i + 1 >= len(a):
                opt[a[i][2:]] = True; i += 1
            else:
                opt[a[i][2:]] = nxt; i += 2
        else:
            args.append(a[i]); i += 1
    return args, opt


def _rel(p):
    try:
        return str(Path(p).resolve().relative_to(paths.home().resolve()))
    except ValueError:
        return None


def _url(rel):
    return '/files/' + urllib.parse.quote(rel) if rel else None


def settings(prof=None):
    p = prof if prof is not None else rules.profile()
    s = json.loads(json.dumps(DEFAULTS))
    for k, v in ((p or {}).get('safety') or {}).items():
        if isinstance(v, dict) and isinstance(s.get(k), dict):
            s[k].update(v)
        else:
            s[k] = v
    if s['trust_ramp'] is False:
        s['trust_ramp'] = {**DEFAULTS['trust_ramp'], 'enabled': False}
    return s


def group(platform):
    p = (platform or '').strip().lower()
    return 'remote_board' if p in ('remote_boards', 'remote_board') else rules.platform_group(p)


# ---------------------------------------------------------------- receipts

SECRET = re.compile(
    r'pass\s*(?:word|code|phrase)|\bpwd\b|\botp\b|\bone[\s-]*time\s*(?:pass\w*|code|pin)|'
    r'(?:verification|security|confirmation|access|sms|login|auth\w*)\s*(?:code|pin|token)|\b(?:2fa|mfa)\b|\bcv[vc]2?\b|'
    r'\bpin\b(?!\s*-?\s*code)|(?:enter|sent|receiv\w*|sms|otp)\b.{0,30}\bpin\s*-?\s*code|'      # "PIN code" alone is a postal code
    r'\b(?:api|client|shared|secret)\s+(?:key|secret|question|answer|word)\b|^\W*(?:secret|token)\W*$|'
    r'\bcode\b.{0,25}\b(?:we\s+)?(?:sent|texted|emailed)\b|\b(?:credit|debit|bank)\s+card\s+(?:number|no)|\bcard\s+number\b|'
    r'\biban\b|\bbank\s+account\s+(?:number|no)|\brouting\s+number|\bsocial\s+security\s+(?:number|no)|\bssn\b', re.I)
# "How many years of experience with password management tools?" is a question about work, not a secret
NOT_SECRET = re.compile(r'\b(?:experience|familiar|knowledge|worked|proficien\w+|skills?|years?)\b', re.I)
REDACTED = '[redacted]'


def is_secret(label, field_type=None):
    if (field_type or '').lower() == 'password':
        return True
    return bool(SECRET.search(label or '')) and not NOT_SECRET.search(label or '')


def receipt_dir(jid):
    return db.job_dir(jid) / 'receipt'


def _read(p, default=None):
    return json.loads(p.read_text()) if p.exists() else default


def _write(p, x):
    p.write_text(json.dumps(x, ensure_ascii=False, indent=1))


def _cover_letter(j):
    for cand in ([paths.home() / j['cover_letter_path']] if j.get('cover_letter_path') else []) + \
                [db.job_dir(j['id']) / n for n in ('cover_letter.txt', 'cover_letter.md', 'cover_letter.pdf')]:
        if cand.is_file():
            return cand
    return None


def start(c, jid, fresh=False):
    """Snapshot the job and copy the resume. Idempotent while a receipt is in progress (fields are kept)."""
    j = db.get(c, jid)
    d = receipt_dir(jid)
    d.mkdir(parents=True, exist_ok=True)
    meta = _read(d / 'receipt.json', {})
    keep = not fresh and meta.get('status') == 'in_progress' and meta.get('started_at') and \
        _now() - _ts(meta['started_at']) < dt.timedelta(hours=12)
    if not keep:
        meta = {'job_id': jid, 'status': 'in_progress', 'started_at': db.now(), 'finished_at': None}
        _write(d / 'fields.json', [])
    if not keep or not (d / 'job.json').exists():   # the posting as it was when this attempt started
        _write(d / 'job.json', {
            'id': jid, 'platform': j['platform'], 'title': j['title'], 'company': j['company'], 'url': j['url'],
            'apply_url': j['apply_url'], 'apply_type': j['apply_type'], 'location': j['location'], 'work_mode': j['work_mode'],
            'salary': j['salary_text'], 'posted_at': j['posted_at'], 'found_at': j['found_at'], 'fit_score': j['fit_score'],
            'ats_after': j['ats_after'], 'snapshot_at': db.now(), 'description': j['description']})
    if j.get('resume_path') and (src := paths.home() / j['resume_path']).is_file():
        shutil.copy2(src, d / src.name)
        meta['resume'] = src.name
        meta['resume_source'] = j['resume_path']
    if (cl := _cover_letter(j)):
        shutil.copy2(cl, d / f'cover_letter{cl.suffix}')
        meta['cover_letter'] = f'cover_letter{cl.suffix}'
    _write(d / 'receipt.json', meta)
    if not keep:
        db.event(c, jid, 'receipt', {'step': 'start', 'resume': meta.get('resume')})
    return show(jid)


def add_fields(c, jid, items):
    """items: [{label, value, source?, type?}]. Same label again replaces the earlier value (a corrected field)."""
    d = receipt_dir(jid)
    if not (d / 'receipt.json').exists():
        start(c, jid)
    fields = _read(d / 'fields.json', [])
    pos = {f['label'].strip().lower(): i for i, f in enumerate(fields)}
    for it in items:
        label = str(it.get('label') or '').strip()
        if not label:
            raise ValueError('field label is empty')
        src = (it.get('source') or 'other').lower()
        if src not in SOURCES:
            raise ValueError(f'source must be one of {SOURCES}')
        rec = {'label': label, 'value': it.get('value'), 'source': src, 'ts': db.now()}
        if it.get('type'):
            rec['type'] = it['type']
        if is_secret(label, it.get('type')):
            rec['value'], rec['redacted'] = REDACTED, True
        k = label.lower()
        if k in pos:
            fields[pos[k]] = rec
        else:
            pos[k] = len(fields); fields.append(rec)
    _write(d / 'fields.json', fields)
    return {'ok': True, 'fields': len(fields), 'redacted': sum(1 for f in fields if f.get('redacted'))}


def finish(c, jid, evidence=None, screenshot=None):
    """Called by `jh.py applied` (after_applied). Also works later to backfill from the job row."""
    j = db.get(c, jid)
    d = receipt_dir(jid)
    if not (d / 'receipt.json').exists():
        start(c, jid)
    meta = _read(d / 'receipt.json', {})
    evidence = evidence if evidence is not None else j.get('evidence')
    screenshot = screenshot if screenshot is not None else j.get('screenshot')
    (d / 'confirmation.txt').write_text((evidence or '').strip() + '\n')
    if (cl := _cover_letter(j)):   # written while filling the form
        shutil.copy2(cl, d / f'cover_letter{cl.suffix}')
        meta['cover_letter'] = f'cover_letter{cl.suffix}'
    meta['confirmation'] = 'confirmation.txt'
    if screenshot:
        meta['screenshot_path'] = screenshot
        sp = Path(screenshot).expanduser()
        sp = sp if sp.is_absolute() else paths.home() / sp
        if sp.is_file() and sp.resolve() != (d / f'screenshot{sp.suffix}').resolve():
            shutil.copy2(sp, d / f'screenshot{sp.suffix}')
            meta['screenshot'] = f'screenshot{sp.suffix}'
    # Questions logged with `jh.py question` for this job count as fields sent, if not logged as fields already.
    fields = _read(d / 'fields.json', [])
    have = {f['label'].strip().lower() for f in fields}
    extra = [{'label': r['question'], 'value': r['answer'], 'source': r['source'] if r['source'] in SOURCES else 'other',
              'type': r['field_type']} for r in c.execute(
        "SELECT question,answer,source,field_type FROM questions WHERE job_id=? AND source<>'needs_you' ORDER BY id", (jid,))
        if r['question'].strip().lower() not in have]
    if extra:
        add_fields(c, jid, extra)
    meta.update(status='complete', finished_at=db.now(), applied_at=j.get('applied_at'))
    _write(d / 'receipt.json', meta)
    db.event(c, jid, 'receipt', {'step': 'finish', 'fields': len(_read(d / 'fields.json', []))})
    return show(jid)


def show(jid, urls=False):
    d = receipt_dir(jid)
    if not (d / 'receipt.json').exists():
        raise KeyError(f'receipt for {jid}')
    meta = _read(d / 'receipt.json', {})
    files = {k: _rel(d / meta[k]) for k in ('resume', 'cover_letter', 'confirmation', 'screenshot') if meta.get(k)}
    files.update(job=_rel(d / 'job.json'), fields=_rel(d / 'fields.json'))
    res = {**meta, 'dir': _rel(d), 'job': _read(d / 'job.json'), 'fields': _read(d / 'fields.json', []),
           'confirmation_text': (d / 'confirmation.txt').read_text().strip() if (d / 'confirmation.txt').exists() else None,
           'files': files}
    if urls:
        res['urls'] = {k: _url(v) for k, v in files.items()}
    return res


# ---------------------------------------------------------------- platform health

def record(c, platform, kind, detail=None, ts=None):
    if kind not in KINDS:
        raise ValueError(f'kind must be one of {KINDS}')
    g = group(platform)
    if not g:
        raise ValueError('platform is empty')
    c.execute('INSERT INTO platform_events(platform,ts,kind,detail) VALUES(?,?,?,?)',
              (g, _iso(ts) if isinstance(ts, dt.datetime) else (ts or db.now()), kind, detail))
    return g


def _first_applied(c, g):
    first = None
    for r in c.execute("SELECT platform, applied_at FROM jobs WHERE applied_at IS NOT NULL"):
        if rules.platform_group(r[0]) == g:
            try:
                t = _ts(r[1])
            except ValueError:
                continue
            first = t if first is None or t < first else first
    return first


def _applied_today(c, g, now):
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    n = 0
    for r in c.execute("SELECT platform, COALESCE(applied_at, updated_at) FROM jobs WHERE status IN ('applied','applying')"):
        try:
            if rules.platform_group(r[0]) == g and start <= _ts(r[1]) <= now:
                n += 1
        except ValueError:
            pass
    return n


def _next_midnight(t):
    t = t.astimezone()
    return (t + dt.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)


def status(c, platform, prof=None, now=None):
    """Health of one platform group: status ok | ramping | cooling_down | paused | needs_login."""
    p = prof if prof is not None else rules.profile()
    S, g, now = settings(p), group(platform), (now or _now()).astimezone()
    evs = []
    for r in c.execute('SELECT id,ts,kind,detail FROM platform_events WHERE platform=? ORDER BY id DESC LIMIT 1000', (g,)):
        try:
            t = _ts(r['ts'])
        except ValueError:
            continue
        if t <= now:
            evs.append({'id': r['id'], 't': t, 'kind': r['kind'], 'detail': r['detail']})
    evs.sort(key=lambda e: (e['t'], e['id']))
    last_resume = max((i for i, e in enumerate(evs) if e['kind'] == 'resume'), default=-1)
    sig_kinds = set(S['cooldown_on'])
    sigs = [(i, e) for i, e in enumerate(evs) if e['kind'] in sig_kinds]
    window = dt.timedelta(days=float(S['repeat_window_days']))
    cool_until = pause_until = halve_until = None
    cool_ev = pause_ev = None
    for i, e in sigs:
        n = sum(1 for _, s in sigs if e['t'] - window < s['t'] <= e['t'])
        if n >= int(S['repeat_signals']):
            h = e['t'] + dt.timedelta(days=float(S['repeat_cap_days']))
            halve_until = max(halve_until, h) if halve_until else h
            if i > last_resume:
                pu = e['t'] + dt.timedelta(hours=float(S['repeat_pause_hours']))
                if not pause_until or pu > pause_until:
                    pause_until, pause_ev = pu, e
        if i > last_resume:
            cu = _next_midnight(e['t'])
            if not cool_until or cu > cool_until:
                cool_until, cool_ev = cu, e
    blocks = []
    lw = max((i for i, e in enumerate(evs) if e['kind'] == 'login_wall'), default=-1)
    ok = max((i for i, e in enumerate(evs) if e['kind'] in ('ok_session', 'resume')), default=-1)
    if lw > ok:
        e = evs[lw]
        blocks.append({'status': 'needs_login', 'until': None,
                       'reason': f"login wall at {_iso(e['t'])}" + (f": {e['detail']}" if e['detail'] else '') +
                                 '; sign in, then record ok_session (or Resume on the dashboard)'})
    if pause_until and pause_until > now:
        blocks.append({'status': 'paused', 'until': _iso(pause_until),
                       'reason': f"{S['repeat_signals']} warning signals within {S['repeat_window_days']} days "
                                 f"(last: {pause_ev['kind']}" + (f" - {pause_ev['detail']}" if pause_ev['detail'] else '') + ')'})
    if cool_until and cool_until > now:
        blocks.append({'status': 'cooling_down', 'until': _iso(cool_until),
                       'reason': f"{cool_ev['kind']} at {_iso(cool_ev['t'])}" + (f": {cool_ev['detail']}" if cool_ev['detail'] else '')})
    # Caps
    base = int(((p.get('caps') or {}).get('per_platform_per_day') or {}).get(g, 5))
    cap, notes = base, []
    first = _first_applied(c, g)
    ramp_day = ((now.date() - first.date()).days + 1) if first else 1
    R = S['trust_ramp'] or {}
    steps = R.get(g) or R.get('default') or []
    ramp_cap = None
    if R.get('enabled', True) and g not in (R.get('exempt') or []) and steps:
        ramp_cap = next((int(n) for day, n in sorted(steps) if ramp_day <= int(day)), None)
        if ramp_cap is not None and ramp_cap < cap:
            cap = ramp_cap
            notes.append(f'trust ramp day {ramp_day}: {ramp_cap}/day until day {int(sorted(steps)[-1][0])}')
    if halve_until and halve_until > now:
        cap = max(1, math.floor(cap * float(S['repeat_cap_factor'])))
        notes.append(f"cap x{S['repeat_cap_factor']} until {_iso(halve_until)} after repeated warnings")
    applied = _applied_today(c, g, now)
    order = ['needs_login', 'paused', 'cooling_down']
    blocks.sort(key=lambda b: order.index(b['status']))
    st = blocks[0]['status'] if blocks else ('ramping' if ramp_cap is not None and ramp_cap < base else 'ok')
    last = evs[-1] if evs else None
    return {'platform': g, 'status': st, 'blocked': bool(blocks),
            'until': blocks[0]['until'] if blocks else None,
            'reason': blocks[0]['reason'] if blocks else ('; '.join(notes) or None),
            'blocks': blocks, 'cap_today': 0 if blocks else cap, 'cap': cap, 'configured_cap': base,
            'applied_today': applied, 'left_today': 0 if blocks else max(0, cap - applied),
            'ramp_day': ramp_day if first else None, 'first_applied': _iso(first),
            'cap_halved_until': _iso(halve_until) if halve_until and halve_until > now else None, 'notes': notes,
            'last_event': {'ts': _iso(last['t']), 'kind': last['kind'], 'detail': last['detail']} if last else None}


def platforms(c, prof=None):
    p = prof if prof is not None else rules.profile()
    names = list(((p.get('caps') or {}).get('per_platform_per_day') or {}))
    names += [r[0] for r in c.execute('SELECT DISTINCT platform FROM platform_events')]
    return list(dict.fromkeys(group(n) for n in names))


def overview(c, prof=None, now=None):
    p = prof if prof is not None else rules.profile()
    return {g: status(c, g, p, now) for g in platforms(c, p)}


DAILY_OPEN_HOURS = 6    # a daily run that never reached run-end stops counting after this


def daily_may_submit(p=None):
    """The user's standing yes for the daily run (profile.yaml applying.daily_run_submits: true). Off unless it is exactly true."""
    a = (p or rules.profile()).get('applying')
    return isinstance(a, dict) and a.get('daily_run_submits') is True


def unattended(c=None):
    """Why this session may not submit anything (nobody is here to approve), or None.
    Set JOB_HUNT_UNATTENDED=1 in scheduled jobs; `claude -p` runs and an open daily run are recognised by themselves.
    Only an open daily run can be allowed to submit (daily_may_submit); the first two always refuse."""
    if os.environ.get('JOB_HUNT_UNATTENDED', '').strip().lower() not in ('', '0', 'false', 'no'):
        return 'this is an unattended run (JOB_HUNT_UNATTENDED): it prepares the queue and never submits'
    if os.environ.get('CLAUDE_CODE_ENTRYPOINT') == 'sdk-cli':
        return 'this is a headless `claude -p` run: it prepares the queue and never submits'
    if c is not None:
        r = c.execute("SELECT id, kind, started FROM runs WHERE finished IS NULL AND kind<>'apply' ORDER BY id DESC LIMIT 1").fetchone()
        try:
            if r and _now() - _ts(r['started']) < dt.timedelta(hours=DAILY_OPEN_HOURS) and not (
                    r['kind'] == 'daily' and daily_may_submit()):
                return (f"the {r['kind']} run {r['id']} is still open and never submits; if it is over, close it: "
                        f"run-end {r['id']} '{{}}'")
        except ValueError:
            pass
    return None


def submit_refusal(c, approved):
    """Reasons to refuse a submit before any other check: nobody here, or no explicit yes for this job."""
    why = []
    if (u := unattended(c)):
        why.append(u)
    if not approved:
        why.append('not approved: show the job to the user, and pass --approved only after they said yes to it in this conversation')
    return why


def _sent_before(c, j):
    """The same posting already applied to under another id (found on a second board, or added by hand)."""
    link = (j.get('apply_url') or '').split('?')[0].rstrip('/')
    for r in c.execute("SELECT id, title, company, location, platform, apply_url, applied_at, dedup_key FROM jobs "
                       "WHERE status IN ('applied','applying') AND id<>?", (j['id'],)):
        same = r['dedup_key'] and r['dedup_key'] == j.get('dedup_key') and db.norm(r['title']) == db.norm(j['title'])
        if same or (len(link) > 25 and link == (r['apply_url'] or '').split('?')[0].rstrip('/') and db.norm(r['title']) == db.norm(j['title'])):
            return f"already applied to this job on {r['platform']} ({r['id']}, {str(r['applied_at'] or 'in progress')[:10]})"
    return None


def gate_check(c, j, prof=None):
    """Called by rules.gate. Returns a list of reasons to refuse the submit (empty = fine)."""
    if (dup := _sent_before(c, j)):
        return [dup, *_platform_check(c, j, prof)]
    return _platform_check(c, j, prof)


def _platform_check(c, j, prof=None):
    s = status(c, j['platform'], prof)
    g = s['platform']
    if s['blocked']:
        return [f"{g} {s['status']}" + (f" until {s['until']}" if s['until'] else '') + f": {s['reason']}"]
    if s['cap'] < s['configured_cap'] and s['applied_today'] >= s['cap']:
        return [f"{g} {s['status']} cap reached ({s['applied_today']}/{s['cap']}): {s['reason']}"]
    return []


# ---------------------------------------------------------------- hooks called by jh.py

def after_gate(c, jid):
    r = start(c, jid)
    return {'receipt': {'dir': r['dir'], 'resume': r['files'].get('resume'), 'status': r['status']}}


def after_applied(c, jid, evidence=None, screenshot=None):
    r = finish(c, jid, evidence, screenshot)
    return {'receipt': {'dir': r['dir'], 'fields': len(r['fields']), 'status': r['status']}}


def queue_info(c):
    stuck = [dict(r) for r in c.execute("SELECT id, title, company, platform, url, apply_url, updated_at AS started_at FROM jobs "
                                        "WHERE status='applying' ORDER BY updated_at")]
    return {**({'interrupted': stuck} if stuck else {}),   # started and never finished: check the site before trying again
            'platform_health': {g: {k: s[k] for k in ('status', 'until', 'reason', 'cap_today', 'applied_today', 'left_today')}
                                for g, s in overview(c).items()}}


# ---------------------------------------------------------------- commands

def _err(msg):
    return {'ok': False, 'error': msg}, 1


def cmd_receipt_start(a):
    args, opt = _opts(a)
    if not args:
        return _err('usage: receipt-start <id> [--fresh]')
    with db.connect() as c:
        return start(c, args[0], fresh=bool(opt.get('fresh')))


def cmd_receipt_field(a):
    args, opt = _opts(a)
    if not args:
        return _err("usage: receipt-field <id> '<label>' '<value>' [--source S] [--type T]  |  receipt-field <id> --json '[...]'")
    if opt.get('json'):
        items = json.loads(opt['json'])
        items = items if isinstance(items, list) else [items]
    elif len(args) >= 3:
        items = [{'label': args[1], 'value': args[2], 'source': opt.get('source'), 'type': opt.get('type')}]
    else:
        return _err('give a label and a value, or --json')
    try:
        with db.connect() as c:
            return add_fields(c, args[0], items)
    except ValueError as ex:
        return _err(str(ex))


def cmd_receipt_finish(a):
    args, _ = _opts(a)
    if not args:
        return _err("usage: receipt-finish <id> ['<confirmation text>'] [screenshot]")
    with db.connect() as c:
        return finish(c, args[0], args[1] if len(args) > 1 else None, args[2] if len(args) > 2 else None)


def cmd_receipt(a):
    if not a:
        return _err('usage: receipt <id>')
    try:
        return show(a[0])
    except KeyError:
        return _err(f'no receipt for {a[0]}')


def cmd_health_event(a):
    if len(a) < 2:
        return _err(f"usage: health-event <platform> <{'|'.join(KINDS)}> ['detail']")
    try:
        with db.connect() as c:
            g = record(c, a[0], a[1], a[2] if len(a) > 2 else None)
            return {'ok': True, **status(c, g)}
    except ValueError as ex:
        return _err(str(ex))


def cmd_health(a):
    with db.connect() as c:
        if a:
            s = status(c, a[0])
            s['events'] = [dict(r) for r in c.execute(
                'SELECT ts,kind,detail FROM platform_events WHERE platform=? ORDER BY id DESC LIMIT 20', (s['platform'],))]
            return s
        return overview(c)


def resume_platform(platform, all_pauses=False, note=None):
    with db.connect() as c:
        g = record(c, platform, 'resume' if all_pauses else 'ok_session', note or 'resumed by the user')
        return {'ok': True, **status(c, g)}


def cmd_health_resume(a):
    args, opt = _opts(a)
    if not args:
        return _err('usage: health-resume <platform> [--all]')
    return resume_platform(args[0], bool(opt.get('all')))


COMMANDS = {
    'receipt-start': (cmd_receipt_start, 'receipt-start <id> [--fresh]      snapshot the job + copy the resume (gate does it too)'),
    'receipt-field': (cmd_receipt_field, "receipt-field <id> '<label>' '<value>' [--source bank|learned|drafted|facts] [--type T]  "
                                         "(or --json '[{label,value,source}]')"),
    'receipt-finish': (cmd_receipt_finish, "receipt-finish <id> ['<confirmation>'] [screenshot]   (applied does it)"),
    'receipt': (cmd_receipt, 'receipt <id>                       what was sent for this application'),
    'health-event': (cmd_health_event, "health-event <platform> <captcha|verification|rate_limit|easy_apply_limit|login_wall|"
                                       "warning|error|ok_session> ['detail']"),
    'health': (cmd_health, 'health [platform]                  ok | ramping | cooling_down | paused | needs_login, cap today'),
    'health-resume': (cmd_health_resume, 'health-resume <platform> [--all]   user signed in again (--all: also clear pauses)'),
}


def _route_receipt(params, body, id):
    return show(id, urls=True)


def _route_health(params, body):
    with db.connect() as c:
        return overview(c)


def _route_resume(params, body, platform):
    return resume_platform(platform, bool((body or {}).get('all')), (body or {}).get('note'))


ROUTES = [
    ('GET', r'^/api/job/(?P<id>[^/]+)/receipt$', _route_receipt),
    ('GET', r'^/api/receipt/(?P<id>[^/]+)$', _route_receipt),
    ('GET', r'^/api/health$', _route_health),
    ('POST', r'^/api/health/(?P<platform>[^/]+)/resume$', _route_resume),
]
