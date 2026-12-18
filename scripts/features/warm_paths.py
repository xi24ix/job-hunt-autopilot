"""Warm paths & outreach drafts (roadmap item 7).

`warm-paths <id>` prepares the lookup: the user's former employers and schools (facts.yaml), LinkedIn people searches
for alumni / ex-colleagues / the likely hiring manager / recruiters at the company, and the view budget. Lookups happen
read-only in the user's own Chrome (chat only; headless Studio runs have no Chrome and work from facts alone).
People found are stored in `warm_paths`; short notes are drafted for the user to send themselves.
The plugin never sends a connection request, message or email.
"""
import json, re
from urllib.parse import quote

import db
from features import _career as K

RELATIONS = ('alumni', 'ex_colleague', 'hiring_manager', 'recruiter', 'team_member', 'other')
VIEWS_PER_JOB = 10        # LinkedIn profile views per job, at most
VIEWS_PER_DAY = 25        # across all jobs
NOTE_CHARS = 300          # LinkedIn connection note limit
MESSAGE_WORDS = 120

SCHEMA = '''
CREATE TABLE IF NOT EXISTS warm_paths(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id TEXT NOT NULL,
  name TEXT NOT NULL,                    -- person, or "<who to look for>" when found from facts alone
  role TEXT,                             -- their title at the company
  relation TEXT,                         -- alumni | ex_colleague | hiring_manager | recruiter | team_member | other
  profile_url TEXT,                      -- LinkedIn profile, or a people-search link to open yourself
  note TEXT,                             -- why this is a warm path (shared school/employer, team, ...)
  connect_note TEXT,                     -- draft connection note (<= 300 characters), sent by the user
  message TEXT,                          -- draft message (<= 120 words), sent by the user
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS warm_paths_job ON warm_paths(job_id);
'''

# Likely hiring-manager titles by the function a job title belongs to (first match wins).
MANAGER_TITLES = [
    (r'\bproducts?\b(?!ion)', ['Head of Product', 'Director of Product', 'VP Product', 'Group Product Manager']),
    (r'\bdesign|\bux\b|\bui\b', ['Head of Design', 'Design Director', 'Design Manager']),
    (r'data scien|machine learning|\bml\b|\bai\b|artificial intelligence', ['Head of AI', 'Head of Data Science', 'Director of AI', 'AI Lead']),
    (r'financial analyst|\baccountants?\b', ['Finance Manager', 'Finance Director', 'CFO']),
    (r'\bdata|analytics|\bbi\b|analyst', ['Head of Data', 'Analytics Manager', 'Director of Analytics']),
    (r'\b(?:civil|mechanical|electrical|structural|construction|quantity surveyor)\b',
     ['Engineering Manager', 'Construction Manager', 'Project Director']),
    (r'developer|software|devops|\bsre\b|platform|backend|frontend|full.?stack|engineer|\barchitect\b', ['Engineering Manager', 'Head of Engineering', 'Director of Engineering', 'CTO']),
    (r'cyber|(?:information|it|network|cloud|application|data) security|security (?:analyst|engineer|architect)', ['Head of Information Security', 'CISO', 'Security Manager']),
    (r'market|growth|brand|content|seo', ['Head of Marketing', 'Marketing Director', 'CMO']),
    (r'\bsales|business development|account (?:exec|manag)', ['Head of Sales', 'Sales Director', 'Head of Business Development']),
    (r'financ|account|audit|treasur|\btax', ['Finance Manager', 'Finance Director', 'CFO']),
    (r'nurs|midwi|clinic|patient|\bward\b', ['Director of Nursing', 'Nurse Manager', 'Clinical Manager']),
    (r'doctor|physician|surgeon|medical|pharmac|therap|\bdent(?:al|ist)', ['Medical Director', 'Clinic Manager', 'Head of Department']),
    (r'teach|lectur|tutor|school|professor', ['Principal', 'Head of School', 'Academic Director']),
    (r'\blegal|lawyer|counsel|paralegal|complian', ['General Counsel', 'Head of Legal', 'Head of Compliance']),
    (r'chef|cook|restaurant|hotel|hospitality|front desk|barista|waiter', ['General Manager', 'Executive Chef', 'Hotel Manager']),
    (r'customer (?:service|support|success|care)|call cent', ['Head of Customer Service', 'Customer Support Manager']),
    (r'\bhr\b|human resources|people|talent|recruit', ['HR Manager', 'Head of People', 'HR Director']),
    (r'project|program|delivery|scrum|agile', ['PMO Head', 'Head of Delivery', 'Program Director']),
    (r'operation|supply|logistic|warehouse|driver|production|manufactur|\bretail|\bstore', ['Operations Manager', 'Head of Operations', 'COO']),
    (r'transformation|strategy|innovation|digital', ['Head of Digital Transformation', 'Chief Digital Officer', 'Head of Strategy']),
]


def manager_titles(title):
    t = (title or '').lower()
    for rx, titles in MANAGER_TITLES:
        if re.search(rx, t):
            return titles
    return ['Hiring manager (the team lead this role reports to)']


def search_url(keywords):
    return 'https://www.linkedin.com/search/results/people/?keywords=' + quote(keywords) + '&origin=GLOBAL_SEARCH_HEADER'


def searches(job, F):
    co = job['company']
    out = []
    seen = set()
    for e in F.get('jobs') or []:
        emp = (e.get('company') or '').strip()
        if emp and db.norm_company(emp) != db.norm_company(co) and emp.lower() not in seen:
            seen.add(emp.lower())
            out.append({'relation': 'ex_colleague', 'label': f'People at {co} who also worked at {emp}',
                        'url': search_url(f'"{co}" "{emp}"')})
    for e in F.get('education') or []:
        sch = (e.get('school') or '').strip()
        if sch and sch.lower() not in seen:
            seen.add(sch.lower())
            out.append({'relation': 'alumni', 'label': f'{sch} alumni at {co}', 'url': search_url(f'"{co}" "{sch}"')})
    for t in manager_titles(job['title'])[:2]:
        out.append({'relation': 'hiring_manager', 'label': f'{t} at {co}',
                    'url': search_url(f'"{co}" ' + ('manager' if t.startswith('Hiring manager') else t))})
    out.append({'relation': 'recruiter', 'label': f'Recruiters at {co}',
                'url': search_url(f'"{co}" (recruiter OR "talent acquisition")')})
    return out


def views_used(job_id):
    with db.connect() as c:
        per_job = c.execute("SELECT COUNT(*) FROM events WHERE kind='profile_view' AND job_id=?", (job_id,)).fetchone()[0]
        today = c.execute("SELECT COUNT(*) FROM events WHERE kind='profile_view' AND substr(ts,1,10)=?",
                          (db.now()[:10],)).fetchone()[0]
    return {'job': per_job, 'job_max': VIEWS_PER_JOB, 'today': today, 'day_max': VIEWS_PER_DAY,
            'left': max(min(VIEWS_PER_JOB - per_job, VIEWS_PER_DAY - today), 0)}


def items(job_id):
    with db.connect() as c:
        return [dict(r) for r in c.execute('SELECT * FROM warm_paths WHERE job_id=? ORDER BY id', (job_id,))]


def _linkedin_health():
    """Platform-health status for LinkedIn (from the platform health feature): skip lookups while it is paused."""
    try:
        import features
        return features.commands()['health'][0](['linkedin'])
    except Exception as ex:
        return {'error': f'{type(ex).__name__}: {ex}'}


def context(job_id):
    import facts
    F = facts.load()
    with db.connect() as c:
        j = db.get(c, job_id)
        job = K.job_context(c, job_id, desc_chars=2500)
    has_health = K.health_event_cmd()
    return {
        'job': job,
        'you': {'employers': [e.get('company') for e in F.get('jobs') or []],
                'schools': [e.get('school') for e in F.get('education') or []]},
        'searches': searches(j, F),
        'hiring_manager_titles': manager_titles(j['title']),
        'views': views_used(job_id),
        'linkedin_health': _linkedin_health() if has_health else None,
        'saved': items(job_id),
        'facts': K.facts_context(j.get('variant')),
        'limits': {'connect_note_chars': NOTE_CHARS, 'message_words': MESSAGE_WORDS, 'profile_views_per_job': VIEWS_PER_JOB},
        'commands': {
            'before_each_profile_view': f'JH warm-path-view {job_id} <profile url>   (stop when ok is false)',
            'save_person': f"JH warm-path-add {job_id} '{{\"name\",\"role\",\"relation\",\"profile_url\",\"note\"}}'",
            'save_drafts': "JH warm-path-draft <warm path id> --note '<= 300 chars' --message '<= 120 words'",
            'on_limit_or_captcha': "JH health-event linkedin <captcha|verification|rate_limit|login_wall> '<what you saw>'"
                                   if has_health else 'stop LinkedIn for today and tell the user',
        },
        'rules': 'Read-only, in the user\'s own Chrome, at most 10 profile views per job; stop at any limit, CAPTCHA or '
                 'verification page. Never click Connect, Message, Follow or InMail. Drafts only; the user sends them.',
    }


def add(job_id, data):
    rows = data if isinstance(data, list) else [data]
    ids, errors = [], []
    with db.connect() as c:
        db.get(c, job_id)
        for r in rows:
            name = (r.get('name') or '').strip()
            rel = r.get('relation') or 'other'
            url = (r.get('profile_url') or '').strip() or None
            if not name:
                errors.append('name is required'); continue
            if rel not in RELATIONS:
                errors.append(f'{name}: relation must be one of {RELATIONS}'); continue
            if url and not re.match(r'https?://', url):
                errors.append(f'{name}: profile_url must be an http(s) link'); continue
            dup = c.execute('SELECT id FROM warm_paths WHERE job_id=? AND (lower(name)=lower(?) OR (profile_url IS NOT NULL AND profile_url=?))',
                            (job_id, name, url)).fetchone()
            if dup:
                c.execute('UPDATE warm_paths SET role=COALESCE(?,role), relation=?, profile_url=COALESCE(?,profile_url), '
                          'note=COALESCE(?,note) WHERE id=?', (r.get('role'), rel, url, r.get('note'), dup[0]))
                ids.append(dup[0]); continue
            wid = c.execute('INSERT INTO warm_paths(job_id,name,role,relation,profile_url,note,created_at) VALUES(?,?,?,?,?,?,?)',
                            (job_id, name, r.get('role'), rel, url, r.get('note'), db.now())).lastrowid
            ids.append(wid)
        if ids:
            db.event(c, job_id, 'warm_path', {'added': len(ids)})
    return {'ok': not errors, 'ids': ids, 'errors': errors}


def draft(wid, note=None, message=None):
    errors, warnings = [], []
    if note is not None:
        if len(note) > NOTE_CHARS:
            errors.append(f'connection note is {len(note)} characters; LinkedIn allows {NOTE_CHARS}')
        e, w = K.claim_check(note, 'note'); errors += e; warnings += w
    if message is not None:
        if K.words(message) > MESSAGE_WORDS:
            errors.append(f'message is {K.words(message)} words; keep it to {MESSAGE_WORDS}')
        e, w = K.claim_check(message, 'message'); errors += e; warnings += w
    if errors:
        return {'ok': False, 'errors': errors, 'warnings': warnings}
    with db.connect() as c:
        r = c.execute('SELECT job_id FROM warm_paths WHERE id=?', (int(wid),)).fetchone()
        if not r:
            raise KeyError(f'warm path {wid}')
        c.execute('UPDATE warm_paths SET connect_note=COALESCE(?,connect_note), message=COALESCE(?,message) WHERE id=?',
                  (note, message, int(wid)))
        db.event(c, r['job_id'], 'warm_path', {'drafted': int(wid)})
    return {'ok': True, 'id': int(wid), 'warnings': warnings}


def view(job_id, url):
    """Count one LinkedIn profile view against the budget; ok false means stop looking for this job/today."""
    v = views_used(job_id)
    if v['left'] <= 0:
        return {'ok': False, 'reason': 'profile view budget used up (10 per job, 25 per day): stop and use what you found',
                **v}
    with db.connect() as c:
        db.event(c, job_id, 'profile_view', {'url': url})
    v = views_used(job_id)
    return {'ok': True, **v}


def queue(job_id, notes=None):
    with db.connect() as c:
        db.get(c, job_id)
    req = {'kind': 'outreach', 'job_id': job_id, 'mode': 'facts_only'}
    if notes:
        req['notes'] = notes
    tid, reused = K.queue_task(req)
    return {'ok': True, 'task_id': tid, 'already_queued': reused}


def overview(job_id):
    with db.connect() as c:
        j = db.get(c, job_id)
    import facts
    tasks = K.tasks_for('outreach', job_id=job_id)
    return {'job_id': job_id, 'company': j['company'], 'items': items(job_id), 'searches': searches(j, facts.load()),
            'views': views_used(job_id), 'task': K.task_brief(tasks[0] if tasks else None)}


def _cmd_add(a):
    r = add(a[0], json.loads(a[1]))
    return r if r['ok'] else (r, 1)


def _cmd_draft(a):
    args, opt = K.opts(a)
    r = draft(args[0], opt.get('note'), opt.get('message'))
    return r if r['ok'] else (r, 1)


def _cmd_view(a):
    r = view(a[0], a[1] if len(a) > 1 else None)
    return r if r['ok'] else (r, 1)


COMMANDS = {
    'warm-paths': (lambda a: context(a[0]), 'warm-paths <id>                    who to look for at the company + saved warm paths'),
    'warm-path-add': (_cmd_add, "warm-path-add <id> '<json obj|list>'   save people found (name, role, relation, profile_url, note)"),
    'warm-path-draft': (_cmd_draft, "warm-path-draft <wid> [--note '..'] [--message '..']   truth-check + save outreach drafts"),
    'warm-path-view': (_cmd_view, 'warm-path-view <id> <url>          count a LinkedIn profile view (budget: 10/job, 25/day)'),
}


ROUTES = [
    ('GET', r'^/api/job/(?P<id>[^/]+)/warm-paths$', lambda params, body, id: overview(id)),
    ('POST', r'^/api/job/(?P<id>[^/]+)/outreach$', lambda params, body, id: queue(id, (body or {}).get('notes'))),
]
