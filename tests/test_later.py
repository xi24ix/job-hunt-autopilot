"""v0.2 "Later" features on fictional data: learning loop, nationalization filter, salary check, privacy (wipe / export),
cost page, ats-diff, country packs. Run: JH_TEST_PDF=1 python3 -m unittest discover -s tests -v"""
import contextlib, datetime as dt, io, json, os, shutil, sys, tempfile, unittest, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
TMP = Path(tempfile.mkdtemp(prefix='jh-later-test-'))
_PREV = None

import yaml  # noqa: E402
import db, rules, jh  # noqa: E402
from features import learning as L, nationalization as N, salary as S, privacy as P, cost as C, external_ats as X  # noqa: E402


def setUpModule():
    global _PREV
    _PREV = os.environ.get('JOB_HUNT_HOME')


def tearDownModule():
    if _PREV is None:
        os.environ.pop('JOB_HUNT_HOME', None)
    else:
        os.environ['JOB_HUNT_HOME'] = _PREV
    shutil.rmtree(TMP, ignore_errors=True)


def run(*args):
    buf = io.StringIO()
    code = 0
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        try:
            jh.main(list(args))
        except SystemExit as ex:
            code = ex.code or 0
    return json.loads(buf.getvalue()), code


class Home(unittest.TestCase):
    """Each test gets its own data folder (fictional templates)."""
    profile = 'templates/profile.yaml'

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(dir=TMP)).resolve()   # macOS: /var -> /private/var
        os.environ['JOB_HUNT_HOME'] = str(self.home)
        for f in ('facts.yaml', 'answers.yaml'):
            shutil.copy(ROOT / 'templates' / f, self.home / f)
        shutil.copy(ROOT / self.profile, self.home / 'profile.yaml')

    def set_profile(self, **changes):
        p = yaml.safe_load((self.home / 'profile.yaml').read_text())
        for k, v in changes.items():
            cur = p
            *head, last = k.split('.')
            for h in head:
                cur = cur.setdefault(h, {})
            cur[last] = v
        (self.home / 'profile.yaml').write_text(yaml.safe_dump(p, sort_keys=False))
        return p

    def set_answer(self, path, value):
        a = yaml.safe_load((self.home / 'answers.yaml').read_text())
        sec, key = path.split('.')
        a[sec][key] = value
        (self.home / 'answers.yaml').write_text(yaml.safe_dump(a, sort_keys=False))


# ------------------------------------------------------------------ learning loop

N_ = [0]


def applied(c, platform='linkedin', fit=70, outcome=None, ats=70, posted_hours=10, weekday_offset=0, family='product'):
    N_[0] += 1
    applied_at = dt.datetime(2026, 12, 7, 10, 0, tzinfo=dt.timezone.utc) + dt.timedelta(days=weekday_offset)
    posted = applied_at - dt.timedelta(hours=posted_hours)
    jid, _ = db.upsert_job(c, {'platform': platform, 'native_id': f'l{N_[0]}', 'url': f'https://example.com/j/{N_[0]}',
                               'title': 'Product Manager', 'company': f'Fictional {N_[0]}', 'location': 'Dubai',
                               'posted_at': posted.isoformat()})
    db.set_fields(c, jid, status='applied', applied_at=applied_at.isoformat(), fit_score=fit, ats_after=ats,
                  family=family, variant='PM', **({'outcome': outcome} if outcome else {}))
    return jid


class Learning(Home):
    def seed(self, n_bayt=10, n_li=10):
        with db.connect() as c:
            for i in range(n_bayt):       # Bayt + fit 90: half get interviews
                applied(c, 'bayt', 90, 'interview' if i % 2 == 0 else 'rejected', ats=85)
            for i in range(n_li):         # LinkedIn + fit 70: nothing
                applied(c, 'linkedin', 70, 'no_response' if i % 3 else None, ats=65, posted_hours=80)

    def test_bands(self):
        self.assertEqual(L.fit_band(85), '>= 85')
        self.assertEqual(L.fit_band(84), '75-84')
        self.assertEqual(L.fit_band(74), '< 75')
        self.assertEqual(L.coverage_band(80), '>= 80')
        self.assertEqual(L.age_band('2026-12-01T00:00:00+00:00', '2026-12-01T10:00:00+00:00'), '< 24 h')
        self.assertEqual(L.age_band('2026-12-01T00:00:00+00:00', '2026-12-03T10:00:00+00:00'), '1-3 days')
        self.assertIsNone(L.age_band(None, '2026-12-03T10:00:00+00:00'))

    def test_segments_and_suggestions(self):
        self.seed()
        r = L.report()
        self.assertEqual(r['applications'], 20)
        self.assertEqual(r['overall']['interviews'], 5)
        plat = {s['value']: s for s in r['segments']['platform']['segments']}
        self.assertEqual(plat['bayt']['interview_rate'], 50.0)
        self.assertEqual(plat['bayt']['interview_flag'], 'better')
        self.assertEqual(plat['linkedin']['interview_flag'], 'worse')
        fit = {s['value']: s for s in r['segments']['fit_band']['segments']}
        self.assertEqual(fit['>= 85']['interview_flag'], 'better')
        sug = r['suggestions']
        self.assertTrue(3 <= len(sug) <= 5, sug)
        first = sug[0]
        self.assertIn('Bayt', first['text'])
        self.assertIn('fit >= 85', first['text'])
        self.assertEqual((first['setting'], first['current'], first['proposed']), ('thresholds.shortlist_fit', 65, 80))
        # suggestions never change settings
        self.assertEqual(rules.profile()['thresholds']['shortlist_fit'], 65)

    def test_thresholds(self):
        self.seed(n_bayt=7, n_li=7)                      # 14 < 15: no suggestions yet
        r = L.report()
        self.assertEqual(r['suggestions'], [])
        self.assertFalse(r['schedule']['due'])
        with db.connect() as c:                          # a segment with 4 applications is never flagged
            for _ in range(4):
                applied(c, 'gulftalent', 80, 'offer')
        r = L.report()
        gt = next(s for s in r['segments']['platform']['segments'] if s['value'] == 'gulftalent')
        self.assertEqual(gt['n'], 4)
        self.assertIsNone(gt['interview_flag'])
        self.assertTrue(r['suggestions'])

    def test_fortnightly_due(self):
        self.seed()
        self.assertTrue(L.due()['due'])
        L.mark_shown()
        d = L.due()
        self.assertFalse(d['due'])
        self.assertEqual(d['days_since_last'], 0)
        L.mark_shown(dt.datetime.now().astimezone() - dt.timedelta(days=15))
        self.assertTrue(L.due()['due'])
        out, code = run('learn', '--due')
        self.assertEqual(code, 0)
        self.assertTrue(out['due'])

    def test_stage_counts_as_interview(self):
        with db.connect() as c:
            cols = {r[1] for r in c.execute('PRAGMA table_info(jobs)')}
            jid = applied(c, 'bayt', 90)
            if 'stage' in cols:
                c.execute("UPDATE jobs SET stage='interview' WHERE id=?", (jid,))
        r = L.report()
        if 'stage' in cols:
            self.assertEqual(r['overall']['interviews'], 1)


# ------------------------------------------------------------------ nationalization

class Nationalization(Home):
    profile = 'examples/profile-kuwait-gulf.yaml'

    def setUp(self):
        super().setUp()
        self.set_profile(hard_reject_phrases=[])        # let the nationalization filter decide

    def add(self, desc, title='Product Manager', location='Kuwait City, Kuwait', native=None):
        job = {'platform': 'bayt', 'native_id': native or str(abs(hash(desc + title)) % 10 ** 8),
               'url': 'https://example.com/j', 'title': title, 'company': 'Fictional Trading Co', 'location': location,
               'work_mode': 'onsite', 'posted_at': db.now(), 'description': desc}
        f = self.home / 'jobs.json'
        f.write_text(json.dumps([job]))
        run('add', str(f))
        with db.connect() as c:
            return db.get(c, f"bayt:{job['native_id']}")

    def test_detect(self):
        for t in ('Kuwaiti nationals only.', 'Open to Saudi nationals only', 'Nationality: Kuwaiti',
                  'Applicants must be a Saudi national', 'Emiratis only', 'GCC nationals only'):
            self.assertTrue(N.detect({'description': t})['only'], t)
        for t in ('Open to all nationalities', 'Remote, UAE only', 'Kuwaiti nationals and expats welcome',
                  'Experience in the Saudi market', 'not limited to Kuwaiti nationals only'):
            self.assertFalse(N.detect({'description': t})['only'], t)
        self.assertEqual(N.detect({'description': 'Emirati nationals preferred'})['preferred'], ['uae'])

    def test_filter_known_other_nationality(self):
        self.set_profile(**{'candidate.nationality': 'Indian'})
        j = self.add('We are hiring. Kuwaiti nationals only.')
        self.assertEqual(j['status'], 'filtered_out')
        self.assertEqual(j['nat_status'], 'restricted')
        ok = self.add('Open to all nationalities.', native='2')
        self.assertNotEqual(ok['status'], 'filtered_out')
        self.assertEqual(ok['nat_status'], 'ok')

    def test_unknown_nationality_not_filtered(self):
        j = self.add('Kuwaiti nationals only.')          # answers.yaml nationality is ASK, profile has none
        self.assertEqual(j['nat_status'], 'unknown')
        self.assertNotEqual(j['status'], 'filtered_out')
        self.assertIn('not set', json.loads(j['nat_flags'])[0]['text'])

    def test_eligible_national(self):
        self.set_profile(**{'candidate.nationality': 'Kuwaiti'})
        j = self.add('Kuwaiti nationals only.')
        self.assertEqual(j['nat_status'], 'eligible')
        self.assertNotEqual(j['status'], 'filtered_out')
        self.set_answer('identity.nationality', 'Indian')   # profile wins over answers.yaml
        self.assertEqual(N.candidate_nationality(rules.profile())[0], {'kuwait'})

    def test_quota_soft_flag(self):
        r = N.evaluate({'title': 'Procurement Specialist', 'location': 'Riyadh, Saudi Arabia', 'description': ''}, {})
        self.assertEqual(r['nat_status'], 'soft')
        self.assertIsNone(r['filter'])
        self.assertEqual(r['flags'][0]['rule'], 'sa_procurement')
        self.assertTrue(r['flags'][0]['source'].startswith('https://'))
        self.assertEqual(N.evaluate({'title': 'Software Engineer', 'location': 'Riyadh'}, {})['nat_status'], 'ok')

    def test_staleness_warning(self):
        data = N.load()
        for cty in data['countries'].values():
            for r in cty['rules']:
                self.assertTrue(r.get('as_of') and str(r.get('source', '')).startswith('https://'), r.get('id'))
        self.assertEqual(N.stale(data, today=dt.date(2026, 12, 18)), [])
        w = N.stale(data, today=dt.date(2027, 7, 1))
        self.assertTrue(w and 'days ago' in w[0])
        out, _ = run('nationalization')
        self.assertIn('warnings', out)


# ------------------------------------------------------------------ salary

class Salary(Home):
    def test_normalize(self):
        s = S.normalize('AED 18,000 - 25,000 per month')
        self.assertEqual((s['currency'], s['period'], s['monthly_min'], s['monthly_max']), ('AED', 'month', 18000, 25000))
        s = S.normalize('£45k-£55k per annum')
        self.assertEqual((s['currency'], s['period'], s['monthly_min'], s['monthly_max']), ('GBP', 'year', 3750, 4583))
        s = S.normalize('12-18 LPA')
        self.assertEqual((s['currency'], s['monthly_min'], s['monthly_max']), ('INR', 100000, 150000))
        s = S.normalize('$40/hour')
        self.assertEqual((s['currency'], s['monthly_max']), ('USD', 6400))
        s = S.normalize('A$120,000 - A$140,000 + super')
        self.assertEqual((s['currency'], s['period'], s.get('period_assumed')), ('AUD', 'year', True))
        self.assertEqual(S.normalize('€70.000 - €85.000')['monthly_max'], 7083)
        self.assertEqual(S.normalize('US$ 5,000 monthly')['currency'], 'USD')
        self.assertEqual(S.normalize('S$ 8,000 monthly')['currency'], 'SGD')
        self.assertIsNone(S.normalize('Competitive'))

    def test_bands(self):
        p = self.set_profile(**{'salary_floor.onsite': {'currency': 'AED', 'monthly': 15000},
                                'salary_benchmarks': {'source': 'illustrative',
                                                      'default': {'currency': 'AED', 'low': 15000, 'median': 22000, 'high': 30000}}})
        b = lambda t: S.check({'salary_text': t, 'location': 'Dubai', 'work_mode': 'onsite'}, p)['salary_check']  # noqa: E731
        self.assertEqual(b('AED 12,000 - 14,000 per month'), 'below_floor')
        self.assertEqual(b('AED 15,500 per month'), 'near_floor')
        self.assertEqual(b('AED 20,000 - 25,000 per month'), 'ok')
        self.assertEqual(b('AED 40,000 - 45,000 per month'), 'above_market')
        self.assertEqual(b(None), 'unknown')
        r = S.check({'salary_text': 'USD 2,000 per month', 'location': 'Dubai'}, p)
        self.assertEqual(r['salary_check'], 'below_floor')
        self.assertIn('approx.', r['salary_note'])
        self.assertEqual(S.check({'salary_text': 'XYZ 5'}, p)['salary_check'], 'unknown')

    def test_after_add_column(self):
        f = self.home / 'j.json'
        f.write_text(json.dumps([{'platform': 'linkedin', 'native_id': 's1', 'url': 'https://example.com/s1',
                                  'title': 'Product Manager', 'company': 'Fictional Pay Co', 'location': 'Dubai, United Arab Emirates',
                                  'work_mode': 'hybrid', 'salary_text': 'AED 16,000 per month', 'posted_at': db.now()}]))
        run('add', str(f))
        with db.connect() as c:
            j = db.get(c, 'linkedin:s1')
        self.assertEqual(j['salary_check'], 'near_floor')
        self.assertTrue(j['salary_note'])

    def test_expected_salary_never_invented(self):
        r = S.expected_salary({'location': 'Dubai'})
        self.assertTrue(r['needs_you'])
        self.assertIsNone(r['answer'])
        self.set_answer('compensation.expected_onsite_monthly', '18,000 AED')
        r = S.expected_salary({'location': 'Dubai'})
        self.assertEqual((r['answer'], r['needs_you']), ('18,000 AED', False))
        y = S.expected_salary({'location': 'Dubai'}, period='year')
        self.assertEqual(y['answer'], '216,000 AED')
        self.set_answer('compensation.expected_onsite_monthly', '9,000 AED')
        self.assertIn('below your own floor', S.expected_salary({'location': 'Dubai'})['warning'])


# ------------------------------------------------------------------ privacy

class Privacy(Home):
    def seed(self):
        (self.home / 'out' / 'linkedin_1' / 'receipt').mkdir(parents=True)
        (self.home / 'out' / 'linkedin_1' / 'receipt' / 'fields.json').write_text('{}')
        (self.home / 'out' / 'linkedin_1' / 'resume.pdf').write_bytes(b'%PDF fake')
        (self.home / 'studio' / 'specs').mkdir(parents=True)
        (self.home / 'studio' / 'specs' / 'a.json').write_text('{}')
        (self.home / 'uploads').mkdir()
        (self.home / 'uploads' / 'cv.pdf').write_bytes(b'%PDF fake')
        with db.connect() as c:
            applied(c)

    def test_inventory(self):
        self.seed()
        inv, _ = run('privacy')
        kinds = {s['kind']: s for s in inv['stored']}
        self.assertEqual(kinds['receipts']['count'], 1)
        self.assertEqual(kinds['jobs']['count'], 1)
        self.assertEqual(kinds['uploads']['files'], 1)
        self.assertTrue(inv['leaves'] and inv['retention'])
        self.assertIn({'what': 'receipts', 'confirm': 'WIPE RECEIPTS', 'moves': 'out/<job>/receipt/ folders'}, inv['wipe'])

    def test_wipe_requires_phrase(self):
        self.seed()
        out, code = run('wipe', '--what', 'receipts', '--confirm', 'yes')
        self.assertEqual(code, 1)
        self.assertFalse(out['ok'])
        self.assertTrue((self.home / 'out' / 'linkedin_1' / 'receipt').exists())
        self.assertFalse((self.home / '.trash').exists())
        with self.assertRaises(ValueError):
            P.wipe('everything', 'WIPE EVERYTHING')

    def test_wipe_moves_to_trash(self):
        self.seed()
        out, code = run('wipe', '--what', 'receipts', '--confirm', 'WIPE RECEIPTS')
        self.assertEqual(code, 0, out)
        self.assertFalse((self.home / 'out' / 'linkedin_1' / 'receipt').exists())
        self.assertTrue((self.home / 'out' / 'linkedin_1' / 'resume.pdf').exists())      # only receipts moved
        self.assertTrue((Path(out['trash']) / 'out' / 'linkedin_1' / 'receipt' / 'fields.json').exists())
        self.assertTrue(Path(out['trash']).is_relative_to(self.home / '.trash'))
        out = P.wipe('jobs', 'WIPE JOBS')
        self.assertFalse((self.home / 'data' / 'jobs.db').exists())
        self.assertTrue((Path(out['trash']) / 'data' / 'jobs.db').exists())
        out = P.wipe('all', 'WIPE ALL')
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), ['.trash'])
        self.assertIn('facts.yaml', out['moved'])

    def test_export_all(self):
        self.seed()
        P.wipe('uploads', 'WIPE UPLOADS')                 # something in .trash
        out, code = run('export-all')
        self.assertEqual(code, 0)
        z = Path(out['path'])
        self.assertTrue(z.exists() and z.parent == self.home / 'exports')
        names = zipfile.ZipFile(z).namelist()
        self.assertIn('facts.yaml', names)
        self.assertIn('data/jobs.db', names)
        self.assertIn('out/linkedin_1/receipt/fields.json', names)
        self.assertFalse([n for n in names if n.startswith('.trash') or n.startswith('exports')])


# ------------------------------------------------------------------ cost

class Cost(Home):
    def test_aggregation(self):
        ev = lambda cost, i, o: {'type': 'result', 'subtype': 'success', 'total_cost_usd': cost, 'duration_ms': 1000,  # noqa: E731
                                 'num_turns': 3, 'usage': {'input_tokens': i, 'output_tokens': o,
                                                           'cache_read_input_tokens': 100, 'cache_creation_input_tokens': 10}}
        self.assertIsNone(C.record_task(1, 'tailor', {'type': 'assistant'}))
        self.assertIsNone(C.record_task(1, 'tailor', None))
        self.assertTrue(C.record_task(1, 'tailor', ev(0.25, 1000, 200)))
        C.record_task(2, 'tailor', ev(0.15, 800, 100))
        C.record_task(3, 'improve', ev(0.60, 3000, 900))
        with db.connect() as c:
            c.execute("INSERT INTO runs(kind, started) VALUES('daily', ?)", (db.now(),))
            c.execute("INSERT INTO runs(kind, started) VALUES('daily', ?)", (db.now(),))
        out, _ = run('cost', '7')
        self.assertEqual(out['totals']['tasks'], 3)
        self.assertAlmostEqual(out['totals']['cost_usd'], 1.0)
        self.assertEqual(out['totals']['input_tokens'], 4800)
        k = {r['kind']: r for r in out['by_kind']}
        self.assertEqual(k['tailor']['tasks'], 2)
        self.assertAlmostEqual(k['tailor']['avg_cost_usd'], 0.2)
        self.assertEqual(out['runs_by_kind'], {'daily': 2})
        self.assertEqual(out['by_day'][-1]['runs'], {'daily': 2})
        self.assertIn('subscription', out['note'])


# ------------------------------------------------------------------ ats-diff

class AtsDiff(Home):
    def test_mismatches(self):
        self.set_answer('identity.first_name', 'Sample')
        self.set_answer('identity.last_name', 'Candidate')
        with db.connect() as c:
            jid = applied(c)
        parsed = {'First Name': 'Sample', 'Last Name': 'Candidat', 'Email': 'SAMPLE.CANDIDATE@example.com',
                  'Mobile Phone': '+971 50 000 0000', 'Favourite colour': 'blue',
                  'Work Experience': [{'title': 'Senior Product Manager', 'company': 'Northwind Digital',
                                       'start': '03/2021', 'end': 'Present'},
                                      {'title': 'Product Owner', 'company': 'Contoso Retail', 'start': '2016-06',
                                       'end': 'Feb 2021'},
                                      {'title': 'CTO', 'company': 'Invented Corp', 'start': '2010'}],
                  'Education': [{'school': 'Sample University', 'degree': 'Master of Science', 'end': '2015'}]}
        out, code = run('ats-diff', jid, '--json', json.dumps(parsed))
        self.assertEqual(code, 2)
        bad = {m['field'] for m in out['mismatches']}
        self.assertIn('Last Name', bad)
        self.assertTrue(any('Contoso' in f and f.endswith('/ start') for f in bad), bad)
        self.assertTrue(any('Invented Corp' in f for f in bad), bad)
        self.assertTrue(any('Sample University / degree' in f for f in bad), bad)
        good = {m['field'] for m in out['matches']}
        self.assertTrue({'First Name', 'Email', 'Mobile Phone'} <= good, good)
        self.assertTrue(any('Northwind' in f and f.endswith('/ start') for f in good))
        self.assertEqual([u['field'] for u in out['unchecked']], ['Favourite colour'])
        r = X.diff({'First Name': 'Sample', 'Last Name': 'Candidate'})
        self.assertTrue(r['ok'])


# ------------------------------------------------------------------ country packs

class CountryPacks(Home):
    REGIONS = ['kuwait-gulf', 'uk', 'germany', 'india', 'australia', 'uae', 'saudi-arabia', 'singapore', 'netherlands', 'us-remote']

    def test_profiles_load_and_validate(self):
        import yamledit
        from features import settings
        for r in self.REGIONS:
            f = ROOT / 'examples' / f'profile-{r}.yaml'
            text = f.read_text()
            p = yaml.safe_load(text)
            desc = settings.describe(p, text)
            for sec in desc['sections']:
                for fld in sec['fields']:
                    if fld['value'] is None and not fld.get('required'):
                        continue
                    _, err, _ = settings._check_value(fld, fld['value'])
                    self.assertIsNone(err, f"{r}: {fld['key']} = {fld['value']!r}: {err}")
            errs, _ = settings._cross_check(p)
            self.assertEqual(errs, [], r)
            left = yamledit.marked(text)            # an unedited copy must not pass setup as finished
            for k in ('candidate.base_city', 'candidate.country', 'salary_floor.onsite', 'salary_floor.remote', 'locations.onsite_hybrid_allowed'):
                self.assertIn(k, left, r)
            for k in ('onsite', 'remote'):
                self.assertIn(p['salary_floor'][k]['currency'], [c for c, _ in rules.CURRENCIES], r)
            self.assertTrue(p['salary_benchmarks']['illustrative'], r)
            self.assertIsNotNone(S.benchmark(p, 'product'), r)
            city = p['candidate']['base_city']
            loc = p['locations']['onsite_hybrid_allowed'][0]
            job = {'title': 'Product Manager', 'company': 'Fictional Co', 'location': f'{loc}', 'work_mode': 'hybrid',
                   'description': 'Own the roadmap.'}
            self.assertIsNone(rules.hard_filter(job, p), f'{r}: {city}')
            if p.get('hard_reject_phrases'):
                bad = {**job, 'description': 'Requirement: ' + p['hard_reject_phrases'][0]}
                self.assertTrue(rules.hard_filter(bad, p), r)
            remote = {**job, 'location': 'Remote', 'work_mode': 'remote', 'description': 'We are ' + p['locations']['remote_description_markers'][0]}
            self.assertIsNone(rules.hard_filter(remote, p), r)
            for name, conf in p['platforms'].items():
                for k, v in conf.items():
                    if k != 'enabled':
                        self.assertTrue(str(v).startswith('https://'), f'{r} {name}.{k}')
            self.assertIn(f'profile-{r}.yaml', (ROOT / 'skills' / 'job-hunt' / 'references' / 'regions.md').read_text())


if __name__ == '__main__':
    unittest.main()
