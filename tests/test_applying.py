"""Applying and what comes after, as whole journeys through the CLI, on fictional data: approval and unattended runs, the
answer bank (a wrong match is worse than no match), a crash mid-application, undo, follow-ups around interviews, practice.
Run: JH_TEST_PDF=1 python3 -m unittest discover -s tests -v"""
import contextlib, datetime as dt, io, json, os, shutil, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
TMP = Path(tempfile.mkdtemp(prefix='jh-applying-test-'))
_ENV = {}

import yaml  # noqa: E402
import answers as A, db, jh  # noqa: E402
from features import (apply_safety as S, export as E, external_ats as X, followups as FU, interview_prep as IP,  # noqa: E402
                      pipeline as P, qa as Q, warm_paths as W)


def setUpModule():
    for k in ('JOB_HUNT_HOME', 'CLAUDE_CODE_ENTRYPOINT', 'JOB_HUNT_UNATTENDED'):
        _ENV[k] = os.environ.pop(k, None)
    os.environ['JOB_HUNT_HOME'] = str(TMP)


def tearDownModule():
    for k, v in _ENV.items():
        os.environ.pop(k, None)
        if v is not None:
            os.environ[k] = v
    shutil.rmtree(TMP, ignore_errors=True)


def run(*args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            jh.main(list(args))
        except SystemExit:
            pass
    return json.loads(buf.getvalue())


def ago(**kw):
    return (dt.datetime.now().astimezone() - dt.timedelta(**kw)).isoformat(timespec='seconds')


N = [0]


class Base(unittest.TestCase):
    def setUp(self):
        for f in ('facts.yaml', 'profile.yaml', 'answers.yaml'):
            shutil.copy(ROOT / 'templates' / f, TMP / f)
        (TMP / 'data' / 'answer_meta.json').unlink(missing_ok=True)
        with db.connect() as c:
            for t in ('jobs', 'events', 'questions', 'followups', 'interviews', 'platform_events', 'runs'):
                c.execute(f'DELETE FROM {t}')

    def job(self, **kw):
        """A fictional job that passes every gate check."""
        N[0] += 1
        add = {'platform': 'bayt', 'native_id': f'a{N[0]}', 'url': f'https://example.com/jobs/{N[0]}', 'title': 'Product Manager',
               'apply_url': f'https://careers.example.com/openings/{N[0]}', 'company': f'Fictional Co {N[0]}',
               'location': 'Dubai, United Arab Emirates', 'work_mode': 'hybrid', 'salary_text': 'AED 25,000 per month',
               'posted_at': db.now(), 'description': 'Own a fictional wallet app.'}
        extra = {k: kw.pop(k) for k in ('status', 'applied_at', 'outcome') if k in kw}
        add.update(kw)
        with db.connect() as c:
            jid, _ = db.upsert_job(c, add)
            d = db.job_dir(jid)
            (d / 'Sample-Candidate-Resume.pdf').write_bytes(b'%PDF-1.4 fake')
            (d / 'truthcheck.json').write_text('{"ok": true}')
            db.set_fields(c, jid, **{'status': 'tailored', 'fit_score': 80, 'ats_after': 80, 'variant': 'PM',
                                     'resume_path': str((d / 'Sample-Candidate-Resume.pdf').relative_to(TMP)), **extra})
        return jid

    def row(self, jid):
        with db.connect() as c:
            return db.get(c, jid)

    def card(self, jid):
        return next(j for col in P.board()['columns'] for j in col['jobs'] if j['id'] == jid)

    def followups(self, jid, kind):
        return [f for f in FU.listing(include_closed=True, job_id=jid) if f['kind'] == kind]


# Real wordings of form questions. SAME: one answer fits both. DIFF: reusing the answer would put something wrong on a form.
SAME = [
    ('What is your notice period?', 'How much notice do you need to give?'),
    ('What is your notice period?', 'Current notice period'),
    ('What is your notice period?', 'How long is your notice period?'),
    ('What is your notice period?', 'Please state your notice period'),
    ('When can you start?', 'What is your earliest start date?'),
    ('When can you start?', 'How soon can you join?'),
    ('When can you start?', 'Available start date'),
    ('When can you start?', 'What is your earliest possible start date?'),
    ('When can you start?', 'When are you available to start work?'),
    ('When can you start?', 'Desired start date'),
    ('What are your salary expectations?', 'Expected salary'),
    ('What are your salary expectations?', 'What is your desired salary?'),
    ('What are your salary expectations?', 'What is your expected compensation for this role?'),
    ('What are your salary expectations?', 'ECTC'),
    ('What is your current salary?', 'Current CTC'),
    ('What is your current salary?', 'Present salary'),
    ('What is your expected annual salary?', 'Expected salary per year'),
    ('Expected monthly salary', 'Salary expectation (per month)'),
    ('Are you legally authorized to work in the United States?', 'Are you authorized to work in the US?'),
    ('Are you legally authorized to work in the United States?', 'Do you have the legal right to work in the U.S.?'),
    ('Are you legally authorized to work in the United States?', 'Are you eligible to work in the USA?'),
    ('Do you have the right to work in the UK?', 'Are you legally entitled to work in the United Kingdom?'),
    ('Will you now or in the future require sponsorship for employment visa status (e.g., H-1B visa status)?',
     'Will you now, or in the future, require visa sponsorship?'),
    ('Do you require visa sponsorship?', 'Do you need sponsorship for a work visa?'),
    ('Are you willing to relocate?', 'Would you be open to relocation?'),
    ('Are you willing to relocate?', 'Willing to relocate?'),
    ('Are you willing to relocate?', 'Are you willing to relocate for this position?'),
    ('How many years of experience do you have with Python?', 'Years of Python experience'),
    ('How many years of work experience do you have?', 'Total years of professional experience'),
    ('Mobile number', 'Phone'),
    ('LinkedIn profile URL', 'LinkedIn'),
    ('What is your highest level of education?', 'Highest education level completed'),
    ('Are you at least 18 years old?', 'Are you 18 years of age or older?'),
    ('Are you at least 18 years old?', 'Are you over 18?'),
    ('Are you comfortable working on-site?', 'Are you comfortable working onsite?'),
    ("Do you have a valid driver's license?", 'Do you have a valid driving licence?'),
    ('What is your level of proficiency in English?', 'English proficiency level'),
]
DIFF = [
    ('Do you need sponsorship?', 'Are you authorized to work?'),
    ('Do you require sponsorship to work in the US?', 'Are you authorized to work in the US without sponsorship?'),
    ('Are you authorized to work in the US?', 'Are you authorized to work in the US without sponsorship?'),
    ('Are you able to work in the US without sponsorship?', 'Are you able to work in the US with sponsorship?'),
    ('What is your current salary?', 'What is your expected salary?'),
    ('What is your salary?', 'What is your current salary?'),
    ('What is your expected monthly salary?', 'What is your expected annual salary?'),
    ('Expected salary in KWD', 'Expected salary in USD'),
    ('Expected hourly rate', 'Expected salary'),
    ('What is your notice period?', 'When can you start?'),
    ('What is your notice period?', 'Do you have a notice period?'),
    ('Are you legally authorized to work in the US?', 'Are you legally authorized to work in the UK?'),
    ('Are you legally authorized to work in Canada?', 'Are you legally authorized to work in the US?'),
    ('Are you legally authorized to work in this country?', 'Are you legally authorized to work in the UK?'),
    ('How many years of management experience do you have?',
     'How many years of project management experience do you have?'),
    ('How many years of experience do you have with Java?', 'How many years of experience do you have with JavaScript?'),
    ('How many years of experience with C?', 'How many years of experience with C++?'),
    ('Do you have 3+ years of experience in sales?', 'Do you have 5+ years of experience in sales?'),
    ('Are you under 18 years of age?', 'Are you above 18 years of age?'),
    ('Are you a US citizen?', 'Are you authorized to work in the US?'),
    ('What is your visa status?', 'Do you require visa sponsorship?'),
    ('Do you currently require sponsorship?', 'Will you in the future require sponsorship?'),
    ('How many languages do you speak?', 'What languages do you speak?'),
    ('Are you willing to relocate?', 'Do you require relocation assistance?'),
    ('Are you willing to relocate?', 'Are you willing to relocate to Dubai?'),
    ('Are you willing to travel up to 25%?', 'Are you willing to travel up to 50%?'),
    ('First name', 'Last name'),
    ('Who is your current employer?', 'Who is your previous employer?'),
    ('Are you currently employed by Contoso?', 'Have you previously been employed by Contoso?'),
    ('Have you or any member of your immediate family previously worked for Contoso Ltd?',
     'Have you or any member of your immediate family previously worked for Northwind Ltd?'),
    ('Do you have experience with SQL?', 'How many years of experience do you have with SQL?'),
    ('Are you willing to work night shifts?', 'Are you willing to work weekends?'),
    ('Do you have a work permit?', 'Are you authorized to work?'),
    ('Why are you leaving your current job?', 'Why do you want this job?'),
    ('Are you able to work full-time?', 'Are you able to work part-time?'),
    ('هل لديك رخصة قيادة؟', 'ما هي جنسيتك؟'),
    ('Avez-vous un permis de conduire ?', 'Quelle est votre nationalité ?'),
    ("Do you have a Bachelor's degree?", "Do you have a Master's degree?"),
    ('Have you been convicted of a crime?', 'Have you never been convicted of a crime?'),
    ('Are you comfortable working remotely?', 'Are you comfortable working onsite?'),
    ('Do you have a disability?', 'Do you need accommodation for a disability?'),
    ('What is your availability to start?', 'What is your availability for an interview?'),
    ('What is your minimum salary?', 'What is your expected salary?'),
    ('Do you have any certifications?', 'Do you have a PMP certification?'),
    ('Can you start immediately?', 'When can you start?'),
    ('Do you not require sponsorship?', 'Do you require sponsorship?'),
]


class Matching(Base):
    def test_reworded_questions_match(self):
        for a, b in SAME:
            self.assertEqual(A.norm(a), A.norm(b), (a, b))
            self.assertEqual(A.similarity(a, b), 1.0)

    def test_different_questions_never_match(self):
        more = [('Start date of your current job', 'When can you start?'), ('Title', 'Job title'),
                ('Current location', 'Preferred location')]
        for a, b in DIFF + more:
            self.assertNotEqual(A.norm(a), A.norm(b), (a, b))
            self.assertLess(A.similarity(a, b), A.THRESHOLD)

    def test_a_full_bank_finds_only_the_right_answer(self):
        bank = {}
        for q in [x for pair in DIFF for x in pair if not A.is_followup(x)]:
            bank.setdefault(A.norm(q), q)
        self.assertGreaterEqual(len(bank), 40)
        A._write_learned({q: f'answer {i}' for i, q in enumerate(bank.values())})
        for i, q in enumerate(bank.values()):
            self.assertEqual((A.lookup(q) or {}).get('answer'), f'answer {i}', q)

    def test_answers_that_depend_on_the_job(self):
        uk, uk2 = self.job(location='London, UK'), self.job(location='Manchester, United Kingdom')
        us, remote = self.job(location='Austin, TX, United States'), self.job(location='Remote', work_mode='remote')
        q = 'Will you now or in the future require sponsorship?'
        asked = run('question', uk, q, '', 'needs_you', '--options', '["Yes","No"]')
        run('question', us, q, '', 'needs_you')
        self.assertEqual(len(run('questions')), 2)                     # two countries, two answers
        self.assertEqual(run('answer', str(asked['id']), 'No')['answered_questions'], 1)
        self.assertEqual(run('question', uk2, q, '', 'needs_you')['already_answered']['answer'], 'No')
        for other in (us, remote):
            self.assertIsNone(run('answer-lookup', q, '--job', other))
        here = 'Are you authorized to work in the country where this job is located?'
        run('answer', str(run('question', uk, here, '', 'needs_you')['id']), 'Yes')
        self.assertEqual(run('answer-lookup', here, '--job', uk2)['answer'], 'Yes')
        self.assertIsNone(run('answer-lookup', here, '--job', us))
        why = 'Why do you want to work here?'
        run('answer', str(run('question', uk, why, 'Your wallet product.', 'drafted')['id']), 'Your wallet product.')
        self.assertIsNone(run('answer-lookup', why, '--job', uk2))
        self.assertEqual(run('answer-lookup', why, '--job', uk)['answer'], 'Your wallet product.')

    def test_if_yes_explain_is_used_once(self):
        a, b = self.job(status='needs_you'), self.job(status='needs_you')
        q = run('question', a, 'If yes, please explain', '', 'needs_you')
        run('question', b, 'If yes, please explain', '', 'needs_you')
        r = run('answer', str(q['id']), 'A relative works in the Cairo office')
        self.assertEqual((r['answered_questions'], r['unblocked_jobs'], r['saved_as']), (1, [a], None))
        self.assertEqual(A._learned(), {})
        self.assertIsNone(run('answer-lookup', 'If yes, please explain', '--job', b))
        self.assertIn('already_answered', run('question', a, 'If yes, please explain', '', 'needs_you'))   # resumed form: no loop
        self.assertFalse(run('answer-add', 'If yes, please explain', 'x')['ok'])

    def test_deleted_changed_and_outdated_answers(self):
        jid = self.job()
        q = run('question', jid, 'Do you have a driving license?', '', 'needs_you')
        run('answer', str(q['id']), 'Yes')
        run('answer', str(q['id']), 'No')
        self.assertEqual(run('answer-lookup', 'Do you have a driving licence?')['answer'], 'No')
        run('answer-delete', A.norm('Do you have a driving license?'))
        self.assertIsNone(run('answer-lookup', 'Do you have a driving license?', '--job', jid))
        A._write_learned({'When can you start?': '2020-01-05'})
        self.assertIsNone(A.lookup('When can you start?'))             # a start date that has passed
        A._write_learned({'When can you start?': '2099-01-05'})
        self.assertEqual(A.lookup('When can you start?')['answer'], '2099-01-05')


class AnswersFile(Base):
    def test_any_text_survives_and_other_sections_stay(self):
        f = TMP / 'answers.yaml'
        f.write_text(f.read_text() + '\n# my own notes\nextra:\n  mine: kept\n')
        for text in ('Line one\nLine two', r'C:\new\table \1 "quoted"', "It's: fine # really"):
            A._write_learned({'Anything else?': text, 'Deux questions ?': 'oui'})
            data = yaml.safe_load(f.read_text())
            self.assertEqual(data['learned'], {'Anything else?': text, 'Deux questions ?': 'oui'})
            self.assertEqual(data['extra'], {'mine': 'kept'})
            self.assertIn('# my own notes', f.read_text())

    def test_hand_written_yaml_values(self):
        f = TMP / 'answers.yaml'
        f.write_text(f.read_text().split('\nlearned:')[0] + '\nlearned:\n  Do you have a car?: Yes\n  Graduation date: 2015-06-01\n')
        hit = A.lookup('Do you have a car?', ['Yes', 'No'])
        self.assertEqual((hit['answer'], hit['fits_options']), ('Yes', True))
        self.assertTrue(Q.add('Do you smoke?', 'No')['ok'])             # a date in the file must not block saving
        self.assertEqual(A._learned()['Graduation date'], '2015-06-01')

    def test_secrets_are_never_stored(self):
        jid = self.job()
        for q in ('Password', 'Enter the 6-digit code we sent to your phone', 'One-time passcode', 'Social Security Number'):
            self.assertFalse(run('question', jid, q, 'zz-secret-zz', 'drafted')['ok'], q)
            self.assertFalse(run('answer-add', q, 'zz-secret-zz')['ok'], q)
            self.assertFalse(run('question-log', q, 'zz-secret-zz')['ok'], q)
        run('receipt-field', jid, 'Password', 'zz-secret-zz')
        for p in TMP.rglob('*'):
            if p.is_file():
                self.assertNotIn(b'zz-secret-zz', p.read_bytes(), p)


class Approval(Base):
    def test_no_submit_without_a_yes_in_this_conversation(self):
        jid = self.job()
        with db.connect() as c:
            db.set_fields(c, jid, status='queued', approved_at=db.now())    # approved on the dashboard: still not enough
        r = run('gate', jid)
        self.assertFalse(r['ok'])
        self.assertIn('approved', r['reasons'][0])
        self.assertEqual(self.row(jid)['status'], 'queued')
        self.assertFalse(run('applied', jid, ' ')['ok'])
        for s in ('applying', 'applied'):                                   # no way around the gate
            self.assertFalse(run('status', jid, s)['ok'])
        self.assertTrue(run('gate', jid, '--approved')['ok'])

    def test_unattended_runs_never_submit(self):
        jid = self.job()
        for env in ({'JOB_HUNT_UNATTENDED': '1'}, {'CLAUDE_CODE_ENTRYPOINT': 'sdk-cli'}):
            with mock.patch.dict(os.environ, env):
                self.assertFalse(run('gate', jid, '--approved')['ok'], env)
        rid = run('run-start', 'daily')['run_id']
        self.assertFalse(run('gate', jid, '--approved')['ok'])
        self.assertEqual(self.row(jid)['status'], 'tailored')
        run('run-end', str(rid), '{}')
        self.assertTrue(run('gate', jid, '--approved')['ok'])

    def test_daily_run_submits_only_with_the_users_standing_yes(self):
        prof = TMP / 'profile.yaml'
        base = prof.read_text(encoding='utf-8')
        jid = self.job()
        run('run-start', 'daily')
        for v in ('false', '"yes"', '1'):                                   # only a plain true counts
            prof.write_text(base + f'\napplying:\n  daily_run_submits: {v}\n', encoding='utf-8')
            self.assertFalse(run('gate', jid, '--approved')['ok'], v)
        prof.write_text(base + '\napplying:\n  daily_run_submits: true\n', encoding='utf-8')
        for env in ({'JOB_HUNT_UNATTENDED': '1'}, {'CLAUDE_CODE_ENTRYPOINT': 'sdk-cli'}):   # resume workers stay blocked
            with mock.patch.dict(os.environ, env):
                self.assertFalse(run('gate', jid, '--approved')['ok'], env)
        self.assertFalse(run('gate', jid)['ok'])
        low = self.job()
        with db.connect() as c:
            db.set_fields(c, low, fit_score=10)
        self.assertFalse(run('gate', low, '--approved')['ok'])              # every other check still applies
        self.assertTrue(run('gate', jid, '--approved')['ok'])

    def test_every_failing_check_refuses(self):
        for change in ({'fit_score': 10}, {'ats_after': 5}, {'resume_path': None}, {'status': 'needs_you'}):
            jid = self.job()
            with db.connect() as c:
                db.set_fields(c, jid, **change)
            r = run('gate', jid, '--approved')
            self.assertFalse(r['ok'], change)
            self.assertTrue(r['reasons'])
            self.assertNotEqual(self.row(jid)['status'], 'applying')
        jid = self.job()
        (db.job_dir(jid) / 'truthcheck.json').write_text('{"ok": false}')
        self.assertFalse(run('gate', jid, '--approved')['ok'])

    def test_missing_arguments_show_usage_and_example(self):
        for cmd in jh.APPLY_CMDS:
            err = run(cmd)['error']
            self.assertIn(f'"{cmd}" needs more information. Usage: jh.py {cmd} ', err)
            self.assertIn(f'Example: jh.py {cmd} ', err)
        self.assertIn('needs more information. Usage: jh.py', run('status', 'linkedin:123')['error'])
        self.assertIn('Not found: nope', run('gate', 'nope', '--approved')['error'])
        self.assertIn('not a question number', run('answer', 'abc', 'x')['error'])
        for bad in (('status', self.job(), 'done'), ('outcome', self.job(), 'hired'), ('question', self.job(), 'Q?', 'a', 'guess')):
            self.assertFalse(run(*bad)['ok'], bad)


class Journeys(Base):
    def test_whole_application(self):
        jid = self.job()
        self.assertTrue(run('gate', jid, '--approved')['ok'])
        run('receipt-field', jid, 'Email', 'sample.candidate@example.com', '--source', 'bank')
        q = run('question', jid, 'Do you own a car?', '', 'needs_you', '--options', '["Yes","No"]')
        run('status', jid, 'needs_you', 'question: own a car')
        self.assertFalse(run('gate', jid, '--approved')['ok'])
        self.assertEqual(run('answer', str(q['id']), 'Yes')['unblocked_jobs'], [jid])
        self.assertTrue(run('gate', jid, '--approved')['ok'])
        self.assertFalse(run('applied', jid, '  ')['ok'])                  # applied means confirmed
        self.assertTrue(run('applied', jid, 'Thank you for applying')['ok'])
        self.assertIn('Email', {f['label'] for f in run('receipt', jid)['fields']})
        self.assertFalse(run('applied', jid, 'again')['ok'])
        self.assertFalse(run('gate', jid, '--approved')['ok'])
        self.assertFalse(run('status', jid, 'failed')['ok'])               # a sent application stays sent
        with db.connect() as c:
            db.set_fields(c, jid, applied_at=ago(days=8))
        run('followups-refresh')
        self.assertEqual([i['kind'] for i in run('followups', '--due')['items']], ['follow_up'])
        run('stage', jid, 'screening')
        run('stage', jid, 'interview')
        run('interview-add', jid, '--at', (dt.datetime.now() + dt.timedelta(days=3)).isoformat(timespec='minutes'), '--kind', 'video')
        self.assertEqual(run('followups', '--due')['items'], [])           # the interview has not taken place yet
        run('stage', jid, 'offer')
        run('outcome', jid, 'received')                                    # a late confirmation mail is no step back
        self.assertEqual((self.card(jid)['stage'], self.row(jid)['outcome']), ('offer', 'offer'))

    def test_crash_and_resume(self):
        jid = self.job()
        run('gate', jid, '--approved')
        run('receipt-field', jid, 'City', 'Dubai')
        run('question', jid, 'Do you own a car?', 'Yes', 'drafted')
        self.assertEqual([j['id'] for j in run('queue')['interrupted']], [jid])
        self.assertFalse(run('gate', jid, '--approved')['ok'])             # never straight into a second submit
        self.assertTrue(run('status', jid, 'tailored', 'resuming')['ok'])
        self.assertTrue(run('gate', jid, '--approved')['ok'])
        self.assertIn('City', {f['label'] for f in run('receipt', jid)['fields']})
        run('question', jid, 'Do you own a car?', 'Yes', 'drafted')
        with db.connect() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM questions').fetchone()[0], 1)
        run('applied', jid, 'Application received')
        self.assertFalse(run('queue').get('interrupted'))

    def test_captcha_stops_that_platform_only(self):
        a, b, other = self.job(), self.job(), self.job(platform='indeed')
        run('gate', a, '--approved')
        run('health-event', 'bayt', 'captcha', 'puzzle')
        run('status', a, 'needs_you', 'CAPTCHA')
        self.assertFalse(run('gate', b, '--approved')['ok'])
        self.assertTrue(run('gate', other, '--approved')['ok'])

    def test_same_posting_twice(self):
        a = self.job(company='Contoso')
        b = self.job(company='Contoso', platform='indeed')
        run('gate', a, '--approved')
        run('applied', a, 'Application sent')
        with db.connect() as c:
            db.set_fields(c, b, status='tailored')
        r = run('gate', b, '--approved')
        self.assertFalse(r['ok'])
        self.assertTrue(any('already applied' in w for w in r['reasons']), r)

    def test_sent_by_the_user(self):
        jid = self.job(status='needs_you')
        self.assertTrue(run('applied', jid, '--by-user', 'on their careers page')['ok'])
        self.assertEqual(self.row(jid)['status'], 'applied')
        self.assertIn('on their careers page', self.row(jid)['evidence'])


class Undo(Base):
    def test_days_in_stage_and_reminders_come_back(self):
        jid = self.job(status='applied', applied_at=ago(days=10), outcome='no_response')
        FU.refresh(jid)
        run('stage', jid, 'interview')
        self.assertEqual(self.followups(jid, 'follow_up')[0]['status'], 'dismissed')
        self.assertTrue(run('stage', jid, 'applied')['undone'])
        c = self.card(jid)
        self.assertEqual((c['stage'], c['days_in_stage'], c['outcome']), ('applied', 10, 'no_response'))
        self.assertEqual(self.followups(jid, 'follow_up')[0]['status'], 'due')
        self.assertEqual(self.followups(jid, 'thank_you') + self.followups(jid, 'check_in'), [])

    def test_undo_several_moves(self):
        jid = self.job(status='applied', applied_at=ago(days=10), outcome='received')
        for s in ('screening', 'interview', 'rejected'):
            run('stage', jid, s)
        for s in ('interview', 'screening', 'applied'):
            self.assertTrue(run('stage', jid, s).get('undone'), s)
        c = self.card(jid)
        self.assertEqual((c['stage'], c['days_in_stage'], c['outcome']), ('applied', 10, 'received'))

    def test_a_later_step_back_is_not_an_undo(self):
        jid = self.job(status='applied', applied_at=ago(days=20), outcome='no_response')
        run('stage', jid, 'interview')
        with db.connect() as c:
            c.execute("UPDATE events SET ts=? WHERE job_id=? AND kind='stage'", (ago(days=3), jid))
        self.assertFalse(run('stage', jid, 'applied').get('undone'))
        self.assertEqual(self.card(jid)['days_in_stage'], 0)

    def test_no_reply_suggestion_survives_undo(self):
        jid = self.job(status='applied', applied_at=ago(days=45), outcome='no_response')
        run('stage', jid, 'screening')
        run('stage', jid, 'applied')
        self.assertEqual(P.board()['suggest_ghosted'], [jid])


class AroundInterviews(Base):
    def test_closed_stages_stop_reminders(self):
        for stage in ('withdrawn', 'ghosted', 'rejected'):
            jid = self.job(status='applied', applied_at=ago(days=8), outcome='no_response')
            FU.refresh(jid)
            run('stage', jid, stage)
            FU.refresh()
            self.assertEqual(FU.listing(job_id=jid), [], stage)
            run('stage', jid, 'applied')
            self.assertEqual([f['status'] for f in FU.listing(job_id=jid)], ['due'], stage)

    def test_dismissed_by_the_user_stays_dismissed(self):
        jid = self.job(status='applied', applied_at=ago(days=8), outcome='no_response')
        FU.refresh(jid)
        run('followup-dismiss', str(self.followups(jid, 'follow_up')[0]['id']))
        run('stage', jid, 'interview')
        run('stage', jid, 'applied')
        self.assertEqual(FU.listing(job_id=jid), [])

    def test_thank_you_per_round_on_the_day(self):
        jid = self.job(status='applied', applied_at=ago(days=8), outcome='no_response')
        run('stage', jid, 'interview')
        at = [(dt.datetime.now().astimezone() + dt.timedelta(days=d)).isoformat(timespec='seconds') for d in (2, 6, 9)]
        due = lambda: sorted(FU.K.parse(f['due_at']) for f in self.followups(jid, 'thank_you'))
        want = lambda *i: [FU.K.parse(at[x]) for x in i]
        one = run('interview-add', jid, '--at', at[0], '--kind', 'video')['interview']['id']
        two = run('interview-add', jid, '--at', at[1], '--kind', 'onsite')['interview']['id']
        self.assertEqual(due(), want(0, 1))
        run('interview-update', str(two), '--at', at[2])
        self.assertEqual(due(), want(0, 2))
        check = FU.K.parse(self.followups(jid, 'check_in')[0]['due_at'])
        self.assertEqual((check - FU.K.parse(at[2])).days, FU.config()['after_days'])
        run('interview-update', str(one), '--result', 'cancelled')
        self.assertEqual(due(), want(2))

    def test_moved_interview_moves_on_the_card(self):
        jid = self.job(status='applied', applied_at=ago(days=8), outcome='interview')
        day = [(dt.date.today() + dt.timedelta(days=d)).isoformat() for d in (3, 5)]
        iid = run('interview-add', jid, '--at', day[0], '--kind', 'video')['interview']['id']
        run('interview-update', str(iid), '--at', day[1])
        self.assertTrue(self.card(jid)['next_step_at'].startswith(day[1]))


ANSWER = ('At Northwind Digital I launched a mobile wallet in the UAE and Saudi Arabia and it reached 120,000 active users in the '
          'first year. I owned the roadmap and backlog, worked closely with the compliance team, and kept the scope small enough '
          'to ship early and learn from real customers before adding more features.')


class Prep(Base):
    def item(self, **kw):
        return {'question': 'Tell me about a launch.', 'category': 'behavioral', 'answer': ANSWER,
                'sources': [{'type': 'facts', 'ref': 'northwind.wallet.launch', 'text': 'grew it to a billion users'}], **kw}

    def test_sources_are_real(self):
        jid = self.job(status='applied', applied_at=ago(days=3), outcome='interview')
        for src, want in (({'type': 'resume'}, 'says nothing'), ({'type': 'facts', 'text': 'I know Kubernetes'}, 'unknown facts.yaml id'),
                          ({'type': 'facts', 'ref': 'kubernetes'}, 'unknown facts.yaml id'),
                          ({'type': 'answers', 'ref': 'availability.no_such_key'}, 'not filled in')):
            r = IP.save_questions(jid, [self.item(sources=[src])])
            self.assertFalse(r['ok'], src)
            self.assertTrue(any(want in e for e in r['errors']), (want, r))
        self.assertTrue(IP.save_questions(jid, [self.item()])['ok'])
        self.assertIn('120,000', IP.load_questions(jid)['questions'][0]['sources'][0]['text'])   # the fact itself, not the claim

    def test_practice_context_and_export(self):
        jid = self.job(status='applied', applied_at=ago(days=3), outcome='interview', company='Contoso Pay')
        self.assertIn('hint', run('interview-questions-context', jid, '--practice'))
        IP.save_questions(jid, [self.item(), self.item(question='Why this role?', category='motivation')])
        ctx = run('interview-questions-context', jid, '--practice')
        self.assertEqual((ctx['left'], ctx['questions'][0]['answer']), (2, ANSWER))
        run('interview-question-mark', jid, str(ctx['questions'][0]['id']), '--practiced', 'true', '--user-answer', 'My version')
        ctx = run('interview-questions-context', jid, '--practice')
        self.assertEqual((ctx['left'], ctx['questions'][0]['question']), (1, 'Why this role?'))
        self.assertTrue(IP.export(jid).startswith('# Interview prep: Product Manager at Contoso Pay\n'))   # without a brief too


class MarkdownExport(Base):
    BAD = '<img src=x onerror=alert(1)> [Apply](javascript:alert(1)) ![p](https://evil.example/p.png) a|b'

    def check(self, md):
        self.assertNotIn('<img', md)
        self.assertNotIn('<script', md)
        self.assertNotRegex(md, r'(?<!\\)\[[^\]]*(?<!\\)\]\(\s*javascript')
        self.assertNotIn('![', md)

    def test_text_from_job_pages_is_escaped(self):
        desc = 'About us\n===\n# Big\n- one\n</details><script>alert(1)</script>\n[click](https://evil.example)'
        jid = self.job(title=self.BAD, company='<b>Evil</b>\r| Co', description=desc)
        self.assertTrue(run('gate', jid, '--approved')['ok'])
        run('receipt-field', jid, 'Cover <script>note</script>', self.BAD)
        self.assertTrue(run('applied', jid, 'Thanks <b>you</b>')['ok'])
        run('stage', jid, 'interview')
        run('question', jid, 'Why <script>us</script>?', '', 'needs_you')
        FU.refresh(jid)
        fid = self.followups(jid, 'thank_you')[0]['id']
        with db.connect() as c:
            c.execute("UPDATE followups SET draft='Hi <img src=x> [x](javascript:1)', status='drafted' WHERE id=?", (fid,))
        for view in ('applied', 'pipeline', 'jobs', 'questions', 'followups', 'receipts', 'activity'):
            md = E.export(view, 'md')['body']
            self.check(md)
            for line in md.splitlines():                                  # every table row keeps its number of cells
                if line.startswith('| ') and 'evil.example' in line:
                    head = next(h for h in md.splitlines() if h.startswith('|---'))
                    if view in ('applied', 'jobs', 'activity'):
                        self.assertEqual(len(E.re.split(r'(?<!\\)\|', line)), head.count('|') + 1, view)
            self.assertNotIn('evil.example)', E.re.sub(r'\\\]\([^)]*\)', '', md), view)    # no live link
        receipts = E.export('receipts', 'md')['body']
        self.assertEqual(receipts.count('</details>'), receipts.count('<details>'))
        self.assertNotRegex(receipts, r'(?m)^# Big|^===')
        self.assertIn('- one', receipts)
        IP.save_questions(jid, [{'question': 'Tell me about <script>x</script> a launch.', 'category': 'behavioral', 'answer': ANSWER,
                                 'sources': [{'type': 'facts', 'ref': 'northwind.wallet.launch'}]}])
        self.check(IP.export(jid))
        self.assertIn('Tell me about &lt;script>', IP.export(jid))
        data = json.loads(E.export('applied', 'json')['body'])['items'][0]     # JSON keeps the original
        self.assertEqual(data['title'], self.BAD)
        self.assertIn(self.BAD, IP.export(jid, 'json'))

    def test_ordinary_text_stays_readable(self):
        for t in ('C++ / C# Developer (R&D)', 'Senior Engineer - Payments, AT&T', '#1 Sales Rep', 'snake_case admin', 'Café Manager 50%+'):
            self.assertEqual(E._cell(t), t)
        self.assertEqual(E._cell(E.url('https://linkedin.example/in/a_b-c')), 'https://linkedin.example/in/a_b-c')
        self.assertEqual(E.link('Site', 'https://x.example/a(1)'), '[Site](https://x.example/a%281%29)')
        self.assertNotIn('](', E.link('Site', 'javascript:alert(1)'))


class Portals(Base):
    def test_ats_diff_labels(self):
        a = yaml.safe_load((TMP / 'answers.yaml').read_text())
        a['identity'].update(first_name='José', last_name='Candidate', phone='+971 50 123 4567')
        (TMP / 'answers.yaml').write_text(yaml.safe_dump(a, allow_unicode=True))
        r = X.diff({'First Name': 'Jose', 'Last Name': 'Candidate', 'Phone Device Type': 'Mobile', 'Country Phone Code': '+971',
                    'Phone': '050 123 4567', 'Years of experience with Python': '8'})
        self.assertEqual(r['mismatches'], [])
        self.assertEqual({u['field'] for u in r['unchecked']}, {'Phone Device Type', 'Country Phone Code', 'Years of experience with Python'})
        self.assertTrue(X.diff({'Phone': '7'})['mismatches'])
        self.assertTrue(X.diff({'Last Name': 'Кандидат'})['mismatches'])
        self.assertTrue(X._cmp_scalar('total_years', '5-7 years', '8'))
        jobs = X.expected()['_jobs'][0]
        lost = X.diff({'Work Experience': jobs[:1]})['missing']
        self.assertTrue(any(jobs[1]['company'] in m['field'] for m in lost), lost)
        f = TMP / 'parsed.json'
        f.write_text('{"Last Name": "O\'Brien"}')
        self.assertTrue(run('ats-diff', self.job(), '--json', f'@{f}')['mismatches'])

    def test_manager_titles(self):
        for title, want in (('Accountant', 'Finance Manager'), ('Production Supervisor', 'Operations Manager'), ('Luxury Brand Manager', 'Head of Marketing'),
                            ('Registered Nurse', 'Director of Nursing'), ('Product Manager', 'Head of Product'), ('Data Analyst', 'Head of Data'),
                            ('Solutions Architect', 'Engineering Manager'), ('Student Advisor', 'Hiring manager')):
            self.assertTrue(W.manager_titles(title)[0].startswith(want), (title, W.manager_titles(title)))


if __name__ == '__main__':
    unittest.main()
