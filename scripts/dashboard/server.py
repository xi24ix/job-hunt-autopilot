"""Local dashboard: http://127.0.0.1:8787  (stdlib only, binds to localhost)."""
import base64, json, mimetypes, os, platform, re, subprocess, sys, urllib.parse
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import db, stats, rules, paths, studio  # noqa: E402
import yaml  # noqa: E402

GROUPS = {'applied': ['applied'], 'needs_you': ['needs_you'], 'pipeline': ['shortlisted', 'maybe', 'tailored', 'queued', 'applying'],
          'closed': ['skipped', 'failed', 'closed', 'low_fit', 'filtered_out', 'duplicate']}
SERVE_DIRS = ('out', 'resumes', 'uploads', 'studio', 'exports')   # exports: privacy.export_all zips
UPLOAD_EXT = {'.pdf', '.docx', '.doc', '.txt', '.md', '.rtf'}
LIST_COLS = ('id,platform,url,apply_url,apply_type,title,company,location,work_mode,posted_at,found_at,salary_text,family,variant,'
             'fit_score,fit_reasons,ats_before,ats_after,resume_path,status,status_reason,applied_at,outcome,outcome_at,screenshot,risk,eligibility,dupe_of,salary_check,salary_note,nat_status')


def _url(rel):
    return '/files/' + urllib.parse.quote(rel) if rel else None


def jobs(status=None, limit=500, q=None):
    where, args = [], []
    if status:
        sts = sum((GROUPS.get(s, [s]) for s in status.split(',')), [])
        where.append(f"status IN ({','.join('?' * len(sts))})"); args += sts
    if q:
        where.append('(title LIKE ? OR company LIKE ? OR location LIKE ?)'); args += [f'%{q}%'] * 3
    sql = (f"SELECT {LIST_COLS},source,notes,resume_id,approved_at FROM jobs" + (' WHERE ' + ' AND '.join(where) if where else '') +
           ' ORDER BY COALESCE(applied_at,updated_at) DESC LIMIT ?')
    with db.connect() as c:
        rows = c.execute(sql, (*args, limit)).fetchall()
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


def job_action(jid, action, value=None):
    with db.connect() as c:
        j = db.get(c, jid)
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
            p = paths.f('profile.yaml')
            text = p.read_text()
            data = yaml.safe_load(text)
            bl = data.get('blacklist_companies') or []
            if j['company'] not in bl:
                bl.append(j['company'])
            text = re.sub(r'^blacklist_companies:.*$', 'blacklist_companies: ' + json.dumps(bl, ensure_ascii=False), text, count=1, flags=re.M)
            p.write_text(text)
            for r in c.execute("SELECT id, company FROM jobs WHERE status IN ('new','scored','shortlisted','maybe','tailored','queued')").fetchall():
                if db.norm_company(r['company']) == db.norm_company(j['company']):
                    db.set_fields(c, r['id'], status='filtered_out', status_reason='blacklisted company')
        else:
            raise ValueError(action)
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


def pulse():
    with db.connect() as c:
        ev = c.execute('SELECT MAX(id) FROM events').fetchone()[0] or 0
        tk = c.execute("SELECT COUNT(*), COALESCE(MAX(id),0) FROM tasks WHERE status IN ('queued','running')").fetchone()
        run = c.execute('SELECT id,kind,started,finished FROM runs ORDER BY id DESC LIMIT 1').fetchone()
        row = c.execute("SELECT SUM(status IN ('tailored','queued')), SUM(status='needs_you') FROM jobs").fetchone()
        cnt = {'ready': row[0], 'needs_you': row[1]}
        qn = c.execute("SELECT COUNT(*) FROM questions WHERE confirmed=0 AND source IN ('needs_you','drafted')").fetchone()[0]
        total, _ = rules.today_counts(c)
    cap = rules.profile()['caps']['per_day_total']
    return {'version': f'{ev}.{tk[0]}.{tk[1]}', 'now': db.now(), 'run': dict(run) if run else None, 'tasks_running': tk[0],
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
                         "WHERE status IN ('tailored','queued') AND url LIKE 'http%'").fetchall()
    jobs_ = []
    for r in rules.queue_order(rows, p):   # approved first, then fit + freshness; adds posted_hours, apply_by
        d = dict(r); d['resume_url'] = _url(d.pop('resume_path')); jobs_.append(d)
    return {'applied_today': total, 'cap_left': max(p['caps']['per_day_total'] - total, 0), 'daily_cap': p['caps']['per_day_total'],
            'per_platform_today': per, 'jobs': jobs_}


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
        raise ValueError(f'unsupported file type; use {sorted(UPLOAD_EXT)}')
    data = base64.b64decode(body.get('data') or '', validate=False)
    if not data or len(data) > 10 * 1024 * 1024:
        raise ValueError('file is empty or larger than 10 MB')
    d = paths.home() / 'uploads'
    d.mkdir(parents=True, exist_ok=True)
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
                return self._send(200, (HERE / 'index.html').read_bytes(), 'text/html; charset=utf-8')
            if u.path.startswith('/assets/'):
                p = (HERE / 'assets' / urllib.parse.unquote(u.path[8:])).resolve()
                if not (str(p).startswith(str((HERE / 'assets').resolve()) + os.sep) and p.is_file()):
                    return self._send(404, {'error': 'not found'})
                return self._send(200, p.read_bytes(), mimetypes.guess_type(p.name)[0] or 'application/octet-stream', cache=True)
            if u.path.startswith('/api/'):
                r = feature_route('GET', u.path, qs, None)
                if r is not None:
                    return self._send(200, r)
            if u.path == '/api/pulse':
                return self._send(200, pulse())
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
                return self._send(200, jobs(qs.get('status'), int(qs.get('limit', 500)), qs.get('q')))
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
                extra = {'Content-Disposition': f'attachment; filename="{p.name}"'} if qs.get('download') else {}
                return self._send(200, p.read_bytes(), mimetypes.guess_type(p.name)[0] or 'application/octet-stream', headers=extra)
            return self._send(404, {'error': 'not found'})
        except KeyError as ex:
            return self._send(404, {'error': f'unknown {ex}'})
        except ValueError as ex:
            return self._send(400, {'error': f'{type(ex).__name__}: {ex}'})
        except Exception as ex:
            return self._send(500, {'error': f'{type(ex).__name__}: {ex}'})

    def do_POST(self):
        # JSON + a custom header forces a CORS preflight that this server never approves, so other sites can't POST here.
        if not self._local() or self.headers.get('X-Job-Hunt') != '1':
            return self._send(403, {'error': 'forbidden'})
        u = urllib.parse.urlparse(self.path)
        n = int(self.headers.get('Content-Length') or 0)
        if n > 15 * 1024 * 1024:
            return self._send(413, {'error': 'too large'})
        body = json.loads(self.rfile.read(n) or b'{}')
        try:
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
                job_action(urllib.parse.unquote(u.path[9:-7]), body['action'], body.get('value'))
                return self._send(200, {'ok': True})
            if u.path.startswith('/api/question/'):
                return self._send(200, save_answer(int(u.path.rsplit('/', 1)[1]), body['answer']))
            return self._send(404, {'error': 'not found'})
        except Exception as ex:
            return self._send(400, {'error': f'{type(ex).__name__}: {ex}'})


if __name__ == '__main__':
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8787
    print(f'Dashboard on http://127.0.0.1:{port}', flush=True)
    subprocess.run([sys.executable, str(HERE.parent / 'jh.py'), 'index-resumes'], capture_output=True)
    studio.ensure_worker()
    ThreadingHTTPServer(('127.0.0.1', port), H).serve_forever()
