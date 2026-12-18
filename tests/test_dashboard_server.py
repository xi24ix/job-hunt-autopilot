"""The dashboard server over real HTTP, on fictional data: access checks, bad requests, job buttons and their Undo.
Run: JH_TEST_PDF=1 python3 -m unittest discover -s tests -v"""
import base64, http.client, importlib.util, json, os, shutil, subprocess, sys, tempfile, threading, time, unittest, urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
import db  # noqa: E402

_spec = importlib.util.spec_from_file_location('jh_dashboard_server', ROOT / 'scripts' / 'dashboard' / 'server.py')
server = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(server)
N = [0]


class Base(unittest.TestCase):
    files = ('facts.yaml', 'profile.yaml', 'answers.yaml')

    def setUp(self):
        self.prev = os.environ.get('JOB_HUNT_HOME')
        self.home = Path(tempfile.mkdtemp(prefix='jh-server-test-'))
        os.environ['JOB_HUNT_HOME'] = str(self.home)
        for f in self.files:
            shutil.copy(ROOT / 'templates' / f, self.home / f)
        self.srv = server.Server(('127.0.0.1', 0), server.H)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        shutil.rmtree(self.home, ignore_errors=True)
        if self.prev is None:
            os.environ.pop('JOB_HUNT_HOME', None)
        else:
            os.environ['JOB_HUNT_HOME'] = self.prev

    def req(self, method, path, body=None, headers=None, raw=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=20)
        h = {'X-Job-Hunt': '1', 'Content-Type': 'application/json'} if method == 'POST' else {}
        h.update(headers or {})
        c.request(method, path, raw if raw is not None else (json.dumps(body) if body is not None else None), h)
        r = c.getresponse()
        data, self.last = r.read(), r
        c.close()
        try:
            return r.status, json.loads(data)
        except ValueError:
            return r.status, data

    def job(self, status='tailored', company='Northwind Labs', **kw):
        N[0] += 1
        with db.connect() as c:
            jid, _ = db.upsert_job(c, {'platform': 'linkedin', 'native_id': f's{N[0]}', 'title': f'Product Manager {N[0]}', 'company': company,
                                       'url': kw.pop('url', f'https://example.com/{N[0]}')})
            db.set_fields(c, jid, status=status, **kw)
        return jid

    def act(self, jid, action, value=None):
        return self.req('POST', f'/api/job/{jid}/action', {'action': action, 'value': value})

    def row(self, jid):
        with db.connect() as c:
            return db.get(c, jid)


class Access(Base):
    def test_page_files_carry_their_change_time(self):
        page = self.req('GET', '/')[1].decode()
        for f in ('app.css', 'app.js', 'views.js'):
            self.assertIn(f"/assets/{f}?v={(server.HERE / 'assets' / f).stat().st_mtime_ns // 1000000}", page)

    def test_paths_outside_the_served_folders_are_404(self):
        for p in ('/files/../profile.yaml', '/files/out/../profile.yaml', '/files/out/%2e%2e/profile.yaml', '/files/..%2fprofile.yaml',
                  '/files//etc/passwd', '/files/data/jobs.db', '/assets/..%2f..%2fserver.py', '/assets/../server.py'):
            self.assertEqual(self.req('GET', p)[0], 404, p)

    def test_symlink_out_of_the_folder_is_404(self):
        (self.home / 'out').mkdir(exist_ok=True)
        (self.home / 'out' / 'x.yaml').symlink_to(self.home / 'profile.yaml')
        self.assertEqual(self.req('GET', '/files/out/x.yaml')[0], 404)

    def test_other_hosts_and_origins_are_refused(self):
        for h in ({'Host': 'evil.example'}, {'Host': '127.0.0.1.evil.example'}, {'Origin': 'https://evil.example'}, {'Origin': 'null'}):
            self.assertEqual(self.req('GET', '/api/pulse', headers=h)[0], 403, h)
        self.assertEqual(self.req('POST', '/api/tasks', {}, headers={'X-Job-Hunt': ''})[0], 403)

    def test_bad_bodies_get_an_answer(self):
        for raw in ('{bad', '[1]', '"x"', '\xff'.encode('latin-1')):
            st, d = self.req('POST', '/api/tasks', raw=raw)
            self.assertEqual(st, 400, raw)
            self.assertIn('could not be read', d['error'])
        self.assertEqual(self.req('POST', '/api/tasks', headers={'Content-Length': 'abc'})[0], 400)
        self.assertEqual(self.req('POST', '/api/tasks', headers={'Content-Length': str(99 * 1024 * 1024)})[0], 413)

    def test_page_has_a_script_policy_and_generated_html_is_sandboxed(self):
        self.assertEqual(self.req('GET', '/')[0], 200)
        csp = self.last.getheader('Content-Security-Policy')
        self.assertIn("script-src 'self' 'sha256-", csp)
        self.assertNotIn("'unsafe-inline'", csp.split('script-src')[1].split(';')[0])
        (self.home / 'out').mkdir(exist_ok=True)
        (self.home / 'out' / 'prep.html').write_text('<script>1</script>')
        self.req('GET', '/files/out/prep.html')
        self.assertIn('sandbox', self.last.getheader('Content-Security-Policy'))

    def test_download_of_a_file_with_a_non_latin_name(self):
        (self.home / 'resumes').mkdir(exist_ok=True)
        (self.home / 'resumes' / 'سيرة "1".pdf').write_bytes(b'%PDF')
        import urllib.parse
        st, d = self.req('GET', '/files/resumes/' + urllib.parse.quote('سيرة "1".pdf') + '?download=1')
        self.assertEqual((st, d), (200, b'%PDF'))
        self.assertIn("filename*=UTF-8''", self.last.getheader('Content-Disposition'))


class FirstRun(Base):
    files = ()

    def test_pulse_works_and_says_what_to_do(self):
        st, d = self.req('GET', '/api/pulse')
        self.assertEqual((st, d['setup']['kind']), (200, 'missing'))
        st, d = self.req('GET', '/api/queue')
        self.assertEqual(st, 503)
        self.assertIn('/job-hunt:setup', d['error'])

    def test_a_missing_folder_is_not_recreated_empty(self):
        self.home.rmdir()
        st, d = self.req('GET', '/api/pulse')
        self.assertEqual((st, d['setup']['kind']), (200, 'home'))
        self.assertEqual(self.req('GET', '/api/jobs')[0], 503)
        self.assertEqual(self.act('x', 'skip')[0], 503)
        self.assertFalse(self.home.exists())

    def test_unreadable_profile_names_the_line(self):
        for f in Base.files:
            shutil.copy(ROOT / 'templates' / f, self.home / f)
        (self.home / 'profile.yaml').write_text('caps:\n  per_day_total: [1\nx: y\n')
        d = self.req('GET', '/api/pulse')[1]
        self.assertEqual(d['setup']['kind'], 'broken')
        self.assertRegex(d['setup']['text'], r'near line \d')


class Buttons(Base):
    def test_never_company_keeps_a_multi_line_list_and_undo_restores(self):
        p = self.home / 'profile.yaml'
        t = p.read_text().replace('blacklist_companies: []', 'blacklist_companies:   # mine\n  - Old Corp   # bad call\n  - "Acme: Ltd"')
        self.assertIn('- Old Corp', t)
        p.write_text(t)
        a, b, other = self.job(), self.job('needs_you', 'Northwind Labs LLC', status_reason='captcha'), self.job(company='Someone Else')
        self.assertEqual(self.act(a, 'blacklist')[0], 200)
        self.assertEqual(yaml.safe_load(p.read_text())['blacklist_companies'], ['Old Corp', 'Acme: Ltd', 'Northwind Labs'])
        self.assertIn('- Old Corp   # bad call', p.read_text())
        self.assertEqual([self.row(x)['status'] for x in (a, b, other)], ['filtered_out', 'filtered_out', 'tailored'])
        self.assertEqual(self.act(a, 'undo')[0], 200)
        self.assertEqual(p.read_text(), t)
        self.assertEqual((self.row(a)['status'], self.row(b)['status'], self.row(b)['status_reason']), ('tailored', 'needs_you', 'captcha'))

    def test_undo_puts_a_needs_you_job_back(self):
        for action in ('skip', 'done_by_me'):
            j = self.job('needs_you', status_reason='cover letter')
            before = self.row(j)
            self.act(j, action)
            self.req('GET', '/api/followups')
            self.assertEqual(self.act(j, 'undo')[0], 200)
            after = self.row(j)
            for k in server.KEEP:
                self.assertEqual(after[k], before[k], (action, k))
            self.assertEqual(self.act(j, 'undo')[0], 409)

    def test_old_page_cannot_pull_back_a_sent_application(self):
        j = self.job('applied', applied_at=db.now(), outcome='no_response')
        for action in ('skip', 'approve', 'restore', 'done_by_me'):
            st, d = self.act(j, action)
            self.assertEqual(st, 409, action)
            self.assertIn('already marked as applied', d['error'])
        self.assertEqual(self.row(j)['status'], 'applied')

    def test_job_without_a_link_is_listed_apart_and_not_approved(self):
        j = self.job(url='manual://task-3')
        q = self.req('GET', '/api/queue')[1]
        self.assertEqual(([x['id'] for x in q['no_link']], q['jobs']), ([j], []))
        self.assertEqual(self.act(j, 'approve')[0], 400)

    def test_unknown_job_and_action(self):
        self.assertEqual(self.act('nope', 'skip')[0], 404)
        self.assertEqual(self.act(self.job(), 'explode')[0], 400)

    def test_jobs_paging(self):
        ids = {self.job('shortlisted') for _ in range(5)}
        got = [x['id'] for o in (0, 2, 4) for x in self.req('GET', f'/api/jobs?status=shortlisted&limit=2&offset={o}')[1]]
        self.assertEqual((len(got), set(got)), (5, ids))

    def test_second_upload_with_the_same_name_is_kept_apart(self):
        up = lambda b: self.req('POST', '/api/upload', {'name': 'resume.pdf', 'data': base64.b64encode(b).decode()})[1]['name']
        self.assertEqual([up(b'one'), up(b'two'), up(b'one')], ['resume.pdf', 'resume-2.pdf', 'resume.pdf'])
        self.assertEqual((self.home / 'uploads' / 'resume.pdf').read_bytes(), b'one')


class Encoding(unittest.TestCase):
    @unittest.skipIf(os.name == 'nt', 'uses a shell script as the fake claude')
    def test_server_started_directly_reads_utf8_under_a_legacy_locale(self):
        home = Path(tempfile.mkdtemp(prefix='jh-server-utf8-'))
        self.addCleanup(shutil.rmtree, home, True)
        for f in Base.files:
            t = (ROOT / 'templates' / f).read_text(encoding='utf-8')
            (home / f).write_text(t.replace('base_city: Dubai', 'base_city: Zürich'), encoding='utf-8')
        fake = home / 'fake claude'
        fake.write_text(f'#!/bin/sh\necho "$PYTHONUTF8" > "{home}/child-env"\necho \'{{"loggedIn": true}}\'\n')
        fake.chmod(0o755)
        s = server.Server(('127.0.0.1', 0), server.H)
        port = s.server_address[1]
        s.server_close()
        env = {k: v for k, v in os.environ.items() if k not in ('JH_UTF8', 'LANG', 'LC_CTYPE')}
        env.update(JOB_HUNT_HOME=str(home), JH_CLAUDE_BIN=str(fake), LC_ALL='C', PYTHONUTF8='0', PYTHONCOERCECLOCALE='0')
        p = subprocess.Popen([sys.executable, str(ROOT / 'scripts' / 'dashboard' / 'server.py'), str(port)], env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                try:
                    d = json.load(urllib.request.urlopen(f'http://127.0.0.1:{port}/api/settings', timeout=10))
                    break
                except OSError:
                    time.sleep(.2)
            city = next(f['value'] for x in d['sections'] for f in x['fields'] if f['key'] == 'candidate.base_city')
            self.assertEqual(city, 'Zürich')
            urllib.request.urlopen(f'http://127.0.0.1:{port}/api/claude-status', timeout=20).read()
            self.assertEqual((home / 'child-env').read_text().strip(), '1')
        finally:
            p.terminate()
            p.wait(10)
        with self.assertRaises(OSError):   # nothing is left running on the port
            urllib.request.urlopen(f'http://127.0.0.1:{port}/', timeout=2)


if __name__ == '__main__':
    unittest.main()
