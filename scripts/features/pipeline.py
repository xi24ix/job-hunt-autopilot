"""Interview pipeline you move by hand (no email connection needed).

Stages, in board order:
  applied -> screening -> interview -> final -> offer -> accepted
  closed:   rejected | withdrawn | ghosted
`ghosted` is only ever suggested (no reply after `pipeline.ghost_after_days` in profile.yaml, default 30), never set
automatically.

The older `outcome` field keeps working both ways:
  * moving a stage sets the matching outcome (applied/ghosted -> no_response, screening -> assessment,
    interview/final -> interview, offer/accepted -> offer, rejected -> rejected; withdrawn leaves it alone), so stats
    and the follow-up / interview-prep hooks see the change;
  * a job whose outcome was recorded later than its stage (`jh.py outcome`, the dashboard's outcome action) shows the
    stage that outcome means (no_response/received -> applied, assessment -> screening, interview, offer, rejected).
Every stage change logs an event `stage` {from, to, note}. Moving a job straight back within a day (the dashboard's Undo,
or a wrong click corrected) is an undo: the old stage date, outcome and next step come back, so "days in stage" and the
no-reply suggestion count as if the move never happened. When the outcome changes, or the job moves into `interview`,
the features' `after_outcome(job_id, outcome)` hooks run (after commit).

Interviews (table `interviews`): one row per round: kind phone|video|onsite|take_home|other, at (ISO date/time),
with_whom, notes, result pending|passed|failed|cancelled. The earliest upcoming pending interview becomes the job's
next_step / next_step_at unless you set those yourself.
"""
import datetime as dt, json, re, urllib.parse

import db

STAGES = ['applied', 'screening', 'interview', 'final', 'offer', 'accepted']
CLOSED = ['rejected', 'withdrawn', 'ghosted']
ALL = STAGES + CLOSED
STAGE_LABELS = {'applied': 'Applied', 'screening': 'Screening', 'interview': 'Interview', 'final': 'Final round',
                'offer': 'Offer', 'accepted': 'Accepted', 'rejected': 'Rejected', 'withdrawn': 'Withdrawn',
                'ghosted': 'Ghosted'}
ALIASES = {'screen': 'screening', 'phone_screen': 'screening', 'recruiter_screen': 'screening', 'interviewing': 'interview',
           'interviews': 'interview', 'final_round': 'final', 'finals': 'final', 'offered': 'offer', 'accept': 'accepted',
           'hired': 'accepted', 'reject': 'rejected', 'withdraw': 'withdrawn', 'withdrew': 'withdrawn', 'ghost': 'ghosted',
           'no_reply': 'ghosted'}
KINDS = ['phone', 'video', 'onsite', 'take_home', 'other']
KIND_LABELS = {'phone': 'Phone', 'video': 'Video', 'onsite': 'Onsite', 'take_home': 'Take-home', 'other': 'Other'}
RESULTS = ['pending', 'passed', 'failed', 'cancelled']
# outcome -> stage it means (for jobs whose outcome was set without a stage)
OUTCOME_TO_STAGE = {'no_response': 'applied', 'received': 'applied', 'assessment': 'screening', 'interview': 'interview',
                    'offer': 'offer', 'rejected': 'rejected'}
# stage -> outcomes that agree with it (first = the one set when the current outcome doesn't agree); None = leave as is
STAGE_OUTCOMES = {'applied': ('no_response', 'received'), 'screening': ('assessment',), 'interview': ('interview',),
                  'final': ('interview',), 'offer': ('offer',), 'accepted': ('offer',), 'rejected': ('rejected',),
                  'withdrawn': None, 'ghosted': ('no_response', 'received')}
GHOST_DAYS = 30
UNDO_HOURS = 24          # moving back to where the last move came from, this soon after it, undoes that move

SCHEMA = '''
CREATE TABLE IF NOT EXISTS interviews(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id TEXT NOT NULL,
  round INTEGER,
  kind TEXT NOT NULL DEFAULT 'other',      -- phone | video | onsite | take_home | other
  at TEXT,                                 -- ISO date or date/time (local offset)
  with_whom TEXT,
  notes TEXT,
  result TEXT NOT NULL DEFAULT 'pending',  -- pending | passed | failed | cancelled
  created_at TEXT NOT NULL,
  updated_at TEXT
);
CREATE INDEX IF NOT EXISTS interviews_job ON interviews(job_id, at);
'''
COLUMNS = {'jobs': {'stage': 'TEXT',           # pipeline stage (see STAGES / CLOSED)
                    'stage_at': 'TEXT',
                    'next_step': 'TEXT',       # free text: "Panel interview", "Send references"
                    'next_step_at': 'TEXT',    # date/time of the next interview or deadline
                    'contact': 'TEXT'}}        # recruiter / interviewer name, free text


# ---------- helpers ----------

def _now():
    return dt.datetime.now().astimezone()


def norm_stage(s):
    k = re.sub(r'[\s-]+', '_', str(s or '').strip().lower())
    k = ALIASES.get(k, k)
    if k not in ALL:
        raise ValueError(f"unknown stage {s!r}; use one of {', '.join(ALL)}")
    return k


def norm_at(s):
    """Validate an ISO date (2026-12-20) or date/time (2026-12-20T10:00, with or without offset). Returns it normalized."""
    if s is None or str(s).strip() == '':
        return None
    t = str(s).strip()
    if t.endswith('Z'):
        t = t[:-1] + '+00:00'
    try:
        if len(t) == 10:
            return dt.date.fromisoformat(t).isoformat()
        d = dt.datetime.fromisoformat(t.replace(' ', 'T', 1))
    except ValueError:
        raise ValueError(f'bad date/time {s!r}; use ISO like 2026-12-20 or 2026-12-20T10:00') from None
    return (d if d.tzinfo else d.astimezone()).isoformat(timespec='seconds')


def parse_at(s, end_of_day=False):
    """ISO date or date/time -> aware datetime (a bare date is midnight, or 23:59 with end_of_day). None if unparseable."""
    if not s:
        return None
    try:
        t = str(s).strip()
        if len(t) == 10:
            d = dt.datetime.combine(dt.date.fromisoformat(t), dt.time(23, 59) if end_of_day else dt.time(0, 0))
        else:
            d = dt.datetime.fromisoformat(t.replace('Z', '+00:00').replace(' ', 'T', 1))
        return d if d.tzinfo else d.astimezone()
    except ValueError:
        return None


def _days(since, now=None):
    d = parse_at(since)
    return max(((now or _now()) - d).days, 0) if d else None


def _url(rel):
    return '/files/' + urllib.parse.quote(rel) if rel else None


def ghost_days():
    try:
        import rules
        v = ((rules.profile() or {}).get('pipeline') or {}).get('ghost_after_days')
        return int(v) if v else GHOST_DAYS
    except Exception:
        return GHOST_DAYS


def effective(j):
    """(stage, since) for a job row: the stored stage, unless an outcome recorded later means something else."""
    st, sa, oc, oa = j.get('stage'), j.get('stage_at'), j.get('outcome'), j.get('outcome_at')
    if st and (not oa or not sa or (parse_at(sa) or _now()) >= (parse_at(oa) or _now()) or oc in (STAGE_OUTCOMES.get(st) or ())):
        return st, sa or j.get('applied_at')
    if oc in OUTCOME_TO_STAGE:
        s = OUTCOME_TO_STAGE[oc]
        return s, (oa if s != 'applied' else j.get('applied_at')) or oa
    if st:
        return st, sa
    return ('applied', j.get('applied_at')) if j.get('status') == 'applied' else (None, None)


# ---------- stage moves ----------

def _undoes(c, jid, j, prev, stage):
    """The stored state before the last move, when moving prev -> stage simply takes that move back; else None."""
    moves = []                           # moves that still stand: an undo takes the one before it off the list
    for r in c.execute("SELECT ts, detail FROM events WHERE job_id=? AND kind='stage' ORDER BY id", (jid,)):
        try:
            d = json.loads(r['detail'] or '{}')
        except ValueError:
            d = {}
        if d.get('undo'):
            moves = moves[:-1]
        else:
            moves.append((r['ts'], d))
    ts, d = moves[-1] if moves else (None, {})
    if 'was' not in d or (d.get('from'), d.get('to')) != (stage, prev):
        return None
    if j.get('stage') != prev or _now() - parse_at(ts) > dt.timedelta(hours=UNDO_HOURS):
        return None
    if j.get('outcome') != d['was'].get('outcome') and j.get('outcome') != d.get('outcome'):
        return None                      # an outcome was recorded since: that is news, not an undo
    return d['was']


def _after_change(jid, outcome):
    import features   # e.g. follow-ups (thank-you note), interview prep pack
    return features.after_outcome(jid, outcome)


def set_stage(jid, stage, note=None, next_step=None, next_step_at=None, contact=None):
    """Move a job to a stage. Sets the matching outcome, logs a `stage` event, runs after_outcome hooks after commit."""
    stage = norm_stage(stage)
    with db.connect() as c:
        j = db.get(c, jid)
        prev, since = effective(j)
        fields = {}
        if next_step is not None:
            fields['next_step'] = next_step.strip() or None
        if next_step_at is not None:
            fields['next_step_at'] = norm_at(next_step_at)
        if contact is not None:
            fields['contact'] = contact.strip() or None
        if prev == stage:
            if fields:
                db.set_fields(c, jid, **fields)
            return {'ok': True, 'id': jid, 'stage': stage, 'unchanged': True}
        t = db.now()
        was = _undoes(c, jid, j, prev, stage)
        if was is not None:
            for k in ('next_step', 'next_step_at'):
                if k not in fields and not j.get(k) and was.get(k):
                    fields[k] = was[k]
            c.execute('UPDATE jobs SET outcome=?, outcome_at=? WHERE id=?', (was.get('outcome'), was.get('outcome_at'), jid))
            db.set_fields(c, jid, stage=stage, stage_at=was.get('since') or t, **fields)
            db.event(c, jid, 'stage', {'from': prev, 'to': stage, 'undo': True, **({'note': note} if note else {})})
            _refresh_next(c, jid)
    if was is not None:
        hooks = _after_change(jid, was.get('outcome') or 'no_response') if was.get('outcome') != j.get('outcome') else _followups(jid)
        return {'ok': True, 'id': jid, 'from': prev, 'stage': stage, 'outcome': was.get('outcome'), 'undone': True,
                **({'hooks': hooks} if hooks else {})}
    with db.connect() as c:
        fields.update(stage=stage, stage_at=t)
        if stage in CLOSED and next_step_at is None:
            fields.update(next_step=fields.get('next_step'), next_step_at=None)
        ok_outcomes = STAGE_OUTCOMES[stage]
        new_outcome = None
        if ok_outcomes and j.get('outcome') not in ok_outcomes:
            new_outcome = ok_outcomes[0]
            fields.update(outcome=new_outcome, outcome_at=t)
        db.set_fields(c, jid, **fields)
        db.event(c, jid, 'stage', {'from': prev, 'to': stage, **({'note': note} if note else {}),
                                   **({'outcome': new_outcome} if new_outcome else {}),
                                   'was': {'since': since, **{k: j.get(k) for k in ('outcome', 'outcome_at', 'next_step',
                                                                                    'next_step_at') if j.get(k)}}})
        status = j['status']
    res = {'ok': True, 'id': jid, 'from': prev, 'stage': stage, 'outcome': new_outcome or j.get('outcome')}
    if status != 'applied':
        res['note'] = f'job status is {status}, not applied; it still shows on the board'
    if new_outcome or (stage == 'interview' and prev != 'interview'):
        hooks = _after_change(jid, new_outcome or 'interview')
    else:
        hooks = _followups(jid)          # e.g. withdrawn keeps the outcome, but its reminders must stop
    if hooks:
        res['hooks'] = hooks
    return res


def _followups(jid):
    """Re-plan this job's follow-ups after a change that is not an outcome. Never breaks the change itself."""
    try:
        from features import followups
        r = followups.refresh(jid)
        return {'followups': r} if r.get('created') or r.get('dismissed') else None
    except Exception as ex:
        return {'followups': {'error': f'{type(ex).__name__}: {ex}'}}


def set_next(jid, next_step=None, next_step_at=None, contact=None):
    fields = {}
    if next_step is not None:
        fields['next_step'] = str(next_step).strip() or None
    if next_step_at is not None:
        fields['next_step_at'] = norm_at(next_step_at)
    if contact is not None:
        fields['contact'] = str(contact).strip() or None
    if not fields:
        raise ValueError('nothing to change: give next_step, next_step_at or contact')
    with db.connect() as c:
        db.set_fields(c, jid, **fields)
        j = db.get(c, jid)
    return {'ok': True, 'id': jid, **{k: j[k] for k in ('next_step', 'next_step_at', 'contact')}}


# ---------- interviews ----------

def _irow(r):
    d = dict(r)
    d['label'] = f"Round {d['round']}: {KIND_LABELS.get(d['kind'], d['kind'])}" if d.get('round') else KIND_LABELS.get(d['kind'])
    return d


def _check_interview(f):
    if 'kind' in f:
        f['kind'] = (f['kind'] or 'other').strip().lower().replace('-', '_').replace(' ', '_')
        if f['kind'] == 'takehome':
            f['kind'] = 'take_home'
        if f['kind'] not in KINDS:
            raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    if 'result' in f:
        f['result'] = (f['result'] or 'pending').strip().lower()
        if f['result'] not in RESULTS:
            raise ValueError(f"result must be one of {', '.join(RESULTS)}")
    if 'at' in f:
        f['at'] = norm_at(f['at'])
    if 'round' in f and f['round'] not in (None, ''):
        try:
            f['round'] = int(f['round'])
        except (TypeError, ValueError):
            raise ValueError('round must be a number') from None
        if f['round'] < 1:
            raise ValueError('round must be 1 or more')
    for k in ('with_whom', 'notes'):
        if k in f and f[k] is not None:
            f[k] = str(f[k]).strip() or None
    return f


def _refresh_next(c, jid, old_at=None):
    """The earliest upcoming pending interview becomes next_step/next_step_at, unless the user set another next step.
    old_at: the date an interview just moved away from."""
    j = db.get(c, jid)
    rows = [dict(r) for r in c.execute("SELECT * FROM interviews WHERE job_id=? AND result='pending'", (jid,))]
    now = _now()
    up = sorted((r for r in rows if (p := parse_at(r['at'], end_of_day=True)) and p >= now), key=lambda r: parse_at(r['at']))
    ours = {r['at'] for r in c.execute('SELECT at FROM interviews WHERE job_id=?', (jid,)) if r['at']} | ({old_at} if old_at else set())
    manual = j.get('next_step_at') and j['next_step_at'] not in ours and (parse_at(j['next_step_at'], True) or now) >= now
    if manual:
        return
    if up:
        r = up[0]
        text = f"{KIND_LABELS.get(r['kind'], r['kind'])} interview" + (f" (round {r['round']})" if r['round'] else '') + \
            (f" with {r['with_whom']}" if r['with_whom'] else '')
        if (j.get('next_step'), j.get('next_step_at')) != (text, r['at']):
            db.set_fields(c, jid, next_step=text, next_step_at=r['at'])
    elif j.get('next_step_at') in ours:
        db.set_fields(c, jid, next_step=None, next_step_at=None)


def add_interview(jid, at, kind='other', with_whom=None, round=None, notes=None, result='pending'):
    if not at:
        raise ValueError('at is required (ISO date/time of the interview)')
    f = _check_interview({'at': at, 'kind': kind, 'with_whom': with_whom, 'round': round, 'notes': notes, 'result': result})
    with db.connect() as c:
        j = db.get(c, jid)
        if not f.get('round'):
            f['round'] = (c.execute('SELECT COALESCE(MAX(round),0) FROM interviews WHERE job_id=?', (jid,)).fetchone()[0] or 0) + 1
        t = db.now()
        iid = c.execute('INSERT INTO interviews(job_id,round,kind,at,with_whom,notes,result,created_at,updated_at) '
                        'VALUES(?,?,?,?,?,?,?,?,?)', (jid, f['round'], f['kind'], f['at'], f['with_whom'], f['notes'],
                                                      f['result'], t, t)).lastrowid
        db.event(c, jid, 'interview', {'action': 'added', 'interview_id': iid, 'round': f['round'], 'kind': f['kind'],
                                       'at': f['at']})
        _refresh_next(c, jid)
        row = _irow(c.execute('SELECT * FROM interviews WHERE id=?', (iid,)).fetchone())
        stage, _ = effective(j)
    _followups(jid)
    res = {'ok': True, 'interview': row}
    if stage in ('applied', 'screening', None):
        res['suggested_stage'] = 'interview' if f['kind'] in ('video', 'onsite', 'take_home') or stage == 'screening' else 'screening'
    return res


def update_interview(iid, **kw):
    f = {k: v for k, v in kw.items() if k in ('at', 'kind', 'with_whom', 'round', 'notes', 'result') and v is not None}
    if not f:
        raise ValueError('nothing to change: give at, kind, with, round, notes or result')
    if 'at' in f and not f['at']:
        raise ValueError('at cannot be empty')
    f = _check_interview(f)
    with db.connect() as c:
        r = c.execute('SELECT * FROM interviews WHERE id=?', (int(iid),)).fetchone()
        if not r:
            raise KeyError(f'interview {iid}')
        f['updated_at'] = db.now()
        c.execute(f"UPDATE interviews SET {','.join(f'{k}=?' for k in f)} WHERE id=?", (*f.values(), int(iid)))
        db.event(c, r['job_id'], 'interview', {'action': 'updated', 'interview_id': int(iid),
                                               **{k: v for k, v in f.items() if k in ('at', 'kind', 'result', 'round')}})
        _refresh_next(c, r['job_id'], r['at'])
        row = _irow(c.execute('SELECT * FROM interviews WHERE id=?', (int(iid),)).fetchone())
    _followups(r['job_id'])
    return {'ok': True, 'interview': row}


def delete_interview(iid):
    with db.connect() as c:
        r = c.execute('SELECT * FROM interviews WHERE id=?', (int(iid),)).fetchone()
        if not r:
            raise KeyError(f'interview {iid}')
        c.execute('DELETE FROM interviews WHERE id=?', (int(iid),))
        db.event(c, r['job_id'], 'interview', {'action': 'deleted', 'interview_id': int(iid), 'round': r['round']})
        j = db.get(c, r['job_id'])
        if j.get('next_step_at') and j['next_step_at'] == r['at']:
            db.set_fields(c, r['job_id'], next_step=None, next_step_at=None)
        _refresh_next(c, r['job_id'])
    _followups(r['job_id'])
    return {'ok': True, 'deleted': int(iid)}


def interviews(jid):
    with db.connect() as c:
        j = db.get(c, jid)
        rows = [_irow(r) for r in c.execute('SELECT * FROM interviews WHERE job_id=? ORDER BY COALESCE(at,created_at), id', (jid,))]
    stage, since = effective(j)
    return {'job_id': jid, 'title': j['title'], 'company': j['company'], 'stage': stage, 'stage_at': since,
            'next_step': j.get('next_step'), 'next_step_at': j.get('next_step_at'), 'contact': j.get('contact'),
            'interviews': rows}


# ---------- board ----------

def board(q=None, ghost_after=None):
    """Columns in stage order with their jobs. Includes applied jobs and any job given a stage by hand."""
    ghost_after = int(ghost_after) if ghost_after else ghost_days()
    now = _now()
    with db.connect() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT id,title,company,platform,location,url,status,applied_at,outcome,outcome_at,fit_score,resume_path,"
            "stage,stage_at,next_step,next_step_at,contact FROM jobs WHERE status='applied' OR stage IS NOT NULL")]
        counts = {r[0]: r[1] for r in c.execute("SELECT job_id, COUNT(*) FROM interviews WHERE result<>'cancelled' GROUP BY job_id")}
        pending = {r[0] for r in c.execute("SELECT DISTINCT job_id FROM interviews WHERE result='pending'")}
    if q:
        ql = q.lower()
        rows = [r for r in rows if ql in (r['title'] or '').lower() or ql in (r['company'] or '').lower()]
    cols = {s: [] for s in ALL}
    suggest = []
    for r in rows:
        stage, since = effective(r)
        if stage not in cols:
            continue
        item = {'id': r['id'], 'title': r['title'], 'company': r['company'], 'platform': r['platform'],
                'location': r['location'], 'url': r['url'], 'status': r['status'], 'applied_at': r['applied_at'],
                'stage': stage, 'stage_at': since, 'days_in_stage': _days(since, now), 'outcome': r['outcome'],
                'next_step': r['next_step'], 'next_step_at': r['next_step_at'], 'contact': r['contact'],
                'interviews_count': counts.get(r['id'], 0), 'fit': r['fit_score'], 'resume_url': _url(r['resume_path'])}
        quiet = _days(since or r['applied_at'], now)
        item['suggest_ghosted'] = bool(stage == 'applied' and quiet is not None and quiet >= ghost_after and r['id'] not in pending)
        if item['suggest_ghosted']:
            suggest.append(r['id'])
        cols[stage].append(item)
    far = '9999'
    for s, items in cols.items():
        items.sort(key=lambda x: (x['next_step_at'] or far, -(x['days_in_stage'] or 0), x['id']) if s not in CLOSED
                   else (x['stage_at'] or '', x['id']), reverse=s in CLOSED)
    columns = [{'stage': s, 'label': STAGE_LABELS[s], 'closed': s in CLOSED, 'count': len(cols[s]), 'jobs': cols[s]} for s in ALL]
    return {'columns': columns, 'counts': {s: len(cols[s]) for s in ALL}, 'total': sum(len(v) for v in cols.values()),
            'active': sum(len(cols[s]) for s in STAGES if s != 'accepted'), 'ghost_after_days': ghost_after,
            'suggest_ghosted': suggest, 'stages': STAGES, 'closed_stages': CLOSED, 'labels': STAGE_LABELS, 'kinds': KINDS,
            'results': RESULTS}


# ---------- CLI ----------

def _opts(a):
    args, opt, i = [], {}, 0
    while i < len(a):
        if a[i].startswith('--'):
            opt[a[i][2:]] = a[i + 1] if i + 1 < len(a) else ''; i += 2
        else:
            args.append(a[i]); i += 1
    return args, opt


def _need(args, n, usage):
    if len(args) < n:
        raise ValueError(f'usage: jh.py {usage}')


def _cli(fn):
    def run(a):
        try:
            return fn(a)
        except (ValueError, KeyError) as ex:
            return {'ok': False, 'error': str(ex).strip("'")}, 1
    return run


def _cmd_stage(a):
    args, opt = _opts(a)
    _need(args, 2, "stage <id> <stage> ['note'] [--next 'text'] [--at ISO] [--contact C]")
    return set_stage(args[0], args[1], args[2] if len(args) > 2 else None, opt.get('next'), opt.get('at'), opt.get('contact'))


def _cmd_next(a):
    args, opt = _opts(a)
    _need(args, 1, "next-step <id> ['text'] [--at ISO] [--contact C]")
    return set_next(args[0], args[1] if len(args) > 1 else None, opt.get('at'), opt.get('contact'))


def _cmd_add(a):
    args, opt = _opts(a)
    _need(args, 1, 'interview-add <id> --at ISO --kind K [--with W] [--round N] [--notes T]')
    return add_interview(args[0], opt.get('at'), opt.get('kind') or 'other', opt.get('with'), opt.get('round'), opt.get('notes'))


def _cmd_update(a):
    args, opt = _opts(a)
    _need(args, 1, 'interview-update <iid> [--at ISO] [--kind K] [--with W] [--round N] [--notes T] [--result R]')
    return update_interview(args[0], at=opt.get('at'), kind=opt.get('kind'), with_whom=opt.get('with'),
                            round=opt.get('round'), notes=opt.get('notes'), result=opt.get('result'))


def _cmd_delete(a):
    _need(a, 1, 'interview-delete <iid>')
    return delete_interview(a[0])


def _cmd_interviews(a):
    _need(a, 1, 'interviews <id>')
    return interviews(a[0])


def _cmd_board(a):
    args, opt = _opts(a)
    return board(opt.get('q') or (args[0] if args else None), opt.get('ghost-days'))


COMMANDS = {
    'stage': (_cli(_cmd_stage), "stage <id> <stage> ['note'] [--next 'text'] [--at ISO] [--contact C]   move a job: "
                                + ' | '.join(ALL)),
    'next-step': (_cli(_cmd_next), "next-step <id> ['text'] [--at ISO] [--contact C]   next interview/deadline, recruiter name"),
    'interview-add': (_cli(_cmd_add), 'interview-add <id> --at ISO --kind phone|video|onsite|take_home|other [--with W] '
                                      '[--round N] [--notes T]'),
    'interview-update': (_cli(_cmd_update), 'interview-update <iid> [--at ISO] [--kind K] [--with W] [--round N] [--notes T] '
                                            '[--result pending|passed|failed|cancelled]'),
    'interview-delete': (_cli(_cmd_delete), 'interview-delete <iid>             remove an interview logged by mistake'),
    'interviews': (_cli(_cmd_interviews), 'interviews <id>                    interviews logged for a job'),
    'pipeline': (_cli(_cmd_board), "pipeline [--q 'company or title'] [--ghost-days N]   board grouped by stage, with counts"),
}


# ---------- dashboard routes ----------

def _b(body):
    return body or {}


def _route_stage(params, body, id):
    b = _b(body)
    if not b.get('stage'):
        raise ValueError('stage is required')
    return set_stage(id, b['stage'], b.get('note'), b.get('next_step'), b.get('next_step_at'), b.get('contact'))


def _route_next(params, body, id):
    b = _b(body)
    return set_next(id, b.get('next_step'), b.get('next_step_at'), b.get('contact'))


def _route_add(params, body, id):
    b = _b(body)
    return add_interview(id, b.get('at'), b.get('kind') or 'other', b.get('with_whom', b.get('with')), b.get('round'),
                         b.get('notes'), b.get('result') or 'pending')


def _route_update(params, body, iid):
    b = _b(body)
    return update_interview(iid, at=b.get('at'), kind=b.get('kind'), with_whom=b.get('with_whom', b.get('with')),
                            round=b.get('round'), notes=b.get('notes'), result=b.get('result'))


ROUTES = [
    ('GET', r'^/api/pipeline$', lambda params, body: board(params.get('q'), params.get('ghost_days'))),
    ('POST', r'^/api/job/(?P<id>[^/]+)/stage$', _route_stage),
    ('POST', r'^/api/job/(?P<id>[^/]+)/next-step$', _route_next),
    ('GET', r'^/api/job/(?P<id>[^/]+)/interviews$', lambda params, body, id: interviews(id)),
    ('POST', r'^/api/job/(?P<id>[^/]+)/interviews$', _route_add),
    ('POST', r'^/api/interviews/(?P<iid>\d+)$', _route_update),
    ('POST', r'^/api/interviews/(?P<iid>\d+)/delete$', lambda params, body, iid: delete_interview(iid)),
]
