"""Export any view of your data as Markdown (readable) or JSON (stable, for other tools).

Views: applied, pipeline, jobs, questions, answers, resumes, followups, receipts, insights, activity.
A view whose feature module is not installed (e.g. followups) exports empty rather than failing.

JSON shape (version 1), the same for every view:
  {"view": "applied", "version": 1, "exported_at": "<ISO local>", "filters": {...}, "count": N, "items": [...]}
Items keep the field order listed in FIELDS below; timestamps stay ISO 8601 with offset. Markdown shows dates in
local time ("2026-12-18 14:05"). Job titles, companies, descriptions and form questions come from websites: in Markdown they are
escaped (no HTML, links, images, headings or broken tables); JSON keeps the original text.

Dashboard: GET /api/export?view=<v>&format=md|json[&filters] returns {"__download__": {filename, mime, body}}, which
the server sends as a file attachment. CLI: jh.py export <view> [--format md|json] [--out file] [--<filter> value]
writes <home>/exports/<view>-<YYYY-MM-DD>.<ext> by default.
"""
import datetime as dt, json, re
from pathlib import Path
from urllib.parse import quote

import db, paths

VERSION = 1
VIEWS = ['applied', 'pipeline', 'jobs', 'questions', 'answers', 'resumes', 'followups', 'receipts', 'insights', 'activity']
TITLES = {'applied': 'Applications', 'pipeline': 'Interview pipeline', 'jobs': 'Jobs', 'questions': 'Form questions',
          'answers': 'Answer bank', 'resumes': 'Resume library', 'followups': 'Follow-ups', 'receipts': 'Application receipts',
          'insights': 'Insights', 'activity': 'Activity'}
FORMATS = {'md': 'text/markdown; charset=utf-8', 'json': 'application/json; charset=utf-8'}
FILTERS = {   # documented filter params per view (others are ignored)
    'applied': ['since', 'until', 'platform', 'q', 'stage', 'outcome'],
    'pipeline': ['q', 'stage'],
    'jobs': ['status', 'platform', 'q', 'since', 'until', 'limit'],
    'questions': ['state', 'job', 'q'],
    'answers': [],
    'resumes': ['kind', 'job'],
    'followups': ['all', 'job'],
    'receipts': ['job'],
    'insights': [],
    'activity': ['since', 'until', 'kind', 'job', 'limit'],
}
FIELDS = {
    'applied': ['id', 'applied_at', 'title', 'company', 'platform', 'location', 'work_mode', 'url', 'fit', 'ats', 'resume',
                'resume_template', 'stage', 'stage_at', 'outcome', 'outcome_at', 'next_step', 'next_step_at', 'contact'],
    'jobs': ['id', 'status', 'status_reason', 'title', 'company', 'platform', 'location', 'work_mode', 'salary_text',
             'posted_at', 'found_at', 'fit_score', 'ats_after', 'applied_at', 'outcome', 'url'],
    'questions': ['id', 'state', 'question', 'answer', 'source', 'options', 'job_id', 'title', 'company', 'answer_key', 'ts'],
    'resumes': ['id', 'kind', 'name', 'title', 'template', 'pdf_path', 'path', 'exists', 'pages', 'ats_score', 'ats_before',
                'job_id', 'job_title', 'company', 'created_at'],
    'followups': ['id', 'job_id', 'title', 'company', 'kind', 'status', 'due_at', 'channel', 'draft', 'done_at', 'created_at'],
    'activity': ['id', 'ts', 'kind', 'job_id', 'title', 'company', 'detail'],
}
GROUPS = {'applied': ['applied'], 'needs_you': ['needs_you'], 'pipeline': ['shortlisted', 'maybe', 'tailored', 'queued', 'applying'],
          'closed': ['skipped', 'failed', 'closed', 'low_fit', 'filtered_out', 'duplicate']}


# ---------- helpers ----------

def _feature(name):
    import features
    return next((m for m in features.modules() if m.__name__.rsplit('.', 1)[-1] == name), None)


def local(ts, date_only=False):
    """ISO timestamp -> 'YYYY-MM-DD HH:MM' in local time ('' when empty; unparseable values unchanged)."""
    if not ts:
        return ''
    s = str(ts)
    try:
        if len(s) == 10:
            return s
        d = dt.datetime.fromisoformat(s.replace('Z', '+00:00'))
        d = d.astimezone() if d.tzinfo else d
        return d.strftime('%Y-%m-%d' if date_only else '%Y-%m-%d %H:%M')
    except ValueError:
        return s


def _cell(v):
    if v is None:
        return ''
    if isinstance(v, bool):
        return 'yes' if v else 'no'
    if isinstance(v, (list, dict)):
        v = ', '.join(map(str, v)) if isinstance(v, list) else json.dumps(v, ensure_ascii=False)
    if isinstance(v, _Url):
        return quote(v, safe=_URL_SAFE)
    return _inline(re.sub(r'\s*[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]+\s*', ' ', str(v)).strip())


_URL_SAFE = "%/:=&?~#+!$,;'@*"          # keeps a URL as it is, but encodes ( ) < > [ ] | \\ quotes and spaces


class _Url(str):
    """A plain web address that may stay clickable (shown in full, so it can't pretend to be another one)."""


def url(v):
    return _Url(v) if isinstance(v, str) and re.fullmatch(r'https?://[^\s\x00-\x1f]+', v) else v


def _inline(s):
    """Text that shows as typed in Markdown. Ordinary text such as "C++ / C# Developer (R&D)" is unchanged."""
    s = re.sub(r'\\(?=[!-/:-@\[-`{-~])', r'\\\\', s)
    s = re.sub(r'&(?=#?\w+;)', '&amp;', s).replace('<', '&lt;')
    s = re.sub(r'[\[\]|`*]', r'\\\g<0>', s).replace('~~', r'\~\~')
    s = re.sub(r'(?<![^\W_])_|_(?![^\W_])', r'\\_', s)
    s = re.sub(r'(?i)\b(https?|ftp)://', r'\1\\://', s)           # no automatic links
    s = re.sub(r'(?i)\bwww\.', lambda m: m[0][:-1] + '\\.', s)
    return re.sub(r'^(#{1,6}(?=\s|$)|>|=+\s*$|[-+](?=[\s-]*$))', r'\\\1', s)


def block(v):
    """Text with several lines (a description, an answer): lines and simple lists stay, nothing else becomes markup."""
    lines = []
    for ln in str(v or '').strip().splitlines():
        body = ln.expandtabs(4).strip()
        pad = len(ln.expandtabs(4)) - len(ln.expandtabs(4).lstrip())
        bullet = re.match(r'(?:[-*+]|\d{1,3}[.)])\s+(?=\S)', body)
        if bullet and not re.fullmatch(r'[-*+\s]+', body):
            mark = re.sub(r'[*+]', '-', bullet[0].strip()) + ' '
            lines.append(' ' * min(pad, 3) + mark + _inline(body[bullet.end():]))
        else:
            lines.append(' ' * min(pad, 3) + _inline(body))
    return '\n'.join(lines)


def link(label, target):
    """[label](target) for web addresses; anything else (javascript:, file:, ...) is only shown as text."""
    u = url(str(target or '').strip())
    return f'[{_cell(label)}]({_cell(u)})' if isinstance(u, _Url) else _cell(label) + (f' ({_cell(u)})' if u else '')


def table(cols, rows):
    """Markdown table. cols: [(header, fn(row) or key)]."""
    if not rows:
        return '_Nothing here._\n'
    out = ['| ' + ' | '.join(h for h, _ in cols) + ' |', '|' + '---|' * len(cols)]
    for r in rows:
        out.append('| ' + ' | '.join(_cell(f(r) if callable(f) else r.get(f)) for _, f in cols) + ' |')
    return '\n'.join(out) + '\n'


def _pick(d, fields):
    return {k: d.get(k) for k in fields}


def _where_dates(f, col, where, args):
    if f.get('since'):
        where.append(f'{col}>=?'); args.append(str(f['since']))
    if f.get('until'):
        u = str(f['until'])
        where.append(f'{col}<=?'); args.append(u + 'T23:59:59' if len(u) == 10 else u)


def _like(f, where, args, cols=('title', 'company')):
    if f.get('q'):
        where.append('(' + ' OR '.join(f'{c} LIKE ?' for c in cols) + ')'); args += [f"%{f['q']}%"] * len(cols)


# ---------- views: each returns (items, markdown body) ----------

def v_applied(f):
    P = _feature('pipeline')
    where, args = ["(j.status='applied' OR j.applied_at IS NOT NULL)"], []
    _where_dates(f, 'j.applied_at', where, args)
    if f.get('platform'):
        where.append('j.platform=?'); args.append(f['platform'])
    if f.get('outcome'):
        where.append('j.outcome=?'); args.append(f['outcome'])
    _like(f, where, args, ('j.title', 'j.company'))
    with db.connect() as c:
        rows = [dict(r) for r in c.execute(
            'SELECT j.*, r.template AS resume_template FROM jobs j LEFT JOIN resumes r ON r.id=j.resume_id WHERE '
            + ' AND '.join(where) + ' ORDER BY j.applied_at DESC, j.id', args)]
    items = []
    for j in rows:
        stage, since = P.effective(j) if P else (None, None)
        if f.get('stage') and stage != f['stage']:
            continue
        items.append(_pick({**j, 'fit': j.get('fit_score'), 'ats': j.get('ats_after'),
                            'resume': Path(j['resume_path']).name if j.get('resume_path') else None,
                            'stage': stage, 'stage_at': since}, FIELDS['applied']))
    md = table([('Applied', lambda r: local(r['applied_at'])), ('Role', 'title'), ('Company', 'company'),
                ('Platform', 'platform'), ('Resume used', 'resume'), ('Stage', 'stage'), ('Outcome', 'outcome'),
                ('Next step', lambda r: ' · '.join(x for x in (r['next_step'], local(r['next_step_at'])) if x)),
                ('Fit', 'fit')], items)
    return items, md


def v_pipeline(f):
    P = _feature('pipeline')
    if not P:
        return [], '_The pipeline feature is not installed._\n'
    b = P.board(f.get('q'))
    cols = [c for c in b['columns'] if not f.get('stage') or c['stage'] == f['stage']]
    items = [{'stage': c['stage'], 'label': c['label'], 'closed': c['closed'], 'count': c['count'],
              'jobs': [{k: j.get(k) for k in ('id', 'title', 'company', 'platform', 'applied_at', 'stage_at', 'days_in_stage',
                                               'next_step', 'next_step_at', 'contact', 'interviews_count', 'fit', 'outcome',
                                               'suggest_ghosted')} for j in c['jobs']]} for c in cols]
    md = ['| Stage | Jobs |', '|---|---|'] + [f"| {c['label']} | {c['count']} |" for c in items] + ['']
    for c in items:
        if not c['jobs']:
            continue
        md.append(f"## {c['label']} ({c['count']})\n")
        md.append(table([('Role', 'title'), ('Company', 'company'), ('Applied', lambda r: local(r['applied_at'], True)),
                         ('Days in stage', 'days_in_stage'), ('Interviews', 'interviews_count'),
                         ('Next step', lambda r: ' · '.join(x for x in (r['next_step'], local(r['next_step_at'])) if x)),
                         ('Contact', 'contact')], c['jobs']))
    if b['suggest_ghosted']:
        md.append(f"_{len(b['suggest_ghosted'])} application(s) with no reply for {b['ghost_after_days']}+ days could be "
                  "marked as no reply (ghosted)._\n")
    return items, '\n'.join(md)


def v_jobs(f):
    where, args = [], []
    if f.get('status'):
        sts = sum((GROUPS.get(s, [s]) for s in str(f['status']).split(',')), [])
        where.append(f"status IN ({','.join('?' * len(sts))})"); args += sts
    if f.get('platform'):
        where.append('platform=?'); args.append(f['platform'])
    _where_dates(f, 'found_at', where, args)
    _like(f, where, args, ('title', 'company', 'location'))
    with db.connect() as c:
        rows = [dict(r) for r in c.execute(
            'SELECT * FROM jobs' + (' WHERE ' + ' AND '.join(where) if where else '') +
            ' ORDER BY COALESCE(applied_at, found_at) DESC, id LIMIT ?', (*args, int(f.get('limit') or 5000)))]
    items = [_pick(r, FIELDS['jobs']) for r in rows]
    md = table([('Found', lambda r: local(r['found_at'], True)), ('Status', 'status'), ('Role', 'title'),
                ('Company', 'company'), ('Platform', 'platform'), ('Location', 'location'), ('Fit', 'fit_score'),
                ('Reason', 'status_reason')], items)
    return items, md


def v_questions(f):
    where, args = [], []
    state = f.get('state') or 'all'
    if state == 'open':
        where.append("q.confirmed=0 AND q.source IN ('needs_you','drafted')")
    elif state == 'answered':
        where.append('q.confirmed=1')
    if f.get('job'):
        where.append('q.job_id=?'); args.append(f['job'])
    if f.get('q'):
        where.append('q.question LIKE ?'); args.append(f"%{f['q']}%")
    with db.connect() as c:
        rows = [dict(r) for r in c.execute(
            'SELECT q.*, j.title, j.company FROM questions q LEFT JOIN jobs j ON j.id=q.job_id' +
            (' WHERE ' + ' AND '.join(where) if where else '') + ' ORDER BY q.id', args)]
    items = []
    for r in rows:
        r['state'] = 'answered' if r['confirmed'] else ('open' if r['source'] in ('needs_you', 'drafted') else 'logged')
        try:
            r['options'] = json.loads(r['options']) if r['options'] else None
        except ValueError:
            pass
        items.append(_pick(r, FIELDS['questions']))
    md = []
    for st, head in (('open', 'Waiting for you'), ('answered', 'Answered'), ('logged', 'Logged (not confirmed)')):
        part = [i for i in items if i['state'] == st]
        if part:
            md.append(f'## {head} ({len(part)})\n')
            md.append(table([('Question', 'question'), ('Answer', lambda r: url(r['answer'])), ('Job', lambda r: ' at '.join(
                x for x in (r['title'], r['company']) if x)), ('Source', 'source'), ('Asked', lambda r: local(r['ts'], True))], part))
    return items, '\n'.join(md) or '_No questions yet._\n'


def v_answers(f):
    Q = _feature('qa')
    if not Q:
        return [], '_The answer-bank feature is not installed._\n'
    data = Q.listing()
    items = [{'section': s['key'], 'section_label': s['label'], 'key': i['key'], 'label': i['label'], 'question': None,
              'answer': i['value'], 'type': i['type'], 'is_ask': i['is_ask'], 'source': (i['source'] or {}).get('source'),
              'updated_at': (i['source'] or {}).get('at')} for s in data['sections'] for i in s['items']]
    items += [{'section': 'learned', 'section_label': Q.LABELS['learned'], 'key': e['norm'], 'label': e['question'],
               'question': e['question'], 'answer': e['answer'], 'type': 'learned', 'is_ask': False, 'source': e['source'],
               'updated_at': e['updated_at'], 'options': e['options'], 'uses': e['uses']} for e in data['learned']]
    md = []
    for s in data['sections']:
        md.append(f"## {s['label']}\n")
        md.append(table([('Field', 'label'), ('Answer', lambda r: 'not set yet (ASK)' if r['is_ask'] else url(r['value']))], s['items']))
    md.append(f"## {Q.LABELS['learned']} ({len(data['learned'])})\n")
    md.append(table([('Question', 'question'), ('Answer', lambda r: url(r['answer'])), ('Asked', 'uses'), ('Updated', lambda r: local(r['updated_at'], True))],
                    data['learned']))
    return items, '\n'.join(md)


def v_resumes(f):
    where, args = [], []
    if f.get('kind'):
        where.append('kind=?'); args.append(f['kind'])
    if f.get('job'):
        where.append('job_id=?'); args.append(f['job'])
    with db.connect() as c:
        rows = [dict(r) for r in c.execute(
            'SELECT * FROM resumes' + (' WHERE ' + ' AND '.join(where) if where else '') + ' ORDER BY id DESC', args)]
    items = []
    for r in rows:
        p = paths.home() / r['pdf_path']
        items.append(_pick({**r, 'path': str(p), 'exists': p.exists()}, FIELDS['resumes']))
    md = table([('Created', lambda r: local(r['created_at'], True)), ('Kind', 'kind'), ('Name', 'name'), ('Headline', 'title'),
                ('Template', 'template'), ('For', lambda r: ' at '.join(x for x in (r['job_title'], r['company']) if x)),
                ('ATS', 'ats_score'), ('File', 'path')], items)
    return items, md


def v_followups(f):
    F = _feature('followups')
    if not F or not hasattr(F, 'listing'):
        return [], '_Follow-ups are not available._\n'
    rows = F.listing(include_closed=str(f.get('all', '')).lower() in ('1', 'true', 'yes'), job_id=f.get('job') or None)
    items = [_pick(r, FIELDS['followups']) for r in rows]
    md = table([('Due', lambda r: local(r['due_at'], True)), ('Kind', 'kind'), ('Status', 'status'), ('Role', 'title'),
                ('Company', 'company'), ('Channel', 'channel')], items)
    drafts = [i for i in items if i.get('draft')]
    for i in drafts:
        md += f"\n### {i['kind'].replace('_', ' ').capitalize()}: {_cell(i['title'])} at {_cell(i['company'])}\n\n" + \
              '\n'.join('> ' + ln for ln in block(i['draft']).splitlines()) + '\n'
    return items, md


def v_receipts(f):
    S = _feature('apply_safety')
    if not S:
        return [], '_Receipts are not available._\n'
    if f.get('job'):
        ids = [f['job']]
    else:
        with db.connect() as c:
            ids = [r[0] for r in c.execute("SELECT id FROM jobs WHERE status='applied' OR applied_at IS NOT NULL "
                                           "ORDER BY applied_at DESC, id")]
    items = []
    for jid in ids:
        try:
            r = S.show(jid)
        except KeyError:
            if f.get('job'):
                raise
            continue
        items.append({'job_id': jid, 'status': r.get('status'), 'started_at': r.get('started_at'),
                      'finished_at': r.get('finished_at'), 'applied_at': r.get('applied_at'), 'job': r.get('job'),
                      'fields': r.get('fields') or [], 'confirmation_text': r.get('confirmation_text'),
                      'files': {k: str(paths.home() / v) for k, v in (r.get('files') or {}).items()}})
    md = []
    for it in items:
        j = it['job'] or {}
        md.append(f"## {_cell(j.get('title'))} at {_cell(j.get('company'))}\n")
        meta = [('Applied', local(it['applied_at'] or it['finished_at'])), ('Platform', j.get('platform')),
                ('Posting', url(j.get('url'))), ('Location', j.get('location')), ('Salary', j.get('salary')),
                ('Receipt', it['status']), ('Resume sent', Path(it['files']['resume']).name if it['files'].get('resume') else None)]
        md.append('\n'.join(f'- **{k}:** {_cell(v)}' for k, v in meta if v) + '\n')
        md.append('### Fields sent\n')
        md.append(table([('Field', 'label'), ('Value', lambda r: url(r.get('value'))), ('Source', 'source')], it['fields']))
        if it['confirmation_text']:
            md.append('### Confirmation\n\n' + '\n'.join('> ' + ln for ln in block(it['confirmation_text']).splitlines()) + '\n')
        if j.get('description'):
            md.append('<details><summary>Job description as posted</summary>\n\n' + block(j['description']) + '\n\n</details>\n')
    return items, '\n'.join(md) or '_No receipts yet._\n'


def v_insights(f):
    import stats
    s = stats.stats()
    k = s['kpi']
    tables = [
        {'name': 'kpi', 'title': 'Key numbers', 'columns': ['metric', 'value'],
         'rows': [[m, k.get(m)] for m in ('applied_today', 'applied_week', 'applied_total', 'response_rate', 'interview_rate',
                                          'avg_fit', 'avg_ats_before', 'avg_ats_after', 'acknowledged', 'needs_you', 'queued')]},
        {'name': 'funnel', 'title': 'Funnel', 'columns': ['step', 'jobs'], 'rows': [[a, b] for a, b in s['funnel'].items()]},
    ]
    for key, title in (('by_platform', 'By platform'), ('by_family', 'By role family'), ('by_mode', 'By work mode')):
        tables.append({'name': key, 'title': title, 'columns': ['group', 'applied', 'responses', 'interviews'],
                       'rows': [[r['k'], r['applied'], r['responses'] or 0, r['interviews'] or 0] for r in s[key]]})
    tables.append({'name': 'daily', 'title': 'Applications per day (30 days)', 'columns': ['day', 'applied'],
                   'rows': [[r['day'], r['n']] for r in s['daily']]})
    tables.append({'name': 'status_counts', 'title': 'Jobs by status', 'columns': ['status', 'jobs'],
                   'rows': [[a, b] for a, b in sorted(s['status_counts'].items())]})
    tables.append({'name': 'filtered_reasons', 'title': 'Why jobs were filtered out', 'columns': ['reason', 'jobs'],
                   'rows': [[r['reason'], r['n']] for r in s['filtered_reasons']]})
    P = _feature('pipeline')
    if P:
        b = P.board()
        tables.append({'name': 'pipeline', 'title': 'Pipeline', 'columns': ['stage', 'jobs'],
                       'rows': [[c['stage'], c['count']] for c in b['columns']]})
    md = [f"_Scope: {_cell(s.get('scope'))}_\n"]
    for t in tables:
        md.append(f"## {t['title']}\n")
        md.append(table([(c.replace('_', ' ').capitalize(), (lambda i: lambda r: r[i])(n)) for n, c in enumerate(t['columns'])],
                        [[_humanize(v) for v in row] for row in t['rows']]))
    return tables, '\n'.join(md)


def _humanize(v):
    return v.replace('_', ' ') if isinstance(v, str) and re.fullmatch(r'[a-z_]+', v) else v


def v_activity(f):
    where, args = [], []
    _where_dates(f, 'e.ts', where, args)
    if f.get('kind'):
        where.append('e.kind=?'); args.append(f['kind'])
    if f.get('job'):
        where.append('e.job_id=?'); args.append(f['job'])
    with db.connect() as c:
        rows = [dict(r) for r in c.execute(
            'SELECT e.id,e.ts,e.kind,e.job_id,e.detail,j.title,j.company FROM events e LEFT JOIN jobs j ON j.id=e.job_id' +
            (' WHERE ' + ' AND '.join(where) if where else '') + ' ORDER BY e.id DESC LIMIT ?', (*args, int(f.get('limit') or 2000)))]
    for r in rows:
        try:
            r['detail'] = json.loads(r['detail']) if r['detail'] else None
        except ValueError:
            pass
    items = [_pick(r, FIELDS['activity']) for r in rows]
    md = table([('When', lambda r: local(r['ts'])), ('What', 'kind'), ('Job', lambda r: ' at '.join(
        x for x in (r['title'], r['company']) if x)), ('Detail', lambda r: _detail(r['detail']))], items)
    return items, md


def _detail(d):
    if isinstance(d, dict):
        return ', '.join(f'{k}: {v}' for k, v in d.items() if v not in (None, '', [], {}))
    return d


BUILDERS = {'applied': v_applied, 'pipeline': v_pipeline, 'jobs': v_jobs, 'questions': v_questions, 'answers': v_answers,
            'resumes': v_resumes, 'followups': v_followups, 'receipts': v_receipts, 'insights': v_insights,
            'activity': v_activity}


# ---------- export ----------

def export(view, fmt='md', filters=None):
    """Returns {filename, mime, body, count}."""
    view = (view or '').strip().lower()
    if view not in BUILDERS:
        raise ValueError(f"unknown view {view!r}; use one of {', '.join(VIEWS)}")
    fmt = (fmt or 'md').lower()
    if fmt == 'markdown':
        fmt = 'md'
    if fmt not in FORMATS:
        raise ValueError('format must be md or json')
    f = {k: v for k, v in (filters or {}).items() if k in FILTERS[view] and v not in (None, '')}
    items, md = BUILDERS[view](f)
    now = dt.datetime.now().astimezone()
    if fmt == 'json':
        body = json.dumps({'view': view, 'version': VERSION, 'exported_at': now.isoformat(timespec='seconds'),
                           'filters': f, 'count': len(items), 'items': items}, ensure_ascii=False, indent=2, default=str) + '\n'
    else:
        sub = ' · '.join([f'Exported {now:%Y-%m-%d %H:%M}', f'{len(items)} item' + ('' if len(items) == 1 else 's')] +
                         [f'{k}: {_cell(v)}' for k, v in f.items()])
        body = f'# {TITLES[view]}\n\n_{sub}_\n\n{md.rstrip()}\n'
    return {'filename': f'{view}-{now:%Y-%m-%d}.{fmt}', 'mime': FORMATS[fmt], 'body': body, 'count': len(items)}


def _route(params, body):
    p = dict(params or {})
    r = export(p.pop('view', None), p.pop('format', 'md'), p)
    return {'__download__': {k: r[k] for k in ('filename', 'mime', 'body')}}


def _cmd(a):
    args, opt, i = [], {}, 0
    while i < len(a):
        if a[i].startswith('--'):
            opt[a[i][2:]] = a[i + 1] if i + 1 < len(a) else ''; i += 2
        else:
            args.append(a[i]); i += 1
    if not args:
        return {'ok': False, 'error': f"usage: jh.py export <view> [--format md|json] [--out file]; views: {', '.join(VIEWS)}"}, 1
    try:
        r = export(args[0], opt.pop('format', 'md'), {k: v for k, v in opt.items() if k != 'out'})
    except (ValueError, KeyError) as ex:
        return {'ok': False, 'error': str(ex).strip("'")}, 1
    out = Path(opt['out']).expanduser() if opt.get('out') else paths.home() / 'exports' / r['filename']
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(r['body'], encoding='utf-8')
    return {'ok': True, 'path': str(out), 'view': args[0], 'count': r['count'], 'bytes': len(r['body'].encode())}


COMMANDS = {'export': (_cmd, 'export <view> [--format md|json] [--out file] [--<filter> v]   views: ' + ' | '.join(VIEWS))}
ROUTES = [('GET', r'^/api/export$', _route)]
