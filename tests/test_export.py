"""Export views as Markdown / JSON, and the dashboard download wrapper, on fictional data.
Run: JH_TEST_PDF=1 python3 -m unittest discover -s tests -v"""
import contextlib, io, json, os, shutil, sys, tempfile, threading, unittest, urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
TMP = Path(tempfile.mkdtemp(prefix='jh-export-test-'))
_PREV = None

import db, jh, features  # noqa: E402
from features import export as E  # noqa: E402

JID = None


def setUpModule():
    global _PREV, JID
    _PREV = os.environ.get('JOB_HUNT_HOME')
    os.environ['JOB_HUNT_HOME'] = str(TMP)
    for f in ('facts.yaml', 'profile.yaml', 'answers.yaml'):
        shutil.copy(ROOT / 'templates' / f, TMP / f)
    from features import apply_safety as S, pipeline as P, qa as Q
    import answers
    with db.connect() as c:
        JID, _ = db.upsert_job(c, {'platform': 'linkedin', 'native_id': 'ex1', 'url': 'https://example.com/jobs/ex1',
                                   'title': 'Product Manager', 'company': 'Fictional Co | Labs', 'location': 'Dubai',
                                   'description': 'Own the roadmap for a fictional wallet app.'})
        d = db.job_dir(JID)
        (d / 'Sample-Candidate-Resume.pdf').write_bytes(b'%PDF-1.4 fake')
        rel = str((d / 'Sample-Candidate-Resume.pdf').relative_to(TMP))
        rid = db.add_resume(c, kind='tailored', name='PM', title='Product Manager', template='modern', pdf_path=rel,
                            job_id=JID, job_title='Product Manager', company='Fictional Co | Labs', ats_score=81)
        db.set_fields(c, JID, status='applying', fit_score=82, ats_after=81, resume_path=rel, resume_id=rid)
        S.start(c, JID)
        S.add_fields(c, JID, [{'label': 'Notice period', 'value': '30 days', 'source': 'bank'},
                              {'label': 'Password', 'value': 'hunter2', 'type': 'password'}])
        db.set_fields(c, JID, status='applied', applied_at=db.now(), evidence='Your application was sent', outcome='no_response')
        S.finish(c, JID, 'Your application was sent')
        answers.log(c, JID, 'Do you have a driving license?', '', 'needs_you')
        answers.log(c, JID, 'Notice period?', '30 days', 'bank')
        other, _ = db.upsert_job(c, {'platform': 'bayt', 'native_id': 'ex2', 'url': 'https://example.com/jobs/ex2',
                                     'title': 'Data Analyst', 'company': 'Contoso Example'})
        db.set_fields(c, other, status='filtered_out', status_reason='location')
    P.set_stage(JID, 'screening', 'recruiter call')
    P.add_interview(JID, '2027-01-05T10:00', 'video', 'Dana Example')
    Q.add('Are you willing to travel 20% of the time?', 'Yes')


def tearDownModule():
    if _PREV is None:
        os.environ.pop('JOB_HUNT_HOME', None)
    else:
        os.environ['JOB_HUNT_HOME'] = _PREV
    shutil.rmtree(TMP, ignore_errors=True)


def run(*args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            jh.main(list(args))
        except SystemExit:
            pass
    return json.loads(buf.getvalue())


class Views(unittest.TestCase):
    def test_every_view_both_formats(self):
        for v in E.VIEWS:
            md = E.export(v, 'md')
            self.assertTrue(md['body'].startswith(f'# {E.TITLES[v]}\n'), v)
            self.assertEqual(md['mime'], 'text/markdown; charset=utf-8')
            self.assertRegex(md['filename'], rf'^{v}-\d{{4}}-\d{{2}}-\d{{2}}\.md$')
            js = E.export(v, 'json')
            data = json.loads(js['body'])
            self.assertEqual(list(data), ['view', 'version', 'exported_at', 'filters', 'count', 'items'], v)
            self.assertEqual((data['view'], data['version'], data['count']), (v, 1, len(data['items'])))
            self.assertTrue(js['filename'].endswith('.json'))

    def test_applied(self):
        data = json.loads(E.export('applied', 'json')['body'])
        self.assertEqual(data['count'], 1)
        it = data['items'][0]
        self.assertEqual(list(it), E.FIELDS['applied'])
        self.assertEqual((it['stage'], it['outcome'], it['resume'], it['resume_template']),
                         ('screening', 'assessment', 'Sample-Candidate-Resume.pdf', 'modern'))
        md = E.export('applied', 'md')['body']
        self.assertIn('| Applied | Role | Company |', md)
        self.assertIn('Fictional Co \\| Labs', md)          # pipes escaped in tables
        self.assertIn('Video interview (round 1) with Dana Example · 2027-01-05', md)
        self.assertEqual(json.loads(E.export('applied', 'json', {'stage': 'offer'})['body'])['count'], 0)
        self.assertEqual(json.loads(E.export('applied', 'json', {'platform': 'bayt'})['body'])['count'], 0)

    def test_pipeline_jobs_questions(self):
        p = json.loads(E.export('pipeline', 'json')['body'])
        self.assertEqual(next(c for c in p['items'] if c['stage'] == 'screening')['count'], 1)
        self.assertIn('## Screening (1)', E.export('pipeline', 'md')['body'])
        j = json.loads(E.export('jobs', 'json', {'status': 'closed'})['body'])
        self.assertEqual([i['status'] for i in j['items']], ['filtered_out'])
        self.assertEqual(json.loads(E.export('jobs', 'json')['body'])['count'], 2)
        q = json.loads(E.export('questions', 'json')['body'])
        self.assertEqual(sorted(i['state'] for i in q['items']), ['answered', 'open'])
        md = E.export('questions', 'md')['body']
        self.assertIn('## Waiting for you (1)', md)
        self.assertIn('## Answered (1)', md)
        self.assertEqual(json.loads(E.export('questions', 'json', {'state': 'open'})['body'])['count'], 1)

    def test_answers_resumes_receipts(self):
        a = json.loads(E.export('answers', 'json')['body'])
        learned = [i for i in a['items'] if i['section'] == 'learned']
        self.assertEqual(learned[0]['answer'], 'Yes')
        md = E.export('answers', 'md')['body']
        self.assertIn('## Work authorization', md)
        self.assertIn('not set yet (ASK)', md)
        self.assertIn('Are you willing to travel 20% of the time?', md)
        r = json.loads(E.export('resumes', 'json')['body'])
        self.assertTrue(r['items'][0]['exists'])
        self.assertTrue(r['items'][0]['path'].endswith('Sample-Candidate-Resume.pdf'))
        rc = json.loads(E.export('receipts', 'json', {'job': JID})['body'])
        self.assertEqual(rc['count'], 1)
        fields = {f['label']: f['value'] for f in rc['items'][0]['fields']}
        self.assertEqual(fields['Notice period'], '30 days')
        self.assertNotEqual(fields['Password'], 'hunter2')
        md = E.export('receipts', 'md')['body']
        for s in ('## Product Manager at Fictional Co', '### Fields sent', '### Confirmation', '> Your application was sent',
                  'Job description as posted'):
            self.assertIn(s, md)
        with self.assertRaises(KeyError):
            E.export('receipts', 'md', {'job': 'linkedin:nothing'})

    def test_insights_activity_followups(self):
        ins = json.loads(E.export('insights', 'json')['body'])
        names = [t['name'] for t in ins['items']]
        for n in ('kpi', 'funnel', 'by_platform', 'pipeline'):
            self.assertIn(n, names)
        self.assertIn('## Funnel', E.export('insights', 'md')['body'])
        act = json.loads(E.export('activity', 'json', {'kind': 'stage'})['body'])
        self.assertEqual(act['items'][0]['detail']['to'], 'screening')
        self.assertIn('| When | What | Job | Detail |', E.export('activity', 'md')['body'])
        f = json.loads(E.export('followups', 'json', {'all': '1'})['body'])
        self.assertIsInstance(f['items'], list)

    def test_missing_feature_exports_empty(self):
        mods = [m for m in features.modules() if not m.__name__.endswith(('.followups', '.pipeline'))]
        with mock.patch.object(features, '_mods', mods):
            f = json.loads(E.export('followups', 'json')['body'])
            self.assertEqual((f['count'], f['items']), (0, []))
            self.assertIn('not available', E.export('followups', 'md')['body'])
            self.assertEqual(json.loads(E.export('pipeline', 'json')['body'])['items'], [])
            self.assertIsNone(json.loads(E.export('applied', 'json')['body'])['items'][0]['stage'])

    def test_bad_view_or_format(self):
        with self.assertRaises(ValueError):
            E.export('everything', 'md')
        with self.assertRaises(ValueError):
            E.export('applied', 'pdf')

    def test_cli_writes_file(self):
        r = run('export', 'applied', '--format', 'json')
        self.assertTrue(r['ok'])
        p = Path(r['path'])
        self.assertEqual(p.parent, TMP / 'exports')
        self.assertRegex(p.name, r'^applied-\d{4}-\d{2}-\d{2}\.json$')
        self.assertEqual(json.loads(p.read_text())['count'], 1)
        out = TMP / 'mine.md'
        r = run('export', 'questions', '--out', str(out), '--state', 'open')
        self.assertTrue(out.read_text().startswith('# Form questions'))
        self.assertIn('state: open', out.read_text())
        self.assertFalse(run('export', 'nope')['ok'])


class Download(unittest.TestCase):
    """The real request handler on an ephemeral localhost port (temp data folder only)."""

    @classmethod
    def setUpClass(cls):
        from http.server import ThreadingHTTPServer
        from dashboard import server
        server._ROUTES = None
        cls.httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.H)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def get(self, path):
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{self.port}{path}', timeout=10) as r:
                return r.status, dict(r.headers), r.read().decode()
        except urllib.error.HTTPError as ex:
            return ex.code, dict(ex.headers), ex.read().decode()

    def test_attachment(self):
        code, h, body = self.get('/api/export?view=applied&format=md')
        self.assertEqual(code, 200)
        self.assertRegex(h['Content-Disposition'], r'^attachment; filename="applied-\d{4}-\d{2}-\d{2}\.md"$')
        self.assertTrue(h['Content-Type'].startswith('text/markdown'))
        self.assertTrue(body.startswith('# Applications'))
        code, h, body = self.get('/api/export?view=pipeline&format=json&stage=screening')
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)['filters'], {'stage': 'screening'})

    def test_bad_request(self):
        code, _, body = self.get('/api/export?view=nope')
        self.assertEqual(code, 400)
        self.assertIn('unknown view', body)

    def test_plain_json_routes_unchanged(self):
        code, h, body = self.get('/api/pipeline')
        self.assertEqual(code, 200)
        self.assertNotIn('Content-Disposition', h)
        self.assertIn('columns', json.loads(body))


if __name__ == '__main__':
    unittest.main()
