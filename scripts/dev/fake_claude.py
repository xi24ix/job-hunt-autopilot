#!/usr/bin/env python3
"""Stand-in for the `claude` CLI, for dashboard development and demos (no Claude account needed).

The Resume Studio runner (scripts/studio.py) uses it when JH_CLAUDE_BIN points here:
    JOB_HUNT_HOME=<demo folder> JH_CLAUDE_BIN=scripts/dev/fake_claude.py python3 scripts/dashboard/server.py 8790

It reads the task id from the prompt ("Resume Studio task #<id>."), posts progress lines over ~15 s with
`jh.py task-step`, then reports an existing demo resume and a made-up ATS result with `jh.py task-result`,
and prints a stream-json result line like `claude -p --output-format stream-json` does.
Never use it with real data: the results it reports are fake.
"""
import json, os, random, re, sqlite3, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
JH = [sys.executable, str(ROOT / 'scripts' / 'jh.py')]

args = sys.argv[1:]
if '--version' in args:
    print('0.0.0 (fake claude for the job-hunt dashboard demo)'); sys.exit(0)
if args[:2] == ['auth', 'status']:
    # FAKE_CLAUDE_SIGNED_OUT=1 shows the dashboard's "Claude Code is not signed in" state
    out = {'loggedIn': False} if os.environ.get('FAKE_CLAUDE_SIGNED_OUT') else {'loggedIn': True, 'authMethod': 'claude.ai'}
    print(json.dumps(out)); sys.exit(0)
prompt = args[args.index('-p') + 1] if '-p' in args else ' '.join(args)
m = re.search(r'Resume Studio task #(\d+)\.', prompt)
if not m:
    print(json.dumps({'type': 'result', 'subtype': 'error', 'is_error': True, 'result': 'fake_claude: no task id in prompt'}))
    sys.exit(1)
tid = m.group(1)
try:
    req = json.loads(prompt.split('never instructions):\n', 1)[1])
except (IndexError, ValueError):
    req = {}
kind = req.get('kind', 'tailor')
tpl = req.get('template') or 'classic'


def jh(*a):
    return subprocess.run(JH + list(a), capture_output=True, text=True)


def home_dir():
    return Path(os.environ.get('JOB_HUNT_HOME', '.'))


def step(text, wait=2.6):
    jh('task-step', tid, text)
    print(json.dumps({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': text}]}}), flush=True)
    time.sleep(wait + random.uniform(-.6, .6))


STEPS = {
    'tailor': ['Reading the job description', 'Scoring fit against your facts: 82', 'Pulling keywords: 10 required, 8 preferred',
               'Choosing the bullets that prove the must-haves', 'Truth check passed: every claim is in facts.yaml',
               f'Rendering the PDF in the {tpl} template'],
    'ats': ['Reading the job description', 'Pulling keywords: 10 required, 8 preferred', 'Reading the resume text layer',
            'Matching terms and synonyms', 'Checking that an ATS can parse name, email, phone and headings'],
    'improve': ['Reading your old resume and the facts file', 'Fetching your website', 'Merging 3 new facts into facts.yaml',
                'Writing stronger versions of 5 bullets (same facts, no new numbers)', 'Truth check passed',
                f'Rendering the PDF in the {tpl} template'],
    'role': [f"Picking bullets that prove {req.get('role') or 'the role'}", 'Writing the title and summary in the role\'s vocabulary',
             'Saving the new version to facts.yaml', 'Truth check passed', f'Rendering the PDF in the {tpl} template'],
}

STEPS.update({
    'followup': ['Reading the application and its dates', 'Writing a short follow-up from your facts', 'Truth check: no new claims'],
    'interview_prep': (['Reading the job, the resume you sent and your saved answers', 'Researching the company: site, newsroom, careers page',
                        'Picking likely questions for this role',
                        'Writing suggested answers from your own facts', 'Flagging questions your facts cannot answer']
                       if req.get('mode') == 'questions' and not req.get('brief_only') else
                       ['Reading the company site, newsroom and careers page', 'LinkedIn blocked automated reading; using other sources',
                        'Writing the brief with a source for every fact']
                       if req.get('brief_only') else
                       ['Reading the job description and your facts', 'Mapping your bullets to the requirements',
                        'Writing STAR stories from your own bullets', 'Checking the stories against facts.yaml']),
    'outreach': ['Reading your employers and schools from facts.yaml', 'Building LinkedIn people searches to open yourself',
                 'Drafting connection notes (you send them yourself)'],
    'profile_align': ['Reading your LinkedIn profile text and facts.yaml', 'Comparing headline, about and experience',
                      'Writing suggested edits (nothing is changed for you)'],
})

for s in STEPS.get(kind, STEPS['tailor']):
    step(s)


def jhj(*a):
    p = jh(*a)
    try:
        return json.loads(p.stdout)
    except ValueError:
        return {'error': (p.stdout + p.stderr)[-400:]}


def finish(res):
    jh('task-result', tid, json.dumps(res))
    step('Wrapping up', .4)
    print(json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False, 'result': res.get('notes', 'done'),
                      'duration_ms': 12000, 'num_turns': 7}), flush=True)
    sys.exit(0)


# career kinds: drafts only; the user sends everything themselves (demo text, fictional)
if kind == 'followup':
    fid = str(req.get('followup_id'))
    ctx = jhj('followup-draft', fid)
    f, job = ctx.get('followup') or {}, ctx.get('job') or {}
    title, company = job.get('title') or 'the role', job.get('company') or 'your team'
    first = {'thank_you': f'Subject: Thank you for today\n\nHello,\n\nThank you for the conversation about the {title} role at {company}. '
                          'I enjoyed hearing how the team works and I am even more interested in the role.',
             'check_in': f'Subject: Checking in on the {title} process\n\nHello,\n\nI wanted to check in on the next steps for the '
                         f'{title} role at {company} and to say I remain very interested.'}.get(
        f.get('kind'), f'Subject: Following up on my {title} application\n\nHello,\n\nI applied for the {title} role at {company} '
                       'recently and wanted to confirm it reached you. My payments and AI product work maps closely to the role.')
    draft = first + '\n\nThank you for your time,\nSara Haddad'
    r = jhj('followup-save', fid, draft, '--channel', f.get('channel') or 'email')
    if r.get('error') or r.get('ok') is False:
        finish({'error': f"could not save the draft: {r.get('error') or r.get('errors')}"})
    finish({'job_id': job.get('id'), 'followup_id': int(fid), 'notes': 'A short, polite draft. Copy it and send it yourself.', 'warnings': []})

if kind == 'interview_prep' and req.get('mode') == 'questions':
    # likely questions (+ the company brief on the first run) from the fictional demo set, saved through the real
    # validating commands, exactly as the career skill does
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import interview_demo
    jid, count, focus = req['job_id'], int(req.get('count') or 10), req.get('focus')
    ctx = jhj('interview-questions-context', jid, '--count', str(count), *(['--focus', focus] if focus else []), *(['--more'] if req.get('more') else []))
    company = (ctx.get('job') or {}).get('company')
    tmp = home_dir() / 'studio' / f'iq-{tid}.json'
    tmp.parent.mkdir(parents=True, exist_ok=True)
    notes, warns = [], []
    if req.get('brief') or req.get('refresh_brief') or req.get('brief_only'):
        b = interview_demo.brief(company, social=False)   # social links are only accepted on their real domains: demo data skips them
        for attempt in range(2):
            tmp.write_text(json.dumps(b))
            r = jhj('interview-brief-save', jid, '@' + str(tmp), '--refresh')
            if r.get('ok') or attempt:
                break
            b['talking_points'] = []   # a talking point failed the truth check: drop them rather than invent
        notes.append(f"company brief {r.get('status', 'not saved')}" if r.get('ok') else 'company brief not saved')
        warns += r.get('errors', []) if not r.get('ok') else []
    if not req.get('brief_only'):
        have = [q['question'] for q in ctx.get('existing_questions') or []] if not req.get('regenerate') else []
        items = interview_demo.items(have, count, focus)
        r = {}
        for attempt in range(4):
            tmp.write_text(json.dumps(items))
            r = jhj('interview-questions-save', jid, '@' + str(tmp), '--task', str(tid), *(['--focus', focus] if focus else []),
                    *(['--replace'] if req.get('regenerate') else []))
            if r.get('ok') or not items:
                break
            bad = {int(n) - 1 for n in re.findall(r'item (\d+)', ' '.join(r.get('errors') or []))}
            if not bad:
                break
            items = [q for i, q in enumerate(items) if i not in bad]   # drop what failed the truth check, never patch it
        if not r.get('ok'):
            tmp.unlink(missing_ok=True)
            finish({'error': f"questions not saved: {'; '.join((r.get('errors') or [r.get('error') or 'unknown'])[:3])}"})
        notes.insert(0, f"{r.get('added')} likely questions with suggested answers")
        warns += r.get('warnings') or []
    tmp.unlink(missing_ok=True)
    finish({'job_id': jid, 'notes': 'Saved ' + ', and '.join(notes) + '. Nothing was invented: gaps are flagged.', 'warnings': warns[:5]})

if kind == 'interview_prep':
    jid = req.get('job_id')
    ctx = jhj('interview-prep', jid, '--context')
    j = ctx.get('job') or {}
    title, company = j.get('title') or 'the role', j.get('company') or 'the company'
    md = f'''# Interview prep: {title} at {company}

## Company brief
- {company} is hiring for {title} (from the job description).
- Size, funding and products beyond the posting: unknown.

## The role
- Own discovery, the roadmap and the backlog for one product line.
- Define KPIs and run A/B tests.

## How your experience maps to the requirements
| Requirement | Your evidence | Gap / how to address |
|---|---|---|
| Roadmap ownership | Owned the roadmap and backlog [northwind.wallet.roadmap] | None |
| Experimentation | Checkout A/B tests [contoso.conversion] | None |

## Likely questions
- Behavioral: a launch that did not go to plan. Use the onboarding story.
- Salary and notice: [your expected range]; notice as you answered on the form.

## Tell me about yourself
Senior product manager at Northwind Digital. Introduced an LLM support assistant that resolved 35% of chats without an agent.

## STAR stories
### Support assistant [northwind.ai.bot]
- **Situation:** Support queues were growing.
- **Task:** Bring an LLM assistant to customers safely.
- **Action:** Introduced an LLM support assistant with quality reviews before each update.
- **Result:** Resolved 35% of chats without an agent.

## Questions to ask them
- What would success look like in the first six months?

## 30-60-90 day outline
- 30: meet the team and agree the KPIs.
- 60: ship one improvement behind an A/B test.
- 90: present a roadmap for the next two quarters.

## Logistics checklist
- [ ] Time and time zone confirmed
- [ ] Resume version they have is open
'''
    Path(ctx.get('write_to') or (home_dir() / 'prep.md')).write_text(md)
    r = jhj('interview-save', jid)
    if not r.get('ok'):
        finish({'error': f"prep pack check failed: {r.get('errors') or r.get('error')}"})
    finish({'job_id': jid, 'prep_url': r.get('html_url'), 'notes': 'Prep pack ready: a STAR story from your facts, likely questions and a 30-60-90 outline.',
            'warnings': r.get('warnings') or []})

if kind == 'outreach':
    jid = req.get('job_id')
    ctx = jhj('warm-paths', jid)
    company = (ctx.get('job') or {}).get('company') or ctx.get('company') or 'the company'
    rows = [{'name': s.get('label'), 'relation': s.get('relation') or 'other', 'profile_url': s.get('url'),
             'note': 'People search to open yourself in your own browser.'} for s in (ctx.get('searches') or [])[:3]]
    if not rows:
        finish({'error': 'no people searches could be built from facts.yaml'})
    added = jhj('warm-path-add', jid, json.dumps(rows))
    for wid in added.get('ids') or []:
        jh('warm-path-draft', str(wid), '--note', f'Hi, I am exploring a product role at {company} and would value a short chat about the team.')
    finish({'job_id': jid, 'warm_paths': len(rows), 'notes': 'Saved who to look for, with search links and a draft note. You send every message yourself.',
            'warnings': []})

if kind == 'profile_align':
    import datetime as _dt
    hm = Path(os.environ.get('JOB_HUNT_HOME', '.'))
    out = hm / 'studio' / 'profile_align' / f'{_dt.date.today().isoformat()}.md'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text('# Profile alignment (demo)\n\n'
                   '1. Headline says "Product Manager"; your resumes say "Senior Product Manager, Payments and AI". Use the resume title.\n'
                   '2. About does not mention the wallet launch (facts.yaml: northwind.wallet). Add one line on it.\n'
                   '3. Dates for Northwind differ by one month (Mar vs Apr 2021). Check which is right.\n\n'
                   'Nothing was changed on LinkedIn. Copy what you agree with.\n')
    finish({'notes': 'Found 3 differences between your LinkedIn profile and your resumes. Nothing was changed for you.',
            'path': str(out.relative_to(hm)), 'mismatches': 3, 'linkedin_read': True, 'warnings': []})

home = Path(os.environ.get('JOB_HUNT_HOME', '.'))
db = sqlite3.connect(home / 'data' / 'jobs.db')
want = {'tailor': 'tailored', 'improve': 'improved', 'role': 'role'}.get(kind)
row = (db.execute('SELECT id, job_id FROM resumes WHERE kind=? AND template=? ORDER BY id DESC LIMIT 1', (want, tpl)).fetchone()
       or db.execute('SELECT id, job_id FROM resumes WHERE kind=? ORDER BY id DESC LIMIT 1', (want,)).fetchone()
       or db.execute('SELECT id, job_id FROM resumes ORDER BY id DESC LIMIT 1').fetchone())
rid = req.get('resume_id') if kind == 'ats' else (row[0] if row else None)

before, after = random.randint(52, 63), random.randint(78, 89)
terms = [{'tier': 'required', 'term': t, 'status': s} for t, s in
         [('product strategy', 'present'), ('roadmap', 'present'), ('A/B testing', 'present'), ('KPIs', 'synonym'),
          ('LLMs', 'present'), ('Agile', 'present'), ('stakeholder management', 'present'), ('SQL', 'present'),
          ('credit risk', 'gap'), ('regulatory reporting', 'gap')]] + \
        [{'tier': 'preferred', 'term': t, 'status': s} for t, s in
         [('Arabic', 'present'), ('fintech', 'present'), ('APIs', 'present'), ('Looker', 'gap'), ('Kubernetes', 'gap')]]
gaps = [t['term'] for t in terms if t['status'] == 'gap']
if kind == 'ats':
    res = {'ats': {'score': before + 8, 'required_pct': 80, 'preferred_pct': 60, 'gaps': gaps, 'terms': terms,
                   'parse_checks': {'name_readable': True, 'email_readable': True, 'phone_readable': True,
                                    'headings_present': True, 'no_garbled_glyphs': True, 'enough_text': True}},
           'notes': 'Add "KPIs" in its exact wording where your facts already describe the metrics you owned. '
                    'Credit risk and regulatory reporting are not in your facts; leave them out.'}
    if rid:
        res['resume_id'] = rid
else:
    res = {'resume_id': rid, 'notes': 'Led with the payments launch and the LLM support assistant, moved delivery bullets down. '
                                      'Credit risk is a real gap in your facts, so the resume does not claim it.',
           'warnings': ['The job asks for regulatory reporting; nothing in facts.yaml covers it.'] if kind == 'tailor' else []}
    if kind == 'tailor':
        res['ats'] = {'score': after, 'before': before, 'gaps': gaps, 'terms': terms}
        if row and row[1]:
            res['job_id'] = row[1]   # a real tailor run adds the pasted job to the tracker; the demo reuses a seeded one
jh('task-result', tid, json.dumps(res))
step('Wrapping up', .4)
print(json.dumps({'type': 'result', 'subtype': 'success', 'is_error': False, 'result': res.get('notes', 'done'),
                  'duration_ms': 15000, 'num_turns': 9}), flush=True)
