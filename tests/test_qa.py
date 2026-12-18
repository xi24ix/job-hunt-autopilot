"""Answer bank editing + manual questions, on fictional data.
Run: JH_TEST_PDF=1 python3 -m unittest discover -s tests -v"""
import contextlib, io, json, os, shutil, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
TMP = Path(tempfile.mkdtemp(prefix='jh-qa-test-'))
_PREV = None

import yaml  # noqa: E402
import db, jh, answers  # noqa: E402
from features import qa as Q  # noqa: E402

COMMENT = '# Rule: the applying agent uses ONLY these answers and facts.yaml.'


def setUpModule():
    global _PREV
    _PREV = os.environ.get('JOB_HUNT_HOME')
    os.environ['JOB_HUNT_HOME'] = str(TMP)
    for f in ('facts.yaml', 'profile.yaml'):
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


def text():
    return (TMP / 'answers.yaml').read_text()


class Base(unittest.TestCase):
    def setUp(self):
        shutil.copy(ROOT / 'templates' / 'answers.yaml', TMP / 'answers.yaml')
        for p in (TMP / 'data' / 'answer_meta.json', TMP / 'data' / 'answer_sources.json'):
            p.unlink(missing_ok=True)
        with db.connect() as c:
            c.execute('DELETE FROM questions'); c.execute('DELETE FROM jobs')

    def assertCommentsKept(self):
        t = text()
        self.assertIn(COMMENT, t)
        self.assertIn('# only filled when the form requires it', t)
        self.assertIn('# e.g. "Immediate" or "30 days"', t)


class Labels(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(Q.label('work_authorization.kuwait'), 'Work authorization in Kuwait')
        self.assertEqual(Q.label('work_authorization.us_needs_sponsorship'), 'Work authorization in US: needs sponsorship')
        self.assertEqual(Q.label('availability.notice_period'), 'Availability, notice period')
        self.assertEqual(Q.label('compensation.expected_remote_monthly'), 'Pay, expected monthly pay (remote)')
        self.assertEqual(Q.label('experience.years_by_skill.sql'), 'Experience, years with sql')
        self.assertEqual(Q.label('salary'), 'Salary')
        self.assertIn('work_authorization', Q.LABELS)


class Listing(Base):
    def test_typed_grouped_list(self):
        Q.add('Are you willing to work weekends?', 'Yes', ['Yes', 'No'])
        r = Q.listing()
        secs = {s['key']: s for s in r['sections']}
        self.assertNotIn('learned', secs)
        self.assertEqual(secs['identity']['label'], 'About you')
        items = {i['key']: i for s in r['sections'] for i in s['items']}
        self.assertTrue(items['identity.first_name']['is_ask'])
        self.assertEqual(items['availability.employment_types']['type'], 'list')
        self.assertEqual(items['identity.gender']['hint'], 'only filled when the form requires it')
        self.assertEqual(items['experience.unknown_skill_rule']['type'], 'long_text')
        self.assertIn('experience.years_by_skill.example_skill', items)
        e = r['learned'][0]
        self.assertEqual((e['question'], e['answer'], e['options'], e['source']), ('Are you willing to work weekends?', 'Yes', ['Yes', 'No'], 'you'))
        self.assertEqual(e['id'], answers.norm(e['question']))
        self.assertEqual(r['counts']['learned'], 1)
        self.assertGreater(r['counts']['ask'], 10)
        self.assertIn('sections', r['labels'])

    def test_uses_counted_from_forms(self):
        with db.connect() as c:
            answers.log(c, None, 'Are you willing to work weekends?', 'Yes', 'learned')
            answers.log(c, None, 'Willing to work on weekends?', 'Yes', 'learned')
        Q.add('Are you willing to work weekends?', 'Yes')
        self.assertEqual(Q.learned()[0]['uses'], 2)


class Editing(Base):
    def test_add_dedupe_update_delete_keep_comments(self):
        r = Q.add('How many years of experience do you have with Python?', '4')
        self.assertTrue(r['ok'])
        n = r['entry']['norm']
        dup = Q.add('Years of Python experience?', '5')                 # same meaning
        self.assertFalse(dup['ok'])
        self.assertEqual(dup['duplicate_of']['norm'], n)
        self.assertEqual(answers._learned(), {'How many years of experience do you have with Python?': '4'})
        self.assertTrue(Q.add('Years of experience with Java?', '1')['ok'])   # different subject: not a duplicate
        u = Q.update(norm_=n, answer='5')
        self.assertEqual(u['entry']['answer'], '5')
        self.assertEqual(answers.lookup('Years of Python experience?')['answer'], '5')
        self.assertCommentsKept()
        d = Q.delete(norm_=n)
        self.assertEqual(d['deleted'], ['How many years of experience do you have with Python?'])
        self.assertEqual(list(answers._learned()), ['Years of experience with Java?'])
        with self.assertRaises(KeyError):
            Q.delete(norm_=n)
        self.assertCommentsKept()
        self.assertIn('learned:', text())

    def test_update_question_wording_dedupes(self):
        a = Q.add('Do you hold a valid driving license?', 'Yes')['entry']['norm']
        b = Q.add('Are you open to night shifts?', 'No')['entry']['norm']
        r = Q.update(norm_=b, answer='No', question='Do you have a valid driving license?')
        self.assertFalse(r['ok'])
        self.assertEqual(r['duplicate_of']['norm'], a)
        r = Q.update(norm_=b, answer='Sometimes', question='Are you open to working night shifts?')
        self.assertEqual(r['entry']['question'], 'Are you open to working night shifts?')

    def test_structured_update_and_clear_not_delete(self):
        r = Q.update(key='availability.notice_period', answer='30 days')
        self.assertEqual(r['label'], 'Availability, notice period')
        data = yaml.safe_load(text())
        self.assertEqual(data['availability']['notice_period'], '30 days')
        self.assertCommentsKept()
        self.assertEqual(answers.sources()['availability.notice_period']['source'], 'you')
        Q.clear('availability.notice_period')
        self.assertEqual(yaml.safe_load(text())['availability']['notice_period'], 'ASK')
        with self.assertRaises(ValueError):
            Q.delete(key='availability.notice_period')
        with self.assertRaises(KeyError):
            Q.update(key='availability.no_such_key', answer='x')
        with self.assertRaises(ValueError):
            Q.update(key='learned.x', answer='x')
        self.assertCommentsKept()

    def test_add_answers_open_questions_and_unblocks(self):
        with db.connect() as c:
            jid, _ = db.upsert_job(c, {'platform': 'linkedin', 'native_id': 'qa1', 'url': 'https://example.com/qa1',
                                       'title': 'Analyst', 'company': 'Fictional Co'})
            db.set_fields(c, jid, status='needs_you', resume_path='out/x.pdf')
            answers.log(c, jid, 'Do you currently hold a security clearance?', '', 'needs_you')
        r = Q.add('Do you hold a security clearance?', 'No')
        self.assertEqual(r['answered_open']['unblocked_jobs'], [jid])
        self.assertEqual(list(answers._learned()), ['Do you hold a security clearance?'])   # one entry, user's wording
        with db.connect() as c:
            self.assertEqual(db.get(c, jid)['status'], 'tailored')

    def test_validation(self):
        with self.assertRaises(ValueError):
            Q.add('', 'x')
        with self.assertRaises(ValueError):
            Q.add('Question?', '  ')
        with self.assertRaises(ValueError):
            Q.update(norm_='x', answer='')
        with self.assertRaises(KeyError):
            Q.update(norm_='no such thing', answer='y')


class ManualQuestions(Base):
    def test_log_open_and_answered(self):
        r = Q.log_question('What is your preferred interview language?')
        self.assertTrue(r['open'])
        with db.connect() as c:
            open_q = answers.open_grouped(c)
        self.assertEqual([q['id'] for q in open_q], [r['id']])
        self.assertEqual(open_q[0]['blocking'], 0)                    # no job: not holding anything up
        r2 = Q.log_question('Can you start within two weeks?', 'Yes')
        self.assertEqual(r2['answered_questions'], 1)
        self.assertEqual(answers._learned()['Can you start within two weeks?'], 'Yes')
        with self.assertRaises(KeyError):
            Q.log_question('Anything?', job_id='linkedin:none')


class CliAndRoutes(Base):
    def test_cli(self):
        r = run('answer-add', 'Do you speak French?', 'No', '--options', '["Yes","No"]')
        self.assertTrue(r['ok'])
        self.assertFalse(run('answer-add', 'Do you speak French?', 'Yes')['ok'])
        self.assertEqual(run('answers-list')['counts']['learned'], 1)
        self.assertTrue(run('answer-update', 'availability.earliest_start', 'Immediately')['ok'])
        self.assertTrue(run('answer-delete', r['entry']['norm'])['ok'])
        self.assertFalse(run('answer-delete', 'nothing here')['ok'])
        self.assertCommentsKept()

    def test_routes(self):
        from dashboard import server
        server._ROUTES = None
        r = server.feature_route('POST', '/api/answers', {}, {'question': 'Do you have a car?', 'answer': 'Yes'})
        n = r['entry']['norm']
        self.assertIn('duplicate_of', server.feature_route('POST', '/api/answers', {}, {'question': 'Do you have a car?', 'answer': 'No'}))
        server.feature_route('POST', '/api/answers/update', {}, {'norm': n, 'answer': 'No'})
        server.feature_route('POST', '/api/answers/update', {}, {'key': 'languages.english', 'answer': 'Fluent'})
        g = server.feature_route('GET', '/api/answers', {}, None)
        self.assertEqual(g['learned'][0]['answer'], 'No')
        self.assertEqual(next(i for s in g['sections'] for i in s['items'] if i['key'] == 'languages.english')['value'], 'Fluent')
        server.feature_route('POST', '/api/answers/delete', {}, {'norm': n})
        self.assertEqual(server.feature_route('GET', '/api/answers', {}, None)['learned'], [])
        q = server.feature_route('POST', '/api/questions', {}, {'question': 'Preferred pronouns?'})
        self.assertTrue(q['open'])
        a = server.save_answer(q['id'], 'Prefer not to say')            # the existing /api/question/<id> path
        self.assertTrue(a['ok'])
        self.assertCommentsKept()
        server._ROUTES = None


if __name__ == '__main__':
    unittest.main()
