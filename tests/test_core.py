"""Core tests on the fictional sample data. Run: python3 -m unittest discover -s tests -v"""
import json, os, shutil, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
TMP = Path(tempfile.mkdtemp(prefix='jh-test-'))
os.environ['JOB_HUNT_HOME'] = str(TMP)
for f in ('facts.yaml', 'profile.yaml', 'answers.yaml'):
    shutil.copy(ROOT / 'templates' / f, TMP / f)

import yaml  # noqa: E402
import facts, db, rules, ats, render  # noqa: E402


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


class Facts(unittest.TestCase):
    def setUp(self):
        self.b = facts.Bank()

    def test_sample_valid(self):
        self.assertEqual(facts.validate_facts(facts.load()), [])

    def test_base_variant_resolves(self):
        m = self.b.resolve({'base': 'PM'})
        self.assertEqual(m['name'], 'Sample Candidate')
        self.assertEqual([j['company'] for j in m['experience']], ['Northwind Digital', 'Contoso Retail'])

    def test_rewording_with_known_facts_passes(self):
        r = self.b.check({'base': 'PM', 'summary': 'Product manager who launched a mobile wallet reaching 120,000 active users.'})
        self.assertTrue(r['ok'], r)

    def test_invented_claims_fail(self):
        r = self.b.check({'base': 'PM', 'summary': 'PMP-certified product manager with an MBA and 12 years; grew revenue 300%.'})
        self.assertFalse(r['ok'])
        txt = ' '.join(r['errors'])
        for bad in ('PMP', 'MBA', '12', '300%'):
            self.assertIn(bad, txt)

    def test_bullet_under_wrong_job_fails(self):
        r = self.b.check({'base': 'PM', 'jobs': [{'job': 'contoso', 'bullets': ['northwind.wallet.launch']}]})
        self.assertFalse(r['ok'])

    def test_unknown_bullet_id_fails(self):
        r = self.b.check({'base': 'PM', 'jobs': [{'job': 'contoso', 'bullets': ['contoso.made_up']}]})
        self.assertFalse(r['ok'])

    def test_unknown_skill_item_fails(self):
        r = self.b.check({'base': 'PM', 'skills': [['Tech', ['Kubernetes']]]})
        self.assertFalse(r['ok'])

    def test_avoid_claims_and_claim_rules(self):
        F = facts.load()
        F['avoid_claims'] = ['Scrum']
        F['claim_rules'] = [{'when': 'Wallet', 'forbid': '%', 'unless': 'target', 'message': 'projection'}]
        b = facts.Bank(F)
        self.assertFalse(b.check({'base': 'PM', 'core': 'Scrum, Roadmap'})['ok'])
        self.assertFalse(b.check({'base': 'PM', 'summary': 'Wallet onboarding drop-off cut 18%.'})['ok'])
        self.assertTrue(b.check({'base': 'PM', 'summary': 'Wallet onboarding drop-off target 18%.'})['ok'])


class Rules(unittest.TestCase):
    def setUp(self):
        self.p = rules.profile()
        self.c = db.connect().__enter__()

    def job(self, **k):
        base = {'title': 'Senior Product Manager', 'company': 'Acme', 'location': 'Dubai, United Arab Emirates',
                'work_mode': 'hybrid', 'description': 'Own the roadmap.', 'salary_text': None}
        base.update(k)
        return base

    def test_allowed_onsite_passes(self):
        self.assertIsNone(rules.hard_filter(self.job(), self.p, self.c))

    def test_other_city_onsite_rejected(self):
        self.assertIn('outside', rules.hard_filter(self.job(location='Riyadh, Saudi Arabia'), self.p, self.c))

    def test_salary_floor(self):
        self.assertIn('salary', rules.hard_filter(self.job(salary_text='AED 9,000 per month'), self.p, self.c))
        self.assertIsNone(rules.hard_filter(self.job(salary_text='AED 20,000 per month'), self.p, self.c))
        self.assertIsNone(rules.hard_filter(self.job(salary_text='USD 1,000 per month'), self.p, self.c))  # other currency: not compared

    def test_remote_rules(self):
        self.assertIsNone(rules.hard_filter(self.job(location='Remote: EMEA', work_mode='remote'), self.p, self.c))
        self.assertIsNotNone(rules.hard_filter(self.job(location='Remote: United States', work_mode='remote'), self.p, self.c))
        # nothing says where it hires: kept and marked unclear (scoring gives it few logistics points), not thrown away
        bare = self.job(location='Remote', work_mode='remote', description='Join us.')
        self.assertIsNone(rules.hard_filter(bare, self.p, self.c))
        self.assertIn('does not say', rules.unclear_place(bare, self.p))

    def test_nationality_and_title(self):
        self.assertIsNotNone(rules.hard_filter(self.job(description='Nationality: Emirati. Own the roadmap.'), self.p, self.c))
        self.assertIsNotNone(rules.hard_filter(self.job(title='Product Intern'), self.p, self.c))

    def test_salary_parse(self):
        self.assertEqual(rules._salary_monthly('KWD 1,200 / month'), (1200.0, 'KWD'))
        amt, cur = rules._salary_monthly('$60k per year')
        self.assertEqual((round(amt), cur), (5000, 'USD'))
        self.assertEqual(rules._salary_monthly('SAR 15,000')[1], 'SAR')
        self.assertEqual(rules._salary_monthly('competitive'), (None, None))


class Pipeline(unittest.TestCase):
    def test_add_score_gate_requires_tailoring(self):
        with db.connect() as c:
            jid, created = db.upsert_job(c, {'platform': 'linkedin', 'native_id': '1', 'url': 'https://example.com/1',
                                             'title': 'Product Manager', 'company': 'Acme LLC', 'location': 'Dubai, UAE',
                                             'work_mode': 'onsite', 'description': 'x'})
            self.assertTrue(created)
            dup, _ = db.upsert_job(c, {'platform': 'bayt', 'native_id': '9', 'url': 'https://example.com/9',
                                       'title': 'Product Manager', 'company': 'Acme', 'location': 'Dubai, UAE', 'description': 'x'})
            self.assertEqual(db.get(c, dup)['status'], 'duplicate')
            db.set_fields(c, jid, fit_score=80, status='shortlisted')
            ok, why = rules.gate(c, jid)
            self.assertFalse(ok)


class Answers(unittest.TestCase):
    def test_reworded_question_matches_and_unblocks(self):
        import answers
        self.assertGreaterEqual(answers.similarity('How many years of experience do you have with Python?',
                                                   'Years of Python experience'), answers.THRESHOLD)
        self.assertLess(answers.similarity('Years of experience with Python?', 'Years of experience with Java?'), answers.THRESHOLD)
        self.assertLess(answers.similarity('Are you authorized to work in Kuwait?', 'Are you authorized to work in the UAE?'),
                        answers.THRESHOLD)
        with db.connect() as c:
            for n in ('7', '8'):
                jid, _ = db.upsert_job(c, {'platform': 'indeed', 'native_id': n, 'url': f'https://example.com/q{n}',
                                           'title': f'PM {n}', 'company': f'Co{n}', 'location': 'Dubai', 'description': 'x'})
                db.set_fields(c, jid, status='needs_you', resume_path='out/x.pdf')
            q1 = answers.log(c, 'indeed:7', 'What is your notice period?', '', 'needs_you')
            answers.log(c, 'indeed:8', 'Notice period?', '', 'needs_you')
            self.assertEqual(len(answers.open_grouped(c)), 1)
            r = answers.answer(c, q1, '30 days')
            self.assertEqual(sorted(r['unblocked_jobs']), ['indeed:7', 'indeed:8'])
            self.assertEqual(db.get(c, 'indeed:7')['status'], 'tailored')
            hit = answers.lookup('Please state your notice period', None, c)
            self.assertEqual(hit['answer'], '30 days')
            self.assertIsNone(answers.lookup('Do you have a driving license?', None, c))
        self.assertIn('30 days', (TMP / 'answers.yaml').read_text())
        self.assertIn('identity:', (TMP / 'answers.yaml').read_text())   # rest of the file kept

    def test_options_must_fit(self):
        import answers
        with db.connect() as c:
            q = answers.log(c, None, 'Are you willing to relocate?', '', 'needs_you')
            answers.answer(c, q, 'Yes')
            self.assertTrue(answers.lookup('Willing to relocate?', ['Yes', 'No'], c)['fits_options'])
            self.assertFalse(answers.lookup('Willing to relocate?', ['Open to it', 'Not open'], c)['fits_options'])


class Ats(unittest.TestCase):
    def test_score_text(self):
        F = facts.load()
        raw = ('Sample Candidate sample.candidate@example.com +971 50 000 0000 Professional Summary Experience Skills Education '
               'Product strategy Roadmap Scrum A/B testing ' + 'filler ' * 500)
        kw = {'required': [{'term': 'roadmap'}, {'term': 'product management', 'synonyms': ['product strategy']}, {'term': 'Kubernetes'}],
              'preferred': [{'term': 'A/B testing'}]}
        r = ats.score_text(raw, kw, F)
        st = {t['term']: t['status'] for t in r['terms']}
        self.assertEqual(st, {'roadmap': 'present', 'product management': 'synonym', 'Kubernetes': 'gap', 'A/B testing': 'present'})
        self.assertTrue(all(r['parse_checks'].values()), r['parse_checks'])


class Render(unittest.TestCase):
    def test_html_escapes_and_keeps_text(self):
        m = facts.Bank().resolve({'base': 'PM'})
        h = render.page_html(m)
        self.assertIn('Sample Candidate', h)
        self.assertIn('Professional Experience', h)
        self.assertNotIn('<script', h)

    @unittest.skipUnless(shutil.which('pdfinfo') and os.environ.get('JH_TEST_PDF'), 'set JH_TEST_PDF=1 to render a PDF')
    def test_pdf(self):
        m = facts.Bank().resolve({'base': 'PM'})
        pdf = TMP / 'x.pdf'
        self.assertLessEqual(render.render(m, pdf, TMP), 2)
        self.assertIn('Northwind', render.pdf_text(pdf))


if __name__ == '__main__':
    unittest.main()
