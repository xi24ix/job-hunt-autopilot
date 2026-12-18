"""The form-answer bank grows over time.

Every question a form asks is logged in the questions table. When the user answers one (dashboard or chat), the answer is
saved to answers.yaml `learned`, every open question that means the same thing is answered too, and jobs that were waiting
only on those questions go back to the ready queue. The applying agent calls `lookup` before asking the user anything.

Matching is strict on purpose: a wrong answer on a form is worse than asking again. Two questions match only when their
meaning key (`norm`) is identical. The key drops filler words and maps synonyms, but keeps everything that can flip an
answer: current / expected pay, monthly / yearly, sponsorship / authorization, "without sponsorship", countries, numbers,
over / under, yes-no / open question, "how many". Questions whose answer depends on the job ("authorized to work in this
country?", "why do you want to work here?") are saved with that job's country or company in the text, so the answer is
never reused for another country or employer. Follow-ups that mean nothing alone ("If yes, explain") are never reused.
"""
import datetime as dt, functools, json, re, unicodedata

import yaml

import db, paths, places

STOP = set('''a an the and or of to for in on at by with from as is are be been being was were do does did you your yours we
our ours us i me my it its please kindly select choose enter provide state indicate specify describe tell about what which
whats how many much have has had having any this that these those if there will would can could should shall may might
following field required optional answer question yes no hold possess confirm'''.split())
# Words that never change the answer. Some only count as filler next to certain subjects (see _key).
FILLER = set('''professional overall total ever approximately approx exact exactly number level
position role job candidate applicant hands-on link completed attained obtained age old full'''.split())
SYN = {'yrs': 'year', 'yr': 'year', 'years': 'year', 'experiences': 'experience', 'exp': 'experience',
       'authorised': 'authorized', 'authorisation': 'authorization', 'licence': 'license', 'organisation': 'organization',
       'driver': 'driving', 'drivers': 'driving', 'salary': 'compensation', 'pay': 'compensation', 'ctc': 'compensation',
       'wage': 'compensation', 'remuneration': 'compensation', 'package': 'compensation', 'earnings': 'compensation',
       'expectation': 'expected', 'expectations': 'expected', 'expect': 'expected', 'desired': 'expected', 'target': 'expected',
       'present': 'current', 'currently': 'current', 'now': 'current', 'presently': 'current',
       'relocating': 'relocate', 'relocation': 'relocate', 'need': 'require', 'needs': 'require', 'requires': 'require',
       'requiring': 'require', 'needing': 'require', 'open': 'willing', 'prepared': 'willing', 'happy': 'willing',
       'previously': 'before', 'previous': 'before', 'past': 'before', 'former': 'before', 'formerly': 'before',
       'mobile': 'phone', 'cell': 'phone', 'telephone': 'phone', 'mail': 'email', 'e-mail': 'email', 'url': 'link',
       'profile': 'link', 'citizens': 'citizen', 'nationals': 'citizen', 'national': 'citizen', 'working': 'work',
       'travelling': 'travel', 'traveling': 'travel', 'proficiency': 'level', 'fluency': 'level', 'degrees': 'degree'}
# Phrases rewritten before splitting into words, in order.
PHRASES = [(re.compile(p, re.I), r) for p, r in [
    (r"\((?:\s*(?:e\.?g\.?|i\.?e\.?|for example|such as|ex[.:]))[^)]*\)", ' '),
    (r"[’']s\b", ''), (r"[’']", ''),
    (r'\bus\$|\$', ' usd '), (r'£', ' gbp '), (r'€', ' eur '), (r'₹', ' inr '),
    (r'\bcctc\b', ' current salary '), (r'\bectc\b', ' expected salary '),
    # phrases that only point at the job on screen (its country / company is added by `scoped`)
    (r'\b(?:in\s+)?(?:the\s+)?(?:country|location|state|city|place)\s+(?:in\s+which|where|that|of|for)\s+(?:this|the)\s+'
     r'(?:job|role|position|work|office|vacancy)\b(?:\s+(?:is|will\s+be)\b)?(?:\s+(?:located|based|performed|advertised|posted))?(?:\s+in)?', ' '),
    (r'\bin\s+(?:this|the\s+job|the\s+hiring)\s+country\b', ' '),
    (r'\b(?:for|about|in|to|with)\s+(?:this|the)\s+(?:role|position|job|opportunity|vacancy)\b', ' '),
    (r'\b(?:options?|choices?|list|boxes|box|information|details|statements?)\s+(?:below|above)\b', ' '),
    (r'\(\s*job in\s+', '('),
    # work authorization, sponsorship and visa are three different questions
    (r'\bwithout\s+(?:(?:the\s+)?need(?:ing)?\s+(?:for\s+|of\s+)?|requiring\s+|any\s+|an?\s+|employer\s+|company\s+|current\s+or\s+future\s+)*'
     r'(?:work\s+|employment\s+|visa\s+|employer\s+|company\s+)*sponsorship\b', ' nosponsorship '),
    (r'\b(?:now|currently|at\s+present)\s*,?\s*(?:and\s*/?\s*)?or\s+(?:at\s+any\s+time\s+)?in\s+the\s+(?:near\s+)?future\b', ' future '),
    (r'\bin\s+the\s+(?:near\s+)?future\b', ' future '),
    (r'\b(?:visa|work\s+permit|work\s+visa)\s+sponsorship\b|\bsponsorship\s+(?:for|of|to\s+(?:obtain|get|maintain|extend|renew))\s+'
     r'(?:an?\s+|your\s+|the\s+)?(?:\w+\s+)?(?:visa|work\s+permit)(?:\s+status)?\b', ' sponsorship '),
    (r'\bsponsor(?:ed|ing)?\b(?:\s+(?:an?|your|you)\b)*(?:\s+(?:for\s+)?(?:an?\s+)?(?:work\s+|employment\s+)?(?:visa|permit)\b)?', ' sponsorship '),
    (r'\b(?:work|employment|residence|residency)\s+(permit|visa)\b', r' \1 '),
    (r'\b(?:legal(?:ly)?\s+|lawful(?:ly)?\s+)?(?:have\s+the\s+)?(?:(?:the\s+)?right|eligible|eligibility|entitled|permitted|permission|allowed|'
     r'authori[sz]ed|authori[sz]ation|able\s+legally|legally\s+able|legally)\s+to\s+(?:live\s+and\s+)?(?:work|be\s+employed)\b', ' authorized '),
    (r'\b(?:work|employment)\s+authori[sz]ation\b|\bauthori[sz]ed\s+for\s+employment\b', ' authorized '),
    # start date / notice period
    (r'\b(?:when|how\s+soon)\s+(?:can|could|would|are|will)\s+you\s+(?:be\s+)?(?:able\s+to\s+|available\s+to\s+|available\s+|free\s+to\s+)?'
     r'(?:start|join|commence|begin)?(?:\s+work(?:ing)?)?\b', ' startdate '),
    (r'\b(?:earliest\s+)?(?:possible\s+)?(?:(?:available|availability|preferred|expected|desired|potential|earliest)\s+)*'
     r'(?:(?:start(?:ing)?|joining|commencement)\s+date|date\s+of\s+joining|date\s+(?:available|you\s+can\s+(?:start|join))|available\s+from'
     r'|availability\s+to\s+(?:start|join)|available\s+start(?:\s+date)?)\b(?:\s+(?:to|for)\s+(?:start|join|work))?', ' startdate '),
    (r'\bhow\s+(?:much|long\s+is(?:\s+your)?)\s+(?=(?:\w+\s+)?notice\b)', ' '),
    (r'\bnotice\b(?!\s*period)(?=.*\b(?:give|serve|current|employer|require|need)\b)', ' notice period '),
    (r'\bnotice\s+period\b(?:.*\b(?:to\s+give|to\s+serve|with\s+your\s+(?:current\s+)?employer)\b)?', ' notice period '),
    # pay periods
    (r'\b(?:per|a|each)\s+month\b|/\s*(?:month|mo)\b|\bp\.?m\.?\b(?=\s*[)?]|$)', ' monthly '),
    (r'\b(?:per|a|each)\s+(?:year|annum)\b|/\s*(?:year|yr)\b|\bp\.?a\.?\b(?=\s*[)?]|$)|\b(?:annual(?:ly|ized|ised)?|yearly)\b', ' annual '),
    (r'\b(?:per|an)\s+hour\b|/\s*(?:hour|hr)\b', ' hourly '), (r'\bper\s+day\b|/\s*day\b', ' daily '),
    # over / under
    (r'\b(\d+)\s*(?:years?|yrs?)\s+(?:of\s+age|old)\b', r' \1 '),
    (r'\b(\d+)\s*(?:years?)?\s+(?:or|and)\s+(?:older|above|over|more)\b', r' over \1 '),
    (r'\b(?:at\s+least|over|above|older\s+than|more\s+than|minimum(?:\s+of)?)\s+(?:the\s+age\s+of\s+)?(\d+)', r' over \1 '),
    (r'\b(?:under|below|younger\s+than|less\s+than|fewer\s+than)\s+(?:the\s+age\s+of\s+)?(\d+)', r' under \1 '),
    (r'(?<=\d),(?=\d{3}\b)', ''), (r'\b(full|part)[\s-]+time\b', r' \1time '),
    (r'\bon[\s-]site\b|\bin[\s-](?:office|person)\b|\bin\s+the\s+office\b', ' onsite '),
    (r'\bpin\s*code\b|\bzip\s*code\b|\bpostal\s*code\b|\bpost\s*code\b|\bpostcode\b|\bzip\b', ' postalcode '),
]]
_YESNO = re.compile(r'(?:^|[.!?:;)\n]\s*|,\s*(?:and\s+)?)(?:please\s+(?:confirm|indicate|state)\s+(?:if|whether|that)\s+)?'
                    r'(?:do|does|did|are|is|am|was|were|will|would|have|has|had|can|could|may|should|shall|'
                    r'willing|able|authori[sz]ed|legally|comfortable|eligible|require|requires|need)\b', re.I)
_COUNT = re.compile(r'\bhow\s+many\b|\b(?:total\s+)?number\s+of\b', re.I)
# A follow-up that means nothing without the question before it.
_FOLLOWUP = re.compile(r'^\W*(?:if\s+(?:yes|no|so|not|other|any|applicable|selected|you\s+(?:answered|selected|chose|said|ticked|responded))\b'
                       r'|(?:please\s+)?(?:explain|specify|elaborate|clarify|describe|provide\s+(?:more\s+)?details|give\s+details|details|comments?|'
                       r'explanation|reason|other|others|notes?)\b(?:\s+(?:here|below|why|your\s+answer|the\s+above|above|if\s+(?:yes|no|applicable|any)))*\W*$)', re.I)
_PLACE_HERE = re.compile(r'\b(?:this|the\s+(?:job|work|office|role|position)(?:[’\']?s)?|job[’\']?s|our)\s+(?:location|site|office|area|city|region)\b|\bcommut|'
                         r'\b(?:location|city|place|area)\s+(?:of|for|where)\s+(?:this|the)\s+(?:job|role|position|office)\b', re.I)
_COMPANY = re.compile(
    r'\bwhy\b.*\b(?:us|here|join|role|position|job|opportunity|company|organi[sz]ation|team|work|apply|applying|applied|interested)\b|'
    r'\b(?:interests?|attracts?|excites?|motivat\w+|draws?|drew)\s+(?:you|to\b|for\b)|\bmakes?\s+you\s+(?:a|an|the)\b.*\b(?:fit|candidate|match)\b|'
    r'\b(?:interested\s+in|interest\s+in|know\s+about|contribute\s+to)\s+(?:us|our|this|the|joining|working)\b|\bcover\s+letter\b|'
    r'\b(?:work(?:ed|ing)?|employed|applied|interview(?:ed)?|relatives?|family|friends?|anyone|someone|referred|referral|employees?|'
    r'non-?compete|conflicts?\s+of\s+interest)\b.*\b(?:us|here|(?:our|this|the)\s+(?:company|organi[sz]ation|firm|group|bank|team|business|employer))\b', re.I)
_LEAVING = re.compile(r'\b(?:leav(?:e|ing)|left|change\s+jobs?|looking\s+for\s+a\s+(?:new|change))\b', re.I)
THRESHOLD = 0.72


# ---------- meaning of a question ----------

@functools.lru_cache(maxsize=1)
def _country_rx():
    """({name: country}, regex) for country names and nationality words. Not cities: "in Dubai" is not "in the UAE"."""
    d = places._data()
    names = {a: k for a, k in {**d['people'], **d['names']}.items() if a not in ('us', 'u.s', 'u.s.')}
    return names, re.compile(r'(?<![\w-])(?:the\s+)?(' + '|'.join(re.escape(a) for a in sorted(names, key=len, reverse=True)) +
                             r')(?:\s+of\s+america)?(?![\w-])', re.I)


def _countries(text):
    """Country names (and 'the US') -> one marked spelling each (_united_kingdom), so 'UK' = 'United Kingdom' and
    'join us' is not a country."""
    text = re.sub(r'\b(?:E\.?U\.?|EEA|[Ee]uropean [Uu]nion)(?!\w)', ' _eu ', text)
    text = re.sub(r'\bU\.?K\.?(?!\w)', ' united kingdom ', text)
    text = re.sub(r'\bU\.?A\.?E\.?(?!\w)', ' united arab emirates ', text)
    text = re.sub(r'\bU\.?S\.?(?:A\.?)?(?![\w$])|\b(?:the|in)\s+u\.?s\.?(?:a\.?)?(?=\s*(?:[?.,;)]|$|without|with|for|and|or|now|legally))',
                  ' united states ', text)
    names, rx = _country_rx()
    return rx.sub(lambda m: ' _' + names[m.group(1).lower()].replace(' ', '_') + ' ', text)


def _words(q):
    """All meaningful words of a question in order, synonyms mapped (no filler decision yet)."""
    t = _countries(unicodedata.normalize('NFKC', str(q or '')))
    for rx, rep in PHRASES:
        t = rx.sub(rep, t)
    t = re.sub(r'[^\w+#.\s-]', ' ', t.lower())
    out = []
    for w in t.split():
        w = w.strip('.-')
        if not w.strip('_') or w in STOP:
            continue
        if w[0] == '_':                      # a country
            out.append(w)
            continue
        w = SYN.get(w, w)
        if len(w) > 4 and w.endswith('s') and not w.endswith(('ss', 'us', 'is')):
            w = SYN.get(w[:-1], w[:-1])
        out.append(w)
    return out


def tokens(q):
    return _words(q)


def _key(q):
    """The meaning key: equal keys = the same question. Empty only for an empty question."""
    W = set(_words(q))
    drop = set(FILLER)
    if 'year' in W or 'authorized' in W or 'nosponsorship' in W:
        drop.add('work')
    if 'experience' in W:
        drop.add('work')
    if 'sponsorship' in W or 'nosponsorship' in W:
        drop |= {'visa', 'permit', 'status', 'work', 'employment', 'employer', 'company', 'legally', 'immigration', 'obtain',
                 'continue', 'type', 'support', 'assistance'}
    if 'authorized' in W:
        drop |= {'legally', 'lawfully', 'legal', 'employment'}
    # "current" changes the answer for pay, sponsorship and who you work for; elsewhere it is filler
    if not W & {'compensation', 'sponsorship', 'employed', 'employer', 'company', 'work', 'working', 'before'}:
        drop.add('current')
    if 'authorized' in W:
        drop.add('current')
    if 'startdate' in W:
        drop |= {'earliest', 'expected', 'possible', 'date', 'available', 'new'}
        if W & {'job', 'position', 'role', 'employer', 'company'}:      # "start date of your current job" is history
            drop -= {'current', 'job', 'position', 'role'}
    if 'title' in W:                         # "Title" (Mr / Ms) is not "Job title"
        drop -= {'job', 'position', 'role'}
    if 'compensation' in W:
        drop.discard('total')
    if 'onsite' in W or 'remote' in W or 'hybrid' in W:
        drop.add('work')
    if 'comfortable' in W and ('commuting' in W or 'commute' in W):
        W = (W - {'commuting'}) | {'commute'}
    K = W - drop or W
    if not K:                                # only stop words ("How do you do?"): the plain text is the key
        K = set(re.findall(r'\w+', str(q or '').lower()))
        return K
    if _YESNO.search(str(q or '').strip()) and not _COUNT.search(q):
        K = K | {'yn'}
    elif _COUNT.search(str(q or '')) and 'year' not in K:
        K = K | {'howmany'}
    return K


@functools.lru_cache(maxsize=4096)
def norm(q):
    return ' '.join(sorted(_key(q)))


def overlap(a, b):
    """Plain word overlap (0-1). For spotting near-duplicate wordings; never use it to reuse an answer."""
    A, B = set(_words(a)), set(_words(b))
    return len(A & B) / len(A | B) if A and B else 0.0


def similarity(a, b):
    """1.0 when both questions mean the same; otherwise the word overlap, always below THRESHOLD."""
    n = norm(a)
    if n and n == norm(b):
        return 1.0
    return min(overlap(a, b), THRESHOLD - 0.02)


def is_followup(q):
    """'If yes, please explain': no meaning without the question before it, so its answer is never reused."""
    return bool(_FOLLOWUP.match(str(q or '')))


def _job_place(j, whole=False):
    """Country of a job ('United Kingdom'), or its whole location text. None for remote / unknown."""
    loc = re.sub(r'(?i)\b(?:fully\s+)?(?:remote|hybrid|on-?site)\b|[()]', ' ', (j or {}).get('location') or '')
    loc = re.sub(r'\s+', ' ', loc).strip(' ,;:-/|')
    if not loc:
        return None
    if whole:
        return loc
    p = places.resolve(loc)
    if p.countries:
        return ' / '.join(places.title(k) for k in sorted(p.countries))
    if p.regions or p.worldwide:
        return None
    return re.split(r'[,|/]', loc)[-1].strip() or None      # a town the plugin does not know: its own name


def scoped(q, job=None):
    """The question as it is saved and compared: when its answer depends on the job, the job's country, location or
    company is added, e.g. 'Will you require sponsorship? (job in United Kingdom)'. `job`: dict with location, company."""
    q = str(q or '').strip()
    if not job or re.search(r'\((?:job in|at) [^)]+\)$', q):
        return q
    W = set(_words(q))
    if W & {'authorized', 'sponsorship', 'nosponsorship', 'visa', 'permit'}:
        if not any(w[0] == '_' for w in W) and (p := _job_place(job)):
            return f'{q} (job in {p})'
    elif _PLACE_HERE.search(q) and (p := _job_place(job, whole=True)):
        return f'{q} (job in {p})'
    elif _COMPANY.search(q) and not _LEAVING.search(q) and (job.get('company') or '').strip():
        return f"{q} (at {re.sub(r'[()]', ' ', job['company']).strip()})"
    return q


def _job(c, job_id):
    r = c.execute('SELECT id, location, company, platform FROM jobs WHERE id=?', (job_id,)).fetchone() if job_id else None
    return dict(r) if r else None


def _meaning(c, r):
    """Meaning key of a questions row (give the job's location and company as jloc / jco when the query joined them),
    with its job taken into account. None = never the same as another question."""
    if is_followup(r['question']):
        return None
    j = {'location': r['jloc'], 'company': r['jco']} if 'jloc' in r.keys() else _job(c, r['job_id'])
    return norm(scoped(r['question'], j))


ROWS = ('SELECT q.*, j.location AS jloc, j.company AS jco FROM questions q LEFT JOIN jobs j ON j.id=q.job_id ')


def _is_secret(question, field_type=None):
    from features.apply_safety import is_secret
    return is_secret(question, field_type)


SECRET_MSG = ('password / one-time code fields are never stored or typed by the plugin: the user fills them in on the page')


# ---------- answers.yaml `learned` ----------

def _plain(v):
    """YAML turns a bare Yes into True and 2027-01-05 into a date: give back what the user wrote."""
    if isinstance(v, bool):
        return 'Yes' if v else 'No'
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat()
    return v


def _learned():
    try:
        L = (yaml.safe_load(paths.f('answers.yaml').read_text()) or {}).get('learned') or {}
    except FileNotFoundError:
        return {}
    return {str(_plain(k)): _plain(v) for k, v in L.items()} if isinstance(L, dict) else {}


def _write_learned(learned):
    """Rewrite only the `learned:` block; comments and every other section (before or after it) stay as they are."""
    p = paths.f('answers.yaml')
    text = p.read_text()
    head = 'learned:' if learned else 'learned: {}'
    block = [f'{head:<34} # question -> your answer; grows as you answer new form questions'] + [
        f'  {json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False, default=str)}' for k, v in learned.items()]
    lines = text.rstrip('\n').split('\n')
    at = next((i for i, ln in enumerate(lines) if re.match(r'learned\s*:', ln)), None)
    if at is None:
        lines += ['', *block]
    else:
        last = at                            # the block ends at its last indented line before the next section
        for i in range(at + 1, len(lines)):
            if re.match(r'[^\s#]', lines[i]):
                break
            if re.match(r'\s+\S', lines[i]):
                last = i
        lines[at:last + 1] = block
    text = '\n'.join(lines) + '\n'
    tmp = p.with_name(p.name + '.tmp')
    tmp.write_text(text)
    tmp.replace(p)


def _fits_options(answer, options):
    if not options:
        return answer
    flat = lambda x: re.sub(r'\s+', ' ', str(_plain(x))).strip().rstrip('.').lower()   # noqa: E731
    return next((o for o in options if flat(o) == flat(answer)), None)


def _stale(question, answer):
    """A saved start date that has passed is no answer any more."""
    if 'startdate' not in _words(question):
        return False
    m = re.fullmatch(r'\s*(\d{4}-\d{2}-\d{2})\s*', str(answer))
    try:
        return bool(m) and dt.date.fromisoformat(m[1]) < dt.date.today()
    except ValueError:
        return False


def lookup(question, options=None, c=None, job_id=None):
    """Saved answer for this question or a reworded one: {'answer', 'source', 'matched', 'score', 'fits_options'} or None.
    Give job_id whenever there is one: questions about "this country" or "this company" only match the same country/company."""
    if _is_secret(question):
        return None
    own = c or db.connect()
    best = None
    try:
        if is_followup(question):            # only the same text on the same job (an application that is being resumed)
            rows = own.execute("SELECT DISTINCT answer FROM questions WHERE job_id=? AND question=? AND confirmed=1 AND answer<>''",
                               (job_id, question)).fetchall() if job_id else []
            if len(rows) == 1:
                best = {'answer': rows[0][0], 'source': 'confirmed', 'matched': question, 'score': 1.0}
        else:
            n = norm(scoped(question, _job(own, job_id)))
            for q, a in _learned().items():
                if n and norm(q) == n and not _stale(q, a):
                    best = {'answer': a, 'source': 'learned', 'matched': q, 'score': 1.0}
                    break
    finally:
        if not c:
            own.close()
    if best:
        fit = _fits_options(best['answer'], options)
        best['fits_options'] = fit is not None
        if fit is not None:
            best['answer'] = fit
    return best


LOG_SOURCES = ('bank', 'learned', 'drafted', 'needs_you')


def log(c, job_id, question, answer, source, options=None, field_type=None):
    """Record a question seen on a form. Returns the question id. The same question logged again for a job (a resumed
    application) updates its row instead of adding another."""
    if _is_secret(question, field_type):
        raise ValueError(SECRET_MSG)
    if source not in LOG_SOURCES:
        raise ValueError(f"source must be one of {', '.join(LOG_SOURCES)}")
    j = _job(c, job_id)
    confirmed = 1 if source in ('bank', 'learned') else 0
    vals = (answer, source, confirmed, db.now(), norm(scoped(question, j)),
            json.dumps(options, ensure_ascii=False) if options else None, field_type)
    old = c.execute('SELECT id FROM questions WHERE job_id=? AND question=? AND answer_key IS NULL ORDER BY id DESC LIMIT 1',
                    (job_id, question)).fetchone() if job_id else None
    if old:
        qid = old['id']
        c.execute('UPDATE questions SET answer=?, source=?, confirmed=?, ts=?, norm=?, options=COALESCE(?,options), '
                  'field_type=COALESCE(?,field_type) WHERE id=?', (*vals, qid))
    else:
        qid = c.execute('INSERT INTO questions(job_id,platform,question,answer,source,confirmed,ts,norm,options,field_type) '
                        'VALUES(?,?,?,?,?,?,?,?,?,?)', (job_id, j['platform'] if j else None, question, *vals)).lastrowid
    db.event(c, job_id, 'question', {'question': question[:200], 'source': source})
    return qid


def answer(c, qid, text):
    """User answered question `qid`: save to answers.yaml, answer every open question that means the same, unblock jobs."""
    r = c.execute('SELECT * FROM questions WHERE id=?', (qid,)).fetchone()
    if not r:
        raise KeyError(str(qid))
    text = str(_plain(text)).strip()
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
    if _is_secret(r['question'], r['field_type']):
        raise ValueError(SECRET_MSG)
    key = _meaning(c, r)
    if key is None:              # "If yes, explain": used for this job only, never for another form
        saved, same = None, [qid]
    else:
        saved = scoped(r['question'], _job(c, r['job_id']))
        learned = {k: v for k, v in _learned().items() if norm(k) != key}   # replace an older wording of the same question
        learned[saved] = text
        _write_learned(learned)
        same = [x['id'] for x in c.execute(ROWS + 'WHERE q.confirmed=0 AND q.answer_key IS NULL').fetchall()
                if x['id'] == qid or _meaning(c, x) == key]
        if qid not in same:      # answered before, changed now
            same.append(qid)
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
    return {'ok': True, 'saved_as': saved, 'answered_questions': len(same), 'unblocked_jobs': unblocked,
            **({} if saved else {'note': 'used for this application only (the question has no meaning on its own)'})}


def open_grouped(c):
    """Open questions, one row per distinct meaning, with how many jobs wait on it."""
    rows = c.execute("SELECT q.id,q.job_id,q.platform,q.question,q.answer,q.source,q.ts,q.norm,q.options,q.field_type,"
                     "q.answer_key,q.evidence,j.title,j.company,j.status,j.location AS jloc,j.company AS jco FROM questions q LEFT JOIN jobs j ON j.id=q.job_id "
                     "WHERE q.confirmed=0 AND q.source IN ('needs_you','drafted') ORDER BY q.id DESC").fetchall()
    groups, by_key = [], {}
    for r in rows:
        d = {k: r[k] for k in r.keys() if k not in ('jloc', 'jco')}
        d['options'] = json.loads(d['options']) if d['options'] else None
        key = None if d['answer_key'] else _meaning(c, r)
        d['norm'] = key or d['norm']
        g = by_key.get(key) if key else None
        if g:
            g['jobs'].append({'job_id': d['job_id'], 'title': d['title'], 'company': d['company'], 'status': d['status']})
            g['blocking'] += d['source'] == 'needs_you'
            continue
        d['jobs'] = [{'job_id': d['job_id'], 'title': d['title'], 'company': d['company'], 'status': d['status']}] if d['job_id'] else []
        d['blocking'] = int(d['source'] == 'needs_you')
        d['suggestion'] = d['answer'] if d['source'] == 'drafted' else None
        groups.append(d)
        if key:
            by_key[key] = d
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
