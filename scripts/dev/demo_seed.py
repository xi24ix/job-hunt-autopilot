#!/usr/bin/env python3
"""Build a fictional demo data folder for the dashboard (development and README screenshots).

    python3 scripts/dev/demo_seed.py <folder> [--no-pdf]

Creates <folder> with facts/profile/answers copied from templates/ and set to a fictional candidate,
renders a few real resume PDFs with `jh.py build-variants` / `make-resume`, and seeds data/jobs.db with
~40 fictional jobs, events, questions, runs, resumes and Resume Studio tasks.

Everything here is invented: people, companies, numbers. Run the dashboard against it with
    JOB_HUNT_HOME=<folder> JH_CLAUDE_BIN=scripts/dev/fake_claude.py python3 scripts/dashboard/server.py 8790
Never point it at a real data folder.
"""
import datetime as dt, json, os, random, re, shutil, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
JH = [sys.executable, str(ROOT / 'scripts' / 'jh.py')]

if len(sys.argv) < 2:
    sys.exit(__doc__)
HOME = Path(sys.argv[1]).expanduser().resolve()
NO_PDF = '--no-pdf' in sys.argv
os.environ['JOB_HUNT_HOME'] = str(HOME)
sys.path.insert(0, str(ROOT / 'scripts'))

if (HOME / 'data' / 'jobs.db').exists():
    sys.exit(f'{HOME} already has data/jobs.db; pick an empty folder (this script never overwrites a database).')
for d in ('data', 'out', 'resumes', 'uploads', 'studio'):
    (HOME / d).mkdir(parents=True, exist_ok=True)

import yaml  # noqa: E402

NAME, FILE = 'Sara Haddad', 'Sara-Haddad'

# ---------- config files ----------
facts = (ROOT / 'templates' / 'facts.yaml').read_text()
facts = (facts.replace('Sample Candidate', NAME).replace('Sample-Candidate', FILE)
         .replace('sample.candidate@example.com', 'sara.haddad@example.com')
         .replace('linkedin.com/in/sample-candidate', 'linkedin.com/in/sara-haddad-demo')
         .replace('Dubai, UAE\n', 'Kuwait City, Kuwait\n', 1).replace('Sample University', 'Gulf Coast University'))
F = yaml.safe_load(facts)
pm = F['variants']['PM']
F['variants']['AI'] = {**pm, 'file': f'{FILE}-AI', 'title': 'AI Product Lead',
                       'sub': 'LLM Features | Evaluation | Fintech',
                       'summary': ('Product lead with 8 years in Gulf fintech and retail. Introduced an LLM support assistant that '
                                   'resolved 35% of chats without an agent and set up weekly quality reviews before each model '
                                   'update. Launched a mobile wallet that reached 120,000 active users in its first year.'),
                       'core': 'LLMs, Product strategy, Roadmap, A/B testing, KPIs, Stakeholder management, Agile, Scrum, APIs, SQL'}
(HOME / 'facts.yaml').write_text('# Fictional demo facts (dashboard demo). Not a real person.\n' +
                                 yaml.safe_dump(F, sort_keys=False, allow_unicode=True, width=120))

prof = (ROOT / 'templates' / 'profile.yaml').read_text()
prof = (prof.replace('base_city: Dubai ', 'base_city: Kuwait City ').replace('country: United Arab Emirates', 'country: Kuwait')
        .replace('timezone: Asia/Dubai', 'timezone: Asia/Kuwait').replace('per_day_total: 15', 'per_day_total: 18')
        .replace('onsite_hybrid_allowed: [Dubai, Abu Dhabi, United Arab Emirates]', 'onsite_hybrid_allowed: [Kuwait City, Kuwait]')
        .replace('{currency: AED, monthly: 15000}', '{currency: KWD, monthly: 1800}'))
(HOME / 'profile.yaml').write_text(prof)
shutil.copy(ROOT / 'templates' / 'answers.yaml', HOME / 'answers.yaml')

import db  # noqa: E402  (after JOB_HUNT_HOME is set)

random.seed(7)
NOW = dt.datetime.now().astimezone().replace(microsecond=0)
iso = lambda t: t.isoformat(timespec='seconds')


def ago(days=0, hours=0, minutes=0):
    return NOW - dt.timedelta(days=days, hours=hours, minutes=minutes)


# ---------- resume PDFs ----------
resumes = {}     # label -> (pdf_path relative, resume_id)


def jh(*a):
    p = subprocess.run(JH + list(a), capture_output=True, text=True, env={**os.environ, 'JOB_HUNT_HOME': str(HOME)})
    if p.returncode:
        raise SystemExit(f'jh {a[0]} failed: {p.stdout[-600:]} {p.stderr[-600:]}')
    return json.loads(p.stdout)


if not NO_PDF:
    print('Rendering demo resume PDFs (Chrome/Playwright)...', flush=True)
    r = jh('build-variants')
    for k, v in r.items():
        resumes[f'base-{k}'] = v['resume_id']
    r = jh('build-variants', 'PM', '--template', 'modern')
    resumes['base-PM-modern'] = r['PM']['resume_id']
    specs = HOME / 'studio' / 'specs'
    specs.mkdir(parents=True, exist_ok=True)
    (specs / 'improved.json').write_text(json.dumps({'base': 'PM', 'template': 'executive'}))
    resumes['improved'] = jh('make-resume', 'improved', str(specs / 'improved.json'), '--name', 'IMPROVED')['resume_id']
    (specs / 'role.json').write_text(json.dumps({'base': 'AI', 'template': 'technical'}))
    resumes['role-AI'] = jh('make-resume', 'role', str(specs / 'role.json'), '--name', 'AI')['resume_id']

# ---------- jobs ----------
DESC = ('{company} is hiring a {title} to lead a cross-functional squad of engineers, designers and analysts. '
        'You will own the roadmap for a customer-facing product used across the Gulf, turn research and data into clear '
        'priorities, and work closely with compliance and partner banks.\n\n'
        'What you will do\n- Own discovery, the roadmap and the backlog for one product line\n- Define KPIs and run A/B tests\n'
        '- Work with engineering on LLM-powered features, from prototype to evaluation and launch\n'
        '- Present progress to senior stakeholders every quarter\n\n'
        'What we look for\n- 6+ years in product management, ideally fintech or e-commerce\n- Experience shipping AI or '
        'machine-learning features\n- Strong SQL and analytics skills\n- Agile/Scrum delivery\n- Arabic is a plus')

# (platform, title, company, location, mode, status, fit, extra)
J = [
    # ready to apply (tailored / queued)
    ('linkedin', 'Senior Product Manager, Payments', 'Silverhook Payments', 'Kuwait City, Kuwait', 'hybrid', 'queued', 91, dict(ats=(64, 88), apply='easy_apply', salary='KWD 2,400 - 2,900 / month', approved=True, found=0.2)),
    ('greenhouse', 'AI Product Lead', 'Lumen Atlas AI', 'Remote (EMEA)', 'remote', 'queued', 88, dict(ats=(58, 84), apply='external', approved=True, found=0.4)),
    ('bayt', 'Product Owner, Digital Banking', 'Falconridge Bank', 'Kuwait City, Kuwait', 'onsite', 'tailored', 84, dict(ats=(61, 82), apply='quick_apply', found=0.3)),
    ('linkedin', 'Group Product Manager, Marketplace', 'Meridian Souq', 'Kuwait City, Kuwait', 'hybrid', 'tailored', 81, dict(ats=(55, 79), apply='easy_apply', salary='Competitive', found=0.5)),
    ('lever', 'Product Manager, LLM Platform', 'Saltmarsh Labs', 'Remote (Worldwide)', 'remote', 'tailored', 79, dict(ats=(52, 80), apply='external', found=0.6)),
    ('gulftalent', 'Digital Transformation Manager', 'Bluewadi Telecom', 'Kuwait City, Kuwait', 'onsite', 'tailored', 74, dict(ats=(60, 77), apply='external', found=0.8)),
    ('remotive', 'Senior PM, Fraud & Risk', 'Corniche Ledger', 'Remote (MENA)', 'remote', 'tailored', 71, dict(ats=(57, 74), apply='external', found=0.9)),
    # needs you
    ('linkedin', 'Head of AI Transformation', 'Gulfbridge Capital', 'Kuwait City, Kuwait', 'hybrid', 'needs_you', 86, dict(ats=(59, 81), apply='easy_apply', reason='Form asks for expected salary in KWD; no saved answer yet', applied_days=None, found=1)),
    ('naukrigulf', 'Product Manager, Health Apps', 'Pearlstone Health', 'Kuwait City, Kuwait', 'onsite', 'needs_you', 77, dict(ats=(54, 76), apply='external', reason='Employer site requires a cover letter upload', found=1.2)),
    ('direct', 'Technical Program Manager', 'Halcyon Ports', 'Shuwaikh, Kuwait', 'onsite', 'needs_you', 73, dict(ats=(62, 75), apply='external', reason='Account creation on the careers site needs you to sign in', found=1.4)),
    # pipeline
    ('linkedin', 'Product Manager, Loyalty', 'Datepalm Commerce', 'Kuwait City, Kuwait', 'hybrid', 'shortlisted', 76, dict(found=0.1)),
    ('himalayas', 'AI Solutions Product Manager', 'Kitebird Travel', 'Remote (EMEA)', 'remote', 'shortlisted', 72, dict(found=0.15)),
    ('indeed', 'Business Development Manager, AI', 'Copperdome Media', 'Kuwait City, Kuwait', 'onsite', 'maybe', 61, dict(found=0.25)),
    ('bayt', 'Project Manager, ERP Rollout', 'Amberline Foods', 'Kuwait City, Kuwait', 'onsite', 'maybe', 57, dict(found=0.35)),
    # closed
    ('linkedin', 'Product Designer', 'Orchard & Ink', 'Kuwait City, Kuwait', 'hybrid', 'skipped', 63, dict(reason='skipped on dashboard', found=3)),
    ('indeed', 'Product Analyst', 'Oasis Grid', 'Kuwait City, Kuwait', 'onsite', 'skipped', 58, dict(reason='skipped on dashboard', found=5)),
    ('linkedin', 'Senior Product Manager', 'Mirage Mobility', 'Riyadh, Saudi Arabia', 'onsite', 'filtered_out', None, dict(reason='location not allowed (Riyadh, Saudi Arabia)', found=2)),
    ('bayt', 'Product Manager', 'Tidewater Insurance', 'Kuwait City, Kuwait', 'onsite', 'filtered_out', None, dict(reason='salary below floor (KWD 1,200 / month)', found=2.5)),
    ('naukrigulf', 'Product Intern', 'Sandgrid Energy', 'Kuwait City, Kuwait', 'onsite', 'filtered_out', None, dict(reason='title excluded (intern)', found=4)),
    ('gulftalent', 'Digital Product Lead', 'Qurain Ventures', 'Kuwait City, Kuwait', 'onsite', 'filtered_out', None, dict(reason='nationality restricted (nationals only)', found=6)),
    ('remotive', 'Staff Product Manager', 'Northgate Cloud', 'Remote (US only)', 'remote', 'filtered_out', None, dict(reason='location not allowed (Remote, US only)', found=7)),
    ('linkedin', 'Remote Product Manager (Urgent Hiring)', 'Brightsands Global', 'Remote (Worldwide)', 'remote', 'filtered_out', None, dict(reason='possible scam: asks for a registration fee; interview over Telegram', found=1.5)),
    ('linkedin', 'Product Manager, Growth', 'Starling Wadi', 'Dubai, UAE', 'hybrid', 'filtered_out', None, dict(reason='location not allowed (Dubai, UAE)', found=8)),
    ('indeed', 'Product Owner', 'Harbor & Sail Retail', 'Kuwait City, Kuwait', 'onsite', 'filtered_out', None, dict(reason='posting older than 3 days (posted 6 days ago)', found=9)),
    ('linkedin', 'Junior Product Manager', 'Amberline Foods', 'Kuwait City, Kuwait', 'onsite', 'low_fit', 41, dict(reason='fit 41 below 55', found=10)),
    ('bayt', 'IT Support Lead', 'Bluewadi Telecom', 'Kuwait City, Kuwait', 'onsite', 'low_fit', 33, dict(reason='fit 33 below 55', found=11)),
    ('greenhouse', 'Product Manager, Search', 'Saltmarsh Labs', 'Remote (EMEA)', 'remote', 'failed', 70, dict(ats=(55, 73), reason='Application form errored twice on submit', found=12)),
]
# applied over the last 30 days: (days ago, outcome)
APPLIED = [
    ('linkedin', 'Senior Product Manager, Wallet', 'Kestrel Pay', 'Kuwait City, Kuwait', 'hybrid', 0, 'no_response', 87, (60, 86)),
    ('bayt', 'Product Owner, Mobile App', 'Falconridge Bank', 'Kuwait City, Kuwait', 'onsite', 0, 'no_response', 80, (58, 81)),
    ('greenhouse', 'AI Product Manager', 'Lumen Atlas AI', 'Remote (EMEA)', 'remote', 0, 'received', 85, (56, 83)),
    ('linkedin', 'Product Lead, Lending', 'Gulfbridge Capital', 'Kuwait City, Kuwait', 'hybrid', 1, 'no_response', 78, (61, 79)),
    ('gulftalent', 'Digital Product Manager', 'Pearlstone Health', 'Kuwait City, Kuwait', 'onsite', 2, 'received', 74, (57, 76)),
    ('lever', 'Senior PM, Developer Tools', 'Saltmarsh Labs', 'Remote (Worldwide)', 'remote', 3, 'assessment', 82, (54, 80)),
    ('linkedin', 'Head of Product', 'Copperdome Media', 'Kuwait City, Kuwait', 'onsite', 4, 'rejected', 76, (59, 78)),
    ('naukrigulf', 'Product Manager, E-commerce', 'Meridian Souq', 'Kuwait City, Kuwait', 'hybrid', 5, 'interview', 84, (62, 85)),
    ('indeed', 'Product Owner, Payments', 'Silverhook Payments', 'Kuwait City, Kuwait', 'onsite', 6, 'no_response', 79, (60, 78)),
    ('remotive', 'Product Manager, AI Agents', 'Kitebird Travel', 'Remote (MENA)', 'remote', 8, 'rejected', 73, (51, 74)),
    ('linkedin', 'Senior Product Manager', 'Datepalm Commerce', 'Kuwait City, Kuwait', 'hybrid', 9, 'no_response', 77, (58, 77)),
    ('bayt', 'Transformation Lead, AI', 'Tidewater Insurance', 'Kuwait City, Kuwait', 'onsite', 11, 'interview', 83, (57, 82)),
    ('direct', 'Product Manager, Logistics', 'Halcyon Ports', 'Shuwaikh, Kuwait', 'onsite', 13, 'received', 72, (55, 73)),
    ('linkedin', 'AI Program Manager', 'Sandgrid Energy', 'Kuwait City, Kuwait', 'onsite', 15, 'no_response', 75, (60, 76)),
    ('himalayas', 'Product Manager, Data Platform', 'Northgate Cloud', 'Remote (EMEA)', 'remote', 17, 'rejected', 71, (52, 72)),
    ('gulftalent', 'Product Owner, Self-Service', 'Bluewadi Telecom', 'Kuwait City, Kuwait', 'onsite', 19, 'no_response', 74, (59, 75)),
    ('linkedin', 'Senior PM, Customer AI', 'Corniche Ledger', 'Kuwait City, Kuwait', 'hybrid', 22, 'interview', 86, (61, 87)),
    ('bayt', 'Product Manager', 'Orchard & Ink', 'Kuwait City, Kuwait', 'onsite', 33, 'no_response', 70, (56, 71)),
    ('linkedin', 'Product Manager, Payments Platform', 'Harbor & Sail Retail', 'Kuwait City, Kuwait', 'hybrid', 41, 'no_response', 72, (57, 73)),
    ('linkedin', 'Product Manager, Super App', 'Mirage Mobility', 'Kuwait City, Kuwait', 'hybrid', 27, 'rejected', 73, (58, 74)),
]
FAMILY = lambda t: ('ai_transformation' if re.search(r'transformation', t, re.I) else
                    'ai_engineering' if re.search(r'\bAI\b|LLM', t) else
                    'project' if re.search(r'program|project', t, re.I) else
                    'business_development' if re.search(r'business development', t, re.I) else
                    'design' if re.search(r'design', t, re.I) else
                    'it' if re.search(r'\bIT\b', t) else 'product')
TERMS_REQ = ['product strategy', 'roadmap', 'A/B testing', 'KPIs', 'LLMs', 'Agile', 'Scrum', 'stakeholder management', 'SQL', 'mobile payments']
TERMS_PREF = ['Arabic', 'fintech', 'go-to-market', 'APIs', 'Figma', 'Amplitude', 'machine learning', 'Kubernetes']
EXTRA_REQ = ['credit risk', 'regulatory reporting', 'Power BI', 'PMP', 'people management', 'Salesforce', 'open banking']
EXTRA_PREF = ['Looker', 'Kubernetes', 'Mixpanel', 'Jira', 'OKRs', 'pricing', 'CBK regulations']

events = []   # (ts, job_id, kind, detail)
rows = []


def ats_report(score, gaps_n):
    terms, gaps = [], []
    for i, t in enumerate(TERMS_REQ):
        st = 'gap' if i >= len(TERMS_REQ) - gaps_n else ('synonym' if i == 3 else 'present')
        terms.append({'tier': 'required', 'term': t, 'status': st})
    for i, t in enumerate(TERMS_PREF):
        st = 'gap' if i >= 5 else 'present'
        terms.append({'tier': 'preferred', 'term': t, 'status': st})
    gaps = [x['term'] for x in terms if x['status'] == 'gap']
    checks = {'name_readable': True, 'email_readable': True, 'phone_readable': True, 'headings_present': True,
              'no_garbled_glyphs': True, 'enough_text': True}
    return {'score': score, 'required_pct': min(100, score + 6), 'preferred_pct': max(0, score - 12), 'parse_health': 100,
            'parse_checks': checks, 'terms': terms, 'gaps': gaps}


def add_job(i, platform, title, company, location, mode, status, fit, ex, applied=None):
    jid = f'{platform}:{4100000 + i * 137}'
    found = ago(days=ex.get('found', applied[0] + 0.6 if applied else 1), hours=random.randint(0, 5))
    posted = found - dt.timedelta(hours=random.randint(2, 20))
    url = {'linkedin': f'https://www.linkedin.com/jobs/view/{4100000 + i * 137}', 'greenhouse': f'https://boards.example.com/{i}',
           }.get(platform, f'https://jobs.example.com/{platform}/{4100000 + i * 137}')
    r = dict(id=jid, platform=platform, url=url, apply_url=url, apply_type=ex.get('apply', 'easy_apply' if platform == 'linkedin' else 'external'),
             title=title, company=company, location=location, work_mode=mode, posted_at=iso(posted), found_at=iso(found),
             salary_text=ex.get('salary'), description=DESC.format(company=company, title=title),
             dedup_key=db.dedup_key(title, company, location), family=FAMILY(title) if fit else None,
             variant=('AI' if FAMILY(title).startswith('ai') else 'PM') if fit else None, fit_score=fit, status=status,
             status_reason=ex.get('reason'), updated_at=iso(found), source='auto')
    events.append((found, jid, 'found', {'platform': platform}))
    if status == 'filtered_out':
        events.append((found + dt.timedelta(minutes=1), jid, 'status', {'status': 'filtered_out', 'status_reason': ex['reason']}))
        rows.append(r); return r
    t = found + dt.timedelta(minutes=random.randint(3, 25))
    r['fit_reasons'] = json.dumps({'must_haves_met': ['Product management', 'Fintech', 'Scrum'] +
                                   (['Shipped LLM features'] if fit >= 75 else []),
                                   'gaps': ['Kubernetes'] + (['Arabic writing (professional only)'] if fit < 80 else []) + (['People management of PMs'] if 'Group' in title or 'Head' in title else []),
                                   'why': (f'Strong match: payments and LLM launches map to {company}\'s roadmap.' if fit >= 80 else
                                           f'Good overlap on product delivery; {company} wants deeper domain depth than the facts show.' if fit >= 65 else
                                           'Partial match; the role leans away from the product work in your facts.')})
    events.append((t, jid, 'scored', {'fit': fit}))
    if status in ('low_fit',):
        events.append((t, jid, 'status', {'status': status, 'status_reason': ex.get('reason')})); rows.append(r); return r
    ats = ex.get('ats') or (applied and applied[2])
    if ats:
        t2 = t + dt.timedelta(minutes=random.randint(4, 12))
        r.update(ats_before=ats[0], ats_after=ats[1])
        d = db.job_dir(jid)
        (d / 'ats.json').write_text(json.dumps({'before': ats_report(ats[0], 5), 'after': ats_report(ats[1], 2)}, indent=1))
        (d / 'keywords.json').write_text(json.dumps({'required': TERMS_REQ + random.sample(EXTRA_REQ, 2), 'preferred': TERMS_PREF + random.sample(EXTRA_PREF, 2)}, indent=1))
        src = HOME / 'resumes' / f'{FILE}-{r["variant"]}.pdf'
        dst = d / f'{FILE}-Resume.pdf'
        if src.exists():
            shutil.copy(src, dst)
        r['resume_path'] = str(dst.relative_to(HOME))
        events.append((t2, jid, 'status', {'status': 'tailored'}))
        events.append((t2 + dt.timedelta(seconds=40), jid, 'ats', {'before': ats[0], 'after': ats[1]}))
        r['_resume'] = (dst, ats, t2)
    if ex.get('approved'):
        r['approved_at'] = iso(ago(hours=random.randint(1, 3)))
        events.append((ago(hours=1, minutes=random.randint(0, 50)), jid, 'status', {'status': 'queued'}))
    if status in ('needs_you', 'skipped', 'failed', 'shortlisted', 'maybe'):
        events.append((t + dt.timedelta(minutes=30), jid, 'status', {k: v for k, v in (('status', status), ('status_reason', ex.get('reason'))) if v}))
    if applied:
        days, outcome = applied[0], applied[1]
        at = ago(days=days, hours=random.randint(1, 4) if days else 0, minutes=random.randint(5, 50))
        if days == 0:
            at = min(at, NOW - dt.timedelta(minutes=20 + i))
        r.update(applied_at=iso(at), evidence='Your application was sent', outcome=outcome)
        events.append((at, jid, 'applied', {'platform': platform}))
        if outcome != 'no_response':
            oat = min(at + dt.timedelta(days=min(days, random.randint(1, 4)) if days else 0, hours=2), NOW - dt.timedelta(minutes=8 + i))
            r['outcome_at'] = iso(oat)
            events.append((oat, jid, 'status', {'outcome': outcome}))
    rows.append(r)
    return r


i = 0
for p, t, c, loc, mode, st, fit, ex in J:
    i += 1; add_job(i, p, t, c, loc, mode, st, fit, ex)
for p, t, c, loc, mode, days, outcome, fit, ats in APPLIED:
    i += 1; add_job(i, p, t, c, loc, mode, 'applied', fit, {'found': days + 0.7, 'ats': ats}, applied=(days, outcome, ats))

with db.connect() as cx:
    for r in rows:
        res = r.pop('_resume', None)
        cols = [k for k in r]
        cx.execute(f'INSERT INTO jobs({",".join(cols)}) VALUES({",".join("?" * len(cols))})', [r[k] for k in cols])
        if res:
            dst, ats, t2 = res
            cur = cx.execute('INSERT INTO resumes(kind,name,title,template,spec,pdf_path,pages,job_id,job_title,company,ats_score,'
                             'ats_before,ats_report,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                             ('tailored', r['variant'], r['title'], 'classic', json.dumps({'base': r['variant'], 'template': 'classic'}),
                              r['resume_path'], 2, r['id'], r['title'], r['company'], ats[1], ats[0],
                              (db.job_dir(r['id']) / 'ats.json').read_text(), iso(t2)))
            cx.execute('UPDATE jobs SET resume_id=? WHERE id=?', (cur.lastrowid, r['id']))

    # questions: one the apply session could not answer, one drafted by Claude to confirm
    gb = next(r for r in rows if r['company'] == 'Gulfbridge Capital' and r['status'] == 'needs_you')
    ph = next(r for r in rows if r['company'] == 'Pearlstone Health' and r['status'] == 'needs_you')
    import answers
    hp = next(r for r in rows if r['company'] == 'Halcyon Ports' and r['status'] == 'needs_you')
    answers.log(cx, gb['id'], 'What is your expected monthly salary in KWD?', None, 'needs_you', field_type='text')
    answers.log(cx, hp['id'], 'Are you willing to work rotating shifts at the port?', None, 'needs_you', options=['Yes', 'No'], field_type='radio')
    answers.log(cx, ph['id'], 'Why are you interested in digital health?',
                'I have shipped consumer apps used daily by large audiences and want to apply that to health, where clear '
                'onboarding and trust matter most.', 'drafted', field_type='textarea')
    # setup suggestions: answers Claude drafted from the user's sources, waiting for a one-click confirm
    for q, a, key, ev in (
            ('What is your notice period?', '30 days', 'availability.notice_period',
             'resume: Current role: Senior Product Manager at Northwind Digital since Mar 2021'),
            ('How many years of product management experience do you have?', '8', 'experience.years_product',
             'resume: Product Owner from Jun 2017, Senior Product Manager from Mar 2021'),
            ('Which languages do you speak?', 'English (fluent), Arabic (professional)', 'profile.languages',
             'resume: Languages: English (fluent), Arabic (professional)'),
            ('Do you hold a valid Kuwait residency (civil ID)?', 'Yes', 'work_authorization.kuwait',
             'memory: you said you live in Kuwait City on a family residency')):
        cx.execute("INSERT INTO questions(job_id,platform,question,answer,source,confirmed,ts,norm,answer_key,evidence,field_type) "
                   "VALUES(NULL,NULL,?,?,'drafted',0,?,?,?,?,'text')", (q, a, iso(ago(hours=5)), answers.norm(q), key, ev))
    cx.execute("UPDATE questions SET ts=? WHERE ts>?", (iso(ago(hours=2)), iso(ago(minutes=30))))
    events.append((ago(hours=3), gb['id'], 'status', {'status': 'needs_you', 'status_reason': gb['status_reason']}))

    # runs: a daily run each morning, a couple of apply sessions
    for d in range(6, -1, -1):
        st = ago(days=d).replace(hour=7, minute=2, second=11)
        if st > NOW:
            st = NOW - dt.timedelta(hours=2)
        fin = st + dt.timedelta(minutes=random.randint(18, 34))
        found, passed = random.randint(38, 64), random.randint(12, 22)
        note = f'found {found}, passed filters {passed}, tailored {random.randint(3, 7)}'
        rid = cx.execute('INSERT INTO runs(kind,started,finished,stats,note) VALUES(?,?,?,?,?)',
                         ('daily', iso(st), iso(fin), json.dumps({'found': found, 'passed': passed}), note)).lastrowid
        events.append((st, None, 'run', {'run_id': rid, 'kind': 'daily', 'phase': 'start'}))
        events.append((fin, None, 'run', {'run_id': rid, 'kind': 'daily', 'phase': 'end', 'note': note}))
        if d in (5, 2, 0):
            ast = st + dt.timedelta(hours=3)
            if ast < NOW:
                afin = min(ast + dt.timedelta(minutes=41), NOW - dt.timedelta(minutes=5))
                rid = cx.execute('INSERT INTO runs(kind,started,finished,note) VALUES(?,?,?,?)',
                                 ('apply', iso(ast), iso(afin), 'applied 3, needs you 1')).lastrowid
                events.append((ast, None, 'run', {'run_id': rid, 'kind': 'apply', 'phase': 'start'}))

    # Resume Studio history
    def task(kind, status, req, steps, result=None, error=None, mins_ago=60, dur=3):
        created = ago(minutes=mins_ago)
        stp = [{'ts': iso(created + dt.timedelta(seconds=12 * k)), 'text': s} for k, s in enumerate(steps)]
        tid = cx.execute('INSERT INTO tasks(kind,status,request,steps,result,error,created_at,started_at,finished_at) '
                         'VALUES(?,?,?,?,?,?,?,?,?)',
                         (kind, status, json.dumps(req), json.dumps(stp), json.dumps(result) if result else None, error,
                          iso(created), iso(created + dt.timedelta(seconds=2)) if status != 'queued' else None,
                          iso(created + dt.timedelta(minutes=dur)) if status in ('done', 'failed', 'cancelled') else None)).lastrowid
        events.append((created, None, 'task', {'task_id': tid, 'kind': kind, 'status': 'queued'}))
        if status in ('done', 'failed'):
            events.append((created + dt.timedelta(minutes=dur), None, 'task', {'task_id': tid, 'status': status}))
        return tid

    if resumes.get('improved'):
        tid = task('improve', 'done', {'kind': 'improve', 'template': 'executive', 'uploads': ['uploads/old-resume.txt'],
                                       'links': {'linkedin': 'https://www.linkedin.com/in/sara-haddad-demo', 'website': '', 'portfolio': ''}},
                   ['Queued', 'Starting Claude', 'Reading your old resume and the facts file', 'LinkedIn needs a login; used the uploaded file instead',
                    'Added 4 stronger bullet versions (same facts)', 'Truth check passed', 'Rendered in Executive, 2 pages', 'Done'],
                   {'resume_id': resumes['improved'], 'notes': 'Rewrote 4 bullets to lead with the action and the result. Added the PSPO I certification date. No new numbers.',
                    'warnings': ['For LinkedIn, upload your profile PDF (LinkedIn, your profile, More, Save to PDF).']}, mins_ago=60 * 26, dur=4)
        cx.execute('UPDATE resumes SET task_id=? WHERE id=?', (tid, resumes['improved']))
    if resumes.get('role-AI'):
        tid = task('role', 'done', {'kind': 'role', 'template': 'technical', 'role': 'AI Product Lead'},
                   ['Queued', 'Starting Claude', 'Picking bullets that prove AI product work', 'Wrote the summary in AI product vocabulary',
                    'Truth check passed', 'Rendered in Technical, 2 pages', 'Done'],
                   {'resume_id': resumes['role-AI'], 'notes': 'Built from the PM resume, leading with the LLM support assistant and evaluation work.',
                    'warnings': []}, mins_ago=60 * 20, dur=3)
        cx.execute('UPDATE resumes SET task_id=? WHERE id=?', (tid, resumes['role-AI']))
    task('ats', 'failed', {'kind': 'ats', 'job_title': 'Product Manager', 'job_description': 'Example job description', 'resume_id': resumes.get('base-PM')},
         ['Queued', 'Starting Claude'], error='Claude Code is not signed in on this computer. Run `claude` once in a terminal and sign in. '
         'Invalid API key: please run /login.', mins_ago=60 * 5, dur=1)
    # A queued task: the demo server's worker picks it up at start and runs it through fake_claude.py,
    # so the dashboard shows a live task right away. (A row seeded as 'running' would be marked failed
    # by the server at startup, because a task left running by a previous server is dead.)
    task('role', 'queued', {'kind': 'role', 'template': 'modern', 'role': 'Product Manager, Fintech'}, ['Queued'], mins_ago=1)

    # events written by jh/answers while seeding carry "now"; replace them with the dated history below
    cx.execute('DELETE FROM events')
    for qj, qt, qsrc in ((gb, 'What is your expected monthly salary in KWD?', 'needs_you'),
                         (hp, 'Are you willing to work rotating shifts at the port?', 'needs_you'),
                         (ph, 'Why are you interested in digital health?', 'drafted')):
        events.append((ago(hours=2, minutes=random.randint(0, 50)), qj['id'], 'question', {'question': qt, 'source': qsrc}))
    for ts, jid, kind, detail in sorted(events, key=lambda e: e[0]):
        cx.execute('INSERT INTO events(job_id,ts,kind,detail) VALUES(?,?,?,?)', (jid, iso(ts), kind, json.dumps(detail)))


# ---------- newer features: job quality, pipeline, interviews, follow-ups, prep pack, warm paths, receipts, health, answer bank ----------
from features import apply_safety, followups, interview_prep, qa, warm_paths  # noqa: E402

by = lambda company, title=None: next(r for r in rows if r['company'] == company and (title is None or r['title'] == title))
J_ = lambda r: r['id']
at = lambda t: t.isoformat(timespec='minutes')
day_at = lambda days, hh, mm=0: (NOW + dt.timedelta(days=days)).replace(hour=hh, minute=mm, second=0)
fevents = []   # dated events for these features (the feature functions stamp "now"; they are replaced below)

with db.connect() as cx:
    base_ev = cx.execute('SELECT COALESCE(MAX(id), 0) FROM events').fetchone()[0]

    # job quality: a medium-risk posting, an eligibility check, a posting on two boards, careers-page checks
    ms = by('Meridian Souq', 'Group Product Manager, Marketplace')
    cx.execute('UPDATE jobs SET risk=?, risk_flags=?, eligibility=?, knockouts=? WHERE id=?', (
        'medium', json.dumps([
            {'code': 'free_mail_recruiter', 'severity': 'medium', 'kind': 'scam', 'text': 'recruiter writes from a free email address',
             'evidence': 'Send your CV to meridian.souq.careers@freemail.example'},
            {'code': 'vague_urgent', 'severity': 'low', 'kind': 'scam', 'text': 'urgent hiring with few details about the team',
             'evidence': 'Immediate joiners only, interviews this week'}]),
        'ok', json.dumps([{'kind': 'years', 'requirement': '6+ years experience', 'status': 'met', 'source_text': '6+ years in product management',
                           'strict': False, 'blocking': False, 'why': 'candidate total: 9.5 years'}]), J_(ms)))
    fb = by('Falconridge Bank', 'Product Owner, Digital Banking')
    dup = f"linkedin:{4190000 + 11}"
    cx.execute('INSERT INTO jobs(id,platform,url,apply_url,apply_type,title,company,location,work_mode,posted_at,found_at,description,dedup_key,'
               'status,status_reason,updated_at,source,dupe_of) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
               (dup, 'linkedin', 'https://www.linkedin.com/jobs/view/4190011', 'https://www.linkedin.com/jobs/view/4190011', 'easy_apply',
                fb['title'], fb['company'], fb['location'], fb['work_mode'], fb['posted_at'], fb['found_at'], fb['description'],
                fb['dedup_key'] + '-li', 'duplicate', f"same posting as {fb['id']}", fb['found_at'], 'auto', fb['id']))
    cx.execute('UPDATE jobs SET eligibility=?, knockouts=?, sources=?, apply_url=?, careers_url=?, careers_status=?, risk=?, risk_flags=? WHERE id=?', (
        'unknown', json.dumps([
            {'kind': 'nationals_only', 'requirement': 'nationals preferred: kuwait', 'status': 'unknown', 'source_text': 'Kuwaiti nationals are preferred.',
             'strict': False, 'blocking': False, 'why': 'nationality not set in answers.yaml'},
            {'kind': 'language', 'requirement': 'Arabic (professional)', 'status': 'met', 'source_text': 'Fluent Arabic and English.',
             'strict': True, 'blocking': False, 'why': 'facts: Arabic (professional)'},
            {'kind': 'years', 'requirement': '5+ years experience', 'status': 'met', 'source_text': '5+ years as a product owner in banking',
             'strict': False, 'blocking': False, 'why': 'candidate total: 9.5 years'},
            {'kind': 'certification', 'requirement': 'PSPO or CSPO', 'status': 'unknown', 'source_text': 'A PSPO or CSPO certification is an advantage.',
             'strict': False, 'blocking': False, 'why': 'not found in facts.yaml'}]),
        json.dumps([{'job_id': fb['id'], 'platform': 'bayt', 'url': fb['url'], 'apply_url': 'https://careers.falconridge.example/jobs/po-digital',
                     'apply_type': 'external', 'route': 'employer'},
                    {'job_id': dup, 'platform': 'linkedin', 'url': 'https://www.linkedin.com/jobs/view/4190011',
                     'apply_url': 'https://www.linkedin.com/jobs/view/4190011', 'apply_type': 'easy_apply', 'route': 'linkedin'}]),
        'https://careers.falconridge.example/jobs/po-digital', 'https://careers.falconridge.example/jobs', 'listed', 'low', '[]', fb['id']))
    cl = by('Corniche Ledger', 'Senior PM, Fraud & Risk')
    cx.execute('UPDATE jobs SET posted_at=?, careers_url=?, careers_status=?, risk=?, risk_flags=?, eligibility=?, knockouts=? WHERE id=?', (
        iso(ago(days=2, hours=6)), 'https://corniche-ledger.example/careers', 'not_listed', 'low', json.dumps([
            {'code': 'not_on_careers_page', 'severity': 'medium', 'kind': 'ghost', 'text': "not listed on the employer's own careers page",
             'evidence': 'https://corniche-ledger.example/careers'}]), 'ok', '[]', cl['id']))
    bs = by('Brightsands Global')
    cx.execute('UPDATE jobs SET risk=?, risk_flags=? WHERE id=?', ('high', json.dumps([
        {'code': 'fee_requested', 'severity': 'high', 'kind': 'scam', 'text': 'asks you to pay a fee', 'evidence': 'A one-time registration fee of 50 USD secures your interview slot.'},
        {'code': 'off_platform_interview', 'severity': 'high', 'kind': 'scam', 'text': 'interview over a chat app', 'evidence': 'Interviews are held on Telegram.'}]), bs['id']))

    # pipeline: stages moved by hand, next steps and interviews
    def stage(r, st, days_ago, outcome=None, nxt=None, nxt_at=None, contact=None, note=None, frm='applied'):
        t = ago(days=days_ago, hours=2)
        cx.execute('UPDATE jobs SET stage=?, stage_at=?, next_step=?, next_step_at=?, contact=?' + (', outcome=?, outcome_at=?' if outcome else '') + ' WHERE id=?',
                   (st, iso(t), nxt, nxt_at and at(nxt_at), contact) + ((outcome, iso(t)) if outcome else ()) + (r['id'],))
        fevents.append((t, r['id'], 'stage', {'from': frm, 'to': st, **({'note': note} if note else {}), **({'outcome': outcome} if outcome else {})}))
        if outcome:   # a stage change writes the outcome as a status event in the same second
            fevents.append((t, r['id'], 'status', {'outcome': outcome}))

    def interview(r, rnd, kind, when, who=None, notes=None, result='pending'):
        cx.execute('INSERT INTO interviews(job_id,round,kind,at,with_whom,notes,result,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)',
                   (r['id'], rnd, kind, at(when), who, notes, result, iso(min(when, NOW) - dt.timedelta(days=2)), iso(min(when, NOW))))
        fevents.append((min(when, NOW) - dt.timedelta(days=2), r['id'], 'interview', {'action': 'added', 'round': rnd, 'kind': kind, 'at': at(when)}))

    sl = by('Saltmarsh Labs', 'Senior PM, Developer Tools')
    stage(sl, 'screening', 2, None, 'Take-home: product case study', day_at(2, 18), 'Maya Rahman (recruiter)')
    interview(sl, 1, 'take_home', day_at(2, 18), 'Product team', 'Write a one-page plan for an API usage dashboard.')
    me = by('Meridian Souq', 'Product Manager, E-commerce')
    stage(me, 'interview', 3, None, 'Video interview (round 2) with Omar Saleh', day_at(1, 11), 'Omar Saleh, Head of Product')
    interview(me, 1, 'phone', ago(days=3, hours=4), 'Huda Kareem (talent partner)', 'Covered notice period and the team structure.', 'passed')
    interview(me, 2, 'video', day_at(1, 11), 'Omar Saleh, Head of Product', 'Expect a product sense case on seller onboarding.')
    tw = by('Tidewater Insurance', 'Transformation Lead, AI')
    stage(tw, 'final', 4, 'interview', 'Final panel with the CEO and COO', day_at(4, 10), 'Reem Al-Sabah (HR)', frm='interview')
    interview(tw, 1, 'video', ago(days=9), 'Reem Al-Sabah (HR)', None, 'passed')
    interview(tw, 2, 'onsite', ago(days=5), 'Claims and IT leads', 'Walked through the support assistant launch.', 'passed')
    interview(tw, 3, 'onsite', day_at(4, 10), 'CEO and COO', 'Bring the 30-60-90 outline.')
    cn = by('Corniche Ledger', 'Senior PM, Customer AI')
    stage(cn, 'offer', 2, 'offer', 'Reply to the written offer', day_at(3, 17), 'Lina Farouk (HR)', 'Offer received by email', frm='final')
    for k, (d_, who) in enumerate(((19, 'Lina Farouk (HR)'), (15, 'Product director'), (8, 'Leadership panel'))):
        interview(cn, k + 1, ('phone', 'video', 'onsite')[k], ago(days=d_), who, None, 'passed')
    for co, t_, d_ in (('Copperdome Media', 'Head of Product', 3), ('Kitebird Travel', 'Product Manager, AI Agents', 6),
                       ('Northgate Cloud', 'Product Manager, Data Platform', 14), ('Mirage Mobility', 'Product Manager, Super App', 24)):
        stage(by(co, t_), 'rejected', d_, 'rejected')
    stage(by('Bluewadi Telecom', 'Product Owner, Self-Service'), 'withdrawn', 6, None, note='Chose to focus on fintech roles')
    stage(by('Harbor & Sail Retail', 'Product Manager, Payments Platform'), 'ghosted', 5, 'no_response', note='No reply after 5 weeks')

    # application receipts: what was sent, field by field
    for r in (by('Kestrel Pay'), by('Falconridge Bank', 'Product Owner, Mobile App'), by('Lumen Atlas AI', 'AI Product Manager'), me):
        apply_safety.start(cx, r['id'])
        apply_safety.add_fields(cx, r['id'], [
            {'label': 'First name', 'value': 'Sara', 'source': 'bank'}, {'label': 'Last name', 'value': 'Haddad', 'source': 'bank'},
            {'label': 'Email', 'value': 'sara.haddad@example.com', 'source': 'bank'},
            {'label': 'Mobile phone', 'value': '+965 5000 0000', 'source': 'bank'},
            {'label': 'Resume', 'value': f'{FILE}-Resume.pdf', 'source': 'upload', 'type': 'file'},
            {'label': 'Years of product management experience', 'value': '8', 'source': 'facts'},
            {'label': 'Notice period', 'value': '30 days', 'source': 'learned'},
            {'label': 'Are you legally allowed to work in Kuwait?', 'value': 'Yes', 'source': 'bank', 'type': 'radio'},
            {'label': 'Why do you want to join us?', 'value': f"{r['company']}'s roadmap lines up with the payments and AI work I have led, "
                                                               'and I want to build products customers in the region use every day.', 'source': 'drafted', 'type': 'textarea'},
            {'label': 'Create a password', 'value': 'not-stored', 'source': 'other', 'type': 'password'}])
        apply_safety.finish(cx, r['id'], evidence=f"Your application was sent to {r['company']}")
        rd = db.job_dir(r['id']) / 'receipt'
        meta = json.loads((rd / 'receipt.json').read_text())
        a_ = r.get('applied_at') or iso(ago(days=1))
        meta.update(started_at=iso(dt.datetime.fromisoformat(a_) - dt.timedelta(minutes=6)), finished_at=a_, applied_at=a_)
        (rd / 'receipt.json').write_text(json.dumps(meta, indent=1))
        snap = json.loads((rd / 'job.json').read_text()); snap['snapshot_at'] = meta['started_at']; (rd / 'job.json').write_text(json.dumps(snap, indent=1))
        fl = json.loads((rd / 'fields.json').read_text())
        for k, f in enumerate(fl):
            f['ts'] = iso(dt.datetime.fromisoformat(meta['started_at']) + dt.timedelta(seconds=20 * k))
        (rd / 'fields.json').write_text(json.dumps(fl, indent=1))

    # platform health: one platform resting after a captcha, one waiting for you to sign in again
    apply_safety.record(cx, 'indeed', 'captcha', 'puzzle shown on the apply page', ts=ago(hours=1))
    apply_safety.record(cx, 'naukrigulf', 'login_wall', 'sign-in page shown instead of the job', ts=ago(hours=3))

warm_paths.add(me['id'], [
    {'name': 'Gulf Coast University alumni at Meridian Souq', 'relation': 'alumni', 'role': None,
     'profile_url': warm_paths.search_url('Meridian Souq Gulf Coast University'), 'note': 'You share a school; alumni answer cold notes more often.'},
    {'name': 'Former Northwind Digital colleagues at Meridian Souq', 'relation': 'ex_colleague', 'role': None,
     'profile_url': warm_paths.search_url('Meridian Souq Northwind Digital'), 'note': 'Anyone who moved from Northwind Digital knows your wallet launch.'},
    {'name': 'Head of Product at Meridian Souq', 'relation': 'hiring_manager', 'role': 'Head of Product',
     'profile_url': warm_paths.search_url('Meridian Souq Head of Product'), 'note': 'Likely the hiring manager for this role; your round 2 interviewer.'}])
with db.connect() as cx:
    wids = [r[0] for r in cx.execute('SELECT id FROM warm_paths WHERE job_id=? ORDER BY id', (me['id'],))]
for wid, note, msg in zip(wids, (
        'Hi, I saw we both studied at Gulf Coast University. I am interviewing for a product role at Meridian Souq and would value your view of the team.',
        'Hi, we overlapped at Northwind Digital. I am in the interview process for a product role at Meridian Souq; could I ask you two quick questions?',
        None), (
        'Hello, I am a fellow Gulf Coast University graduate and a senior product manager in payments. I am interviewing for the e-commerce product '
        'role at Meridian Souq and would be grateful for ten minutes on how the product team works. Thank you either way.',
        None, None)):
    if note or msg:
        warm_paths.draft(wid, note=note, message=msg)

# follow-ups: planned by the rules (7 days after applying, thank-you after an interview), one drafted, one sent
followups.refresh(now=NOW)
with db.connect() as cx:
    fl = [dict(r) for r in cx.execute("SELECT f.id, f.kind, f.job_id, j.company, j.title FROM followups f JOIN jobs j ON j.id=f.job_id ORDER BY f.due_at")]
    fu = next((f for f in fl if f['kind'] == 'follow_up'), None)
    if fu:
        cx.execute("UPDATE followups SET status='drafted', draft=? WHERE id=?", (
            f"Subject: Following up on the {fu['title']} application\n\nHello,\n\nI applied for the {fu['title']} role at {fu['company']} last week "
            "and wanted to confirm it reached you. My work leading a mobile wallet launch and an LLM support assistant maps closely to the role, "
            "and I would welcome a short call.\n\nThank you for your time,\nSara Haddad", fu['id']))
    ty = next((f for f in fl if f['kind'] == 'thank_you'), None)
    if ty:
        cx.execute("UPDATE followups SET status='done', done_at=? WHERE id=?", (iso(ago(days=2)), ty['id']))
    for f in fl:
        cx.execute('UPDATE followups SET created_at=? WHERE id=?', (iso(ago(days=1, hours=3)), f['id']))

# interview prep pack for the round 2 interview (checked against facts.yaml, rendered to prep.html)
pd = interview_prep.prep_dir(me['id'])
(pd / 'prep.md').write_text(f"""# Interview prep: {me['title']} at {me['company']}

## Company brief
- {me['company']} runs an online marketplace for Gulf sellers and shoppers (from the job description).
- The role sits in the e-commerce product team and owns checkout and seller onboarding.
- Company size and funding: unknown (not stated in the posting).

## The role
- Own discovery, the roadmap and the backlog for one product line.
- Define KPIs, run A/B tests and present progress every quarter.
- Work with engineering on LLM-powered features.

## How your experience maps to the requirements
| Requirement | Your evidence | Gap / how to address |
|---|---|---|
| Roadmap ownership | Owned the roadmap and backlog for a cross-functional team [northwind.wallet.roadmap] | None |
| A/B testing | Checkout conversion tests [contoso.conversion] | None |
| LLM features | Support assistant and weekly quality reviews [northwind.ai.bot] [northwind.ai.eval] | None |
| Marketplace operations | Not in your facts | Say so plainly; describe the checkout and vendor work instead |

## Likely questions
- Behavioral: Tell us about a launch that did not go to plan. Use the onboarding redesign story.
- Role: How would you improve seller onboarding? Point to the identity verification work.
- Technical: How do you evaluate an LLM feature before release? Use the weekly quality reviews.
- Salary and notice: [your expected range]; notice period 30 days.

## Tell me about yourself
Senior product manager at Northwind Digital. Launched a mobile wallet in the UAE and Saudi Arabia, reaching 120,000 active users in the first year, and introduced an LLM support assistant that resolved 35% of chats without an agent.

## STAR stories
### Wallet launch [northwind.wallet.launch]
- **Situation:** A new mobile wallet for two markets.
- **Task:** Own the launch.
- **Action:** Ran the roadmap and backlog with engineering and design.
- **Result:** Launched a mobile wallet in the UAE and Saudi Arabia, reaching 120,000 active users in the first year.

### Support assistant [northwind.ai.bot]
- **Situation:** Support queues were growing.
- **Task:** Bring an LLM assistant to customers safely.
- **Action:** Introduced an LLM support assistant with quality reviews before each update.
- **Result:** Resolved 35% of chats without an agent.

## Questions to ask them
- How does the team measure seller onboarding today?
- What would success look like in the first six months?

## 30-60-90 day outline
- 30: meet sellers and the team, read the data, agree the KPIs.
- 60: ship one onboarding improvement behind an A/B test.
- 90: present a roadmap for the next two quarters.

## Logistics checklist
- [ ] Time and time zone confirmed (Kuwait time)
- [ ] Video link tested
- [ ] Resume version they have is open
- [ ] Thank-you note drafted (the dashboard lists it)
""")
prep = interview_prep.save(me['id'])
if not prep.get('ok'):
    print('prep pack check failed:', prep.get('errors'), file=sys.stderr)

# answer bank: answers saved from forms and a few filled-in structured answers
for q, a, o in (('Are you willing to relocate within the GCC?', 'Yes', ['Yes', 'No']),
                ('Do you require visa sponsorship to work in Kuwait?', 'No', ['Yes', 'No']),
                ('How did you hear about this role?', 'Company website', None),
                ('What is your current monthly salary?', 'I prefer to discuss this during the interview.', None)):
    qa.add(q, a, o, source='form')
for k, v in (('identity.first_name', 'Sara'), ('identity.last_name', 'Haddad'), ('identity.full_name', NAME),
             ('identity.email', 'sara.haddad@example.com'), ('identity.city', 'Kuwait City'), ('identity.country', 'Kuwait'),
             ('identity.linkedin', 'https://www.linkedin.com/in/sara-haddad-demo')):
    try:
        qa.update(key=k, answer=v)
    except (KeyError, ValueError) as ex:
        print('answer bank:', k, ex, file=sys.stderr)

# Studio history for the career task kinds
with db.connect() as cx:
    def ctask(kind, req, steps, result, mins_ago):
        created = ago(minutes=mins_ago)
        stp = [{'ts': iso(created + dt.timedelta(seconds=15 * k)), 'text': s} for k, s in enumerate(steps)]
        tid = cx.execute('INSERT INTO tasks(kind,status,request,steps,result,created_at,started_at,finished_at) VALUES(?,?,?,?,?,?,?,?)',
                         (kind, 'done', json.dumps(req), json.dumps(stp), json.dumps(result), iso(created),
                          iso(created + dt.timedelta(seconds=2)), iso(created + dt.timedelta(minutes=2)))).lastrowid
        fevents.append((created + dt.timedelta(minutes=2), None, 'task', {'task_id': tid, 'kind': kind, 'status': 'done'}))
    ctask('interview_prep', {'kind': 'interview_prep', 'job_id': me['id']},
          ['Queued', 'Starting Claude', 'Reading the job and your facts', 'Writing STAR stories from your bullets', 'Checked against facts.yaml', 'Done'],
          {'job_id': me['id'], 'notes': 'Prep pack ready: 2 STAR stories, 4 likely questions, a 30-60-90 outline.', 'warnings': [],
           'prep_url': prep.get('html_url')}, 60 * 30)
    if fu:
        ctask('followup', {'kind': 'followup', 'followup_id': fu['id']},
              ['Queued', 'Starting Claude', 'Reading the application', 'Drafted a short follow-up', 'Truth check passed', 'Done'],
              {'job_id': fu['job_id'], 'notes': 'A short, polite follow-up by email. You send it yourself.', 'warnings': [], 'followup_id': fu['id']}, 60 * 8)
    # dated history for everything above
    cx.execute('DELETE FROM events WHERE id > ?', (base_ev,))
    fevents.append((ago(days=1, hours=3), None, 'followup', {'planned': len(fl)}))
    fevents.append((ago(hours=30), me['id'], 'interview_prep', {'status': 'ready'}))
    fevents.append((ago(hours=20), me['id'], 'warm_path', {'added': 3}))
    for ts, jid, kind, detail in sorted(fevents, key=lambda e: e[0]):
        cx.execute('INSERT INTO events(job_id,ts,kind,detail) VALUES(?,?,?,?)', (jid, iso(ts), kind, json.dumps(detail)))
    # keep events in time order (ids follow time), as a real history would be
    evs = [tuple(r) for r in cx.execute('SELECT job_id, ts, kind, detail FROM events ORDER BY ts, id')]
    cx.execute('DELETE FROM events')
    cx.executemany('INSERT INTO events(job_id,ts,kind,detail) VALUES(?,?,?,?)', evs)

# interview prep for the job at the Interview stage: saved through the real validating functions, as a run would
sys.path.insert(0, str(Path(__file__).resolve().parent))
import interview_demo  # noqa: E402
from features import interview_prep as _ip  # noqa: E402
_r = _ip.save_brief(me['id'], interview_demo.brief('Meridian Souq', social=False))
assert _r['ok'], _r
_bp = interview_demo.brief_path(HOME, me['id'])   # demo only: social profiles on example.com (the validator wants real domains)
_b = json.loads(_bp.read_text()); _b['links'].update({k: v for k, v in interview_demo.brief('Meridian Souq')['links'].items() if k != 'other' and v})
_b['unknowns'] = [u for u in _b['unknowns'] if not (u.startswith('links.') and _b['links'].get(u[6:]))]
_bp.write_text(json.dumps(_b, ensure_ascii=False, indent=1))
_r = _ip.save_questions(me['id'], interview_demo.items((), 10, None))
assert _r['ok'], _r
_d = _ip.load_questions(me['id'])
for _q in _d['questions'][:4]:
    _ip.update_question(me['id'], _q['id'], practiced=True)
_ip.update_question(me['id'], _d['questions'][0]['id'], user_answer=(
    'The wallet top-up launch: conversion was well under plan in the first week. I found the card check was the drop-off, '
    'shipped a lighter check with risk, and we were back on plan within a few weeks.'))

# salary labels, nationalization status and Studio usage (Later features)
try:
    from features import salary as _sal, nationalization as _nat, cost as _cost  # noqa: E402
    with db.connect() as cx:
        for co, txt in (('Corniche Ledger', 'USD 3,800 - 4,200 / month'), ('Bluewadi Telecom', 'KWD 1,300 - 1,600 / month'),
                        ('Saltmarsh Labs', 'USD 120,000 - 150,000 / year'), ('Falconridge Bank', 'KWD 1,900 - 2,300 / month'),
                        ('Lumen Atlas AI', 'USD 9,500 - 11,000 / month')):
            cx.execute('UPDATE jobs SET salary_text=? WHERE company=?', (txt, co))
        import rules as _rules  # noqa: E402
        bench = dict(_rules.profile(), salary_benchmarks={'source': 'fictional demo salary guide, 2026',
                                                          'default': {'currency': 'USD', 'low': 6000, 'median': 7500, 'high': 9000}})
        for (jid, co) in cx.execute('SELECT id, company FROM jobs').fetchall():
            try:
                _sal.apply(cx, jid, bench if co == 'Lumen Atlas AI' else None)
                _nat.apply(cx, jid)
            except Exception as ex:  # a demo should still build if a rule file is missing
                print('demo: salary/nationalization skipped for', jid, ex, file=sys.stderr)
        # a nationals-only posting while nationality is not set: shown as "Set your nationality", not hidden
        fb = cx.execute("SELECT id FROM jobs WHERE company='Falconridge Bank' ORDER BY id LIMIT 1").fetchone()
        if fb:
            cx.execute('UPDATE jobs SET nat_status=?, nat_flags=? WHERE id=?', ('unknown', json.dumps([
                {'code': 'nationals_only', 'severity': 'ask', 'countries': ['kuwait'], 'evidence': 'Kuwaiti nationals are encouraged to apply',
                 'text': 'posting may be for Kuwait nationals only; your nationality is not set (profile.yaml candidate.nationality or answers.yaml identity.nationality)'},
                {'code': 'quota', 'severity': 'info', 'countries': ['kuwait'], 'percent': 70, 'as_of': '2026-06-01',
                 'text': 'Kuwaitization quota for banking: about 70% of staff (as of 2026-06-01)'}]), fb[0]))
        for (tid, kind) in cx.execute("SELECT id, kind FROM tasks WHERE status='done'").fetchall():
            big = kind in ('tailor', 'improve', 'role', 'interview_prep')
            cx.execute('INSERT INTO task_usage(task_id,kind,ts,input_tokens,output_tokens,cache_read_tokens,cache_creation_tokens,'
                       'cost_usd,duration_ms,num_turns,is_error,model) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                       (tid, kind, cx.execute('SELECT finished_at FROM tasks WHERE id=?', (tid,)).fetchone()[0],
                        random.randint(30000, 60000) if big else random.randint(9000, 18000),
                        random.randint(5000, 9000) if big else random.randint(1200, 3000),
                        random.randint(80000, 160000), random.randint(8000, 20000),
                        round(random.uniform(0.35, 0.8) if big else random.uniform(0.06, 0.18), 3),
                        random.randint(60000, 180000), random.randint(6, 18), 0, 'claude-demo'))
except ImportError as ex:
    print('demo: Later features not installed:', ex, file=sys.stderr)

(HOME / 'uploads' / 'old-resume.txt').write_text(f'{NAME}\nSenior Product Manager, Kuwait City\n(fictional demo upload)\n')
print(json.dumps({'home': str(HOME), 'jobs': len(rows), 'resumes': len(resumes), 'events': len(events)}, indent=1))
