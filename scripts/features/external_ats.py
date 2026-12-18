"""Assisted external ATS (Workday, iCIMS, Taleo, SuccessFactors, Greenhouse, Lever, Ashby, SmartRecruiters, Workable):
compare what the ATS parsed from the uploaded resume with the user's facts, so the user reviews a field diff before
anything is submitted. Procedure: skills/job-hunt/references/external-ats.md.

CLI: ats-diff <id> --json '<parsed fields>'
  parsed fields: {"First Name": "Sam", "Email": "...", "Phone": "...", "Work Experience": [{"title", "company",
  "start", "end"}], "Education": [{"school", "degree", "end"}], ...}   (or a list of {"label", "value"})
  -> {ok, mismatches: [{field, parsed, expected, source, fix}], missing: [...], matches: [...], unchecked: [...]}
Facts come from answers.yaml (identity, experience, education) and facts.yaml (person, jobs, education). Values are
compared after light normalization (case, spaces, punctuation; phone digits; month/year dates). Nothing is written to
the ATS by this command: it only reports. Logs an `ats_diff` event on the job.
"""
import json, re, unicodedata

import yaml

import db, paths

MONTHS = {m: i for i, m in enumerate(['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'], 1)}
# label patterns (lowercase, normalized) -> canonical field
LABELS = [
    ('first_name', r'^(?:legal\s+)?(?:first|given)\s+name$|^first$'),
    ('last_name', r'^(?:legal\s+)?(?:last|family)\s+name$|^surname$|^last$'),
    ('middle_name', r'^middle\s+name$'),
    ('full_name', r'^(?:full\s+)?name$|^full\s+legal\s+name$|^candidate\s+name$'),
    ('email', r'e-?mail'),
    (None, r'(?:phone|mobile|device)\s+(?:device\s+)?type|(?:phone|dial\w*)\s+(?:country\s+)?code|country\s+(?:\w+\s+){0,2}code|'
           r'extension|\bext\b|emergency|referee|reference'),       # next to a phone or name field, but not the user's own number
    ('phone', r'phone|mobile|telephone|\bcell(?:ular)?\b'),
    ('city', r'^city$|^town$|^city\s*/\s*town$'),
    ('country', r'^country(?:\s+of\s+residence)?$'),
    ('location', r'^(?:current\s+)?location$|^address$'),
    ('linkedin', r'linkedin'),
    ('website', r'website|portfolio|personal\s+site'),
    ('current_title', r'^(?:current|most\s+recent)\s+(?:job\s+)?title$|^job\s+title$|^headline$'),
    ('current_company', r'^(?:current|most\s+recent)\s+(?:company|employer)$|^employer$|^company$'),
    # "Years of experience with Python" is about one skill: never compare it with the total
    ('total_years', r'^(?:total\s+)?(?:number\s+of\s+)?years\s+of\s+(?:total\s+|work\s+|professional\s+)*experience$|^total\s+(?:years|experience)$'),
    ('nationality', r'nationality|citizenship'),
    ('experience', r'experience|employment|work\s+history|positions?$'),
    ('education', r'education|degrees?$|schools?$'),
]


def _n(s):
    s = ''.join(ch for ch in unicodedata.normalize('NFKD', str(s or '')) if not unicodedata.combining(ch))   # José = Jose
    s = re.sub(r'[^\w@.+ ]+|_', ' ', s.lower())
    return re.sub(r'\s+', ' ', s).strip()


def _digits(s):
    return re.sub(r'\D+', '', str(s or ''))


def _date(s):
    """'Mar 2021' | '2021-03' | '03/2021' | 'Present' -> (2021, 3) | (2021, None) | 'present' | None."""
    t = str(s or '').strip().lower()
    if not t:
        return None
    if re.match(r'^(present|current|now|today)$', t):
        return 'present'
    m = re.search(r'(\d{4})[-/.](\d{1,2})', t) or None
    if m:
        return int(m[1]), int(m[2])
    m = re.search(r'(\d{1,2})[-/.](\d{4})', t)
    if m:
        return int(m[2]), int(m[1])
    m = re.search(r'([a-z]{3})[a-z]*\.?\s+(\d{4})', t)
    if m and m[1] in MONTHS:
        return int(m[2]), MONTHS[m[1]]
    m = re.search(r'(\d{4})', t)
    return (int(m[1]), None) if m else None


def _same_date(a, b):
    da, dbb = _date(a), _date(b)
    if da is None or dbb is None:
        return da == dbb
    if 'present' in (da, dbb):
        return da == dbb
    return da[0] == dbb[0] and (da[1] is None or dbb[1] is None or da[1] == dbb[1])


def _yaml(name):
    try:
        return yaml.safe_load(paths.f(name).read_text()) or {}
    except (OSError, yaml.YAMLError):
        return {}


def _known(v):
    return v is not None and str(v).strip() != '' and str(v).strip().upper() != 'ASK'


def expected():
    """Canonical field -> (value, source) from answers.yaml and facts.yaml."""
    A, F = _yaml('answers.yaml'), _yaml('facts.yaml')
    ident = A.get('identity') or {}
    exp = {}

    def put(k, v, src):
        if _known(v) and k not in exp:
            exp[k] = (v, src)
    for k in ('first_name', 'middle_name', 'last_name', 'full_name', 'email', 'phone', 'city', 'country', 'linkedin',
              'website', 'nationality'):
        put(k, ident.get(k), f'answers.yaml identity.{k}')
    if _known(ident.get('phone_country_code')) and _known(ident.get('phone_local')):
        put('phone', f"{ident['phone_country_code']}{ident['phone_local']}", 'answers.yaml identity.phone_country_code + phone_local')
    e = A.get('experience') or {}
    put('current_title', e.get('current_title'), 'answers.yaml experience.current_title')
    put('current_company', e.get('current_employer'), 'answers.yaml experience.current_employer')
    put('total_years', e.get('total_years'), 'answers.yaml experience.total_years')
    person = F.get('person') or {}
    put('full_name', person.get('name'), 'facts.yaml person.name')
    for item in person.get('contact') or []:
        t = str((item or {}).get('text') or '')
        if '@' in t:
            put('email', t, 'facts.yaml person.contact')
        elif 'linkedin.com' in t:
            put('linkedin', t, 'facts.yaml person.contact')
        elif len(_digits(t)) >= 7 and not re.search(r'[a-z]{3}', t.lower()):
            put('phone', t, 'facts.yaml person.contact')
    jobs = F.get('jobs') or []
    if jobs:
        put('current_title', jobs[0].get('title'), 'facts.yaml jobs[0].title')
        put('current_company', jobs[0].get('company'), 'facts.yaml jobs[0].company')
    exp['_jobs'] = ([{k: j.get(k) for k in ('title', 'company', 'start', 'end', 'location')} for j in jobs], 'facts.yaml jobs')
    exp['_education'] = ([{'degree': e.get('degree'), 'school': e.get('school'), 'end': e.get('end')}
                          for e in F.get('education') or []], 'facts.yaml education')
    return exp


def canonical(label):
    t = _n(label).replace('_', ' ')
    return next((k for k, rx in LABELS if re.search(rx, t)), None)


def _items(parsed):
    if isinstance(parsed, dict):
        return list(parsed.items())
    if isinstance(parsed, list):
        return [(x.get('label') or x.get('field'), x.get('value')) for x in parsed if isinstance(x, dict)]
    raise ValueError('parsed fields must be a JSON object {label: value} or a list of {label, value}')


def _cmp_scalar(field, parsed, want):
    if field == 'phone':
        a, b = _digits(parsed), _digits(want)
        return len(a) >= 7 and len(b) >= 7 and (a.endswith(b[-8:]) or b.endswith(a[-8:]))   # with or without country code
    if field in ('linkedin', 'website'):
        strip = lambda u: re.sub(r'^(https?://)?(www\.)?', '', str(u).lower()).rstrip('/')  # noqa: E731
        return strip(parsed) == strip(want)
    if field == 'total_years':
        nums = [[float(x) for x in re.findall(r'\d+(?:\.\d+)?', str(v))] for v in (parsed, want)]
        return all(nums) and max(nums[0]) <= max(nums[1])              # "5-7 years" counts as 7
    if field in ('city', 'country', 'location'):
        a, b = _n(parsed), _n(want)
        return a == b or bool(a and b) and (f' {a} ' in f' {b} ' or f' {b} ' in f' {a} ')
    return _n(parsed) == _n(want)


def _match_job(pj, jobs):
    t, co = _n(pj.get('title')), _n(pj.get('company'))
    best = None
    for j in jobs:
        s = (2 if co and co == _n(j.get('company')) else 1 if co and (co in _n(j.get('company')) or _n(j.get('company')) in co) else 0) + \
            (1 if t and t == _n(j.get('title')) else 0)
        if s and (best is None or s > best[0]):
            best = (s, j)
    return best[1] if best else None


def diff(parsed):
    exp = expected()
    mism, matches, unchecked, lost, seen = [], [], [], [], set()
    for label, val in _items(parsed):
        f = canonical(label)
        if f is None:
            unchecked.append({'field': label, 'parsed': val, 'why': 'no fact to compare with'})
            continue
        if f in ('experience', 'education') and not isinstance(val, list):     # one value, not the history section
            unchecked.append({'field': label, 'parsed': val, 'why': 'compare with your facts by hand'})
            continue
        if f == 'experience':
            jobs = exp['_jobs'][0]
            on_form = []
            for pj in val:
                if not isinstance(pj, dict):
                    unchecked.append({'field': label, 'parsed': pj, 'why': 'give each role as {title, company, start, end}'})
                    continue
                j = _match_job(pj, jobs)
                on_form.append(j)
                name = f"{label}: {pj.get('title')} at {pj.get('company')}"
                if not j:
                    mism.append({'field': name, 'parsed': pj, 'expected': None, 'source': 'facts.yaml jobs',
                                 'fix': 'this role is not in your facts: remove it from the form or correct it'})
                    continue
                for k in ('title', 'company', 'start', 'end'):
                    if pj.get(k) in (None, ''):
                        continue
                    ok = _same_date(pj[k], j.get(k)) if k in ('start', 'end') else _n(pj[k]) == _n(j.get(k))
                    (matches if ok else mism).append(
                        {'field': f'{name} / {k}', 'parsed': pj[k], 'expected': j.get(k), 'source': 'facts.yaml jobs',
                         **({} if ok else {'fix': f'set {k} to "{j.get(k)}"'})})
            lost += [{'field': f"{label}: {j.get('title')} at {j.get('company')}", 'expected': j, 'source': 'facts.yaml jobs',
                      'fix': 'the form does not list this role: add it if the resume you uploaded has it'} for j in jobs if j not in on_form]
            continue
        if f == 'education':
            eds = exp['_education'][0]
            for pe in val:
                if not isinstance(pe, dict):
                    unchecked.append({'field': label, 'parsed': pe, 'why': 'give each entry as {school, degree, end}'})
                    continue
                e = next((e for e in eds if _n(pe.get('school')) and _n(pe.get('school')) == _n(e.get('school'))), None)
                name = f"{label}: {pe.get('school')}"
                if not e:
                    mism.append({'field': name, 'parsed': pe, 'expected': None, 'source': 'facts.yaml education',
                                 'fix': 'this school is not in your facts: correct or remove it'})
                    continue
                for k in ('degree', 'end'):
                    if pe.get(k) in (None, ''):
                        continue
                    ok = _same_date(pe[k], e.get(k)) if k == 'end' else _n(pe[k]) == _n(e.get(k))
                    (matches if ok else mism).append(
                        {'field': f'{name} / {k}', 'parsed': pe[k], 'expected': e.get(k), 'source': 'facts.yaml education',
                         **({} if ok else {'fix': f'set {k} to "{e.get(k)}"'})})
            continue
        seen.add(f)
        if f not in exp:
            unchecked.append({'field': label, 'parsed': val, 'why': f'{f} is not in answers.yaml or facts.yaml (ASK)'})
            continue
        want, src = exp[f]
        if f == 'full_name' and _known(exp.get('first_name', (None,))[0]) and _known(exp.get('last_name', (None,))[0]):
            want = f"{exp['first_name'][0]} {exp['last_name'][0]}"
        if val in (None, '') or (isinstance(val, str) and not val.strip()):
            mism.append({'field': label, 'parsed': val, 'expected': want, 'source': src, 'fix': f'fill in "{want}"'})
        elif _cmp_scalar(f, val, want) or (f == 'full_name' and _cmp_scalar(f, val, exp[f][0])):   # with or without a middle name
            matches.append({'field': label, 'parsed': val, 'expected': want, 'source': src})
        else:
            fix = (f'the parsed value claims more than your facts: set it to "{want}" or lower' if f == 'total_years'
                   else f'set it to "{want}"')
            mism.append({'field': label, 'parsed': val, 'expected': want, 'source': src, 'fix': fix})
    missing = [{'field': k, 'expected': exp[k][0], 'source': exp[k][1]} for k in ('first_name', 'last_name', 'email', 'phone')
               if k in exp and k not in seen and not (k in ('first_name', 'last_name') and 'full_name' in seen)] + lost
    return {'ok': not mism, 'mismatches': mism, 'matches': matches, 'missing': missing, 'unchecked': unchecked,
            'summary': f'{len(mism)} mismatch(es), {len(matches)} match(es), {len(unchecked)} unchecked'}


def _cli(a):
    if not a or '--json' not in a or a.index('--json') + 1 >= len(a):
        return {'ok': False, 'error': "usage: ats-diff <id> --json '<parsed fields>'"}, 1
    jid = a[0] if a[0] != '--json' else None
    try:
        raw = a[a.index('--json') + 1]
        if raw.startswith('@'):              # a file: names like O'Brien break shell quoting
            from pathlib import Path
            raw = Path(raw[1:]).read_text(encoding='utf-8')
        parsed = json.loads(raw)
        res = diff(parsed)
    except ValueError as ex:
        return {'ok': False, 'error': f'bad --json: {ex}'}, 1
    if jid:
        with db.connect() as c:
            j = db.get(c, jid)
            db.event(c, jid, 'ats_diff', {'mismatches': len(res['mismatches']), 'fields': [m['field'] for m in res['mismatches']][:20]})
        res = {'id': jid, 'title': j['title'], 'company': j['company'], **res}
    return res if res['ok'] else (res, 2)


def _route(params, body, id):
    with db.connect() as c:
        db.get(c, id)
    return {'id': id, **diff((body or {}).get('parsed') or {})}


COMMANDS = {'ats-diff': (_cli, "ats-diff <id> --json '<parsed fields>'|@file   what an external ATS parsed vs your facts (field diff)")}
ROUTES = [('POST', r'^/api/job/(?P<id>[^/]+)/ats-diff$', _route)]
