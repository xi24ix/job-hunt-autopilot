"""SQLite store for the job-hunt autopilot. Stdlib only."""
import sqlite3, json, os, re, datetime as dt, unicodedata
from pathlib import Path

import paths

SCHEMA = '''
CREATE TABLE IF NOT EXISTS jobs(
  id TEXT PRIMARY KEY,            -- platform:native_id
  platform TEXT NOT NULL,         -- linkedin | bayt | gulftalent | naukrigulf | indeed | remotive | remoteok | himalayas | wwr | greenhouse | lever | ashby | direct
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
'''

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
    return c


_SUFFIX = re.compile(r'\b(co|company|corp|corporation|inc|llc|ltd|limited|plc|group|holding|holdings|wll|w\.l\.l|kscc|k\.s\.c\.c|kscp|k\.s\.c\.p|kpsc|sak|s\.a\.k|est|establishment|gmbh|bv|sa|ag)\b\.?')
_SENIOR = re.compile(r'\b(sr|senior|jr|junior|lead|principal|head|chief|i{1,3}|iv)\b\.?')


def norm(s):
    s = unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode().lower()
    s = re.sub(r'[^a-z0-9 ]+', ' ', s)
    return re.sub(r'\s+', ' ', s).strip()


def norm_company(s):
    return re.sub(r'\s+', ' ', _SUFFIX.sub(' ', norm(s))).strip()


def dedup_key(title, company, location=''):
    t = re.sub(r'\s+', ' ', _SENIOR.sub(' ', norm(title))).strip()
    city = norm(location).split(' ')[0] if location else ''
    return f'{norm_company(company)}|{t}|{city}'


def event(c, job_id, kind, detail=None):
    c.execute('INSERT INTO events(job_id,ts,kind,detail) VALUES(?,?,?,?)',
              (job_id, now(), kind, json.dumps(detail, ensure_ascii=False) if detail is not None else None))


def upsert_job(c, j):
    """Insert a newly found job. Returns (id, created:bool). Never overwrites progress on existing rows."""
    need = ['platform', 'url', 'title', 'company']
    miss = [k for k in need if not j.get(k)]
    if miss:
        raise ValueError(f'missing fields {miss}')
    jid = j.get('id') or f"{j['platform']}:{j.get('native_id') or norm(j['url'])[-60:]}"
    if c.execute('SELECT 1 FROM jobs WHERE id=?', (jid,)).fetchone():
        return jid, False
    key = dedup_key(j['title'], j['company'], j.get('location', ''))
    dup = c.execute("SELECT id FROM jobs WHERE dedup_key=? AND id<>?", (key, jid)).fetchone()
    t = now()
    c.execute('''INSERT INTO jobs(id,platform,url,apply_url,apply_type,title,company,location,work_mode,posted_at,found_at,
                 salary_text,description,dedup_key,status,status_reason,updated_at)
                 VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
              (jid, j['platform'], j['url'], j.get('apply_url'), j.get('apply_type', 'unknown'), j['title'].strip(),
               j['company'].strip(), j.get('location'), j.get('work_mode', 'unknown'), j.get('posted_at'), t,
               j.get('salary_text'), j.get('description'), key,
               'duplicate' if dup else 'new', f'same as {dup[0]}' if dup else None, t))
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
    cols = ','.join(f'{k}=?' for k in kw)
    n = c.execute(f'UPDATE jobs SET {cols} WHERE id=?', (*kw.values(), jid)).rowcount
    if not n:
        raise KeyError(jid)
    if 'status' in kw or 'outcome' in kw:
        event(c, jid, 'status', {k: kw[k] for k in ('status', 'status_reason', 'outcome') if k in kw})


def get(c, jid):
    r = c.execute('SELECT * FROM jobs WHERE id=?', (jid,)).fetchone()
    if not r:
        raise KeyError(jid)
    return dict(r)


def job_dir(jid):
    d = paths.out_dir() / re.sub(r'[^A-Za-z0-9_.-]+', '_', jid)
    d.mkdir(parents=True, exist_ok=True)
    return d
