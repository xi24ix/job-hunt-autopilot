"""Collect fresh remote jobs from public job-board APIs (no login, no scraping of logged-in sites).

Sources: Remotive API, RemoteOK API, Himalayas API, We Work Remotely RSS.
Keeps postings from the last `days` days whose title matches a remote role-family query.
Prints a JSON list of jobs in the shape `jh.py add` expects.
"""
import json, re, sys, time, html, urllib.request, urllib.parse, datetime as dt
import xml.etree.ElementTree as ET
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import rules

UA = {'User-Agent': 'job-hunt-autopilot/0.1 (personal job search; +https://github.com/xi24ix/job-hunt-autopilot)'}


def get(url, timeout=30):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode('utf-8', 'replace')


def strip_html(s):
    s = re.sub(r'<(br|p|li|/li|/p|h\d)[^>]*>', '\n', s or '', flags=re.I)
    return html.unescape(re.sub(r'<[^>]+>', ' ', s)).strip()


def title_terms(prof):
    fams = {f['key']: f for f in prof['role_families']}
    terms = set()
    for k in prof['remote_families']:
        for q in fams[k]['queries']:
            terms.add(q.lower())
    return sorted(terms)


def matches(title, terms):
    t = title.lower()
    return any(all(w in t for w in q.split()) for q in terms)


def recent(ts, days):
    try:
        d = dt.datetime.fromisoformat(str(ts).replace('Z', '+00:00')) if not str(ts).isdigit() else \
            dt.datetime.fromtimestamp(int(ts), dt.timezone.utc)
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        return (dt.datetime.now(dt.timezone.utc) - d).days < days, d.isoformat()
    except Exception:
        return True, None


def remotive(terms, days):
    out = []
    for q in ['ai', 'product', 'design', 'machine learning', 'full stack']:
        data = json.loads(get('https://remotive.com/api/remote-jobs?' + urllib.parse.urlencode({'search': q, 'limit': 100})))
        for j in data.get('jobs', []):
            ok, ts = recent(j.get('publication_date'), days)
            if ok and matches(j['title'], terms):
                out.append(dict(platform='remotive', native_id=str(j['id']), url=j['url'], apply_url=j['url'], apply_type='external',
                                title=j['title'], company=j['company_name'], location=f"Remote: {j.get('candidate_required_location') or ''}",
                                work_mode='remote', posted_at=ts, salary_text=j.get('salary') or None,
                                description=strip_html(j.get('description'))[:12000]))
        time.sleep(2)
    return out


def remoteok(terms, days):
    out = []
    data = json.loads(get('https://remoteok.com/api'))
    for j in data[1:]:
        ok, ts = recent(j.get('date') or j.get('epoch'), days)
        if ok and matches(j.get('position', ''), terms):
            sal = f"USD {j['salary_min']}-{j['salary_max']} per year" if j.get('salary_max') else None
            out.append(dict(platform='remoteok', native_id=str(j['id']), url=j['url'], apply_url=j.get('apply_url') or j['url'],
                            apply_type='external', title=j['position'], company=j['company'],
                            location=f"Remote: {j.get('location') or ''}", work_mode='remote', posted_at=ts, salary_text=sal,
                            description=strip_html(j.get('description'))[:12000]))
    return out


def himalayas(terms, days):
    out = []
    for off in (0, 20, 40, 60, 80):
        data = json.loads(get(f'https://himalayas.app/jobs/api?limit=20&offset={off}'))
        for j in data.get('jobs', []):
            ok, ts = recent(j.get('pubDate'), days)
            if ok and matches(j.get('title', ''), terms):
                locs = ', '.join(j.get('locationRestrictions') or []) or 'Worldwide'
                sal = f"{j.get('currency') or 'USD'} {j['minSalary']}-{j['maxSalary']} per year" if j.get('maxSalary') else None
                out.append(dict(platform='himalayas', native_id=str(j.get('guid') or j.get('applicationLink')),
                                url=j.get('applicationLink') or j.get('guid'), apply_url=j.get('applicationLink'), apply_type='external',
                                title=j['title'], company=j.get('companyName') or '?', location=f'Remote: {locs}', work_mode='remote',
                                posted_at=ts, salary_text=sal, description=strip_html(j.get('description') or j.get('excerpt'))[:12000]))
        time.sleep(2)
    return out


def wwr(terms, days):
    out = []
    for cat in ('remote-product-jobs', 'remote-design-jobs', 'remote-full-stack-programming-jobs', 'remote-management-and-finance-jobs'):
        root = ET.fromstring(get(f'https://weworkremotely.com/categories/{cat}.rss'))
        for it in root.iter('item'):
            t = it.findtext('title') or ''
            company, _, title = t.partition(': ')
            ok, ts = recent(_rfc822(it.findtext('pubDate')), days)
            if ok and matches(title or t, terms):
                link = it.findtext('link')
                out.append(dict(platform='wwr', native_id=link.rstrip('/').split('/')[-1], url=link, apply_url=link,
                                apply_type='external', title=title or t, company=company or '?',
                                location=f"Remote: {it.findtext('region') or ''}", work_mode='remote', posted_at=ts,
                                description=strip_html(it.findtext('description'))[:12000]))
        time.sleep(2)
    return out


def _rfc822(s):
    from email.utils import parsedate_to_datetime
    try:
        return parsedate_to_datetime(s).isoformat()
    except Exception:
        return None


def collect(days=2):
    prof = rules.profile()
    terms = title_terms(prof)
    jobs, errors = [], {}
    for name, fn in (('remotive', remotive), ('remoteok', remoteok), ('himalayas', himalayas), ('wwr', wwr)):
        try:
            got = fn(terms, days)
            jobs += got
        except Exception as ex:
            errors[name] = f'{type(ex).__name__}: {ex}'
    return jobs, errors


if __name__ == '__main__':
    days = int(sys.argv[1]) if len(sys.argv) > 1 else 2
    jobs, errors = collect(days)
    print(json.dumps({'jobs': jobs, 'errors': errors}, ensure_ascii=False))
