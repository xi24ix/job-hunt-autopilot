"""Resume Studio worker: cancel, failure, timeout, restart, plain errors, and commands that work on any computer.
Uses a small stand-in for `claude` (never the real one). Run: python3 -m unittest discover -s tests -v"""
import json, os, re, shutil, subprocess, sys, tempfile, threading, time, unittest, zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
TMP = Path(tempfile.mkdtemp(prefix='jh studio test-'))   # a space, like many real folders
_old = {}

import db, studio  # noqa: E402

STUB = '''#!/usr/bin/env python3
import json, os, subprocess, sys, time
mode = os.environ.get('STUB_MODE')
def say(x): print(json.dumps(x), flush=True)
say({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'Reading the billing section, LinkedIn needs a login'}]}})
if mode == 'hang':
    subprocess.Popen(['sleep', '60'])          # a child that keeps the output open
    time.sleep(60)
if mode == 'stubborn':
    import signal; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)
if mode == 'noisy':
    sys.stderr.write('x' * 400000); sys.stderr.flush()
if mode == 'silent':
    say({'type': 'result', 'is_error': False, 'result': 'I compared the billing duties with your resume.'}); sys.exit(0)
msg = {'login': 'Invalid API key - Please run /login', 'credit': 'Credit balance is too low', 'limit': "You've hit your session limit",
       'offline': 'API Error: Connection error. getaddrinfo ENOTFOUND'}.get(mode)
if msg:
    say({'type': 'result', 'is_error': True, 'result': msg}); sys.exit(1)
sys.exit(3)
'''


def setUpModule():
    for k in ('JOB_HUNT_HOME', 'JH_CLAUDE_BIN', 'STUB_MODE', 'JH_TASK_TIMEOUT'):
        _old[k] = os.environ.get(k)
    stub = TMP / 'claude-stub'
    stub.write_text(STUB)
    stub.chmod(0o755)
    home = TMP / 'home'
    home.mkdir()
    shutil.copy(ROOT / 'templates' / 'facts.yaml', home / 'facts.yaml')
    os.environ.update(JOB_HUNT_HOME=str(home), JH_CLAUDE_BIN=str(stub))


def tearDownModule():
    for k, v in _old.items():
        os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    shutil.rmtree(TMP, ignore_errors=True)


REQ = {'kind': 'tailor', 'job_description': 'Billing clerk'}


@unittest.skipIf(os.name == 'nt', 'the stand-in needs a POSIX shell')
class Worker(unittest.TestCase):
    def setUp(self):
        with db.connect() as c:
            c.execute('DELETE FROM tasks')
        os.environ.pop('JH_TASK_TIMEOUT', None)

    def run_task(self, mode, req=REQ):
        os.environ['STUB_MODE'] = mode
        tid = studio.create(dict(req), start=False)
        r = studio._claim()
        self.assertEqual(r['id'], tid)
        studio._run(tid, json.loads(r['request']))
        return studio.get(tid)

    def test_plain_errors(self):
        for mode, says in (('login', 'claude auth login'), ('credit', 'no credit'), ('limit', 'usage limit'),
                           ('offline', 'internet connection'), ('exit', 'stopped before finishing')):
            t = self.run_task(mode)
            self.assertEqual(t['status'], 'failed', mode)
            self.assertIn(says, t['error'], mode)
            self.assertNotIn('Traceback', t['error'])

    def test_job_text_is_not_mistaken_for_a_login_or_billing_problem(self):
        t = self.run_task('silent')
        self.assertIn('without saving a result', t['error'])
        self.assertNotIn('signed in', t['error'])
        self.assertEqual(studio._why_failed({'error': 'LinkedIn needs a login: upload the PDF'}, None, '', '', 0, False),
                         'LinkedIn needs a login: upload the PDF')

    def test_long_stderr_does_not_hang(self):
        t0 = time.time()
        self.assertEqual(self.run_task('noisy')['status'], 'failed')
        self.assertLess(time.time() - t0, 20)

    def test_timeout_frees_the_queue(self):
        os.environ['JH_TASK_TIMEOUT'] = '2'
        for mode in ('hang', 'stubborn'):
            t0 = time.time()
            t = self.run_task(mode)
            self.assertLess(time.time() - t0, 25, mode)
            self.assertEqual(t['status'], 'failed')
            self.assertIn('without finishing', t['error'])

    def test_cancel_running_and_queued(self):
        os.environ['STUB_MODE'] = 'hang'
        tid = studio.create(dict(REQ), start=False)
        r = studio._claim()
        th = threading.Thread(target=studio._run, args=(tid, json.loads(r['request'])))
        th.start()
        for _ in range(100):
            if (studio.listing()[0].get('pid')):
                break
            time.sleep(.1)
        studio.cancel(tid)
        th.join(20)
        self.assertFalse(th.is_alive())
        t = studio.get(tid)
        self.assertEqual((t['status'], t['error']), ('cancelled', None))
        q = studio.create(dict(REQ), start=False)
        studio.cancel(q)
        self.assertIsNone(studio._claim())          # a cancelled task never starts
        self.assertEqual(studio.get(q)['status'], 'cancelled')

    def test_cancelled_before_it_had_a_pid(self):
        os.environ['STUB_MODE'] = 'hang'
        tid = studio.create(dict(REQ), start=False)
        r = studio._claim()
        studio.cancel(tid)
        t0 = time.time()
        studio._run(tid, json.loads(r['request']))
        self.assertLess(time.time() - t0, 20)
        self.assertEqual(studio.get(tid)['status'], 'cancelled')

    def test_restart(self):
        a, b, other = (studio.create(dict(REQ), start=False) for _ in range(3))
        p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)', f'Resume Studio task #{a}.'], start_new_session=True)
        stranger = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], start_new_session=True)
        try:
            with db.connect() as c:
                c.execute("UPDATE tasks SET status='running', pid=? WHERE id=?", (p.pid, a))
                c.execute("UPDATE tasks SET status='running', pid=?, result=? WHERE id=?", (stranger.pid, '{"resume_id": 1}', b))
            studio._recover()
            self.assertIsNotNone(p.wait(10))                      # the orphaned run is stopped
            self.assertIsNone(stranger.poll())                    # a reused pid is left alone
        finally:
            p.kill(); stranger.kill(); p.wait(); stranger.wait()
        self.assertIn('closed or restarted', studio.get(a)['error'])
        self.assertEqual(studio.get(b)['status'], 'done')         # it had finished its work
        self.assertEqual(studio.get(other)['status'], 'queued')   # still waiting its turn

    def test_failed_render_is_explained(self):
        tid = studio.create({'kind': 'render', 'resume_id': 999, 'template': 'modern'}, start=False)
        studio._claim()
        studio._run(tid, {'kind': 'render', 'resume_id': 999, 'template': 'modern'})
        self.assertIn('no such resume', studio.get(tid)['error'])
        self.assertNotIn('{', studio.get(tid)['error'])

    def test_a_task_can_never_submit_an_application(self):
        with mock.patch.dict(os.environ, {'JOB_HUNT_UNATTENDED': '0', 'CLAUDE_CODE_ENTRYPOINT': 'cli'}):
            env = studio.child_env()
        self.assertEqual(env['JOB_HUNT_UNATTENDED'], '1')
        for f in ('profile.yaml', 'answers.yaml'):
            shutil.copy(ROOT / 'templates' / f, TMP / 'home' / f)
        with db.connect() as c:
            jid, _ = db.upsert_job(c, {'platform': 'manual', 'native_id': 'gate', 'url': 'https://example.com/gate', 'title': 'Nurse',
                                       'company': 'Sample Trust', 'location': 'Leeds', 'description': 'x'})
            db.set_fields(c, jid, status='tailored')
        p = subprocess.run([*studio.JH, 'gate', jid, '--approved'], env=env, capture_output=True, text=True)
        r = json.loads(p.stdout)
        self.assertFalse(r['ok'])
        self.assertIn('unattended', ' '.join(r['reasons']))
        with db.connect() as c:
            self.assertEqual(db.get(c, jid)['status'], 'tailored')

    def test_bad_requests(self):
        for req, says in (({'kind': 'ats', 'job_description': 'x', 'upload': '../facts.yaml'}, 'bad upload'),
                          ({'kind': 'ats', 'job_description': 'x', 'upload': 'uploads/gone.pdf'}, 'add the file again'),
                          ({'kind': 'tailor', 'job_description': 'x' * 70000}, 'too long')):
            with self.assertRaises(ValueError) as cm:
                studio.create(req, start=False)
            self.assertIn(says, str(cm.exception))


class AnyComputer(unittest.TestCase):
    """Windows is simulated (its paths and missing `python3`), not run."""

    def test_uses_the_python_that_runs_the_server(self):
        with mock.patch.object(studio.sys, 'executable', '/opt/my tools/python3'), mock.patch.object(studio.shutil, 'which', lambda x: None):
            tools = studio.allowed_tools()
            p = studio._prompt(1, {'kind': 'tailor'})
        self.assertIn('Bash("/opt/my tools/python3":*)', tools)
        self.assertNotIn('Bash(python3:*)', tools)                 # no other Python
        self.assertIn('JH = "/opt/my tools/python3" "', p)
        self.assertEqual(sorted(t for t in tools if t.startswith('Bash')),
                         ['Bash("/opt/my tools/python3":*)', 'Bash(cp:*)', 'Bash(ls:*)', 'Bash(pdftotext:*)'])

    def test_windows_path(self):
        from pathlib import PureWindowsPath
        exe = r'C:\Program Files\Python312\python.exe'
        with mock.patch.object(studio.sys, 'executable', exe), mock.patch.object(studio, 'Path', PureWindowsPath):
            self.assertEqual(studio.python_cmd(), '"C:/Program Files/Python312/python.exe"')

    def test_python3_allowed_only_when_it_is_the_same_program(self):
        with mock.patch.object(studio.shutil, 'which', lambda x: sys.executable):
            self.assertIn('Bash(python3:*)', studio.allowed_tools())
        with mock.patch.object(studio.shutil, 'which', lambda x: '/bin/ls'):
            self.assertNotIn('Bash(python3:*)', studio.allowed_tools())

    def test_word_files_without_mac_tools(self):
        skill = (ROOT / 'skills' / 'studio' / 'SKILL.md').read_text(encoding='utf-8')
        self.assertNotIn('textutil', skill)
        doc = TMP / 'my resume.docx'
        with zipfile.ZipFile(doc, 'w') as z:
            z.writestr('word/document.xml', '<w:document><w:p><w:t>Zoë &amp; Co</w:t></w:p><w:p><w:t>Wound care</w:t></w:p></w:document>')
        import ats
        self.assertEqual(ats.text_of(doc).split('\n')[:2], ['Zoë & Co', 'Wound care'])
        if os.name != 'nt':
            cmd = re.search(r'^\s*`(Python -c "import zipfile.*) "<file>"`', skill, re.M).group(1)
            r = subprocess.run(cmd.replace('Python', studio.python_cmd(), 1) + f' "{doc}"', shell=True, capture_output=True, text=True,
                               encoding='utf-8', env={**os.environ, 'PYTHONUTF8': '1'})
            self.assertEqual(r.stdout.split('\n')[:2], ['Zoë & Co', 'Wound care'], r.stderr)


if __name__ == '__main__':
    unittest.main()
