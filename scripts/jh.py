"""job-hunt CLI. Every command prints JSON. Data lives in the user's home folder (see paths.py), never in the plugin.

Setup
  jh.py init <folder>                  create/point to the private data folder, copy templates
  jh.py where                          show the data folder and which files exist
  jh.py doctor                         check dependencies and config
  jh.py setup-status                   the setup checklist (what is done, what is next)
  jh.py mark <check> <ok|missing|skipped> [note]   record chrome / login.<platform> / schedule checks
  jh.py validate-facts                 structure + every base variant passes the truth check
  jh.py build-variants [name]          render base resume PDFs into <home>/resumes/
Pipeline
  jh.py add <file.json|->              add found jobs (list, or {"jobs":[...]}); hard filters run
  jh.py collect-remote [days]          public remote boards (Remotive, RemoteOK, Himalayas, We Work Remotely)
  jh.py next-to-score [n]              jobs waiting for a fit score (with descriptions)
  jh.py score <id> <fit> <family> <variant> '<reasons json>'
  jh.py shortlist                      shortlisted jobs waiting for tailoring
  jh.py bank                           everything a tailoring spec may use (from facts.yaml)
  jh.py check <spec.json>              truth check only
  jh.py tailor <id> <spec.json>        truth check + render PDF
  jh.py ats <id> <keywords.json>       ATS score: base variant (before) vs tailored (after)
  jh.py queue                          tailored jobs ready to apply, best first, within today's caps
  jh.py gate <id>                      final checks before submit; marks 'applying'
  jh.py applied <id> '<evidence>' [screenshot]
  jh.py status <id> <status> [reason]  needs_you | skipped | failed | closed | ...
  jh.py outcome <id> <outcome>         received | rejected | interview | assessment | offer | no_response
  jh.py question <id> '<question>' '<answer>' <bank|learned|drafted|needs_you>
  jh.py show <id> / stats / run-start <kind> / run-end <run_id> '<stats json>' ['note']
  jh.py dashboard [port]               serve the dashboard on 127.0.0.1 (default 8787)
"""
import json, re, shutil, sys, importlib, subprocess
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths  # noqa: E402


def out(x, code=0):
    print(json.dumps(x, ensure_ascii=False, indent=1, default=str))
    if code:
        sys.exit(code)


def _db():
    import db
    return db


def cmd_add(jobs):
    import db, rules
    if isinstance(jobs, dict):
        jobs = jobs.get('jobs', [])
    prof = rules.profile()
    res = {'added': 0, 'already_known': 0, 'duplicate': 0, 'filtered_out': 0, 'to_score': 0, 'errors': []}
    with db.connect() as c:
        for j in jobs:
            try:
                jid, created = db.upsert_job(c, j)
            except ValueError as ex:
                res['errors'].append(str(ex)); continue
            if not created:
                res['already_known'] += 1; continue
            res['added'] += 1
            row = db.get(c, jid)
            if row['status'] == 'duplicate':
                res['duplicate'] += 1; continue
            why = rules.hard_filter(row, prof, c)
            if why:
                db.set_fields(c, jid, status='filtered_out', status_reason=why); res['filtered_out'] += 1
            else:
                res['to_score'] += 1
    return res


def base_pdf(variant, build=True):
    import facts, render
    b = facts.Bank()
    m = b.resolve({'base': variant})
    p = paths.resumes_dir() / f"{m['file']}.pdf"
    if not p.exists() and build:
        p.parent.mkdir(parents=True, exist_ok=True)
        render.render(m, p, paths.home())
    return p


def doctor():
    res = {'python': sys.version.split()[0], 'home': str(paths.home()), 'ok': True, 'problems': []}
    def bad(msg):
        res['ok'] = False; res['problems'].append(msg)
    if sys.version_info < (3, 9):
        bad('Python 3.9+ required')
    for mod in ('yaml', 'playwright'):
        try:
            importlib.import_module(mod)
        except ImportError:
            bad(f'missing Python package {mod}: pip install {"pyyaml" if mod == "yaml" else "playwright"}')
    for tool in ('pdftotext', 'pdfinfo'):
        if not shutil.which(tool):
            bad(f'missing {tool}: install poppler (macOS: brew install poppler; Debian/Ubuntu: apt install poppler-utils)')
    h = paths.home()
    for f in ('facts.yaml', 'profile.yaml', 'answers.yaml'):
        if not (h / f).exists():
            bad(f'{h / f} missing: run /job-hunt:setup')
    if (h / 'facts.yaml').exists():
        import facts
        errs = facts.validate_facts(facts.load())
        if errs:
            bad('facts.yaml: ' + '; '.join(errs[:5]))
        if 'Sample Candidate' in (h / 'facts.yaml').read_text():
            bad('facts.yaml is still the sample: import your resume with /job-hunt:setup')
    if (h / 'answers.yaml').exists():
        n = (h / 'answers.yaml').read_text().count(': ASK')
        if n:
            res['answers_to_fill'] = n
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            try:
                p.chromium.launch(channel='chrome').close(); res['pdf_browser'] = 'chrome'
            except Exception:
                p.chromium.launch().close(); res['pdf_browser'] = 'chromium'
    except Exception as ex:
        bad(f'cannot launch a browser for PDF rendering ({type(ex).__name__}): install Google Chrome or run: python3 -m playwright install chromium')
    return res


def _now():
    import datetime
    return datetime.datetime.now().astimezone().isoformat(timespec='seconds')


def _setup_file():
    return paths.home() / 'data' / 'setup.json'


def _setup_state():
    p = _setup_file()
    return json.loads(p.read_text()) if p.exists() else {}


def setup_status():
    """The setup checklist: what is done, what is next. Re-runnable; /job-hunt:setup walks it top to bottom."""
    h, st = paths.home(), _setup_state()
    items = []

    def add(key, label, ok, detail=None):
        items.append({'key': key, 'label': label, 'state': 'ok' if ok is True else ('skipped' if ok == 'skipped' else 'todo'),
                      **({'detail': detail} if detail else {})})
    d = doctor()
    add('tools', 'Python packages, poppler and a browser for PDFs',
        not [p for p in d['problems'] if 'facts.yaml' not in p and 'missing: run' not in p and 'sample' not in p],
        '; '.join(p for p in d['problems'] if 'facts.yaml' not in p and 'missing: run' not in p and 'sample' not in p) or None)
    add('folder', f'Private data folder ({h})', (h / 'profile.yaml').exists())
    fy = h / 'facts.yaml'
    sample = fy.exists() and 'Sample Candidate' in fy.read_text()
    add('resume', 'Resume imported into facts.yaml', fy.exists() and not sample,
        'still the fictional sample' if sample else None)
    if fy.exists() and not sample:
        import facts
        errs = facts.validate_facts(facts.load())
        add('facts_valid', 'Every base resume passes the truth check', not errs, '; '.join(errs[:3]) or None)
    pf = h / 'profile.yaml'
    add('preferences', 'Locations, roles, salary floors, platforms (profile.yaml)',
        pf.exists() and '# CHANGE' not in pf.read_text(), 'lines marked CHANGE remain' if pf.exists() else None)
    af = h / 'answers.yaml'
    n = af.read_text().count(': ASK') if af.exists() else None
    add('answers', 'Answers for application forms (answers.yaml)', af.exists() and n == 0,
        f'{n} answers still ASK' if n else None)
    rd = paths.resumes_dir()
    add('variants', 'Base resume PDFs built', rd.exists() and any(rd.glob('*.pdf')))
    for k, label in [('chrome', 'Claude in Chrome connected')]:
        s = st.get(k, {}).get('state')
        add(k, label, True if s == 'ok' else ('skipped' if s == 'skipped' else False), st.get(k, {}).get('note'))
    try:
        import rules
        plat = rules.profile().get('platforms') or {}
    except Exception:
        plat = {}
    for name, cfg in plat.items():
        if name == 'remote_boards' or not (cfg or {}).get('enabled'):
            continue
        s = st.get(f'login.{name}', {})
        add(f'login.{name}', f'Signed in to {name}', True if s.get('state') == 'ok' else ('skipped' if s.get('state') == 'skipped' else False),
            s.get('note'))
    s = st.get('schedule', {}).get('state')
    add('schedule', 'Daily run scheduled', True if s == 'ok' else ('skipped' if s == 'skipped' else False))
    todo = [i for i in items if i['state'] == 'todo']
    return {'home': str(h), 'done': len(items) - len(todo), 'total': len(items),
            'next': todo[0]['key'] if todo else None, 'items': items}


def main(a):
    if not a or a[0] in ('-h', '--help', 'help'):
        print(__doc__); return
    cmd, a = a[0], a[1:]

    if cmd == 'init':
        h = paths.set_home(a[0]) if a else paths.home()
        for d in ('data', 'out', 'resumes'):
            (h / d).mkdir(parents=True, exist_ok=True)
        copied = []
        for f in ('facts.yaml', 'profile.yaml', 'answers.yaml'):
            if not (h / f).exists():
                shutil.copy(paths.TEMPLATES / f, h / f); copied.append(f)
        with _db().connect():
            pass
        return out({'home': str(h), 'copied_templates': copied, 'pointer': str(paths.POINTER)})
    if cmd == 'setup-status':
        return out(setup_status())
    if cmd == 'mark':
        # mark <check> <ok|missing|skipped> [note]   e.g. mark chrome ok / mark login.linkedin missing
        st = _setup_state()
        st[a[0]] = {'state': a[1], 'note': a[2] if len(a) > 2 else None, 'at': _now()}
        _setup_file().write_text(json.dumps(st, indent=1))
        return out({'ok': True, a[0]: st[a[0]]})
    if cmd == 'where':
        h = paths.home()
        return out({'home': str(h), **{f: (h / f).exists() for f in ('facts.yaml', 'profile.yaml', 'answers.yaml', 'data/jobs.db')}})
    if cmd == 'doctor':
        r = doctor(); return out(r, 0 if r['ok'] else 1)
    if cmd == 'validate-facts':
        import facts
        errs = facts.validate_facts(facts.load())
        return out({'ok': not errs, 'errors': errs}, 0 if not errs else 1)
    if cmd == 'build-variants':
        import facts, render
        b = facts.Bank()
        names = a or list(b.facts.get('variants') or {})
        res = {}
        paths.resumes_dir().mkdir(parents=True, exist_ok=True)
        for n in names:
            m = b.resolve({'base': n})
            p = paths.resumes_dir() / f"{m['file']}.pdf"
            res[n] = {'pdf': str(p), 'pages': render.render(m, p, paths.home())}
        return out(res)

    import db, rules
    if cmd == 'add':
        data = json.load(sys.stdin if a[0] == '-' else open(a[0]))
        return out(cmd_add(data))
    if cmd == 'collect-remote':
        import collect_remote
        jobs, errors = collect_remote.collect(int(a[0]) if a else 2)
        r = cmd_add(jobs); r['source_errors'] = errors; r['fetched'] = len(jobs)
        return out(r)
    if cmd == 'next-to-score':
        n = int(a[0]) if a else 15
        with db.connect() as c:
            rows = c.execute("SELECT id,platform,title,company,location,work_mode,salary_text,apply_type,url,substr(description,1,6000) AS description "
                             "FROM jobs WHERE status='new' ORDER BY found_at LIMIT ?", (n,)).fetchall()
            left = c.execute("SELECT COUNT(*) FROM jobs WHERE status='new'").fetchone()[0]
        return out({'remaining': left, 'jobs': [dict(r) for r in rows]})
    if cmd == 'score':
        jid, fit, fam, var = a[0], int(a[1]), a[2], a[3]
        reasons = json.loads(a[4]) if len(a) > 4 else {}
        p = rules.profile()['thresholds']
        st = 'shortlisted' if fit >= p['shortlist_fit'] else 'maybe' if fit >= p['maybe_fit'] else 'low_fit'
        with db.connect() as c:
            db.set_fields(c, jid, fit_score=fit, family=fam, variant=var, fit_reasons=reasons, status=st)
        return out({'id': jid, 'status': st})
    if cmd == 'shortlist':
        with db.connect() as c:
            rows = c.execute("SELECT id,platform,title,company,location,fit_score,family,variant,apply_type,url FROM jobs "
                             "WHERE status='shortlisted' ORDER BY fit_score DESC").fetchall()
        return out([dict(r) for r in rows])
    if cmd == 'bank':
        import facts
        return out(facts.Bank().dump())
    if cmd == 'check':
        import facts
        r = facts.Bank().check(json.load(open(a[0])))
        return out(r, 0 if r['ok'] else 1)
    if cmd == 'tailor':
        import facts, render
        jid, spec = a[0], json.load(open(a[1]))
        b = facts.Bank()
        res = b.check(spec)
        d = db.job_dir(jid)
        (d / 'spec.json').write_text(json.dumps(spec, ensure_ascii=False, indent=1))
        (d / 'truthcheck.json').write_text(json.dumps(res, ensure_ascii=False, indent=1))
        if not res['ok']:
            return out({'ok': False, **res}, 1)
        m = b.resolve(spec)
        pdf = d / (re.sub(r'\W+', '-', m['name']).strip('-') + '-Resume.pdf')
        n = render.render(m, pdf, paths.home())
        (d / 'resume.txt').write_text(render.pdf_text(pdf))
        with db.connect() as c:
            db.set_fields(c, jid, resume_path=str(pdf.relative_to(paths.home())), status='tailored',
                          **({'variant': spec['base']} if spec.get('base') else {}))
            db.event(c, jid, 'tailored', {'pages': n, 'warnings': res['warnings']})
        return out({'ok': True, 'pdf': str(pdf), 'pages': n, 'over_page_limit': n > m['max_pages'], 'warnings': res['warnings']})
    if cmd == 'ats':
        import ats, facts
        jid, kw = a[0], json.load(open(a[1]))
        F = facts.load()
        with db.connect() as c:
            j = db.get(c, jid)
        d = db.job_dir(jid)
        (d / 'keywords.json').write_text(json.dumps(kw, ensure_ascii=False, indent=1))
        variant = j['variant'] or next(iter(F.get('variants') or {}), None)
        before = ats.score_pdf(base_pdf(variant), kw, F) if variant else None
        after = ats.score_pdf(paths.home() / j['resume_path'], kw, F) if j['resume_path'] else None
        (d / 'ats.json').write_text(json.dumps({'before': before, 'after': after}, ensure_ascii=False, indent=1))
        with db.connect() as c:
            db.set_fields(c, jid, ats_before=before['score'] if before else None, ats_after=after['score'] if after else None)
        main_r = after or before or {}
        return out({'before': before and before['score'], 'after': after and after['score'],
                    'gaps': main_r.get('gaps'), 'parse_checks': main_r.get('parse_checks')})
    if cmd == 'queue':
        p = rules.profile()
        with db.connect() as c:
            total, per = rules.today_counts(c)
            rows = c.execute("SELECT id,platform,title,company,fit_score,ats_after,apply_type,apply_url,url,resume_path,family "
                             "FROM jobs WHERE status IN ('tailored','queued') ORDER BY fit_score DESC").fetchall()
        prio = {f['key']: f.get('priority', 5) for f in p.get('role_families') or []}
        rows = sorted((dict(r) for r in rows), key=lambda r: (-(r['fit_score'] or 0) + 3 * prio.get(r['family'], 5)))
        return out({'applied_today': total, 'per_platform_today': per, 'cap_left': p['caps']['per_day_total'] - total,
                    'home': str(paths.home()), 'jobs': rows})
    if cmd == 'gate':
        with db.connect() as c:
            ok, why = rules.gate(c, a[0])
        return out({'ok': ok, 'reasons': why})
    if cmd == 'applied':
        with db.connect() as c:
            j = db.get(c, a[0])
            if j['status'] != 'applying':
                return out({'ok': False, 'error': f"status is {j['status']}; run gate first"}, 1)
            db.set_fields(c, a[0], status='applied', applied_at=db.now(), evidence=a[1],
                          screenshot=a[2] if len(a) > 2 else None, outcome='no_response')
        return out({'ok': True})
    if cmd == 'status':
        with db.connect() as c:
            db.set_fields(c, a[0], status=a[1], status_reason=a[2] if len(a) > 2 else None)
        return out({'ok': True})
    if cmd == 'outcome':
        with db.connect() as c:
            db.set_fields(c, a[0], outcome=a[1], outcome_at=db.now())
        return out({'ok': True})
    if cmd == 'question':
        with db.connect() as c:
            j = db.get(c, a[0])
            c.execute('INSERT INTO questions(job_id,platform,question,answer,source,ts) VALUES(?,?,?,?,?,?)',
                      (a[0], j['platform'], a[1], a[2], a[3], db.now()))
        return out({'ok': True})
    if cmd == 'show':
        with db.connect() as c:
            j = db.get(c, a[0])
            j['events'] = [dict(r) for r in c.execute('SELECT ts,kind,detail FROM events WHERE job_id=? ORDER BY id', (a[0],))]
        return out(j)
    if cmd == 'stats':
        import stats
        return out(stats.stats())
    if cmd == 'run-start':
        with db.connect() as c:
            cur = c.execute('INSERT INTO runs(kind,started) VALUES(?,?)', (a[0], db.now()))
        return out({'run_id': cur.lastrowid})
    if cmd == 'run-end':
        with db.connect() as c:
            c.execute('UPDATE runs SET finished=?, stats=?, note=? WHERE id=?',
                      (db.now(), a[1] if len(a) > 1 else None, a[2] if len(a) > 2 else None, int(a[0])))
        return out({'ok': True})
    if cmd == 'dashboard':
        server = Path(__file__).resolve().parent / 'dashboard' / 'server.py'
        port = a[0] if a else '8787'
        return subprocess.call([sys.executable, str(server), port])
    out({'error': f'unknown command {cmd}'}, 2)


if __name__ == '__main__':
    main(sys.argv[1:])
