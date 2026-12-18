"""The form-answer bank grows over time.

Every question a form asks is logged in the questions table. When the user answers one (dashboard or chat), the answer is
saved to answers.yaml `learned`, every open question that means the same thing is answered too, and jobs that were waiting
only on those questions go back to the ready queue. The applying agent calls `lookup` before asking the user anything.
"""
import json, re

import yaml

import db, paths

STOP = set('''a an the and or of to for in on at by with from as is are be been was were do does did you your yours we our
please kindly select choose enter provide state indicate specify describe tell us about what which whats how many much
have has had any this that these those if it its currently current there any will would can could should may might
following below above field required optional answer question yes no'''.split())
SYN = {'yrs': 'year', 'yr': 'year', 'years': 'year', 'experiences': 'experience', 'exp': 'experience',
       'authorised': 'authorized', 'authorisation': 'authorization', 'licence': 'license', 'organisation': 'organization',
       'salary': 'compensation', 'pay': 'compensation', 'ctc': 'compensation', 'wage': 'compensation',
       'relocating': 'relocate', 'relocation': 'relocate', 'sponsor': 'sponsorship', 'visa': 'sponsorship',
       'notice': 'notice', 'joining': 'start', 'join': 'start', 'commence': 'start', 'earliest': 'start',
       'cell': 'phone', 'mobile': 'phone', 'telephone': 'phone', 'e-mail': 'email', 'mail': 'email',
       'linkedin.com': 'linkedin', 'url': 'link', 'profile': 'link', 'website': 'link'}
THRESHOLD = 0.72


def tokens(q):
    t = re.sub(r'[^a-z0-9+#.\s-]', ' ', (q or '').lower())
    out = []
    for w in t.split():
        w = w.strip('.-')
        if not w or w in STOP:
            continue
        w = SYN.get(w, w)
        if len(w) > 4 and w.endswith('s') and not w.endswith('ss'):
            w = w[:-1]
        out.append(w)
    return out


def norm(q):
    return ' '.join(sorted(set(tokens(q))))


def similarity(a, b):
    A, B = set(tokens(a)), set(tokens(b))
    if not A or not B:
        return 0.0
    # Subject words (skills, tools, places) must match: "years with Python" is not "years with Java".
    return len(A & B) / len(A | B)


def _learned():
    try:
        return (yaml.safe_load(paths.f('answers.yaml').read_text()) or {}).get('learned') or {}
    except FileNotFoundError:
        return {}


def _write_learned(learned):
    """Rewrite only the `learned:` block (kept last in the file) so the user's comments elsewhere survive."""
    p = paths.f('answers.yaml')
    text = p.read_text()
    block = 'learned:                           # question -> your answer; grows as you answer new form questions\n' + ''.join(
        f'  {json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False)}\n' for k, v in learned.items())
    if re.search(r'^learned:', text, flags=re.M):
        text = re.sub(r'^learned:.*\Z', block, text, flags=re.S | re.M)
    else:
        text = text.rstrip('\n') + '\n\n' + block
    p.write_text(text)


def _fits_options(answer, options):
    if not options:
        return answer
    for o in options:
        if str(o).strip().lower() == str(answer).strip().lower():
            return o
    return None


def lookup(question, options=None, c=None):
    """Best saved answer for a question: {'answer', 'source', 'matched', 'score', 'fits_options'} or None."""
    best = None
    for q, a in _learned().items():
        s = 1.0 if norm(q) == norm(question) else similarity(q, question)
        if s >= THRESHOLD and (not best or s > best['score']):
            best = {'answer': a, 'source': 'learned', 'matched': q, 'score': round(s, 2)}
    own = c or db.connect()
    try:
        for r in own.execute("SELECT question, answer FROM questions WHERE confirmed=1 AND answer IS NOT NULL AND answer<>''"):
            s = 1.0 if norm(r['question']) == norm(question) else similarity(r['question'], question)
            if s >= THRESHOLD and (not best or s > best['score']):
                best = {'answer': r['answer'], 'source': 'confirmed', 'matched': r['question'], 'score': round(s, 2)}
    finally:
        if not c:
            own.close()
    if best:
        fit = _fits_options(best['answer'], options)
        best['fits_options'] = fit is not None
        if fit is not None:
            best['answer'] = fit
    return best


def log(c, job_id, question, answer, source, options=None, field_type=None):
    """Record a question seen on a form. Returns the question id."""
    j = c.execute('SELECT platform FROM jobs WHERE id=?', (job_id,)).fetchone()
    confirmed = 1 if source in ('bank', 'learned') else 0
    qid = c.execute('INSERT INTO questions(job_id,platform,question,answer,source,confirmed,ts,norm,options,field_type) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?)',
                    (job_id, j['platform'] if j else None, question, answer, source, confirmed, db.now(), norm(question),
                     json.dumps(options, ensure_ascii=False) if options else None, field_type)).lastrowid
    db.event(c, job_id, 'question', {'question': question[:200], 'source': source})
    return qid


def answer(c, qid, text):
    """User answered question `qid`: save to answers.yaml, answer every open question that means the same, unblock jobs."""
    r = c.execute('SELECT * FROM questions WHERE id=?', (qid,)).fetchone()
    if not r:
        raise KeyError(qid)
    text = str(text).strip()
    if not text:
        raise ValueError('empty answer')
    if r['answer_key']:
        import features   # a feature can own a key namespace, e.g. facts_gap.* (career audit) never goes to answers.yaml
        hook = next((fn for pre, fn in features.answer_handlers().items() if r['answer_key'].startswith(pre)), None)
        if hook:
            return hook(c, dict(r), text)
        set_key(r['answer_key'], text, 'you', 'confirmed on dashboard/chat')
        c.execute('UPDATE questions SET answer=?, confirmed=1 WHERE id=?', (text, qid))
        return {'ok': True, 'saved_as': r['answer_key'], 'answered_questions': 1, 'unblocked_jobs': []}
    learned = _learned()
    for k in list(learned):        # replace an older wording of the same question instead of duplicating it
        if norm(k) == r['norm'] or similarity(k, r['question']) >= 0.9:
            del learned[k]
    learned[r['question']] = text
    _write_learned(learned)
    same = [x['id'] for x in c.execute('SELECT id, question, norm FROM questions WHERE confirmed=0')
            if x['id'] == qid or x['norm'] == r['norm'] or similarity(x['question'], r['question']) >= THRESHOLD]
    for i in same:
        c.execute('UPDATE questions SET answer=?, confirmed=1 WHERE id=?', (text, i))
    jobs = [x[0] for x in c.execute(f"SELECT DISTINCT job_id FROM questions WHERE id IN ({','.join('?' * len(same))})", same)]
    unblocked = []
    for jid in jobs:
        j = c.execute('SELECT status, resume_path FROM jobs WHERE id=?', (jid,)).fetchone()
        if not j or j['status'] != 'needs_you':
            continue
        still = c.execute("SELECT COUNT(*) FROM questions WHERE job_id=? AND confirmed=0 AND source='needs_you'", (jid,)).fetchone()[0]
        if not still:
            db.set_fields(c, jid, status='tailored' if j['resume_path'] else 'shortlisted', status_reason='your answers were added')
            unblocked.append(jid)
    return {'ok': True, 'saved_as': r['question'], 'answered_questions': len(same), 'unblocked_jobs': unblocked}


def open_grouped(c):
    """Open questions, one row per distinct meaning, with how many jobs wait on it."""
    rows = c.execute("SELECT q.id,q.job_id,q.platform,q.question,q.answer,q.source,q.ts,q.norm,q.options,q.field_type,"
                     "q.answer_key,q.evidence,j.title,j.company,j.status FROM questions q LEFT JOIN jobs j ON j.id=q.job_id "
                     "WHERE q.confirmed=0 AND q.source IN ('needs_you','drafted') ORDER BY q.id DESC").fetchall()
    groups = []
    for r in rows:
        d = dict(r)
        d['options'] = json.loads(d['options']) if d['options'] else None
        g = next((g for g in groups if g['norm'] == d['norm'] or similarity(g['question'], d['question']) >= THRESHOLD), None)
        if g and not d['answer_key'] and not g['answer_key']:
            g['jobs'].append({'job_id': d['job_id'], 'title': d['title'], 'company': d['company'], 'status': d['status']})
            g['blocking'] += d['source'] == 'needs_you'
            continue
        d['jobs'] = [{'job_id': d['job_id'], 'title': d['title'], 'company': d['company'], 'status': d['status']}] if d['job_id'] else []
        d['blocking'] = int(d['source'] == 'needs_you')
        d['suggestion'] = d['answer'] if d['source'] == 'drafted' else None
        groups.append(d)
    for g in groups:
        g['jobs_waiting'] = len(g['jobs'])
    return groups


# ---------- structured answers (answers.yaml keys like identity.nationality) ----------

def _sources_path():
    return paths.home() / 'data' / 'answer_sources.json'


def sources():
    p = _sources_path()
    return json.loads(p.read_text()) if p.exists() else {}


def todo():
    """Every answers.yaml field still ASK, with its comment as a hint: [{'key': 'identity.nationality', 'hint': ...}]."""
    out, stack = [], []
    for line in paths.f('answers.yaml').read_text().splitlines():
        m = re.match(r'^(\s*)([A-Za-z0-9_]+):\s*(.*?)\s*(#.*)?$', line)
        if not m:
            continue
        ind = len(m[1]) // 2
        stack = stack[:ind] + [m[2]]
        if m[3] == 'ASK':
            out.append({'key': '.'.join(stack), 'hint': (m[4] or '').lstrip('# ').strip() or None})
    return out


def set_key(key, value, source=None, evidence=None):
    """Set a dotted key in answers.yaml, keeping comments and layout. Adds the key if its section exists but it doesn't."""
    import yamledit   # shared comment-preserving editor (also used by the dashboard settings page)
    try:
        yamledit.set_path(paths.f('answers.yaml'), key, value, create=False)
    except KeyError:
        raise KeyError(f'section {".".join(key.split(".")[:-1])} not found in answers.yaml') from None
    if source:
        s = sources()
        s[key] = {'source': source, 'evidence': (evidence or '')[:300], 'at': db.now()}
        _sources_path().parent.mkdir(parents=True, exist_ok=True)
        _sources_path().write_text(json.dumps(s, ensure_ascii=False, indent=1))
    return {'ok': True, 'key': key, 'value': value}


def suggest(c, key, question, value, source, evidence=None, options=None):
    """A likely answer that the user should confirm: shows in Questions with a one-click Confirm."""
    for r in c.execute("SELECT id FROM questions WHERE answer_key=? AND confirmed=0", (key,)):
        c.execute('DELETE FROM questions WHERE id=?', (r['id'],))
    qid = c.execute('INSERT INTO questions(job_id,platform,question,answer,source,confirmed,ts,norm,options,answer_key,evidence) '
                    'VALUES(NULL,NULL,?,?,?,0,?,?,?,?,?)',
                    (question, value, 'drafted', db.now(), norm(question),
                     json.dumps(options, ensure_ascii=False) if options else None, key,
                     f'{source}: {evidence}'[:400] if evidence else source)).lastrowid
    db.event(c, None, 'question', {'question': question[:200], 'source': 'suggested', 'key': key})
    return qid
