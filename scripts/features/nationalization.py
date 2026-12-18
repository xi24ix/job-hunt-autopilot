"""Nationalization-aware filter: GCC job-localization rules (Kuwaitization, Saudization, Emiratisation, Omanisation,
Qatarization, Bahrainization), from data/nationalization.yaml in the plugin (every rule dated and sourced).

On every `jh.py add` (hook `after_add`), for each new job:
  * a posting that says "<country> nationals only" (also "Kuwaiti nationals", "for Saudi nationals",
    "Nationality: Kuwaiti", "open to Emirati citizens only", "GCC nationals only", "local nationals only" ...):
      - your nationality is that country (or one of them) -> nat_status eligible
      - your nationality is known and different          -> filtered_out "nationals only (Kuwait): ..." (reason())
      - your nationality is unknown                       -> nat_status unknown, NOT filtered (the dashboard asks)
    Other countries ("Singaporeans only", "must be a US citizen") work the same way; names come from scripts/places.yaml.
    job_quality's eligibility check and the hard_reject_phrases filter call detect()/reason() here, so every filter
    agrees and gives one reason.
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
import datetime as dt, functools, json, re, sys
from pathlib import Path

import yaml

import db, paths, places, rules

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


# Country keys: the six Gulf states use the keys of data/nationalization.yaml ('uae', 'saudi_arabia', ...); every other
# country uses its places.py key ('singapore', 'united states'). place_key / data_key convert.
_TO_PLACE = {'uae': 'united arab emirates', 'saudi_arabia': 'saudi arabia'}
_TO_DATA = {v: k for k, v in _TO_PLACE.items()}


def place_key(k):
    return _TO_PLACE.get(k, k)


def data_key(k):
    return _TO_DATA.get(k, k)


# words that are also a language or a place: "German only" or "UAE only" says nothing about nationality
_NOT_ALONE = {'german', 'french', 'spanish', 'italian', 'portuguese', 'polish', 'danish', 'swedish', 'finnish', 'turkish', 'chinese',
              'japanese', 'korean', 'thai', 'dutch', 'czech', 'russian', 'greek', 'vietnamese', 'british', 'us', 'uk', 'uae', 'u.s', 'u.k',
              'singapore', 'new zealand', 'usa', 'gcc', 'gulf', 'eu', 'eea', 'arab', 'u.s.', 'u.k.'}
_PR = r'prs?|permanent\s+residents?|sprs?'


@functools.lru_cache(maxsize=1)
def _patterns():
    """(regexes for 'only these nationals', regex for 'Nationality: ...', regex for a title, regex for a line of its own)."""
    dem = {d for c in places.all_countries() for d in places.demonyms(c)} | {'gcc', 'gulf', 'arab', 'eu', 'eea', 'u.s.', 'u.k.'}
    alt = lambda ws: '|'.join(re.escape(w).replace(r'\ ', r'\s+') for w in sorted(ws, key=len, reverse=True))  # noqa: E731
    one, people = alt(dem), alt(dem - _NOT_ALONE)
    D = rf'(?:{one})(?:\s*(?:/|or|and|&|,)\s*(?:{one}|{_PR})\b)*'
    P = rf'(?:{people})(?:\s*(?:/|or|and|&|,)\s*(?:{people}|{_PR})\b)*'
    who = (r'(?:nationals?|citizens?|candidates?|applicants?|passport\s+holders?|nationality(?:\s+holders?)?)'
           rf'(?:\s*(?:/|or|and|&)\s*(?:{_PR}))?')
    job = r'(?:role|position|job|vacancy|opportunity|opening|post|posting)'
    firm = r'(?!\s+(?:banks?|companies|clients|language|market))'
    gulf = r'(?:kuwaiti|saudi|emirati|omani|qatari|bahraini)'
    rx = [rf'\b(?P<a>{D})\s+{who}\s+only\b{firm}',
          rf'\b(?P<b>{P})\s+only\b{firm}',
          rf'\bonly\s+(?:for\s+|open\s+to\s+|accept(?:ing)?\s+|consider(?:ing)?\s+|hir(?:e|ing)\s+)?(?P<c>{D})\s+{who}\b',
          rf'\bonly\s+(?:for\s+|open\s+to\s+)(?P<d>{P})\b(?!\s+[a-z])',
          rf'\b(?:open|available|restricted|limited|reserved|exclusive(?:ly)?)\s+(?:only\s+|exclusively\s+)?(?:to|for)\s+(?P<e>{D})\s+{who}\b',
          rf'\b{job}\s+(?:is\s+)?(?:only\s+|exclusively\s+)?for\s+(?:an?\s+)?(?P<f>{D})\s+(?:nationals?|citizens?)\b',
          r'\bnationals?\s+of\s+(?:the\s+)?(?P<g>[a-z][a-z ]{2,30}?)\s+only\b',
          rf'\b(?:must|should|need\s+to|have\s+to)\s+(?:be|hold)\s+(?:an?\s+)?(?P<h>{D})\s+(?:national(?:ity|s)?|citizen(?:ship|s)?|passport)\b',
          rf'\bmust\s+be\s+(?:an?\s+)?(?P<i>{P})\b(?=\s*(?:[.;,)\n]|$|with\b|and\b))',
          rf'\b(?P<j>{D})\s+(?:nationality|citizenship|nationals?|citizens?)\s+(?:is\s+|are\s+)?(?:required|mandatory|a\s+must|compulsory)\b',
          rf'\bthis\s+is\s+an?\s+(?P<k>{gulf})[sz]ation\s+(?:role|position|job|vacancy|post|hire)\b',
          rf'\b(?P<l>{gulf})[sz]ation\s+(?:role|position|vacancy|job)\s+only\b']
    field = re.compile(r'\b(?:nationality|citizenship)\s*(?:required\s*)?[:\-]\s*(?P<v>[^\n.;|]{2,80})', re.I)
    title = re.compile(rf'(?:\(\s*(?P<a>{D})\s+(?:nationals?|citizens?)(?:\s+only)?\s*\)|'
                       r'\(\s*(?P<b>kuwaitis?|emiratis?|omanis?|qataris?|bahrainis?)\s*\)|'
                       rf'[\-–|,]\s*(?P<c>{D})\s+(?:nationals?|citizens?)\s*(?:only)?\s*$)', re.I)
    line = re.compile(rf'(?:^|\n)\s*(?P<a>{D})\s+(?:nationals?|citizens?)\s*(?:only)?\s*[.]?\s*(?=\n|$)', re.I)   # Bayt's field
    return [re.compile(r, re.I) for r in rx], field, title, line


def _who(m):
    """Countries named by a match."""
    return places.countries(next(v for v in m.groupdict().values() if v))


_SOFT = re.compile(r'\b(?:prefer\w*|encourag\w*|welcom\w*|priorit\w*|desirable|a\s+plus|advantage\w*|favou?r\w*)\b', re.I)
_PREFERRED = re.compile(r'\b(?:prefer(?:ence|red|ably)?|priority)\b[^.\n]{0,30}?\b([a-z]+(?:\s+[a-z]+)?)\s+(?:nationals?|citizens?)\b|'
                        r'\b([a-z]+(?:\s+[a-z]+)?)\s+(?:nationals?|citizens?|candidates?)\s+(?:are\s+|is\s+|will\s+be\s+)?'
                        r'(?:strongly\s+|highly\s+)?(?:preferred|encouraged|desirable|a\s+plus|given\s+priority|prioriti[sz]ed)\b', re.I)
_LOCAL_ONLY = re.compile(r'\blocal\s+(?:nationals?|citizens?)\s+only\b|\bonly\s+(?:for\s+|open\s+to\s+)?local\s+(?:nationals?|citizens?)\b|'
                         r'\blocals\s+only\b|\bcitizens\s+only\b|\bcitizenship\s+(?:is\s+)?(?:required|mandatory)\b', re.I)
_NEG = re.compile(r"\b(?:not|never|nor|regardless\s+of|isn['’]?t|aren['’]?t)\b[^.,;\n]{0,30}$", re.I)
# the same sentence also takes people who are not nationals
_ALSO = re.compile(r'\b(?:green\s+card|permanent(?:ly)?\s+residen\w+|residents?|expat\w*|(?:all|any|other)\s+nationalit\w+|non[- ]\w+\s+nationals?|'
                   r'visa\s+holders?|international|otherwise\s+authori[sz]ed|transferable|work\s+permit|valid\s+visa|anyone|right\s+to\s+work)\b', re.I)
_ANY = re.compile(r'\b(?:any|all|open|other|non|expat\w*|unspecified|not\s+specified|no\s+preference|prefer\w*|international|various|'
                  r'multiple)\b', re.I)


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
    """{'only': [country keys], 'residents_too': bool, 'evidence': str|None, 'preferred': [country keys]} from a posting.
    only = the posting takes nationals of these countries only; residents_too = permanent residents are accepted too."""
    title = str(job.get('title') or '')
    text = '\n'.join(str(job.get(k) or '') for k in ('title', 'description', 'salary_text'))
    rx_only, rx_field, rx_title, rx_line = _patterns()
    only, ev, also = set(), None, False

    def add(cs, t, m):
        nonlocal ev, also
        if cs:
            only.update(cs)
            ev = ev or _snip(t, m)
            also = also or bool(re.search(rf'\b(?:{_PR})\b', m.group(0), re.I))

    negated = lambda m: bool(_NEG.search(text[max(m.start() - 45, 0):m.start()]))  # noqa: E731
    for rx in rx_only:
        for m in rx.finditer(text):
            if negated(m):
                continue
            a, b = rules._sentence(text, m.start(), m.end())
            rest = text[a:m.start()] + ' ' + text[m.end():b]
            stated = bool(re.search(r'\bonly\b|\bexclusive|\brestricted\b|\breserved\b|[sz]ation\b', m.group(0), re.I))
            if _SOFT.search(rest) and not stated:
                continue
            if _ALSO.search(rest) and re.search(r'\bor\b|\band\b|/|,', rest, re.I):
                continue               # "US citizen, green card holder or otherwise authorized to work"
            add(_who(m), text, m)
    for m in rx_field.finditer(text):
        v = m.group('v')
        if not _ANY.search(v) and not negated(m):
            add(places.countries(re.split(r'\b(?:gender|location|age|salary|experience|visa)\b', v, flags=re.I)[0]), text, m)
    for rx, t in ((rx_title, title), (rx_line, str(job.get('description') or ''))):
        if (m := rx.search(t)):
            add(_who(m), t, m)
    if not only and (m := _LOCAL_ONLY.search(text)) and not negated(m) and (jc := rules.job_country(job)):
        add({jc}, text, m)
    preferred = set()
    for m in _PREFERRED.finditer(text):
        preferred |= places.countries(m.group(1) or m.group(2)) - only
    return {'only': sorted(data_key(k) for k in only), 'residents_too': also, 'evidence': ev,
            'preferred': sorted(data_key(k) for k in preferred)}


def _answers():
    try:
        return yaml.safe_load(paths.f('answers.yaml').read_text()) or {}
    except (OSError, yaml.YAMLError):
        return {}


def candidate_nationality(prof=None):
    """(set of country keys the candidate is a national of, raw text); (None, None) when unknown.
    The one place every nationality check reads: profile.yaml candidate.nationality, else answers.yaml identity.nationality."""
    v = ((prof or {}).get('candidate') or {}).get('nationality') if prof else None
    if not v or str(v).strip().upper() in ('ASK', ''):
        v = (_answers().get('identity') or {}).get('nationality')
    if v is None or str(v).strip().upper() in ('ASK', '', 'NONE', 'NULL'):
        return None, None
    return {data_key(k) for k in places.countries(str(v))}, str(v)


def reason(countries, raw, residents_too=False):
    """The one reason text for "nationals only" posts, used by every filter. raw = the saved nationality (None: not set)."""
    ks = sorted(place_key(k) for k in countries)
    few = len(ks) <= 6
    names = ', '.join(places.title(k) for k in ks) if few else f'{len(ks)} countries'
    people = ' or '.join(places.the(k) for k in ks) if few else 'certain countries'
    tail = f'your saved nationality is {raw}' if raw else 'if that is you, save your nationality and run the check again'
    return (f"{PREFIX} ({names}): the post takes only {'citizens or permanent residents' if residents_too else 'nationals'} of "
            f"{people}; {tail}")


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
        start = _date(r.get('effective_from'))
        pending = bool(start and start > today)
        now_pct = r.get('percent_before') if pending else r.get('percent')
        pct = f"{now_pct}% " if now_pct else ''
        later = f" (rising to {r['percent']}% on {start})" if pending else ''
        out.append({'code': 'quota', 'severity': 'soft', 'country': ck, 'rule': r['id'], 'family': r.get('family'),
                    'percent': now_pct, 'level': r['level'], 'matched': hit,
                    'text': f"{cty.get('scheme', 'Localization')}: {r.get('family')} roles in {cty.get('name', ck)} have a "
                            f"{pct}nationals quota{later}; employers may prefer nationals",
                    'note': r.get('note'), 'as_of': r.get('as_of'), 'source': r.get('source'),
                    'stale': bool(d and (today - d).days > STALE_DAYS)})
    return out


def _name(ck, data):
    return ((data.get('countries') or {}).get(ck) or {}).get('name') or places.title(place_key(ck))


def _may_be_resident(countries, prof):
    """Might the user be a permanent resident there? Yes when that is the country they live in."""
    home = rules.home_country(prof or {})
    return bool(home and data_key(home) in countries)


def evaluate(job, prof=None, data=None):
    """-> {'nat_status', 'flags', 'filter': reason|None, 'only': [country keys]}. Pure: changes nothing."""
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
        base = {'code': 'nationals_only', 'countries': d['only'], 'evidence': d['evidence']}
        if nats is None:
            status = 'unknown'
            flags.insert(0, {**base, 'severity': 'ask',
                             'text': f'posting is for {names} nationals only; your nationality is not set '
                                     '(profile.yaml candidate.nationality or answers.yaml identity.nationality)'})
        elif nats & set(d['only']):
            status = 'eligible'
            flags.insert(0, {**base, 'severity': 'info',
                             'text': f'posting is for {names} nationals only; you are eligible ({raw})'})
        elif d['residents_too'] and _may_be_resident(d['only'], prof):
            status = 'unknown'
            flags.insert(0, {**base, 'severity': 'ask',
                             'text': f'posting is for citizens or permanent residents ({names}): check that your residence '
                                     'status counts'})
        else:
            status = 'restricted'
            why = reason(d['only'], raw, d['residents_too'])
            flags.insert(0, {**base, 'severity': 'filter', 'text': f'posting is for {names} nationals only'})
    return {'nat_status': status, 'flags': flags, 'filter': why, 'only': d['only']}


def apply(c, job_id, prof=None, recheck=False):
    j = db.get(c, job_id)
    res = evaluate(j, prof)
    c.execute('UPDATE jobs SET nat_status=?, nat_flags=? WHERE id=?',
              (res['nat_status'], json.dumps(res['flags'], ensure_ascii=False), job_id))
    out = {'nat_status': res['nat_status']}
    if res['filter'] and j.get('source') != 'manual' and (j['status'] == 'new' or (recheck and j['status'] not in DONE + ('filtered_out', 'duplicate'))):
        db.set_fields(c, job_id, status='filtered_out', status_reason=res['filter'])
        out['nat_filtered'] = res['filter']
    elif recheck and not res['filter'] and j['status'] == 'filtered_out' and (j['status_reason'] or '').startswith(PREFIX) \
            and not _other_reason(c, j, prof):
        db.set_fields(c, job_id, status='new', status_reason='nationality now allows it')   # e.g. nationality set later
        out['nat_restored'] = True
    return out


def _other_reason(c, j, prof):
    """Why this job would be filtered for something else (never bring a job back only to lose it again)."""
    from features import job_quality
    p = prof or rules.profile()
    return rules.hard_filter(j, p, None) or job_quality.filter_reason(job_quality.assess(c, j['id'], p))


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
