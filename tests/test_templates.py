"""Resume template tests on the fictional sample data. Run: JH_TEST_PDF=1 python3 -m unittest discover -s tests -v"""
import os, re, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
TMP = Path(tempfile.mkdtemp(prefix='jh-tpl-test-'))  # PDFs only; facts are read straight from templates/facts.yaml
SAMPLE = ROOT / 'templates' / 'facts.yaml'

import facts, ats, render  # noqa: E402

HEADINGS = ['Professional Summary', 'Core Skills', 'Professional Experience', 'Skills', 'Education',
            'Certifications', 'Publications', 'Languages']
PDF = bool(shutil.which('pdfinfo') and shutil.which('pdftotext') and os.environ.get('JH_TEST_PDF'))


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


def sample_facts():
    """templates/facts.yaml plus one more fictional job and a publication, so every section is present and the
    resume is long enough for the parse-health text check (and runs onto a second page in most templates)."""
    F = facts.load(SAMPLE)
    F['jobs'].append({
        'id': 'fabrikam', 'title': 'Business Analyst', 'company': 'Fabrikam Labs', 'location': 'Dubai, UAE',
        'start': 'Jul 2015', 'end': 'May 2017',
        'bullets': {
            'reqs': 'Wrote user stories and acceptance criteria for a loyalty app used by 30,000 members.',
            'sql': 'Built weekly SQL reports on loyalty sign-ups and redemptions for the marketing team.',
            'uat': 'Coordinated UAT with store managers before each of 6 quarterly releases.',
            'tech': 'Tech: SQL, Jira, Excel',
        }})
    F['publications'] = [{'title': 'Designing onboarding for mobile wallets (sample article)', 'url': 'blog.example.com/onboarding'}]
    return F


def sample_model(F):
    pm = F['variants']['PM']
    return facts.Bank(F).resolve({
        'base': 'PM', 'show': {'publications': True, 'certifications': True},
        'jobs': pm['jobs'] + [{'job': 'fabrikam', 'bullets': ['fabrikam.reqs', 'fabrikam.sql', 'fabrikam.uat', 'fabrikam.tech']}]})


class BulletOrder(unittest.TestCase):
    def test_general_bullets_never_follow_a_project_heading(self):
        job = {'title': 'Engineer', 'company': 'Fabrikam', 'start': '2020', 'end': '2021', 'intro': '', 'location': '',
               'groups': [('Project Orchid', None, ['Built the orchid module.'])], 'bullets': ['Mentored two juniors.']}
        m = {**sample_model(sample_facts()), 'experience': [job]}
        for t in [x['key'] for x in render.TEMPLATES]:
            h = render.page_html(m, template=t)
            self.assertLess(h.index('Mentored two juniors'), h.index('Project Orchid'), t)


class FindBrowser(unittest.TestCase):
    """Chrome is not always in the standard folder (here: moved to another drive)."""
    def launch(self, works):
        def go(channel=None, executable_path=None):
            if (channel or executable_path or 'own') not in works:
                raise RuntimeError('not found')
            return 'browser'
        p = mock.Mock(); p.chromium.launch.side_effect = go
        with mock.patch.object(render, '_browsers_elsewhere', lambda: iter(['/Volumes/My Drive/broken', '/Volumes/My Drive/Chrome'])):
            return render.launch_browser(p)[1]

    def test_order(self):
        self.assertEqual(self.launch({'chrome', 'msedge', 'own'}), 'chrome')
        self.assertEqual(self.launch({'msedge', 'own'}), 'msedge')
        self.assertEqual(self.launch({'/Volumes/My Drive/Chrome', 'own'}), '/Volumes/My Drive/Chrome')
        self.assertEqual(self.launch({'own'}), 'chromium')
        self.assertRaises(RuntimeError, self.launch, set())


class TemplateMeta(unittest.TestCase):
    def test_list(self):
        keys = [t['key'] for t in render.TEMPLATES]
        self.assertEqual(len(keys), 8)
        self.assertEqual(keys[0], 'classic')
        self.assertEqual(len(set(keys)), 8)
        for t in render.TEMPLATES:
            self.assertEqual(set(t), {'key', 'name', 'description', 'ats', 'photo'})
            self.assertEqual(t['ats'], 'safe')
        self.assertLessEqual(sum(t['photo'] for t in render.TEMPLATES), 2)

    def test_unknown_template(self):
        m = sample_model(sample_facts())
        with self.assertRaises(ValueError) as cm:
            render.page_html(m, template='fancy')
        self.assertIn('classic', str(cm.exception))
        with self.assertRaises(ValueError):
            render.render(m, TMP / 'x.pdf', TMP, template='fancy')

    def test_css_formats_for_every_preset(self):
        for t in render.TEMPLATES:
            for s in render.PRESETS:
                c = render.css(t['key'], s)
                self.assertNotIn('%(', c)
                self.assertIn('size:A4', c)

    def test_ats_safe_css(self):
        """No multi-column layout, floats only for the photo, no web fonts or network, gentle letter-spacing
        (wide tracking makes PDF text extractors split words into letters)."""
        for t in render.TEMPLATES:
            c = render.css(t['key'], render.PRESETS[0])
            for bad in ('column-count', 'columns:', 'grid-template', '@import', '@font-face', 'url(', 'system-ui', 'display:table'):
                self.assertNotIn(bad, c, (t['key'], bad))
            self.assertEqual(re.findall(r'float:\w+', c), ['float:right'], t['key'])  # .ph (photo) only
            for v in re.findall(r'letter-spacing:([-\d.]+)em', c):
                self.assertLessEqual(float(v), .06, (t['key'], v))

    def test_dom_text_same_in_every_template(self):
        m = sample_model(sample_facts())

        def text(h):
            return [w for w in re.sub(r'<[^>]+>', ' ', h).split() if w not in ('|', '·')]  # separators may differ
        base = text(render.page_html(m))
        for t in render.TEMPLATES:
            h = render.page_html(m, template=t['key'])
            self.assertEqual(text(h), base, t['key'])
            for head in HEADINGS:
                self.assertIn(f'<h2>{head}</h2>', h)
            self.assertNotIn('<table', h)
            self.assertNotIn('<svg', h)

    def test_photo_only_where_supported(self):
        m = sample_model(sample_facts())
        for t in render.TEMPLATES:
            h = render.page_html(m, 'data:image/png;base64,AAAA', t['key'])
            self.assertEqual('<img' in h, t['photo'], t['key'])


@unittest.skipUnless(PDF, 'set JH_TEST_PDF=1 to render PDFs')
class TemplatePdf(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.F = sample_facts()
        cls.m = sample_model(cls.F)
        cls.out = {}
        for t in render.TEMPLATES:
            pdf = TMP / f"tpl-{t['key']}.pdf"
            n = render.render(cls.m, pdf, TMP, t['key'])
            cls.out[t['key']] = (n, pdf, render.pdf_text(pdf))

    def test_every_template(self):
        email = next(c['text'] for c in self.F['person']['contact'] if '@' in c['text'])
        present = [h for h in HEADINGS if h != 'Core Skills' or self.m.get('core')]
        for key, (n, pdf, txt) in self.out.items():
            with self.subTest(template=key):
                self.assertLessEqual(n, 2)
                low = re.sub(r'\s+', ' ', txt.lower())
                self.assertIn('sample candidate', low)
                self.assertIn(email, txt)
                for h in present:
                    self.assertIn(h.lower(), low, h)
                self.assertNotIn('(cid:', txt)
                self.assertNotIn('�', txt)
                checks, health = ats.parse_health(txt, self.F)
                self.assertEqual(health, 100, checks)
                self.assertIn('Tagged:          yes', subprocess.run(['pdfinfo', str(pdf)], capture_output=True, text=True).stdout)

    def test_reading_order(self):
        """Text layer order = visual order: header, then the sections in document order, jobs most recent first."""
        order = ['sample candidate', 'professional summary', 'core skills', 'professional experience', 'northwind digital',
                 'contoso retail', 'fabrikam labs', '\nskills', 'education', 'certifications', 'publications', 'languages']
        for key, (_, _, txt) in self.out.items():
            low = txt.lower()
            pos = [low.find(x) for x in order]
            self.assertNotIn(-1, pos, key)
            self.assertEqual(pos, sorted(pos), key)

    @unittest.skipUnless(shutil.which('pdffonts'), 'pdffonts not installed')
    def test_fonts_embedded_as_text(self):
        """Type 3 fonts (e.g. macOS system-ui) extract badly in some ATS parsers."""
        for key, (_, pdf, _) in self.out.items():
            f = subprocess.run(['pdffonts', str(pdf)], capture_output=True, text=True).stdout
            self.assertNotIn('Type 3', f, key)

    def test_classic_matches_original_markup(self):
        """classic is the default and must keep rendering existing resumes exactly as before."""
        m = facts.Bank(facts.load(SAMPLE)).resolve({'base': 'PM'})
        self.assertEqual(render.page_html(m), render.page_html(m, template='classic'))
        self.assertEqual(render.css('classic', render.PRESETS[0]), render.CSS % render.PRESETS[0])


if __name__ == '__main__':
    unittest.main()
