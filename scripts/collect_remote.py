"""Collect fresh remote jobs from public job-board APIs (no login, no scraping of logged-in sites).

Sources: Remotive API, RemoteOK API, Himalayas search API, We Work Remotely RSS.
Keeps postings from the last `days` days whose title matches a query of the user's remote role families (profile.yaml:
remote_families -> role_families.queries). The place each board says it hires from goes into `location`.
A source that fails keeps what it had found so far and is reported in `errors`; the others go on.
Prints a JSON list of jobs in the shape `jh.py add` expects.
"""
import functools, json, re, ssl, sys, time, html, urllib.error, urllib.request, urllib.parse, datetime as dt
import xml.etree.ElementTree as ET
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import places, rules

PAUSE = 2            # seconds between two requests to the same site
MAX_QUERIES = 12     # Himalayas searches per run
CA_FILES = ('/etc/ssl/cert.pem', '/etc/ssl/certs/ca-certificates.crt', '/etc/pki/tls/certs/ca-bundle.crt')

UA = {'User-Agent': 'job-hunt-autopilot/0.1 (personal job search; +https://github.com/xi24ix/job-hunt-autopilot)'}


@functools.lru_cache(maxsize=1)
def _tls():
    """Certificate checks are always on. Python from python.org on a Mac has no list of trusted certificates until a
    separate installer step is run, so every site fails; use the system's own list then."""
    ctx = ssl.create_default_context()
    if not ctx.cert_store_stats().get('x509_ca'):
        try:
            import certifi
            files = (certifi.where(),)
        except ImportError:
            files = CA_FILES
        f = next((x for x in files if Path(x).exists()), None)
        if f:
            ctx.load_verify_locations(f)
    return ctx


def get(url, timeout=30):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout, context=_tls()) as r:
        return r.read().decode('utf-8', 'replace')


def strip_html(s):
    s = s or ''
    def twice(m):                                         # RemoteOK sends some text encoded twice ("â\x80\x93" for a dash)
        try:
            return m.group(0).encode('latin-1').decode('utf-8')
        except UnicodeError:
            return m.group(0)
    s = re.sub('[\xc2-\xf4][\x80-\xbf]{1,3}', twice, s)
    s = re.sub('\xc2(?=[ \\n<])', '', s)
    s = re.sub(r'<(script|style)\b.*?</\1>', ' ', s, flags=re.I | re.S)
    s = re.sub(r'<li[^>]*>', '\n- ', s, flags=re.I)
    s = re.sub(r'<(br|p|div|tr|/li|/p|/div|/?ul|/?ol|/?h\d)\b[^>]*>', '\n', s, flags=re.I)
    s = html.unescape(re.sub(r'<[^>]+>', ' ', s)).replace('\xa0', ' ')
    return re.sub(r'\n\s*\n+', '\n\n', re.sub(r'[ \t]+', ' ', s)).strip()


def title_terms(prof):
    """Queries of the remote role families, in priority order, without repeats."""
    fams = {f.get('key'): f for f in prof.get('role_families') or []}
    terms = []
    for f in sorted((fams[k] for k in prof.get('remote_families') or [] if k in fams), key=lambda f: f.get('priority') or 9):
        for q in f.get('queries') or []:
            if str(q).strip() and str(q).lower() not in terms:
                terms.append(str(q).lower())
    return terms


_STEM = {'management': 'manager', 'mgr': 'manager', 'managers': 'manager', 'engineering': 'engineer', 'engineers': 'engineer', 'designer': 'design',
         'designers': 'design', 'developers': 'developer', 'fullstack': 'full stack', 'frontend': 'front end', 'backend': 'back end',
         'sr': 'senior', 'jr': 'junior'}


def _words(s):
    ws = re.findall(r'[^\W_]+(?:[+#]+)?', str(s).lower())
    return {x for w in ws for x in _STEM.get(w, w).split()}


def matches(title, terms):
    """Every word of one query is a whole word of the title ("ai" is not in "Maintenance"; "product manager" finds
    "Head of Product Management")."""
    t = _words(title)
    return any(_words(q) <= t for q in terms)


def _place(names, home=None):
    """'Remote: ...' for a list of countries; a long list is shortened but keeps the user's own country."""
    names = [n for n in names if n]
    if len(names) > 8:
        mine = [n for n in names if home and places.countries(n) == {home}]
        names = (mine or names[:3]) + [f'{len(names) - len(mine or names[:3])} other countries']
    return 'Remote: ' + (', '.join(names) or 'Worldwide')


def recent(ts, days):
    try:
        d = dt.datetime.fromisoformat(str(ts).replace('Z', '+00:00')) if not str(ts).isdigit() else \
            dt.datetime.fromtimestamp(int(ts), dt.timezone.utc)
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        return dt.datetime.now(dt.timezone.utc) - d < dt.timedelta(days=days), d.isoformat()
    except (ValueError, OverflowError, OSError):
        return True, None


def _job(platform, jid, url, title, company, location, posted, desc, salary=None, apply_url=None):
    return dict(platform=platform, native_id=str(jid), url=url, apply_url=apply_url or url, apply_type='external', title=title.strip(),
                company=(company or '').strip() or '?', location=location, work_mode='remote', posted_at=posted, salary_text=salary,
                description=strip_html(desc)[:12000])


def remotive(terms, days, home=None):
    # one request returns every current job; the site asks for few requests a day
    for j in json.loads(get('https://remotive.com/api/remote-jobs')).get('jobs', []):
        ok, ts = recent(j.get('publication_date'), days)
        if ok and matches(j.get('title') or '', terms):
            yield _job('remotive', j['id'], j['url'], j['title'], j.get('company_name'),
                       f"Remote: {j.get('candidate_required_location') or ''}", ts, j.get('description'), j.get('salary') or None)


def remoteok(terms, days, home=None):
    for j in json.loads(get('https://remoteok.com/api')):
        if not j.get('id') or not j.get('position'):          # the first entry is the terms of use
            continue
        ok, ts = recent(j.get('date') or j.get('epoch'), days)
        if ok and matches(j['position'], terms):
            hi, lo = j.get('salary_max') or 0, j.get('salary_min') or 0
            yield _job('remoteok', j['id'], j['url'], strip_html(j['position']), strip_html(j.get('company')),
                       f"Remote: {strip_html(j.get('location'))}", ts, j.get('description'),
                       f'USD {lo or hi}-{hi} per year' if hi else None, j.get('apply_url'))


_HIM_PERIOD = {'annual': 'year', 'yearly': 'year', 'monthly': 'month', 'weekly': 'week', 'daily': 'day', 'hourly': 'hour'}


def himalayas(terms, days, home=None):
    seen = set()
    for n, q in enumerate(terms[:MAX_QUERIES]):
        if n:
            time.sleep(PAUSE)
        data = json.loads(get('https://himalayas.app/jobs/api/search?' + urllib.parse.urlencode({'q': q, 'sort': 'recent'})))
        for j in data.get('jobs', []):
            ok, ts = recent(j.get('pubDate'), days)
            link = j.get('guid') or j.get('applicationLink')
            if not ok or not link or link in seen or not matches(j.get('title') or '', terms):
                continue
            seen.add(link)
            hi, lo = j.get('maxSalary'), j.get('minSalary')
            per = _HIM_PERIOD.get(str(j.get('salaryPeriod') or 'annual').lower())
            sal = f"{j['currency']} {lo or hi}-{hi}" + (f' per {per}' if per else '') if hi and j.get('currency') else None
            yield _job('himalayas', link, link, j['title'], j.get('companyName'), _place(j.get('locationRestrictions') or [], home),
                       ts, j.get('description') or j.get('excerpt'), sal, j.get('applicationLink'))


WWR = 'https://weworkremotely.com/'
WWR_CATEGORIES = {'Product': 'remote-product-jobs', 'Design': 'remote-design-jobs', 'Full-Stack Programming': 'remote-full-stack-programming-jobs',
                  'Front-End Programming': 'remote-front-end-programming-jobs', 'Back-End Programming': 'remote-back-end-programming-jobs',
                  'DevOps and Sysadmin': 'remote-devops-sysadmin-jobs', 'Management and Finance': 'remote-management-and-finance-jobs',
                  'Customer Support': 'remote-customer-support-jobs', 'Sales and Marketing': 'remote-sales-and-marketing-jobs',
                  'All Other Remote': 'all-other-remote-jobs'}


def stated_place(text):
    """Where a post really hires, from its first lines: "Headquarters: Remote - US", "Headquarters: New York; Remote, US" or
    "Location: Remote, USA". '' when they give no place for remote work (a plain headquarters city says nothing about it)."""
    for m in re.finditer(r'^\s*(?:headquarters|location)\s*:\s*(.{2,200})$', strip_html(text or '')[:600], re.I | re.M):
        parts = [x for x in re.split(r'[;|]', m.group(1)) if re.search(r'\bremote\b', x, re.I)]
        place = ', '.join(p for p in (re.sub(r'\s+', ' ', re.sub(r'^.*?\bor\s+remote\s+(?:with)?in\b|\bremote\b|/hybrid|[()]', ' ', x, flags=re.I)).strip(' -–—,:')
                                      for x in parts) if len(re.findall(r'[^\W\d_]', p)) > 1)
        if place:
            return place
    return ''


def wwr(terms, days, home=None):
    """The main feed has the newest 10 jobs of every category. A category's own feed is read only when all of its 10 are
    inside the time window (there may be more)."""
    seen, per = set(), {}

    def read(url):
        for it in ET.fromstring(get(url)).iter('item'):
            link = (it.findtext('link') or '').split('?')[0]
            ok, ts = recent(_rfc822(it.findtext('pubDate')), days)
            n = per.setdefault(it.findtext('category') or '', [0, 0])
            n[0] += 1; n[1] += ok
            t = it.findtext('title') or ''
            company, _, title = t.partition(': ')
            if not ok or not link or link in seen or not matches(title or t, terms):
                continue
            seen.add(link)
            # <region> is often "Anywhere in the World" while <country> lists the only countries accepted
            countries = [re.sub(r'^\W+|\s*\(.*?\)', '', x).strip() for x in re.split(r',\s*(?:and\s+)?|\sand\s(?=[^\w\s])', it.findtext('country') or '')]
            loc = _place(countries, home) if any(countries) else \
                f"Remote: {stated_place(it.findtext('description')) or it.findtext('region') or ''}"
            yield _job('wwr', link.rstrip('/').split('/')[-1], link, title or t, company if title else '', loc, ts, it.findtext('description'))
    yield from read(WWR + 'remote-jobs.rss')
    for cat, (n, fresh) in list(per.items()):
        if n and fresh == n and cat in WWR_CATEGORIES:
            time.sleep(PAUSE)
            yield from read(f'{WWR}categories/{WWR_CATEGORIES[cat]}.rss')


def _rfc822(s):
    from email.utils import parsedate_to_datetime
    try:
        return parsedate_to_datetime(s).isoformat()
    except Exception:
        return None


def _why(ex):
    if isinstance(ex, urllib.error.HTTPError):
        return f'the site answered with error {ex.code}' + (' (too many requests: try again later)' if ex.code == 429 else '')
    if isinstance(ex, (urllib.error.URLError, TimeoutError, ConnectionError)):
        r = getattr(ex, 'reason', ex)
        if 'CERTIFICATE_VERIFY_FAILED' in str(r):
            return 'Python has no list of trusted certificates. Run: python3 -m pip install certifi'
        return f'could not connect ({r})'
    if isinstance(ex, (ValueError, KeyError, TypeError, ET.ParseError)):
        return f'the site changed its format or sent something unreadable ({type(ex).__name__}: {ex})'
    return f'{type(ex).__name__}: {ex}'


def collect(days=2):
    """(jobs, errors {source: plain sentence})."""
    prof = rules.profile()
    if ((prof.get('platforms') or {}).get('remote_boards') or {}).get('enabled') is False:
        return [], {'settings': 'remote boards are switched off in your settings (platforms.remote_boards)'}
    terms = title_terms(prof)
    if not terms:
        return [], {'settings': 'no role family is set for remote jobs: choose at least one under remote_families in profile.yaml (Settings page)'}
    home = rules.home_country(prof)
    jobs, errors = [], {}
    for name, fn in (('remotive', remotive), ('remoteok', remoteok), ('himalayas', himalayas), ('wwr', wwr)):
        try:
            for j in fn(terms, days, home):
                jobs.append(j)
        except Exception as ex:          # keep what the source gave before it failed
            errors[name] = _why(ex)
    return jobs, errors


if __name__ == '__main__':
    days = int(sys.argv[1]) if len(sys.argv) > 1 else 2
    jobs, errors = collect(days)
    print(json.dumps({'jobs': jobs, 'errors': errors}, ensure_ascii=False))
