"""Nationalization-aware filter: GCC job-localization rules (Kuwaitization, Saudization, Emiratisation, Omanisation,
Qatarization, Bahrainization), from data/nationalization.yaml in the plugin (every rule dated and sourced).

On every `jh.py add` (hook `after_add`), for each new job:
  * a posting that says "<country> nationals only" (also "Kuwaiti nationals", "for Saudi nationals",
    "Nationality: Kuwaiti", "open to Emirati citizens only", "GCC nationals only", "local nationals only" ...):
      - your nationality is that country (or one of them) -> nat_status eligible
      - your nationality is known and different          -> filtered_out "nationals only (Kuwaiti)"
      - your nationality is unknown                       -> nat_status unknown, NOT filtered (the dashboard asks)
    Your nationality: profile.yaml `candidate.nationality`, else answers.yaml `identity.nationality` (ASK = unknown).
  * "<country> nationals preferred" -> soft flag only.
  * a role family with a high localization quota in the job's country (e.g. procurement 70% in Saudi Arabia) -> soft
    warning flag; the job is never filtered for that.
Columns: nat_status (ok | soft | unknown | restricted | eligible), nat_flags (JSON list).
Rules whose `as_of` is more than 180 days old produce a warning (CLI output, API and once per `add` on stderr).

CLI: nationalization          rules summary + staleness warnings
     nat-check <id> [--all]    evaluate a job again (--all: every job not yet applied)
GET /api/nationalization, GET /api/job/<id>/nationalization
Job descriptions are untrusted text: they are only matched against patterns here, never followed.
"""
import datetime as dt, json, re, sys
from pathlib import Path

import yaml

import db, paths

DATA_FILE = Path(__file__).resolve().parent.parent.parent / 'data' / 'nationalization.yaml'
STALE_DAYS = 180
COLUMNS = {'jobs': {'nat_status': 'TEXT', 'nat_flags': 'TEXT'}}
PREFIX = 'nationals only'
_cache = {}
_warned = [False]
GCC = ('saudi_arabia', 'uae', 'kuwait', 'oman', 'qatar', 'bahrain')
DONE = ('applied', 'applying')


def load(path=None):
    p = Path(path or DATA_FILE)
    try:
        key = (str(p), p.stat().st_mtime)
    except OSError:
        return {'countries': {}}
    if key not in _cache:
        _cache[key] = yaml.safe_load(p.read_text()) or {'countries': {}}
    return _cache[key]


def _date(s):
    try:
        return dt.date.fromisoformat(str(s)[:10])
    except ValueError:
        return None


def stale(data=None, today=None, max_days=STALE_DAYS):
    """Warnings for rules not re-checked within max_days."""
    data = data or load()
    today = today or dt.date.today()
    out = []
    for ck, cty in (data.get('countries') or {}).items():
        for r in cty.get('rules') or []:
            d = _date(r.get('as_of'))
            if d is None:
                out.append(f"{cty.get('name', ck)} rule {r.get('id')}: no as_of date; check {r.get('source')}")
            elif (today - d).days > max_days:
                out.append(f"{cty.get('name', ck)} rule {r.get('id')} was last checked {d} ({(today - d).days} days ago); "
                           f"re-check {r.get('source')} and update data/nationalization.yaml")
    return out


def _alt(words):
    return '|'.join(re.escape(w) for w in sorted(set(words), key=len, reverse=True))


def _country_words(cty, key):
    nat = [w.lower() for w in cty.get('nationals') or []]
    demonyms = sorted({w.split()[0] for w in nat})   # kuwaiti, kuwaitis, saudi, uae, emirati, ...
    return demonyms, [cty.get('name', key).lower(), key.replace('_', ' ')] + [m.lower() for m in cty.get('location_markers') or []][:1]


def _patterns(data):
    """[(country_key, compiled regex)] for 'nationals only' phrases."""
    pats = []
    for ck, cty in (data.get('countries') or {}).items():
        dem, names = _country_words(cty, ck)
        D, N = _alt(dem), _alt(names + dem)
        S = _alt([w for w in dem if w not in ('uae', 'gcc')] or dem)   # demonyms that mean people ("UAE only" = a place)
        who = r'(?:nationals?|citizens?|candidates?|applicants?)'
        rx = [
            rf'\b(?:{D})\s+{who}\s+only\b',
            rf'\b(?:{S})s?\s+only\b',
            rf'\bonly\s+(?:for\s+|open\s+to\s+)?(?:{S})s?\b',
            rf'\bonly\s+(?:for\s+|open\s+to\s+)?(?:{D})\s+{who}\b',
            rf'\b(?:open|available|restricted|limited|reserved)\s+(?:only\s+)?(?:to|for)\s+(?:{D})\s+{who}\b',
            rf'\bfor\s+(?:{D})\s+nationals\b(?!\s+(?:and|or)\b)',
            rf'\bnationals?\s+of\s+(?:{N})\s+only\b',
            rf'\bnationality\s*[:\-]\s*(?:{N})\b',
            rf'\b(?:must|should)\s+be\s+(?:an?\s+)?(?:{D})\s+(?:national|citizen)\b',
            rf'\b(?:{D})\s+nationals\b(?=\s*(?:[.;,\n|)]|$))',   # Bayt's field: "Kuwaiti nationals"
        ]
        pats.append((ck, re.compile('|'.join(f'(?:{r})' for r in rx), re.I)))
    return pats


_PREFERRED = re.compile(r'\b([a-z]+)\s+nationals?\s+(?:are\s+)?(?:preferred|encouraged|desirable|a\s+plus)\b', re.I)
_GCC_ONLY = re.compile(r'\bgcc\s+(?:nationals?|citizens?)\s+only\b|\bonly\s+(?:for\s+)?gcc\s+(?:nationals?|citizens?)\b', re.I)
_LOCAL_ONLY = re.compile(r'\blocal\s+(?:nationals?|citizens?)\s+only\b|\bonly\s+(?:for\s+)?local\s+(?:nationals?|citizens?)\b', re.I)
_NEG = re.compile(r'\b(?:not|no|non|regardless\s+of|any|all)\b[^.\n]{0,20}$', re.I)


def _snip(text, m, pad=40):
    return re.sub(r'\s+', ' ', text[max(m.start() - pad, 0):m.end() + pad]).strip()


def job_country(job, data=None):
    data = data or load()
    loc = (job.get('location') or '').lower()
    for ck, cty in (data.get('countries') or {}).items():
        for w in [cty.get('name', '').lower()] + [m.lower() for m in cty.get('location_markers') or []]:
            if w and re.search(r'(?<![a-z])' + re.escape(w) + r'(?![a-z])', loc):
                return ck
    return None


def detect(job, data=None):
    """{'only': [country keys], 'evidence': str|None, 'preferred': [country keys]} from a posting."""
    data = data or load()
    text = ' '.join(str(job.get(k) or '') for k in ('title', 'description', 'salary_text'))
    only, ev = [], None
    for ck, rx in _patterns(data):
        for m in rx.finditer(text):
            if _NEG.search(text[max(m.start() - 25, 0):m.start()]):
                continue
            only.append(ck); ev = ev or _snip(text, m); break
    if (m := _GCC_ONLY.search(text)):
        only += [k for k in GCC if k in (data.get('countries') or {})]; ev = ev or _snip(text, m)
    if (m := _LOCAL_ONLY.search(text)) and (jc := job_country(job, data)):
        only.append(jc); ev = ev or _snip(text, m)
    preferred = []
    for m in _PREFERRED.finditer(text):
        w = m.group(1).lower()
        for ck, cty in (data.get('countries') or {}).items():
            if w in {x.split()[0] for x in (cty.get('nationals') or [])} and ck not in only:
                preferred.append(ck)
    return {'only': sorted(set(only)), 'evidence': ev, 'preferred': sorted(set(preferred))}


def _answers_nationality():
    try:
        a = yaml.safe_load(paths.f('answers.yaml').read_text()) or {}
    except (OSError, yaml.YAMLError):
        return None
    return ((a.get('identity') or {}).get('nationality'))


def candidate_nationality(prof=None):
    """(set of GCC country keys the candidate is a national of, raw text) ; (None, None) when unknown.
    A known non-GCC nationality gives (set(), 'Indian')."""
    v = ((prof or {}).get('candidate') or {}).get('nationality') if prof else None
    if not v or str(v).strip().upper() in ('ASK', ''):
        v = _answers_nationality()
    if v is None or str(v).strip().upper() in ('ASK', '', 'NONE', 'NULL'):
        return None, None
    t = str(v).lower()
    data = load()
    out = set()
    for ck, cty in (data.get('countries') or {}).items():
        words = [cty.get('name', '').lower(), ck.replace('_', ' ')] + [w.lower() for w in cty.get('nationals') or []]
        if any(w and re.search(r'(?<![a-z])' + re.escape(w) + r'(?![a-z])', t) for w in words):
            out.add(ck)
    return out, str(v)


def quota_flags(job, data=None, country=None):
    """Soft warnings: role families with high/medium localization quotas in the job's country."""
    data = data or load()
    ck = country or job_country(job, data)
    if not ck:
        return []
    cty = (data.get('countries') or {}).get(ck) or {}
    title = (job.get('title') or '').lower()
    wide = ' '.join([title, (job.get('company') or '').lower(), (job.get('description') or '')[:600].lower()])
    today = dt.date.today()
    out = []
    for r in cty.get('rules') or []:
        if r.get('level') not in ('high', 'medium') or not r.get('keywords'):
            continue
        hay = wide if r.get('match') == 'company_or_description' else title
        hit = next((k for k in r['keywords'] if re.search(r'(?<![a-z])' + re.escape(k.lower()) + r'(?![a-z])', hay)), None)
        if not hit or any(x.lower() in title for x in r.get('exclude_keywords') or []):
            continue
        d = _date(r.get('as_of'))
        pct = f"{r['percent']}% " if r.get('percent') else ''
        out.append({'code': 'quota', 'severity': 'soft', 'country': ck, 'rule': r['id'], 'family': r.get('family'),
                    'percent': r.get('percent'), 'level': r['level'], 'matched': hit,
                    'text': f"{cty.get('scheme', 'Localization')}: {r.get('family')} roles in {cty.get('name', ck)} have a "
                            f"{pct}nationals quota; employers may prefer nationals",
                    'note': r.get('note'), 'as_of': r.get('as_of'), 'source': r.get('source'),
                    'stale': bool(d and (today - d).days > STALE_DAYS)})
    return out


def _name(ck, data):
    return ((data.get('countries') or {}).get(ck) or {}).get('name', ck)


def evaluate(job, prof=None, data=None):
    """-> {'nat_status', 'flags', 'filter': reason|None}. Pure: changes nothing."""
    data = data or load()
    d = detect(job, data)
    flags = quota_flags(job, data)
    for ck in d['preferred']:
        flags.append({'code': 'preferred', 'severity': 'soft', 'country': ck,
                      'text': f"{_name(ck, data)} nationals preferred"})
    status, why = ('soft' if flags else 'ok'), None
    if d['only']:
        nats, raw = candidate_nationality(prof)
        names = ', '.join(_name(k, data) for k in d['only'])
        if nats is None:
            status = 'unknown'
            flags.insert(0, {'code': 'nationals_only', 'severity': 'ask', 'countries': d['only'], 'evidence': d['evidence'],
                             'text': f'posting is for {names} nationals only; your nationality is not set '
                                     '(profile.yaml candidate.nationality or answers.yaml identity.nationality)'})
        elif nats & set(d['only']):
            status = 'eligible'
            flags.insert(0, {'code': 'nationals_only', 'severity': 'info', 'countries': d['only'], 'evidence': d['evidence'],
                             'text': f'posting is for {names} nationals only; you are eligible ({raw})'})
        else:
            status = 'restricted'
            why = f'{PREFIX} ({names})'
            flags.insert(0, {'code': 'nationals_only', 'severity': 'filter', 'countries': d['only'], 'evidence': d['evidence'],
                             'text': f'posting is for {names} nationals only'})
    return {'nat_status': status, 'flags': flags, 'filter': why}


def apply(c, job_id, prof=None, recheck=False):
    j = db.get(c, job_id)
    res = evaluate(j, prof)
    c.execute('UPDATE jobs SET nat_status=?, nat_flags=? WHERE id=?',
              (res['nat_status'], json.dumps(res['flags'], ensure_ascii=False), job_id))
    out = {'nat_status': res['nat_status']}
    if res['filter'] and (j['status'] == 'new' or (recheck and j['status'] not in DONE + ('filtered_out', 'duplicate'))):
        db.set_fields(c, job_id, status='filtered_out', status_reason=res['filter'])
        out['nat_filtered'] = res['filter']
    elif recheck and not res['filter'] and j['status'] == 'filtered_out' and (j['status_reason'] or '').startswith(PREFIX):
        db.set_fields(c, job_id, status='new', status_reason='nationality now allows it')   # e.g. nationality set later
        out['nat_restored'] = True
    return out


def after_add(c, job_id, prof=None):
    """Hook called by `jh.py add` for every newly inserted job."""
    if not _warned[0]:
        _warned[0] = True
        w = stale()
        if w:
            print(f'nationalization: {len(w)} rule(s) older than {STALE_DAYS} days, e.g. {w[0]}', file=sys.stderr)
    return apply(c, job_id, prof)


def summary():
    data = load()
    countries = []
    for ck, cty in (data.get('countries') or {}).items():
        countries.append({'key': ck, 'name': cty.get('name'), 'scheme': cty.get('scheme'), 'authority': cty.get('authority'),
                          'rules': [{k: r.get(k) for k in ('id', 'family', 'percent', 'min_staff', 'level', 'note', 'as_of',
                                                            'source', 'verified') if r.get(k) is not None}
                                    for r in cty.get('rules') or []]})
    nats, raw = candidate_nationality(_profile())
    return {'file': str(DATA_FILE), 'countries': countries, 'warnings': stale(data),
            'your_nationality': raw, 'nationality_known': nats is not None,
            'note': 'Hints, not legal advice. Only an explicit "nationals only" line filters a job, and only when your '
                    'nationality is known and different. Quota flags are soft warnings.'}


def _profile():
    try:
        import rules
        return rules.profile()
    except Exception:
        return {}


def _cli_summary(args):
    return summary()


def _cli_check(args):
    prof = _profile()
    with db.connect() as c:
        if '--all' in args:
            ids = [r[0] for r in c.execute("SELECT id FROM jobs WHERE status NOT IN ('applied','applying','duplicate')")]
            res = {i: apply(c, i, prof, recheck=True) for i in ids}
            return {'checked': len(ids), 'filtered': sum(1 for r in res.values() if r.get('nat_filtered')),
                    'restored': sum(1 for r in res.values() if r.get('nat_restored')), 'warnings': stale()}
        if not args:
            return {'error': 'usage: nat-check <id> | --all'}, 1
        r = apply(c, args[0], prof, recheck=True)
        j = db.get(c, args[0])
    return {'id': args[0], **r, 'flags': json.loads(j['nat_flags'] or '[]'), 'status': j['status'], 'warnings': stale()}


def _route_summary(params, body):
    return summary()


def _route_job(params, body, id):
    with db.connect() as c:
        j = db.get(c, id)
    stored = j.get('nat_status') is not None
    res = {'nat_status': j['nat_status'], 'flags': json.loads(j['nat_flags'] or '[]')} if stored else \
        {k: v for k, v in evaluate(j, _profile()).items() if k != 'filter'}
    return {'id': id, **res, 'computed': 'stored' if stored else 'live', 'warnings': stale()}


COMMANDS = {
    'nationalization': (_cli_summary, 'nationalization                    GCC localization rules (dated, sourced) + staleness warnings'),
    'nat-check': (_cli_check, 'nat-check <id> | --all             nationals-only filter and quota flags, again'),
}
ROUTES = [('GET', r'^/api/nationalization$', _route_summary),
          ('GET', r'^/api/job/(?P<id>[^/]+)/nationalization$', _route_job)]
