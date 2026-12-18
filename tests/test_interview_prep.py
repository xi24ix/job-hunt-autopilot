"""Interview prep on fictional data: likely questions with answers (mode questions), company brief, export.
Run: python3 -m unittest discover -s tests -v"""
import json, os, shutil, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
TMP = Path(tempfile.mkdtemp(prefix='jh-interview-test-'))
_ENV = {}

import db, studio, features  # noqa: E402
from features import _career as K, interview_prep as IP  # noqa: E402


def setUpModule():
    for k in ('JOB_HUNT_HOME', 'JH_CLAUDE_BIN'):
        _ENV[k] = os.environ.get(k)
    os.environ['JOB_HUNT_HOME'] = str(TMP)
    os.environ['JH_CLAUDE_BIN'] = str(ROOT / 'scripts' / 'dev' / 'fake_claude.py')   # only checked for existence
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


def make_job(**kw):
    _n[0] += 1
    with db.connect() as c:
        jid, _ = db.upsert_job(c, {'platform': 'linkedin', 'native_id': f'i{_n[0]}', 'url': f'https://example.com/i/{_n[0]}',
                                   'title': 'Senior Product Manager', 'company': f'Acme Payments {_n[0]}',
                                   'location': 'Dubai, UAE', 'description': 'Own the wallet roadmap. 5+ years in product.'})
        db.set_fields(c, jid, status='applied', applied_at=db.now(), outcome='interview', fit_score=80, variant='PM', **kw)
    return jid


def route(method, path, params=None, body=None):
    for meth, rx, fn in features.routes():
        m = rx.match(path) if meth == method else None
        if m:
            return fn(params or {}, body, **m.groupdict())
    raise AssertionError(f'no route {method} {path}')


SRC = [{'type': 'facts', 'ref': 'northwind.wallet.launch', 'text': 'Launched a mobile wallet ... 120,000 active users'}]
ANSWER = ('At Northwind Digital I launched a mobile wallet in the UAE and Saudi Arabia and it reached 120,000 active users in '
          'the first year. I owned the roadmap and backlog for a cross-functional team of 9 engineers and 2 designers, and I '
          'worked with the compliance team to redesign identity verification, which cut onboarding drop-off 18%. I would '
          'bring the same habit here: start from the metric that matters, ship in small steps, and keep partners close.')


def item(q, cat='behavioral', **kw):
    return {'question': q, 'category': cat, 'why': 'Common for this role', 'answer': ANSWER,
            'points': ['120,000 active users in the first year', 'Team of 9 engineers'], 'follow_ups': ['What went wrong?'],
            'sources': SRC, 'gap': False, **kw}


TEN = [item('Tell me about a product you launched end to end.'),
       item('Describe a time you disagreed with an engineering lead.'),
       item('How do you prioritize a backlog with competing stakeholders?', 'role'),
       item('How would you measure success for our wallet in the first quarter?', 'role'),
       item('Which APIs and payment rails have you integrated with?', 'technical'),
       item('Why do you want to work for us?', 'motivation'),
       item('Walk me through your resume.', 'background'),
       item('What would you do if a regulator changed the KYC rules a week before launch?', 'situational'),
       item('Tell me about a failure and what you learned.', 'behavioral'),
       {'question': 'Have you managed a credit card issuing program?', 'category': 'curveball', 'answer': '', 'points': [],
        'sources': [], 'gap': True, 'gap_note': "You haven't run card issuing; say what's closest: the mobile wallet launch."}]


class Questions(unittest.TestCase):
    def test_auto_generate_default_off(self):
        self.assertFalse(IP.auto_generate())
        jid = make_job()
        self.assertEqual(IP.after_outcome(jid, 'interview'), {'status': 'not_started', 'auto_generate': False})
        self.assertEqual(K.tasks_for('interview_prep', job_id=jid), [])
        with mock.patch.object(K, 'profile', return_value={'interview_prep': {'auto_generate': True}}):
            self.assertTrue(IP.auto_generate())
            self.assertTrue(IP.after_outcome(jid, 'interview')['queued'])
        self.assertEqual(K.tasks_for('interview_prep', job_id=jid)[0]['request']['mode'], 'pack')

    def test_prepare_validation_and_queue(self):
        jid = make_job()
        for body in ({'count': 4}, {'count': 16}, {'count': 'x'}, {'focus': 'gossip'}):
            with self.assertRaises(ValueError):
                route('POST', f'/api/job/{jid}/interview/prepare', body=body)
        r = route('POST', f'/api/job/{jid}/interview/prepare', body={})
        req = studio.get(r['task_id'])['request']
        self.assertEqual((req['mode'], req['count'], req['focus'], req['brief'], req['more']), ('questions', 10, None, True, False))
        again = route('POST', f'/api/job/{jid}/interview/prepare', body={'count': 12})
        self.assertEqual(again['task_id'], r['task_id'])                       # still queued: reused
        st = route('GET', f'/api/job/{jid}/interview')
        self.assertEqual((st['status'], st['task_id']), ('queued', r['task_id']))
        pack = route('POST', f'/api/job/{jid}/interview/pack', body={})
        self.assertNotEqual(pack['task_id'], r['task_id'])                     # the full pack is its own task
        self.assertEqual(studio.get(pack['task_id'])['request']['mode'], 'pack')

    def test_save_numbering_dedupe_and_prepare_returns_existing(self):
        jid = make_job()
        r = IP.save_questions(jid, TEN)
        self.assertTrue(r['ok'], r)
        self.assertEqual((r['batch'], r['added']), (1, 10))
        st = route('GET', f'/api/job/{jid}/interview')
        self.assertEqual(st['status'], 'ready')
        self.assertEqual([q['n'] for q in st['questions']], list(range(1, 11)))
        q0 = st['questions'][0]
        for k in ('id', 'n', 'question', 'category', 'why', 'answer', 'points', 'follow_ups', 'sources', 'gap', 'gap_note',
                  'practiced', 'user_answer', 'batch'):
            self.assertIn(k, q0)
        self.assertEqual(st['batches'][0]['count'], 10)
        self.assertTrue(st['questions'][-1]['gap'])
        # prepare without more: returns what exists, queues nothing
        r = route('POST', f'/api/job/{jid}/interview/prepare', body={})
        self.assertFalse(r['queued'])
        self.assertEqual(len(r['questions']), 10)
        # more: new task, never redoes the brief
        m = route('POST', f'/api/job/{jid}/interview/prepare', body={'more': True, 'count': 5, 'focus': 'technical'})
        self.assertFalse(studio.get(m['task_id'])['request']['brief'])
        r = IP.save_questions(jid, [item('Tell me about a product that you launched end to end.'),   # near-duplicate
                                    item('How do you work with compliance teams?', 'role'),
                                    item('How do you run A/B tests?', 'technical')], focus='technical')
        self.assertTrue(r['ok'], r)
        self.assertEqual((r['batch'], r['added'], len(r['skipped_duplicates'])), (2, 2, 1))
        st = IP.interview_state(jid)
        self.assertEqual([q['n'] for q in st['questions']][-2:], [11, 12])
        self.assertEqual(st['batches'][1], {**st['batches'][1], 'n': 2, 'count': 2, 'focus': 'technical'})
        self.assertFalse(IP.save_questions(jid, [item('How do you run A/B tests?')])['ok'])   # all duplicates

    def test_validation_and_truth_check(self):
        jid = make_job()
        bad = [
            ({'question': 'Q?', 'category': 'gossip', 'answer': ANSWER, 'sources': SRC}, 'category'),
            (item('Q1?', sources=[]), 'cite at least one source'),
            (item('Q2?', gap=True), 'gap_note'),
            (item('Q3?', sources=[{'type': 'memory', 'ref': 'chat', 'text': 'x'}]), 'memory'),
            (item('Q4?', sources=[{'type': 'facts', 'ref': 'northwind.wallet.made_up'}]), 'unknown facts.yaml id'),
            (item('Q5?', answer=ANSWER + ' I also hold an MBA.'), 'MBA'),
            (item('Q6?', points=['Grew revenue 300%']), '300%'),
            (item('Q7?', answer=' '.join(['word'] * 200)), 'words'),
        ]
        for it, want in bad:
            r = IP.save_questions(jid, [it])
            self.assertFalse(r['ok'], want)
            self.assertTrue(any(want in e for e in r['errors']), (want, r['errors']))
        self.assertEqual(IP.load_questions(jid)['questions'], [])              # all or nothing
        ok = IP.save_questions(jid, [item('Q8?', sources=[{'type': 'memory', 'ref': 'chat', 'text': 'prefers hybrid'}])],
                               memory=True)
        self.assertTrue(ok['ok'], ok)
        # numbers from the user's own interview/job notes are allowed
        self.assertFalse(IP.save_questions(jid, [item('What is your notice period?', 'logistics',
                                                      answer='My notice period is 45 days.')])['ok'])
        with db.connect() as c:
            db.set_fields(c, jid, notes='Notice period: 45 days')
        self.assertTrue(IP.save_questions(jid, [item('What is your notice period?', 'logistics',
                                                     answer='My notice period is 45 days.')])['ok'])

    def test_update_question_route_and_context(self):
        jid = make_job()
        IP.save_questions(jid, TEN[:3])
        qid = IP.load_questions(jid)['questions'][1]['id']
        r = route('POST', f'/api/job/{jid}/interview/questions/{qid}', body={'practiced': True, 'user_answer': 'My take'})
        self.assertEqual((r['practiced'], r['user_answer']), (True, 'My take'))
        self.assertTrue(IP.load_questions(jid)['questions'][1]['practiced'])
        with self.assertRaises(KeyError):
            route('POST', f'/api/job/{jid}/interview/questions/999', body={'practiced': True})
        ctx = IP.questions_context(jid)
        self.assertEqual(len(ctx['existing_questions']), 3)
        self.assertIn('northwind.wallet.launch', ctx['facts']['bullets'])
        self.assertNotIn('memory', ctx['source_types'])
        self.assertIn('memory', IP.questions_context(jid, memory=True)['source_types'])
        self.assertIn('company_brief', ctx)
        self.assertIsNone(ctx['first_batch_mix'])
        self.assertIsNotNone(IP.questions_context(make_job())['first_batch_mix'])
        self.assertEqual(ctx['resume_used']['label'], 'Base resume: PM')
        self.assertIn('Northwind', ctx['resume_used']['text'])

    def test_websearch_only_for_interview_prep(self):
        seen = []

        class Stop(Exception):
            pass

        def popen(cmd, **kw):
            seen.append(cmd); raise Stop()
        with mock.patch.object(studio, '_step'), mock.patch.object(studio.subprocess, 'Popen', popen):
            for kind in ('interview_prep', 'followup'):
                with self.assertRaises(Stop):
                    studio._run(1, {'kind': kind, 'job_id': 'x', 'followup_id': 1})
        self.assertIn('WebSearch', seen[0])
        self.assertNotIn('WebSearch', seen[1])


BRIEF = {
    'name': 'Acme Payments', 'one_liner': 'Payments software for Gulf banks.', 'industry': 'Fintech', 'founded': '2012',
    'hq': 'Dubai, UAE', 'locations': ['Dubai', 'Riyadh'], 'products': ['Acme Wallet'],
    'sources': {'one_liner': 'https://acme.example/about', 'industry': 'https://acme.example/about',
                'founded': 'https://acme.example/about', 'hq': 'https://acme.example/contact',
                'locations': 'https://acme.example/contact', 'products': 'https://acme.example/products'},
    'size': {'employees': None, 'range': '201-500', 'source': 'https://www.linkedin.com/company/acme-example'},
    'ownership': {'type': 'private', 'ticker': None, 'source': 'https://acme.example/about'},
    'leadership': [{'name': 'Jordan Example', 'role': 'CEO', 'source': 'https://acme.example/team'}],
    'recent_news': [{'date': '2026-10-02', 'title': 'Acme launches wallet in Saudi Arabia', 'summary': 'Expansion.',
                     'url': 'https://news.example/acme-ksa', 'source': 'Example News'}],
    'culture': [{'text': 'Customer first', 'source': 'https://acme.example/careers'}],
    'links': {'website': 'https://acme.example', 'careers': 'https://acme.example/careers',
              'linkedin': 'https://www.linkedin.com/company/acme-example', 'other': [{'label': 'Blog', 'url': 'https://acme.example/blog'}]},
    'talking_points': ['Connect their Saudi wallet launch to your launch that reached 120,000 active users.'],
}


class Brief(unittest.TestCase):
    def test_valid_brief_unknowns_and_status(self):
        jid = make_job()
        r = IP.save_brief(jid, BRIEF)
        self.assertTrue(r['ok'], r)
        co = IP.interview_state(jid)['company']
        self.assertEqual(co['name'], 'Acme Payments')
        for k in ('status', 'as_of', 'size', 'ownership', 'leadership', 'recent_news', 'culture', 'links', 'talking_points', 'unknowns'):
            self.assertIn(k, co)
        self.assertIn('funding_or_revenue', co['unknowns'])
        self.assertIsNone(co['links']['x'])
        self.assertIn(co['status'], ('ready', 'partial'))
        self.assertFalse(IP.save_brief(jid, BRIEF)['ok'])                       # no silent overwrite
        self.assertTrue(IP.save_brief(jid, {**BRIEF, 'industry': 'Payments'}, refresh=True)['ok'])
        empty = IP.validate_brief({'name': 'Nobody Co'}, 'Nobody Co')[0]
        self.assertEqual(empty['status'], 'unavailable')
        self.assertIn('size', empty['unknowns'])

    def test_url_and_source_validation(self):
        cases = [
            ({**BRIEF, 'links': {'website': 'javascript:alert(1)'}}, 'links.website'),
            ({**BRIEF, 'links': {'linkedin': 'https://evil.example/acme'}}, 'links.linkedin'),
            ({**BRIEF, 'links': {'tiktok': 'https://tiktok.com/@acme'}}, 'unknown keys'),
            ({**BRIEF, 'sources': {}}, 'every fact needs a source URL'),
            ({**BRIEF, 'size': {'employees': 'about a thousand', 'source': 'https://acme.example'}}, 'size.employees'),
            ({**BRIEF, 'size': {'employees': 1200}}, 'size.source'),
            ({**BRIEF, 'recent_news': [{'date': '2026-10-02', 'title': 'x', 'url': 'ftp://news.example/x'}]}, 'recent_news[0].url'),
            ({**BRIEF, 'leadership': [{'name': 'A', 'role': 'CEO', 'source': 'not a url'}]}, 'leadership[0].source'),
            ({**BRIEF, 'talking_points': ['You have an MBA, mention it.']}, 'MBA'),
            ({**BRIEF, 'rumours': 'x'}, 'unknown fields'),
        ]
        for data, want in cases:
            _, errors, _ = IP.validate_brief(data, 'Acme')
            self.assertTrue(any(want in e for e in errors), (want, errors))

    def test_more_batches_and_refresh_brief(self):
        jid = make_job()
        IP.save_brief(jid, BRIEF)
        before = (db.job_dir(jid) / 'interview' / 'company.json').read_text()
        IP.save_questions(jid, TEN[:2])
        m = IP.prepare(jid, more=True)
        self.assertFalse(studio.get(m['task_id'])['request']['brief'])
        IP.save_questions(jid, TEN[2:4])
        self.assertEqual((db.job_dir(jid) / 'interview' / 'company.json').read_text(), before)
        with db.connect() as c:
            c.execute("UPDATE tasks SET status='done' WHERE id=?", (m['task_id'],))
        r = route('POST', f'/api/job/{jid}/interview/prepare', body={'refresh_brief': True})
        req = studio.get(r['task_id'])['request']
        self.assertEqual((req['brief'], req['brief_only'], req['refresh_brief']), (True, True, True))

    def test_export_includes_brief_and_questions(self):
        jid = make_job()
        IP.save_brief(jid, BRIEF)
        IP.save_questions(jid, TEN[:2])
        md = IP.export(jid, 'md')
        for want in ('## Company brief', 'Acme launches wallet', 'linkedin', '## Likely questions', '1. Tell me about a product'):
            self.assertIn(want, md)
        js = json.loads(IP.export(jid, 'json'))
        self.assertEqual((js['view'], js['company']['name'], len(js['questions'])), ('interview_prep', 'Acme Payments', 2))
        d = route('GET', f'/api/job/{jid}/interview/export', {'format': 'json'})
        self.assertTrue(d['__download__']['filename'].endswith('.json'))


if __name__ == '__main__':
    unittest.main()
