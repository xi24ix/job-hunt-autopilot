"""First and catch-up searches: how far back, and that their older jobs are kept. Run: python3 -m unittest discover -s tests -v"""
import datetime as dt, os, shutil, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
import db, jh, rules  # noqa: E402
from features import job_quality, lookback  # noqa: E402

NOW = dt.datetime.now(dt.timezone.utc)


def ago(**kw):
    return (NOW - dt.timedelta(**kw)).isoformat()


class Lookback(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='jh-lookback-'))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for n in ('profile', 'facts', 'answers'):
            shutil.copy(ROOT / 'templates' / f'{n}.yaml', self.tmp / f'{n}.yaml')
        p = mock.patch.dict(os.environ, {'JOB_HUNT_HOME': str(self.tmp), 'HOME': str(self.tmp)})
        p.start(); self.addCleanup(p.stop)

    def job(self, n, days, **kw):
        return {'platform': 'bayt', 'native_id': str(n), 'url': f'https://example.com/{n}', 'title': 'Product Manager',
                'company': f'Fabrikam {n}', 'location': 'Dubai', 'work_mode': 'onsite', 'posted_at': ago(days=days),
                'description': 'Own the roadmap and backlog for our shop app. ' * 10, **kw}

    def searched(self, platform, window=1, **when):
        with db.connect() as c:
            c.execute('INSERT INTO searches(platform, at, days) VALUES(?,?,?)', (platform, ago(**when), window))

    def plan(self, platform='bayt'):
        with db.connect() as c:
            return lookback.plan(c, platform)

    def test_first_then_daily_then_catch_up(self):
        first = self.plan()
        self.assertEqual((first['first'], first['days'], first['widen_to'], first['min_jobs']), (True, 7, 30, 10))
        for when, days in (({'hours': 2}, 1), ({'hours': 24, 'minutes': 10}, 1), ({'hours': 24, 'minutes': 40}, 2), ({'hours': 30}, 2), ({'days': 9}, 9), ({'days': 90}, 30)):
            with db.connect() as c:
                c.execute('DELETE FROM searches')
            self.searched('bayt', **when)
            self.assertEqual((self.plan()['days'], self.plan()['first']), (days, False), when)
        self.assertTrue(self.plan('linkedin')['first'])         # each platform on its own

    def test_first_search_keeps_older_jobs_and_daily_runs_do_not(self):
        r = jh.cmd_add([self.job(1, 12), self.job(2, 45)])
        self.assertEqual((r['to_score'], r['filtered_out']), (1, 1), r)
        self.assertIn('your limit is 30', next(x for x in r['jobs'] if x['status'] == 'filtered_out')['reason'])
        self.searched('bayt', hours=20)
        r = jh.cmd_add([self.job(3, 12), self.job(4, 1)])
        self.assertEqual((r['to_score'], r['filtered_out']), (1, 1), r)
        self.assertIn('your limit is 3', next(x for x in r['jobs'] if x['status'] == 'filtered_out')['reason'])

    def test_kept_job_is_not_dropped_or_flagged_stale_later(self):
        jh.cmd_add([self.job(1, 12)])
        with db.connect() as c:
            c.execute('UPDATE jobs SET found_at=?, posted_at=?', (ago(days=20), ago(days=32)))
            j = dict(c.execute('SELECT * FROM jobs').fetchone())
            self.assertEqual(j['lookback_days'], 30)
            self.assertIsNone(rules.hard_filter(j, None, c))
            self.assertNotIn('stale', [f['code'] for f in job_quality.scam_flags(j, rules.profile(), c)])

    def test_searched_command(self):
        self.assertTrue(lookback._cmd_searched(['remotive', '7', '3'])['ok'])
        self.assertFalse(self.plan('remote_boards')['first'])
        for bad in (['bayt'], ['bayt', '0'], ['bayt', '31'], ['nowhere', '7']):
            self.assertRaises(ValueError, lookback._cmd_searched, bad)
        self.assertRaises(ValueError, lookback._cmd_lookback, ['linkdin'])


if __name__ == '__main__':
    unittest.main()
