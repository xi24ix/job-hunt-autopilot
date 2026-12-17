"""Deterministic rules: hard filters before scoring, and the gate before every submit."""
import json, re, datetime as dt
from pathlib import Path
import yaml
import db

import paths


def profile():
    return yaml.safe_load(paths.f('profile.yaml').read_text())


def _has_any(text, phrases):
    t = (text or '').lower()
    return next((p for p in phrases if p in t), None)


CURRENCIES = [('KWD', r'kwd|\bkd\b|kuwaiti dinar'), ('AED', r'aed|dirham'), ('QAR', r'qar|qatari'), ('OMR', r'omr|omani'),
              ('SAR', r'\bsar\b|saudi|riyal'), ('BHD', r'bhd|\bbd\b|bahraini'), ('EUR', r'eur|€'), ('GBP', r'gbp|£'), ('INR', r'inr|₹|rupee'),
              ('USD', r'usd|\$|dollar')]


def _salary_monthly(text):
    """Return (highest amount per month, currency code) from a salary string, or (None, None)."""
    if not text:
        return None, None
    t = text.lower().replace(',', '')
    cur = next((code for code, pat in CURRENCIES if re.search(pat, t)), None)
    nums = [float(n) * (1000 if k else 1) for n, k in re.findall(r'(\d+(?:\.\d+)?)\s*(k)?\b', t)]
    nums = [n for n in nums if n >= 100]
    if not nums or not cur:
        return None, None
    amt = max(nums)
    if re.search(r'year|annual|annum|/yr|p\.a', t):
        amt /= 12
    elif re.search(r'hour|/hr', t):
        amt *= 160
    return amt, cur


def hard_filter(j, prof=None, c=None):
    """Return None if the job passes, else a short reason."""
    p = prof or profile()
    title = (j.get('title') or '').lower()
    blob = ' '.join(str(j.get(k) or '') for k in ('title', 'location', 'description', 'salary_text')).lower()
    if (x := _has_any(title, p.get('title_exclude') or [])):
        return f'title excluded ({x})'
    if any(db.norm_company(j['company']) == db.norm_company(b) for b in p.get('blacklist_companies') or []):
        return 'blacklisted company'
    if (x := _has_any(blob, p.get('hard_reject_phrases') or [])):
        return f'hard reject ({x})'
    loc = (j.get('location') or '').lower()
    mode = j.get('work_mode') or 'unknown'
    places = [a.lower() for a in p['locations']['onsite_hybrid_allowed']]
    if mode == 'remote' or ('remote' in loc and not any(a in loc for a in places)):
        if (x := _has_any(blob, p['locations']['remote_blocking_markers'])):
            return f'remote but restricted ({x})'
        L = p['locations']
        where = re.sub(r'\b(remote|fully|hybrid|onsite|on-site|work from home)\b|[:()\-/,|]', ' ', loc).strip()
        if where:   # location names places: one of them must be allowed
            if not _has_any(loc, L['remote_allowed_markers']):
                return f'remote, but only for {j.get("location")}'
        elif not _has_any((j.get('description') or '')[:6000].lower(), L.get('remote_description_markers', [])):
            return 'remote eligibility unclear (no worldwide/EMEA/MENA/GCC marker)'
    elif not any(a in loc for a in places):
        return f'onsite/hybrid outside allowed places ({j.get("location")})'
    amt, cur = _salary_monthly(j.get('salary_text'))
    if amt:
        is_remote = mode == 'remote' or 'remote' in loc
        floor = (p.get('salary_floor') or {}).get('remote' if is_remote else 'onsite') or {}
        if floor.get('currency', '').upper() == cur and amt < float(floor.get('monthly', 0)):
            return f'salary below floor ({round(amt)} {cur}/month)'
    if j.get('posted_at'):
        try:
            age = (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(j['posted_at'].replace('Z', '+00:00')).astimezone(dt.timezone.utc)).days
            if age > p['thresholds']['max_posting_age_days']:
                return f'posting too old ({age} days)'
        except ValueError:
            pass
    if c is not None:
        n = company_count(c, j['company'], p['caps']['per_company_days'])
        if n >= p['caps']['per_company_max']:
            return f'company cap reached ({n} in {p["caps"]["per_company_days"]} days)'
    return None


def company_count(c, company, days):
    since = (dt.datetime.now().astimezone() - dt.timedelta(days=days)).isoformat()
    rows = c.execute("SELECT company FROM jobs WHERE status='applied' AND applied_at>=?", (since,)).fetchall()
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
    if (r := hard_filter(j, p, c)):
        why.append(r)
    if why:
        return False, why
    db.set_fields(c, jid, status='applying', status_reason='gate passed')
    return True, []
