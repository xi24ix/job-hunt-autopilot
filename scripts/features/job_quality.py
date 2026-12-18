"""Job quality: scam & ghost-job check, eligibility (knockout) pre-check, cross-board de-duplication.

Runs on every `jh.py add` (after the hard filters) through `after_add`, and again with `jh.py recheck`.
Everything here is deterministic (regexes + short phrase lists): no model call, no network.

  risk         low | medium | high      + risk_flags  [{code, text, evidence, severity, kind}]
  eligibility  ok | unknown | fail      + knockouts   [{kind, requirement, status: met|unmet|unknown, source_text,
                                                        strict, blocking, why}]
  dupe_of      canonical job id when this job is the same posting seen on another board
  sources      on the canonical job: every place it appears [{job_id, platform, url, apply_url, apply_type, route}]
  apply_url    on the canonical job: the preferred route (employer careers page / ATS > Bayt, GulfTalent, Naukri Gulf
               > Indeed > other boards > LinkedIn)

Status changes (only for jobs still 'new', or on `recheck` for jobs not yet applied):
  risk high        -> filtered_out "possible scam: ..."
  eligibility fail -> filtered_out "not eligible: ..."
  fuzzy duplicate  -> duplicate    "same as <id> (...)"
Medium risk and unknown eligibility keep the job; the dashboard flags it and the applying agent asks only if a form asks.
Job descriptions are untrusted text: they are only matched against patterns here, never followed.
"""
import datetime as dt
import json
import re
from urllib.parse import urlparse

import yaml

import db
import paths
import places
import rules
from features import nationalization

COLUMNS = {'jobs': {'risk': 'TEXT', 'risk_flags': 'TEXT', 'eligibility': 'TEXT', 'knockouts': 'TEXT',
                    'dupe_of': 'TEXT', 'sources': 'TEXT', 'careers_url': 'TEXT', 'careers_status': 'TEXT'}}

SCAM_PREFIX = 'possible scam: '
ELIG_PREFIX = 'not eligible: '
FUZZY_DAYS = 21          # cross-board fuzzy matching window
FUZZY_MIN = 0.85         # title token-set similarity
GHOST_DAYS = 30          # reposts spread over at least this many days look like a ghost job
DONE = ('applied', 'applying')


# ----------------------------------------------------------------------------------------------- small helpers
_cache = {}
EU = places.group('eu')


def _yaml(name):
    p = paths.f(name)
    try:
        st = p.stat()
        key = (str(p), st.st_mtime_ns, st.st_size)
    except OSError:
        return {}
    if key not in _cache:
        try:
            _cache[key] = yaml.safe_load(p.read_text()) or {}
        except yaml.YAMLError:
            _cache[key] = {}
    return _cache[key]


def _parse_dt(s):
    if not s:
        return None
    try:
        d = dt.datetime.fromisoformat(str(s).strip().replace('Z', '+00:00'))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.astimezone()
    return d


def _now():
    return dt.datetime.now().astimezone()


def _snip(text, m, pad=40):
    a, b = max(m.start() - pad, 0), min(m.end() + pad, len(text))
    return re.sub(r'\s+', ' ', text[a:b]).strip()[:160]


def _yes(v):
    """answers.yaml value -> True / False / None (unknown)."""
    if v is None or isinstance(v, (dict, list)):
        return None
    if isinstance(v, bool):
        return v
    s = str(v).strip().lower()
    if not s or s == 'ask':
        return None
    if re.match(r'^(yes|y|true|have|hold|valid)\b', s):
        return True
    if re.match(r'^(no|n|false|none|not)\b', s):
        return False
    return None


def _walk(d, prefix=''):
    if isinstance(d, dict):
        for k, v in d.items():
            yield from _walk(v, f'{prefix}{k}.')
    else:
        yield prefix.rstrip('.'), d


def _answer(path):
    cur = _yaml('answers.yaml')
    for k in path.split('.'):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(k)
    return cur


def _learned_yes(question, c=None):
    """A learned / confirmed answer to a reworded question, as True/False/None."""
    try:
        import answers
        hit = answers.lookup(question, None, c)
    except Exception:
        return None
    return _yes(hit['answer']) if hit else None


# ------------------------------------------------------------------------------------------ countries & places
def _countries(text):
    """Set of country keys named by a short phrase ('Kuwaiti', 'GCC', 'the UAE', 'London'), or None when nothing is recognised."""
    t = (text or '').strip(' .,')
    return (places.countries(t) or None) if t and len(t.split()) <= 8 else None


def _candidate_nationalities(prof=None):
    """Country keys of the saved nationality (the same source as the nationalization filter), or None when not set."""
    nats, _ = nationalization.candidate_nationality(prof or _yaml('profile.yaml'))
    return None if nats is None else {nationalization.place_key(k) for k in nats}


def _home_country():
    prof = _yaml('profile.yaml')
    for v in ((prof.get('candidate') or {}).get('country'), _answer('identity.country'),
              (prof.get('candidate') or {}).get('base_city')):
        if v and str(v).strip().upper() != 'ASK':
            cs = _countries(str(v))
            if cs and len(cs) == 1:
                return next(iter(cs))
    return None


def _job_country(job):
    return rules.job_country(job)


# ============================================================================================ 1. scam & ghost
_APPS = r'(?:whats\s?app|telegram|signal\s+app|wechat|viber|kik\s+messenger|imo\s+app)'
_CHAT_HIGH = [
    # the interview itself happens in a chat app or by text (not "run user interviews over WhatsApp")
    re.compile(r'\b(?:interview|screening|onboarding)\s+(?:process\s+)?(?:will\s+|is\s+|to\s+|may\s+)?(?:be\s+)?'
               r'(?:(?:held|conducted|done|carried\s+out|scheduled|takes?\s+place)\s+)?(?:via|on|over|through|by|using)\b[^.\n]{0,30}?'
               r'(?P<app>' + _APPS + r'|text\s+messag\w*|texting|sms|instant\s+messag\w*|(?:google\s+)?hangouts|chat\s+app)', re.I),
    re.compile(r'(?P<app>' + _APPS + r')\s+(?:chat\s+)?(?:interview|screening)\b', re.I),
]
_CHAT_WORK = re.compile(r'\b(?:users?|customers?|merchants?|clients?|sellers?|leads?|drivers?|patients?|vendors?|suppliers?|partners?|run|conduct|own|'
                        r'improve|manage|build|design|automate)\s+(?:\w+\s+){0,2}$', re.I)
_CALL = re.compile(r'\b(?:video|voice|phone|call)\b', re.I)
_CHAT_MED = [
    re.compile(r'\b(?:contact|message|text|reach|dm|ping|whatsapp|send\s+(?:us\s+)?(?:your\s+|ur\s+|the\s+)?(?:updated\s+)?(?:cv|resume|cvs)|'
               r'share\s+(?:your\s+)?(?:updated\s+)?(?:cv|resume)|apply)\b[^.\n]{0,40}?\b(?:on|via|through|at|to|by|in)\s+(?:our\s+|my\s+|the\s+)?'
               + _APPS, re.I),
    re.compile(_APPS + r'\s*(?:only\s*)?(?:number|no\.?|#|id|contact|me|us|hr)?\s*[:\-]?\s*\+?\d[\d\s\-]{6,}', re.I),
    re.compile(_APPS + r'\s+(?:us|me|hr|the\s+recruiter)\b', re.I),
]
_TO_US = re.compile(r'\b(?:us|me|hr|recruiter|cv|cvs|resume|apply|hiring|your)\b|\+?\d[\d\s\-]{6,}', re.I)
# Money asked from the applicant. The payer must be the applicant: "reduce processing fees for merchants" is product work.
_FEE_WORD = (r'(?:registration|processing|application|visa|training|onboarding|placement|recruitment|joining|admin(?:istration|istrative)?|medical|'
             r'documentation|document|interview|equipment|enrol(?:l)?ment|security|background\s+check)\s+(?:processing\s+)?(?:fees?|charges?|deposit)')
_MONEY = (r'(?:[$€£₹]\s?\d[\d,.]*|\b(?:usd|aed|kwd|kd|sar|qar|omr|bhd|inr|rs\.?|eur|gbp|sgd|aud|cad|pkr|php|dhs?)\s?\d[\d,.]*|'
          r'\d[\d,.]*\s?(?:usd|aed|kwd|sar|qar|omr|bhd|inr|eur|gbp|dollars?)\b)')
_YOU = r'(?:you|applicants?|(?:selected\s+|successful\s+|shortlisted\s+|all\s+)?candidates?|new\s+(?:hires|joiners)|joiners?)'
_FEE = [
    re.compile(_FEE_WORD + r'\s*(?:of\s+|:\s*|is\s+|-\s*)?(?:only\s+)?' + _MONEY, re.I),
    re.compile(r'\b(?:an?|the|small|one[- ]time|(?:non[- ])?refundable|nominal)\s+' + _FEE_WORD + r'\s+(?:is|will\s+be|must\s+be|applies|has\s+to\s+be)\s+'
               r'(?:required|payable|charged|paid|due|applicable|collected)\b', re.I),
    re.compile(r'\b(?:refundable|initial|small)\s+deposit\b(?=[^.\n]{0,80}\b(?:training|equipment|laptop|start|secure|position|job|' + _YOU + r')\b)', re.I),
    re.compile(r'\b' + _YOU + r'\s+(?:will\s+|shall\s+)?(?:need\s+to|must|have\s+to|are\s+(?:required|asked)\s+to|should)\s+(?:first\s+)?'
               r'(?:pay|purchase|buy|deposit|transfer|send)\s+(?:for\s+|us\s+)?(?:an?\s+|the\s+|your\s+(?:own\s+)?)?(?:\w+[- ]){0,3}?'
               r'(?:fees?\b|deposits?\b|money\b|kits?\b|software\b|training\b|equipment\b|visa\b|uniform\b|' + _MONEY + r')', re.I),
    re.compile(r'\b(?:cheque|check)\s+to\s+(?:buy|purchase|deposit)\b|\b(?:mail|send)\s+you\s+a\s+(?:cheque|check)\b', re.I),
    re.compile(r'\b(?:purchase|buy)\s+(?:your\s+own\s+|an?\s+|the\s+)?(?:starter\s+kit|software\s+package|training\s+package|gift\s+cards?)\b', re.I),
]
_FEE_WORK = re.compile(r'\b(?:merchants?|customers?|users?|clients?|tenants?|landlords?|students?|patients?|sellers?|buyers?|members?|reduce|optimi[sz]e|'
                       r'design|collect|calculate|reconcile|automate|pricing|revenue)\b[^.\n]{0,60}$', re.I)
# "We never ask candidates for money or bank details": a warning against fraud, not fraud
_WARNING = re.compile(r"\b(?:never|beware|fraud\w*|scam\w*|fake|suspicious|report\s+(?:it|this|them)|if\s+(?:any(?:one|body)|someone|you\s+are\s+asked)|"
                      r"(?:do|does|will|would|shall)\s*(?:not|n['’]?t)\s+(?:\w+\s+){0,2}(?:ask|request|charge|require|collect|accept|demand|take)|"
                      r"won['’]?t\s+(?:\w+\s+){0,2}(?:ask|request|charge|require))\b", re.I)
_NEG_BEFORE = re.compile(r'\b(?:no|never|not|free\s+of|without|zero|don\'?t|do\s+not|won\'?t|will\s+not)\b[^.\n]{0,25}$', re.I)
_COVERED_AFTER = re.compile(r'^[^.\n]{0,45}\b(?:paid|covered|provided|reimbursed|borne|sponsored|handled|refunded)\s+by\s+'
                            r'(?:the\s+)?(?:company|employer|us|client|organi[sz]ation)\b', re.I)
_COVERED_AFTER2 = re.compile(r'^\s*(?:,\s*)?(?:is\s+|are\s+|will\s+be\s+)?(?:company[- ]paid|free|waived|covered|reimbursed|included)\b', re.I)
_REQ_CTX = r'(?:send|provide|share|submit|forward|attach|email|upload|whatsapp|along\s+with|together\s+with|copy\s+of|need\s+your|require\s+your|include)'
_BANK_WHAT = (r'(?:bank\s+(?:account\s+)?(?:details|information|info|number|statement)s?|account\s+number|routing\s+number|iban|credit\s+card|debit\s+card|'
              r'card\s+details|social\s+security\s+(?:number|no)|ssn)')
_BANK = re.compile(_REQ_CTX + r'[^.\n]{0,60}?\b(?:your|ur)\s+(?:\w+\s+){0,2}' + _BANK_WHAT + r'\b|' +
                   _REQ_CTX + r'\s+(?:us\s+)?' + _BANK_WHAT + r'\b(?=[^.\n]{0,60}\b(?:cv|resume|application|apply|onboarding)\b)', re.I)
_AFTER_OFFER = re.compile(r'\b(?:after|once|upon|following)\b[^.\n]{0,40}\b(?:offer|hired?|hiring|join\w*|contract|employ\w*|start\s+date)\b|\bpayroll\b', re.I)
_ID = re.compile(r'(?:' + _REQ_CTX + r'[^.\n]{0,60}?\b(passport|national\s+id|id\s+card|civil\s+id|emirates\s+id|iqama|'
                 r'identity\s+(?:card|document)|driv(?:ing|er\'?s?)\s+licen[cs]e)\b)|'
                 r'\b(?:your|ur)\s+(passport|national\s+id|civil\s+id|emirates\s+id|iqama|id\s+card)\s+(?:copy|copies|scan|photo)\b', re.I)
_URGENT = re.compile(r'immediate(?:ly)?\s+(?:joining|joiners?|start|hire|hiring|requirement)|join(?:ing)?\s+immediately|'
                     r'urgent(?:ly)?\s+(?:hiring|required|requirement|need(?:ed)?|opening|vacanc(?:y|ies))|hiring\s+urgently|'
                     r'start\s+immediately|immediate\s+joiners?|urgent\s*!', re.I)
_EMAIL = re.compile(r'[\w.+-]+@([\w-]+)\.[a-z]{2,}(?:\.[a-z]{2,})?', re.I)
FREE_MAIL = {'gmail', 'googlemail', 'yahoo', 'ymail', 'rocketmail', 'hotmail', 'outlook', 'live', 'msn', 'aol', 'icloud',
             'protonmail', 'proton', 'gmx', 'yandex', 'rediffmail', 'mail'}
_BIG = re.compile(r'\b\d{1,3}(?:,\d{3})+\+?\s+(?:employees|staff|people|professionals|colleagues)|\b\d{3,}\+?\s+(?:employees|staff|'
                  r'professionals|colleagues)|multinational|fortune\s+\d+|global\s+leader|(?:a|the)\s+leading\s+'
                  r'(?:global|international|regional|provider|company|bank|group)|largest|publicly\s+(?:traded|listed)|'
                  r'listed\s+on\s+the|offices\s+in\s+\d+|operations\s+in\s+\d+|presence\s+in\s+\d+\s+countries', re.I)
_BIG_NAME = re.compile(r'\b(?:bank|group|holding|holdings|corporation|plc|international|airways|airlines|telecom|'
                       r'petroleum|oil|energy|university|ministry|hospital|insurance|authority|consulting)\b', re.I)
USD = rules.FX
_LEVEL_ENTRY = re.compile(r'\b(?:intern|internship|junior|jr|entry|trainee|graduate|fresher|assistant|clerk|receptionist|'
                          r'cashier|data\s+entry|customer\s+service|call\s+cent(?:er|re)|helper|packer|warehouse|driver|'
                          r'part[- ]time|work\s+from\s+home)\b', re.I)
_LEVEL_EXEC = re.compile(r'\b(?:director|head|vp|vice\s+president|chief|cto|ceo|cfo|coo|cio|partner|general\s+manager|svp|evp)\b', re.I)
_LEVEL_SENIOR = re.compile(r'\b(?:senior|sr|lead|principal|staff|manager|architect)\b', re.I)
_SAL_SNIP = re.compile(r'\b(?:earn(?:ings?)?|salary|income|pay(?:ing)?\s+(?:up\s+to|of|range)|compensation)\b[^.\n]{0,70}', re.I)
_APPLICANT = re.compile(r'\b(?:your|ur|cv|cvs|resume|application|applying|applicants?|candidates?)\b', re.I)


def _salary_flag(job):
    title = job.get('title') or ''
    cap = 80000 if _LEVEL_EXEC.search(title) else 8000 if _LEVEL_ENTRY.search(title) else \
        40000 if _LEVEL_SENIOR.search(title) else 25000
    country = rules.job_country(job)
    texts = [job.get('salary_text') or ''] + [m.group(0) for m in _SAL_SNIP.finditer(job.get('description') or '')]
    for t in texts:
        s = rules.parse_salary(t, country) if t else None
        if s and s['currency'] in USD and s['_monthly'] * USD[s['currency']] > cap:
            usd = round(s['_monthly'] * USD[s['currency']])
            return {'code': 'salary_outlier', 'severity': 'medium', 'kind': 'scam',
                    'text': f'pay far above the usual range for this title (~{usd:,} USD/month)', 'evidence': t.strip()[:160]}
    return None


def _sentence(text, m):
    a, b = rules._sentence(text, m.start(), m.end())
    return text[a:b]


def _fee_request(text):
    """The applicant is asked to pay something (not product work about fees, not a fraud warning, not paid by the employer)."""
    for rx in _FEE:
        for m in rx.finditer(text):
            before, after = text[max(m.start() - 60, 0):m.start()], text[m.end():m.end() + 60]
            if _NEG_BEFORE.search(before) or _COVERED_AFTER.search(after) or _COVERED_AFTER2.search(after) or \
                    _FEE_WORK.search(before) or _WARNING.search(_sentence(text, m)):
                continue
            return m
    return None


def _chat_interview(text):
    """(match, severity) for an interview held in a chat app. A WhatsApp video or voice call is common in many countries: medium."""
    for rx in _CHAT_HIGH:
        for m in rx.finditer(text):
            if _CHAT_WORK.search(text[max(m.start() - 40, 0):m.start()]):
                continue
            call = m.group('app').lower().startswith('whats') and _CALL.search(text[m.start():m.end() + 40])
            return m, 'medium' if call else 'high'
    return None, None


def _chat_contact(text):
    for rx in _CHAT_MED:
        for m in rx.finditer(text):
            if _TO_US.search(text[m.start():m.end() + 25]):
                return m
    return None


def _req_match(rx, text):
    """A document/bank request aimed at the applicant (not, say, an HR job that handles employees' passports)."""
    for m in rx.finditer(text):
        s = _sentence(text, m)
        if _NEG_BEFORE.search(text[max(m.start() - 40, 0):m.start()]) or _WARNING.search(s) or _AFTER_OFFER.search(s):
            continue
        if _APPLICANT.search(m.group(0)) or _APPLICANT.search(text[max(m.start() - 30, 0):m.start()]):
            return m
    return None


def scam_flags(job, prof=None, c=None):
    """Deterministic red flags for one job (dict with title, company, description, url, apply_url, salary_text, posted_at)."""
    p = prof or {}
    desc = job.get('description') or ''
    text = f"{job.get('title') or ''}\n{desc}"
    flags = []

    def add(code, severity, msg, m=None, evidence=None, kind='scam'):
        flags.append({'code': code, 'severity': severity, 'kind': kind, 'text': msg,
                      'evidence': evidence if evidence is not None else (_snip(text, m) if m else '')})

    m, sev = _chat_interview(text)
    if m:
        add('off_platform_interview', sev, 'interview or screening over a chat app / text messages', m)
    elif (m := _chat_contact(text)):
        add('off_platform_chat', 'medium', 'asks to move to WhatsApp/Telegram/personal chat before any interview', m)
    if (m := _fee_request(text)):
        add('fee_requested', 'high', 'asks the applicant to pay (fee, deposit, training, visa or kit)', m)
    if (m := _req_match(_BANK, text)):
        add('bank_details', 'high', 'asks for bank/card details or a social security number before any offer', m)
    if (m := _req_match(_ID, text)):
        add('id_documents', 'medium', 'asks for passport/ID documents with the application, before any offer', m)
    mails = [(m, m.group(1).lower()) for m in _EMAIL.finditer(f"{desc}\n{job.get('apply_url') or ''}")]
    comp = db.norm_company(job.get('company') or '')
    free = [(m, d) for m, d in mails if d in FREE_MAIL and d not in comp.split()]
    if free:
        m = free[0][0]
        big = _BIG.search(desc) or _BIG_NAME.search(job.get('company') or '')
        if not big and c is not None and comp:
            n = sum(1 for r in c.execute('SELECT company FROM jobs WHERE company LIKE ?', (f"%{(job.get('company') or '')[:12]}%",))
                    if db.norm_company(r[0]) == comp)
            big = n >= 3
        add('free_mail_recruiter', 'medium' if big else 'low',
            'recruiter uses a free e-mail address' + (' for an established company' if big else ''),
            evidence=m.group(0))
    if (f := _salary_flag(job)):
        flags.append(f)
    if len(re.sub(r'\s+', ' ', desc).strip()) < 300 and (m := _URGENT.search(text)):
        add('vague_urgent', 'medium', 'very short description with "immediate joining"/urgent hiring', m, kind='quality')
    if job.get('posted_at') and (pd := _parse_dt(job['posted_at'])):
        days = (_now() - pd).total_seconds() / 86400
        lim = ((p.get('thresholds') or {}).get('max_posting_age_days'))
        if lim is not None and (job.get('lookback_days') or 0) > float(lim):     # found in a first or catch-up search
            days, lim = rules.posting_age(job, p)
        if lim is not None and days > float(lim):
            add('stale', 'medium', f'posted {int(days)} days ago (limit {lim})', evidence=str(job['posted_at']), kind='ghost')
    return flags


def ghost_flag(c, canon_id):
    """The same company+title seen >= 2 times with the first and last sighting >= GHOST_DAYS apart."""
    rows = _group(c, canon_id)
    seen = sorted(d for d in (_parse_dt(r['posted_at']) or _parse_dt(r['found_at']) for r in rows) if d)
    if len(seen) >= 2 and (seen[-1] - seen[0]).days >= GHOST_DAYS:
        span = (seen[-1] - seen[0]).days
        return {'code': 'ghost_repost', 'severity': 'medium', 'kind': 'ghost',
                'text': f'same company and title seen {len(seen)} times over {span} days (possible ghost job)',
                'evidence': ', '.join(r['id'] for r in rows)[:160]}
    return None


def risk_level(flags):
    sev = [f['severity'] for f in flags]
    if 'high' in sev or sum(1 for f in flags if f['severity'] == 'medium' and f.get('kind') == 'scam') >= 2:
        return 'high'
    return 'medium' if 'medium' in sev else 'low'


# ================================================================================ 2. eligibility / knockouts
_PREF = re.compile(r'\b(?:prefer(?:red|ably|ence|able)?|(?:is\s+|are\s+|a\s+|big\s+|huge\s+)plus|nice[- ]to[- ]have|'
                   r'advantage(?:ous)?|an\s+asset|desirable|desired|bonus|ideally|would\s+be\s+(?:great|good|beneficial|nice)|'
                   r'beneficial|good[- ]to[- ]have|optional|welcome|helpful|not\s+needed|not\s+required|not\s+mandatory|not\s+essential)\b', re.I)
_STRICT = re.compile(r'\b(?:required|requirement|requires|must|mandatory|minimum|at\s+least|essential|necessary|'
                     r'need(?:ed)?\s+to\s+(?:have|hold|be)|compulsory|only|eligible|eligibility|cannot|unable|not\s+able|'
                     r'will\s+not|no\s+(?:visa\s+)?sponsorship)\b', re.I)
_HEAD_PREF = re.compile(r'prefer|nice[- ]to[- ]have|bonus|plus(?:es)?\b|desirable|good[- ]to[- ]have|advantage|'
                        r'would\s+be\s+great|extra\s+credit', re.I)
_HEAD_REQ = re.compile(r'requirement|qualification|must[- ]haves?|what\s+you(?:\'ll|\s+will)?\s+(?:need|bring)|who\s+you\s+are|'
                       r'what\s+we(?:\'re|\s+are)\s+looking\s+for|skills\s+(?:and|&)\s+experience|required|minimum|'
                       r'eligibility|you\s+have|about\s+you|your\s+profile|candidate\s+profile|key\s+skills|criteria', re.I)
_HEAD_OTHER = re.compile(r'responsibilit|duties|what\s+you(?:\'ll|\s+will)?\s+do|about\s+(?:us|the|our)|benefits|we\s+offer|'
                         r'perks|compensation|salary|how\s+to\s+apply|the\s+role|overview|job\s+description|summary|'
                         r'role\s+purpose|day\s+to\s+day|why\s+join', re.I)


_CONTENT = re.compile(r'\d|degree|bachelor|master|licen|certif|national|citizen|clearance|fluen|speak|'
                      r'arabic|english|french|german|hindi|urdu|years?\b', re.I)
_MARKER_ONLY = re.compile(r'\s*(?:which|that|this|it)?\s*(?:is|are|would\s+be|will\s+be)?\s*(?:considered\s+)?(?:an?\s+)?'
                          r'(?:highly\s+|strongly\s+)?(?:big\s+|huge\s+|strong\s+|added\s+|definite\s+)?(?:plus|advantage|'
                          r'advantageous|asset|preferred|desirable|desired|bonus|nice\s+to\s+have|beneficial)\s*[.!)]*\s*', re.I)


# Headings that really mean "you must have these". Under "About you" or "Qualifications" a gap is noted, never a reason to drop.
_HEAD_MUST = re.compile(r'requirement|required|must[- ]have|minimum|essential|mandatory|eligibility', re.I)
_ABBR = [(re.compile(r'\bU\.\s?S\.(?:\s?A\.)?'), 'US'), (re.compile(r'\bU\.\s?K\.'), 'UK'), (re.compile(r'\bU\.\s?A\.\s?E\.?'), 'UAE'),
         (re.compile(r'\b(e\.g|i\.e|etc|min|approx)\.', re.I), r'\1')]


def _clauses(text):
    """[(clause, strict, preferred, marker, sentence)] with the section (requirements / preferred / other) carried across
    list items. preferred = in a "nice to have" section or marked preferred; marker = the clause itself says so."""
    text = text or ''
    for rx, to in _ABBR:
        text = rx.sub(to, text)
    items = []
    for line in re.split(r'\n+', text or ''):
        bits = re.split(r'\s*[•·▪●◦■►✓✔]\s*|\s+[-*]\s+(?=[A-Z])', line)
        lead = bool(re.match(r'^\s*(?:[-*•·▪●◦■►✓✔]|\d{1,2}[.)])\s', line))
        for i, b in enumerate(bits):
            items.append((b, lead or i > 0))
    out, section = [], 'other'
    for raw, bullet in items:
        line = raw.strip(' \t-*:')
        if not line:
            continue
        head, body = None, line
        if (m := re.match(r'^([^:.]{2,45}):\s*(.*)$', line)):
            head, body = m.group(1), m.group(2)
        elif len(line) <= 60 and not re.search(r'[.;]', line) and len(line.split()) <= 7:
            head, body = line, ''
        kind = None
        if head is not None:
            kind = None if (_CONTENT.search(head) and not body) else \
                'preferred' if _HEAD_PREF.search(head) else 'required' if _HEAD_MUST.search(head) else \
                'listed' if _HEAD_REQ.search(head) else \
                'other' if _HEAD_OTHER.search(head) else None
            if kind:
                section = kind
            else:
                body = line       # "Nationality: Kuwaiti", "Fluent Arabic required": content, not a header
            if not body:
                continue
        if not kind and not bullet and (len(line) > 110 or len(re.findall(r'[.!?](?:\s|$)', line)) >= 2):
            section = 'other'     # a plain paragraph ends the list under the last heading
        for sent in re.split(r'(?<=[.!?;])\s+', body):
            s_strict = bool(_STRICT.search(sent))
            parts = [x for x in re.split(r',\s+|\s+\(|\)\s*', sent) if x.strip()]
            marks = [bool(_PREF.search(x)) for x in parts]
            # "Arabic, which is a plus" / "Master's (preferred)": a short marker-only clause applies to the one before it
            for i in range(1, len(parts)):
                if _MARKER_ONLY.fullmatch(parts[i]):
                    marks[i - 1] = True
            for x, mk in zip(parts, marks):
                pref = mk or section == 'preferred'
                strict = not pref and (bool(_STRICT.search(x)) or (s_strict and not _PREF.search(sent)) or section == 'required')
                out.append((x.strip(), strict, bool(pref), bool(mk), sent.strip()))
    return out


# --- requirement patterns (nationality and citizenship: features/nationalization.py)
_AUTH = re.compile(r'\b(?:authori[sz]ed|authori[sz]ation|eligible|eligibility|right|permitted|legally\s+able|permission)\s+to\s+'
                   r'work\s+in\s+(?:the\s+)?([a-z .]{2,30}?)(?=\s+(?:without|with|and|is|are|for|as|on|at|by|or|now|today)\b|'
                   r'[,.;()]|$)', re.I)
_PERMIT = re.compile(r'\b(?:valid|current|existing|transferable)\s+(?:([a-z]{2,12})\s+)?(?:work\s+(?:permit|visa)|residence\s+'
                     r'(?:permit|visa)|residency|iqama|visa)(?:\s+(?:in|for)\s+(?:the\s+)?([a-z .]{2,30}?)'
                     r'(?=[,.;()]|\s+(?:is|are|required|and|or)\b|$))?', re.I)
_NO_SPONSOR = re.compile(r'\b(?:no|not|unable\s+to|cannot|can\'?t|will\s+not|won\'?t|do\s+not|don\'?t|does\s+not)\s+'
                         r'(?:\w+\s+){0,3}sponsor(?:ship)?\b|\bsponsorship\s+(?:is\s+)?(?:not\s+)(?:available|provided|offered)', re.I)
_CLEAR = re.compile(r'\b(?:(?:active|current|valid)\s+)?(?:top\s+secret|ts/sci|secret|security|sc|dv|nv1|nv2|baseline|'
                    r'public\s+trust|government)\s+clearance\b', re.I)
_CLEAR_OBTAIN = re.compile(r'\b(?:ability|able|eligible|willing(?:ness)?)\s+to\s+(?:obtain|get|acquire|hold)\b|\beligib\w+\s+for\b', re.I)
_DRIVE = re.compile(r'\b(?:valid\s+)?(?:([a-z]+)\s+)?(?:driving\s+licen[cs]e|driver\'?s?\s+licen[cs]e|driving\s+permit)\b', re.I)
_PROF_LIC = re.compile(r'\b(?:licensed|registered|chartered)\s+(professional\s+engineer|engineer|pharmacist|nurse|architect|'
                       r'accountant|attorney|lawyer|physician|doctor|psychologist|teacher|electrician|surveyor|dietitian|'
                       r'physiotherapist|social\s+worker|midwife|dentist)\b|\b(PE|CPA|RN|DHA|MOH|HAAD|DOH|SCFHS|QCHP|NHRA|'
                       r'bar|medical|nursing|pharmacy|engineering|professional|practicing|practising|teaching)\s+'
                       r'(?:licen[cs]e|registration)\b|\badmitted\s+to\s+(?:the\s+)?bar\b', re.I)
_DEG = [(4, re.compile(r'\b(?:ph\.?\s?d|doctorate|doctoral\s+degree)\b', re.I)),
        # "Scrum Master", "master data" and "master new tools" are not degrees
        (3, re.compile(r'(?<!scrum )\b(?:master[\'’]?s|master\s+(?:degree|of\s+(?:science|arts|business|engineering|technology|public|laws?)|in\s)|'
                       r'm\.?sc|mba|m\.b\.a|m\.?eng|m\.?tech|postgraduate\s+degree|graduate\s+degree)\b', re.I)),
        (2, re.compile(r'\b(?:bachelor\'?s?|b\.?sc|b\.?eng|b\.?tech|undergraduate\s+degree|university\s+degree|'
                       r'college\s+degree|4[- ]year\s+degree)\b', re.I)),
        (1, re.compile(r'\b(?:diploma|associate\'?s?\s+degree)\b', re.I)),
        (0, re.compile(r'\bhigh\s+school\b', re.I))]
_DEG_GENERIC = re.compile(r'\bdegree\b', re.I)
_DEG_FACT = _DEG[:2] + [(3, re.compile(r'\b(?:ms|ma|m\.s|m\.a)(?![a-z])\.?\s+(?:in|of)\b', re.I)),
                        (2, re.compile(r'\b(?:bs|ba|b\.s|b\.a)(?![a-z])', re.I)), _DEG[2], (2, _DEG_GENERIC)] + _DEG[3:]
LEVEL_NAME = {4: 'doctorate', 3: "master's degree", 2: "bachelor's degree", 1: 'diploma', 0: 'high school'}
_EQUIV = re.compile(r'\bor\s+(?:an?\s+)?(?:\w+\s+)?equivalent\b|\bor\s+(?:\w+\s+){0,2}(?:work\s+)?experience\b|\bor\s+(?:a\s+)?similar\b|\bin\s+lieu\b|'
                    r'\bequivalent\s+(?:practical\s+|work\s+)?experience\b|\bor\s+(?:at\s+least\s+)?\d+\s*\+?\s*(?:years?|yrs?)\b|'
                    r'\d\s*\+?\s*(?:years?|yrs?)\b[^.;\n]{0,60}\bor\b', re.I)
_CERT_OPEN = re.compile(r'\bor\s+(?:an?\s+)?(?:similar|equivalent|comparable|related|other|relevant)\b|\bsuch\s+as\b|\be\.?g\b|\blike\b|\betc\b', re.I)
# abbreviations that mean something else in marketing, sales or engineering posts ("cost per acquisition")
_CERT_AMBIGUOUS = {'CPA', 'CMA', 'CSM', 'PSM', 'FRM', 'PHR', 'LEED', 'SAFe', 'CEH'}
_CERT_CONTEXT = re.compile(r'\b(?:certif\w*|licen[cs]\w*|chartered|accredit\w*|qualified|accountant|accounting|audit\w*)\b', re.I)
CERTS = ['PMP', 'PgMP', 'CAPM', 'PMI-ACP', 'PMI-RMP', 'PRINCE2', 'CSM', 'CSPO', 'PSM', 'PSPO', 'SAFe', 'ITIL', 'CISSP', 'CISM',
         'CISA', 'CEH', 'OSCP', 'CCNA', 'CCNP', 'CCIE', 'CPA', 'CFA', 'ACCA', 'CMA', 'FRM', 'CIMA', 'SHRM-CP', 'SHRM-SCP', 'SHRM',
         'CIPD', 'PHR', 'SPHR', 'Six Sigma', 'NEBOSH', 'IOSH', 'TOGAF', 'COBIT', 'CIPS', 'CSCP', 'CPIM', 'CIPP', 'LEED', 'CBAP',
         'CDMP', 'CompTIA Security+', 'Security+']
STRONG_CERTS = {'PMP', 'PgMP', 'CAPM', 'PMI-ACP', 'PMI-RMP', 'PRINCE2', 'PSM', 'PSPO', 'CSPO', 'CISSP', 'CISM', 'CISA', 'CEH',
                'OSCP', 'CPA', 'CFA', 'ACCA', 'FRM', 'CIMA', 'SHRM-CP', 'SHRM-SCP', 'NEBOSH', 'IOSH', 'CBAP'}
_CERT_RX = re.compile(r'(?<![\w-])(' + '|'.join(re.escape(x) for x in sorted(CERTS, key=len, reverse=True)) + r')(?![\w-])')
_CERT_GENERIC = re.compile(r'\b((?:[A-Z][\w+\-/]*\s+){1,4})certifi(?:cation|ed)\b')
_CERT_WORD = re.compile(r'certif|credential|accredit', re.I)
LANGS = ['arabic', 'english', 'french', 'german', 'spanish', 'italian', 'portuguese', 'dutch', 'russian', 'turkish', 'persian',
         'farsi', 'urdu', 'hindi', 'mandarin', 'chinese', 'cantonese', 'japanese', 'korean', 'tagalog', 'malay', 'indonesian',
         'hebrew', 'swedish', 'polish', 'greek', 'bengali', 'tamil', 'malayalam', 'swahili', 'vietnamese', 'thai']
_LANG_RX = re.compile(r'\b(' + '|'.join(LANGS) + r')\b', re.I)
_LANG_CTX = re.compile(r'\b(?:fluen\w*|proficien\w*|native|bilingual|speak\w*|spoken|written|verbal|languages?|command|business[- ]level|'
                       r'knowledge|mother\s+tongue|communication\s+skills|communicate|[abc][12])\b', re.I)
_LANGS_ALT = '(?:' + '|'.join(LANGS) + ')'
_LANG_BEFORE = re.compile(r'\b(?:fluen\w*|proficien\w*|native|bilingual|speak\w*|spoken|written|verbal|languages?|command|mother\s+tongue|'
                          r'knowledge\s+of|communicat\w+(?:\s+skills)?(?:\s+\w+){0,2}\s+in|business[- ]level|[abc][12])\b[^.;\n]{0,45}$', re.I)
_LANG_AFTER = re.compile(r'^(?:\s*(?:,|/|&|and|or)\s*(?:\w+\s+)?' + _LANGS_ALT + r')*\W{0,3}(?:(?:language|speak\w*|fluen\w*|proficien\w*|skills|native|'
                         r'level)\b|[abc][12]\b|(?:is\s+|are\s+)?(?:required|mandatory|essential|a\s+must)\b)', re.I)
_LANG_THING = re.compile(r'^(?:\s*(?:,|/|&|and|or)\s*' + _LANGS_ALT + r')*[\s-]+(?:speaking\s+)?(?:markets?|teams?|customers?|clients?|laws?|offices?|compan\w+|'
                         r'labou?r|subsidiar\w+|regions?|operations|regulat\w+|tax|gaap|culture|colleagues|stakeholders|business|entity|government|'
                         r'partners?|users?|authorities|cuisine|economy|public|content|version|website)\b', re.I)
_LANG_HIGH = re.compile(r'\b(?:fluen\w*|native|bilingual|mother\s+tongue|excellent|full\s+professional)\b', re.I)
_LANG_LOW = re.compile(r'\b(?:basic|beginner|elementary|limited|a1|a2|learning)\b', re.I)
_YEARS = re.compile(r'(?:(?:minimum|min\.?)\s+(?:of\s+)?|at\s+least\s+|over\s+|more\s+than\s+)?(\d{1,2})\s*(?:\+|plus)?\s*'
                    r'(?:(?:-|–|—|to)\s*\d{1,2}\s*)?\+?\s*(?:years?|yrs?)\b', re.I)
_EXP_CTX = re.compile(r'\bexperience\b|\bexp\b|\byears?\s+(?:in|of|working|as)\b|\btrack\s+record\b', re.I)
_NOT_CANDIDATE = re.compile(r'\b(?:we|our|us|company|founded|established|history|in\s+business|serving|since|clients|warranty|'
                            r'contract|old|age|aged|combined|collective|team\s+(?:of|with))\b', re.I)
_LOC = [re.compile(r'\b(?:must|should|need\s+to)\s+(?:be\s+)?(?:currently\s+)?(?:based|located|living|residing|reside|live|resident)\s+'
                   r'in\s+(?:the\s+)?([a-z][a-z ,]{1,40}?)(?=[.;()]|\s+(?:and|or|with|to|area|region|for)\b|,\s|$)', re.I),
        re.compile(r'\b(?:candidates|applicants)\s+(?:must\s+|should\s+)?(?:be\s+)?(?:currently\s+)?(?:based|located|residing|living)\s+'
                   r'in\s+(?:the\s+)?([a-z][a-z ,]{1,40}?)(?=[.;()]|\s+(?:and|or|with|to|only|area|region)\b|,\s|$)', re.I),
        re.compile(r'\b(?:must|should|required\s+to|need\s+to)\b[^.;\n]{0,60}?\b(?:reside|live|residing|living)\s+in\s+(?:the\s+)?([a-z][a-z ,]{1,40}?)'
                   r'(?=[.;()]|\s+(?:and|or|with|to|only|area|region)\b|,\s|$)', re.I),
        re.compile(r'\b(?:residents?|based)\s+(?:of|in)\s+(?:the\s+)?([a-z][a-z ]{1,30}?)\s+only\b', re.I),
        re.compile(r'\b(?:relocation|relocate)\s+to\s+(?:the\s+)?([a-z][a-z ]{1,30}?)\s+(?:is\s+)?(?:required|mandatory|a\s+must)\b', re.I)]
_LOCALS = re.compile(r'\b(?:local|in[- ]country)\s+(?:candidates|applicants|hires?|residents)\s+only\b|\bonly\s+local\s+'
                     r'(?:candidates|applicants)\b|\b(?:candidates|applicants)\s+(?:currently\s+)?(?:residing|living)\s+locally\b', re.I)
_LOC_HARD = re.compile(r'currently|reside|residing|resident|living|live|local', re.I)


def _facts_text():
    try:
        import facts
        return facts.load() or {}
    except Exception:
        return {}


_MON = {m: i for i, m in enumerate(['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'], 1)}


def _month(s, end=False):
    s = str(s or '').strip().lower()
    if not s or re.match(r'present|current|now|today|ongoing', s):
        n = _now()
        return n.year * 12 + n.month - 1 if end else None
    y = re.search(r'(19|20)\d\d', s)
    if not y:
        return None
    m = next((v for k, v in _MON.items() if k in s), None)
    if m is None and (mm := re.search(r'\b(\d{1,2})[/-](?:19|20)\d\d|(?:19|20)\d\d[/-](\d{1,2})\b', s)):
        m = int(mm.group(1) or mm.group(2))
    m = m or (12 if end else 1)
    return int(y.group(0)) * 12 + m - 1


def candidate_years(F=None):
    """Total years of experience: answers.yaml experience.total_years if it is a number, else the union of job dates
    in facts.yaml (overlaps counted once, never rounded up)."""
    v = _answer('experience.total_years')
    try:
        return float(str(v).strip().rstrip('+'))
    except (TypeError, ValueError):
        pass
    F = F if F is not None else _facts_text()
    spans = []
    for j in F.get('jobs') or []:
        a, b = _month(j.get('start')), _month(j.get('end') or 'present', end=True)
        if a is not None and b is not None and b >= a:
            spans.append((a, b + 1))
    if not spans:
        return None
    spans.sort()
    total, (cs, ce) = 0, spans[0]
    for s, e in spans[1:]:
        if s <= ce:
            ce = max(ce, e)
        else:
            total += ce - cs; cs, ce = s, e
    total += ce - cs
    return int(total / 12 * 10) / 10


def candidate_degree(F=None):
    F = F if F is not None else _facts_text()
    best = None
    for e in F.get('education') or []:
        s = e.get('degree') if isinstance(e, dict) else str(e)
        for lvl, rx in _DEG_FACT:
            if s and rx.search(s):
                best = lvl if best is None else max(best, lvl)
                break
    if best is None:
        hl = str(_answer('education.highest_level') or '')
        for lvl, rx in _DEG_FACT:
            if hl and hl.upper() != 'ASK' and rx.search(hl):
                best = lvl
                break
        if best is None and _yes(_answer('education.has_masters')):
            best = 3
        elif best is None and _yes(_answer('education.has_bachelors')):
            best = 2
    return best


def _candidate_languages(F):
    langs = {}
    raw = F.get('languages')
    items = raw if isinstance(raw, list) else [raw] if isinstance(raw, str) else \
        [f'{k} ({v})' for k, v in raw.items()] if isinstance(raw, dict) else []
    for it in items:
        it = it if isinstance(it, str) else ' '.join(str(v) for v in (it or {}).values()) if isinstance(it, dict) else str(it)
        for part in re.split(r'[,;]', it):
            if (m := _LANG_RX.search(part)):
                langs[m.group(1).lower()] = part
    for k, v in ((_yaml('answers.yaml').get('languages')) or {}).items():
        if v and str(v).strip().upper() != 'ASK' and _LANG_RX.fullmatch(str(k)):
            langs.setdefault(str(k).lower(), str(v))
    return langs


def _lang(name):
    n = name.lower()
    return {'farsi': 'persian', 'mandarin': 'chinese'}.get(n, n)


def _speaks(langs, lang):
    """The user's own entry for a language ("Arabic (professional)"), or None."""
    return next((v for k, v in langs.items() if _lang(k) == lang), None)


def _ko(kind, requirement, status, clause, strict, why, blocking=None, need=None, have=None):
    if blocking is None:
        blocking = strict
    return {'kind': kind, 'requirement': requirement, 'status': status, 'source_text': clause[:200],
            'strict': bool(strict), 'blocking': bool(blocking and status == 'unmet'), 'why': why,
            'need': need, 'have': have}      # plain words for the filter reason: "needs <need> (<have>)" 


def _auth_answer(country, c=None):
    """(authorized: True/False/None, needs_sponsorship: True/False/None) for a country key."""
    nats = _candidate_nationalities() or set()
    if country in nats:
        return True, False
    home = _home_country()
    key = 'home_country' if country == home else 'us' if country == 'united states' else \
        'uk' if country == 'united kingdom' else 'eu' if country in EU else None
    auth = _yes(_answer(f'work_authorization.{key}_authorized')) if key else None
    sp = _yes(_answer(f'work_authorization.{key}_needs_sponsorship')) if key else None
    if auth is None:
        name = country.title() if country else 'this country'
        auth = _learned_yes(f'Are you legally authorized to work in {name}?', c)
    return auth, sp


def knockouts(job, prof=None, c=None):
    """Hard requirements found in the posting (blocking = a clear miss that filters the job), each compared with facts.yaml and answers.yaml."""
    p = prof or {}
    F = _facts_text()
    text = f"{job.get('title') or ''}\n{job.get('description') or ''}"
    out, seen = [], set()

    def put(k):
        key = (k['kind'], k['requirement'].lower())
        if key in seen:
            # keep the stricter reading of the same requirement
            for i, o in enumerate(out):
                if (o['kind'], o['requirement'].lower()) == key and k['strict'] and not o['strict']:
                    out[i] = k
            return
        seen.add(key); out.append(k)

    nats = _candidate_nationalities(p)
    jc = _job_country(job)
    years = candidate_years(F)
    deg = candidate_degree(F)
    langs = _candidate_languages(F)
    certs_txt = ' | '.join(str(x) for x in (F.get('certifications') or []))
    avoid = [str(x).lower() for x in (F.get('avoid_claims') or [])]
    facts_blob = json.dumps(F, ensure_ascii=False, default=str)
    last_auth = None

    nat = nationalization.evaluate(job, p)        # the same check and reason as the nationalization filter
    if nat['only']:
        cs = {nationalization.place_key(k) for k in nat['only']}
        st = {'eligible': 'met', 'restricted': 'unmet'}.get(nat['nat_status'], 'unknown')
        ev = next((f.get('evidence') for f in nat['flags'] if f['code'] == 'nationals_only'), '') or ''
        put({**_ko('nationals_only', 'nationals only: ' + ', '.join(sorted(cs)), st, ev, True,
                   'nationality not set in answers.yaml' if nats is None else 'answers.yaml identity.nationality'),
             'reason': nat['filter']})
    note = rules.unclear_place(job, p) if p.get('locations') and job.get('location') is not None else None
    if note:
        put(_ko('location', note, 'unknown', job.get('location') or '', True, 'profile.yaml locations', blocking=False))

    for clause, strict, pref, marker, sent in _clauses(text):
        if marker:
            continue          # "PMP is a plus": not a knockout
        # -- work authorization / sponsorship
        am, pm = _AUTH.search(clause), _PERMIT.search(clause)
        if am and not _countries(am.group(1)) and not re.match(r'(?:this\s+|the\s+)?(?:country|region)\b', am.group(1), re.I):
            am = None             # "the right to work in a fast-paced team" is not a work-authorization requirement
        nosp = _NO_SPONSOR.search(sent)
        if am or pm or nosp:
            where = am.group(1) if am else (pm.group(2) or pm.group(1)) if pm else None
            cs = _countries(where) if where else None
            cs = cs or ({last_auth} if last_auth and not where else None) or ({jc} if jc else None)
            country = next(iter(cs)) if cs and len(cs) == 1 else None
            if country:
                auth, sp = _auth_answer(country, c)
                st = 'unknown' if auth is None else 'met' if auth else 'unmet'
                if st == 'met' and nosp and sp:
                    st = 'unmet'
                elif st == 'met' and nosp and sp is None and not (nats and country in nats):
                    st = 'unknown'
                req = f'authorized to work in {country}' + (' without sponsorship' if nosp else '')
                need = f'the right to work in {places.the(country)}' + (' without visa sponsorship' if nosp else '')
            else:
                need = None
                st, req = 'unknown', 'work authorization' + (f' ({where.strip()})' if where else '') + (
                    ' without sponsorship' if nosp else '')
            if country and not where and last_auth == country:
                out[:] = [k for k in out if not (k['kind'] == 'work_authorization' and country in k['requirement']
                                                 and 'sponsorship' not in k['requirement'])]
                seen.discard(('work_authorization', f'authorized to work in {country}'))
            last_auth = country or last_auth
            put(_ko('work_authorization', req, st, clause, strict or bool(nosp) or bool(am), 'answers.yaml work_authorization',
                    need=need, have='you said you do not have it, or need a visa'))
        # -- location
        lm = next((x for x in (rx.search(clause) for rx in _LOC) if x), None)
        loc_where = lm.group(1).strip(' ,') if lm else None
        if not lm and _LOCALS.search(clause):
            lm, loc_where = _LOCALS.search(clause), (job.get('location') or '')
        if lm and loc_where:
            L, cand = p.get('locations') or {}, p.get('candidate') or {}
            accepted = [str(x) for x in (L.get('onsite_hybrid_allowed') or [])]
            accepted += [str(x) for x in (cand.get('base_city'), cand.get('country'), _answer('identity.city'),
                                          _answer('identity.country')) if x and str(x).upper() != 'ASK']
            there = places.resolve(loc_where)
            mine = {k for x in accepted for k in places.resolve(x).countries}
            ok = any(rules.phrase_rx(x).search(loc_where) for x in accepted) or any(places.covers(there, k) for k in mine)
            vague = not (there.countries or there.regions) or re.search(r'\b(?:relocat\w+|commut\w+)\b', sent, re.I)
            hard = bool(_LOC_HARD.search(lm.group(0)))
            reloc = _yes(_answer('work_authorization.willing_to_relocate'))
            st = 'met' if ok else 'unknown' if vague else 'unmet' if hard or reloc is False else 'unknown'
            put(_ko('location', f'based in {loc_where}', st, clause, True, 'profile.yaml locations / answers.yaml',
                    need=f'you to live in {loc_where}', have='not one of your places'))
        if pref:
            continue          # inside a "nice to have" section only nationality, authorization and location still count
        # -- security clearance
        if (m := _CLEAR.search(clause)):
            obtain = bool(_CLEAR_OBTAIN.search(clause))
            have = next((_yes(v) for k, v in _walk(_yaml('answers.yaml')) if 'clearance' in k.lower()), None)
            if have is None:
                have = _learned_yes('Do you hold an active security clearance?', c)
            st = 'met' if have else 'unknown' if have is None or obtain else 'unmet'
            put(_ko('clearance', ('able to obtain ' if obtain else '') + m.group(0).strip(), st, clause, strict and not obtain,
                    'answers.yaml (a key containing "clearance")',
                    need=m.group(0).strip().lower(), have='you said you do not have one'))
        # -- driving license
        if (m := _DRIVE.search(clause)) and not re.search(r'copy|scan|send|attach', clause, re.I):
            v = _answer('identity.driving_license')
            have = _yes(v)
            where = _countries(m.group(1)) if m.group(1) else None
            st = 'unknown' if have is None else 'unmet' if have is False else 'met'
            if st == 'met' and where:
                mine = _countries(str(v)) or set()
                if mine and not (mine & where):
                    st = 'unknown'
            put(_ko('license', 'driving license' + (f" ({', '.join(sorted(where))})" if where else ''), st, clause, strict,
                    'answers.yaml identity.driving_license', need='a driving license', have='you said you do not have one'))
        # -- professional license
        if (m := _PROF_LIC.search(clause)):
            name = m.group(0).strip()
            acr = m.group(2) if m.group(2) and m.group(2).isupper() else None
            word = (m.group(1) or m.group(2) or '').split(' ')[0].lower()
            if acr and re.search(r'(?<![A-Za-z])' + re.escape(acr) + r'(?![A-Za-z])', facts_blob):
                st = 'met'
            elif word and re.search(r'licen[cs]|regist|charter', certs_txt, re.I) and word in certs_txt.lower():
                st = 'met'
            else:
                st = 'unmet' if F else 'unknown'
            put(_ko('license', name, st, clause, strict, 'facts.yaml certifications', need=f'a professional license: {name}',
                    have='not in your resume facts'))
        # -- degree level
        lvls = [lvl for lvl, rx in _DEG if rx.search(clause)] or \
            ([2] if _DEG_GENERIC.search(clause) and not re.search(r'\bdegree\s+of\b|\b\d{2,3}[- ]?degree|\bdegrees?\s+(?:celsius|fahrenheit)',
                                                                 clause, re.I) else [])
        if lvls:
            choice = bool(re.search(r'\bor\b|/', sent))
            if choice:                # "Bachelor's, Master's or PhD": the lowest one is enough
                lvls += [lvl for lvl, rx in _DEG for x in re.split(r'[,(]', sent) if not _PREF.search(x) and rx.search(x)]
            need = min(lvls)
            equiv = bool(_EQUIV.search(sent))
            st = 'unknown' if deg is None else 'met' if deg >= need else 'unmet'
            # thresholds.missing_degree: list = past work is the proof, so a missing degree is shown as a gap and never decides
            proof = st == 'unmet' and (p.get('thresholds') or {}).get('missing_degree') == 'list'
            put(_ko('degree', LEVEL_NAME[need] + (' or equivalent' if equiv else ''), st, clause, strict and not proof,
                    'your resume, website and past work are the proof (thresholds.missing_degree)' if proof else 'facts.yaml education',
                    blocking=strict and not equiv and not proof, need=f"a {LEVEL_NAME[need]}",
                    have=f'yours: {LEVEL_NAME[deg]}' if deg is not None else None))
        # -- certifications
        alts = bool(re.search(r'\bor\b|/|\bone\s+of\b|\bany\s+of\b', sent))
        names = [x.group(1) for x in _CERT_RX.finditer(sent if alts else clause)] if _CERT_RX.search(clause) else []
        names = [n for n in dict.fromkeys(names) if n not in _CERT_AMBIGUOUS or _CERT_CONTEXT.search(sent)]
        generic = False
        if not names and _CERT_WORD.search(clause) and (g := _CERT_GENERIC.search(clause)):
            gname = g.group(1).strip()
            if not re.match(r'^(?:Relevant|Professional|Any|Industry|Recognized|Recognised|A|An|The|Fully|Must|Be)$', gname):
                names, generic = [gname], True
        if names and (_CERT_WORD.search(clause) or (strict and all(n in STRONG_CERTS for n in names))):
            def has(n):
                nl = n.lower()
                if any(nl in a or a in nl for a in avoid if a):
                    return False
                return bool(re.search(r'(?<![\w-])' + re.escape(nl) + r'(?![\w-])', certs_txt.lower()))
            got = [has(n) for n in names]
            ok = any(got) if alts else all(got)
            st = 'met' if ok else ('unmet' if F.get('certifications') is not None or F else 'unknown')
            joined = (' or ' if alts else ' and ').join(names)
            put(_ko('certification', joined, st, clause, strict, 'facts.yaml certifications (avoid_claims never count)',
                    blocking=strict and not generic and not _CERT_OPEN.search(sent),     # "PMP or similar" leaves room
                    need=f'{joined} certification', have='not in your resume facts'))
        # -- languages
        if _LANG_CTX.search(sent) or strict:
            in_sent = {_lang(x.group(1)) for x in _LANG_RX.finditer(sent)}
            choice = len(in_sent) > 1 and bool(re.search(r'\bor\b|/|\bone\s+of\b|\bany\s+of\b', sent)) and any(_speaks(langs, x) for x in in_sent)
            for lm in _LANG_RX.finditer(clause):
                before, after = clause[:lm.start()], clause[lm.end():]
                if _LANG_THING.search(after) or not (_LANG_BEFORE.search(before) or _LANG_AFTER.search(after)):
                    continue          # "the German market", "our French and German teams"
                lang = _lang(lm.group(1))
                mine = _speaks(langs, lang)
                if mine is None and choice:
                    continue          # "English or Dutch": English is enough
                if mine is None:
                    # an English resume without a language list still means some English: ask, don't drop
                    st = 'unmet' if langs and lang != 'english' else 'unknown'
                elif _LANG_HIGH.search(sent) and _LANG_LOW.search(mine):
                    st = 'unmet'
                else:
                    st = 'met'
                high = bool(_LANG_HIGH.search(sent))
                put(_ko('language', lang.title() + (' (fluent)' if high else ''), st, clause, strict,
                        'facts.yaml languages / answers.yaml languages', need=('fluent ' if high else '') + lang.title(),
                        have=f'yours: {mine.strip()}' if mine else 'not in your languages'))
        # -- minimum years
        if _EXP_CTX.search(clause) and not _NOT_CANDIDATE.search(clause):
            rd = lambda t: [int(x.group(1)) for x in _YEARS.finditer(t) if 0 < int(x.group(1)) <= 40]  # noqa: E731
            nums = rd(clause)
            if nums:
                # "8 years, or 5 with a Master's degree": the lower number can be enough
                need = min(rd(sent)) if re.search(r'\bor\b(?!\s+(?:more|above|over))', sent) else max(nums)
                st = 'unknown' if years is None else 'met' if years >= need else 'unmet'
                # one year short is common and often fine; block only on a clear gap
                gap = (need - years) if years is not None else 0
                put(_ko('years', f'{need}+ years experience', st, clause, strict, f'candidate total: {years} years',
                        blocking=strict and gap >= 2, need=f'{need}+ years of experience', have=f'you have {years:g}' if years is not None else None))
    return out


def eligibility_of(kos):
    if any(k['status'] == 'unmet' and k['blocking'] for k in kos):
        return 'fail'
    if any(k['status'] == 'unknown' and (k['strict'] or k['kind'] in ('nationals_only', 'citizenship', 'work_authorization'))
           for k in kos) or any(k['status'] == 'unmet' for k in kos):
        return 'unknown'
    return 'ok'


# ============================================================================= 4. cross-board de-duplication
ATS_HOSTS = ('greenhouse.io', 'lever.co', 'ashbyhq.com', 'workable.com', 'smartrecruiters.com', 'myworkdayjobs.com',
             'workday.com', 'myworkdaysite.com', 'recruitee.com', 'teamtailor.com', 'bamboohr.com', 'breezy.hr', 'jobvite.com',
             'icims.com', 'taleo.net', 'successfactors.com', 'successfactors.eu', 'oraclecloud.com', 'zohorecruit.com',
             'personio.de', 'personio.com', 'pinpointhq.com', 'rippling.com', 'jazzhr.com', 'applytojob.com')
BOARD_HOSTS = ('remotive.com', 'remoteok.com', 'remoteok.io', 'himalayas.app', 'weworkremotely.com', 'glassdoor.', 'monster.',
               'naukri.com', 'wellfound.com', 'angel.co', 'ziprecruiter.', 'simplyhired.', 'jooble.', 'careerjet.',
               'dubizzle.', 'tanqeeb.', 'drjobs.', 'wuzzuf.', 'akhtaboot.', 'foundit.', 'jobsdb.', 'seek.', 'reed.co.uk',
               'totaljobs.', 'stepstone.', 'workingnomads.', 'jobicy.', 'remote.co', 'flexjobs.', 'builtin.')
ROUTE_RANK = {'employer': 0, 'regional': 1, 'indeed': 2, 'board': 3, 'linkedin': 4}
EMPLOYER_PLATFORMS = {'greenhouse', 'lever', 'ashby', 'workable', 'smartrecruiters', 'workday', 'direct', 'employer'}


def route_of(url, platform=None):
    host = (urlparse(url or '').hostname or '').lower()
    if host.startswith('www.'):
        host = host[4:]
    if not host:
        return 'employer' if platform in EMPLOYER_PLATFORMS else 'board'
    if url.lower().startswith('mailto:'):
        return 'board'
    if 'linkedin.com' in host:
        return 'linkedin'
    if 'indeed.' in host:
        return 'indeed'
    if any(h in host for h in ('bayt.com', 'gulftalent.com', 'naukrigulf.com')):
        return 'regional'
    if any(host == h or host.endswith('.' + h) for h in ATS_HOSTS):
        return 'employer'
    if any(h in host for h in BOARD_HOSTS):
        return 'board'
    if platform in EMPLOYER_PLATFORMS or platform in ('manual',):
        return 'employer'
    return 'employer'   # an unknown host behind a job's apply button is the employer's own site


def _source(row):
    url = row.get('apply_url') or row['url']
    return {'job_id': row['id'], 'platform': row['platform'], 'url': row['url'], 'apply_url': row.get('apply_url'),
            'apply_type': row.get('apply_type'), 'route': route_of(url, row['platform'])}


_TITLE_SYN = {'mgr': 'manager', 'mngr': 'manager', 'eng': 'engineer', 'engr': 'engineer', 'dev': 'developer',
              'snr': '', 'swe': 'software engineer', 'and': '', 'of': '', 'the': '', 'for': '', 'a': '', 'in': '', 'at': '',
              'remote': '', 'hybrid': '', 'onsite': '', 'urgent': '', 'hiring': '', 'job': '', 'role': '', 'position': '', 'vacancy': ''}


def title_tokens(title):
    t = re.sub(r'\s+', ' ', db._SENIOR.sub(' ', db.clean_title(title))).strip()
    out = set()
    for w in t.split():
        w = _TITLE_SYN.get(w, w)
        for x in w.split():
            if len(x) > 3 and x.endswith('s') and not x.endswith('ss'):
                x = x[:-1]
            if x:
                out.add(x)
    return out


def title_similarity(a, b):
    """Token-set similarity after normalization: shared tokens / tokens of the longer title (1.0 = same words)."""
    A, B = title_tokens(a), title_tokens(b)
    if not A or not B:
        return 0.0
    return len(A & B) / max(len(A), len(B))


def same_job(a, b):
    """Is b the same posting as a, seen again or on another board? 0 = no, else a similarity >= FUZZY_MIN.
    Employer and place must agree. Titles may differ in word order, abbreviations or an extra word; a different level
    ("Senior" / "Junior", "II" / "III") or a different team ("Payments" / "Lending") is another job. The descriptions
    decide the close calls."""
    if db.norm_company(a['company']) != db.norm_company(b['company']) or not places.same_place(a.get('location'), b.get('location')):
        return 0.0
    A, B = title_tokens(a['title']), title_tokens(b['title'])
    sim = title_similarity(a['title'], b['title'])
    text = db.text_similarity(a.get('description'), b.get('description'))
    other_board = a.get('platform') != b.get('platform')
    copied = text is not None and text >= 0.8
    if db.different_posting(a, b):
        return 0.0
    la, lb = db.title_levels(a['title']), db.title_levels(b['title'])
    if la != lb and (la and lb or not (other_board and copied)):
        return 0.0
    if A - B and B - A:                       # both titles say something the other does not
        return sim if sim >= FUZZY_MIN and copied else 0.0
    if sim >= FUZZY_MIN:
        return sim
    return FUZZY_MIN if other_board and copied and sim >= 0.5 else 0.0


def canonical_of(c, jid, depth=0):
    r = c.execute('SELECT id,status,status_reason,dupe_of FROM jobs WHERE id=?', (jid,)).fetchone()
    if not r or depth > 8:
        return jid
    nxt = r['dupe_of']
    if not nxt and r['status'] == 'duplicate' and (m := re.match(r'same as (.+?)(?: \(same company.*)?$', r['status_reason'] or '')):
        nxt = m.group(1)                      # ids made from a link contain spaces
    if nxt and nxt != jid and c.execute('SELECT 1 FROM jobs WHERE id=?', (nxt,)).fetchone():
        return canonical_of(c, nxt, depth + 1)
    return jid


def _group(c, canon_id):
    """The job and every other sighting of it (not other jobs that merely share its title)."""
    rows = c.execute("SELECT * FROM jobs WHERE id=? OR dupe_of=? OR (status='duplicate' AND (status_reason=? OR "
                     "substr(status_reason,1,?)=?))",
                     (canon_id, canon_id, f'same as {canon_id}', len(canon_id) + 10, f'same as {canon_id} (')).fetchall()
    return [dict(r) for r in rows]


def _fuzzy_match(c, row):
    """Earliest non-duplicate job within FUZZY_DAYS that is the same posting (similarity >= FUZZY_MIN)."""
    since = (_now() - dt.timedelta(days=FUZZY_DAYS)).isoformat(timespec='seconds')
    comp = db.norm_company(row['company'])
    best = None
    for r in c.execute("SELECT id,platform,title,company,location,description,found_at,posted_at FROM jobs WHERE id<>? AND found_at>=? "
                       "AND status<>'duplicate' AND dupe_of IS NULL ORDER BY found_at, id", (row['id'], since)):
        if r['company'] != row['company'] and db.norm_company(r['company']) != comp:
            continue
        s = same_job(row, dict(r))
        if s >= FUZZY_MIN and (best is None or s > best[1]):
            best = (r['id'], s)
    return best


def merge_sources(c, canon_id):
    """Collect every sighting of the canonical job and point apply_url at the best route."""
    canon = db.get(c, canon_id)
    group = _group(c, canon_id)
    srcs = [_source(canon)] + [_source(r) for r in group if r['id'] != canon_id]
    if canon.get('careers_url') and canon.get('careers_status') != 'not_listed':
        srcs.append({'job_id': canon_id, 'platform': 'employer', 'url': canon['careers_url'], 'apply_url': canon['careers_url'],
                     'apply_type': 'external', 'route': 'employer'})
    seen, uniq = set(), []
    for s in srcs:
        k = (s['url'], s.get('apply_url'))
        if k not in seen:
            seen.add(k); uniq.append(s)
    best = min(uniq, key=lambda s: ROUTE_RANK.get(s['route'], 5))      # stable: the canonical wins ties
    upd = {'sources': json.dumps(uniq, ensure_ascii=False)}
    own_url = canon.get('apply_url') or canon['url']
    if best['route'] != route_of(own_url, canon['platform']) and ROUTE_RANK[best['route']] < ROUTE_RANK[route_of(own_url, canon['platform'])]:
        upd['apply_url'] = best.get('apply_url') or best['url']
        upd['apply_type'] = 'external' if best['route'] == 'employer' else (best.get('apply_type') or 'unknown')
    for r in group:
        if r['id'] != canon_id and r.get('dupe_of') != canon_id:
            c.execute('UPDATE jobs SET dupe_of=? WHERE id=?', (canon_id, r['id']))
    sets = ','.join(f'{k}=?' for k in upd)
    c.execute(f'UPDATE jobs SET {sets} WHERE id=?', (*upd.values(), canon_id))
    return uniq, best


# ======================================================================================== putting it together
def assess(c, jid, prof=None):
    """Compute risk + eligibility for one job and store them (no status change). Returns the result dict."""
    p = prof or rules.profile()
    j = db.get(c, jid)
    flags = scam_flags(j, p, c)
    canon = canonical_of(c, jid)
    if (g := ghost_flag(c, canon)):
        flags.append(g)
    if j.get('careers_status') == 'not_listed':
        flags.append({'code': 'not_on_careers_page', 'severity': 'medium', 'kind': 'ghost',
                      'text': "not listed on the employer's own careers page", 'evidence': j.get('careers_url') or ''})
    kos = knockouts(j, p, c)
    res = {'risk': risk_level(flags), 'risk_flags': flags, 'eligibility': eligibility_of(kos), 'knockouts': kos}
    c.execute('UPDATE jobs SET risk=?, risk_flags=?, eligibility=?, knockouts=? WHERE id=?',
              (res['risk'], json.dumps(flags, ensure_ascii=False), res['eligibility'], json.dumps(kos, ensure_ascii=False), jid))
    return res


def filter_reason(res):
    """Why the job is filtered, in words a person understands, or None. The part before " (" is the statistics group."""
    if res['risk'] == 'high':
        bad = [f['text'] for f in res['risk_flags'] if f['severity'] == 'high'] or \
              [f['text'] for f in res['risk_flags'] if f['severity'] == 'medium' and f.get('kind') == 'scam']
        return SCAM_PREFIX + '; '.join(bad)[:220]
    if res['eligibility'] == 'fail':
        bad = [k for k in res['knockouts'] if k['status'] == 'unmet' and k['blocking']]
        if (nat := next((k for k in bad if k.get('reason')), None)):
            return nat['reason']                       # the same text as the nationalization filter
        return (ELIG_PREFIX + 'needs ' + '; '.join((k.get('need') or k['requirement']) + (f" ({k['have']})" if k.get('have') else '')
                                                    for k in bad))[:260]
    return None


def after_add(c, job_id, prof=None):
    """Hook called by `jh.py add` for every newly inserted job, after the hard filters."""
    p = prof or rules.profile()
    j = db.get(c, job_id)
    out = {}
    if j['status'] == 'duplicate':                     # exact duplicate found by db.upsert_job
        canon = canonical_of(c, job_id)
        if canon != job_id:
            c.execute('UPDATE jobs SET dupe_of=? WHERE id=?', (canon, job_id))
            merge_sources(c, canon)
            assess(c, canon, p)                        # a repost can make the canonical a ghost job
        out['dupe_of'] = canon
    else:
        m = _fuzzy_match(c, j)
        if m:
            canon = canonical_of(c, m[0])
            c.execute('UPDATE jobs SET dupe_of=? WHERE id=?', (canon, job_id))
            if j['status'] == 'new':
                db.set_fields(c, job_id, status='duplicate',
                              status_reason=f'same as {canon} (same company, similar title {m[1]:.2f}, {j["platform"]})')
            merge_sources(c, canon)
            assess(c, canon, p)
            out['dupe_of'] = canon
        else:
            merge_sources(c, job_id)
    res = assess(c, job_id, p)
    j = db.get(c, job_id)
    if j['status'] == 'new' and j.get('source') != 'manual' and (why := filter_reason(res)):   # a job the user added stays
        db.set_fields(c, job_id, status='filtered_out', status_reason=why)
        out['filtered'] = why
    return {**out, 'risk': res['risk'], 'eligibility': res['eligibility']}


def _loads(s, default=None):
    try:
        return json.loads(s) if s else default
    except ValueError:
        return default


def view(c, jid, live=False):
    j = db.get(c, jid)
    stored = j.get('risk') is not None and not live
    if not stored:
        p = rules.profile()
        flags = scam_flags(j, p, c)
        if (g := ghost_flag(c, canonical_of(c, jid))):
            flags.append(g)
        kos = knockouts(j, p, c)
        q = {'risk': risk_level(flags), 'risk_flags': flags, 'eligibility': eligibility_of(kos), 'knockouts': kos}
    else:
        q = {'risk': j['risk'], 'risk_flags': _loads(j['risk_flags'], []), 'eligibility': j['eligibility'],
             'knockouts': _loads(j['knockouts'], [])}
    hours, apply_by, basis = rules.freshness(j.get('posted_at'), j.get('found_at'))
    canon = canonical_of(c, jid)
    dupes = [r[0] for r in c.execute("SELECT id FROM jobs WHERE dupe_of=? AND id<>?", (jid, jid))]
    return {'id': jid, 'title': j['title'], 'company': j['company'], 'status': j['status'], 'status_reason': j['status_reason'],
            **q, 'computed': 'stored' if stored else 'live',
            'posted_hours': hours, 'apply_by': apply_by, 'age_basis': basis,
            'dupe_of': j.get('dupe_of') or (canon if canon != jid else None), 'duplicates': dupes,
            'sources': _loads(j.get('sources'), []) or [_source(j)], 'url': j['url'], 'apply_url': j.get('apply_url'),
            'apply_route': route_of(j.get('apply_url') or j['url'], j['platform']),
            'careers_url': j.get('careers_url'), 'careers_status': j.get('careers_status')}


ACTIVE = ('new', 'scored', 'low_fit', 'maybe', 'shortlisted', 'tailored', 'queued', 'needs_you')


# reasons written by the automatic filters (also the wording of earlier versions): recheck --all may undo these
RULE_REASONS = (SCAM_PREFIX, ELIG_PREFIX, nationalization.PREFIX, 'job title is on your skip list', 'has a phrase on your reject list',
                'workplace is outside', 'remote, but', 'salary is below your minimum', 'you already applied to this company',
                'title excluded', 'hard reject', 'onsite/hybrid outside', 'remote but restricted', 'remote eligibility unclear',
                'salary below floor', 'company cap reached')


def recheck(c, all_=False, prof=None):
    """Re-run the checks on jobs not applied yet. Filters out jobs that are now high risk / not eligible; with --all also
    looks at filtered/duplicate/closed jobs and returns ones an automatic filter dropped (and that pass now, for example
    after you changed a setting) to 'new'."""
    p = prof or rules.profile()
    sts = [s for s in db.STATUSES if s not in DONE] if all_ else list(ACTIVE)
    ids = [r[0] for r in c.execute(f"SELECT id FROM jobs WHERE status IN ({','.join('?' * len(sts))}) ORDER BY found_at, id", sts)]
    res = {'checked': 0, 'filtered_out': [], 'restored': [], 'risk': {}, 'eligibility': {}}
    for jid in ids:
        j = db.get(c, jid)
        if j['status'] != 'duplicate':
            merge_sources(c, canonical_of(c, jid))
        q = assess(c, jid, p)
        res['checked'] += 1
        res['risk'][q['risk']] = res['risk'].get(q['risk'], 0) + 1
        res['eligibility'][q['eligibility']] = res['eligibility'].get(q['eligibility'], 0) + 1
        why = filter_reason(q)
        if why and j['status'] in ACTIVE and j.get('source') != 'manual':
            db.set_fields(c, jid, status='filtered_out', status_reason=why)
            res['filtered_out'].append({'id': jid, 'reason': why})
        elif not why and j['status'] == 'filtered_out' and (j['status_reason'] or '').startswith(RULE_REASONS):
            if not rules.hard_filter(j, p, c):
                db.set_fields(c, jid, status='new', status_reason='passed job-quality recheck')
                res['restored'].append(jid)
    return res


# ================================================================================================ CLI + API
def _cmd_quality(args):
    if not args:
        return {'error': 'usage: quality <id> | quality --new [n]'}, 2
    with db.connect() as c:
        if args[0] == '--new':
            n = int(args[1]) if len(args) > 1 else 15
            ids = [r[0] for r in c.execute("SELECT id FROM jobs WHERE status='new' ORDER BY found_at LIMIT ?", (n,))]
            return [{k: v for k, v in view(c, i).items() if k in ('id', 'title', 'company', 'risk', 'risk_flags', 'eligibility',
                                                                   'knockouts', 'posted_hours', 'apply_by')} for i in ids]
        return view(c, args[0], live='--live' in args)


def _cmd_recheck(args):
    with db.connect() as c:
        return recheck(c, all_='--all' in args)


def _cmd_careers(args):
    """careers <id> <careers_url> [--not-listed]   record the employer's own posting (preferred apply route), or that the
    careers page was checked and the job is not there (ghost signal)."""
    if len(args) < 2:
        return {'error': 'usage: careers <id> <url> [--not-listed]'}, 2
    jid, url = args[0], args[1]
    if not re.match(r'^https?://', url):
        return {'error': 'url must start with http(s)://'}, 2
    st = 'not_listed' if '--not-listed' in args else 'listed'
    with db.connect() as c:
        canon = canonical_of(c, jid)
        c.execute('UPDATE jobs SET careers_url=?, careers_status=? WHERE id=?', (url, st, canon))
        merge_sources(c, canon)
        q = assess(c, canon)
        j = db.get(c, canon)
    return {'id': canon, 'careers_status': st, 'apply_url': j['apply_url'], 'risk': q['risk']}


def _route_quality(params, body, id):
    with db.connect() as c:
        return view(c, id, live=str(params.get('live', '')) in ('1', 'true'))


COMMANDS = {
    'quality': (_cmd_quality, 'quality <id> [--live] | quality --new [n]   scam/ghost risk, eligibility knockouts, sources, freshness'),
    'recheck': (_cmd_recheck, 'recheck [--all]                re-run job-quality checks on jobs not applied yet (--all: also bring back filtered jobs that pass now)'),
    'careers': (_cmd_careers, "careers <id> <url> [--not-listed]   record the employer's own posting (or that it is missing)"),
}
ROUTES = [
    ('GET', r'^/api/job/(?P<id>[^/]+)/quality$', _route_quality),
]
