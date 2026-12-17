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
        self.assertIsNotNone(rules.hard_filter(self.job(location='Remote', work_mode='remote', description='Join us.'), self.p, self.c))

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
