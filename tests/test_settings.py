"""Settings backend + comment-preserving YAML edits. Run: python3 -m unittest discover -s tests -v"""
import os, re, shutil, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
TMP = Path(tempfile.mkdtemp(prefix='jh-settings-test-'))
_old_home = None

import yaml  # noqa: E402
import yamledit  # noqa: E402


def setUpModule():
    global _old_home
    _old_home = os.environ.get('JOB_HUNT_HOME')
    os.environ['JOB_HUNT_HOME'] = str(TMP)


def tearDownModule():
    if _old_home is None:
        os.environ.pop('JOB_HUNT_HOME', None)
    else:
        os.environ['JOB_HUNT_HOME'] = _old_home
    shutil.rmtree(TMP, ignore_errors=True)


def comment_lines(text):
    return [l.strip() for l in text.splitlines() if l.strip().startswith('#')]


class Base(unittest.TestCase):
    def setUp(self):
        for f in TMP.glob('profile.backup-*.yaml'):
            f.unlink()
        shutil.copy(ROOT / 'examples' / 'profile-kuwait-gulf.yaml', TMP / 'profile.yaml')
        for f in ('facts.yaml', 'answers.yaml'):
            shutil.copy(ROOT / 'templates' / f, TMP / f)
        from features import settings
        self.s = settings
        settings._session['last_change'] = None
        self.orig = (TMP / 'profile.yaml').read_text()

    def prof(self):
        return yaml.safe_load((TMP / 'profile.yaml').read_text())


class Describe(Base):
    def test_sections_and_fields(self):
        d = self.s.describe()
        self.assertEqual([s['key'] for s in d['sections']],
                         ['locations', 'salary', 'caps', 'thresholds', 'platforms', 'role_families', 'filters'])
        f = {x['key']: x for s in d['sections'] for x in s['fields']}
        for k in f.values():
            self.assertTrue({'key', 'label', 'help', 'type', 'value'} <= set(k), k)
            self.assertIn(k['type'], ('text', 'number', 'list', 'select', 'toggle', 'money'))
        self.assertEqual(f['caps.per_day_total']['value'], 20)
        self.assertEqual((f['caps.per_day_total']['min'], f['caps.per_day_total']['max']), (1, 40))
        self.assertEqual(f['salary_floor.onsite']['value'], {'currency': 'KWD', 'monthly': 800})
        self.assertEqual(f['salary_floor.onsite']['type'], 'money')
        self.assertEqual(f['locations.onsite_hybrid_allowed']['value'], ['Kuwait'])
        self.assertEqual(f['platforms.linkedin.enabled']['type'], 'toggle')
        self.assertIn('platforms.bayt.kuwait_all_24h', f)
        self.assertEqual(f['role_families.0.variant']['type'], 'select')
        self.assertEqual(f['role_families.0.variant']['options'], ['PM'])   # variants in the sample facts.yaml
        self.assertEqual(f['thresholds.min_ats_after']['label'], 'Minimum requirement coverage')
        self.assertEqual(f['platform_order']['value'][0], 'linkedin')
        self.assertEqual(len(d['profile_version']), 12)


class Edit(Base):
    def test_round_trip_keeps_comments_and_layout(self):
        r = self.s.apply({'caps.per_day_total': 16,
                          'caps.per_platform_per_day.linkedin': 8,
                          'salary_floor.onsite.monthly': 900,
                          'salary_floor.remote': {'currency': 'eur', 'monthly': 2500},
                          'locations.onsite_hybrid_allowed': ['Kuwait', 'Kuwait City'],
                          'locations.remote_blocking_markers': ['US only', 'usa only', 'Canada only'],
                          'hard_reject_phrases': ['nationality: kuwaiti', 'kuwaitis only'],
                          'role_families.1.queries': ['AI engineer', 'LLM'],
                          'platforms.gulftalent.enabled': False,
                          'platform_order': ['bayt', 'linkedin'],
                          'blacklist_companies': ['Fabrikam Ltd']})
        self.assertTrue(r['ok'], r)
        new = (TMP / 'profile.yaml').read_text()
        self.assertEqual(comment_lines(new), comment_lines(self.orig))   # every full-line comment kept, in order
        self.assertIn('  per_day_total: 16              # hard stop', new)
        self.assertIn('  onsite: {currency: KWD, monthly: 900}', new)
        self.assertIn('  remote: {currency: EUR, monthly: 2500}', new)
        self.assertIn('  - "nationality: kuwaiti"     # Bayt', new)          # unchanged list item keeps its comment
        self.assertIn('blacklist_companies: [Fabrikam Ltd]          # add names here', new)   # still one inline line
        self.assertIn('    queries: ["product manager", "product owner", "digital product"]', new)  # untouched family verbatim
        p = self.prof()
        self.assertEqual(p['caps']['per_day_total'], 16)
        self.assertEqual(p['locations']['remote_blocking_markers'], ['us only', 'usa only', 'canada only'])  # lowercased
        self.assertEqual(p['role_families'][1]['queries'], ['AI engineer', 'LLM'])
        self.assertEqual(p['role_families'][1]['variant'], 'PM')            # the family's other fields stay
        self.assertEqual(p['role_families'][1]['label'], 'AI Engineering & AI Products')
        self.assertFalse(p['platforms']['gulftalent']['enabled'])
        self.assertEqual(p['platform_order'], ['bayt', 'linkedin'])
        # lines that were not edited are byte for byte the same
        changed = [l for l in new.splitlines() if l not in self.orig.splitlines()]
        self.assertLessEqual(len(changed), 12, changed)
        self.assertNotEqual(r['profile_version'], self.s.version(self.orig))

    def test_whole_role_family_list(self):
        fams = self.prof()['role_families'][:2]
        fams.append({'key': 'ops', 'label': 'Operations', 'priority': 3, 'variant': 'PM', 'queries': ['operations manager']})
        fams[0]['variant'] = fams[1]['variant'] = 'PM'
        r = self.s.apply({'role_families': fams, 'remote_families': ['ai_transformation', 'ops']})
        self.assertTrue(r['ok'], r)
        p = self.prof()
        self.assertEqual([f['key'] for f in p['role_families']], ['ai_transformation', 'ai_engineering', 'ops'])
        self.assertEqual(comment_lines((TMP / 'profile.yaml').read_text()), comment_lines(self.orig))

    def test_family_key_rename_follows_into_remote_families(self):
        r = self.s.apply({'role_families.2.key': 'product_mgmt'})
        self.assertTrue(r['ok'], r)
        self.assertIn('product_mgmt', self.prof()['remote_families'])


class Validation(Base):
    def assertRejected(self, changes, key_part):
        r = self.s.apply(changes)
        self.assertFalse(r['ok'], r)
        self.assertTrue(any(key_part in (e['key'] or '') + e['error'] for e in r['errors']), r)
        self.assertEqual((TMP / 'profile.yaml').read_text(), self.orig)   # nothing written
        return r

    def test_ranges_and_types(self):
        self.assertRejected({'caps.per_day_total': 41}, 'caps.per_day_total')
        self.assertRejected({'caps.per_day_total': 0}, 'caps.per_day_total')
        self.assertRejected({'caps.per_day_total': 'ten'}, 'whole number')
        self.assertRejected({'thresholds.shortlist_fit': 101}, 'shortlist_fit')
        self.assertRejected({'platforms.linkedin.enabled': 'yes'}, 'true or false')
        self.assertRejected({'platforms.linkedin.remote_search': 'ftp://x'}, 'URL')
        self.assertRejected({'caps.pause_between_applications_sec': [120, 45]}, 'min')

    def test_currency_lists_and_selects(self):
        self.assertRejected({'salary_floor.onsite': {'currency': 'K1', 'monthly': 800}}, 'currency')
        self.assertRejected({'salary_floor.onsite.monthly': -5}, 'monthly')
        self.assertRejected({'locations.onsite_hybrid_allowed': []}, 'at least one')
        self.assertRejected({'role_families.0.queries': ['  ']}, 'at least one')
        self.assertRejected({'role_families.0.variant': 'NOPE'}, 'one of')
        self.assertRejected({'role_families.0.key': 'Bad Key'}, 'lowercase')
        self.assertRejected({'platform_order': ['myspace']}, 'unknown')
        self.assertRejected({'remote_families': ['nope']}, 'remote_families')
        self.assertRejected({'caps.made_up': 3}, 'unknown setting')

    def test_cross_field_and_all_or_nothing(self):
        self.assertRejected({'caps.per_day_target': 30}, 'per_day_target')          # above the hard stop (20)
        self.assertRejected({'thresholds.maybe_fit': 70}, 'maybe_fit')              # above shortlist (65)
        self.assertRejected({'caps.per_day_total': 10, 'caps.per_company_max': 99}, 'per_company_max')

    def test_warnings(self):
        r = self.s.apply({'caps.per_platform_per_day.linkedin': 25, 'caps.per_day_total': 30})
        self.assertTrue(r['ok'], r)
        self.assertTrue(any('LinkedIn' in w and '20' in w for w in r['warnings']), r)
        r = self.s.apply({'salary_floor.remote.currency': 'THB'})          # a currency the salary reader does not know
        self.assertTrue(r['ok'])
        self.assertTrue(any('THB' in w for w in r['warnings']))
        r = self.s.apply({'salary_floor.remote.currency': 'JPY'})          # known since the reader covers more currencies
        self.assertFalse(any('JPY' in w for w in r['warnings']))

    def test_stale_version_refused(self):
        r = self.s.apply({'caps.per_day_total': 12}, profile_version='000000000000')
        self.assertFalse(r['ok'])
        self.assertEqual((TMP / 'profile.yaml').read_text(), self.orig)


class Backups(Base):
    def test_first_change_of_session_backs_up_and_keeps_five(self):
        r = self.s.apply({'caps.per_day_total': 18})
        self.assertTrue(r['backup'], r)
        self.assertEqual((TMP / r['backup']).read_text(), self.orig)
        r2 = self.s.apply({'caps.per_day_total': 17})
        self.assertIsNone(r2['backup'])                       # same session: no second backup
        for n in range(7):
            self.s._session['last_change'] = None             # a new session
            self.assertTrue(self.s.apply({'caps.per_day_total': 15 + n})['backup'])
        self.assertEqual(len(list(TMP.glob('profile.backup-*.yaml'))), 5)
        self.assertEqual(self.prof()['caps']['per_day_total'], 21)

    def test_cli(self):
        import features
        fn = features.commands()['settings-set'][0]
        res, code = fn(['thresholds.max_posting_age_days', '5'])
        self.assertEqual(code, 0, res)
        res, code = fn(['caps.per_day_total', '999'])
        self.assertEqual(code, 1)
        self.assertEqual(self.prof()['thresholds']['max_posting_age_days'], 5)
        self.assertIn('sections', features.commands()['settings'][0]([]))


class YamlEdit(Base):
    def test_answers_set_key_still_works(self):
        import answers
        answers.set_key('identity.nationality', 'Yes')
        answers.set_key('identity.middle_name', 'Q.')
        answers.set_key('availability.notice_period', '30 days, negotiable')
        answers.set_key('experience.years_by_skill.python', 4)
        answers.set_key('identity.new_field', 'x')
        text = (TMP / 'answers.yaml').read_text()
        self.assertIn('  gender: ASK                     # only filled when the form requires it', text)
        self.assertIn('  notice_period: "30 days, negotiable"              # e.g. "Immediate" or "30 days"', text)
        a = yaml.safe_load(text)
        self.assertEqual(a['identity']['nationality'], 'Yes')
        self.assertEqual(a['experience']['years_by_skill'], {'example_skill': 0, 'python': 4})
        self.assertEqual(a['identity']['new_field'], 'x')
        self.assertIn('If the skill is not listed', a['experience']['unknown_skill_rule'])   # folded block untouched
        with self.assertRaises(KeyError):
            answers.set_key('no_such_section.x', 'y')

    def test_scalar_quoting_round_trips(self):
        f = TMP / 'x.yaml'
        f.write_text('a: 1   # one\nb:\n  c: [x, y]\n')
        for v in ['yes', 'no', '123', 'a: b', '#tag', 'null', '', 'it\'s fine', 'x, y', True, 3.5, None, ['on', 'off']]:
            got = yamledit.set_path(f, 'b.c', v)
            self.assertEqual(got['b']['c'], v)
        self.assertTrue(f.read_text().startswith('a: 1   # one\n'))
        yamledit.set_path(f, 'd.e.f', 2)
        self.assertEqual(yaml.safe_load(f.read_text())['d'], {'e': {'f': 2}})


if __name__ == '__main__':
    unittest.main()
