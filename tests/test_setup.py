"""First-run setup, broken config files, missing tools, unplugged drives. Every command runs with HOME and JOB_HUNT_HOME in a
temp folder. Run: python3 -m unittest discover -s tests -v"""
import json, os, shutil, subprocess, sys, tempfile, unittest, zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
JH = ROOT / 'scripts' / 'jh.py'

import yaml  # noqa: E402
import jh, paths, yamledit  # noqa: E402

FACTS = '''person:
  name: Amina Okafor
  contact: [{text: amina.okafor@example.com}]
jobs:
  - id: ward
    title: Staff Nurse
    company: Fictional General Hospital
    start: Jan 2020
    end: Present
    bullets:
      care: "Cared for 12 patients per shift."
skills:
  clinical: {name: Clinical, items: [Triage]}
variants:
  Nurse: {file: Amina-Okafor-Nurse, title: Staff Nurse, jobs: [{job: ward, bullets: [ward.care]}]}
'''


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='jh setup test ')).resolve()   # a space, like many real folders
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = self.tmp / 'My Jobs'
        for p in (mock.patch.dict(os.environ, {'JOB_HUNT_HOME': str(self.home), 'HOME': str(self.tmp), 'USERPROFILE': str(self.tmp)}),
                  mock.patch.object(paths, 'POINTER', self.tmp / '.job-hunt' / 'home'),
                  mock.patch.object(jh, 'tool_problems', lambda res=None: []),
                  mock.patch('studio.auth_status', lambda: {'ok': False, 'method': None, 'detail': 'not signed in'})):
            p.start(); self.addCleanup(p.stop)

    def cli(self, *a, env=None, stdin=None):
        r = subprocess.run([sys.executable, str(JH), *a], capture_output=True, env={**os.environ, **(env or {})}, input=stdin)
        return r.returncode, r.stdout.decode('utf-8'), r.stderr.decode('utf-8', 'replace')

    def init(self):
        res, code = jh.init_home()
        self.assertEqual(code, 0, res)

    def items(self):
        s = jh.setup_status()
        return s, {i['key']: i for i in s['items']}


class Init(Base):
    def setUp(self):
        super().setUp()
        os.environ.pop('JOB_HUNT_HOME')

    def test_creates_folder_and_remembers_it(self):
        res, code = jh.init_home(' "~/Job Hunt" ')
        self.assertEqual(code, 0, res)
        self.assertEqual(paths.home(), self.tmp / 'Job Hunt')
        self.assertEqual(sorted(res['copied_templates']), ['answers.yaml', 'facts.yaml', 'profile.yaml'])
        (self.tmp / 'Job Hunt' / 'facts.yaml').write_text(FACTS, encoding='utf-8')
        self.assertEqual(jh.init_home('~/Job Hunt')[0]['copied_templates'], [])   # never overwrites
        self.assertIn('Amina', (self.tmp / 'Job Hunt' / 'facts.yaml').read_text(encoding='utf-8'))

    def test_failed_init_keeps_the_old_location(self):
        jh.init_home(str(self.tmp / 'good'))
        (self.tmp / 'file').write_text('x')
        for bad in (self.tmp / 'file' / 'sub', self.tmp / 'file', ROOT / 'mine'):
            res, code = jh.init_home(str(bad))
            self.assertEqual(code, 1)
            self.assertIn('~/JobHunt', res['error'])
            self.assertEqual(paths.home(), self.tmp / 'good')

    def test_shared_folder_gets_its_own_subfolder(self):
        docs = self.tmp / 'Documents'
        docs.mkdir(); (docs / 'taxes.txt').write_text('x')
        res, _ = jh.init_home(str(docs))
        self.assertEqual(Path(res['home']), docs / 'JobHunt')
        self.assertTrue(res['notes'])
        self.assertEqual(sorted(x.name for x in docs.iterdir()), ['JobHunt', 'taxes.txt'])

    def test_moved_folder_is_reused(self):
        jh.init_home(str(self.tmp / 'a'))
        (self.tmp / 'a').rename(self.tmp / 'b')
        self.assertIn('was not found', paths.home_problem())
        res, _ = jh.init_home(str(self.tmp / 'b'))
        self.assertEqual((Path(res['home']), res['copied_templates']), (self.tmp / 'b', []))


class MissingFolder(Base):
    def test_unplugged_drive_is_explained_and_not_recreated(self):
        s, it = self.items()
        self.assertEqual(s['next'], 'folder')
        self.assertIn('connect the drive', it['folder']['detail'])
        for cmd in (['stats'], ['mark', 'chrome', 'ok'], ['privacy'], ['export-all'], ['settings'], ['validate-facts']):
            code, out, err = self.cli(*cmd)
            self.assertEqual(code, 1, cmd)
            self.assertIn('was not found', json.loads(out)['error'])
            self.assertNotIn('Traceback', err)
        self.assertFalse(self.home.exists())


class Checklist(Base):
    def setUp(self):
        super().setUp()
        self.init()

    def test_marks(self):
        for bad in ([], ['chrome'], ['chrome', 'done'], ['tools', 'ok'], ['nonsense', 'ok']):
            self.assertEqual(jh.mark(bad)[1], 1, bad)
        jh.mark(['claude_login', 'skipped']); jh.mark(['answers', 'ok']); jh.mark(['chrome', 'skipped'])
        _, it = self.items()
        self.assertEqual(it['claude_login']['state'], 'skipped')
        self.assertEqual(it['answers']['state'], 'ok')          # blank fields no longer hold up setup for ever
        self.assertIn('left blank', it['answers']['detail'])
        self.assertEqual(it['login.linkedin']['state'], 'skipped')   # needs Chrome
        self.assertEqual(it['login.linkedin']['label'], 'Signed in to LinkedIn')

    def test_damaged_setup_file(self):
        jh._setup_file().write_text('{')
        self.items()
        self.assertEqual(jh.mark(['chrome', 'ok'])[1], 0)
        self.assertEqual(self.items()[1]['chrome']['state'], 'ok')

    def test_sample_until_replaced(self):
        self.assertIn('sample', self.items()[1]['resume']['detail'])
        # the header comment of the template still says "Sample Candidate": only the content counts
        (self.home / 'facts.yaml').write_text('# This sample is fictional ("Sample Candidate")\n' + FACTS, encoding='utf-8')
        _, it = self.items()
        self.assertEqual((it['resume']['state'], it['facts_valid']['state']), ('ok', 'ok'), it['facts_valid'])
        (self.home / 'facts.yaml').write_text(FACTS.replace('amina.okafor@', 'sample.candidate@'), encoding='utf-8')
        self.assertIn('fictional sample', self.items()[1]['facts_valid']['detail'])

    def test_variants_must_be_the_users_own(self):
        (self.home / 'resumes' / 'Sample-Candidate-PM.pdf').write_bytes(b'x')
        (self.home / 'resumes' / '._Amina-Okafor-Nurse.pdf').write_bytes(b'x')   # macOS leaves these on USB drives
        (self.home / 'facts.yaml').write_text(FACTS, encoding='utf-8')
        self.assertEqual(self.items()[1]['variants']['state'], 'todo')
        pdf = self.home / 'resumes' / 'Amina-Okafor-Nurse.pdf'
        pdf.write_bytes(b'x')
        self.assertEqual(self.items()[1]['variants']['state'], 'ok')
        os.utime(pdf, (1, 1))
        self.assertIn('again', self.items()[1]['variants']['detail'])

    def test_preferences_names_what_is_left(self):
        self.assertIn('candidate.base_city', self.items()[1]['preferences']['detail'])
        (self.home / 'facts.yaml').write_text(FACTS, encoding='utf-8')
        self.assertIn('"PM"', self.items()[1]['preferences']['detail'])   # a resume version that does not exist

    def test_missing_file_is_added_back(self):
        (self.home / 'answers.yaml').unlink()
        self.assertIn('answers.yaml', self.items()[1]['folder']['detail'])
        self.assertEqual(jh.init_home()[0]['copied_templates'], ['answers.yaml'])


class BrokenFiles(Base):
    CASES = [('person:\n  name: "A\n', 'never closed'), ('a:\n\tb: 1\n', 'tab'), ('jobs:\n  - title: Led: the team\n', 'double quotes'),
             ('', 'empty'), ('just words', 'name: value')]

    def test_every_file_and_command(self):
        self.init()
        for name, cmd in (('facts.yaml', ['validate-facts']), ('profile.yaml', ['settings']), ('answers.yaml', ['answers-todo'])):
            good = (self.home / name).read_bytes()
            for text, want in self.CASES:
                (self.home / name).write_text(text, encoding='utf-8')
                probs = ' '.join(jh.doctor()['problems'])
                self.assertIn(name, probs); self.assertIn(want, probs)
                self.items()
                code, out, err = self.cli(*cmd)
                self.assertEqual(code, 1, (name, text))
                self.assertIn(want, out); self.assertNotIn('Traceback', err)
            (self.home / name).write_text('a: é', encoding='utf-16')
            self.assertIn('UTF-8', yamledit.problem(self.home / name))
            (self.home / name).write_bytes(good)

    def test_wrong_layout_in_facts(self):
        for text, want in (('person: {name: A}\njobs:\n  - title: x\n', 'needs an id'),
                           (FACTS.replace('    bullets:\n      care: "', '    bullets: "'), 'short_key'),
                           (FACTS.replace('skills:\n  clinical: {name: Clinical, items: [Triage]}', 'skills: Triage'), 'skills'),
                           ('person: {name: A}\njobs:\n', 'jobs: []')):
            self.assertIn(want, ' '.join(jh.facts_problems(yaml.safe_load(text))), text)
        self.assertEqual(jh.facts_problems(yaml.safe_load(FACTS)), [])
        self.assertEqual(jh.facts_problems({'person': {'name': 'A', 'contact': [{'text': 'a'}]}, 'jobs': []}), [])
        # shapes people naturally write, which the resume builder accepts too
        plain = {'person': {'name': 'A', 'contact': ['a@example.com', '+1 555 0100']}, 'skills': {'clinical': ['Triage']},
                 'jobs': [{'id': 'w', 'title': 'Nurse', 'company': 'B', 'start': '2020', 'end': '2021', 'bullets': ['Cared for patients.']}]}
        self.assertEqual(jh.facts_problems(plain), [])

    def test_windows_file_with_bom(self):
        self.init()
        f = self.home / 'answers.yaml'
        f.write_bytes(b'\xef\xbb\xbfidentity:\r\n  city: ASK   # where you live\r\n')
        yamledit.set_path(f, 'identity.city', 'Łódź')
        self.assertEqual(f.read_text(encoding='utf-8'), 'identity:\n  city: "Łódź"   # where you live\n')


class Commands(Base):
    def test_missing_arguments_show_usage(self):
        self.init()
        for cmd in ('score', 'tailor'):
            code, out, err = self.cli(cmd)
            self.assertEqual(code, 1)
            self.assertIn(f'Usage: jh.py {cmd} ', json.loads(out)['error'])
            self.assertNotIn('Traceback', err)
        self.assertIn('whole number', self.cli('cost', 'abc')[1])
        self.assertIn('PM', json.loads(self.cli('build-variants', 'nope')[1])['error'])

    def test_other_text_encoding(self):
        """Windows and some Linux setups do not use UTF-8 by default."""
        self.init()
        env = {'LC_ALL': 'C', 'PYTHONCOERCECLOCALE': '0', 'PYTHONUTF8': '0'}
        code, out, err = self.cli('set-answer', 'identity.city', 'Łódź', env=env)
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)['value'], 'Łódź')
        self.assertIn('Łódź', (self.home / 'answers.yaml').read_text(encoding='utf-8'))

    def test_missing_poppler_and_packages(self):
        self.init()
        with mock.patch.object(jh.shutil, 'which', lambda x: None):
            msg, expected = jh.explain(FileNotFoundError(2, 'No such file', 'pdfinfo'), 'build-variants')
        self.assertTrue(expected and 'Poppler' in msg, msg)

    def test_install_command_fits_this_python(self):
        real = Path.exists
        with mock.patch.object(sys, 'prefix', sys.base_prefix), \
                mock.patch.object(Path, 'exists', lambda p: p.name == 'EXTERNALLY-MANAGED' or real(p)):
            self.assertIn('--user --break-system-packages pyyaml', jh._pip('pyyaml'))   # Homebrew, Debian, Ubuntu refuse without it
        with mock.patch.object(sys, 'prefix', '/venv'):
            self.assertNotIn('--user', jh._pip('pyyaml'))
        with mock.patch.object(sys, 'executable', r'C:\Program Files\Python\python.exe'):
            self.assertTrue(jh._pip('pyyaml').startswith('"C:'))

    def test_dashboard_port(self):
        import http.server, threading
        self.init()
        here = {'home': str(self.home)}

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200); self.end_headers(); self.wfile.write(json.dumps(here).encode())

            def log_message(self, *a):
                pass
        s = http.server.HTTPServer(('127.0.0.1', 0), H)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close); self.addCleanup(s.shutdown)
        port = str(s.server_port)
        self.assertTrue(json.loads(self.cli('dashboard', port)[1])['already_running'])
        here['home'] = '/another/folder'
        self.assertIn('another program', json.loads(self.cli('dashboard', port)[1])['error'])
        self.assertIn('not a port', json.loads(self.cli('dashboard', 'abc')[1])['error'])


class SettingsForBeginners(Base):
    def setUp(self):
        super().setUp()
        self.init()
        from features import settings
        self.s = settings
        settings._session['last_change'] = None

    def prof(self):
        return yaml.safe_load((self.home / 'profile.yaml').read_text(encoding='utf-8'))

    def test_saving_clears_the_change_marker(self):
        r = self.s.apply({'candidate.base_city': 'Leeds', 'salary_floor.onsite.monthly': 3000, 'role_families.0.queries': ['nurse']})
        self.assertTrue(r['ok'], r)
        left = yamledit.marked((self.home / 'profile.yaml').read_text(encoding='utf-8'))
        for k in ('candidate.base_city', 'salary_floor.onsite', 'role_families'):
            self.assertNotIn(k, left)
        self.assertIn('candidate.country', left)

    def test_removing_a_family_searched_as_remote(self):
        fams = self.prof()['role_families'] + [{'label': 'Data Analyst', 'key': '', 'priority': 2, 'variant': 'PM', 'queries': ['data analyst']}]
        r = self.s.apply({'role_families': fams})
        self.assertTrue(r['ok'], r)
        self.assertEqual(self.prof()['role_families'][1]['key'], 'data_analyst')   # made from the name
        r = self.s.apply({'role_families': self.prof()['role_families'][1:]})       # "product" is also in remote_families
        self.assertTrue(r['ok'], r)
        self.assertEqual(self.prof()['remote_families'], [])
        self.assertTrue(any('product' in w for w in r['warnings']))

    def test_nationality_can_be_added(self):
        self.assertTrue(self.s.apply({'candidate.nationality': 'Kenyan'})['ok'])
        self.assertEqual(self.prof()['candidate']['nationality'], 'Kenyan')

    def test_check_profile(self):
        self.assertEqual(self.s.check_profile(self.prof(), ['PM']), [])
        msgs = ' '.join(self.s.check_profile({'caps': {'per_day_total': 5}}))
        for want in ('per_platform_per_day', 'thresholds', 'role families', 'no platform'):
            self.assertIn(want, msgs)
        for f in (ROOT / 'examples').glob('[!.]*.yaml'):
            self.assertEqual(self.s.check_profile(yaml.safe_load(f.read_text(encoding='utf-8'))), [], f.name)


class PrivacySafety(Base):
    def test_folder_name_with_symbols(self):
        os.environ['JOB_HUNT_HOME'] = str(self.tmp / 'Jobs #1 100%')
        self.init()
        from features import privacy
        import db
        with db.connect() as c:
            db.upsert_job(c, {'platform': 'linkedin', 'native_id': '1', 'url': 'https://example.com/1', 'title': 'Nurse', 'company': 'Fictional'})
        self.assertEqual(next(x for x in privacy.inventory()['stored'] if x['kind'] == 'jobs')['count'], 1)

    def test_everything_is_refused_when_the_folder_is_the_whole_home(self):
        from features import privacy
        os.environ['JOB_HUNT_HOME'] = str(self.tmp)
        (self.tmp / 'photo.jpg').write_text('x')
        for fn in (lambda: privacy.wipe('all', 'WIPE ALL'), privacy.export_all):
            with self.assertRaises(ValueError):
                fn()
        self.assertTrue((self.tmp / 'photo.jpg').exists())

    def test_export_with_a_very_old_file_date(self):
        self.init()
        f = self.home / 'old.txt'
        f.write_text('x'); os.utime(f, (0, 0))   # some USB drives and unzipped files carry 1970 dates
        from features import privacy
        with zipfile.ZipFile(privacy.export_all()['path']) as z:
            self.assertIn('old.txt', z.namelist())


if __name__ == '__main__':
    unittest.main()
