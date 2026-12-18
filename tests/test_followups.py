"""After-you-apply features on fictional data: follow-ups, interview prep, warm paths.
Run: python3 -m unittest discover -s tests -v"""
import contextlib, datetime as dt, io, json, os, shutil, sys, tempfile, threading, unittest, urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'scripts' / 'dashboard'))
TMP = Path(tempfile.mkdtemp(prefix='jh-career-test-'))
_ENV = {}

import db, studio, features, jh  # noqa: E402
from features import _career as K, followups as FU, interview_prep as IP, warm_paths as WP  # noqa: E402


def setUpModule():
    # Set the data folder here (not at import), so other test modules keep their own folder while they run.
    for k in ('JOB_HUNT_HOME', 'JH_CLAUDE_BIN'):
        _ENV[k] = os.environ.get(k)
    os.environ['JOB_HUNT_HOME'] = str(TMP)
    os.environ['JH_CLAUDE_BIN'] = str(ROOT / 'scripts' / 'dev' / 'fake_claude.py')   # only checked for existence; never run here
    for f in ('facts.yaml', 'profile.yaml', 'answers.yaml'):
        shutil.copy(ROOT / 'templates' / f, TMP / f)


def tearDownModule():
    for k, v in _ENV.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    shutil.rmtree(TMP, ignore_errors=True)


_n = [0]


def make_job(days_ago=8, fit=80, outcome='no_response', status='applied', company='Acme Payments', title='Senior Product Manager',
             platform='linkedin'):
    _n[0] += 1
    with db.connect() as c:
        jid, _ = db.upsert_job(c, {'platform': platform, 'native_id': f'c{_n[0]}', 'url': f'https://example.com/job/{_n[0]}',
                                   'title': title, 'company': f'{company} {_n[0]}', 'location': 'Dubai, UAE',
                                   'work_mode': 'onsite', 'description': 'Own the wallet roadmap. 5+ years in product.'})
        at = K.iso(K.now_dt() - dt.timedelta(days=days_ago))
        db.set_fields(c, jid, status=status, applied_at=at, fit_score=fit, variant='PM', **({'outcome': outcome} if outcome else {}))
    return jid


def fus(jid, **kw):
    return [f for f in FU.listing(include_closed=True, job_id=jid) if all(f[k] == v for k, v in kw.items())]


def run_jh(*args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            jh.main(list(args))
        except SystemExit:
            pass
    return json.loads(buf.getvalue())


class FollowUps(unittest.TestCase):
    def test_config_defaults_and_profile_block(self):
        cfg = FU.config({'thresholds': {'shortlist_fit': 70}})
        self.assertEqual((cfg['after_days'], cfg['second_after_days'], cfg['max'], cfg['min_fit']), (7, 14, 2, 70))
        cfg = FU.config({'thresholds': {'shortlist_fit': 70}, 'followups': {'after_days': 5, 'max': 3, 'min_fit': 50}})
        self.assertEqual((cfg['after_days'], cfg['max'], cfg['min_fit']), (5, 3, 50))
        self.assertEqual([FU.offset_days(cfg, n) for n in (1, 2, 3)], [5, 14, 23])

    def test_due_after_seven_days(self):
        jid = make_job(days_ago=8)
        FU.refresh()
        [f] = fus(jid)
        self.assertEqual(f['kind'], 'follow_up')
        applied = K.parse(db.get(db.connect(), jid)['applied_at'])
        self.assertEqual((K.parse(f['due_at']) - applied).days, 7)
        self.assertTrue(f['is_due'])
        self.assertEqual(f['channel'], 'linkedin')
        self.assertIn(f['id'], [i['id'] for i in FU.listing(due_only=True)])

    def test_not_due_yet_is_planned_but_not_listed_as_due(self):
        jid = make_job(days_ago=2)
        FU.refresh(jid)
        [f] = fus(jid)
        self.assertFalse(f['is_due'])
        self.assertNotIn(f['id'], [i['id'] for i in FU.listing(due_only=True)])

    def test_refresh_is_idempotent(self):
        jid = make_job(days_ago=9)
        FU.refresh()
        self.assertEqual(FU.refresh()['created'], 0)
        self.assertEqual(FU.refresh(jid)['created'], 0)
        self.assertEqual(len(fus(jid)), 1)

    def test_second_then_max(self):
        jid = make_job(days_ago=20)
        FU.refresh(jid)
        [f1] = fus(jid)
        r = FU._set_status(f1['id'], 'done')
        self.assertEqual(len(r['next']), 1)
        f2 = FU.get(r['next'][0])
        applied = K.parse(f2['applied_at'])
        self.assertGreaterEqual((K.parse(f2['due_at']) - applied).days, 14)
        self.assertEqual(FU._set_status(f2['id'], 'done')['next'], [])      # max 2
        FU.refresh(jid)
        self.assertEqual(len(fus(jid, kind='follow_up')), 2)

    def test_dismiss_stops_and_filters(self):
        jid = make_job(days_ago=10)
        FU.refresh(jid)
        [f] = fus(jid)
        FU._set_status(f['id'], 'dismissed')
        FU.refresh(jid)
        self.assertEqual(len(fus(jid)), 1)
        low, nofit, old = make_job(days_ago=10, fit=40), make_job(days_ago=10, fit=None), make_job(days_ago=60)
        not_applied = make_job(days_ago=10, status='tailored', outcome=None)
        FU.refresh()
        for j in (low, nofit, old, not_applied):
            self.assertEqual(fus(j), [], j)

    def test_interview_thank_you_and_prep_task_via_cli(self):
        jid = make_job(days_ago=9)
        FU.refresh(jid)
        r = run_jh('outcome', jid, 'interview')
        self.assertTrue(r['ok'])
        self.assertIn('followups', r)
        self.assertEqual(r['interview_prep'], {'status': 'not_started', 'auto_generate': False})   # default: nothing generated
        [ty] = fus(jid, kind='thank_you')
        self.assertTrue(ty['is_due'])
        self.assertEqual(K.parse(ty['due_at']).date(), K.now_dt().date())
        self.assertEqual(fus(jid, kind='follow_up')[0]['status'], 'dismissed')
        self.assertEqual(len(fus(jid, kind='check_in')), 1)
        self.assertEqual(K.tasks_for('interview_prep', job_id=jid), [])
        self.assertEqual(IP.interview_state(jid)['status'], 'not_started')
        with mock.patch.object(K, 'profile', return_value={'interview_prep': {'auto_generate': True}}):
            run_jh('outcome', jid, 'interview')    # auto_generate: true restores the old behaviour (full pack)
            run_jh('outcome', jid, 'interview')    # again: no duplicate task or thank-you
        tasks = K.tasks_for('interview_prep', job_id=jid)
        self.assertEqual([(t['status'], t['request']['mode']) for t in tasks], [('queued', 'pack')])
        self.assertFalse(studio._started)          # the CLI only queues; the dashboard's worker runs it
        self.assertEqual(len(fus(jid, kind='thank_you')), 1)
        run_jh('outcome', jid, 'rejected')
        self.assertEqual(fus(jid, kind='check_in')[0]['status'], 'dismissed')

    def test_dashboard_outcome_action_runs_hooks(self):
        import server
        jid = make_job(days_ago=3)
        server.job_action(jid, 'outcome', 'interview')
        self.assertEqual(len(fus(jid, kind='thank_you')), 1)
        self.assertEqual(len(K.tasks_for('interview_prep', job_id=jid)), 0)

    def test_save_draft_truth_check(self):
        jid = make_job(days_ago=8)
        FU.refresh(jid)
        [f] = fus(jid)
        ctx = FU.draft_context(f['id'])
        self.assertEqual(ctx['job']['id'], jid)
        self.assertIn('northwind.wallet.launch', ctx['facts']['bullets'])
        self.assertEqual(ctx['follow_up_number'], 1)
        bad = FU.save_draft(f['id'], 'Hi, I am a PMP-certified PM who grew revenue 300% at Northwind Digital.')
        self.assertFalse(bad['ok'])
        self.assertTrue(any('300%' in e for e in bad['errors']))
        good = FU.save_draft(f['id'], 'Hi Dana, following up on my application of 3 December for the Senior Product Manager role '
                                      'at Acme. At Northwind Digital I launched a mobile wallet reaching 120,000 active users. '
                                      'Happy to share more. Best, Sample', 'email')
        self.assertTrue(good['ok'], good)
        self.assertEqual((good['followup']['status'], good['followup']['channel']), ('drafted', 'email'))
        self.assertTrue(any('Dana' in w for w in good['warnings']))

    def test_routes(self):
        jid = make_job(days_ago=8)
        r = _route('GET', '/api/followups', {'due': '1'})
        self.assertIn('items', r)
        self.assertIn('config', r)
        item = next(i for i in r['items'] if i['job_id'] == jid)
        for k in ('id', 'kind', 'status', 'due_at', 'title', 'company', 'is_due', 'overdue_days', 'task', 'channel'):
            self.assertIn(k, item)
        d = _route('POST', f"/api/followups/{item['id']}/draft", body={})
        self.assertTrue(d['task_id'])
        self.assertEqual(_route('POST', f"/api/followups/{item['id']}/draft", body={})['task_id'], d['task_id'])
        t = studio.get(d['task_id'])
        self.assertEqual((t['kind'], t['status'], t['request']['followup_id']), ('followup', 'queued', item['id']))
        self.assertEqual(_route('GET', '/api/followups', {'job': jid})['items'][0]['task']['id'], d['task_id'])
        done = _route('POST', f"/api/followups/{item['id']}/done", body={})
        self.assertEqual(done['followup']['status'], 'done')
        self.assertEqual(len(done['next']), 1)
        dis = _route('POST', f"/api/followups/{done['next'][0]}/dismiss", body={})
        self.assertEqual(dis['followup']['status'], 'dismissed')


def _route(method, path, params=None, body=None):
    for meth, rx, fn in features.routes():
        m = rx.match(path) if meth == method else None
        if m:
            return fn(params or {}, body, **m.groupdict())
    raise AssertionError(f'no route {method} {path}')


class StudioKinds(unittest.TestCase):
    def test_validation(self):
        for req in ({'kind': 'followup'}, {'kind': 'interview_prep'}, {'kind': 'outreach'}, {'kind': 'nope'}):
            with self.assertRaises(ValueError):
                studio._validate(req)
        for req in ({'kind': 'followup', 'followup_id': 1}, {'kind': 'interview_prep', 'job_id': 'x'},
                    {'kind': 'outreach', 'job_id': 'x'}):
            studio._validate(req)

    def test_prompt_points_at_career_skill(self):
        self.assertIn('skills/career/SKILL.md', studio._prompt(1, {'kind': 'interview_prep', 'job_id': 'x'}))
        self.assertIn('skills/studio/SKILL.md', studio._prompt(1, {'kind': 'tailor'}))
        self.assertTrue((ROOT / 'skills' / 'career' / 'SKILL.md').exists())


PREP = '''# Interview prep: Senior Product Manager at Acme

## Company brief
Acme builds payments software (from the job description).

## The role
Own the wallet roadmap.

## How your experience maps to the requirements
| Requirement | Your evidence | Gap |
|---|---|---|
| 5+ years in product | [northwind.wallet.roadmap] | none |

## Likely questions
1. Tell me about a launch you led.

## STAR stories
### Launching the wallet [northwind.wallet.launch]
- **Situation:** Northwind Digital needed a mobile wallet in the UAE and Saudi Arabia.
- **Action:** Owned the roadmap and backlog for 9 engineers and 2 designers.
- **Result:** 120,000 active users in the first year.

## Questions to ask them
- What does success look like in the first 90 days?

## 30-60-90 day outline
- 30: learn.

## Logistics checklist
- [ ] Confirm the time zone <script>alert(1)</script>
'''


class InterviewPrep(unittest.TestCase):
    def test_save_checks_star_and_renders_html(self):
        jid = make_job(days_ago=5, outcome='interview')
        self.assertEqual(IP.status(jid)['status'], 'none')
        ctx = IP.context(jid)
        self.assertTrue(ctx['write_to'].endswith('interview/prep.md'))
        bad = PREP.replace('[northwind.wallet.launch]', '[northwind.wallet.made_up]')
        p = TMP / 'bad.md'
        p.write_text(bad)
        r = IP.save(jid, str(p))
        self.assertFalse(r['ok'])
        self.assertTrue(any('unknown bullet ids' in e for e in r['errors']))
        p.write_text(PREP.replace('120,000 active users', '300% revenue growth'))
        self.assertFalse(IP.save(jid, str(p))['ok'])
        self.assertEqual(IP.status(jid)['status'], 'draft')
        p.write_text(PREP)
        r = IP.save(jid, str(p))
        self.assertTrue(r['ok'], r)
        self.assertEqual(r['status'], 'ready')
        page = (db.job_dir(jid) / 'interview' / 'prep.html').read_text()
        self.assertIn('<h2 id="star-stories">STAR stories</h2>', page)
        self.assertIn('<table>', page)
        self.assertNotIn('<script>', page)
        self.assertIn('&lt;script&gt;', page)
        self.assertIn("Content-Security-Policy", page)

    def test_queue_command_and_save_cancels_queued_duplicate(self):
        jid = make_job(days_ago=5, outcome='interview')
        r = run_jh('interview-prep', jid)
        self.assertTrue(r['queued'])
        self.assertEqual(run_jh('interview-prep', jid)['queued'], False)
        self.assertEqual(IP.status(jid)['status'], 'queued')
        p = TMP / 'ok.md'
        p.write_text(PREP)
        r = IP.save(jid, str(p))
        self.assertEqual(r['cancelled_queued_tasks'], 1)
        self.assertEqual(IP.status(jid)['status'], 'ready')

    def test_http_routes_reach_features(self):
        """Through the real dashboard handler: /api/job/<id>/... must reach feature routes, not the job detail."""
        import server
        from http.server import ThreadingHTTPServer
        jid = make_job(days_ago=5, outcome='interview')
        srv = ThreadingHTTPServer(('127.0.0.1', 0), server.H)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        base = f'http://127.0.0.1:{srv.server_address[1]}'
        try:
            def get(path):
                return json.loads(urllib.request.urlopen(base + path).read())

            def post(path, body):
                req = urllib.request.Request(base + path, data=json.dumps(body).encode(), method='POST',
                                             headers={'Content-Type': 'application/json', 'X-Job-Hunt': '1'})
                return json.loads(urllib.request.urlopen(req).read())
            q = urllib.parse.quote(jid, safe='')
            self.assertEqual(get(f'/api/job/{q}')['id'], jid)
            st = get(f'/api/job/{q}/interview')
            self.assertEqual((st['job_id'], st['status']), (jid, 'not_started'))
            for k in ('task_id', 'error', 'based_on', 'questions', 'batches', 'pack', 'company'):
                self.assertIn(k, st)
            with mock.patch.object(studio, 'ensure_worker'):
                t = post(f'/api/job/{q}/interview/prepare', {'count': 8, 'focus': 'technical'})
            self.assertEqual(studio.get(t['task_id'])['request']['mode'], 'questions')
            self.assertEqual(get(f'/api/job/{q}/interview')['status'], 'queued')
            req = urllib.request.Request(base + f'/api/job/{q}/interview/export?format=md')
            self.assertIn('Interview prep', urllib.request.urlopen(req).read().decode())
            wp = get(f'/api/job/{q}/warm-paths')
            self.assertEqual(wp['job_id'], jid)
            for k in ('items', 'searches', 'views', 'task'):
                self.assertIn(k, wp)
            with mock.patch.object(studio, 'ensure_worker'):
                t = post(f'/api/job/{q}/outreach', {})
            self.assertEqual(studio.get(t['task_id'])['kind'], 'outreach')
            self.assertIn('items', get('/api/followups'))
        finally:
            srv.shutdown()
            srv.server_close()


class WarmPaths(unittest.TestCase):
    def test_searches_and_context(self):
        jid = make_job(days_ago=3, company='Acme Payments')
        ctx = WP.context(jid)
        rel = {s['relation'] for s in ctx['searches']}
        self.assertEqual(rel, {'ex_colleague', 'alumni', 'hiring_manager', 'recruiter'})
        labels = ' | '.join(s['label'] for s in ctx['searches'])
        for want in ('Northwind Digital', 'Contoso Retail', 'Sample University', 'Head of Product'):
            self.assertIn(want, labels)
        self.assertTrue(all(s['url'].startswith('https://www.linkedin.com/search/results/people/') for s in ctx['searches']))
        self.assertEqual(ctx['views']['left'], 10)
        self.assertEqual(WP.manager_titles('Senior Software Engineer')[0], 'Engineering Manager')

    def test_add_dedup_and_drafts(self):
        jid = make_job(days_ago=3)
        r = WP.add(jid, [{'name': 'Dana Example', 'role': 'Head of Product', 'relation': 'hiring_manager',
                          'profile_url': 'https://www.linkedin.com/in/dana-example', 'note': 'likely manager'},
                         {'name': 'Sam Sample', 'relation': 'alumni', 'note': 'Sample University'}])
        self.assertTrue(r['ok'], r)
        again = WP.add(jid, {'name': 'dana example', 'relation': 'hiring_manager'})
        self.assertEqual(again['ids'], r['ids'][:1])
        self.assertFalse(WP.add(jid, {'name': 'X', 'relation': 'friend'})['ok'])
        self.assertFalse(WP.add(jid, {'name': 'Y', 'relation': 'other', 'profile_url': 'javascript:alert(1)'})['ok'])
        wid = r['ids'][0]
        self.assertFalse(WP.draft(wid, note='x' * 301)['ok'])
        self.assertFalse(WP.draft(wid, message='I have an MBA and 12 years in payments.')['ok'])
        self.assertFalse(WP.draft(wid, message=' '.join(['word'] * 121))['ok'])
        ok = WP.draft(wid, note='Hi Dana, I applied for the Senior Product Manager role. I launched a mobile wallet at '
                                'Northwind Digital and would value a short chat.',
                      message='Hi Dana, I recently applied for the Senior Product Manager role.')
        self.assertTrue(ok['ok'], ok)
        row = WP.items(jid)[0]
        self.assertTrue(row['connect_note'].startswith('Hi Dana'))
        self.assertEqual(len(WP.items(jid)), 2)

    def test_view_budget(self):
        jid = make_job(days_ago=3)
        for i in range(10):
            self.assertTrue(WP.view(jid, f'https://www.linkedin.com/in/p{i}')['ok'])
        r = WP.view(jid, 'https://www.linkedin.com/in/p11')
        self.assertFalse(r['ok'])
        self.assertEqual(r['left'], 0)


class Html(unittest.TestCase):
    def test_markdown_is_escaped_and_links_are_http_only(self):
        h = K.md_to_html('# T\n\n[ok](https://example.com) [bad](javascript:alert(1)) <img src=x onerror=1>\n\n- [x] done\n- [ ] todo')
        self.assertIn('href="https://example.com"', h)
        self.assertNotIn('javascript:', h.replace('&', ''))
        self.assertNotIn('<img', h)
        self.assertIn('&#9745;', h)
        self.assertIn('&#9744;', h)


if __name__ == '__main__':
    unittest.main()
