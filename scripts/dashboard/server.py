"""Local dashboard: http://127.0.0.1:8787  (stdlib only, binds to localhost)."""
import base64, hashlib, json, mimetypes, os, platform, re, subprocess, sys, threading, urllib.parse
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path


def _utf8():
    """Same rule as jh.py: UTF-8 for every file and every child process. Windows (and a bare C locale) default to a legacy
    encoding that breaks accented names. Python can only switch at start, so start again in UTF-8 mode when needed."""
    import locale
    legacy = not sys.flags.utf8_mode and locale.getpreferredencoding(False).lower().replace('-', '') != 'utf8'
    again = legacy and 'JH_UTF8' not in os.environ
    os.environ['PYTHONUTF8'] = '1'   # inherited by the resume worker's `claude` and jh.py processes
    if again:
        os.environ['JH_UTF8'] = '1'
        cmd = [sys.executable, '-X', 'utf8', *sys.argv]
        if os.name == 'nt':
            sys.exit(subprocess.call(cmd))
        os.execv(sys.executable, cmd)   # same process id, so stopping the dashboard still stops it


if __name__ == '__main__':
    _utf8()   # before the imports below read any file

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
try:
    import yaml  # noqa: E402
except ImportError:
    sys.exit(f'The dashboard needs the Python package pyyaml. Install it with:\n  {sys.executable} -m pip install --user pyyaml')
import db, stats, rules, paths, studio, yamledit  # noqa: E402

GROUPS = {'applied': ['applied'], 'needs_you': ['needs_you'], 'pipeline': ['shortlisted', 'maybe', 'tailored', 'queued', 'applying'],
          'closed': ['skipped', 'failed', 'closed', 'low_fit', 'filtered_out', 'duplicate']}
SERVE_DIRS = ('out', 'resumes', 'uploads', 'studio', 'exports')   # exports: privacy.export_all zips
UPLOAD_EXT = {'.pdf', '.docx', '.doc', '.txt', '.md', '.rtf'}
LIST_COLS = ('id,platform,url,apply_url,apply_type,title,company,location,work_mode,posted_at,found_at,salary_text,family,variant,'
             'fit_score,fit_reasons,ats_before,ats_after,resume_path,status,status_reason,applied_at,outcome,outcome_at,screenshot,risk,eligibility,dupe_of,salary_check,salary_note,nat_status')


class Conflict(Exception):
    """The request does not fit the job's current state (an old page, or a second tab). Sent as 409."""


def _url(rel):
    return '/files/' + urllib.parse.quote(rel) if rel else None


def jobs(status=None, limit=500, q=None, offset=0):
    where, args = [], []
    if status:
        sts = sum((GROUPS.get(s, [s]) for s in status.split(',')), [])
        where.append(f"status IN ({','.join('?' * len(sts))})"); args += sts
    if q:
        where.append('(title LIKE ? OR company LIKE ? OR location LIKE ?)'); args += [f'%{q}%'] * 3
    sql = (f"SELECT {LIST_COLS},source,notes,resume_id,approved_at FROM jobs" + (' WHERE ' + ' AND '.join(where) if where else '') +
           ' ORDER BY COALESCE(applied_at,updated_at) DESC, id LIMIT ? OFFSET ?')
    with db.connect() as c:
        rows = c.execute(sql, (*args, limit, offset)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d['resume_url'] = _url(d['resume_path'])
        try:
            d['fit_reasons'] = json.loads(d['fit_reasons']) if d['fit_reasons'] else None
        except ValueError:
            pass
        out.append(d)
    return out


def open_questions():
    import answers
    with db.connect() as c:
        return answers.open_grouped(c)


def save_answer(qid, answer):
    import answers
    with db.connect() as c:
        return answers.answer(c, qid, answer)


# Which statuses each button may start from. An old page or a second tab must not pull a sent application back.
CAN = {'skip': {'new', 'scored', 'low_fit', 'maybe', 'shortlisted', 'tailored', 'queued', 'needs_you', 'failed', 'skipped'},
       'approve': {'tailored', 'queued'},
       'restore': {'skipped', 'failed', 'queued', 'tailored', 'shortlisted', 'maybe'},
       'done_by_me': {'new', 'scored', 'low_fit', 'maybe', 'shortlisted', 'tailored', 'queued', 'needs_you', 'failed', 'skipped'}}
STATUS_WORDS = {'applied': 'already marked as applied', 'applying': 'being applied to right now', 'queued': 'approved', 'tailored': 'in Ready',
                'needs_you': 'in Needs you', 'skipped': 'skipped', 'failed': 'marked as failed', 'filtered_out': 'filtered out',
                'duplicate': 'a duplicate', 'closed': 'closed', 'shortlisted': 'on the shortlist', 'low_fit': 'marked as low fit'}
KEEP = ('status', 'status_reason', 'applied_at', 'evidence', 'outcome', 'outcome_at', 'approved_at', 'stage', 'stage_at')
_UNDO = {}   # job id -> what its last button press replaced; only for the Undo toast, so memory is enough
_LOCK = threading.Lock()


def _has_link(j):
    return str(j.get('url') or '').startswith('http')


def _block_company(company, remove=False):
    """Add a company to (or take it off) blacklist_companies in profile.yaml, keeping the file's layout and comments."""
    p = paths.f('profile.yaml')
    bl = (yaml.safe_load(p.read_text()) or {}).get('blacklist_companies') or []
    have = any(db.norm_company(x) == db.norm_company(company) for x in bl)
    if have == (not remove):
        return False
    bl = [x for x in bl if db.norm_company(x) != db.norm_company(company)] if remove else [*bl, company]
    yamledit.set_path(p, 'blacklist_companies', bl)
    return True


def _undo(c, jid):
    u = _UNDO.get(jid)
    if not u or any(db.get(c, i)['status'] != u['now'] for i in u['rows']):
        raise Conflict('This job changed since then, so there is nothing to undo.')
    if u['listed']:
        _block_company(u['company'], remove=True)
    for i, old in u['rows'].items():
        db.set_fields(c, i, **{k: v for k, v in old.items() if k != 'outcome'})
        c.execute('UPDATE jobs SET outcome=? WHERE id=?', (old['outcome'], i))   # outcome may have been empty
    if u['action'] == 'done_by_me':   # reminders planned for an application that was not sent
        c.execute("DELETE FROM followups WHERE job_id=? AND status='due'", (jid,))
    del _UNDO[jid]


def job_action(jid, action, value=None):
    with _LOCK, db.connect() as c:
        j = db.get(c, jid)
        if action in CAN and j['status'] not in CAN[action]:
            raise Conflict(f"Nothing changed: this job is {STATUS_WORDS.get(j['status'], j['status'])}. The page was out of date.")
        if action == 'approve' and not _has_link(j):
            raise ValueError('This job has no web link, so the apply session cannot open it. Apply yourself, then mark it as applied.')
        rows, listed = {jid: {k: j.get(k) for k in KEEP}}, False
        if action == 'undo':
            return _undo(c, jid)
        if action == 'skip':
            db.set_fields(c, jid, status='skipped', status_reason='skipped on dashboard')
        elif action == 'restore':
            db.set_fields(c, jid, status='tailored' if j['resume_path'] else 'shortlisted', status_reason='restored on dashboard')
        elif action == 'done_by_me':   # user finished a needs_you job by hand
            db.set_fields(c, jid, status='applied', applied_at=db.now(), evidence='applied manually by user', outcome='no_response')
        elif action == 'approve':     # apply to this one in the next apply session
            db.set_fields(c, jid, status='queued', approved_at=db.now())
        elif action == 'note':
            db.set_fields(c, jid, notes=value)
        elif action == 'outcome':
            db.set_fields(c, jid, outcome=value, outcome_at=db.now())
        elif action == 'blacklist':
            listed = _block_company(j['company'])
            rows = {}
            for r in c.execute("SELECT * FROM jobs WHERE status IN ('new','scored','shortlisted','maybe','tailored','queued','needs_you')").fetchall():
                if db.norm_company(r['company']) == db.norm_company(j['company']):
                    r = dict(r)
                    rows[r['id']] = {k: r.get(k) for k in KEEP}
                    db.set_fields(c, r['id'], status='filtered_out', status_reason='blacklisted company')
        else:
            raise ValueError(f'unknown action {action!r}')
        if action in CAN or action == 'blacklist':
            now = 'filtered_out' if action == 'blacklist' else db.get(c, jid)['status']
            _UNDO[jid] = {'action': action, 'rows': rows, 'now': now, 'listed': listed, 'company': j['company']}
    if action == 'outcome':   # after commit: feature hooks (follow-ups, interview prep task)
        import features
        features.after_outcome(jid, value)


def job_detail(jid):
    with db.connect() as c:
        j = db.get(c, jid)
        q = [dict(r) for r in c.execute('SELECT question,answer,source,confirmed FROM questions WHERE job_id=?', (jid,))]
        ev = [dict(r) for r in c.execute('SELECT ts,kind,detail FROM events WHERE job_id=? ORDER BY id', (jid,))]
    d = db.job_dir(jid)
    for f in ('ats', 'truthcheck', 'keywords'):
        p = d / f'{f}.json'
        j[f] = json.loads(p.read_text()) if p.exists() else None
    j['questions'], j['events'] = q, ev
    j['resume_url'] = _url(j['resume_path'])
    try:
        j['fit_reasons'] = json.loads(j['fit_reasons']) if j['fit_reasons'] else None
    except ValueError:
        pass
    return j


_AUTH = {'at': 0, 'v': None}


def claude_status():
    """Cached 60 s: is Claude Code signed in with a subscription (Resume Studio needs it)."""
    import time
    if time.time() - _AUTH['at'] > 60:
        _AUTH['v'], _AUTH['at'] = studio.auth_status(), time.time()
    return _AUTH['v']


def setup_problem():
    """None, or what a person must do before the dashboard can work (nothing set up yet, or a file that cannot be read)."""
    gone = paths.home_problem()
    if gone:   # unplugged drive or moved folder: connecting to the tracker now would create an empty one in its place
        return {'kind': 'home' if paths.configured() else 'missing', 'file': '', 'home': str(paths.home()), 'text': gone}
    for name in ('profile.yaml', 'answers.yaml', 'facts.yaml'):
        p = paths.f(name)
        if not p.exists():
            return {'kind': 'missing', 'file': name, 'home': str(paths.home()),
                    'text': f'Setup is not finished: {name} is missing in {paths.home()}. Run /job-hunt:setup in Claude Code.'}
        if name != 'profile.yaml':
            continue
        try:
            ok = isinstance((yaml.safe_load(p.read_text()) or {}).get('caps'), dict)
            why = 'the caps section is missing'
        except (yaml.YAMLError, AttributeError, UnicodeDecodeError) as ex:
            ok, m = False, getattr(ex, 'problem_mark', None)
            why = f'there is a typing mistake near line {m.line + 1}' if m else 'it is not a valid settings file'
        if not ok:
            return {'kind': 'broken', 'file': name, 'home': str(paths.home()),
                    'text': f'{name} cannot be read: {why}. Fix it in a text editor, or ask Claude Code to fix it.'}
    if 'name: Sample Candidate' in paths.f('facts.yaml').read_text(errors='replace'):   # files copied, setup not done
        return {'kind': 'sample', 'file': 'facts.yaml', 'home': str(paths.home()),
                'text': 'facts.yaml still holds the sample person. Run /job-hunt:setup in Claude Code.'}
    return None


def pulse():
    problem = setup_problem()
    if problem and not problem['file']:
        return {'setup': problem, 'version': '0.0.0', 'now': db.now(), 'run': None, 'tasks_running': 0,
                'counts': {'ready': 0, 'needs_you': 0, 'applied_today': 0, 'cap_left': 0, 'questions': 0}}
    with db.connect() as c:
        ev = c.execute('SELECT MAX(id) FROM events').fetchone()[0] or 0
        tk = c.execute("SELECT COUNT(*), COALESCE(MAX(id),0) FROM tasks WHERE status IN ('queued','running')").fetchone()
        run = c.execute('SELECT id,kind,started,finished FROM runs ORDER BY id DESC LIMIT 1').fetchone()
        row = c.execute("SELECT SUM(status IN ('tailored','queued')), SUM(status='needs_you') FROM jobs").fetchone()
        cnt = {'ready': row[0], 'needs_you': row[1]}
        qn = c.execute("SELECT COUNT(*) FROM questions WHERE confirmed=0 AND source IN ('needs_you','drafted')").fetchone()[0]
        total, _ = rules.today_counts(c)
    cap = 0 if problem and problem['file'] == 'profile.yaml' else rules.profile()['caps'].get('per_day_total') or 0
    return {'setup': problem, 'version': f'{ev}.{tk[0]}.{tk[1]}', 'now': db.now(), 'run': dict(run) if run else None, 'tasks_running': tk[0],
            'counts': {'ready': cnt.get('ready') or 0, 'needs_you': cnt.get('needs_you') or 0, 'applied_today': total,
                       'cap_left': max(cap - total, 0), 'questions': qn}}


def events(since=0, limit=50):
    with db.connect() as c:
        rows = c.execute('SELECT e.id,e.ts,e.kind,e.job_id,e.detail,j.title,j.company FROM events e LEFT JOIN jobs j ON j.id=e.job_id '
                         'WHERE e.id>? ORDER BY e.id DESC LIMIT ?', (since, limit)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d['detail'] = json.loads(d['detail']) if d['detail'] else None
        except ValueError:
            pass
        out.append(d)
    return out


def queue():
    p = rules.profile()
    with db.connect() as c:
        total, per = rules.today_counts(c)
        rows = c.execute("SELECT id,platform,title,company,location,work_mode,fit_score,ats_before,ats_after,apply_type,url,"
                         "resume_path,family,found_at,salary_text,status,approved_at,source,salary_check,salary_note,nat_status FROM jobs "
                         "WHERE status IN ('tailored','queued')").fetchall()
    jobs_, no_link = [], []
    for r in rules.queue_order(rows, p):   # approved first, then fit + freshness; adds posted_hours, apply_by
        d = dict(r); d['resume_url'] = _url(d.pop('resume_path'))
        # tailored in the Studio without a link: the apply session cannot open it (jh.py queue leaves it out too)
        (jobs_ if _has_link(d) else no_link).append(d)
    return {'applied_today': total, 'cap_left': max(p['caps']['per_day_total'] - total, 0), 'daily_cap': p['caps']['per_day_total'],
            'per_platform_today': per, 'jobs': jobs_, 'no_link': no_link}


def templates():
    import render
    out = []
    for t in getattr(render, 'TEMPLATES', [{'key': 'classic', 'name': 'Classic', 'description': 'Clean single column', 'ats': 'safe', 'photo': True}]):
        png = HERE / 'assets' / 'templates' / f"{t['key']}.png"
        out.append({**t, 'preview': f"/assets/templates/{t['key']}.png" if png.exists() else None})
    return out


def resumes():
    with db.connect() as c:
        rows = c.execute('SELECT id,kind,name,title,template,pdf_path,pages,job_id,job_title,company,ats_score,ats_before,task_id,created_at '
                         'FROM resumes ORDER BY id DESC').fetchall()
    out = []
    for r in rows:
        d = dict(r)
        p = paths.home() / d['pdf_path']
        d['exists'] = p.exists()
        d['pdf_url'] = _url(d['pdf_path'])
        d['file_name'] = p.name
        d['size'] = p.stat().st_size if p.exists() else None
        out.append(d)
    return out


def reveal(rid):
    with db.connect() as c:
        r = c.execute('SELECT pdf_path FROM resumes WHERE id=?', (rid,)).fetchone()
    if not r:
        raise KeyError(rid)
    p = paths.home() / r['pdf_path']
    if not p.exists():
        raise ValueError(f'The file is no longer there: {p.name} was moved or deleted.')
    if platform.system() == 'Darwin':
        subprocess.Popen(['open', '-R', str(p)])
    elif platform.system() == 'Windows':
        subprocess.Popen(['explorer', '/select,', str(p)])
    else:
        subprocess.Popen(['xdg-open', str(p.parent)])
    return {'ok': True, 'path': str(p)}


def profile_sources():
    import facts
    out = {'has_facts': False, 'name': None, 'variants': [], 'links': {}, 'uploads': []}
    try:
        F = facts.load()
        out['has_facts'] = 'Sample Candidate' not in F['person']['name']
        out['name'] = F['person']['name']
        out['variants'] = [{'key': k, 'title': v.get('title')} for k, v in (F.get('variants') or {}).items()]
        for ct in F['person'].get('contact') or []:
            u = (ct.get('url') or ct.get('text') or '').lower()
            for k in ('linkedin', 'github', 'behance', 'dribbble'):
                if k in u:
                    out['links'][k] = ct.get('url') or ct.get('text')
            if not any(k in u for k in ('linkedin', 'github', 'behance', 'dribbble', 'mailto:', 'tel:', '@')) and '.' in u and ' ' not in u:
                out['links'].setdefault('website', ct.get('url') or ct.get('text'))
    except Exception as ex:
        out['error'] = str(ex)
    up = paths.home() / 'uploads'
    if up.exists():
        out['uploads'] = [{'name': p.name, 'path': f'uploads/{p.name}', 'url': _url(f'uploads/{p.name}')}
                          for p in sorted(up.iterdir(), key=lambda p: -p.stat().st_mtime) if p.suffix.lower() in UPLOAD_EXT]
    return out


def upload(body):
    name = re.sub(r'[^A-Za-z0-9._ -]+', '_', Path(body.get('name') or 'resume.pdf').name).strip() or 'resume.pdf'
    if Path(name).suffix.lower() not in UPLOAD_EXT:
        raise ValueError('This file type does not work here. Use PDF, Word (.docx or .doc), RTF, TXT or Markdown.')
    try:
        data = base64.b64decode(body.get('data') or '', validate=False)
    except (ValueError, TypeError):
        raise ValueError('The file did not arrive complete. Try again.') from None
    if not data or len(data) > 10 * 1024 * 1024:
        raise ValueError('The file is empty or larger than 10 MB.')
    d = paths.home() / 'uploads'
    d.mkdir(parents=True, exist_ok=True)
    stem, ext, n = Path(name).stem, Path(name).suffix, 1
    while (d / name).exists() and (d / name).read_bytes() != data:   # a second, different resume.pdf must not replace the first
        n += 1
        name = f'{stem}-{n}{ext}'
    (d / name).write_bytes(data)
    return {'name': name, 'path': f'uploads/{name}', 'url': _url(f'uploads/{name}')}


_ROUTES = None


def feature_route(method, path, params, body):
    """Routes contributed by scripts/features/*.py. Returns None when no route matches."""
    global _ROUTES
    if _ROUTES is None:
        import features
        _ROUTES = features.routes()
    for meth, rx, fn in _ROUTES:
        m = rx.match(path) if meth == method else None
        if m:
            res = fn(params, body, **{k: urllib.parse.unquote(v) for k, v in m.groupdict().items()})
            return {'ok': True} if res is None else res
    return None


def _problem(ex):
    """(HTTP status, sentence for the toast) for an exception. ValueErrors are written for people; the rest get a plain line."""
    if isinstance(ex, Conflict):
        return 409, str(ex)
    if isinstance(ex, KeyError):
        return 404, f'Not found: {ex}. It may have been removed; refresh the page.'
    if isinstance(ex, (FileNotFoundError, yaml.YAMLError, TypeError, AttributeError)):
        p = setup_problem()
        if p and p['kind'] != 'sample':
            return 503, p['text']
    if isinstance(ex, ValueError):
        return 400, str(ex)
    if 'locked' in str(ex):
        return 503, 'The tracker is busy (a run is writing to it). Try again in a moment.'
    return 500, f'The dashboard server hit a problem: {type(ex).__name__}: {ex}'


def _disposition(name):
    ascii_ = re.sub(r'[^A-Za-z0-9._ ()-]+', '_', name)
    return f"attachment; filename=\"{ascii_}\"; filename*=UTF-8''{urllib.parse.quote(name)}"


def _page():
    """index.html and its Content-Security-Policy: only this server's own scripts run, whatever a job posting contains."""
    def stamp(m):   # the file's change time, so a browser never keeps an old script or style after an update
        f = HERE / 'assets' / m.group(1).decode()
        return b'/assets/%s?v=%d' % (m.group(1), f.stat().st_mtime_ns // 1000000 if f.is_file() else 0)
    b = re.sub(rb'/assets/([\w.-]+\.(?:css|js))(?:\?v=\d+)?', stamp, (HERE / 'index.html').read_bytes())
    inline = ' '.join("'sha256-" + base64.b64encode(hashlib.sha256(x).digest()).decode() + "'" for x in re.findall(rb'<script>(.*?)</script>', b, re.S))
    return b, {'Content-Security-Policy': f"default-src 'self'; script-src 'self' {inline}; style-src 'self' 'unsafe-inline'; "
                                          "img-src 'self' data:; base-uri 'none'; form-action 'self'"}


class Server(ThreadingHTTPServer):
    request_queue_size = 64   # a page load sends about ten requests at once; the default of 5 resets some of them


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype='application/json', cache=False, headers=None):
        if isinstance(body, dict) and isinstance(body.get('__download__'), dict):   # a feature route's file download
            d = body['__download__']
            name = re.sub(r'[^A-Za-z0-9._-]+', '_', str(d.get('filename') or 'export.txt'))
            return self._send(code, str(d.get('body') or '').encode(), d.get('mime') or 'application/octet-stream',
                              headers={'Content-Disposition': f'attachment; filename="{name}"'})
        b = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False, default=str).encode()
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(b)))
        self.send_header('Cache-Control', 'max-age=3600' if cache else 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    def _local(self):
        """Block DNS rebinding and cross-site requests: only this page on localhost may call the API."""
        host = (self.headers.get('Host') or '').split(':')[0]
        if host not in ('127.0.0.1', 'localhost'):
            return False
        origin = self.headers.get('Origin')
        if origin and urllib.parse.urlparse(origin).hostname not in ('127.0.0.1', 'localhost'):
            return False
        return True

    def do_GET(self):
        if not self._local():
            return self._send(403, {'error': 'forbidden'})
        u = urllib.parse.urlparse(self.path)
        qs = dict(urllib.parse.parse_qsl(u.query))
        try:
            if u.path in ('/', '/index.html'):
                b, csp = _page()
                return self._send(200, b, 'text/html; charset=utf-8', headers=csp)
            if u.path.startswith('/assets/'):
                p = (HERE / 'assets' / urllib.parse.unquote(u.path[8:])).resolve()
                if not (str(p).startswith(str((HERE / 'assets').resolve()) + os.sep) and p.is_file()):
                    return self._send(404, {'error': 'not found'})
                return self._send(200, p.read_bytes(), mimetypes.guess_type(p.name)[0] or 'application/octet-stream', cache=True)
            if u.path == '/api/pulse':
                return self._send(200, pulse())
            if u.path.startswith('/api/') and paths.home_problem():
                return self._send(503, {'error': paths.home_problem()})
            if u.path.startswith('/api/'):
                r = feature_route('GET', u.path, qs, None)
                if r is not None:
                    return self._send(200, r)
            if u.path == '/api/events':
                return self._send(200, events(int(qs.get('since', 0)), int(qs.get('limit', 50))))
            if u.path == '/api/queue':
                return self._send(200, queue())
            if u.path == '/api/templates':
                return self._send(200, templates())
            if u.path == '/api/resumes':
                return self._send(200, resumes())
            if u.path == '/api/profile-sources':
                return self._send(200, profile_sources())
            if u.path == '/api/claude-status':
                return self._send(200, claude_status())
            if u.path == '/api/tasks':
                return self._send(200, studio.listing())
            if u.path.startswith('/api/tasks/'):
                return self._send(200, studio.get(int(u.path.rsplit('/', 1)[1])))
            if u.path == '/api/stats':
                return self._send(200, stats.stats())
            if u.path == '/api/jobs':
                return self._send(200, jobs(qs.get('status'), int(qs.get('limit', 500)), qs.get('q'), int(qs.get('offset', 0))))
            if u.path == '/api/questions':
                return self._send(200, open_questions())
            if u.path.startswith('/api/job/') and '/' not in u.path[9:]:   # /api/job/<id>/... -> feature routes
                return self._send(200, job_detail(urllib.parse.unquote(u.path[9:])))
            if u.path.startswith('/files/'):
                rel = urllib.parse.unquote(u.path[7:])
                p = (paths.home() / rel).resolve()
                ok = any(str(p).startswith(str((paths.home() / d).resolve()) + os.sep) for d in SERVE_DIRS)
                if not (ok and p.is_file()):
                    return self._send(404, {'error': 'not found'})
                extra = {'Content-Disposition': _disposition(p.name)} if qs.get('download') else {}
                ctype = mimetypes.guess_type(p.name)[0] or 'application/octet-stream'
                if 'html' in ctype or 'xml' in ctype:   # a generated page is only for reading: no scripts, no access to this API
                    extra['Content-Security-Policy'] = 'sandbox allow-popups allow-popups-to-escape-sandbox'
                if ctype.startswith('text/'):
                    ctype += '; charset=utf-8'
                return self._send(200, p.read_bytes(), ctype, headers=extra)
            return self._send(404, {'error': 'not found'})
        except ConnectionError:   # the browser went away (closed tab, cancelled request)
            return None
        except Exception as ex:
            code, text = _problem(ex)
            return self._send(code, {'error': text})

    def do_POST(self):
        # JSON + a custom header forces a CORS preflight that this server never approves, so other sites can't POST here.
        if not self._local() or self.headers.get('X-Job-Hunt') != '1':
            return self._send(403, {'error': 'forbidden'})
        u = urllib.parse.urlparse(self.path)
        try:
            n = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            n = -1
        if n > 15 * 1024 * 1024:
            return self._send(413, {'error': 'That is too large to send (limit about 10 MB).'})
        try:
            body = json.loads(self.rfile.read(n) or b'{}') if n >= 0 else None
        except (ValueError, RecursionError):
            body = None
        if not isinstance(body, dict):
            return self._send(400, {'error': 'The request could not be read. Reload the page and try again.'})
        try:
            if paths.home_problem():
                return self._send(503, {'error': paths.home_problem()})
            r = feature_route('POST', u.path, {}, body)
            if r is not None:
                return self._send(200, r)
            if u.path == '/api/upload':
                return self._send(200, upload(body))
            if u.path == '/api/tasks':
                return self._send(200, {'task_id': studio.create(body)})
            if u.path.startswith('/api/tasks/') and u.path.endswith('/cancel'):
                studio.cancel(int(u.path.split('/')[3]))
                return self._send(200, {'ok': True})
            if u.path.startswith('/api/resumes/') and u.path.endswith('/reveal'):
                return self._send(200, reveal(int(u.path.split('/')[3])))
            if u.path.startswith('/api/job/') and u.path.endswith('/action'):
                job_action(urllib.parse.unquote(u.path[9:-7]), body.get('action'), body.get('value'))
                return self._send(200, {'ok': True})
            if u.path.startswith('/api/question/'):
                return self._send(200, save_answer(int(u.path.rsplit('/', 1)[1]), body.get('answer') or ''))
            return self._send(404, {'error': 'not found'})
        except ConnectionError:
            return None
        except Exception as ex:
            code, text = _problem(ex)
            return self._send(code, {'error': text})


if __name__ == '__main__':
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8787
    try:
        httpd = Server(('127.0.0.1', port), H)
    except OSError:
        sys.exit(f'Port {port} is in use. If the dashboard is already open at http://127.0.0.1:{port}, use that one; '
                 f'otherwise start it on another port, for example: {port + 1}')
    print(f'Dashboard on http://127.0.0.1:{port}', flush=True)
    if os.environ.get('JH_CLAUDE_BIN'):   # the task worker runs in the data folder: a relative path would not be found
        os.environ['JH_CLAUDE_BIN'] = os.path.abspath(os.environ['JH_CLAUDE_BIN'])
    subprocess.run([sys.executable, str(HERE.parent / 'jh.py'), 'index-resumes'], capture_output=True)
    studio.ensure_worker()
    httpd.serve_forever()
