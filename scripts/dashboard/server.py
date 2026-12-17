"""Local dashboard: http://127.0.0.1:8787  (stdlib only, binds to localhost)."""
import json, mimetypes, re, sys, urllib.parse
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import db, stats, rules, paths  # noqa: E402
import yaml  # noqa: E402

LIST_COLS = ('id,platform,url,apply_url,apply_type,title,company,location,work_mode,posted_at,found_at,salary_text,family,variant,'
             'fit_score,fit_reasons,ats_before,ats_after,resume_path,status,status_reason,applied_at,outcome,outcome_at,screenshot')


def jobs(status=None, limit=500):
    with db.connect() as c:
        if status:
            sts = status.split(',')
            q = f"SELECT {LIST_COLS} FROM jobs WHERE status IN ({','.join('?' * len(sts))}) ORDER BY COALESCE(applied_at,updated_at) DESC LIMIT ?"
            rows = c.execute(q, (*sts, limit)).fetchall()
        else:
            rows = c.execute(f'SELECT {LIST_COLS} FROM jobs ORDER BY updated_at DESC LIMIT ?', (limit,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d['fit_reasons'] = json.loads(d['fit_reasons']) if d['fit_reasons'] else None
        except ValueError:
            pass
        out.append(d)
    return out


def open_questions():
    with db.connect() as c:
        rows = c.execute("SELECT q.id,q.job_id,q.platform,q.question,q.answer,q.source,q.ts,j.title,j.company FROM questions q "
                         "LEFT JOIN jobs j ON j.id=q.job_id WHERE q.confirmed=0 AND q.source IN ('needs_you','drafted') ORDER BY q.id DESC").fetchall()
    return [dict(r) for r in rows]


def save_answer(qid, answer):
    with db.connect() as c:
        r = c.execute('SELECT question FROM questions WHERE id=?', (qid,)).fetchone()
        if not r:
            raise KeyError(qid)
        c.execute("UPDATE questions SET answer=?, confirmed=1 WHERE id=?", (answer, qid))
    p = paths.f('answers.yaml')
    text = p.read_text()
    data = yaml.safe_load(text)
    learned = data.get('learned') or {}
    learned[r[0]] = answer
    # rewrite only the learned block, keep comments elsewhere
    block = 'learned:\n' + ''.join(f'  {json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False)}\n' for k, v in learned.items())
    text = re.sub(r'^learned:.*\Z', block, text, flags=re.S | re.M)
    p.write_text(text)


def job_action(jid, action, value=None):
    with db.connect() as c:
        j = db.get(c, jid)
        if action == 'skip':
            db.set_fields(c, jid, status='skipped', status_reason='skipped on dashboard')
        elif action == 'restore':
            db.set_fields(c, jid, status='tailored' if j['resume_path'] else 'shortlisted', status_reason='restored on dashboard')
        elif action == 'done_by_me':   # user finished a needs_you job by hand
            db.set_fields(c, jid, status='applied', applied_at=db.now(), evidence='applied manually by user', outcome='no_response')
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
    return j


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype='application/json'):
        b = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False, default=str).encode()
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(b)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        qs = dict(urllib.parse.parse_qsl(u.query))
        try:
            if u.path in ('/', '/index.html'):
                return self._send(200, (HERE / 'index.html').read_bytes(), 'text/html; charset=utf-8')
            if u.path == '/api/stats':
                return self._send(200, stats.stats())
            if u.path == '/api/jobs':
                return self._send(200, jobs(qs.get('status'), int(qs.get('limit', 500))))
            if u.path == '/api/questions':
                return self._send(200, open_questions())
            if u.path.startswith('/api/job/'):
                return self._send(200, job_detail(urllib.parse.unquote(u.path[9:])))
            if u.path.startswith('/files/'):
                rel = urllib.parse.unquote(u.path[7:])
                p = (paths.home() / rel).resolve()
                if not (str(p).startswith(str(paths.out_dir().resolve()) + '/') and p.is_file()):
                    return self._send(404, {'error': 'not found'})
                return self._send(200, p.read_bytes(), mimetypes.guess_type(p.name)[0] or 'application/octet-stream')
            return self._send(404, {'error': 'not found'})
        except KeyError as ex:
            return self._send(404, {'error': f'unknown {ex}'})
        except Exception as ex:
            return self._send(500, {'error': f'{type(ex).__name__}: {ex}'})

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        n = int(self.headers.get('Content-Length') or 0)
        body = json.loads(self.rfile.read(n) or b'{}')
        try:
            if u.path.startswith('/api/job/') and u.path.endswith('/action'):
                job_action(urllib.parse.unquote(u.path[9:-7]), body['action'], body.get('value'))
                return self._send(200, {'ok': True})
            if u.path.startswith('/api/question/'):
                save_answer(int(u.path.rsplit('/', 1)[1]), body['answer'])
                return self._send(200, {'ok': True})
            return self._send(404, {'error': 'not found'})
        except Exception as ex:
            return self._send(400, {'error': f'{type(ex).__name__}: {ex}'})


if __name__ == '__main__':
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8787
    print(f'Dashboard on http://127.0.0.1:{port}', flush=True)
    ThreadingHTTPServer(('127.0.0.1', port), H).serve_forever()
