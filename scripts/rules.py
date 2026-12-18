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
              ('AUD', r'\baud\b|(?<![a-z])a\$|au\$'), ('SGD', r'\bsgd\b|(?<![a-z])s\$|sg\$'), ('USD', r'usd|\$|dollar')]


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
    import features   # feature checks, e.g. platform health / trust ramp (features/apply_safety.py)
    why += [r for m in features.modules() if hasattr(m, 'gate_check') for r in (m.gate_check(c, j, p) or [])]
    if why:
        return False, why
    db.set_fields(c, jid, status='applying', status_reason='gate passed')
    return True, []


def freshness(posted_at=None, found_at=None, now=None):
    """(posted_hours, apply_by, basis). Age from posted_at, else found_at. apply_by = posting time + 48 h: about half of
    a posting's applications arrive in its first two days and recruiters often read early applicants first."""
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
    return round(max((n - d).total_seconds() / 3600, 0.0), 1), (d + dt.timedelta(hours=48)).isoformat(timespec='minutes'), basis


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
