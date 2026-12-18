"""Deterministic rules: hard filters before scoring, and the gate before every submit."""
import json, re, datetime as dt
from pathlib import Path
import yaml
import db

import paths
import places


def profile():
    return yaml.safe_load(paths.f('profile.yaml').read_text())


def _has_any(text, phrases):
    t = (text or '').lower()
    return next((p for p in phrases if p in t), None)


# ------------------------------------------------------------------------------------------ phrases in a posting
_NEG_BEFORE = re.compile(r"\b(?:no|not|never|without|nor|non|isn['’]?t|aren['’]?t|don['’]?t|doesn['’]?t)\b[^.,;:\n]{0,30}$", re.I)
_SOFT_BEFORE = re.compile(r'\b(?:prefer(?:red|ably)?|ideally|nice[- ]to[- ]have|bonus|plus|desirable|advantage|optional(?:ly)?)\b[^.;\n]{0,30}$', re.I)
_SOFT_AFTER = re.compile(r"^[^.;,\n]{0,45}?\b(?:not\s+(?:required|needed|necessary|mandatory|essential|a\s+(?:must|requirement))|"
                         r"a\s+(?:big\s+|strong\s+|huge\s+)?plus|plus\b|preferred|desirable|desired|advantage(?:ous)?|nice[- ]to[- ]have|"
                         r"bonus|beneficial|helpful|optional|an\s+asset|welcomed?|encouraged)", re.I)
_SOFT_HEAD = re.compile(r'prefer|nice[- ]to[- ]have|bonus|plus(?:es)?\b|desirable|good[- ]to[- ]have|advantage|extra\s+credit', re.I)
_LANG = re.compile(r'\b(?:arabic|english|french|german|deutsch|spanish|italian|portuguese|dutch|nederlands|mandarin|japanese|korean|hindi)\b', re.I)


def phrase_rx(phrase):
    """Whole words only: "us only" must not match "focus only", "intern" must not match "international"."""
    p = re.escape(phrase.strip().lower()).replace(r'\ ', r'\s+')
    return re.compile((r'(?<![^\W_])' if phrase.strip()[:1].isalnum() else '') + p +
                      (r'(?![^\W_])' if phrase.strip()[-1:].isalnum() else ''), re.I)


def _heading_before(text, pos):
    """The last short heading line above a position ("Nice to have:"), or ''."""
    for line in reversed(text[:pos].split('\n')[:-1][-15:]):
        ln = line.strip()
        if not ln:
            continue
        if re.match(r'^[-*•·▪●◦]|^\d+[.)]', ln):
            continue
        return ln if len(ln) <= 60 and len(ln.split()) <= 7 else ''
    return ''


def find_phrase(text, phrase):
    """First place where the posting really states the phrase: not negated ("no security clearance needed"), not a
    "nice to have" ("fluent German is a plus") and not an alternative to English ("German or English"). Match or None."""
    text = text or ''
    for m in phrase_rx(phrase).finditer(text):
        before, after = text[max(m.start() - 60, 0):m.start()], text[m.end():m.end() + 90]
        if _NEG_BEFORE.search(before) or _SOFT_BEFORE.search(before) or _SOFT_AFTER.search(after):
            continue
        if _SOFT_HEAD.search(_heading_before(text, m.start())):
            continue
        if _LANG.search(phrase) and (re.match(r'\W{0,3}(?:or|and/or|/)\s+(?:\w+\s+)?english\b', after, re.I) or
                                     re.search(r'\benglish\s*(?:or|and/or|/)\s*(?:\w+\s+)?$', before, re.I)):
            continue
        low = phrase.lower()
        if re.match(r'us\b', low) and m.group(0)[:2] == 'us' and not re.search(r'(?:remote|location|candidates?|open\s+to|[:(\-–|])\s*$', before, re.I):
            continue          # "contact us only by e-mail"
        if re.search(r'\b(?:citizens|nationals|residents)$', low):
            a, b = _sentence(text, m.start(), m.end())
            s = text[a:b]
            if not re.search(r'\b(?:only|must|required?|restricted|limited|eligible)\b', s, re.I) or \
                    re.search(r'\b(?:or|and)\b[^.]{0,40}\b(?:international|permanent|green\s+card|anyone|all\s+nationalit)', s, re.I):
                continue
        return m
    return None


def _sentence(text, a, b):
    s = max(text.rfind(x, 0, a) for x in ('. ', '\n', '! ', '? ', ';')) + 1
    ends = [e for e in (text.find(x, b) for x in ('. ', '\n', '! ', '? ', ';')) if e >= 0]
    return s, min(ends) if ends else len(text)


def _first_phrase(text, phrases):
    return next((p for p in phrases or [] if str(p).strip() and find_phrase(text, str(p))), None)


# Jobs people do. "Product Manager, Driver App" is not a driver's job: these words only count when the title is not one of
# the roles you search for. Level words (intern, trainee) and any other word you add always count.
_OCCUPATIONS = {'driver', 'teacher', 'tutor', 'nurse', 'doctor', 'pharmacist', 'accountant', 'auditor', 'cashier', 'receptionist',
                'salesman', 'telesales', 'call center', 'call centre', 'technician', 'electrician', 'chef', 'waiter',
                'security guard', 'storekeeper', 'data entry', 'mechanic', 'warehouse', 'cleaner', 'nanny', 'lawyer', 'dentist'}


def title_excluded(title, prof):
    """The word from title_exclude that rules this title out, or None."""
    t = title or ''
    queries = [str(q).lower().split() for f in prof.get('role_families') or [] for q in f.get('queries') or []]
    for w in prof.get('title_exclude') or []:
        w = str(w).strip()
        if not w or not re.search(phrase_rx(w).pattern.replace(r'(?![^\W_])', r'(?:s|es)?(?![^\W_])'), t, re.I):
            continue
        if w.lower() in _OCCUPATIONS and any(len(q) > 1 and all(re.search(phrase_rx(x).pattern, t, re.I) for x in q)
                                             for q in queries):
            continue
        return w
    return None


# -------------------------------------------------------------------------------------------------- salary text
CURRENCIES = [('KWD', r'\bkwd\b|\bkd\b|kuwaiti dinar|د\.ك'), ('AED', r'\baeds?\b|\bdhs?\b|dirham|د\.إ'), ('QAR', r'\bqar\b|\bqr\b|qatari r'),
              ('OMR', r'\bomr\b|omani r'), ('SAR', r'\bsar\b|\bsr\b|saudi r|\briyals?\b'), ('BHD', r'\bbhd\b|\bbd\b|bahraini d'),
              ('EUR', r'\beuros?\b|\beur\b|€'), ('GBP', r'\bgbp\b|£'), ('INR', r'\binr\b|₹|rupee|\brs\b\.?'),
              ('AUD', r'\baud\b|\ba\$|\bau\$|australian dollar'), ('SGD', r'\bsgd\b|\bs\$|\bsg\$|singapore dollar'),
              ('CAD', r'\bcad\b|\bca\$|\bcdn\b\$?|\bc\$|canadian dollar'), ('NZD', r'\bnzd\b|\bnz\$'), ('HKD', r'\bhkd\b|\bhk\$'),
              ('MXN', r'\bmxn\b|\bmx\$'), ('BRL', r'\bbrl\b|\br\$'), ('CHF', r'\bchf\b|\bsfr\b'), ('PLN', r'\bpln\b|zł|złot|zlot'),
              ('SEK', r'\bsek\b'), ('NOK', r'\bnok\b'), ('DKK', r'\bdkk\b'), ('CZK', r'\bczk\b|kč'), ('JPY', r'\bjpy\b|¥|\byen\b'),
              ('CNY', r'\bcny\b|\brmb\b'), ('MYR', r'\bmyr\b|\brm\b'), ('PHP', r'\bphp\b|₱'), ('PKR', r'\bpkr\b'), ('EGP', r'\begp\b'),
              ('JOD', r'\bjod\b|\bjd\b'), ('ZAR', r'\bzar\b'), ('TRY', r'\btry\b(?=\s*\d)|₺'), ('ILS', r'\bils\b|\bnis\b|₪'),
              ('USD', r'\busd\b|\bus\$|\$|\bdollars?\b')]
# Rough USD per 1 unit (Dec 2026): only to compare across currencies and to spot impossible pay; notes say "approx.".
FX = {'USD': 1.0, 'KWD': 3.25, 'BHD': 2.65, 'OMR': 2.6, 'JOD': 1.41, 'AED': 0.272, 'SAR': 0.267, 'QAR': 0.275, 'EUR': 1.08, 'GBP': 1.27,
      'INR': 0.012, 'AUD': 0.66, 'SGD': 0.75, 'CAD': 0.72, 'NZD': 0.59, 'HKD': 0.128, 'CHF': 1.15, 'SEK': 0.1, 'NOK': 0.095, 'DKK': 0.145,
      'PLN': 0.25, 'CZK': 0.043, 'JPY': 0.0066, 'CNY': 0.14, 'MYR': 0.23, 'PHP': 0.0175, 'PKR': 0.0036, 'EGP': 0.021, 'ZAR': 0.055,
      'MXN': 0.053, 'BRL': 0.18, 'TRY': 0.025, 'ILS': 0.28}
_DOLLARS = {'australia': 'AUD', 'singapore': 'SGD', 'canada': 'CAD', 'new zealand': 'NZD', 'hong kong': 'HKD'}
# \\b at either end means "no letter there", so "AED25,000" and "25000SAR" are read too
_CUR_RX = re.compile('|'.join(f'(?P<{c}>' + re.sub(r'\\b(?=[a-z])', '(?<![a-z])', p).replace(r'\b', '(?![a-z])') + ')' for c, p in CURRENCIES), re.I)
# No period stated: amounts from here up are read as yearly, smaller ones as monthly.
YEARLY_FROM = {'USD': 20000, 'GBP': 15000, 'EUR': 15000, 'AUD': 25000, 'SGD': 30000, 'INR': 600000, 'CAD': 25000, 'NZD': 25000,
               'CHF': 30000, 'AED': 120000, 'SAR': 120000, 'QAR': 120000, 'KWD': 12000, 'BHD': 12000, 'OMR': 12000, 'PLN': 60000,
               'SEK': 200000, 'NOK': 200000, 'DKK': 200000}
_HOURLY_TO = {'USD': 200, 'GBP': 150, 'EUR': 150, 'AUD': 200, 'CAD': 200, 'NZD': 200, 'SGD': 150, 'CHF': 200}
_EXTRA = r'(?!\s+(?:bonus|flight|air|ticket|leave|increment|review|appraisal|vacation|holiday|training|incentive|raise|salary\s+review))'
_PERIODS = [('year', r'(?:per|a|an|pro|im|par|per)\s+(?:year|annum|jahr|jaar|an(?:n[ée]e)?)\b|/\s*(?:yr|year|annum|y|jahr|jaar|an)\b|'
                     r'\b(?:annual(?:ly)?|yearly)\b' + _EXTRA + r'|\bannum\b|(?<![a-z])p\.?\s?a\b\.?|\blpa\b|\bctc\b|j[äa]hrlich|\banuel\b|\bbruto per jaar\b'),
            ('month', r'(?:per|a|pro|im|par|/)\s*(?:calendar\s+)?(?:month|monat|maand|mois|mth|mo)\b|\bmonthly\b|(?<![a-z])pcm\b|(?<![a-z])p\.?m\b\.?|monatlich|\bmensuel'),
            ('week', r'(?:per|a|each|pro|/)\s*(?:week|wk|woche)\b|\bweekly\b|(?<![a-z])p\.?w\b\.?'),
            ('day', r'(?:per|a|each|pro|/)\s*(?:day|tag|dag|diem)\b|\bdaily\b|\bday\s+rate\b|(?<![a-z])p\.?d\b\.?'),
            ('hour', r'(?:per|an|each|pro|/)\s*(?:hour|hr|stunde|uur|h)\b|\bhourly\b|(?<![a-z])p\.?h\b\.?')]
_PERIOD_RX = re.compile('|'.join(f'(?P<{n}>{p})' for n, p in _PERIODS), re.I)
TO_MONTH = {'year': 1 / 12, 'hour': 160, 'day': 22, 'week': 4.33, 'month': 1}
_NUM = r"\d{1,3}(?:[ \u00a0\u202f'’]\d{3})+(?!\d)(?:[.,]\d{1,2})?|\d[\d.,]*\d|\d"
_MULT = {'k': 1e3, 'tsd': 1e3, 'thousand': 1e3, 'lpa': 1e5, 'lakh': 1e5, 'lakhs': 1e5, 'lac': 1e5, 'lacs': 1e5, 'l': 1e5,
         'crore': 1e7, 'crores': 1e7, 'cr': 1e7}
_AMOUNT = re.compile(r'(?<![\w.,])(' + _NUM + r')\s*(k|tsd|thousand|lpa|lakhs?|lacs?|crores?|cr|l)?(?![\d])(?![a-z](?<!p)|p(?!cm\b|[amdhw]\b))', re.I)
_NOT_PAY = re.compile(r'^\s*(?:%|\+?\s*(?:years?|yrs?|months?|weeks?|days?|hours?|hrs?)\b|^\s*(?:salaries|monats|x\b|hour|th\b|st\b|nd\b|rd\b)|'
                      r'(?:million|billion|bn|mn|mio)\b)', re.I)
_RANGE_SEP = re.compile(r'^\s*(?:gross|brutto)?\s*(?:-|–|—|~|to|till|until|bis|tot|à|and|up\s+to)\s*$', re.I)
_OPEN_BEFORE = re.compile(r'(?:\bfrom|\bstarting(?:\s+(?:at|from|salary))?|\bmin(?:imum)?\.?(?:\s+of)?|\bat\s+least|\bab|\bvanaf)\s*:?\s*$', re.I)
_OPEN_AFTER = re.compile(r'^\s*(?:\+(?!\s*\w)|(?:and|or)\s+(?:above|more|up)\b|upwards|negotiable|\(?negotiable)', re.I)
_PART_PAY = re.compile(r'\b(?:basic|fixed)\b|(?:\+|\bplus\b|\band\b|\bwith\b|,)\s*(?:\w+\s+){0,2}(?:housing|accommodation|transport\w*|allowances?|'
                       r'commissions?|tips)\b|\bOTE\b|\bnegotiable\b', re.I)


def _number(s):
    """'45,000' '45.000' '45 000' '12,00,000' '65.000,00' '12.50' -> float."""
    s = re.sub(r"[ \u00a0\u202f'’]", '', s).strip('.,')
    if ',' in s and '.' in s:
        dec = max(s.rfind(','), s.rfind('.'))
        return float(re.sub(r'[.,]', '', s[:dec]) + '.' + s[dec + 1:]) if len(s) - dec <= 3 else float(re.sub(r'[.,]', '', s))
    if re.fullmatch(r'\d{1,3}([.,]\d{3})+|\d{1,2}(,\d{2})+,\d{3}', s):
        return float(re.sub(r'[.,]', '', s))
    if s.count('.') + s.count(',') > 1:
        return float(re.sub(r'[.,]', '', s))
    return float(s.replace(',', '.'))


def parse_salary(text, country=None):
    """Read a salary the way a person does. None when there is no amount with a currency, else
    {currency, period, min, max (as posted), monthly_min, monthly_max, period_assumed, open_top, sure}.
      open_top  more than the stated amount is possible ("from 40,000", basic pay plus allowances, negotiable)
      sure      the period was stated or is obvious; only then may the salary floor filter a job
    Dollars: "C$", "CA$", "A$", "S$", "HK$", "NZ$", "CAD" ... decide; a bare "$" follows `country` (a places.py key); with no
    single dollar country it is read as USD but marked currency_assumed, and never filters a job."""
    if not text or not str(text).strip():
        return None
    t = re.sub(r'(?i)401\s*\(?k\)?|\bir35\b', ' ', str(text)).replace('\u2011', '-')
    cur_at = []                                   # [(start, end, code, is a bare dollar sign)]
    for m in _CUR_RX.finditer(t):
        bare = re.fullmatch(r'\$|dollars?', m.group(0), re.I)       # "$" alone: US, Australian, Canadian ...?
        cur_at.append((m.start(), m.end(), _DOLLARS.get(country, 'USD') if bare else m.lastgroup, bool(bare)))
    dollars = {c for _, _, c, bare in cur_at if not bare} & {*_DOLLARS.values(), 'USD', 'MXN'}
    if len(dollars) == 1:                         # "$90,000 CAD": the stated code decides
        cur_at = [(a, b, next(iter(dollars)), False) if bare else (a, b, c, bare) for a, b, c, bare in cur_at]
    # blank the currency signs (same length) so "AED25,000" and "₹25" read as plain numbers
    plain = t
    for a, b, *_ in cur_at:
        plain = plain[:a] + ' ' * (b - a) + plain[b:]
    amounts = []
    for m in _AMOUNT.finditer(plain):
        try:
            v = _number(m.group(1))
        except ValueError:
            continue
        unit = (m.group(2) or '').lower()
        if unit == 'l' and not re.search(r'₹|inr|rs\b|lakh|lac|lpa|p\.?a', t, re.I):
            unit = ''
        end = m.end(2) if m.group(2) else m.end(1)
        near = next((c for a, b, c, _ in cur_at if (0 <= m.start() - b <= 2 and not t[b:m.start()].strip()) or
                     (0 <= a - end <= 2 and not t[end:a].strip())), None)
        if not near and _NOT_PAY.search(plain[m.end():]):
            continue
        if near and re.match(r'\s*(?:million|billion|bn|mn|mio|m\b(?!\w))', plain[m.end():], re.I):
            continue
        amounts.append({'a': m.start(), 'b': m.end(), 'v': v, 'unit': unit, 'cur': near})
    indian = any(x['unit'] in _MULT and _MULT[x['unit']] >= 1e5 for x in amounts)
    if not amounts or not (cur_at or indian):
        return None
    groups, i = [], 0
    while i < len(amounts):
        g = [amounts[i]]
        if i + 1 < len(amounts):
            between = plain[amounts[i]['b']:amounts[i + 1]['a']]
            between = _PERIOD_RX.sub(' ', between) if _RANGE_SEP.match(_PERIOD_RX.sub(' ', between)) else between
            if _RANGE_SEP.match(between) and (amounts[i + 1]['cur'] in (None, amounts[i]['cur']) or not amounts[i]['cur']):
                g.append(amounts[i + 1])
        groups.append(g); i += len(g)
    best = next((g for g in groups if any(x['cur'] for x in g)), None) or \
        next((g for g in groups if any(x['unit'] for x in g)), None) or groups[0]
    cur = next((x['cur'] for x in best if x['cur']), None) or \
        ('INR' if any(_MULT.get(x['unit'], 0) >= 1e5 for x in best) else cur_at[0][2] if cur_at else 'INR')
    vals = [x['v'] * _MULT.get(x['unit'], 1) for x in best]
    if len(vals) == 2:
        u0, u1 = best[0]['unit'], best[1]['unit']
        if u1 and not u0 and vals[0] < 1000:                     # "60-80k", "12-18 LPA"
            vals[0] *= _MULT[u1]
        elif u0 and not u1 and vals[1] < 1000:
            vals[1] *= _MULT[u0]
        elif not u0 and not u1 and vals[0] < 200 and vals[1] >= 1000 and vals[0] * 1000 <= vals[1]:
            vals[0] *= 1000                                      # "£30-£45,000"
    lo, hi = min(vals), max(vals)
    if lo < hi / 10:
        lo = hi
    start, end = best[0]['a'], best[-1]['b']
    nxt = next((g[0]['a'] for g in groups if g[0]['a'] >= end and g is not best), len(t))
    prv = max([g[-1]['b'] for g in groups if g[-1]['b'] <= start and g is not best], default=0)
    m = _PERIOD_RX.search(plain[best[0]['b']:nxt])
    if not m:
        before = list(_PERIOD_RX.finditer(plain[prv:start]))
        m = before[-1] if before else _PERIOD_RX.search(plain)
    period = m.lastgroup if m else 'year' if any(_MULT.get(x['unit'], 0) >= 1e5 for x in best) and cur == 'INR' else None
    if period and period != 'hour' and cur in _HOURLY_TO and hi < 20:
        return None
    assumed, sure = False, True
    if period is None:
        assumed = True
        if hi >= YEARLY_FROM.get(cur, float('inf')):
            period = 'year'
        elif cur in _HOURLY_TO and hi <= _HOURLY_TO[cur] and hi >= 5:
            period = 'hour'
        else:
            period = 'month'
            sure = cur not in _HOURLY_TO or (cur == 'SGD' and hi >= 1500)   # Singapore posts pay per month; "£500": a day, a week? don't filter on a guess
            assumed = not sure
    if period == 'month' and hi < (50 if cur in ('KWD', 'BHD', 'OMR', 'JOD') else 100):
        return None
    # a lone "$" is certain only where the post names one country that uses a dollar
    guessed = cur in (*_DOLLARS.values(), 'USD') and country not in (*_DOLLARS, 'united states') and \
        any(bare for *_, bare in cur_at)
    sure = sure and not guessed
    f = TO_MONTH[period]
    open_top = bool((len(best) == 1 and (_OPEN_BEFORE.search(re.sub(r'\s+$', '', plain[prv:start])) or _OPEN_AFTER.search(plain[end:]))) or
                    _PART_PAY.search(t))
    if re.match(r'\s*\+(?!\s*\w)', plain[end:]):
        open_top = True
    return {'text': str(text).strip(), 'currency': cur, 'period': period, 'min': lo, 'max': hi,
            'monthly_min': round(lo * f), 'monthly_max': round(hi * f), '_monthly': hi * f,
            'period_assumed': assumed, 'currency_assumed': guessed, 'open_top': open_top, 'sure': sure}


def _salary_monthly(text, country=None):
    """(highest amount per month, currency code) from a salary string, or (None, None)."""
    s = parse_salary(text, country)
    return (s['_monthly'], s['currency']) if s else (None, None)


def job_country(j):
    """The one country a job's location names, or None."""
    cs = places.resolve(j.get('location')).countries
    return next(iter(cs)) if len(cs) == 1 else None


# ------------------------------------------------------------------------------------------------ location rules
def is_remote(j):
    return (j.get('work_mode') or '').lower() == 'remote' or \
        ((j.get('work_mode') or '').lower() not in ('onsite', 'hybrid') and bool(re.search(r'\bremote\b', j.get('location') or '', re.I)))


def home_country(p):
    cand = p.get('candidate') or {}
    for v in (cand.get('country'), cand.get('base_city')):
        cs = places.resolve(v).countries if v else ()
        if len(cs) == 1:
            return next(iter(cs))
    return None


def onsite_ok(loc, allowed):
    """Is a workplace one of the places the user accepts? None = the post does not say clearly enough to rule it out."""
    here = places.resolve(loc)
    if not here.text:
        return None
    whole, partly = set(), set()                  # countries accepted as a whole / countries with one accepted city
    for a in allowed:
        pl = places.resolve(a)
        is_country = len(pl.named) == 1 and places.countries(a) == set(pl.named) and not pl.cities
        (whole if is_country else partly).update(pl.countries)
        if phrase_rx(str(a)).search(str(loc)) and (is_country or not here.named or not pl.countries or here.named & pl.countries):
            return True
        if pl.cities & here.cities or (is_country and here.countries & pl.countries):
            return True
    if here.countries:
        # the post names only the country of an accepted city ("United Arab Emirates" when you accept Dubai)
        country_only = here.named and not here.cities and len(places.countries(here.text)) == 1 and \
            places.resolve(here.text).text in {places.fold(x) for c in here.named for x in places.names_of(c)}
        return None if country_only and here.named & partly else False
    if here.regions or here.worldwide:
        return None if any(places.covers(here, c) for c in whole | partly) else False
    return None if whole else False               # an unknown town: likely inside the country you searched


def remote_check(j, p):
    """None = fine; 'unclear' = the post does not say where it hires; else a reason to filter."""
    L, loc, desc = p.get('locations') or {}, j.get('location') or '', j.get('description') or ''
    text = '\n'.join(str(j.get(k) or '') for k in ('title', 'location', 'description'))
    markers = [str(x) for x in L.get('remote_allowed_markers') or []]
    onsite = [str(x) for x in L.get('onsite_hybrid_allowed') or []]
    if not markers:
        return 'remote jobs are switched off in your settings (no places you can work remotely from)'
    if (x := _first_phrase(text, L.get('remote_blocking_markers'))):
        return f'remote, but not open to you (the post says "{x}")'
    here, home = places.resolve(loc), home_country(p)
    if (m := re.search(r"(?:^|[(\[\-–|,:])\s*(?:remote\s*[-–,:]?\s*)?([a-z][a-z .,/&]{1,40}?)\s+only\b", j.get('title') or '', re.I)):
        pl = places.resolve(m.group(1))            # "Product Manager (Ukraine only)"
        if (pl.countries or pl.regions) and home and not places.covers(pl, home):
            return f'remote, but only for people in other places ({m.group(1).strip()})'
    if here.text or here.worldwide:
        if any(phrase_rx(x).search(loc) for x in markers) or onsite_ok(loc, onsite):
            return None
        mine = {home} if home else set()
        for x in markers:
            mine |= places.resolve(x).named
        if any(c in here.countries or any(c in places.group(r) for r in here.regions) for c in mine):
            return None
        world = any(places.resolve(x).worldwide for x in markers)
        if here.worldwide and (world or not here.countries):
            return None if world else 'unclear'
        if here.countries or here.regions:
            where = re.sub(r'(?i)^\s*remote\s*[:\-–,]?\s*', '', loc).strip(' ()') or loc
            return f'remote, but only for people in other places ({where})'
    if _first_phrase(desc, L.get('remote_description_markers')) or \
            any(phrase_rx(x).search(desc) for x in L.get('remote_description_markers') or []):
        return None
    if home and home != 'united states' and re.search(r'\b401\s?\(?k\)?|\bW-?2\b(?!\w)|\bUS\s+work\s+authori[sz]ation', desc):
        return 'remote, but looks limited to the United States (the post offers US-only benefits and names no other place)'
    return 'unclear'


def unclear_place(j, prof=None):
    """A short note when the post passed the location rules only because it does not say enough, else None."""
    p = prof or profile()
    if is_remote(j):
        return 'remote: the post does not say which countries it hires from' if remote_check(j, p) == 'unclear' else None
    if onsite_ok(j.get('location'), (p.get('locations') or {}).get('onsite_hybrid_allowed') or []) is None:
        return 'the post does not say clearly where the job is'
    return None


def _nationality_phrase(phrase):
    """Countries a reject phrase like "kuwaiti nationals only", "sc/pr only" or "saudization" is about, else empty."""
    low = phrase.lower()
    if (m := re.search(r'\b(kuwaiti|saudi|emirati|omani|qatari|bahraini)[sz]ation\b', low)):
        return places.countries(m.group(1))
    if not re.search(r'\bnational|\bcitizen|\bonly\b|\bcandidates\b', low):
        return set()
    people = {d for c in places.all_countries() for d in places.demonyms(c)}
    words = re.findall(r'[a-z.]+', low)
    if re.match(r'sc\b|sc/pr', low):
        return {'singapore'}
    if not (set(words) | {' '.join(x) for x in zip(words, words[1:])}) & people:
        return set()
    if re.search(r'\bnational|\bcitizen|\bcandidates\b', low) or any(w.endswith('s') and w in people and w not in ('us',) for w in words) \
            or {'kuwaiti', 'saudi', 'emirati', 'omani', 'qatari', 'bahraini', 'singaporean'} & set(words):
        return places.countries(low)
    return set()


def reject_phrase(j, p):
    """Reason when one of the user's hard_reject_phrases is stated in the posting, else None. Phrases about nationality
    ("kuwaiti nationals only") go through the nationality check, so they never drop a job you are eligible for."""
    text = '\n'.join(str(j.get(k) or '') for k in ('title', 'location', 'description', 'salary_text'))
    nat = None
    for x in p.get('hard_reject_phrases') or []:
        x = str(x)
        if not x.strip() or not phrase_rx(x).search(text):
            continue
        if (who := _nationality_phrase(x)):
            from features import nationalization
            nat = nat or nationalization.evaluate(j, p)
            mine, _ = nationalization.candidate_nationality(p)
            if nat['filter']:
                return nat['filter']
            if mine and {nationalization.place_key(k) for k in mine} & who:
                continue
            if nat['nat_status'] == 'unknown' or (re.search(r'\bonly\b|nationality', x.lower()) and find_phrase(text, x) and
                                                  nat['nat_status'] not in ('eligible', 'soft')):
                return nationalization.reason(who, None)
            continue
        if find_phrase(text, x):
            return f'has a phrase on your reject list ({x})'
    return None


def posting_age(j, p):
    """(days, limit in days). A job found in a first or catch-up search (features/lookback.py) is measured against that search's
    window, at the moment it was found; any other job against max_posting_age_days, now. ValueError for an unreadable date."""
    def when(s):
        return dt.datetime.fromisoformat(str(s).replace('Z', '+00:00')).astimezone(dt.timezone.utc)
    limit, at = p['thresholds']['max_posting_age_days'], dt.datetime.now(dt.timezone.utc)
    back = j.get('lookback_days') or 0
    if back > limit:
        limit = back
        if j.get('found_at'):
            at = when(j['found_at'])
    return int((at - when(j['posted_at'])).total_seconds() // 86400), limit


def hard_filter(j, prof=None, c=None):
    """Return None if the job passes, else a short reason an ordinary reader understands. The part before " (" is the
    group shown in the statistics."""
    p = prof or profile()
    if (x := title_excluded(j.get('title'), p)):
        return f'job title is on your skip list ({x})'
    if any(db.norm_company(j['company']) == db.norm_company(b) for b in p.get('blacklist_companies') or []):
        return 'blacklisted company'
    if (why := reject_phrase(j, p)):
        return why
    remote = is_remote(j)
    if remote:
        why = remote_check(j, p)
        if why and why != 'unclear':
            return why
    elif onsite_ok(j.get('location'), p['locations'].get('onsite_hybrid_allowed') or []) is False:
        return f'workplace is outside the places you accept ({j.get("location")})'
    s = parse_salary(j.get('salary_text'), job_country(j))
    if s and s['sure'] and not s['open_top']:
        floor = (p.get('salary_floor') or {}).get('remote' if remote else 'onsite') or {}
        if (floor.get('currency') or '').upper() == s['currency'] and s['_monthly'] < float(floor.get('monthly') or 0):
            return (f"salary is below your minimum (at most about {round(s['_monthly']):,} {s['currency']} a month; "
                    f"you asked for {float(floor['monthly']):,.0f})")
    if j.get('posted_at'):
        try:
            age, limit = posting_age(j, p)
            if age > limit:
                return f"posted too long ago ({int(age)} days; your limit is {limit})"
        except ValueError:
            pass
    return company_cap(j, p, c) if c is not None else None


def reason_group(reason):
    """The short name a filter reason is counted under: "not eligible: needs PMP ..." -> "not eligible"."""
    r = (reason or 'other').split(' (')[0]
    return r.split(':')[0] if r.startswith(('possible scam', 'not eligible', 'nationals only')) else r


def company_cap(j, p, c):
    n = company_count(c, j['company'], p['caps']['per_company_days'])
    if n >= p['caps']['per_company_max']:
        return f'you already applied to this company ({n} times in {p["caps"]["per_company_days"]} days, your limit)'
    return None


def company_count(c, company, days):
    since = (dt.datetime.now().astimezone() - dt.timedelta(days=days)).isoformat()
    rows = c.execute("SELECT company FROM jobs WHERE status='applied' AND applied_at>=?", (since,)).fetchall()
    if db.unnamed_company(company):      # "Confidential" is many different employers
        return 0
    k = db.norm_company(company)
    return sum(1 for r in rows if db.norm_company(r[0]) == k)


def platform_group(platform):
    return 'remote_board' if platform in ('remotive', 'remoteok', 'himalayas', 'wwr') else \
           'direct' if platform in ('greenhouse', 'lever', 'ashby', 'direct') else platform


def today_counts(c):
    start = dt.datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
    rows = c.execute("SELECT platform FROM jobs WHERE status IN ('applied','applying') AND COALESCE(applied_at,updated_at)>=?", (start,)).fetchall()
    out = {}
    for r in rows:
        g = platform_group(r[0]); out[g] = out.get(g, 0) + 1
    return sum(out.values()), out


def gate(c, jid, prof=None):
    """Checks before a submit. Returns (ok, reasons). On ok, marks the job 'applying'."""
    p = prof or profile()
    j = db.get(c, jid)
    why = []
    if j['status'] not in ('tailored', 'queued'):
        why.append(f"status is {j['status']}, expected tailored/queued")
    if (j['fit_score'] or 0) < p['thresholds']['shortlist_fit']:
        why.append(f"fit {j['fit_score']} < {p['thresholds']['shortlist_fit']}")
    if not j['resume_path'] or not (paths.home() / j['resume_path']).exists():
        why.append('no tailored resume')
    tc = db.job_dir(jid) / 'truthcheck.json'
    if not tc.exists() or not json.loads(tc.read_text()).get('ok'):
        why.append('truth check missing or failed')
    if j['ats_after'] is None or j['ats_after'] < p['thresholds']['min_ats_after']:
        why.append(f"ATS after {j['ats_after']} < {p['thresholds']['min_ats_after']}")
    total, per = today_counts(c)
    if total >= p['caps']['per_day_total']:
        why.append(f'daily cap reached ({total})')
    g = platform_group(j['platform'])
    lim = p['caps']['per_platform_per_day'].get(g, 5)
    if per.get(g, 0) >= lim:
        why.append(f'{g} cap reached ({per.get(g, 0)}/{lim})')
    # a job the user added by hand is not held to their own search filters, only to the company limit
    if (r := company_cap(j, p, c) if j.get('source') == 'manual' else hard_filter(j, p, c)):
        why.append(r)
    import features   # feature checks, e.g. platform health / trust ramp (features/apply_safety.py)
    why += [r for m in features.modules() if hasattr(m, 'gate_check') for r in (m.gate_check(c, j, p) or [])]
    if why:
        return False, why
    db.set_fields(c, jid, status='applying', status_reason='gate passed')
    return True, []


def freshness(posted_at=None, found_at=None, now=None):
    """(posted_hours, apply_by, basis). Age from posted_at, else found_at. apply_by = posting time + 48 h: about half of
    a posting's applications arrive in its first two days and recruiters often read early applicants first. A job found late
    gets 24 h from when it was found."""
    basis = 'posted_at'
    d = None
    for v, b in ((posted_at, 'posted_at'), (found_at, 'found_at')):
        try:
            d = dt.datetime.fromisoformat(str(v).strip().replace('Z', '+00:00')) if v else None
        except ValueError:
            d = None
        if d:
            basis = b
            break
    if d is None:
        return None, None, None
    if d.tzinfo is None:
        d = d.astimezone()
    n = now or dt.datetime.now().astimezone()
    by = d + dt.timedelta(hours=48)
    if basis == 'posted_at' and found_at:      # found later than that (a first or catch-up search): a day from when it was found
        try:
            f = dt.datetime.fromisoformat(str(found_at).strip().replace('Z', '+00:00'))
            by = max(by, (f if f.tzinfo else f.astimezone()) + dt.timedelta(hours=24))
        except ValueError:
            pass
    return round(max((n - d).total_seconds() / 3600, 0.0), 1), by.isoformat(timespec='minutes'), basis


QUEUE_FRESH_PER_HOUR = 0.25   # rank points lost per hour since posting (6 per day)
QUEUE_FRESH_CAP_H = 96        # older than 4 days: no further penalty


def queue_order(rows, prof=None):
    """Shared apply-queue order (jh.py queue and the dashboard's /api/queue).
    Jobs the user approved come first; within each group, highest rank first:
        rank = fit - 3 * (family priority - 1) - 0.25 * min(hours since posting, 96) - (5 if risk is medium)
    Adds posted_hours, apply_by (posting + 48 h), age_basis and rank to every row; columns the caller did not select
    (status, approved_at, posted_at, found_at, family, risk, eligibility) are read from the database."""
    rows = [dict(r) for r in rows]
    need = ('status', 'approved_at', 'posted_at', 'found_at', 'fit_score', 'family', 'risk', 'eligibility')
    missing = [r['id'] for r in rows if any(k not in r for k in need)]
    if missing:
        have = {}
        c = db.connect()
        try:
            for i in range(0, len(missing), 500):
                part = missing[i:i + 500]
                for x in c.execute(f"SELECT * FROM jobs WHERE id IN ({','.join('?' * len(part))})", part):
                    have[x['id']] = dict(x)
        finally:
            c.close()
        for r in rows:
            extra = have.get(r['id'], {})
            for k in need:
                r.setdefault(k, extra.get(k))
    try:
        p = prof or profile()
    except Exception:
        p = {}
    prio = {f['key']: f.get('priority', 5) for f in p.get('role_families') or []}
    for r in rows:
        r['posted_hours'], r['apply_by'], r['age_basis'] = freshness(r.get('posted_at'), r.get('found_at'))
        r['rank'] = round((r.get('fit_score') or 0) - 3 * (prio.get(r.get('family'), 5) - 1)
                          - QUEUE_FRESH_PER_HOUR * min(r['posted_hours'] or 0, QUEUE_FRESH_CAP_H)
                          - (5 if r.get('risk') == 'medium' else 0), 1)
    approved = lambda r: bool(r.get('approved_at')) or r.get('status') == 'queued'   # noqa: E731
    return sorted(rows, key=lambda r: (not approved(r), -r['rank'],
                                       r['posted_hours'] if r['posted_hours'] is not None else 1e9, str(r['id'])))
