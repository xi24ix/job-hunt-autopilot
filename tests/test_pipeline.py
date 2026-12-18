"""Interview pipeline moved by hand, on fictional data.
Run: JH_TEST_PDF=1 python3 -m unittest discover -s tests -v"""
import contextlib, datetime as dt, io, json, os, shutil, sys, tempfile, types, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
TMP = Path(tempfile.mkdtemp(prefix='jh-pipeline-test-'))
_PREV = None

import db, jh, features  # noqa: E402
from features import pipeline as P  # noqa: E402

CALLS = []
FAKE = types.ModuleType('features.fake_prep')
FAKE.after_outcome = lambda job_id, outcome: CALLS.append((job_id, outcome)) or {'seen': outcome}


def setUpModule():
    global _PREV
    _PREV = os.environ.get('JOB_HUNT_HOME')
    os.environ['JOB_HUNT_HOME'] = str(TMP)
    for f in ('facts.yaml', 'profile.yaml', 'answers.yaml'):
        shutil.copy(ROOT / 'templates' / f, TMP / f)
    features.modules()
    with db.connect():
        pass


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


N = [0]


def applied(company='Fictional Co', days_ago=3, outcome='no_response'):
    N[0] += 1
    when = (dt.datetime.now().astimezone() - dt.timedelta(days=days_ago)).isoformat(timespec='seconds')
    with db.connect() as c:
        jid, _ = db.upsert_job(c, {'platform': 'linkedin', 'native_id': f'p{N[0]}', 'url': f'https://example.com/jobs/{N[0]}',
                                   'title': f'Product Manager {N[0]}', 'company': f'{company} {N[0]}'})
        db.set_fields(c, jid, status='applied', applied_at=when, outcome=outcome, fit_score=77)
    return jid


class Base(unittest.TestCase):
    def setUp(self):
        CALLS.clear()
        self.mods = mock.patch.object(features, '_mods', [P, FAKE])   # only our module + a fake hook: no Studio tasks
        self.mods.start()
        with db.connect() as c:
            c.execute('DELETE FROM jobs'); c.execute('DELETE FROM events'); c.execute('DELETE FROM interviews')

    def tearDown(self):
        self.mods.stop()


class Stages(Base):
    def test_transitions_events_and_hook(self):
        jid = applied()
        r = P.set_stage(jid, 'screening', 'recruiter call')
        self.assertEqual((r['from'], r['stage'], r['outcome']), ('applied', 'screening', 'assessment'))
        self.assertEqual(CALLS, [(jid, 'assessment')])
        r = P.set_stage(jid, 'interview')
        self.assertEqual(r['outcome'], 'interview')
        self.assertIn((jid, 'interview'), CALLS)
        self.assertEqual(r['hooks'], {'fake_prep': {'seen': 'interview'}})
        CALLS.clear()
        r = P.set_stage(jid, 'final')            # same outcome: no hook
        self.assertEqual(r['outcome'], 'interview')
        self.assertEqual(CALLS, [])
        self.assertTrue(P.set_stage(jid, 'final')['unchanged'])
        P.set_stage(jid, 'offer'); P.set_stage(jid, 'accepted')
        with db.connect() as c:
            j = db.get(c, jid)
            ev = [json.loads(r['detail']) for r in c.execute("SELECT detail FROM events WHERE job_id=? AND kind='stage' ORDER BY id", (jid,))]
        self.assertEqual((j['stage'], j['outcome']), ('accepted', 'offer'))
        self.assertEqual([(e['from'], e['to']) for e in ev],
                         [('applied', 'screening'), ('screening', 'interview'), ('interview', 'final'), ('final', 'offer'),
                          ('offer', 'accepted')])
        self.assertEqual(ev[0]['note'], 'recruiter call')

    def test_interview_hook_even_when_outcome_already_interview(self):
        jid = applied(outcome='interview')       # recorded with the old `outcome` command
        self.assertEqual(P.effective({**self._row(jid)})[0], 'interview')
        P.set_stage(jid, 'screening')
        CALLS.clear()
        P.set_stage(jid, 'interview')
        self.assertEqual(CALLS, [(jid, 'interview')])

    def test_hook_failure_is_reported_not_raised(self):
        bad = types.ModuleType('features.broken')
        bad.after_outcome = lambda job_id, outcome: 1 / 0
        with mock.patch.object(features, '_mods', [P, bad]):
            r = P.set_stage(applied(), 'interview')
        self.assertTrue(r['ok'])
        self.assertIn('ZeroDivisionError', r['hooks']['broken']['error'])

    def test_invalid_stage(self):
        jid = applied()
        with self.assertRaises(ValueError):
            P.set_stage(jid, 'hired_and_promoted')
        with self.assertRaises(KeyError):
            P.set_stage('linkedin:nope', 'interview')
        self.assertEqual(P.set_stage(jid, 'Final round')['stage'], 'final')   # alias / spacing
        r = run('stage', jid, 'bogus')
        self.assertFalse(r['ok'])
        self.assertIn('unknown stage', r['error'])

    def test_closed_stages_and_withdrawn_keeps_outcome(self):
        a, b, g = applied(), applied(), applied()
        P.set_stage(a, 'rejected')
        P.set_stage(b, 'withdrawn')
        P.set_stage(g, 'ghosted')
        with db.connect() as c:
            self.assertEqual(db.get(c, a)['outcome'], 'rejected')
            self.assertEqual(db.get(c, b)['outcome'], 'no_response')
            self.assertEqual(db.get(c, g)['outcome'], 'no_response')
        self.assertEqual(P.board()['counts']['ghosted'], 1)

    def _row(self, jid):
        with db.connect() as c:
            return db.get(c, jid)


class OutcomeCompat(Base):
    def test_outcome_maps_to_stage(self):
        for outcome, stage in [('interview', 'interview'), ('offer', 'offer'), ('rejected', 'rejected'),
                               ('no_response', 'applied'), ('received', 'applied'), ('assessment', 'screening')]:
            jid = applied(outcome=outcome)
            with db.connect() as c:
                self.assertEqual(P.effective(db.get(c, jid))[0], stage, outcome)

    def test_later_outcome_command_overrides_stage(self):
        jid = applied()
        P.set_stage(jid, 'interview')
        with db.connect() as c:   # one second later, like `jh.py outcome <id> rejected`
            db.set_fields(c, jid, outcome='rejected',
                          outcome_at=(dt.datetime.now().astimezone() + dt.timedelta(seconds=2)).isoformat(timespec='seconds'))
        with db.connect() as c:
            self.assertEqual(P.effective(db.get(c, jid))[0], 'rejected')
        self.assertEqual(P.board()['counts']['rejected'], 1)

    def test_outcome_that_agrees_keeps_finer_stage(self):
        jid = applied()
        P.set_stage(jid, 'final')
        with db.connect() as c:
            db.set_fields(c, jid, outcome='interview',
                          outcome_at=(dt.datetime.now().astimezone() + dt.timedelta(seconds=2)).isoformat(timespec='seconds'))
            self.assertEqual(P.effective(db.get(c, jid))[0], 'final')

    def test_jh_outcome_still_works(self):
        jid = applied()
        r = run('outcome', jid, 'offer')
        self.assertTrue(r['ok'])
        self.assertEqual(CALLS, [(jid, 'offer')])
        self.assertEqual(P.board()['counts']['offer'], 1)


class Interviews(Base):
    def test_crud_and_next_step(self):
        jid = applied()
        soon = (dt.datetime.now() + dt.timedelta(days=3)).replace(microsecond=0).isoformat()
        later = (dt.datetime.now() + dt.timedelta(days=9)).date().isoformat()
        r = P.add_interview(jid, later, 'onsite', 'Panel')
        self.assertEqual(r['interview']['round'], 1)
        self.assertEqual(r['suggested_stage'], 'interview')
        r2 = run('interview-add', jid, '--at', soon, '--kind', 'phone', '--with', 'Dana Example', '--notes', 'intro')
        self.assertEqual(r2['interview']['round'], 2)
        with db.connect() as c:
            j = db.get(c, jid)
        self.assertEqual(j['next_step_at'], r2['interview']['at'])           # earliest upcoming pending one
        self.assertIn('Dana Example', j['next_step'])
        u = P.update_interview(r2['interview']['id'], result='passed', notes='went well')
        self.assertEqual((u['interview']['result'], u['interview']['notes']), ('passed', 'went well'))
        with db.connect() as c:
            self.assertEqual(db.get(c, jid)['next_step_at'], later)          # passed -> next pending one
        L = P.interviews(jid)
        self.assertEqual([i['kind'] for i in L['interviews']], ['phone', 'onsite'])
        P.delete_interview(r['interview']['id'])
        self.assertEqual(len(P.interviews(jid)['interviews']), 1)
        with db.connect() as c:
            j = db.get(c, jid)
            n = c.execute("SELECT COUNT(*) FROM events WHERE job_id=? AND kind='interview'", (jid,)).fetchone()[0]
        self.assertIsNone(j['next_step_at'])
        self.assertEqual(n, 4)

    def test_manual_next_step_is_kept(self):
        jid = applied()
        P.set_next(jid, 'Send references', (dt.date.today() + dt.timedelta(days=1)).isoformat(), 'Sam Recruiter')
        P.add_interview(jid, (dt.date.today() + dt.timedelta(days=5)).isoformat(), 'video')
        with db.connect() as c:
            j = db.get(c, jid)
        self.assertEqual((j['next_step'], j['contact']), ('Send references', 'Sam Recruiter'))

    def test_validation(self):
        jid = applied()
        with self.assertRaises(ValueError):
            P.add_interview(jid, 'next tuesday', 'video')
        with self.assertRaises(ValueError):
            P.add_interview(jid, '2027-01-05T10:00', 'carrier_pigeon')
        with self.assertRaises(ValueError):
            P.add_interview(jid, None, 'video')
        iid = P.add_interview(jid, '2027-01-05T10:00Z', 'take-home')['interview']['id']
        with self.assertRaises(ValueError):
            P.update_interview(iid, result='maybe')
        with self.assertRaises(KeyError):
            P.update_interview(99999, result='passed')
        self.assertFalse(run('interview-update', str(iid), '--result', 'maybe')['ok'])


class Board(Base):
    def test_grouping_counts_and_ghost_suggestion(self):
        a, b, c_, old = applied(), applied(), applied(), applied(days_ago=45)
        P.set_stage(b, 'interview')
        P.set_stage(c_, 'rejected')
        P.add_interview(b, (dt.date.today() + dt.timedelta(days=2)).isoformat(), 'video')
        r = run('pipeline')
        self.assertEqual([c['stage'] for c in r['columns']], P.ALL)
        self.assertEqual((r['counts']['applied'], r['counts']['interview'], r['counts']['rejected']), (2, 1, 1))
        self.assertEqual(r['total'], 4)
        self.assertEqual(r['suggest_ghosted'], [old])
        self.assertEqual(r['ghost_after_days'], 30)
        job = r['columns'][2]['jobs'][0]
        for k in ('id', 'title', 'company', 'platform', 'applied_at', 'stage_at', 'days_in_stage', 'next_step', 'next_step_at',
                  'interviews_count', 'fit', 'resume_url'):
            self.assertIn(k, job)
        self.assertEqual((job['interviews_count'], job['fit'], job['days_in_stage']), (1, 77, 0))
        self.assertEqual(P.board(ghost_after=60)['suggest_ghosted'], [])
        self.assertEqual(P.board(q=f'Fictional Co {N[0]}')['total'], 1)
        with db.connect() as c:   # ghosted is only suggested, never set
            self.assertIsNone(db.get(c, old)['stage'])

    def test_routes(self):
        from dashboard import server
        jid = applied()
        server._ROUTES = None
        r = server.feature_route('POST', f'/api/job/{jid}/stage', {}, {'stage': 'interview', 'note': 'yay', 'contact': 'Dana'})
        self.assertEqual(r['stage'], 'interview')
        r = server.feature_route('POST', f'/api/job/{jid}/interviews', {}, {'at': '2027-02-01T09:30', 'kind': 'onsite',
                                                                           'with_whom': 'Panel'})
        iid = r['interview']['id']
        r = server.feature_route('POST', f'/api/interviews/{iid}', {}, {'result': 'passed'})
        self.assertEqual(r['interview']['result'], 'passed')
        r = server.feature_route('GET', f'/api/job/{jid}/interviews', {}, None)
        self.assertEqual((r['contact'], len(r['interviews'])), ('Dana', 1))
        r = server.feature_route('GET', '/api/pipeline', {}, None)
        self.assertEqual(r['counts']['interview'], 1)
        with self.assertRaises(ValueError):
            server.feature_route('POST', f'/api/job/{jid}/stage', {}, {'stage': 'nope'})
        server._ROUTES = None


if __name__ == '__main__':
    unittest.main()
