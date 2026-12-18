"""Job quality tests (scam/ghost check, eligibility knockouts, freshness order, cross-board de-duplication).
Fictional data only. Run: python3 -m unittest discover -s tests -v"""
import datetime as dt
import json, os, shutil, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
TMP = Path(tempfile.mkdtemp(prefix='jh-quality-test-'))
_OLD_HOME = None

import yaml  # noqa: E402
import db, rules  # noqa: E402
from features import job_quality as q  # noqa: E402


def setUpModule():
    # Set the data folder only while this module runs, so other test modules keep their own JOB_HUNT_HOME.
    global _OLD_HOME
    _OLD_HOME = os.environ.get('JOB_HUNT_HOME')
    os.environ['JOB_HUNT_HOME'] = str(TMP)
    for f in ('facts.yaml', 'profile.yaml', 'answers.yaml'):
        shutil.copy(ROOT / 'templates' / f, TMP / f)


def tearDownModule():
    if _OLD_HOME is None:
        os.environ.pop('JOB_HUNT_HOME', None)
    else:
        os.environ['JOB_HUNT_HOME'] = _OLD_HOME
    shutil.rmtree(TMP, ignore_errors=True)


def set_answers(**kv):
    """Set dotted answers.yaml keys (e.g. identity__nationality='Indian') on a fresh copy of the template."""
    a = yaml.safe_load((ROOT / 'templates' / 'answers.yaml').read_text())
    for k, v in kv.items():
        cur = a
        parts = k.split('__')
        for p in parts[:-1]:
            cur = cur.setdefault(p, {})
        cur[parts[-1]] = v
    (TMP / 'answers.yaml').write_text(yaml.safe_dump(a, sort_keys=False))


def ago(hours):
    return (dt.datetime.now().astimezone() - dt.timedelta(hours=hours)).isoformat(timespec='seconds')


LONG = ('We build payment products for banks and merchants across the region. You will own discovery, the roadmap and '
        'delivery for our wallet, working with engineering, design, risk and compliance. ') * 2

_n = [0]


def job(**k):
    _n[0] += 1
    base = {'platform': 'linkedin', 'native_id': f'q{_n[0]}', 'url': f'https://www.linkedin.com/jobs/view/q{_n[0]}/',
            'title': f'Product Manager {_n[0]}', 'company': f'Northwind {_n[0]}', 'location': 'Dubai, United Arab Emirates',
            'work_mode': 'hybrid', 'posted_at': ago(2), 'description': LONG, 'apply_type': 'easy_apply'}
    base.update(k)
    return base


def kos(desc, title='Product Manager', **extra):
    return {k['kind'] + ':' + k['requirement']: k for k in q.knockouts({'title': title, 'description': desc, **extra},
                                                                      rules.profile())}


def codes(desc, title='Product Manager', **extra):
    fl = q.scam_flags({'title': title, 'company': extra.pop('company', 'Example Co'), 'description': desc, **extra},
                      rules.profile())
    return {f['code']: f['severity'] for f in fl}


class ScamFlags(unittest.TestCase):
    def setUp(self):
        set_answers()

    def test_off_platform_chat(self):
        self.assertEqual(codes(LONG + ' Send your CV on WhatsApp +971 50 000 0000.'), {'off_platform_chat': 'medium'})
        self.assertEqual(codes(LONG + ' The interview will be conducted via Telegram.'), {'off_platform_interview': 'high'})
        self.assertEqual(codes(LONG + ' You will build WhatsApp Business API features for merchants.'), {})

    def test_fees(self):
        self.assertEqual(codes(LONG + ' A registration fee of 50 AED is required before training.')['fee_requested'], 'high')
        self.assertIn('fee_requested', codes(LONG + ' You will need to pay a refundable deposit of $200 for equipment.'))
        self.assertEqual(codes(LONG + ' Visa fees are covered by the company. We never charge any application fee.'), {})
        self.assertEqual(codes(LONG + ' Salary plus service charge. Pay the amount due to suppliers on time.'), {})
        self.assertEqual(codes(LONG + ' We pay for your training and certification.'), {})

    def test_documents_and_bank_details(self):
        self.assertEqual(codes(LONG + ' Please send us your bank account details with your CV.')['bank_details'], 'high')
        self.assertEqual(codes(LONG + ' Send your CV along with your passport copy.')['id_documents'], 'medium')
        self.assertEqual(codes(LONG + ' HR officer: maintain employee passport copies and visa records.'), {})

    def test_free_mail(self):
        self.assertEqual(codes(LONG + ' Contact hiring.team@gmail.com', company='Example Bank')['free_mail_recruiter'], 'medium')
        self.assertEqual(codes(LONG + ' Contact owner@gmail.com', company='Tiny Studio')['free_mail_recruiter'], 'low')
        self.assertEqual(codes(LONG + ' Contact jobs@examplebank.example', company='Example Bank'), {})

    def test_salary_outlier(self):
        self.assertIn('salary_outlier', codes(LONG, title='Customer Service Agent', salary_text='USD 9,000 per week'))
        self.assertEqual(codes(LONG, title='Senior Product Manager', salary_text='$180,000'), {})
        self.assertEqual(codes(LONG, title='Product Manager', salary_text='AED 25,000 per month'), {})

    def test_vague_urgent(self):
        self.assertEqual(codes('Urgent hiring! Immediate joining. Send CV.'), {'vague_urgent': 'medium'})
        self.assertEqual(codes(LONG + ' Immediate joining preferred.'), {})   # a full description is not vague

    def test_stale(self):
        self.assertEqual(codes(LONG, posted_at=ago(24 * 10))['stale'], 'medium')
        self.assertNotIn('stale', codes(LONG, posted_at=ago(5)))

    def test_risk_levels(self):
        f = lambda d: q.risk_level(q.scam_flags({'title': 'PM', 'company': 'X', 'description': d}, rules.profile()))  # noqa: E731
        self.assertEqual(f(LONG), 'low')
        self.assertEqual(f(LONG + ' Send your CV on WhatsApp +971 50 000 0000.'), 'medium')
        self.assertEqual(f(LONG + ' Send your CV and your passport copy on WhatsApp +971 50 000 0000.'), 'high')
        self.assertEqual(f(LONG + ' A processing fee is required.'), 'high')


class Knockouts(unittest.TestCase):
    def setUp(self):
        set_answers()

    def test_candidate_facts(self):
        self.assertGreaterEqual(q.candidate_years(), 9)          # Jun 2017 -> present in the sample facts
        self.assertEqual(q.candidate_degree(), 2)                 # BSc

    def test_nationals_only_any_country(self):
        k = kos('Kuwaiti nationals only.')['nationals_only:nationals only: kuwait']
        self.assertEqual(k['status'], 'unknown')                  # nationality still ASK
        set_answers(identity__nationality='Indian')
        self.assertEqual(kos('Kuwaiti nationals only.')['nationals_only:nationals only: kuwait']['status'], 'unmet')
        self.assertEqual(kos('Nationality: Omani')['nationals_only:nationals only: oman']['status'], 'unmet')
        self.assertIn('nationals_only:nationals only: saudi arabia', kos('This is a Saudization role.'))
        self.assertEqual(kos('Nationality: Any'), {})
        self.assertEqual(kos('Kuwaiti nationals preferred.'), {})   # preferred is not a knockout
        set_answers(identity__nationality='Kuwaiti')
        self.assertEqual(kos('Kuwaiti nationals only.')['nationals_only:nationals only: kuwait']['status'], 'met')

    def test_work_authorization(self):
        d = 'Must be authorized to work in the United States. We do not offer visa sponsorship.'
        k = kos(d)
        self.assertEqual(k['work_authorization:authorized to work in united states without sponsorship']['status'], 'unknown')
        set_answers(work_authorization__us_authorized='No')
        k = kos(d)['work_authorization:authorized to work in united states without sponsorship']
        self.assertEqual((k['status'], k['blocking']), ('unmet', True))
        set_answers(work_authorization__home_country_authorized='Yes', work_authorization__home_country_needs_sponsorship='No')
        self.assertEqual(kos('Valid UAE residence visa required.')
                         ['work_authorization:authorized to work in united arab emirates']['status'], 'met')
        self.assertEqual(kos('You will have the right to work in a fast-paced team.'), {})

    def test_clearance_and_license(self):
        self.assertEqual(kos('Active Secret clearance required.')['clearance:Active Secret clearance']['status'], 'unknown')
        k = kos('Valid UAE driving license required.')['license:driving license (united arab emirates)']
        self.assertEqual(k['status'], 'unknown')
        set_answers(identity__driving_license='Yes, UAE')
        self.assertEqual(kos('Valid UAE driving license required.')['license:driving license (united arab emirates)']['status'], 'met')
        set_answers(identity__driving_license='No')
        self.assertTrue(kos('Valid UAE driving license required.')['license:driving license (united arab emirates)']['blocking'])
        self.assertEqual(kos('Licensed pharmacist with a DHA license required.')['license:Licensed pharmacist']['status'], 'unmet')

    def test_degree_required_vs_preferred(self):
        self.assertEqual(kos("Bachelor's degree required.")["degree:bachelor's degree"]['status'], 'met')
        k = kos("Master's degree required.")["degree:master's degree"]
        self.assertEqual((k['status'], k['blocking']), ('unmet', True))
        self.assertEqual(kos("Master's degree preferred."), {})
        self.assertEqual(list(kos("Bachelor's degree required, master's preferred.")), ["degree:bachelor's degree"])
        k = kos("Master's degree or equivalent experience required.")["degree:master's degree or equivalent"]
        self.assertEqual((k['status'], k['blocking']), ('unmet', False))
        self.assertEqual(kos('We value a high degree of ownership.'), {})

    def test_missing_degree_can_be_listed_instead(self):
        p = {'thresholds': {'missing_degree': 'list'}}
        job = {'title': 'Project Manager', 'description': "Master's degree required. PMP certification required."}
        k = {x['requirement']: x for x in q.knockouts(job, p)}
        self.assertEqual([k["master's degree"][f] for f in ('status', 'strict', 'blocking')], ['unmet', False, False])
        self.assertTrue(k['PMP']['blocking'])                     # only the degree rule changes
        job['description'] = "Master's degree required."
        self.assertEqual(q.eligibility_of(q.knockouts(job, p)), 'unknown')    # kept, with the gap visible
        self.assertEqual(q.eligibility_of(q.knockouts(job, {})), 'fail')

    def test_sections(self):
        d = ("Requirements:\n- Master's degree in Computer Science\n- 5+ years of experience in product management\n"
             "Nice to have:\n- PMP certification\n- Fluent French\n\n"
             "We are a regional fintech with a hybrid working model and offices in two countries. Apply today.")
        k = kos(d)
        self.assertTrue(k["degree:master's degree"]['strict'])
        self.assertEqual(k['years:5+ years experience']['status'], 'met')
        self.assertNotIn('certification:PMP', k)
        self.assertFalse(any(x.startswith('language:') for x in k))

    def test_certification_language_years(self):
        k = kos('PMP certification required.')['certification:PMP']
        self.assertEqual((k['status'], k['blocking']), ('unmet', True))
        self.assertEqual(kos('PSPO certification required.')['certification:PSPO']['status'], 'met')
        self.assertEqual(kos('PMP is a plus.'), {})
        self.assertEqual(kos('Fluent Arabic required.')['language:Arabic (fluent)']['status'], 'met')
        self.assertEqual(kos('Native French speaker required.')['language:French (fluent)']['status'], 'unmet')
        self.assertEqual(kos('Minimum 5 years of experience.')['years:5+ years experience']['status'], 'met')
        self.assertTrue(kos('15+ years of experience required.')['years:15+ years experience']['blocking'])
        self.assertFalse(kos('10+ years of experience required.')['years:10+ years experience']['blocking'])  # 1 year short
        self.assertEqual(kos('With over 20 years in business, we serve clients across the region.'), {})

    def test_location(self):
        k = kos('Candidates must be currently residing in Kuwait.')['location:based in Kuwait']
        self.assertEqual((k['status'], k['blocking']), ('unmet', True))
        self.assertEqual(kos('Must be based in the UAE.')['location:based in UAE']['status'], 'met')

    def test_eligibility(self):
        self.assertEqual(q.eligibility_of([]), 'ok')
        self.assertEqual(q.eligibility_of(list(kos("Bachelor's degree required.").values())), 'ok')
        self.assertEqual(q.eligibility_of(list(kos('Kuwaiti nationals only.').values())), 'unknown')
        self.assertEqual(q.eligibility_of(list(kos('PMP certification required.').values())), 'fail')


class AddHook(unittest.TestCase):
    def setUp(self):
        set_answers()

    def add(self, *jobs):
        import jh
        return jh.cmd_add(list(jobs))

    def test_scam_filtered_and_medium_kept(self):
        a = job(description=LONG + ' A registration fee of 50 AED is required.')
        b = job(description=LONG + ' Send your CV on WhatsApp +971 50 000 0000.')
        r = self.add(a, b)
        self.assertEqual((r['filtered_out'], r['to_score']), (1, 1))
        with db.connect() as c:
            ja, jb = db.get(c, f"linkedin:{a['native_id']}"), db.get(c, f"linkedin:{b['native_id']}")
        self.assertEqual(ja['status'], 'filtered_out')
        self.assertTrue(ja['status_reason'].startswith('possible scam: '))
        self.assertEqual((jb['status'], jb['risk']), ('new', 'medium'))
        self.assertEqual(json.loads(jb['risk_flags'])[0]['code'], 'off_platform_chat')

    def test_eligibility_fail_unknown_and_recheck(self):
        a = job(description=LONG + ' Requirements: PMP certification required.')
        b = job(description=LONG + ' Kuwaiti nationals only.')
        self.add(a, b)
        with db.connect() as c:
            ja, jb = db.get(c, f"linkedin:{a['native_id']}"), db.get(c, f"linkedin:{b['native_id']}")
            self.assertEqual((ja['status'], ja['eligibility']), ('filtered_out', 'fail'))
            self.assertEqual(ja['status_reason'], 'not eligible: needs PMP certification (not in your resume facts)')
            self.assertEqual((jb['status'], jb['eligibility']), ('new', 'unknown'))
            self.assertEqual(c.execute('SELECT COUNT(*) FROM questions WHERE job_id=?', (jb['id'],)).fetchone()[0], 0)
        set_answers(identity__nationality='Indian')
        with db.connect() as c:
            r = q.recheck(c)
            self.assertIn(jb['id'], [x['id'] for x in r['filtered_out']])
        set_answers(identity__nationality='Kuwaiti')
        with db.connect() as c:
            r = q.recheck(c, all_=True)
            self.assertIn(jb['id'], r['restored'])
            self.assertEqual(db.get(c, jb['id'])['status'], 'new')
            self.assertEqual(db.get(c, ja['id'])['status'], 'filtered_out')   # PMP still missing

    def test_quality_command_and_route(self):
        import features
        a = job()
        self.add(a)
        jid = f"linkedin:{a['native_id']}"
        res = features.commands()['quality'][0]([jid])
        self.assertEqual((res['risk'], res['eligibility'], res['computed']), ('low', 'ok', 'stored'))
        self.assertLess(res['posted_hours'], 3)
        rt = [(rx, fn) for meth, rx, fn in features.routes() if meth == 'GET' and rx.match(f'/api/job/{jid}/quality')]
        self.assertTrue(rt)
        m = rt[0][0].match(f'/api/job/{jid}/quality')
        self.assertEqual(rt[0][1]({}, None, **m.groupdict())['id'], jid)


class QueueOrder(unittest.TestCase):
    def test_approved_first_then_fit_and_freshness(self):
        rows = [
            {'id': 'a', 'fit_score': 90, 'family': 'product', 'status': 'tailored', 'approved_at': None, 'posted_at': ago(60),
             'found_at': ago(60), 'risk': 'low', 'eligibility': 'ok'},
            {'id': 'b', 'fit_score': 80, 'family': 'product', 'status': 'tailored', 'approved_at': None, 'posted_at': ago(1),
             'found_at': ago(1), 'risk': 'low', 'eligibility': 'ok'},
            {'id': 'c', 'fit_score': 70, 'family': 'product', 'status': 'queued', 'approved_at': ago(1), 'posted_at': ago(20),
             'found_at': ago(20), 'risk': 'low', 'eligibility': 'ok'},
            {'id': 'd', 'fit_score': 84, 'family': 'product', 'status': 'tailored', 'approved_at': None, 'posted_at': ago(1),
             'found_at': ago(1), 'risk': 'medium', 'eligibility': 'ok'},
        ]
        out = rules.queue_order(rows, rules.profile())
        self.assertEqual([r['id'] for r in out], ['c', 'b', 'd', 'a'])   # b: 80-0.25; d: 84-0.25-5 (medium risk); a: 90-15
        self.assertAlmostEqual(out[1]['posted_hours'], 1, delta=0.1)
        self.assertEqual(out[0]['age_basis'], 'posted_at')
        pa = dt.datetime.fromisoformat(rows[0]['posted_at'])
        self.assertEqual(dt.datetime.fromisoformat(out[3]['apply_by']), (pa + dt.timedelta(hours=48)).replace(second=0))

    def test_missing_columns_read_from_db_and_found_at_fallback(self):
        with db.connect() as c:
            jid, _ = db.upsert_job(c, job(posted_at=None))
            db.set_fields(c, jid, status='tailored', fit_score=75, family='product')
        out = rules.queue_order([{'id': jid, 'title': 'x'}])
        self.assertEqual((out[0]['fit_score'], out[0]['age_basis']), (75, 'found_at'))
        self.assertIsNotNone(out[0]['apply_by'])


class CrossBoard(unittest.TestCase):
    def setUp(self):
        set_answers()

    def test_title_similarity(self):
        self.assertEqual(q.title_similarity('Product Manager (Payments)', 'Payments Product Manager'), 1.0)
        self.assertEqual(q.title_similarity('Sr. Product Mgr - Payments', 'Product Manager, Payments'), 1.0)
        self.assertLess(q.title_similarity('Product Manager, Payments', 'Product Manager, Lending'), q.FUZZY_MIN)
        self.assertLess(q.title_similarity('Product Manager', 'Product Marketing Manager'), q.FUZZY_MIN)

    def test_route_rank(self):
        self.assertEqual(q.route_of('https://boards.greenhouse.io/acme/jobs/1'), 'employer')
        self.assertEqual(q.route_of('https://acme.wd3.myworkdayjobs.com/x'), 'employer')
        self.assertEqual(q.route_of('https://careers.acme.example/jobs/1'), 'employer')
        self.assertEqual(q.route_of('https://www.bayt.com/en/uae/jobs/x-1/'), 'regional')
        self.assertEqual(q.route_of('https://ae.indeed.com/viewjob?jk=1'), 'indeed')
        self.assertEqual(q.route_of('https://www.linkedin.com/jobs/view/1/'), 'linkedin')
        self.assertEqual(q.route_of('https://remotive.com/remote-jobs/x'), 'board')

    def test_cross_board_dupes_and_apply_route(self):
        li = job(title='Product Manager (Payments)', company='Fabrikam Payments')
        bayt = job(platform='bayt', native_id='b1', url='https://www.bayt.com/en/uae/jobs/payments-pm-b1/', apply_type='quick_apply',
                   title='Payments Product Manager', company='Fabrikam Payments W.L.L.', location='Dubai, UAE')
        gh = job(platform='greenhouse', native_id='g1', url='https://boards.greenhouse.io/fabrikam/jobs/g1', apply_type='external',
                 title='Senior Product Manager - Payments', company='Fabrikam Payments', location='Dubai')
        ind = job(platform='indeed', native_id='i1', url='https://ae.indeed.com/viewjob?jk=i1', title='Product Manager, Payments',
                  company='Fabrikam Payments LLC', location='Dubai')
        other_city = job(platform='bayt', native_id='b2', url='https://www.bayt.com/en/ksa/jobs/pm-b2/',
                         title='Payments Product Manager', company='Fabrikam Payments', location='Riyadh, Saudi Arabia')
        r = self.add(li, bayt)
        self.assertEqual(r['duplicate'], 1)
        canon = f"linkedin:{li['native_id']}"
        with db.connect() as c:
            b = db.get(c, 'bayt:b1')
            self.assertEqual((b['status'], b['dupe_of']), ('duplicate', canon))
            self.assertTrue(b['status_reason'].startswith(f'same as {canon}'))
            self.assertEqual(db.get(c, canon)['apply_url'], bayt['url'])            # regional board beats LinkedIn
        self.add(gh, ind, other_city)
        with db.connect() as c:
            cj = db.get(c, canon)
            self.assertEqual(cj['apply_url'], gh['url'])                           # employer ATS beats every board
            self.assertEqual(cj['apply_type'], 'external')
            self.assertEqual({s['job_id'] for s in json.loads(cj['sources'])}, {canon, 'bayt:b1', 'greenhouse:g1', 'indeed:i1'})
            self.assertEqual(db.get(c, 'indeed:i1')['dupe_of'], canon)
            self.assertIsNone(db.get(c, 'bayt:b2')['dupe_of'])                    # other city: a different job
            self.assertEqual(cj['status'], 'new')

    def test_exact_duplicate_kept_and_linked(self):
        a = job(title='Data Product Owner', company='Contoso Analytics')
        b = job(platform='indeed', native_id='x9', url='https://ae.indeed.com/viewjob?jk=x9', title='Data Product Owner',
                company='Contoso Analytics LLC', location='Dubai')
        self.add(a, b)
        with db.connect() as c:
            d = db.get(c, 'indeed:x9')
            self.assertEqual(d['status'], 'duplicate')
            self.assertEqual(d['status_reason'], f"same as linkedin:{a['native_id']}")
            self.assertEqual(d['dupe_of'], f"linkedin:{a['native_id']}")
            self.assertEqual(db.get(c, f"linkedin:{a['native_id']}")['apply_url'], b['url'])   # Indeed beats LinkedIn

    def test_fuzzy_window_and_ghost_repost(self):
        a = job(title='Growth Product Manager', company='Litware Retail')
        self.add(a)
        old = f"linkedin:{a['native_id']}"
        with db.connect() as c:
            c.execute('UPDATE jobs SET found_at=?, posted_at=? WHERE id=?', (ago(24 * 40), ago(24 * 40), old))
        # fuzzy match only within 21 days: a reworded title 40 days later is not merged
        self.add(job(platform='bayt', native_id='gr1', url='https://www.bayt.com/en/uae/jobs/gr1/',
                     title='Product Manager, Growth', company='Litware Retail'))
        with db.connect() as c:
            self.assertIsNone(db.get(c, 'bayt:gr1')['dupe_of'])
        # the exact same title reposted 40 days later is a duplicate and marks the original as a possible ghost job
        self.add(job(platform='indeed', native_id='gr2', url='https://ae.indeed.com/viewjob?jk=gr2',
                     title='Growth Product Manager', company='Litware Retail'))
        with db.connect() as c:
            o = db.get(c, old)
            self.assertEqual(db.get(c, 'indeed:gr2')['status'], 'duplicate')
            self.assertIn('ghost_repost', [f['code'] for f in json.loads(o['risk_flags'])])
            self.assertEqual(o['risk'], 'medium')

    def test_careers_page(self):
        import features
        a = job(title='Platform Product Lead', company='Adatum Cloud')
        self.add(a)
        jid = f"linkedin:{a['native_id']}"
        r = features.commands()['careers'][0]([jid, 'https://careers.adatum.example/jobs/42'])
        self.assertEqual(r['apply_url'], 'https://careers.adatum.example/jobs/42')
        b = job(title='Platform Product Owner', company='Adatum Cloud')
        self.add(b)
        jb = f"linkedin:{b['native_id']}"
        r = features.commands()['careers'][0]([jb, 'https://careers.adatum.example/', '--not-listed'])
        self.assertEqual(r['risk'], 'medium')
        with db.connect() as c:
            self.assertIsNone(db.get(c, jb)['apply_url'])

    add = AddHook.add


if __name__ == '__main__':
    unittest.main()
