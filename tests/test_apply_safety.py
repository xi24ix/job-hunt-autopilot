"""Application receipts + platform health / trust ramp, on fictional data.
Run: JH_TEST_PDF=1 python3 -m unittest discover -s tests -v"""
import contextlib, datetime as dt, io, json, os, shutil, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
TMP = Path(tempfile.mkdtemp(prefix='jh-safety-test-'))
_PREV = None

import db, rules, jh  # noqa: E402
from features import apply_safety as S  # noqa: E402


def setUpModule():
    global _PREV
    _PREV = os.environ.get('JOB_HUNT_HOME')
    os.environ['JOB_HUNT_HOME'] = str(TMP)
    for f in ('facts.yaml', 'profile.yaml', 'answers.yaml'):
        shutil.copy(ROOT / 'templates' / f, TMP / f)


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


def noon(days=0):
    return dt.datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0) + dt.timedelta(days=days)


N = [0]


def ready_job(c, platform='linkedin', **kw):
    """A job that passes every core gate check (fictional company, fake PDF)."""
    N[0] += 1
    jid, _ = db.upsert_job(c, {'platform': platform, 'native_id': f'rs{N[0]}', 'url': f'https://example.com/jobs/{N[0]}',
                               'apply_url': f'https://example.com/apply/{N[0]}', 'title': 'Product Manager',
                               'company': f'Fictional Co {N[0]}', 'location': 'Dubai, United Arab Emirates', 'work_mode': 'hybrid',
                               'salary_text': 'AED 25,000 per month', 'posted_at': db.now(),
                               'description': 'Own the roadmap for a fictional wallet app.'})
    d = db.job_dir(jid)
    (d / 'Sample-Candidate-Resume.pdf').write_bytes(b'%PDF-1.4 fake')
    (d / 'truthcheck.json').write_text('{"ok": true}')
    db.set_fields(c, jid, status='tailored', fit_score=80, ats_after=80,
                  resume_path=str((d / 'Sample-Candidate-Resume.pdf').relative_to(TMP)), **kw)
    return jid


def applied_job(c, platform, when):
    jid = ready_job(c, platform)
    db.set_fields(c, jid, status='applied', applied_at=S._iso(when))
    return jid


class Base(unittest.TestCase):
    def setUp(self):
        self.p = rules.profile()
        with db.connect() as c:
            c.execute('DELETE FROM jobs')
            c.execute('DELETE FROM platform_events')


class Receipts(Base):
    def test_lifecycle_and_files(self):
        import answers
        with db.connect() as c:
            jid = ready_job(c)
        g = run('gate', jid, '--approved')
        self.assertTrue(g['ok'], g)
        self.assertEqual(g['receipt']['status'], 'in_progress')
        d = TMP / g['receipt']['dir']
        job = json.loads((d / 'job.json').read_text())
        self.assertEqual(job['company'], db.get(db.connect(), jid)['company'])
        self.assertIn('fictional wallet', job['description'])
        self.assertEqual(job['salary'], 'AED 25,000 per month')
        self.assertTrue((d / 'Sample-Candidate-Resume.pdf').is_file())
        # the posting changes later: the snapshot keeps the apply-time text
        with db.connect() as c:
            c.execute("UPDATE jobs SET description='Edited after applying' WHERE id=?", (jid,))
        S.cmd_receipt_field([jid, 'Email', 'sample.candidate@example.com', '--source', 'bank'])
        S.cmd_receipt_field([jid, 'Password', 'hunter2'])
        S.cmd_receipt_field([jid, '--json', json.dumps([
            {'label': 'Years of product experience', 'value': '6', 'source': 'facts'},
            {'label': 'Email', 'value': 'candidate@example.com', 'source': 'bank'},     # corrected: replaces
            {'label': 'Enter the one-time code', 'value': '123456', 'source': 'other'}])])
        self.assertEqual(S.cmd_receipt_field([jid, 'X', 'y', '--source', 'bogus'])[1], 1)
        (d.parent / 'cover_letter.txt').write_text('Dear hiring team, ...')
        with db.connect() as c:
            answers.log(c, jid, 'What is your notice period?', '30 days', 'bank')
        shot = TMP / 'shot.png'
        shot.write_bytes(b'\x89PNG fake')
        S.cmd_receipt_start([jid])   # idempotent while in progress: fields kept, cover letter picked up
        a = run('applied', jid, 'Your application was sent to Fictional Co', str(shot))
        self.assertTrue(a['ok'], a)
        self.assertEqual(a['receipt']['status'], 'complete')
        rec = S.cmd_receipt([jid])
        self.assertIn('fictional wallet', rec['job']['description'])
        f = {x['label']: x for x in rec['fields']}
        self.assertEqual(f['Email']['value'], 'candidate@example.com')
        self.assertEqual(len([x for x in rec['fields'] if x['label'] == 'Email']), 1)
        self.assertEqual(f['Password']['value'], '[redacted]')
        self.assertEqual(f['Enter the one-time code']['value'], '[redacted]')
        self.assertEqual(f['What is your notice period?']['value'], '30 days')
        self.assertNotIn('hunter2', (d / 'fields.json').read_text())
        self.assertNotIn('123456', (d / 'fields.json').read_text())
        self.assertEqual((d / 'confirmation.txt').read_text().strip(), 'Your application was sent to Fictional Co')
        self.assertTrue((d / 'screenshot.png').is_file())
        self.assertEqual(rec['screenshot_path'], str(shot))
        self.assertEqual((d / 'cover_letter.txt').read_text(), 'Dear hiring team, ...')
        api = S._route_receipt({}, None, id=jid)
        self.assertTrue(api['urls']['resume'].startswith('/files/out/'))
        self.assertTrue(api['urls']['screenshot'].endswith('/receipt/screenshot.png'))
        self.assertEqual(S.cmd_receipt(['nope:1'])[1], 1)

    def test_redaction_rules(self):
        for label in ('Password', 'Confirm password', 'Passcode', 'One-time code', 'Enter OTP', 'Verification code',
                      'SMS code', 'PIN', '2FA code', 'Authentication code'):
            self.assertTrue(S.is_secret(label), label)
        self.assertTrue(S.is_secret('Anything', 'password'))
        for label in ('Email', 'Phone number', 'Passport number', 'Pinterest profile', 'Expected salary', 'Notice period'):
            self.assertFalse(S.is_secret(label), label)


class Health(Base):
    def test_ramp_caps_by_day(self):
        expect = {1: 3, 3: 3, 4: 5, 7: 5, 8: 8, 14: 8, 15: 10}
        now = noon()
        for day, cap in expect.items():
            with db.connect() as c:
                c.execute('DELETE FROM jobs')
                applied_job(c, 'linkedin', now - dt.timedelta(days=day - 1, hours=1))
                s = S.status(c, 'linkedin', self.p, now)
            self.assertEqual((s['ramp_day'], s['cap']), (day, cap), s)
            self.assertEqual(s['status'], 'ramping' if cap < 10 else 'ok')
        with db.connect() as c:
            c.execute('DELETE FROM jobs')
            s = S.status(c, 'linkedin', self.p, now)
            self.assertEqual((s['cap'], s['ramp_day'], s['status']), (3, None, 'ramping'))   # nothing applied yet = day 1
            self.assertEqual(S.status(c, 'bayt', self.p, now)['cap'], 4)       # other platforms: 4 on days 1-3
            self.assertEqual(S.status(c, 'indeed', self.p, now)['status'], 'ok')   # configured 4 is already <= ramp
            self.assertEqual(S.status(c, 'greenhouse', self.p, now)['cap'], 8)    # direct: exempt
            off = {**self.p, 'safety': {'trust_ramp': {'enabled': False}}}
            self.assertEqual(S.status(c, 'linkedin', off, now)['cap'], 10)

    def test_cooldown_until_midnight(self):
        with db.connect() as c:
            applied_job(c, 'linkedin', noon(-30))
            S.record(c, 'linkedin', 'captcha', 'security check', ts=noon() - dt.timedelta(hours=2))
            s = S.status(c, 'linkedin', self.p, noon())
            self.assertEqual(s['status'], 'cooling_down')
            self.assertEqual((s['cap_today'], s['blocked']), (0, True))
            midnight = (noon() + dt.timedelta(days=1)).replace(hour=0)
            self.assertEqual(S._ts(s['until']), midnight)
            s2 = S.status(c, 'linkedin', self.p, midnight + dt.timedelta(minutes=30))
            self.assertEqual((s2['status'], s2['cap']), ('ok', 10))   # one signal: no cap cut
            S.record(c, 'linkedin', 'error', 'page did not load', ts=noon(1))
            self.assertEqual(S.status(c, 'linkedin', self.p, noon(1))['status'], 'ok')   # errors are informational

    def test_repeat_signals_pause_48h_and_halve_cap(self):
        with db.connect() as c:
            applied_job(c, 'linkedin', noon(-30))
            t1, t2 = noon() - dt.timedelta(hours=2), noon(3) - dt.timedelta(hours=2)
            S.record(c, 'linkedin', 'easy_apply_limit', ts=t1)
            S.record(c, 'linkedin', 'warning', 'unusual activity', ts=t2)
            s = S.status(c, 'linkedin', self.p, noon(3))
            self.assertEqual(s['status'], 'paused')
            self.assertEqual(S._ts(s['until']), t2 + dt.timedelta(hours=48))
            s = S.status(c, 'linkedin', self.p, t2 + dt.timedelta(hours=49))
            self.assertEqual((s['status'], s['cap'], s['cap_today']), ('ok', 5, 5))
            self.assertEqual(S._ts(s['cap_halved_until']), t2 + dt.timedelta(days=7))
            self.assertEqual(S.status(c, 'linkedin', self.p, t2 + dt.timedelta(days=7, hours=1))['cap'], 10)
            # signals more than 7 days apart: cool-down only
            S.record(c, 'bayt', 'captcha', ts=noon(-20))
            S.record(c, 'bayt', 'captcha', ts=noon(-10))
            self.assertFalse(S.status(c, 'bayt', self.p, noon(-10) + dt.timedelta(hours=13))['blocked'])

    def test_login_wall_until_ok_session(self):
        with db.connect() as c:
            applied_job(c, 'indeed', noon(-30))
            S.record(c, 'indeed', 'login_wall', 'signed out', ts=noon(-2))
            s = S.status(c, 'indeed', self.p, noon())
            self.assertEqual((s['status'], s['until'], s['cap_today']), ('needs_login', None, 0))
            S.record(c, 'indeed', 'ok_session', ts=noon() + dt.timedelta(minutes=5))
            self.assertEqual(S.status(c, 'indeed', self.p, noon() + dt.timedelta(minutes=10))['status'], 'ok')
        # the user's Resume on the dashboard: ok_session by default; all=True also clears a cool-down (not the cap cut)
        with db.connect() as c:
            S.record(c, 'bayt', 'login_wall')
        self.assertEqual(S._route_resume({}, {}, platform='bayt')['status'], 'ramping')
        with db.connect() as c:
            S.record(c, 'bayt', 'verification')
        self.assertEqual(S._route_resume({}, {}, platform='bayt')['status'], 'cooling_down')
        self.assertFalse(S._route_resume({}, {'all': True}, platform='bayt')['blocked'])
        self.assertEqual(S.cmd_health_event(['bayt', 'bogus'])[1], 1)
        self.assertIn('bayt', S._route_health({}, None))

    def test_gate_blocks_when_paused_or_over_ramp(self):
        with db.connect() as c:
            jid = ready_job(c, 'bayt')
        r = S.cmd_health_event(['bayt', 'captcha', 'puzzle shown'])
        self.assertEqual(r['status'], 'cooling_down')
        with db.connect() as c:
            ok, why = rules.gate(c, jid)
        self.assertFalse(ok)
        self.assertTrue(any('bayt cooling_down' in w for w in why), why)
        q = run('queue')
        self.assertEqual(q['platform_health']['bayt']['status'], 'cooling_down')
        S.cmd_health_resume(['bayt', '--all'])
        with db.connect() as c:
            self.assertEqual(rules.gate(c, jid), (True, []))
            # LinkedIn day 1: 3 per day, although 10 are configured
            for _ in range(3):
                applied_job(c, 'linkedin', dt.datetime.now().astimezone() - dt.timedelta(minutes=1))
            jid2 = ready_job(c, 'linkedin')
            ok, why = rules.gate(c, jid2)
        self.assertFalse(ok)
        self.assertTrue(any('linkedin ramping cap reached (3/3)' in w for w in why), why)


if __name__ == '__main__':
    unittest.main()
