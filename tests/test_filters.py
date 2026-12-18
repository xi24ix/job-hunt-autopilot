"""Filters, duplicates, salary reading, remote boards and rates, checked on fictional postings. A good job thrown away is the
worst mistake, so most cases here are jobs that must stay."""
import contextlib, datetime as dt, io, json, os, shutil, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
import yaml  # noqa: E402
import collect_remote as CR, db, jh, places, rules, stats  # noqa: E402
from features import job_quality as Q, learning as L, nationalization as N  # noqa: E402

BODY = ('\n\nYou will own discovery, the roadmap and delivery for our platform, working with engineering, design and operations. '
        'You will speak with customers every week, write clear briefs and measure results.')


class Home(unittest.TestCase):
    pack = 'uae'

    def setUp(self):
        self.old = os.environ.get('JOB_HUNT_HOME')
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.n = 0
        self.use(self.pack)

    def tearDown(self):
        os.environ.pop('JOB_HUNT_HOME', None)
        if self.old:
            os.environ['JOB_HUNT_HOME'] = self.old
        self.tmp.cleanup()

    def use(self, pack, nationality='Indian'):
        h = self.home / f'{pack}-{nationality}'
        if not h.exists():
            h.mkdir()
            shutil.copy(ROOT / 'templates' / 'facts.yaml', h)
            shutil.copy(ROOT / 'examples' / f'profile-{pack}.yaml', h / 'profile.yaml')
            a = yaml.safe_load((ROOT / 'templates' / 'answers.yaml').read_text())
            a['identity']['nationality'] = nationality
            (h / 'answers.yaml').write_text(yaml.safe_dump(a))
        os.environ['JOB_HUNT_HOME'] = str(h)

    def add(self, **j):
        self.n += 1
        j = {'platform': 'linkedin', 'native_id': f'f{self.n}', 'url': f'https://jobs.example/f{self.n}', 'title': 'Product Manager',
             'company': f'Fictional {self.n} Works', 'work_mode': 'hybrid', 'posted_at': db.now(), **j}
        j['description'] = (j.get('description') or '') + BODY
        with contextlib.redirect_stderr(io.StringIO()):
            r = jh.cmd_add([j])
        self.assertEqual((r['errors'], r.get('hook_errors')), ([], None))
        with db.connect() as c:
            return db.get(c, r['jobs'][0]['id'])

    def check(self, cases):
        """cases: (pack, kept?, fields)."""
        for pack, kept, j in cases:
            with self.subTest(pack=pack, **j):
                self.use(pack)
                row = self.add(**j)
                self.assertEqual(row['status'] != 'filtered_out', kept, row['status_reason'])


DXB, KWT, RUH, MAN, BER = 'Dubai, UAE', 'Kuwait City, Kuwait', 'Riyadh, Saudi Arabia', 'Manchester, UK', 'Berlin, Germany'
SYD, SG, AMS, BLR = 'Sydney, New South Wales, Australia', 'Singapore', 'Amsterdam, Netherlands', 'Bengaluru, Karnataka, India'


class Filters(Home):
    def test_scam(self):
        self.check([('uae', k, dict(location=DXB, description=d)) for k, d in (
            (False, 'A visa processing fee of 500 AED must be paid by the candidate.'),
            (False, 'We will send you a cheque to buy equipment for your home office.'),
            (False, 'The interview will be held on Telegram.'),
            (False, 'Kindly share your bank details and Emirates ID copy to confirm the seat.'),
            (True, 'We never ask candidates for money, bank details or a processing fee.'),
            (True, 'Reduce processing fees for merchants and grow payment revenue.'),
            (True, 'Run user interviews over WhatsApp and turn them into insights.'),
            (True, 'After your offer, payroll will ask for your bank details.'),
            (True, 'First round is a WhatsApp video call with HR, then two interviews at our office.'),
            (True, 'Our portal collects visa fees and application fees for 30 governments.'))])

    def test_titles(self):
        self.check([
            ('uk', True, dict(title='Product Manager, International Payments', location=MAN)),
            ('kuwait-gulf', True, dict(title='IT Project Manager - Call Center Systems', location=KWT)),
            ('uae', True, dict(title='Product Manager, Driver Experience', location=DXB)),
            ('kuwait-gulf', False, dict(title='Sales Executives', location=KWT)),
            ('germany', False, dict(title='Intern Product Management (m/w/d)', location=BER))])

    def test_places(self):
        self.check([('uk', True, dict(location='Guildford, Surrey')), ('uk', True, dict(location='Cardiff, Wales')),
                    ('germany', True, dict(location='Frankfurt am Main, Hessen')), ('netherlands', True, dict(location='Den Haag')),
                    ('india', True, dict(location='Bengaluru, KA, IN')), ('australia', True, dict(location='Greater Brisbane Area')),
                    ('kuwait-gulf', True, dict(location='Salmiya', work_mode='onsite')),
                    ('uk', False, dict(location='Birmingham, AL', work_mode='onsite')), ('uk', False, dict(location='Dublin, Ireland')),
                    ('singapore', False, dict(location='Kuala Lumpur', work_mode='onsite'))])

    def test_remote(self):
        r = lambda loc, d='', t='Product Manager': dict(location=loc, work_mode='remote', description=d, title=t)  # noqa: E731
        self.check([('germany', True, r('Remote within Europe (CET +/- 2h)')), ('singapore', True, r('Remote, APAC')),
                    ('us-remote', True, r('Anywhere in the US')), ('india', True, r('Work from home, India')),
                    ('uk', True, r('Remote', 'Our team is spread across London and Leeds.')),
                    ('uae', True, r('Remote: Global', 'We focus only on quality. Join us only if you like data.')),
                    ('uk', False, r('Remote (EU only)')), ('india', False, r('Remote: Canada')),
                    ('australia', False, r('Remote: LATAM')), ('uk', False, r('Remote: Worldwide', t='Product Manager (Ukraine only)')),
                    ('kuwait-gulf', False, r('Remote: Worldwide', 'UK only: you need to be a UK tax resident.'))])

    def test_eligibility(self):
        self.check([
            ('us-remote', True, dict(location='Remote, US', work_mode='remote', description="Required: Bachelor's, Master's or PhD in a technical field.")),
            ('uk', True, dict(location=MAN, description="Requirements:\n- Master's degree or equivalent experience")),
            ('uk', True, dict(location=MAN, description='Requirements:\n- Certified Scrum Master or similar\n- Ability to master new tools')),
            ('india', True, dict(location=BLR, description='Requirements:\n- 4-14 years experience\n- 8+ years, or 5+ with an MBA')),
            ('germany', True, dict(location=BER, description='Requirements: you work with our French and Spanish teams. German is nice to have.')),
            ('netherlands', True, dict(location=AMS, description='Requirements:\n- Fluent English or Dutch')),
            ('uk', True, dict(location=MAN, description='Requirements: experience lowering CPA and growing paid channels.')),
            ('us-remote', True, dict(location='Remote, US', work_mode='remote',
                                     description='Must be a U.S. citizen, green card holder or otherwise authorized to work in the U.S.')),
            ('uk', False, dict(location=MAN, description='Essential: CISSP certification and 5 years in security.')),
            ('india', False, dict(location=BLR, description='Mandatory: 18+ years of experience leading product teams.')),
            ('netherlands', False, dict(location=AMS, description='You must speak French fluently.'))])

    def test_salary_floor(self):
        self.check([
            ('uk', True, dict(location=MAN, salary_text='£38,000 basic, OTE £55,000')), ('uk', True, dict(location=MAN, salary_text='From £30,000')),
            ('uk', True, dict(location=MAN, salary_text='£45k-£55k')), ('uk', True, dict(location=MAN, salary_text='£500 per day')),
            ('india', True, dict(location=BLR, salary_text='Rs. 1.8 lakh per month')), ('india', True, dict(location=BLR, salary_text='20 - 30 Lakhs per annum')),
            ('saudi-arabia', True, dict(location=RUH, salary_text='20,000 SAR monthly, yearly tickets for family')),
            ('netherlands', True, dict(location=AMS, salary_text='€ 5.000,- bruto per maand')),
            ('uk', False, dict(location=MAN, salary_text='£24k pa')), ('germany', False, dict(location=BER, salary_text='3.200 € monatlich')),
            ('india', False, dict(location=BLR, salary_text='₹50,000 a month'))])

    def test_dollars(self):
        cur = lambda t, country=None: (lambda s: (s['currency'], s['currency_assumed'], s['sure']))(rules.parse_salary(t, country))  # noqa: E731
        for t, c in (('C$90,000 per year', 'CAD'), ('CA$90,000 per year', 'CAD'), ('$90,000 CAD per year', 'CAD'), ('A$120,000 per year', 'AUD'),
                     ('AU$650 per day', 'AUD'), ('S$8,000 per month', 'SGD'), ('HK$50,000 per month', 'HKD'), ('NZ$110,000 per year', 'NZD'),
                     ('US$90,000 per year', 'USD'), ('$90,000 USD per year', 'USD')):
            self.assertEqual(cur(t), (c, False, True), t)                     # a marker decides, wherever the job is
            self.assertEqual(cur(t, 'singapore')[0], c, t)
        for country, c in (('canada', 'CAD'), ('australia', 'AUD'), ('singapore', 'SGD'), ('new zealand', 'NZD'), ('hong kong', 'HKD'),
                           ('united states', 'USD')):
            self.assertEqual(cur('$90,000 per year', country), (c, False, True), country)   # else the job's country
        for country in (None, 'kuwait'):
            self.assertEqual(cur('$90,000 per year', country), ('USD', True, False), country)   # else a guess
        self.check([
            ('singapore', False, dict(location=SG, salary_text='$3,500 - $5,000 per month')),
            ('singapore', True, dict(location=SG, salary_text='$9,000 - $11,000 per month')),
            ('australia', False, dict(location=SYD, salary_text='$35 per hour')),
            ('us-remote', True, dict(location='Remote: North America', work_mode='remote', salary_text='$100,000 per year')),   # US or Canadian?
            ('us-remote', False, dict(location='Remote: United States', work_mode='remote', salary_text='$100,000 per year'))])
        from features import salary
        self.use('us-remote')
        r = salary.check({'location': 'Remote: North America', 'work_mode': 'remote', 'salary_text': '$70,000 per year'}, rules.profile())
        self.assertNotEqual(r['salary_check'], 'below_floor')
        self.assertIn('US dollars', r['salary_note'])

    def test_nationals_only_one_answer(self):
        """Both modules give the same verdict and the same reason."""
        for pack, loc, text, only in (
                ('kuwait-gulf', KWT, 'Nationality: Kuwaiti nationals', ['kuwait']), ('saudi-arabia', RUH, 'Saudis only.', ['saudi_arabia']),
                ('saudi-arabia', RUH, 'This is a Saudization role.', ['saudi_arabia']),
                ('singapore', SG, 'Only Singapore citizens may apply.', ['singapore']), ('uae', DXB, 'Emirati nationality is required.', ['uae']),
                ('australia', SYD, 'Must be an Australian citizen.', ['australia']),
                ('kuwait-gulf', KWT, 'Nationality: Any nationality', []), ('uae', DXB, 'Priority will be given to UAE nationals.', []),
                ('kuwait-gulf', KWT, 'Open to Kuwaiti nationals or residents with transferable visa.', []),
                ('us-remote', 'Remote, US', 'Open to US citizens and international candidates alike.', []),
                ('us-remote', 'Remote, US', 'U.S. citizenship is not required.', []),
                ('germany', BER, 'Documents are in German only.', []), ('uae', DXB, 'We serve GCC nationals and banks only.', [])):
            with self.subTest(text=text):
                self.use(pack)
                job = {'title': 'Product Manager', 'location': loc, 'work_mode': 'hybrid', 'description': text}
                self.assertEqual(N.detect(job)['only'], only)
                row = self.add(location=loc, description=text)
                self.assertEqual(row['status'] == 'filtered_out', bool(only), row['status_reason'])
                if only:
                    self.assertEqual(row['status_reason'], N.evaluate(job, rules.profile())['filter'])
                    ko = [k for k in Q.knockouts({**job, 'id': 'x'}) if k['kind'] == 'nationals_only']
                    self.assertEqual([k['reason'] for k in ko], [row['status_reason']])
                    self.assertIn('your saved nationality is Indian', row['status_reason'])

    def test_national_keeps_the_job(self):
        self.use('kuwait-gulf', 'Kuwaiti')                    # the pack rejects "kuwaiti nationals only" by phrase
        self.assertEqual(self.add(location=KWT, description='Kuwaiti nationals only.')['status'], 'new')


class Places(unittest.TestCase):
    def test_longer_names_win(self):
        for loc, want in ((SYD, {'australia'}), ('Santa Fe, New Mexico', {'united states'}), ('Cape Town, South Africa', {'south africa'}),
                          ('Cambridge, MA', {'united states'}), ('Cambridge, UK', {'united kingdom'}), ('Toronto, ON', {'canada'}),
                          ('Dubai, United Arab Emirates', {'united arab emirates'}), ('Remote: North America', set())):
            self.assertEqual(set(places.resolve(loc).countries), want, loc)


class Duplicates(Home):
    TEXT = ('Own the roadmap of our lending product from discovery to launch. Work with credit risk, design and six engineers in two '
            'squads. Set quarterly goals, run weekly reviews with regional heads and report on activation, approval time and losses. '
            'You have shipped financial products before and write short, clear documents that people act on.')
    OTHER = ('Run the warehouse software used by four hundred pickers. Plan releases with the operations managers of nine sites, '
             'train team leads, keep scanners and label printers working, and negotiate with hardware vendors every spring. '
             'Night shifts happen twice a year during stock counting, and travel between sites is part of every week.')

    def pair(self, a, b):
        base = {'company': 'Tailspin Logistics', 'location': DXB}
        n = self.n
        for j in (a, b):
            self.n += 1
            row = {'platform': 'linkedin', 'native_id': f'd{self.n}', 'url': f'https://jobs.example/d{self.n}', 'work_mode': 'hybrid',
                   'posted_at': db.now(), 'description': self.TEXT, **base, **j, 'company': f'Tailspin {n} Logistics'}
            jh.cmd_add([row])
        with db.connect() as c:
            return db.get(c, f"{b.get('platform', 'linkedin')}:d{self.n}")['status'] == 'duplicate'

    def test_different_jobs_stay(self):
        for a, b in ((dict(title='Senior Product Manager'), dict(title='Junior Product Manager', platform='bayt')),
                     (dict(title='Software Engineer II'), dict(title='Software Engineer III')),
                     (dict(title='Product Manager, Payments'), dict(title='Product Manager, Lending', description=self.OTHER)),
                     (dict(title='C++ Developer'), dict(title='C# Developer')), (dict(title='Backend Engineer'), dict(title='Frontend Engineer')),
                     (dict(title='Product Manager'), dict(title='Product Manager', description=self.OTHER)),
                     (dict(title='Solutions Engineer', location='Dubai'), dict(title='Solutions Engineer', location='Abu Dhabi, UAE'))):
            with self.subTest(a=a['title'], b=b['title']):
                self.assertFalse(self.pair(a, b))

    def test_same_job_merges(self):
        for a, b in ((dict(title='Sr. Product Manager'), dict(title='Senior Product Manager (m/w/d)', platform='indeed')),
                     (dict(title='Full-Stack Engineer'), dict(title='Full Stack Engineer', platform='bayt')),
                     (dict(title='Product Manager, Growth'), dict(title='Growth Product Manager (Hybrid)', platform='greenhouse')),
                     (dict(title='Project Manager', location=KWT), dict(title='Project Manager', location='Kuwait', platform='bayt'))):
            with self.subTest(a=a['title'], b=b['title']):
                self.assertTrue(self.pair(a, b))

    def test_group_does_not_mix_ids(self):
        with db.connect() as c:
            for n, st, why in (('1', 'new', None), ('12', 'new', None), ('3', 'duplicate', 'same as linkedin:12')):
                jid, _ = db.upsert_job(c, {'platform': 'linkedin', 'native_id': n, 'url': f'https://x.example/{n}', 'title': f'Role {n}', 'company': f'C{n}'})
                db.set_fields(c, jid, status=st, status_reason=why)
            self.assertEqual({r['id'] for r in Q._group(c, 'linkedin:1')}, {'linkedin:1'})
            self.assertEqual({r['id'] for r in Q._group(c, 'linkedin:12')}, {'linkedin:12', 'linkedin:3'})

    def test_non_latin_names(self):
        self.assertNotEqual(db.dedup_key('مدير مشروع', 'شركة ألف', KWT), db.dedup_key('محاسب', 'شركة باء', KWT))


class Commands(Home):
    def test_add_reports_reasons_and_takes_one_job(self):
        r = jh.cmd_add({'platform': 'linkedin', 'native_id': '9', 'url': 'https://x.example/9', 'title': 'Product Manager', 'company': 'Solo',
                        'location': 'Oslo, Norway', 'work_mode': 'onsite'})
        self.assertEqual((r['added'], r['filtered_reasons']), (1, {'workplace is outside the places you accept': 1}))
        self.assertIn('Oslo', r['jobs'][0]['reason'])

    def test_job_the_user_chose_is_kept(self):
        r = jh.cmd_add([{'platform': 'linkedin', 'native_id': '9', 'url': 'https://x.example/9', 'title': 'Intern', 'company': 'Solo', 'source': 'manual',
                         'location': 'Oslo, Norway', 'work_mode': 'onsite', 'description': 'UAE nationals only. PMP certification required.'}])
        self.assertEqual((r['to_score'], r['filtered_out']), (1, 0))
        self.assertIn('skip list', r['notes'][0]['note'])
        with db.connect() as c:
            self.assertEqual(Q.recheck(c)['filtered_out'], [])

    def run_jh(self, *a):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            jh.main(list(a))
        return json.loads(out.getvalue())

    def test_score(self):
        jid = self.add(location=DXB)['id']
        with self.assertRaisesRegex(ValueError, '0 to 100'):
            self.run_jh('score', jid, '140', 'product', 'PM')
        self.assertIn('nope', self.run_jh('score', jid, '80', 'nope', 'PM')['warnings'][0])
        for st, fit, want in (('applied', '30', 'applied'), ('tailored', '90', 'tailored'), ('tailored', '30', 'low_fit')):
            with db.connect() as c:
                db.set_fields(c, jid, status=st)
            self.assertEqual(self.run_jh('score', jid, fit, 'product', 'PM')['status'], want)

    def test_recheck_all_after_a_settings_change(self):
        j = self.add(location='Oslo, Norway')
        self.assertEqual(j['status'], 'filtered_out')
        f = Path(os.environ['JOB_HUNT_HOME']) / 'profile.yaml'
        f.write_text(f.read_text().replace('onsite_hybrid_allowed: [', 'onsite_hybrid_allowed: [Norway, '))
        with db.connect() as c:
            self.assertEqual(Q.recheck(c, all_=True)['restored'], [j['id']])


class Rates(Home):
    def applied(self, days_ago=20, outcomes=(), **k):
        jid = self.add(location=DXB, **k)['id']
        with db.connect() as c:
            db.set_fields(c, jid, status='applied', applied_at=(dt.datetime.now().astimezone() - dt.timedelta(days=days_ago)).isoformat(),
                          fit_score=70)
            for o in outcomes:
                db.set_fields(c, jid, outcome=o, outcome_at=db.now())
        return jid

    def test_interview_then_rejected_still_counts(self):
        self.applied(outcomes=('interview', 'rejected')); self.applied(outcomes=('rejected',)); self.applied()
        s = stats.stats()
        self.assertEqual((s['funnel']['interview'], s['funnel']['responded'], s['kpi']['interview_rate']), (1, 2, 33))
        self.assertEqual(L.report()['overall']['interviews'], 1)

    def test_undone_move_does_not_count(self):
        from features import pipeline
        jid = self.applied(outcomes=('rejected',))
        pipeline.set_stage(jid, 'interview'); pipeline.set_stage(jid, 'rejected')
        with db.connect() as c:
            self.assertEqual(stats.reached_interview(c), set())

    def test_fresh_applications_wait(self):
        self.applied(days_ago=1); self.applied(days_ago=1, outcomes=('interview',)); self.applied()
        r = L.report()
        self.assertEqual((r['applications'], r['waiting']), (2, 1))

    def test_one_interview_is_not_a_pattern(self):
        self.assertIsNone(L._flag(20.0, 0.0, 5))
        self.assertEqual(L._flag(40.0, 0.0, 5), 'better')

    def test_filter_reasons_grouped(self):
        for loc in ('Oslo, Norway', 'Rome, Italy'):
            self.add(location=loc)
        self.add(location=DXB, description='Must have: CISSP certification.')
        self.add(location=DXB, description='Must have: 20+ years of experience.')
        got = {r['reason'].split(' (')[0]: r['n'] for r in stats.stats()['filtered_reasons']}
        self.assertEqual(got, {'workplace is outside the places you accept': 2, 'not eligible': 2})


class RemoteBoards(Home):
    pack = 'uk'

    def setUp(self):
        super().setUp()
        self.saved = CR.get, CR.PAUSE
        CR.PAUSE = 0

    def tearDown(self):
        CR.get, CR.PAUSE = self.saved
        super().tearDown()

    def feeds(self, **f):
        def get(url, timeout=0):
            v = next((v for k, v in f.items() if k in url), None)
            if v is None:
                raise TimeoutError('timed out')
            return v if isinstance(v, str) else json.dumps(v)
        CR.get = get

    def test_titles_by_whole_word(self):
        self.assertFalse(CR.matches('Maintenance Engineer', ['ai engineer']))
        for t in ('Head of Product Management', 'Senior Product Manager, AI', 'Product Managers (Remote)'):
            self.assertTrue(CR.matches(t, ['product manager']), t)
        self.assertTrue(CR.matches('Fullstack Developer', ['full stack developer']))

    def test_places_salaries_and_one_failing_source(self):
        now = dt.datetime.now(dt.timezone.utc)
        rss = ('<rss><channel><item><title>Acme: Product Manager</title><region>Anywhere in the World</region><country>🇵🇱 Poland</country>'
               f'<category>Product</category><pubDate>{now:%a, %d %b %Y %H:%M:%S} +0000</pubDate><link>https://wwr.example/a?utm_source=rss</link>'
               '<description>x</description></item></channel></rss>')
        many = ['France', 'Spain', 'Italy', 'Poland', 'Norway', 'Sweden', 'United Kingdom', 'Greece', 'Malta', 'Cyprus']
        self.feeds(remoteok=[{'legal': 'x'}, {'id': 1, 'position': 'Product Manager \xe2\x80\x93 Growth', 'company': 'B', 'url': 'https://r.example/1', 'date': now.isoformat(),
                                              'location': 'US Only', 'salary_min': 0, 'salary_max': 90000, 'description': '<p>a</p><ul><li>b</li></ul>'}],
                   himalayas={'jobs': [{'title': 'Product Owner', 'companyName': 'C', 'guid': 'https://h.example/1', 'pubDate': int(now.timestamp()),
                                        'locationRestrictions': many, 'minSalary': 30, 'maxSalary': 40, 'currency': 'GBP', 'salaryPeriod': 'hourly'}]},
                   weworkremotely=rss)
        jobs, errors = CR.collect(2)
        by = {j['platform']: j for j in jobs}
        self.assertEqual(set(by), {'remoteok', 'himalayas', 'wwr'})
        self.assertEqual(list(errors), ['remotive'])
        self.assertIn('could not connect', errors['remotive'])
        self.assertEqual((by['remoteok']['title'], by['remoteok']['salary_text']), ('Product Manager – Growth', 'USD 90000-90000 per year'))
        self.assertEqual(by['himalayas']['location'], 'Remote: United Kingdom, 9 other countries')
        self.assertEqual(by['himalayas']['salary_text'], 'GBP 30-40 per hour')
        self.assertEqual((by['wwr']['location'], by['wwr']['url']), ('Remote: Poland', 'https://wwr.example/a'))

    def test_stated_place(self):
        for text, want in (('<p>Headquarters: Remote - US</p><p>About</p>', 'US'), ('Headquarters: New York, NY; Remote, US\nURL: x', 'US'),
                           ('Headquarters: Germany (Remote)', 'Germany'), ('Headquarters: EMEA - Remote, UNITED STATES - Remote', 'EMEA'),
                           ('Headquarters: San Francisco, CA, or Remote within Canada or United States', 'Canada or United States'),
                           ('Location: Remote, USA', 'USA'), ('Headquarters: Remote - U.S.', 'U.S.'), ('Headquarters: Remote', ''), ('Headquarters: Berlin', ''), ('', '')):
            got = CR.stated_place(text)
            self.assertTrue(got.startswith(want) if want == 'EMEA' else got == want, (text, got))

    def test_settings_problems_are_explained(self):
        f = Path(os.environ['JOB_HUNT_HOME']) / 'profile.yaml'
        p = yaml.safe_load(f.read_text())
        p['remote_families'] = ['gone']
        f.write_text(yaml.safe_dump(p))
        jobs, errors = CR.collect(2)
        self.assertEqual(jobs, [])
        self.assertIn('remote_families', errors['settings'])


if __name__ == '__main__':
    unittest.main()
