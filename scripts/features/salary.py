"""Salary sanity check, and the "expected salary" answer for application forms.

normalize('<salary text>') -> {min, max, currency, period, monthly_min, monthly_max}: currencies and the highest amount
per month use rules._salary_monthly / rules.CURRENCIES (the hard filter's parser and currency table); this adds ranges
(lowest amount), hour/day/week periods, yearly pay posted without a period, and Indian lakh/crore ("12-18 LPA").
check(job, profile) -> salary_check:
  below_floor   the top of the posted range is under your floor (profile.yaml salary_floor, onsite or remote)
  near_floor    the top of the range is within 10% above your floor
  above_market  the bottom of the range is at or above the high end of your benchmark (profile.yaml salary_benchmarks)
  ok            everything else that could be compared
  unknown       no salary posted, or nothing to compare it with in the same currency
Different currencies are compared only through the rough rates in FX (marked "approx." in the note).
Runs on every `jh.py add` (hook after_add; never changes a job's status) and with `salary-check`.

profile.yaml (optional, user-editable; the country packs in examples/ carry illustrative values):
  salary_benchmarks:
    source: "where the numbers come from (e.g. a published salary guide, 2026)"
    default: {currency: GBP, low: 4000, median: 5200, high: 7000}     # per month
    families:                                                          # by role family key
      product: {currency: GBP, low: 4500, median: 5800, high: 7500}

Expected salary: expected_salary(job) answers the form's "expected salary" field with the user's own expectation from
answers.yaml (compensation.expected_onsite_monthly / expected_remote_monthly), converted only by arithmetic (monthly ->
yearly) when the form asks per year. Never invented: ASK or empty -> needs_you.
CLI: salary-check <id> | --all ; salary-parse '<text>' ; expected-salary <id> [--period month|year]
GET /api/job/<id>/salary
"""
import json, re

import yaml

import db, paths, rules

COLUMNS = {'jobs': {'salary_check': 'TEXT', 'salary_note': 'TEXT'}}
NEAR = 1.10
# Rough units of USD per 1 unit of currency (Dec 2026), only to compare across currencies; notes say "approx.".
FX = {'USD': 1.0, 'KWD': 3.25, 'BHD': 2.65, 'OMR': 2.6, 'AED': 0.272, 'SAR': 0.267, 'QAR': 0.275, 'EUR': 1.08,
      'GBP': 1.27, 'INR': 0.012, 'AUD': 0.66, 'SGD': 0.75}
PERIOD = [('year', r'per\s+(?:year|annum)|a\s+year|/\s*(?:yr|year|annum)|\bannual|\bannum\b|\byearly\b|\bp\.?\s?a\.?(?![a-z])|\blpa\b|\bctc\b'),
          ('hour', r'per\s+hour|an\s+hour|/\s*(?:hr|hour)\b|\bhourly\b|\bph\b'),
          ('day', r'per\s+day|a\s+day|/\s*day\b|\bdaily\b'), ('week', r'per\s+week|a\s+week|/\s*week\b|\bweekly\b'),
          ('month', r'month|/\s*mo\b|\bpm\b|p\.m\.')]
# No period stated: amounts at or above this are read as yearly (UK/EU/US/AU/SG/India post yearly pay; Gulf posts monthly).
YEARLY_FROM = {'USD': 20000, 'GBP': 15000, 'EUR': 15000, 'AUD': 25000, 'SGD': 30000, 'INR': 600000}
TO_MONTH = {'year': 1 / 12, 'hour': 160, 'day': 22, 'week': 4.33, 'month': 1}
BANDS = ('below_floor', 'near_floor', 'ok', 'above_market', 'unknown')


def _expand(text):
    """'12-18 LPA' -> '1200000-1800000 LPA INR'; '1.2 crore' -> '12000000'."""
    t = text
    if re.search(r'€|\beur\b', t, re.I):   # German/Dutch thousands: 70.000 -> 70000
        t = re.sub(r'(?<=\d)\.(?=\d{3}(?!\d))', '', t)
    indian = bool(re.search(r'\b(?:lakhs?|lacs?|lpa|crores?|cr)\b', t, re.I))

    def lakh(m):
        return str(int(float(m.group(1)) * 100000))
    t = re.sub(r'(\d+(?:\.\d+)?)\s*(?=(?:-|to)\s*\d+(?:\.\d+)?\s*(?:lakhs?|lacs?|lpa)\b)', lambda m: lakh(m) + ' ', t, flags=re.I)
    t = re.sub(r'(\d+(?:\.\d+)?)\s*(?:lakhs?|lacs?)\b', lambda m: lakh(m), t, flags=re.I)
    t = re.sub(r'(\d+(?:\.\d+)?)\s*(?=lpa\b)', lambda m: lakh(m) + ' ', t, flags=re.I)
    t = re.sub(r'(\d+(?:\.\d+)?)\s*(?:crores?|cr)\b', lambda m: str(int(float(m.group(1)) * 10000000)), t, flags=re.I)
    if (indian or re.search(r'\brs\.?\s*\d', t, re.I)) and not re.search(r'inr|₹|rupee', t, re.I):
        t += ' INR'
    return t


def _currency(low):
    return next((code for code, pat in rules.CURRENCIES if re.search(pat, low)), None)


def normalize(text):
    if not text or not str(text).strip():
        return None
    t = _expand(str(text))
    low = t.lower().replace(',', '')
    period = next((p for p, rx in PERIOD if re.search(rx, low)), None)
    top, cur = rules._salary_monthly(t)          # the hard filter's parser: currency (and amount for month/year posts)
    cur = cur or _currency(low)
    if not cur:
        return None
    least = 5 if period in ('hour', 'day') else 100
    nums = [float(n) * (1000 if k else 1) for n, k in re.findall(r'(\d+(?:\.\d+)?)\s*(k)?\b', low)]
    nums = [n for n in nums if n >= least]
    if not nums:
        return None
    hi_raw, lo_raw = max(nums), min(nums)
    if lo_raw < hi_raw / 4:    # a lone small number is not part of the range ("5 years, AED 20,000")
        lo_raw = hi_raw
    assumed = False
    if period is None:
        period, assumed = ('year', True) if hi_raw >= YEARLY_FROM.get(cur, float('inf')) else ('month', False)
    f = TO_MONTH[period]
    out = {'text': str(text).strip(), 'currency': cur, 'period': period, 'min': lo_raw, 'max': hi_raw,
           'monthly_min': round(lo_raw * f), 'monthly_max': round(hi_raw * f)}
    if assumed:
        out['period_assumed'] = True
    return out


def _convert(amount, cur, to):
    if cur == to:
        return amount, False
    if cur in FX and to in FX:
        return amount * FX[cur] / FX[to], True
    return None, False


def _is_remote(job):
    return (job.get('work_mode') == 'remote') or 'remote' in (job.get('location') or '').lower()


def benchmark(prof, family=None):
    b = (prof or {}).get('salary_benchmarks') or {}
    ent = ((b.get('families') or {}).get(family) if family else None) or b.get('default')
    if not isinstance(ent, dict) or not ent.get('currency'):
        return None
    return {**ent, 'source': b.get('source'), 'illustrative': bool(b.get('illustrative'))}


def check(job, prof=None):
    """-> {'salary_check', 'salary_note', 'salary': normalize(...) | None}."""
    p = prof or rules.profile()
    s = normalize(job.get('salary_text'))
    if not s:
        # a salary mentioned in the description (first match only)
        m = re.search(r'(?:salary|pay|compensation|package)[^.\n]{0,80}', job.get('description') or '', re.I)
        s = normalize(m.group(0)) if m else None
    if not s:
        return {'salary_check': 'unknown', 'salary_note': 'no salary posted', 'salary': None}
    cur = s['currency']
    floor = ((p.get('salary_floor') or {}).get('remote' if _is_remote(job) else 'onsite')) or {}
    notes, band = [], None
    fcur, fmon = (floor.get('currency') or '').upper(), floor.get('monthly')
    if fcur and fmon:
        top, approx = _convert(s['monthly_max'], cur, fcur)
        if top is not None:
            a = ' approx.' if approx else ''
            if top < float(fmon):
                band = 'below_floor'
                notes.append(f"top of range ~{round(top):,} {fcur}/month{a} is below your floor {float(fmon):,.0f} {fcur}")
            elif top < float(fmon) * NEAR:
                band = 'near_floor'
                notes.append(f"top of range ~{round(top):,} {fcur}/month{a} is within 10% of your floor {float(fmon):,.0f} {fcur}")
            else:
                band = 'ok'
                notes.append(f"~{round(top):,} {fcur}/month{a} at the top of the range, above your floor")
    bm = benchmark(p, job.get('family'))
    if bm and band != 'below_floor':
        bottom, approx = _convert(s['monthly_min'], cur, bm['currency'].upper())
        if bottom is not None and bm.get('high') and bottom >= float(bm['high']):
            band = 'above_market'
            notes.append(f"bottom of range ~{round(bottom):,} {bm['currency']}/month{' approx.' if approx else ''} is at or "
                         f"above your benchmark's high end ({float(bm['high']):,.0f}"
                         f"{', ' + bm['source'] if bm.get('source') else ''}): check the role and the employer")
        elif bottom is not None and band is None:
            band = 'ok'
            notes.append(f"within or below your benchmark ({bm['currency']} {bm.get('low')}-{bm.get('high')}/month)")
    if band is None:
        return {'salary_check': 'unknown', 'salary': s,
                'salary_note': f"{s['monthly_max']:,} {cur}/month posted; no floor or benchmark in a comparable currency"}
    return {'salary_check': band, 'salary_note': '; '.join(notes), 'salary': s}


def apply(c, job_id, prof=None):
    j = db.get(c, job_id)
    r = check(j, prof)
    c.execute('UPDATE jobs SET salary_check=?, salary_note=? WHERE id=?', (r['salary_check'], r['salary_note'], job_id))
    return r


def after_add(c, job_id, prof=None):
    """Hook called by `jh.py add`: label only, never filters (the hard filter already handles the floor)."""
    return {'salary_check': apply(c, job_id, prof)['salary_check']}


# ---------------------------------------------------------------- expected salary (forms)

def _answers():
    try:
        return yaml.safe_load(paths.f('answers.yaml').read_text()) or {}
    except (OSError, yaml.YAMLError):
        return {}


def expected_salary(job=None, period='month', remote=None):
    """The user's own stated expectation for a form's "expected salary" field. Never invented."""
    comp = (_answers().get('compensation') or {})
    is_remote = remote if remote is not None else bool(job and _is_remote(job))
    key = 'expected_remote_monthly' if is_remote else 'expected_onsite_monthly'
    v = comp.get(key)
    src = f'answers.yaml compensation.{key}'
    if v is None or str(v).strip() == '' or str(v).strip().upper() == 'ASK':
        return {'answer': None, 'needs_you': True, 'source': src,
                'note': f'no expectation saved: ask the user and save it with set-answer compensation.{key} "<amount currency>"'}
    raw = str(v).strip()
    out = {'answer': raw, 'needs_you': False, 'source': src, 'period': 'month', 'negotiable': comp.get('negotiable')}
    s = normalize(raw if re.search(r'month|year|annum|hour', raw, re.I) else raw + ' per month')
    if s:
        out.update(amount_monthly=s['monthly_max'], currency=s['currency'])
        if period == 'year':
            out.update(answer=f"{s['monthly_max'] * 12:,.0f} {s['currency']}", period='year',
                       note=f'yearly = your monthly expectation ({raw}) x 12')
        try:
            p = rules.profile()
            fl = ((p.get('salary_floor') or {}).get('remote' if is_remote else 'onsite')) or {}
            if (fl.get('currency') or '').upper() == s['currency'] and s['monthly_max'] < float(fl.get('monthly') or 0):
                out['warning'] = f"your expectation is below your own floor ({fl['monthly']} {fl['currency']}/month): check with the user"
        except Exception:
            pass
    elif period == 'year':
        out['note'] = 'could not read the amount to convert to yearly: enter it as saved, or ask the user'
    return out


# ---------------------------------------------------------------- CLI / API

def _opts(a):
    args, opt, i = [], {}, 0
    while i < len(a):
        if a[i].startswith('--'):
            nxt = a[i + 1] if i + 1 < len(a) and not a[i + 1].startswith('--') else ''
            opt[a[i][2:]] = nxt; i += 2 if nxt else 1
        else:
            args.append(a[i]); i += 1
    return args, opt


def _cli_check(a):
    args, opt = _opts(a)
    prof = rules.profile()
    with db.connect() as c:
        if 'all' in opt:
            ids = [r[0] for r in c.execute("SELECT id FROM jobs WHERE status NOT IN ('duplicate')")]
            counts = {}
            for i in ids:
                b = apply(c, i, prof)['salary_check']; counts[b] = counts.get(b, 0) + 1
            return {'checked': len(ids), 'bands': counts}
        if not args:
            return {'error': 'usage: salary-check <id> | --all'}, 1
        return {'id': args[0], **apply(c, args[0], prof)}


def _cli_parse(a):
    return normalize(' '.join(a)) or {'error': 'no amount with a currency found'}


def _cli_expected(a):
    args, opt = _opts(a)
    job = None
    if args:
        with db.connect() as c:
            job = db.get(c, args[0])
    remote = {'remote': True, 'onsite': False}.get(opt.get('mode')) if opt.get('mode') else None
    return expected_salary(job, opt.get('period') or 'month', remote)


def _route_job(params, body, id):
    with db.connect() as c:
        j = db.get(c, id)
    r = check(j)
    return {'id': id, **r, 'expected': expected_salary(j, params.get('period') or 'month')}


COMMANDS = {
    'salary-check': (_cli_check, 'salary-check <id> | --all           below_floor | near_floor | ok | above_market | unknown'),
    'salary-parse': (_cli_parse, "salary-parse '<text>'               normalize a salary (currency, period, range, per month)"),
    'expected-salary': (_cli_expected, 'expected-salary [<id>] [--period month|year] [--mode remote|onsite]   form answer from answers.yaml'),
}
ROUTES = [('GET', r'^/api/job/(?P<id>[^/]+)/salary$', _route_job)]
