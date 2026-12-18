"""SQLite store for the job-hunt autopilot. Stdlib only."""
import sqlite3, hashlib, json, os, re, datetime as dt, unicodedata
from pathlib import Path

import paths
import places

SCHEMA = '''
CREATE TABLE IF NOT EXISTS jobs(
  id TEXT PRIMARY KEY,            -- platform:native_id
  platform TEXT NOT NULL,         -- linkedin | bayt | gulftalent | naukrigulf | indeed | remotive | remoteok | himalayas | wwr | greenhouse | lever | ashby | direct | manual
  url TEXT NOT NULL,
  apply_url TEXT,
  apply_type TEXT,                -- easy_apply | quick_apply | external | email | unknown
  title TEXT NOT NULL,
  company TEXT NOT NULL,
  location TEXT,
  work_mode TEXT,                 -- onsite | hybrid | remote | unknown
  posted_at TEXT,
  found_at TEXT NOT NULL,
  salary_text TEXT,
  description TEXT,
  dedup_key TEXT,
  family TEXT,                    -- role family key from profile.yaml
  variant TEXT,                   -- base resume variant
  fit_score INTEGER,
  fit_reasons TEXT,               -- JSON
  ats_before INTEGER,
  ats_after INTEGER,
  resume_path TEXT,
  cover_letter_path TEXT,
  status TEXT NOT NULL DEFAULT 'new',
  status_reason TEXT,
  applied_at TEXT,
  evidence TEXT,                  -- confirmation text seen after submit
  screenshot TEXT,
  outcome TEXT,                   -- received | rejected | interview | assessment | offer | no_response
  outcome_at TEXT,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS jobs_status ON jobs(status);
CREATE INDEX IF NOT EXISTS jobs_dedup ON jobs(dedup_key);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id TEXT, ts TEXT NOT NULL, kind TEXT NOT NULL, detail TEXT
);
CREATE TABLE IF NOT EXISTS questions(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id TEXT, platform TEXT, question TEXT NOT NULL, answer TEXT,
  source TEXT,                    -- bank | learned | drafted | needs_you
  confirmed INTEGER DEFAULT 0, ts TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL, started TEXT NOT NULL, finished TEXT, stats TEXT, note TEXT
);
CREATE INDEX IF NOT EXISTS events_job ON events(job_id);
-- Every resume document the plugin produced: base variants, improved, role versions, per-job tailored.
CREATE TABLE IF NOT EXISTS resumes(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,             -- base | improved | role | tailored
  name TEXT NOT NULL,             -- variant name or a label
  title TEXT,                     -- headline title on the resume
  template TEXT NOT NULL DEFAULT 'classic',
  spec TEXT,                      -- JSON spec it was rendered from (re-render in another template)
  pdf_path TEXT NOT NULL,         -- relative to the data folder
  pages INTEGER,
  job_id TEXT,                    -- tailored: the job it was made for
  job_title TEXT, company TEXT,
  ats_score INTEGER, ats_before INTEGER, ats_report TEXT,   -- JSON
  task_id INTEGER,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS resumes_kind ON resumes(kind);
-- Resume Studio tasks, run by Claude Code (claude -p) on the user's own subscription.
CREATE TABLE IF NOT EXISTS tasks(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,             -- improve | role | tailor | ats | render
  status TEXT NOT NULL DEFAULT 'queued',   -- queued | running | done | failed | cancelled
  request TEXT NOT NULL,          -- JSON
  steps TEXT,                     -- JSON list of {ts, text}
  result TEXT,                    -- JSON
  error TEXT, pid INTEGER,
  created_at TEXT NOT NULL, started_at TEXT, finished_at TEXT
);
'''

# Columns added after the first release; added to existing databases on connect.
MIGRATIONS = {
    'jobs': {'source': "TEXT DEFAULT 'auto'",   # auto (discovered) | manual (pasted in Resume Studio / by the user)
             'notes': 'TEXT',
             'resume_id': 'INTEGER',            # resumes.id of the tailored resume
             'approved_at': 'TEXT'},             # user approved it for the next apply session
    'questions': {'norm': 'TEXT',                # normalized meaning, to match reworded questions (answers.norm)
                  'options': 'TEXT',             # JSON list of choices for select/radio fields
                  'field_type': 'TEXT',          # text | number | select | radio | checkbox | textarea
                  'answer_key': 'TEXT',          # set for setup suggestions: the answers.yaml key a confirmed answer goes to
                  'evidence': 'TEXT'},           # where a suggested answer came from (resume, LinkedIn, website, memory)
}

# Status flow:
# new -> filtered_out | scored
# scored -> shortlisted | maybe | low_fit
# shortlisted -> tailored -> queued -> applying -> applied
#                       \-> needs_you | skipped | failed (any time)
STATUSES = ['new', 'filtered_out', 'duplicate', 'scored', 'low_fit', 'maybe', 'shortlisted', 'tailored',
            'queued', 'applying', 'applied', 'needs_you', 'skipped', 'failed', 'closed']
OUTCOMES = ['received', 'rejected', 'interview', 'assessment', 'offer', 'no_response']


def now():
    return dt.datetime.now().astimezone().isoformat(timespec='seconds')


def connect():
    DB = paths.db_path()
    DB.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA journal_mode=WAL')
    c.executescript(SCHEMA)
    try:
        import features
        for sql in features.schemas():
            c.executescript(sql)
        extra = features.columns()
    except ImportError:
        extra = {}
    for table, cols in [*MIGRATIONS.items(), *extra.items()]:
        have = {r[1] for r in c.execute(f'PRAGMA table_info({table})')}
        for col, typ in cols.items():
            if col not in have:
                c.execute(f'ALTER TABLE {table} ADD COLUMN {col} {typ}')
    return c


def add_resume(c, **kw):
    kw.setdefault('created_at', now())
    for k in ('spec', 'ats_report'):
        if k in kw and kw[k] is not None and not isinstance(kw[k], str):
            kw[k] = json.dumps(kw[k], ensure_ascii=False)
    cols = ','.join(kw)
    rid = c.execute(f'INSERT INTO resumes({cols}) VALUES({",".join("?" * len(kw))})', tuple(kw.values())).lastrowid
    event(c, kw.get('job_id'), 'resume', {'resume_id': rid, 'kind': kw.get('kind'), 'name': kw.get('name'),
                                          'template': kw.get('template'), 'ats': kw.get('ats_score')})
    return rid


_SUFFIX = re.compile(r'\b(co|company|corp|corporation|inc|llc|ltd|limited|plc|group|holding|holdings|wll|w\.l\.l|kscc|k\.s\.c\.c|kscp|k\.s\.c\.p|kpsc|sak|s\.a\.k|est|establishment|gmbh|bv|sa|ag)\b\.?')
_SENIOR = re.compile(r'\b(sr|senior|jr|junior|lead|principal|head|chief|i{1,3}|iv)\b\.?')


def norm(s):
    """Lowercase words without accents or punctuation. Arabic, Chinese, Cyrillic ... letters are kept."""
    s = unicodedata.normalize('NFKD', s or '')
    s = ''.join(ch for ch in s if not unicodedata.combining(ch)).lower().replace('ß', 'ss').replace('ł', 'l').replace('ø', 'o')
    return re.sub(r'\s+', ' ', re.sub(r'[\W_]+', ' ', s)).strip()


def norm_company(s):
    s = re.sub(r'\b(?:[A-Za-z]\.){2,}', lambda m: m.group(0).replace('.', ''), s or '')   # W.L.L. -> WLL, K.S.C.C. -> KSCC
    n = norm(s)
    return re.sub(r'\s+', ' ', _SUFFIX.sub(' ', n)).strip() or n      # "The Group" keeps its name


_UNNAMED = re.compile(r'(?:company |employer |client )?(?:name )?(?:confidential|undisclosed|anonymous|not (?:disclosed|specified|mentioned)|unknown|'
                      r'hidden|private|n a|na|none)(?: (?:company|employer|client|careers|recruiter|advertiser|jobs))?|'
                      r'(?:a )?leading company|company|employer|client|hiring company', re.I)


def unnamed_company(s):
    """True for "Confidential", "?", "Undisclosed employer": many different employers share that name."""
    return not norm(s) or bool(_UNNAMED.fullmatch(norm(s)))


def clean_title(title):
    """norm() for job titles: keeps C++ / C# / .NET apart, joins front-end/frontend, drops (m/w/d) and similar tags."""
    t = re.sub(r'\bc\s?\+\+', 'cpp', title or '', flags=re.I)
    t = re.sub(r'\bc#', 'csharp', t, flags=re.I)
    t = re.sub(r'(?<!\w)\.net\b', 'dotnet', t, flags=re.I)
    t = re.sub(r'[(\[]?\b[mwfdhvx]\s?[/|]\s?[mwfdhvx](?:\s?[/|]\s?[mwfdhvx*]+)*\b[)\]]?|\ball\s+genders\b|\bgn\b(?=\W*$)', ' ', t, flags=re.I)
    t = norm(t)
    t = re.sub(r'\b(front|back) end\b', r'\1end', t)
    return re.sub(r'\bfull stack\b', 'fullstack', t)


_LEVELS = [('junior', r'junior|jr|entry level|graduate|trainee|intern'), ('mid', r'mid level|mid|intermediate'), ('senior', r'senior|sr|snr'),
           ('lead', r'lead|team lead'), ('staff', r'staff'), ('principal', r'principal'), ('head', r'head|director|vp|vice president|chief'),
           ('1', r'i|level 1|l1'), ('2', r'ii|2|level 2|l2'), ('3', r'iii|3|level 3|l3'), ('4', r'iv|4|level 4|l4')]


def title_levels(title):
    """{'senior'} for "Sr. Product Manager", {'2'} for "Data Analyst II"."""
    t = clean_title(title)
    return {k for k, rx in _LEVELS if re.search(rf'\b(?:{rx})\b', t)}


def dedup_key(title, company, location=''):
    t = re.sub(r'\s+', ' ', _SENIOR.sub(' ', clean_title(title))).strip()
    lv = '+'.join(sorted(title_levels(title)))
    return f'{norm_company(company)}|{t}{" [" + lv + "]" if lv else ""}|{places.key(location) if location else ""}'


def text_similarity(a, b):
    """Share of 3-word phrases of the shorter description that also appear in the other one; None when either is too
    short (or in another alphabet) to compare."""
    wa, wb = norm(a).split(), norm(b).split()
    if len(wa) < 30 or len(wb) < 30:
        return None
    latin = [sum(w.isascii() for w in x) / len(x) > 0.5 for x in (wa, wb)]
    if latin[0] != latin[1]:
        return None
    A, B = ({tuple(x[i:i + 3]) for i in range(len(x) - 2)} for x in (wa, wb))
    return len(A & B) / min(len(A), len(B))


def different_posting(a, b):
    """Same title, employer and place, but clearly another job (another team's text, or two unnamed employers)?"""
    sim = text_similarity(a.get('description'), b.get('description'))
    if unnamed_company(a.get('company')) or unnamed_company(b.get('company')):
        return sim is None or sim < 0.6
    return sim is not None and sim < (0.6 if a.get('platform') == b.get('platform') else 0.3)


_TRACK = re.compile(r'(?:^|&)(?:utm_[a-z]+|trk\w*|ref(?:id|erer|errer)?|src|source|gclid|fbclid|mc_[a-z]+|lipi|trackingid|position|pagenum)=[^&]*', re.I)


def job_id(platform, native_id, url):
    """platform:native_id, else a readable id from the link (a hash is added when the link is cut, so two long links
    that end the same never become one job)."""
    if native_id:
        return f'{platform}:{native_id}'
    base, _, query = str(url).partition('?')
    query = _TRACK.sub('', query.split('#')[0]).strip('&')
    n = norm(base + (' ' + query if query else ''))
    if len(n) > 60:
        n = n[-51:].strip() + ' ' + hashlib.sha1(n.encode()).hexdigest()[:8]
    return f'{platform}:{n}'


def event(c, job_id, kind, detail=None):
    c.execute('INSERT INTO events(job_id,ts,kind,detail) VALUES(?,?,?,?)',
              (job_id, now(), kind, json.dumps(detail, ensure_ascii=False) if detail is not None else None))


def _work_mode(m):
    """'On-site' -> onsite, 'Remote' -> remote, 'fully remote' -> remote; anything else -> unknown."""
    m = str(m or '').strip().lower()
    if 'hybrid' in m:
        return 'hybrid'
    if 'remote' in m or m in ('wfh', 'telecommute', 'work from home'):
        return 'remote'
    return 'onsite' if re.fullmatch(r'on[- ]?site|in[- ]?(?:office|person)', m) else 'unknown'


def upsert_job(c, j):
    """Insert a newly found job. Returns (id, created:bool). Never overwrites progress on existing rows."""
    need = ['platform', 'url', 'title', 'company']
    miss = [k for k in need if not j.get(k)]
    if miss:
        raise ValueError(f'missing fields {miss}')
    j = {**j, 'work_mode': _work_mode(j.get('work_mode'))}
    jid = j.get('id') or job_id(j['platform'], j.get('native_id'), j['url'])
    have = c.execute('SELECT id FROM jobs WHERE id=?', (jid,)).fetchone()
    if not have and not j.get('native_id'):      # no board id: the link decides
        have = c.execute('SELECT id FROM jobs WHERE platform=? AND url=?', (j['platform'], j['url'])).fetchone()
    if have:
        return have[0], False
    key = dedup_key(j['title'], j['company'], j.get('location', ''))
    dup = next((r for r in c.execute("SELECT id,platform,company,description FROM jobs WHERE dedup_key=? AND id<>? "
                                     "ORDER BY status='duplicate', found_at, id", (key, jid))
                if not different_posting(j, dict(r))), None)
    t = now()
    c.execute('''INSERT INTO jobs(id,platform,url,apply_url,apply_type,title,company,location,work_mode,posted_at,found_at,
                 salary_text,description,dedup_key,status,status_reason,updated_at)
                 VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
              (jid, j['platform'], j['url'], j.get('apply_url'), j.get('apply_type') or 'unknown', j['title'].strip(),
               j['company'].strip(), j.get('location'), j['work_mode'], j.get('posted_at'), t,
               j.get('salary_text'), j.get('description'), key,
               'duplicate' if dup else 'new', f'same as {dup[0]}' if dup else None, t))
    if j['platform'] == 'manual' or j.get('source') == 'manual':      # the user gave us this job themselves
        c.execute("UPDATE jobs SET source='manual' WHERE id=?", (jid,))
    event(c, jid, 'found', {'platform': j['platform']})
    return jid, True


def set_fields(c, jid, **kw):
    if not kw:
        return
    if 'status' in kw and kw['status'] not in STATUSES:
        raise ValueError(f"bad status {kw['status']}")
    if 'outcome' in kw and kw['outcome'] not in OUTCOMES:
        raise ValueError(f"bad outcome {kw['outcome']}")
    for k in ('fit_reasons',):
        if k in kw and not isinstance(kw[k], str):
            kw[k] = json.dumps(kw[k], ensure_ascii=False)
    kw['updated_at'] = now()
    prev = c.execute('SELECT status FROM jobs WHERE id=?', (jid,)).fetchone() if 'status' in kw else None
    cols = ','.join(f'{k}=?' for k in kw)
    n = c.execute(f'UPDATE jobs SET {cols} WHERE id=?', (*kw.values(), jid)).rowcount
    if not n:
        raise KeyError(jid)
    if 'status' in kw or 'outcome' in kw:
        event(c, jid, 'status', {**{k: kw[k] for k in ('status', 'status_reason', 'outcome') if k in kw},
                                 **({'from': prev['status']} if prev and prev['status'] != kw.get('status') else {})})
    if 'fit_score' in kw:
        event(c, jid, 'scored', {'fit': kw['fit_score']})
    if 'ats_after' in kw and kw['ats_after'] is not None:
        event(c, jid, 'ats', {'before': kw.get('ats_before'), 'after': kw['ats_after']})


def get(c, jid):
    r = c.execute('SELECT * FROM jobs WHERE id=?', (jid,)).fetchone()
    if not r:
        raise KeyError(jid)
    return dict(r)


def job_dir(jid):
    d = paths.out_dir() / re.sub(r'[^A-Za-z0-9_.-]+', '_', jid)
    d.mkdir(parents=True, exist_ok=True)
    return d
