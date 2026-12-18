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
import rules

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
COUNTRIES = {
    'kuwait': ['kuwaiti', 'kuwait'],
    'united arab emirates': ['emirati', 'uae', 'emirates', 'united arab emirates', 'u.a.e', 'dubai', 'abu dhabi', 'sharjah'],
    'saudi arabia': ['saudi', 'saudi arabian', 'ksa', 'saudi arabia', 'riyadh', 'jeddah', 'dammam'],
    'qatar': ['qatari', 'qatar', 'doha'],
    'oman': ['omani', 'oman', 'muscat'],
    'bahrain': ['bahraini', 'bahrain', 'manama'],
    'egypt': ['egyptian', 'egypt', 'cairo'], 'jordan': ['jordanian', 'jordan', 'amman'], 'lebanon': ['lebanese', 'lebanon'],
    'iraq': ['iraqi', 'iraq'], 'syria': ['syrian', 'syria'], 'morocco': ['moroccan', 'morocco'], 'tunisia': ['tunisian'],
    'algeria': ['algerian'], 'palestine': ['palestinian'], 'yemen': ['yemeni'], 'sudan': ['sudanese'], 'libya': ['libyan'],
    'india': ['indian', 'india'], 'pakistan': ['pakistani', 'pakistan'], 'bangladesh': ['bangladeshi'], 'sri lanka': ['sri lankan'],
    'nepal': ['nepali', 'nepalese'], 'philippines': ['filipino', 'philippine', 'philippines'], 'iran': ['iranian', 'iran'],
    'turkey': ['turkish', 'turkey', 'turkiye'], 'united states': ['american', 'us', 'u.s', 'usa', 'u.s.a', 'united states'],
    'united kingdom': ['british', 'uk', 'u.k', 'united kingdom', 'britain', 'england'], 'canada': ['canadian', 'canada'],
    'australia': ['australian', 'australia'], 'new zealand': ['new zealander', 'new zealand'], 'ireland': ['irish', 'ireland'],
    'germany': ['german', 'germany'], 'france': ['french', 'france'], 'netherlands': ['dutch', 'netherlands'],
    'spain': ['spanish', 'spain'], 'italy': ['italian', 'italy'], 'portugal': ['portuguese', 'portugal'],
    'belgium': ['belgian'], 'sweden': ['swedish', 'sweden'], 'poland': ['polish', 'poland'], 'greece': ['greek'],
    'singapore': ['singaporean', 'singapore'], 'malaysia': ['malaysian', 'malaysia'], 'indonesia': ['indonesian'],
    'china': ['chinese', 'china'], 'japan': ['japanese', 'japan'], 'south korea': ['korean'], 'nigeria': ['nigerian'],
    'kenya': ['kenyan'], 'south africa': ['south african', 'south africa'], 'ghana': ['ghanaian'], 'brazil': ['brazilian'],
    'mexico': ['mexican'], 'switzerland': ['swiss', 'switzerland'], 'austria': ['austrian'], 'denmark': ['danish'],
    'norway': ['norwegian'], 'finland': ['finnish'], 'israel': ['israeli'], 'russia': ['russian'], 'ukraine': ['ukrainian'],
}
GCC = {'kuwait', 'united arab emirates', 'saudi arabia', 'qatar', 'oman', 'bahrain'}
ARAB = GCC | {'egypt', 'jordan', 'lebanon', 'iraq', 'syria', 'morocco', 'tunisia', 'algeria', 'palestine', 'yemen', 'sudan', 'libya'}
EU = {'germany', 'france', 'netherlands', 'spain', 'italy', 'portugal', 'belgium', 'sweden', 'poland', 'greece', 'ireland',
      'austria', 'denmark', 'finland'}
_ALIAS = {a: k for k, al in COUNTRIES.items() for a in al}
_ISATION = {'kuwaiti': 'kuwait', 'emirati': 'united arab emirates', 'saudi': 'saudi arabia', 'omani': 'oman',
            'qatari': 'qatar', 'bahraini': 'bahrain'}


def _countries(text):
    """Set of country keys named by a short phrase ('Kuwaiti', 'GCC', 'the UAE'), or None when nothing is recognised."""
    t = re.sub(r'[^a-z. ]+', ' ', (text or '').lower()).strip()
    t = re.sub(r'^(the|a|an)\s+', '', t).strip(' .')
    if not t or len(t.split()) > 5:
        return None
    t2 = t[:-1] if t.endswith('s') and t[:-1] in _ALIAS else t
    if t2 in _ALIAS:
        return {_ALIAS[t2]}
    if re.search(r'\bgcc\b|\bgulf\b', t):
        return set(GCC)
    if re.search(r'\barabs?\b(?!\s+emirates)', t):
        return set(ARAB)
    if re.search(r'\b(eu|eea|european union|europe)\b', t):
        return set(EU)
    found = set()
    for alias, key in _ALIAS.items():   # 'us' only as the whole phrase ("join us" is not the United States)
        if alias in ('us', 'u.s') or len(alias) < 3:
            continue
        if re.search(r'(?<![a-z])' + re.escape(alias) + r's?(?![a-z])', t):
            found.add(key)
    return found or None


def _candidate_nationalities():
    v = _answer('identity.nationality')
    if _yes(v) is None and (v is None or str(v).strip().upper() in ('', 'ASK')):
        return None
    out = set()
    for part in re.split(r'[,/&;]|\band\b', str(v)):
        out |= _countries(part) or set()
    return out or None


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
    cs = _countries(re.sub(r'(?i)\bremote\b:?', ' ', job.get('location') or ''))
    return next(iter(cs)) if cs and len(cs) == 1 else None


# ============================================================================================ 1. scam & ghost
_APPS = r'(?:whats\s?app|telegram|signal\s+app|wechat|viber|kik\s+messenger|imo\s+app)'
_CHAT_HIGH = [
    re.compile(r'(?:interview|screening|onboarding|assessment)[^.\n]{0,60}\b(?:on|via|over|through|using)\s+(?:a\s+)?'
               r'(?:' + _APPS + r'|text\s+messag\w*|texting|sms|instant\s+messag\w*|(?:google\s+)?hangouts|chat\s+app)', re.I),
    re.compile(_APPS + r'\s+(?:interview|screening)', re.I),
]
_CHAT_MED = [
    re.compile(r'\b(?:contact|message|text|reach|dm|ping|apply|whatsapp|send\s+(?:your\s+|ur\s+)?(?:cv|resume|cvs)|'
               r'share\s+(?:your\s+)?(?:cv|resume))\b[^.\n]{0,40}?\b(?:on|via|through|at|to|by|in)\s+(?:our\s+|my\s+|the\s+)?'
               + _APPS, re.I),
    re.compile(_APPS + r'\s*(?:only\s*)?(?:number|no\.?|#|id|contact|me|us|hr)?\s*[:\-]?\s*\+?\d[\d\s\-]{6,}', re.I),
    re.compile(_APPS + r'\s+(?:us|me|hr|the\s+recruiter)\b', re.I),
]
_FEE = [
    re.compile(r'\b(?:registration|processing|application|visa|training|onboarding|placement|recruitment|joining|'
               r'admin(?:istration|istrative)?|medical|documentation|document|interview|equipment|enrol(?:l)?ment)\s+'
               r'(?:fees?|charges?|deposit|payment)\b', re.I),
    re.compile(r'\b(?:refundable|security|registration|initial|small)\s+deposit\b|\bdeposit\s+(?:of\s+)?(?:\$|usd|aed|kwd|sar|qar|'
               r'omr|bhd|inr|rs\.?|€|£)\s?\d', re.I),
    re.compile(r'\bpay\s+(?:a\s+|the\s+|an\s+)?(?:small\s+|one[- ]time\s+|refundable\s+|nominal\s+)?(?:fee|deposit)s?\b', re.I),
    re.compile(r'\b(?:you|candidates?|applicants?|selected\s+candidates?)\s+(?:will\s+)?(?:need\s+to|must|have\s+to|are\s+required\s+to|'
               r'should)\s+(?:pay|purchase|buy)\b', re.I),
    re.compile(r'\b(?:purchase|buy)\s+(?:your\s+own\s+|a\s+)?(?:starter\s+kit|software\s+package|training\s+package)\b', re.I),
    re.compile(r'\bfees?\s+(?:is|are|will\s+be)?\s*(?:required|payable|applicable|to\s+be\s+paid)\b', re.I),
]
_NEG_BEFORE = re.compile(r'\b(?:no|never|not|free\s+of|without|zero|don\'?t|do\s+not|won\'?t|will\s+not)\b[^.\n]{0,25}$', re.I)
_COVERED_AFTER = re.compile(r'^[^.\n]{0,45}\b(?:paid|covered|provided|reimbursed|borne|sponsored|handled)\s+by\s+'
                            r'(?:the\s+)?(?:company|employer|us|client|organi[sz]ation)\b', re.I)
_COVERED_AFTER2 = re.compile(r'^\s*(?:,\s*)?(?:is\s+|are\s+|will\s+be\s+)?(?:company[- ]paid|free|waived|covered|reimbursed|included)\b', re.I)
_REQ_CTX = r'(?:send|provide|share|submit|forward|attach|email|upload|whatsapp|along\s+with|together\s+with|copy\s+of|need\s+your|require\s+your|include)'
_BANK = re.compile(_REQ_CTX + r'[^.\n]{0,60}?\b(bank\s+(?:account\s+)?(?:details|information|info|number|statement)s?|'
                   r'account\s+number|routing\s+number|iban|credit\s+card|debit\s+card|card\s+details|'
                   r'social\s+security\s+(?:number|no)|ssn)\b', re.I)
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
# Rough USD per unit, only to spot salaries far above any normal range for the title (not for comparisons with floors).
USD = {'USD': 1, 'KWD': 3.25, 'BHD': 2.65, 'OMR': 2.6, 'AED': 0.272, 'SAR': 0.267, 'QAR': 0.275, 'EUR': 1.08, 'GBP': 1.27,
       'INR': 0.012}
_LEVEL_ENTRY = re.compile(r'\b(?:intern|internship|junior|jr|entry|trainee|graduate|fresher|assistant|clerk|receptionist|'
                          r'cashier|data\s+entry|customer\s+service|call\s+cent(?:er|re)|helper|packer|warehouse|driver|'
                          r'part[- ]time|work\s+from\s+home)\b', re.I)
_LEVEL_EXEC = re.compile(r'\b(?:director|head|vp|vice\s+president|chief|cto|ceo|cfo|coo|cio|partner|general\s+manager|svp|evp)\b', re.I)
_LEVEL_SENIOR = re.compile(r'\b(?:senior|sr|lead|principal|staff|manager|architect)\b', re.I)
_SAL_SNIP = re.compile(r'\b(?:earn(?:ings?)?|salary|income|pay(?:ing)?\s+(?:up\s+to|of|range)|compensation)\b[^.\n]{0,70}', re.I)
_APPLICANT = re.compile(r'\b(?:your|ur|cv|cvs|resume|application|applying|applicants?|candidates?)\b', re.I)


def _monthly(text):
    amt, cur = rules._salary_monthly(text)
    if not amt:
        return None, None
    t = text.lower()
    if not re.search(r'year|annual|annum|/yr|p\.a|hour|/hr|month|/mo|monthly', t):
        if re.search(r'per\s+day|a\s+day|/day|daily', t):
            amt *= 22
        elif re.search(r'per\s+week|a\s+week|/week|weekly', t):
            amt *= 4.33
        elif cur in ('USD', 'EUR', 'GBP') and amt >= 30000:
            amt /= 12           # "$120,000" with no period is an annual figure
    return amt, cur


def _salary_flag(job):
    title = job.get('title') or ''
    cap = 80000 if _LEVEL_EXEC.search(title) else 8000 if _LEVEL_ENTRY.search(title) else \
        40000 if _LEVEL_SENIOR.search(title) else 25000
    texts = [job.get('salary_text') or ''] + [m.group(0) for m in _SAL_SNIP.finditer(job.get('description') or '')]
    for t in texts:
        if not t:
            continue
        amt, cur = _monthly(t)
        if amt and cur in USD and amt * USD[cur] > cap:
            usd = round(amt * USD[cur])
            return {'code': 'salary_outlier', 'severity': 'medium', 'kind': 'scam',
                    'text': f'pay far above the usual range for this title (~{usd:,} USD/month)', 'evidence': t.strip()[:160]}
    return None


def _first(patterns, text, skip_negated=False):
    for rx in patterns:
        for m in rx.finditer(text):
            if skip_negated:
                before, after = text[max(m.start() - 40, 0):m.start()], text[m.end():m.end() + 60]
                if _NEG_BEFORE.search(before) or _COVERED_AFTER.search(after) or _COVERED_AFTER2.search(after):
                    continue
            return m
    return None


def _req_match(rx, text):
    """A document/bank request aimed at the applicant (not, say, an HR job that handles employees' passports)."""
    for m in rx.finditer(text):
        if _NEG_BEFORE.search(text[max(m.start() - 40, 0):m.start()]):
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

    if (m := _first(_CHAT_HIGH, text)):
        add('off_platform_interview', 'high', 'interview or screening over a chat app / text messages', m)
    elif (m := _first(_CHAT_MED, text)):
        add('off_platform_chat', 'medium', 'asks to move to WhatsApp/Telegram/personal chat before any interview', m)
    if (m := _first(_FEE, text, skip_negated=True)):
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
        add('vague_urgent', 'medium', 'very short description with "immediate joining"/urgent hiring', m)
    if job.get('posted_at') and (pd := _parse_dt(job['posted_at'])):
        days = (_now() - pd).total_seconds() / 86400
        lim = ((p.get('thresholds') or {}).get('max_posting_age_days'))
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
                   r'beneficial|good[- ]to[- ]have|optional|not\s+required|not\s+mandatory|not\s+essential)\b', re.I)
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


def _clauses(text):
    """[(clause, strict, preferred, marker, sentence)] with the section (requirements / preferred / other) carried across
    list items. preferred = in a "nice to have" section or marked preferred; marker = the clause itself says so."""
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
                'preferred' if _HEAD_PREF.search(head) else 'required' if _HEAD_REQ.search(head) else \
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


# --- requirement patterns
_NAT = [
    re.compile(r'\b([a-z]+(?:\s+[a-z]+)?)\s+nationals?\s+only\b', re.I),
    re.compile(r'\bonly\s+(?:for\s+|open\s+to\s+)?([a-z]+(?:\s+[a-z]+)?)\s+(?:nationals?|citizens)\b', re.I),
    re.compile(r'\b(?:open|available|restricted|limited)\s+(?:only\s+)?to\s+([a-z]+(?:\s+[a-z]+)?)\s+(?:nationals?|citizens)\b', re.I),
    re.compile(r'\bnationals?\s+of\s+([a-z]+(?:\s+[a-z]+)?)\s+only\b', re.I),
    re.compile(r'\bnationality\s*[:\-]\s*([a-z][a-z ]{2,30}?)(?=\s*(?:$|[,.;\n|]|\s+(?:gender|location|age|salary)\b))', re.I),
    re.compile(r'\b(kuwaiti|emirati|saudi|omani|qatari|bahraini)s\s+only\b', re.I),
    re.compile(r'\b(locals?)\s+only\b', re.I),
]
_ISATION_RX = re.compile(r'\b(kuwaiti|emirati|saudi|omani|qatari|bahraini)[sz]ation\b', re.I)
_NAT_ANY = re.compile(r'^(?:any|all|open|unspecified|not\s+specified|no\s+preference|any\s+nationality|all\s+nationalities)\b', re.I)
_AUTH = re.compile(r'\b(?:authori[sz]ed|authori[sz]ation|eligible|eligibility|right|permitted|legally\s+able|permission)\s+to\s+'
                   r'work\s+in\s+(?:the\s+)?([a-z .]{2,30}?)(?=\s+(?:without|with|and|is|are|for|as|on|at|by|or|now|today)\b|'
                   r'[,.;()]|$)', re.I)
_PERMIT = re.compile(r'\b(?:valid|current|existing|transferable)\s+(?:([a-z]{2,12})\s+)?(?:work\s+(?:permit|visa)|residence\s+'
                     r'(?:permit|visa)|residency|iqama|visa)(?:\s+(?:in|for)\s+(?:the\s+)?([a-z .]{2,30}?)'
                     r'(?=[,.;()]|\s+(?:is|are|required|and|or)\b|$))?', re.I)
_NO_SPONSOR = re.compile(r'\b(?:no|not|unable\s+to|cannot|can\'?t|will\s+not|won\'?t|do\s+not|don\'?t|does\s+not)\s+'
                         r'(?:\w+\s+){0,3}sponsor(?:ship)?\b|\bsponsorship\s+(?:is\s+)?(?:not\s+)(?:available|provided|offered)', re.I)
_CITIZEN = re.compile(r'\b(?:must\s+(?:be|hold)\s+(?:a\s+|an\s+)?)?([a-z.]{2,15})\s+citizen(?:s|ship)?\b(?=[^.\n]{0,25}'
                      r'(?:only|required|mandatory|is\s+a\s+must))|\bmust\s+(?:be|hold)\s+(?:a\s+|an\s+)?([a-z.]{2,15})\s+'
                      r'citizen(?:ship)?\b|\bcitizens?\s+only\b|\bcitizenship\s+(?:is\s+)?required\b', re.I)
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
        (3, re.compile(r'\b(?:master\'?s?|m\.?sc|mba|m\.b\.a|m\.?eng|postgraduate\s+degree|graduate\s+degree)\b', re.I)),
        (2, re.compile(r'\b(?:bachelor\'?s?|b\.?sc|b\.?eng|b\.?tech|undergraduate\s+degree|university\s+degree|'
                       r'college\s+degree|4[- ]year\s+degree)\b', re.I)),
        (1, re.compile(r'\b(?:diploma|associate\'?s?\s+degree)\b', re.I)),
        (0, re.compile(r'\bhigh\s+school\b', re.I))]
_DEG_GENERIC = re.compile(r'\bdegree\b', re.I)
_DEG_FACT = _DEG[:2] + [(3, re.compile(r'\b(?:ms|ma|m\.s|m\.a)(?![a-z])\.?\s+(?:in|of)\b', re.I)),
                        (2, re.compile(r'\b(?:bs|ba|b\.s|b\.a)(?![a-z])', re.I)), _DEG[2], (2, _DEG_GENERIC)] + _DEG[3:]
LEVEL_NAME = {4: 'doctorate', 3: "master's degree", 2: "bachelor's degree", 1: 'diploma', 0: 'high school'}
_EQUIV = re.compile(r'\bor\s+(?:an?\s+)?equivalent\b|\bor\s+(?:relevant|related|comparable)\s+(?:work\s+)?experience\b|'
                    r'\bequivalent\s+(?:practical\s+)?experience\b', re.I)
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
_LANG_CTX = re.compile(r'\b(?:fluen\w*|proficien\w*|native|bilingual|speak\w*|spoken|written|verbal|language|command\s+of|'
                       r'business[- ]level|working\s+knowledge|mother\s+tongue|communication)\b', re.I)
_LANG_HIGH = re.compile(r'\b(?:fluen\w*|native|bilingual|mother\s+tongue|excellent|full\s+professional)\b', re.I)
_LANG_LOW = re.compile(r'\b(?:basic|beginner|elementary|limited|a1|a2|learning)\b', re.I)
_YEARS = re.compile(r'(?:(?:minimum|min\.?)\s+(?:of\s+)?|at\s+least\s+|over\s+|more\s+than\s+)?(\d{1,2})\s*(?:\+|plus)?\s*'
                    r'(?:(?:-|–|to)\s*\d{1,2}\s*)?\+?\s*(?:years?|yrs?)\b', re.I)
_EXP_CTX = re.compile(r'\bexperience\b|\bexp\b|\byears?\s+(?:in|of|working|as)\b|\btrack\s+record\b', re.I)
_NOT_CANDIDATE = re.compile(r'\b(?:we|our|us|company|founded|established|history|in\s+business|serving|since|clients|warranty|'
                            r'contract|old|age|aged)\b', re.I)
_LOC = [re.compile(r'\b(?:must|should|need\s+to)\s+(?:be\s+)?(?:currently\s+)?(?:based|located|living|residing|reside|live|resident)\s+'
                   r'in\s+(?:the\s+)?([a-z][a-z ,]{1,40}?)(?=[.;()]|\s+(?:and|or|with|to|area|region|for)\b|,\s|$)', re.I),
        re.compile(r'\b(?:candidates|applicants)\s+(?:must\s+|should\s+)?(?:be\s+)?(?:currently\s+)?(?:based|located|residing|living)\s+'
                   r'in\s+(?:the\s+)?([a-z][a-z ,]{1,40}?)(?=[.;()]|\s+(?:and|or|with|to|only|area|region)\b|,\s|$)', re.I),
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


def _ko(kind, requirement, status, clause, strict, why, blocking=None):
    if blocking is None:
        blocking = strict
    return {'kind': kind, 'requirement': requirement, 'status': status, 'source_text': clause[:200],
            'strict': bool(strict), 'blocking': bool(blocking and status == 'unmet'), 'why': why}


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
    """Hard requirements found in the posting, each compared with facts.yaml and answers.yaml."""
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

    nats = _candidate_nationalities()
    jc = _job_country(job)
    years = candidate_years(F)
    deg = candidate_degree(F)
    langs = _candidate_languages(F)
    certs_txt = ' | '.join(str(x) for x in (F.get('certifications') or []))
    avoid = [str(x).lower() for x in (F.get('avoid_claims') or [])]
    facts_blob = json.dumps(F, ensure_ascii=False, default=str)
    last_auth = None

    for clause, strict, pref, marker, sent in _clauses(text):
        if marker:
            continue          # "Kuwaiti nationals preferred", "PMP is a plus": not a knockout
        # -- nationals only (any country)
        hit = None
        if (m := _ISATION_RX.search(clause)):
            hit = ({_ISATION[m.group(1).lower()]}, m.group(0))
        for rx in _NAT:
            if hit:
                break
            if (m := rx.search(clause)):
                val = m.group(1).strip()
                if rx.pattern.startswith(r'\bnationality') and _NAT_ANY.match(val):
                    continue
                cs = {jc} if val.lower().startswith('local') and jc else _countries(val)
                if val.lower().startswith('local') and not jc:
                    cs = None
                hit = (cs, m.group(0))
        if hit:
            cs, label = hit
            req = 'nationals only: ' + (', '.join(sorted(cs)) if cs else label)
            st = 'unknown' if not cs or nats is None else 'met' if nats & cs else 'unmet'
            put(_ko('nationals_only', req, st, clause, True,
                    'nationality not set in answers.yaml' if nats is None else 'answers.yaml identity.nationality'))
        # -- citizenship
        if (m := _CITIZEN.search(clause)) and not re.search(r'green\s+card|permanent\s+resident', clause, re.I):
            who = m.group(1) or m.group(2)
            cs = _countries(who) if who and who.lower() not in ('a', 'an', 'the', 'must', 'be') else ({jc} if jc else None)
            st = 'unknown' if not cs or nats is None else 'met' if nats & cs else 'unmet'
            put(_ko('citizenship', 'citizenship: ' + (', '.join(sorted(cs)) if cs else 'required'), st, clause, True,
                    'answers.yaml identity.nationality'))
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
            else:
                st, req = 'unknown', 'work authorization' + (f' ({where.strip()})' if where else '') + (
                    ' without sponsorship' if nosp else '')
            if country and not where and last_auth == country:
                out[:] = [k for k in out if not (k['kind'] == 'work_authorization' and country in k['requirement']
                                                 and 'sponsorship' not in k['requirement'])]
                seen.discard(('work_authorization', f'authorized to work in {country}'))
            last_auth = country or last_auth
            put(_ko('work_authorization', req, st, clause, strict or bool(nosp) or bool(am), 'answers.yaml work_authorization'))
        # -- location
        lm = next((x for x in (rx.search(clause) for rx in _LOC) if x), None)
        loc_where = lm.group(1).strip(' ,') if lm else None
        if not lm and _LOCALS.search(clause):
            lm, loc_where = _LOCALS.search(clause), (job.get('location') or '')
        if lm and loc_where:
            L = p.get('locations') or {}
            places = [str(x).lower() for x in (L.get('onsite_hybrid_allowed') or [])]
            if (job.get('work_mode') == 'remote') or 'remote' in (job.get('location') or '').lower():
                places += [str(x).lower() for x in (L.get('remote_allowed_markers') or [])]
            cand = p.get('candidate') or {}
            places += [str(x).lower() for x in (cand.get('base_city'), cand.get('country'), _answer('identity.city'),
                                                _answer('identity.country')) if x and str(x).upper() != 'ASK']
            w = loc_where.lower()
            wc, pc = _countries(w) or set(), set()
            for x in places:
                pc |= _countries(x) or set()
            ok = any(x and (x in w or w in x) for x in places) or bool(wc and wc & pc)
            hard = bool(_LOC_HARD.search(lm.group(0)))
            reloc = _yes(_answer('work_authorization.willing_to_relocate'))
            st = 'met' if ok else 'unmet' if hard or reloc is False else 'unknown'
            put(_ko('location', f'based in {loc_where}', st, clause, True, 'profile.yaml locations / answers.yaml'))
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
                    'answers.yaml (a key containing "clearance")'))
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
                    'answers.yaml identity.driving_license'))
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
            put(_ko('license', name, st, clause, strict, 'facts.yaml certifications'))
        # -- degree level
        lvls = [lvl for lvl, rx in _DEG if rx.search(clause)] or ([2] if _DEG_GENERIC.search(clause) else [])
        if lvls and re.search(r'degree|bachelor|master|mba|ph\.?\s?d|doctorate|diploma|b\.?sc|m\.?sc|graduate', clause, re.I) \
                and not re.search(r'\bdegree\s+of\b|\b360\s+degree|\bdegrees?\s+(?:celsius|fahrenheit)', clause, re.I):
            need = min(lvls)
            equiv = bool(_EQUIV.search(sent))
            st = 'unknown' if deg is None else 'met' if deg >= need else 'unmet'
            put(_ko('degree', LEVEL_NAME[need] + (' or equivalent' if equiv else ''), st, clause, strict,
                    'facts.yaml education', blocking=strict and not equiv))
        # -- certifications
        names = [x.group(1) for x in _CERT_RX.finditer(clause)]
        if not names and _CERT_WORD.search(clause) and (g := _CERT_GENERIC.search(clause)):
            gname = g.group(1).strip()
            if not re.match(r'^(?:Relevant|Professional|Any|Industry|Recognized|Recognised|A|An|The)$', gname):
                names = [gname]
        if names and (_CERT_WORD.search(clause) or (strict and all(n in STRONG_CERTS for n in names))):
            alts = bool(re.search(r'\bor\b|/', clause))
            def has(n):
                nl = n.lower()
                if any(nl in a or a in nl for a in avoid if a):
                    return False
                return bool(re.search(r'(?<![\w-])' + re.escape(nl) + r'(?![\w-])', certs_txt.lower()))
            got = [has(n) for n in names]
            ok = any(got) if alts else all(got)
            st = 'met' if ok else ('unmet' if F.get('certifications') is not None or F else 'unknown')
            put(_ko('certification', (' or ' if alts else ' and ').join(names), st, clause, strict,
                    'facts.yaml certifications (avoid_claims never count)'))
        # -- languages
        if _LANG_CTX.search(sent):
            for lm in _LANG_RX.finditer(clause):
                lang = lm.group(1).lower()
                lang = 'persian' if lang == 'farsi' else lang
                lang = 'chinese' if lang == 'mandarin' else lang
                mine = langs.get(lang) or (langs.get('farsi') if lang == 'persian' else None) or \
                    (langs.get('mandarin') if lang == 'chinese' else None)
                if mine is None:
                    st = 'unmet' if langs else 'unknown'
                elif _LANG_HIGH.search(sent) and _LANG_LOW.search(mine):
                    st = 'unmet'
                else:
                    st = 'met'
                put(_ko('language', lang.title() + (' (fluent)' if _LANG_HIGH.search(sent) else ''), st, clause, strict,
                        'facts.yaml languages / answers.yaml languages'))
        # -- minimum years
        if _EXP_CTX.search(clause) and not _NOT_CANDIDATE.search(clause):
            nums = [int(x.group(1)) for x in _YEARS.finditer(clause) if 0 < int(x.group(1)) <= 40]
            if nums:
                need = max(nums)
                st = 'unknown' if years is None else 'met' if years >= need else 'unmet'
                # one year short is common and often fine; block only on a clear gap
                gap = (need - years) if years is not None else 0
                put(_ko('years', f'{need}+ years experience', st, clause, strict, f'candidate total: {years} years',
                        blocking=strict and gap >= 2))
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
              'snr': 'senior', 'pm': 'product manager', 'swe': 'software engineer', 'ux': 'ux', 'ui': 'ui',
              'specialist': 'specialist', 'analyst': 'analyst', 'and': '', 'of': '', 'the': '', 'for': '', 'a': '',
              'm': '', 'f': '', 'd': '', 'w': '', 'x': '', 'h': '', 'remote': '', 'hybrid': '', 'onsite': '', 'urgent': '',
              'hiring': '', 'job': '', 'role': '', 'position': '', 'vacancy': ''}


def title_tokens(title):
    t = re.sub(r'\s+', ' ', db._SENIOR.sub(' ', db.norm(title))).strip()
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


def _city(loc):
    t = re.sub(r'(?i)\b(remote|hybrid|onsite|on-site)\b:?', ' ', loc or '')
    n = db.norm(t)
    return n.split(' ')[0] if n else ''


def same_job(a, b):
    """Is b the same posting as a on another board? Same normalized company, same city (or one blank), similar title."""
    if db.norm_company(a['company']) != db.norm_company(b['company']):
        return 0.0
    ca, cb = _city(a.get('location')), _city(b.get('location'))
    if ca and cb and ca != cb:
        return 0.0
    return title_similarity(a['title'], b['title'])


def canonical_of(c, jid, depth=0):
    r = c.execute('SELECT id,status,status_reason,dupe_of FROM jobs WHERE id=?', (jid,)).fetchone()
    if not r or depth > 8:
        return jid
    nxt = r['dupe_of']
    if not nxt and r['status'] == 'duplicate' and (r['status_reason'] or '').startswith('same as '):
        nxt = r['status_reason'][8:].split(' ')[0]
    if nxt and nxt != jid and c.execute('SELECT 1 FROM jobs WHERE id=?', (nxt,)).fetchone():
        return canonical_of(c, nxt, depth + 1)
    return jid


def _group(c, canon_id):
    canon = db.get(c, canon_id)
    rows = c.execute('SELECT * FROM jobs WHERE id=? OR dupe_of=? OR (dedup_key=? AND dedup_key IS NOT NULL) '
                     'OR (status=\'duplicate\' AND status_reason LIKE ?)',
                     (canon_id, canon_id, canon['dedup_key'], f'same as {canon_id}%')).fetchall()
    return [dict(r) for r in rows]


def _fuzzy_match(c, row):
    """Earliest non-duplicate job within FUZZY_DAYS that is the same posting (similarity >= FUZZY_MIN)."""
    since = (_now() - dt.timedelta(days=FUZZY_DAYS)).isoformat(timespec='seconds')
    comp = db.norm_company(row['company'])
    best = None
    for r in c.execute("SELECT id,title,company,location,found_at,posted_at FROM jobs WHERE id<>? AND found_at>=? "
                       "AND status<>'duplicate' AND dupe_of IS NULL ORDER BY found_at, id", (row['id'], since)):
        if db.norm_company(r['company']) != comp:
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


def _filter_reason(res):
    if res['risk'] == 'high':
        bad = [f['text'] for f in res['risk_flags'] if f['severity'] == 'high'] or \
              [f['text'] for f in res['risk_flags'] if f['severity'] == 'medium']
        return SCAM_PREFIX + '; '.join(bad)[:220]
    if res['eligibility'] == 'fail':
        bad = [k['requirement'] for k in res['knockouts'] if k['status'] == 'unmet' and k['blocking']]
        return ELIG_PREFIX + '; '.join(bad)[:220]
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
    if j['status'] == 'new' and (why := _filter_reason(res)):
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


def recheck(c, all_=False, prof=None):
    """Re-run the checks on jobs not applied yet. Filters out jobs that are now high risk / not eligible; with --all also
    looks at filtered/duplicate/closed jobs and returns ones filtered by these checks (and now fine) to 'new'."""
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
        why = _filter_reason(q)
        if why and j['status'] in ACTIVE:
            db.set_fields(c, jid, status='filtered_out', status_reason=why)
            res['filtered_out'].append({'id': jid, 'reason': why})
        elif not why and j['status'] == 'filtered_out' and (j['status_reason'] or '').startswith((SCAM_PREFIX, ELIG_PREFIX)):
            if not rules.hard_filter(j, p, None):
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
    'recheck': (_cmd_recheck, 'recheck [--all]                re-run job-quality checks on jobs not applied yet'),
    'careers': (_cmd_careers, "careers <id> <url> [--not-listed]   record the employer's own posting (or that it is missing)"),
}
ROUTES = [
    ('GET', r'^/api/job/(?P<id>[^/]+)/quality$', _route_quality),
]
