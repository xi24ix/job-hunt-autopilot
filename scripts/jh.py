"""job-hunt CLI. Every command prints JSON. Data lives in the user's home folder (see paths.py), never in the plugin.

Setup
  jh.py init <folder>                  create/point to the private data folder, copy templates
  jh.py where                          show the data folder and which files exist
  jh.py doctor                         check dependencies and config
  jh.py setup-status                   the setup checklist (what is done, what is next)
  jh.py mark <check> <ok|missing|skipped> [note]   record chrome / login.<platform> / schedule checks
  jh.py validate-facts                 structure + every base variant passes the truth check
  jh.py build-variants [name] [--template T]   render base resume PDFs into <home>/resumes/
Resume Studio
  jh.py make-resume <improved|role|base> <spec.json> [--name N] [--task T]   truth check + render + record
  jh.py rerender <resume_id> <template>        same content in another design
  jh.py ats-file <pdf> <keywords.json> [--resume R]
  jh.py resumes                                list produced resumes
  jh.py index-resumes                          record PDFs made before the resumes table existed
  jh.py task-step <task_id> '<progress line>'  /  task-result <task_id> '<json>'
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
  jh.py gate <id> --approved           final checks before submit (--approved: the user said yes to this job in this chat)
                                       marks 'applying'; always refused in unattended runs
  jh.py applied <id> '<evidence>' [screenshot]   |   applied <id> --by-user ['note']   (the user sent it themselves)
  jh.py status <id> <status> [reason]  needs_you | skipped | failed | closed | ...
  jh.py outcome <id> <outcome>         received | rejected | interview | assessment | offer | no_response
  jh.py question <id> '<question>' '<answer>' <bank|learned|drafted|needs_you> [--options '[..]'] [--type select]
  jh.py answer-lookup '<question>' [--options '[..]'] [--job <id>]   saved answer for this or a reworded question
  jh.py questions                      open questions, grouped by meaning, with the jobs waiting on each
  jh.py answer <question_id> '<answer>'               save the user's answer; unblocks waiting jobs
  jh.py answers-todo                   answers.yaml fields still ASK (+ where filled ones came from)
  jh.py set-answer <key> '<value>' --source S [--evidence E]     fill a field (clear facts only)
  jh.py suggest-answer <key> '<question>' '<value>' --source S [--evidence E] [--options '[..]']   for the user to confirm
  jh.py show <id> / stats / run-start <kind> / run-end <run_id> '<stats json>' ['note']
  jh.py dashboard [port]               serve the dashboard on 127.0.0.1 (default 8787)
"""
import json, os, re, shutil, sys, importlib.util, subprocess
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
    from features import lookback
    if isinstance(jobs, dict):               # {"jobs": [...]} or one job
        jobs = jobs['jobs'] if 'jobs' in jobs else [jobs]
    prof = rules.profile()
    res = {'added': 0, 'already_known': 0, 'duplicate': 0, 'filtered_out': 0, 'to_score': 0, 'errors': []}
    why_not, seen = {}, []
    with db.connect() as c:
        for j in jobs:
            try:
                if not isinstance(j, dict):
                    raise ValueError(f'not a job object: {str(j)[:80]}')
                jid, created = db.upsert_job(c, j)
            except ValueError as ex:
                res['errors'].append(str(ex)); continue
            if not created:
                res['already_known'] += 1
                seen.append({'id': jid, 'already_known': True, 'status': db.get(c, jid)['status']}); continue
            res['added'] += 1
            back = lookback.window(c, j['platform'], prof)
            if back > 1:
                db.set_fields(c, jid, lookback_days=back)
            row = db.get(c, jid)
            if row['status'] != 'duplicate':
                why = rules.hard_filter(row, prof, c)
                if why and row.get('source') == 'manual':      # the user chose this job: tell them, don't drop it
                    res.setdefault('notes', []).append({'id': jid, 'note': why})
                elif why:
                    db.set_fields(c, jid, status='filtered_out', status_reason=why)
            for k, v in _hooks('after_add', c, jid, prof).items():   # e.g. job_quality: scam, eligibility, cross-board dupes
                if k == 'hook_errors':
                    res.setdefault('hook_errors', []).extend(v)
            row = db.get(c, jid)
            st = row['status']
            res[st if st in ('duplicate', 'filtered_out') else 'to_score'] += 1
            if st == 'filtered_out':
                g = rules.reason_group(row['status_reason'])
                why_not[g] = why_not.get(g, 0) + 1
            seen.append({'id': jid, 'status': st, **({'reason': row['status_reason']} if row['status_reason'] else {})})
    if why_not:
        res['filtered_reasons'] = dict(sorted(why_not.items(), key=lambda x: -x[1]))
    if len(seen) <= 5:
        res['jobs'] = seen
    return res


def _load_json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def _long(pages, m):
    """Warning for a resume that does not fit its page limit even in the tightest layout."""
    n = m.get('max_pages') or 2
    return [f'{pages} pages, over the limit of {n}: leave out older or weaker bullets'] if pages > n else []


def base_pdf(variant, build=True):
    import facts, render
    b = facts.Bank()
    m = b.resolve({'base': variant})
    p = paths.resumes_dir() / f"{m['file']}.pdf"
    if not p.exists() and build:
        p.parent.mkdir(parents=True, exist_ok=True)
        render.render(m, p, paths.home())
    return p


def _pip(*pkgs):
    """The install command that works for the Python running this (its full path: a computer can have several)."""
    import importlib.util, sysconfig
    exe = f'"{sys.executable}"' if ' ' in (sys.executable or '') else sys.executable or 'python3'
    flags = []
    if sys.prefix == sys.base_prefix:
        flags.append('--user')
        if (Path(sysconfig.get_path('stdlib')) / 'EXTERNALLY-MANAGED').exists():   # Homebrew, Debian 12+, Ubuntu 23.04+
            flags.append('--break-system-packages')
    cmd = ' '.join([exe, '-m pip install', *flags, *pkgs])
    if importlib.util.find_spec('pip') is None:
        cmd = ('sudo apt install python3-pip' if shutil.which('apt') else f'{exe} -m ensurepip') + ', then run: ' + cmd
    return cmd


def _poppler_fix():
    if sys.platform == 'darwin':
        return 'brew install poppler' + ('' if shutil.which('brew') else ' (needs Homebrew first: https://brew.sh)')
    if os.name == 'nt':
        return 'winget install -e --id oschwartz10612.Poppler, then restart Claude'
    for tool, cmd in (('apt', 'apt install poppler-utils'), ('dnf', 'dnf install poppler-utils'), ('pacman', 'pacman -S poppler')):
        if shutil.which(tool):
            return f'sudo {cmd}'
    return 'install the package "poppler" or "poppler-utils"'


def _browser_fix():
    exe = f'"{sys.executable}"' if ' ' in (sys.executable or '') else sys.executable or 'python3'
    return f'install Google Chrome (https://www.google.com/chrome/), or run: {exe} -m playwright install chromium'


def tool_problems(res=None):
    """What is missing on this computer, each with the command that fixes it."""
    bad = []
    if sys.version_info < (3, 9):
        bad.append(f'Python 3.9 or newer is needed (this is {sys.version.split()[0]}): https://www.python.org/downloads/')
    have = {}
    for mod in ('yaml', 'playwright'):
        try:
            importlib.import_module(mod); have[mod] = True
        except ImportError:
            have[mod] = False
    miss = [pkg for mod, pkg in (('yaml', 'pyyaml'), ('playwright', 'playwright')) if not have[mod]]
    if miss:
        bad.append(f'Python package{"s" * (len(miss) > 1)} {" and ".join(miss)} not installed. Run: {_pip(*miss)}')
    if not all(shutil.which(x) for x in ('pdftotext', 'pdfinfo')):
        bad.append(f'Poppler (reads PDF files) is not installed. Run: {_poppler_fix()}')
    if have['playwright']:   # without the package there is nothing to test a browser with yet
        try:
            from playwright.sync_api import sync_playwright
            import render
            with sync_playwright() as p:
                b, found = render.launch_browser(p)
                b.close()
            if res is not None:
                res['pdf_browser'] = found
        except Exception:
            bad.append(f'No browser for making PDFs: {_browser_fix()}')
    return bad


def _walk_values(x):
    if isinstance(x, dict):
        x = list(x.values())
    if isinstance(x, (list, tuple)):
        return [s for v in x for s in _walk_values(v)]
    return [x]


def _load_yaml(name):
    """(data, None) or (None, plain sentence about what is wrong with the file)."""
    import yamledit
    p = paths.f(name)
    if not p.exists():
        return None, f'{name} is missing from {paths.home()}: run /job-hunt:setup (it adds a blank one and keeps your other files)'
    why = yamledit.problem(p)
    if why:
        return None, why
    import yaml
    return yaml.safe_load(yamledit.read(p)), None


def _is_sample(F):
    return 'Sample Candidate' in str(((F or {}).get('person') or {}).get('name') if isinstance((F or {}).get('person'), dict) else '')


SAMPLE_LEFT = ('sample.candidate@', 'sample-candidate', 'Sample University')   # from templates/facts.yaml


def facts_problems(F):
    """Plain problems in facts.yaml: its layout first (a wrong layout would crash the truth check), then the truth check."""
    import facts
    try:
        F = facts.normalize(F)   # the resume builder accepts plain contact lines, bullet lists and so on; so must this
    except Exception:
        pass                     # too broken to tidy up: the checks below say where
    errs = []

    def need(ok, msg):
        if not ok:
            errs.append(msg)
        return ok
    if need(isinstance(F.get('person'), dict), 'person: needs a name and contact lines'):
        ct = F['person'].get('contact')
        need(ct is None or isinstance(ct, list) and all(isinstance(x, dict) and x.get('text') for x in ct),
             'person.contact: write each line as "- text: ..." (url is optional)')
    if need(isinstance(F.get('jobs'), list), 'jobs: needs a list of roles (write "jobs: []" if you have none yet)'):
        for n, j in enumerate(F['jobs'], 1):
            if not need(isinstance(j, dict) and j.get('id'), f'job {n}: needs an id, a short lowercase name'):
                continue
            for where, x in [(f'job {j["id"]}', j)] + [(f'job {j["id"]}, group {n2}', g) for n2, g in enumerate(j.get('groups') or [], 1)]:
                if x is not j and not need(isinstance(x, dict) and x.get('id') and x.get('head'), f'{where}: needs an id and a head'):
                    continue
                b = x.get('bullets')
                need(b is None or isinstance(b, dict) and all(isinstance(v, str) for v in b.values()),
                     f'{where}: write each bullet as "short_key: text"')
    sk = F.get('skills')
    need(sk is None or isinstance(sk, dict) and all(isinstance(g, dict) and g.get('name') for g in sk.values()),
         'skills: needs groups, each with a name and items')
    va = F.get('variants')
    need(va is None or isinstance(va, dict) and all(isinstance(v, dict) for v in va.values()),
         'variants: needs named base resumes, each with its own settings')
    need(all(isinstance(d, dict) and d.get('degree') for d in F.get('education') or []), 'education: each entry needs a degree')
    if not errs:
        try:
            errs = facts.validate_facts(F)
        except Exception as ex:
            errs = [f'could not be checked ({type(ex).__name__}: {ex}); compare its layout with templates/facts.yaml in the plugin']
    if not _is_sample(F):
        left = sorted({s for v in _walk_values(F) for s in SAMPLE_LEFT if s in str(v)})
        if left:
            errs.append(f'still contains text from the fictional sample ({", ".join(left)}): replace or remove it')
    return errs


def facts_items(group):
    import facts
    return facts.split_items(group.get('items'))


def config_state():
    """What is in the three config files: {'facts': data|None, ..., 'problems': {'facts': [...], 'profile': [...], 'answers': [...]}}."""
    st = {'problems': {'facts': [], 'profile': [], 'answers': []}, 'sample': False}
    for k in ('facts', 'profile', 'answers'):
        st[k], why = _load_yaml(f'{k}.yaml')
        if why:
            st['problems'][k].append(why)
    if st['facts'] is not None:
        st['sample'] = _is_sample(st['facts'])
        st['problems']['facts'] += [f'facts.yaml: {x}' for x in facts_problems(st['facts'])]
    if st['profile'] is not None:
        from features import settings
        known = list((st['facts'] or {}).get('variants') or {}) if not st['sample'] and not st['problems']['facts'] else None
        try:
            st['problems']['profile'] += settings.check_profile(st['profile'], known)
        except Exception as ex:
            st['problems']['profile'].append(f'profile.yaml could not be checked ({type(ex).__name__}: {ex}); compare its layout '
                                             'with templates/profile.yaml in the plugin')
    st['ask'] = sum(1 for v in _walk_values(st['answers']) if v == 'ASK') if st['answers'] is not None else None
    return st


def doctor():
    res = {'python': sys.version.split()[0], 'home': str(paths.home()), 'ok': True, 'problems': []}
    res['problems'] += tool_problems(res)
    why = paths.home_problem()
    if why:
        res['problems'].append(why)
    elif importlib.util.find_spec('yaml'):
        st = config_state()
        if st['sample']:
            res['problems'].append('facts.yaml is still the fictional sample: import your resume with /job-hunt:setup')
        for k in ('facts', 'profile', 'answers'):
            res['problems'] += st['problems'][k][:5]
        if st['ask']:
            res['answers_to_fill'] = st['ask']
    res['ok'] = not res['problems']
    return res


def _now():
    import datetime
    return datetime.datetime.now().astimezone().isoformat(timespec='seconds')


def _setup_file():
    return paths.home() / 'data' / 'setup.json'


def _setup_state():
    try:
        st = json.loads(_setup_file().read_text(encoding='utf-8'))
        return st if isinstance(st, dict) else {}
    except (OSError, ValueError):   # missing or damaged: the checks run again, nothing else is lost
        return {}


MARKS = ('ok', 'missing', 'skipped')
MARKABLE = ('preferences', 'answers', 'variants', 'claude_login', 'chrome', 'schedule')   # plus login.<platform>


def mark(a):
    """mark <check> <ok|missing|skipped> [note]: record what cannot be checked from here, or what the user decided to skip."""
    usage = f'usage: mark <{"|".join(MARKABLE)}|login.<platform>> <{"|".join(MARKS)}> [note]'
    if len(a) < 2:
        return {'ok': False, 'error': usage}, 1
    key, state = a[0], a[1]
    if state not in MARKS:
        return {'ok': False, 'error': f'"{state}" is not a state; {usage}'}, 1
    if key not in MARKABLE and not re.fullmatch(r'login\.[a-z0-9_]+', key):
        return {'ok': False, 'error': f'"{key}" cannot be marked (tools, folder, resume and facts_valid are checked each time); {usage}'}, 1
    st = _setup_state()
    st[key] = {'state': state, 'note': a[2] if len(a) > 2 else None, 'at': _now()}
    _setup_file().parent.mkdir(parents=True, exist_ok=True)
    _setup_file().write_text(json.dumps(st, indent=1, ensure_ascii=False), encoding='utf-8')
    return {'ok': True, key: st[key]}, 0


def _variant_files(F):
    """{variant: PDF path} for the base resumes in facts.yaml."""
    name = re.sub(r'\W+', '-', str(((F or {}).get('person') or {}).get('name') or '')).strip('-') + '-Resume'
    return {k: paths.resumes_dir() / f'{(v or {}).get("file") or name}.pdf' for k, v in ((F or {}).get('variants') or {}).items()}


def setup_status():
    """The setup checklist: what is done, what is next. Re-runnable; /job-hunt:setup walks it top to bottom."""
    h, st, gone = paths.home(), _setup_state(), paths.home_problem()
    items = []

    def add(key, label, ok, detail=None):
        """ok: True, or False = to do unless the user marked it (skipped, or ok where the mark is what counts)."""
        m = st.get(key) if isinstance(st.get(key), dict) else {}
        if not ok and (key in MARKABLE or key.startswith('login.')):
            if m.get('state') == 'skipped':
                ok = 'skipped'
            elif m.get('state') == 'ok' and key not in ('variants', 'claude_login'):
                ok = True
        detail = detail or m.get('note')
        items.append({'key': key, 'label': label, 'state': 'ok' if ok is True else ('skipped' if ok == 'skipped' else 'todo'),
                      **({'detail': detail} if detail else {})})
    bad = tool_problems()
    add('tools', 'Python packages, poppler and a browser for PDFs', not bad, '; '.join(bad) or None)
    miss = [f for f in CONFIG if not (h / f).exists()]
    started = not gone and len(miss) < len(CONFIG)
    add('folder', f'Private data folder ({h})', not gone and not miss,
        gone if gone else f'{", ".join(miss)} missing: run init again (it only adds what is missing)' if miss and started else None)
    yaml_ok = importlib.util.find_spec('yaml') is not None
    cfg = config_state() if started and yaml_ok else {'problems': {}, 'sample': False, 'ask': None}
    F, P, prob = cfg.get('facts'), cfg.get('profile'), cfg['problems']
    waits = None if yaml_ok or not started else 'checked once the Python packages are installed'
    add('resume', 'Resume imported into facts.yaml', F is not None and not cfg['sample'],
        waits or ('still the fictional sample' if cfg['sample'] else (prob.get('facts') or [None])[0] if F is None and started else None))
    if F is not None and not cfg['sample']:
        add('facts_valid', 'Every base resume passes the truth check', not prob['facts'], '; '.join(prob['facts'][:3]) or None)
    left = []
    if P is not None:
        import yamledit
        left = yamledit.marked(yamledit.read(h / 'profile.yaml'))
    add('preferences', 'Locations, roles, lowest salary, platforms (profile.yaml)', P is not None and not prob['profile'] and not left,
        waits or '; '.join((prob.get('profile') or [])[:3]) or (f'still example values (marked CHANGE): {", ".join(left)}' if left else None))
    n = cfg['ask']
    add('answers', 'Answers for application forms (answers.yaml)', n == 0,
        waits or (prob.get('answers') or [None])[0] or (f'{n} left blank; you are asked when a form needs one' if n else None))
    files = _variant_files(F) if F is not None and not cfg['sample'] and not prob['facts'] else {}
    unbuilt = [k for k, f in files.items() if not f.exists()]
    stale = [k for k, f in files.items() if f.exists() and f.stat().st_mtime + 2 < (h / 'facts.yaml').stat().st_mtime]
    add('variants', 'Base resume PDFs built', bool(files) and not unbuilt,
        f'not built yet: {", ".join(unbuilt)}' if unbuilt else
        f'facts.yaml changed after these were built, run build-variants again: {", ".join(stale)}' if stale else
        'facts.yaml has no variants yet: add at least one base resume' if F is not None and not cfg['sample'] and not F.get('variants') else None)
    import studio
    au = studio.auth_status()
    add('claude_login', 'Claude Code signed in with your Claude subscription (for Resume Studio)', au['ok'], au['detail'])
    add('chrome', 'Claude in Chrome connected', False)
    no_chrome = items[-1]['state'] == 'skipped'
    try:
        from features.settings import PLATFORM_NAMES
    except ImportError:
        PLATFORM_NAMES = {}
    for name, conf in ((P or {}).get('platforms') or {}).items():
        if name == 'remote_boards' or not (conf or {}).get('enabled'):
            continue
        add(f'login.{name}', f'Signed in to {PLATFORM_NAMES.get(name, name)}', False)
        if no_chrome and items[-1]['state'] == 'todo':
            items[-1].update(state='skipped', detail='needs Claude in Chrome')
    add('schedule', 'Daily run scheduled', False)
    todo = [i for i in items if i['state'] == 'todo']
    return {'home': str(h), 'done': len(items) - len(todo), 'total': len(items),
            'next': 'folder' if gone and paths.configured() else todo[0]['key'] if todo else None, 'items': items}


CONFIG = ('facts.yaml', 'profile.yaml', 'answers.yaml')


def init_home(folder=None):
    """Create (or reuse) the private data folder. The location is remembered only once the folder is ready."""
    h = paths.clean(folder).resolve() if folder else paths.home().resolve()
    notes = []
    if h == paths.PLUGIN_ROOT or paths.PLUGIN_ROOT in h.parents:
        return {'ok': False, 'error': f'{h} is inside the plugin, which is replaced on every update. Choose a folder of your own, e.g. ~/JobHunt'}, 1
    if h.is_file():
        return {'ok': False, 'error': f'{h} is a file, not a folder. Choose a folder, e.g. ~/JobHunt'}, 1
    copied = []
    try:
        ours = any((h / f).exists() for f in CONFIG)
        if h.is_dir() and not ours and (h == Path.home().resolve() or h == Path(h.anchor) or
                                        any(not x.name.startswith('.') for x in h.iterdir())):
            h = h / 'JobHunt'   # e.g. Documents: keep our files apart from everything else in there
            notes.append(f'That folder already holds other files, so your job-hunt data goes into its own folder: {h}')
        for d in ('data', 'out', 'resumes'):
            (h / d).mkdir(parents=True, exist_ok=True)
        for f in CONFIG:
            if not (h / f).exists():
                shutil.copyfile(paths.TEMPLATES / f, h / f); copied.append(f)
    except OSError as ex:
        return {'ok': False, 'error': f'Could not create {h} ({ex.strerror or ex}). If it is on an external drive, check that the drive '
                'is connected and can be written to; otherwise choose a folder in your home folder, e.g. ~/JobHunt. '
                'Your current data folder was not changed.'}, 1
    before = paths.home()
    if folder:
        paths.set_home(h)
        if before.resolve() != h and any((before / f).exists() for f in CONFIG):
            notes.append(f'Your earlier data is still in {before}; to go back to it, run init with that folder')
        if os.environ.get('JOB_HUNT_HOME') and paths.home().resolve() != h:
            notes.append(f'The JOB_HUNT_HOME setting on this computer points to {paths.home()} and wins over this choice; remove it to use {h}')
    if paths.home().resolve() == h:
        with _db().connect():
            pass
    return {'ok': True, 'home': str(h), 'copied_templates': copied, 'pointer': str(paths.POINTER), **({'notes': notes} if notes else {})}, 0


def _opts(a):
    """Split ['x', '--template', 'modern'] into (['x'], {'template': 'modern'})."""
    args, opt, i = [], {}, 0
    while i < len(a):
        if a[i].startswith('--'):
            opt[a[i][2:]] = a[i + 1] if i + 1 < len(a) else ''; i += 2
        else:
            args.append(a[i]); i += 1
    return args, opt


def _register(c, *, kind, name, title, template, spec, pdf, pages, **kw):
    """Record a produced PDF in the resumes table (replacing an older row for the same file)."""
    import db
    rel = str(Path(pdf).resolve().relative_to(paths.home().resolve()))
    c.execute('DELETE FROM resumes WHERE pdf_path=?', (rel,))
    return db.add_resume(c, kind=kind, name=name, title=title, template=template, spec=spec, pdf_path=rel, pages=pages, **kw)


def _studio_dir(sub):
    d = paths.home() / 'studio' / sub
    d.mkdir(parents=True, exist_ok=True)
    return d


def _hooks(name, *args):
    """Call <name>(*args) on every feature module that has it (after_gate, after_applied, queue_info); merge results.
    A failing hook never undoes the core step: its error is reported under hook_errors."""
    import features
    res = {}
    for m in features.modules():
        if (fn := getattr(m, name, None)):
            try:
                res.update(fn(*args) or {})
            except Exception as ex:
                res.setdefault('hook_errors', []).append(f'{m.__name__}.{name}: {type(ex).__name__}: {ex}')
    return res


def _dashboard_home(port):
    """Data folder of the dashboard already running on this port; '' when another program uses it; None when it is free."""
    import socket, urllib.request
    with socket.socket() as s:
        s.settimeout(1)
        if s.connect_ex(('127.0.0.1', port)):
            return None
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/privacy', timeout=10) as r:
            return str(json.load(r).get('home') or '')
    except Exception:
        return ''


def dashboard(a):
    """Start the dashboard, or say where it already runs. Without a port: 8787, or the next free one."""
    if a and not (a[0].isdigit() and 1024 <= int(a[0]) <= 65535):
        return out({'ok': False, 'error': f'"{a[0]}" is not a port; use a number from 1024 to 65535, or leave it out'}, 1)
    for port in [int(a[0])] if a else range(8787, 8797):
        used_by = _dashboard_home(port)
        if used_by is None:
            server = Path(__file__).resolve().parent / 'dashboard' / 'server.py'
            return subprocess.call([sys.executable, str(server), str(port)])
        if used_by and Path(used_by) == paths.home():
            return out({'ok': True, 'already_running': True, 'url': f'http://127.0.0.1:{port}'})
    return out({'ok': False, 'error': f'port {a[0]} is used by another program; leave the number out to use a free one' if a else
                'ports 8787 to 8796 are all in use; give another number, e.g. dashboard 9000'}, 1)


def _usage(cmd):
    lines = [x.strip() for x in __doc__.splitlines() if re.match(rf'jh\.py (?:[\w-]+ .*/ +)?{re.escape(cmd)}(?![\w-])', x.strip())]
    if lines:
        return lines[0]
    try:
        import features
        return f'jh.py {features.commands()[cmd][1]}'
    except (ImportError, KeyError):
        return None


def explain(ex, cmd, args=()):
    """One plain sentence, with the next step, for an error a command did not handle. (message, expected): expected errors
    need no technical details."""
    import sqlite3
    why = paths.home_problem()
    if why:
        return why, True
    if isinstance(ex, ModuleNotFoundError) and ex.name in ('yaml', 'playwright'):
        return tool_problems()[0], True
    if isinstance(ex, FileNotFoundError) and str(ex.filename or '') in ('pdftotext', 'pdfinfo'):
        return f'Poppler (reads PDF files) is not installed. Run: {_poppler_fix()}', True
    if type(ex).__module__.startswith('playwright'):
        return f'The PDF could not be made. If there is no browser for it: {_browser_fix()}. Details: {str(ex).splitlines()[0][:200]}', True
    if importlib.util.find_spec('yaml'):
        import yaml
        broken = [w for w in (_load_yaml(f)[1] for f in CONFIG) if w]
        if broken and (isinstance(ex, (yaml.YAMLError, FileNotFoundError, AttributeError, TypeError, KeyError, UnicodeDecodeError))):
            return ' '.join(broken), True
    if isinstance(ex, IndexError) and _usage(cmd):
        return f'"{cmd}" needs more information. Usage: {_usage(cmd)}', True
    if isinstance(ex, json.JSONDecodeError):
        return f'The JSON given to "{cmd}" is not valid: {ex}', True
    if isinstance(ex, FileNotFoundError):
        return f'File not found: {ex.filename or ex}', True
    if isinstance(ex, PermissionError):
        return (f'No permission for {ex.filename or ex}. Close any program that has it open'
                + ('; on a Mac, also allow Claude under System Settings > Privacy & Security > Files and Folders' if sys.platform == 'darwin' else '')
                + ', then try again.'), True
    if isinstance(ex, sqlite3.OperationalError) and 'locked' in str(ex):
        return 'The job tracker is busy with another run. Wait a minute and try again.', True
    if isinstance(ex, sqlite3.DatabaseError) and ('malformed' in str(ex) or 'not a database' in str(ex)):
        return f'The job tracker file is damaged: {paths.db_path()}. Restore it from a backup or an export (exports/ in the data folder).', True
    if isinstance(ex, KeyError):
        what = str(ex.args[0] if ex.args else ex)
        if importlib.util.find_spec('yaml') and (gaps := [x for x in config_state()['problems']['profile'] if what in x]):
            return gaps[0], True
        return what if ' ' in what else f'Not found: {what}', False
    if isinstance(ex, ValueError):
        return str(ex), True
    return f'{type(ex).__name__}: {ex}', False


def _prepare():
    """Process setup for every computer: UTF-8 everywhere (Windows uses a legacy encoding for files and output by default, which
    breaks names and symbols) and the usual install folders on PATH (apps and scheduled runs start with a short one)."""
    import locale
    if not sys.flags.utf8_mode and locale.getpreferredencoding(False).lower().replace('-', '') != 'utf8' and 'JH_UTF8' not in os.environ:
        env = {**os.environ, 'PYTHONUTF8': '1', 'JH_UTF8': '1'}
        sys.exit(subprocess.call([sys.executable, '-X', 'utf8', *sys.argv], env=env))
    if os.name != 'nt':
        have = os.environ.get('PATH', '').split(os.pathsep)
        more = [d for d in ('/opt/homebrew/bin', '/usr/local/bin', str(Path.home() / '.local' / 'bin')) if d not in have and os.path.isdir(d)]
        os.environ['PATH'] = os.pathsep.join([x for x in have if x] + more)
    other = _python_with_packages()
    if other:
        sys.exit(subprocess.call([other, *sys.argv], env={**os.environ, 'JH_PYTHON': other}))


def _python_with_packages():
    """A computer can have several Pythons, and a different one may answer to `python3` in an app than in a terminal. When this one
    lacks the packages but another has them, return that one, so nobody is asked to install what they already have."""
    import importlib.util
    if 'JH_PYTHON' in os.environ or all(importlib.util.find_spec(m) for m in ('yaml', 'playwright')):
        return None
    tried = {os.path.realpath(sys.executable)}
    for d in os.environ.get('PATH', '').split(os.pathsep):
        for n in ('python.exe',) if os.name == 'nt' else ('python3', 'python3.14', 'python3.13', 'python3.12', 'python3.11', 'python3.10', 'python3.9'):
            exe = os.path.join(d, n)
            if not d or not os.access(exe, os.X_OK) or os.path.realpath(exe) in tried or 'WindowsApps' in d:   # WindowsApps: opens the Store
                continue
            tried.add(os.path.realpath(exe))
            try:
                if subprocess.run([exe, '-c', 'import sys, yaml, playwright; sys.exit(sys.version_info < (3, 9))'],
                                  capture_output=True, timeout=10).returncode == 0:
                    return exe
            except (OSError, subprocess.TimeoutExpired):
                pass
    return None


# ---------- applying: gate, applied, status, outcome, question, answer-lookup, answer ----------

def _c_gate(a):
    import db, rules
    from features import apply_safety
    approved = '--approved' in a
    a = [x for x in a if x != '--approved']
    with db.connect() as c:
        db.get(c, a[0])
        why = apply_safety.submit_refusal(c, approved)
        ok = False
        if not why:
            ok, why = rules.gate(c, a[0])
        extra = _hooks('after_gate', c, a[0]) if ok else {}
    return {'ok': ok, 'reasons': why, **extra}, 0


def _c_applied(a):
    import db
    by_user = '--by-user' in a
    a = [x for x in a if x != '--by-user']
    evidence = (a[1] if len(a) > 1 else '').strip()
    if by_user:
        evidence = 'sent by the user' + (f': {evidence}' if evidence else '')
    with db.connect() as c:
        j = db.get(c, a[0])
        if j['status'] == 'applied':
            return {'ok': False, 'error': f"already recorded as applied on {j['applied_at']}"}, 1
        if j['status'] != 'applying' and not by_user:
            return {'ok': False, 'error': f"status is {j['status']}; run gate first (or --by-user when the user sent it themselves)"}, 1
        if not evidence:
            return {'ok': False, 'error': "give the confirmation text the site showed; without one the job is not 'applied'"}, 1
        db.set_fields(c, a[0], status='applied', applied_at=db.now(), evidence=evidence,
                      screenshot=a[2] if len(a) > 2 else None, outcome='no_response')
        extra = _hooks('after_applied', c, a[0], evidence, a[2] if len(a) > 2 else None)
    return {'ok': True, **extra}, 0


def _c_status(a):
    import db
    if a[1] not in db.STATUSES:
        raise ValueError(f"unknown status {a[1]!r}; use one of {', '.join(s for s in db.STATUSES if s not in ('applied', 'applying'))}")
    if a[1] in ('applied', 'applying'):
        raise ValueError("'applying' is set by gate and 'applied' by the applied command (--by-user when the user sent it themselves)")
    with db.connect() as c:
        if db.get(c, a[0])['status'] == 'applied':
            raise ValueError('this application was already sent; record what happened next with: stage <id> <stage>')
        db.set_fields(c, a[0], status=a[1], status_reason=a[2] if len(a) > 2 else None)
    return {'ok': True}, 0


def _c_outcome(a):
    import db, features
    if a[1] not in db.OUTCOMES:
        raise ValueError(f"unknown outcome {a[1]!r}; use one of {', '.join(db.OUTCOMES)}")
    with db.connect() as c:
        have = db.get(c, a[0])['outcome']
        if a[1] == 'received' and have not in (None, 'no_response', 'received'):   # a late "we got your application" mail
            return {'ok': True, 'unchanged': True, 'outcome': have}, 0
        db.set_fields(c, a[0], outcome=a[1], outcome_at=db.now())
    return {'ok': True, **features.after_outcome(a[0], a[1])}, 0   # after commit: e.g. follow-ups, interview prep task


def _c_question(a):
    # question <job_id> '<question>' '<answer>' <bank|learned|drafted|needs_you> [--options '["Yes","No"]'] [--type select]
    import answers, db
    args, opt = _opts(a)
    jid, q, ans, src = args[0], args[1], args[2], args[3]
    options = json.loads(opt['options']) if opt.get('options') else None
    extra = {}
    with db.connect() as c:
        db.get(c, jid)
        if src == 'needs_you':
            hit = answers.lookup(q, options, c, jid)
            if hit and hit['fits_options']:
                qid = answers.log(c, jid, q, hit['answer'], 'learned', options, opt.get('type'))
                return {'ok': True, 'id': qid, 'already_answered': hit}, 0
            if hit:
                extra = {'saved_answer_not_in_options': hit['answer']}
        qid = answers.log(c, jid, q, ans, src, options, opt.get('type'))
    return {'ok': True, 'id': qid, **extra}, 0


def _c_answer_lookup(a):
    # answer-lookup '<question>' [--options '[...]'] [--job <id>]   saved answer for this (or a reworded) question, or null
    import answers
    args, opt = _opts(a)
    return answers.lookup(args[0], json.loads(opt['options']) if opt.get('options') else None, None, opt.get('job')), 0


def _c_answer(a):
    # answer <question_id> '<answer>'   the user's answer (from chat); saved for all future forms
    import answers, db
    with db.connect() as c:
        if not a[0].isdigit():
            raise ValueError(f'"{a[0]}" is not a question number; "questions" lists them with their id')
        return answers.answer(c, int(a[0]), a[1]), 0


APPLY_CMDS = {'gate': _c_gate, 'applied': _c_applied, 'status': _c_status, 'outcome': _c_outcome, 'question': _c_question,
              'answer-lookup': _c_answer_lookup, 'answer': _c_answer}
APPLY_EXAMPLES = {
    'gate': 'gate linkedin:123 --approved',
    'applied': "applied linkedin:123 'Your application was sent to Contoso' shot.png",
    'status': "status linkedin:123 needs_you 'sign in to Workday'",
    'outcome': 'outcome linkedin:123 interview',
    'question': "question linkedin:123 'Do you need visa sponsorship?' '' needs_you --options '[\"Yes\", \"No\"]' --type radio",
    'answer-lookup': "answer-lookup 'What is your notice period?' --job linkedin:123",
    'answer': "answer 42 '30 days'"}


def _apply_error(ex, cmd, a):
    if isinstance(ex, IndexError):
        how = re.sub(r' {2,}', '  ', _usage(cmd))   # outside the f-string: nested quotes there need Python 3.12
        return f'"{cmd}" needs more information. Usage: {how}. Example: jh.py {APPLY_EXAMPLES[cmd]}'
    if isinstance(ex, KeyError) and len(ex.args) == 1 and ex.args[0] == (a[0] if a else None):
        return f'Not found: {a[0]}. ' + ('"questions" lists the open questions.' if cmd == 'answer' else
                                         '"queue", "shortlist" and "pipeline" list the job ids.')
    return explain(ex, cmd, a)[0]


def main(a):
    if not a or a[0] in ('-h', '--help', 'help'):
        print(__doc__)
        try:
            import features
            fc = features.commands()
        except ImportError:
            fc = {}
            print('More commands are listed once the Python packages are installed (jh.py doctor shows how).')
        if fc:
            print('Features')
            for k, (_, usage) in sorted(fc.items()):
                print(f'  jh.py {usage}')
        return
    cmd, a = a[0], a[1:]

    if cmd == 'init':
        return out(*init_home(a[0] if a else None))
    if cmd == 'setup-status':
        return out(setup_status())
    if cmd == 'where':
        h, why = paths.home(), paths.home_problem()
        return out({'home': str(h), **({'problem': why} if why else {}), **{f: (h / f).exists() for f in (*CONFIG, 'data/jobs.db')}})
    if cmd == 'doctor':
        r = doctor(); return out(r, 0 if r['ok'] else 1)
    why = paths.home_problem()
    if why:   # never recreate a missing folder (unplugged drive) empty
        return out({'ok': False, 'error': why}, 1)
    if cmd == 'mark':
        return out(*mark(a))
    if cmd == 'validate-facts':
        F, why = _load_yaml('facts.yaml')
        if why:
            return out({'ok': False, 'errors': [why]}, 1)
        errs = facts_problems(F)
        if errs:
            return out({'ok': False, 'errors': errs}, 1)
        return out({'ok': True, 'errors': [], **({'note': 'this is still the fictional sample'} if _is_sample(F) else {}),
                    'summary': {'name': F['person'].get('name'),
                                'jobs': [{'title': j.get('title'), 'company': j.get('company'), 'dates': f"{j.get('start')} - {j.get('end')}",
                                          'bullets': len(j.get('bullets') or {}) + sum(len(g.get('bullets') or {}) for g in j.get('groups') or [])}
                                         for j in F['jobs']],
                                'skills': sum(len(facts_items(g)) for g in (F.get('skills') or {}).values()),
                                'variants': list(F.get('variants') or {})}})
    if cmd == 'build-variants':
        import facts, render
        args, opt = _opts(a)
        tpl = opt.get('template', 'classic')
        b = facts.Bank()
        have = list(b.facts.get('variants') or {})
        if not have:
            return out({'ok': False, 'error': 'facts.yaml has no variants (base resumes) yet; add at least one, see templates/facts.yaml'}, 1)
        if any(n not in have for n in args):
            return out({'ok': False, 'error': f'no variant {[n for n in args if n not in have]} in facts.yaml; there are: {", ".join(have)}'}, 1)
        names = args or have
        res = {}
        paths.resumes_dir().mkdir(parents=True, exist_ok=True)
        for n in names:
            spec = {'base': n}
            m = b.resolve(spec)
            p = paths.resumes_dir() / (f"{m['file']}.pdf" if tpl == 'classic' else f"{m['file']}-{tpl}.pdf")
            pages = render.render(m, p, paths.home(), template=tpl)
            with _db().connect() as c:
                rid = _register(c, kind='base', name=n, title=m['title'], template=tpl, spec=spec, pdf=p, pages=pages)
            res[n] = {'pdf': str(p), 'pages': pages, 'resume_id': rid,
                      **({'warnings': w} if (w := _long(pages, m) + b.variant_claims(n)) else {})}
        return out(res)

    import db, rules
    if cmd == 'make-resume':
        # make-resume <improved|role|base> <spec.json> [--name N] [--task T]   truth check + render + register
        import facts, render
        args, opt = _opts(a)
        kind, spec = args[0], _load_json(args[1])
        b = facts.Bank()
        res = b.check(spec)
        if not res['ok']:
            return out({'ok': False, **res}, 1)
        m = b.resolve(spec)
        tpl = spec.get('template') or 'classic'
        stem = re.sub(r'\W+', '-', f"{m['file']}-{tpl}").strip('-')
        pdf = _studio_dir(kind) / f'{stem}.pdf'
        try:
            n = render.render(m, pdf, paths.home(), template=tpl)
        except render.HiddenTextError as ex:
            return out({'ok': False, 'errors': [str(ex)], 'warnings': res['warnings']}, 1)
        with db.connect() as c:
            rid = _register(c, kind=kind, name=opt.get('name') or spec.get('base') or kind, title=m['title'], template=tpl,
                            spec=spec, pdf=pdf, pages=n, task_id=int(opt['task']) if opt.get('task') else None)
        return out({'ok': True, 'resume_id': rid, 'pdf': str(pdf), 'pages': n, 'over_page_limit': n > m['max_pages'],
                    'warnings': _long(n, m) + res['warnings']})
    if cmd == 'rerender':
        # rerender <resume_id> <template>   same content, another design (no Claude needed)
        import facts, render
        with db.connect() as c:
            r = c.execute('SELECT * FROM resumes WHERE id=?', (int(a[0]),)).fetchone()
        if not r:
            return out({'ok': False, 'error': 'no such resume'}, 1)
        if not json.loads(r['spec'] or '{}'):   # only a PDF is known: rebuilding it would print different content
            return out({'ok': False, 'error': 'this resume was made before designs could be changed; make it again to choose a design'}, 1)
        spec = {**json.loads(r['spec']), 'template': a[1]}
        m = facts.Bank().resolve(spec)
        src = paths.home() / r['pdf_path']
        pdf = src.with_name(re.sub(r'-(classic|' + '|'.join(t['key'] for t in render.TEMPLATES) + r')?$', '', src.stem) + f'-{a[1]}.pdf')
        n = render.render(m, pdf, paths.home(), template=a[1])
        with db.connect() as c:
            rid = _register(c, kind=r['kind'], name=r['name'], title=m['title'], template=a[1], spec=spec, pdf=pdf, pages=n,
                            job_id=r['job_id'], job_title=r['job_title'], company=r['company'])
        return out({'ok': True, 'resume_id': rid, 'pdf': str(pdf), 'pages': n, **({'warnings': w} if (w := _long(n, m)) else {})})
    if cmd == 'ats-file':
        # ats-file <pdf> <keywords.json> [--resume R]   score any PDF against keywords
        import ats, facts
        args, opt = _opts(a)
        kw = _load_json(args[1])
        r = ats.score_pdf(args[0], kw, facts.load())
        if opt.get('resume'):
            with db.connect() as c:
                c.execute('UPDATE resumes SET ats_score=?, ats_report=? WHERE id=?', (r['score'], json.dumps({'after': r}), int(opt['resume'])))
        return out(r)
    if cmd == 'index-resumes':
        # record PDFs made before the resumes table existed
        import facts
        n = 0
        with db.connect() as c:
            have = {r[0] for r in c.execute('SELECT pdf_path FROM resumes')}
            for j in c.execute("SELECT id,title,company,resume_path,variant,ats_before,ats_after,updated_at FROM jobs "
                               "WHERE resume_path IS NOT NULL").fetchall():
                if j['resume_path'] in have or not (paths.home() / j['resume_path']).exists():
                    continue
                sp = paths.home() / Path(j['resume_path']).parent / 'spec.json'
                rid = db.add_resume(c, kind='tailored', name=j['variant'] or 'tailored', title=j['title'], template='classic',
                                    spec=sp.read_text() if sp.exists() else None, pdf_path=j['resume_path'], job_id=j['id'],
                                    job_title=j['title'], company=j['company'], ats_score=j['ats_after'], ats_before=j['ats_before'],
                                    created_at=j['updated_at'])
                c.execute('UPDATE jobs SET resume_id=? WHERE id=?', (rid, j['id'])); n += 1
            try:
                b = facts.Bank()
                for name in (b.facts.get('variants') or {}):
                    m = b.resolve({'base': name})
                    rel = f"resumes/{m['file']}.pdf"
                    if rel not in have and (paths.home() / rel).exists():
                        db.add_resume(c, kind='base', name=name, title=m['title'], template='classic', spec={'base': name},
                                      pdf_path=rel); n += 1
            except Exception:
                pass
        return out({'indexed': n})
    if cmd == 'resumes':
        with db.connect() as c:
            rows = c.execute('SELECT id,kind,name,title,template,pdf_path,pages,job_id,job_title,company,ats_score,created_at '
                             'FROM resumes ORDER BY id DESC LIMIT 200').fetchall()
        return out([dict(r) for r in rows])
    if cmd == 'task-step':
        # task-step <task_id> '<progress line shown live on the dashboard>'
        with db.connect() as c:
            row = c.execute('SELECT steps FROM tasks WHERE id=?', (int(a[0]),)).fetchone()
            if not row:
                return out({'ok': False, 'error': 'no such task'}, 1)
            steps = json.loads(row['steps'] or '[]') + [{'ts': db.now(), 'text': a[1][:300]}]
            c.execute('UPDATE tasks SET steps=? WHERE id=?', (json.dumps(steps, ensure_ascii=False), int(a[0])))
            db.event(c, None, 'task', {'task_id': int(a[0]), 'step': a[1][:300]})
        return out({'ok': True})
    if cmd == 'task-result':
        # task-result <task_id> '<json: resume_id, ats, notes, warnings, job_id>'
        res = json.loads(a[1])
        with db.connect() as c:
            c.execute('UPDATE tasks SET result=? WHERE id=?', (json.dumps(res, ensure_ascii=False), int(a[0])))
        return out({'ok': True})
    if cmd == 'add':
        data = json.load(sys.stdin if a[0] == '-' else open(a[0]))
        return out(cmd_add(data))
    if cmd == 'collect-remote':
        import collect_remote
        from features import lookback
        if a:
            days = int(a[0])
        else:                        # these boards are read in one go, so a first search takes the wide window at once
            with db.connect() as c:
                pl = lookback.plan(c, 'remote_boards')
            days = pl.get('widen_to') or max(2, pl['days'])
        jobs, errors = collect_remote.collect(days)
        r = cmd_add(jobs); r['source_errors'] = errors; r['fetched'] = len(jobs); r['days'] = days
        if not errors:
            with db.connect() as c:
                lookback.record(c, 'remote_boards', min(days, lookback.MAX_DAYS), len(jobs))
        return out(r)
    if cmd == 'next-to-score':
        n = int(a[0]) if a else 15
        with db.connect() as c:
            rows = c.execute("SELECT id,platform,title,company,location,work_mode,salary_text,apply_type,url,substr(description,1,6000) AS description "
                             "FROM jobs WHERE status='new' ORDER BY found_at LIMIT ?", (n,)).fetchall()
            left = c.execute("SELECT COUNT(*) FROM jobs WHERE status='new'").fetchone()[0]
        return out({'remaining': left, 'jobs': [dict(r) for r in rows]})
    if cmd == 'score':
        jid, fam, var = a[0], a[2], a[3]
        try:
            fit = round(float(a[1]))
        except ValueError:
            fit = -1
        if not 0 <= fit <= 100:
            raise ValueError(f'The fit score must be a number from 0 to 100, not "{a[1]}".')
        reasons = json.loads(a[4]) if len(a) > 4 else {}
        prof = rules.profile()
        p, warn = prof['thresholds'], []
        fams = [f.get('key') for f in prof.get('role_families') or []]
        if fam not in fams:
            warn.append(f'"{fam}" is not a role family in profile.yaml ({", ".join(map(str, fams))})')
        F = _load_yaml('facts.yaml')[0] or {}
        if F.get('variants') and var not in F['variants']:
            warn.append(f'"{var}" is not a resume variant in facts.yaml ({", ".join(F["variants"])})')
        st = 'shortlisted' if fit >= p['shortlist_fit'] else 'maybe' if fit >= p['maybe_fit'] else 'low_fit'
        with db.connect() as c:
            was = db.get(c, jid)
            # a new score never moves a job back that is being applied to, or a tailored one that still fits
            keep = was['status'] in ('applied', 'applying', 'needs_you') or (was['status'] in ('tailored', 'queued') and st == 'shortlisted')
            if was['status'] == 'filtered_out':
                warn.append(f'this job had been filtered out: {was["status_reason"]}')
            db.set_fields(c, jid, fit_score=fit, family=fam, variant=var, fit_reasons=reasons, **({} if keep else {'status': st}))
        return out({'id': jid, 'status': was['status'] if keep else st, **({'warnings': warn} if warn else {})})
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
        r = facts.Bank().check(_load_json(a[0]))
        return out(r, 0 if r['ok'] else 1)
    if cmd == 'tailor':
        import facts, render
        jid, spec = a[0], _load_json(a[1])
        with db.connect() as c:   # a wrong id stops here, before any file is written
            if not c.execute('SELECT 1 FROM jobs WHERE id=?', (jid,)).fetchone():
                return out({'ok': False, 'error': f'no job {jid}; "jh.py shortlist" lists the jobs waiting for a resume'}, 1)
        b = facts.Bank()
        res = b.check(spec)
        d = db.job_dir(jid)
        (d / 'spec.json').write_text(json.dumps(spec, ensure_ascii=False, indent=1))
        (d / 'truthcheck.json').write_text(json.dumps(res, ensure_ascii=False, indent=1))
        if not res['ok']:
            return out({'ok': False, **res}, 1)
        m = b.resolve(spec)
        tpl = spec.get('template') or 'classic'
        pdf = d / (re.sub(r'\W+', '-', m['name']).strip('-') + '-Resume.pdf')
        try:
            n = render.render(m, pdf, paths.home(), template=tpl)
        except render.HiddenTextError as ex:   # an earlier PDF for this job stays as it was
            return out({'ok': False, 'errors': [str(ex)], 'warnings': res['warnings']}, 1)
        (d / 'resume.txt').write_text(render.pdf_text(pdf))
        with db.connect() as c:
            j = db.get(c, jid)
            rid = _register(c, kind='tailored', name=spec.get('base') or 'tailored', title=m['title'], template=tpl, spec=spec,
                            pdf=pdf, pages=n, job_id=jid, job_title=j['title'], company=j['company'],
                            task_id=int(opt['task']) if (opt := _opts(a[2:])[1]).get('task') else None)
            st = {} if j['status'] in ('applied', 'applying') else {'status': 'tailored'}
            db.set_fields(c, jid, resume_path=str(pdf.relative_to(paths.home())), resume_id=rid, **st,
                          **({'variant': spec['base']} if spec.get('base') else {}))
            db.event(c, jid, 'tailored', {'pages': n, 'warnings': res['warnings'], 'resume_id': rid})
        return out({'ok': True, 'pdf': str(pdf), 'pages': n, 'resume_id': rid, 'over_page_limit': n > m['max_pages'],
                    'warnings': _long(n, m) + res['warnings']})
    if cmd == 'ats':
        import ats, facts
        jid, kw = a[0], _load_json(a[1])
        F = facts.load()
        with db.connect() as c:
            j = db.get(c, jid)
        d = db.job_dir(jid)
        (d / 'keywords.json').write_text(json.dumps(kw, ensure_ascii=False, indent=1))
        have = list(F.get('variants') or {})   # the job's variant may have been renamed or removed since
        variant = j['variant'] if j['variant'] in have else have[0] if have else None
        before = ats.score_pdf(base_pdf(variant), kw, F) if variant else None
        after = ats.score_pdf(paths.home() / j['resume_path'], kw, F) if j['resume_path'] else None
        (d / 'ats.json').write_text(json.dumps({'before': before, 'after': after}, ensure_ascii=False, indent=1))
        with db.connect() as c:
            db.set_fields(c, jid, ats_before=before['score'] if before else None, ats_after=after['score'] if after else None)
            if j.get('resume_id') and after:
                c.execute('UPDATE resumes SET ats_score=?, ats_before=?, ats_report=? WHERE id=?',
                          (after['score'], before and before['score'], json.dumps({'before': before, 'after': after}), j['resume_id']))
        main_r = after or before or {}
        return out({'before': before and before['score'], 'after': after and after['score'],
                    'gaps': main_r.get('gaps'), 'parse_checks': main_r.get('parse_checks')})
    if cmd == 'queue':
        p = rules.profile()
        with db.connect() as c:
            total, per = rules.today_counts(c)
            extra = _hooks('queue_info', c)   # e.g. platform_health
            rows = c.execute("SELECT id,platform,title,company,fit_score,ats_after,apply_type,apply_url,url,resume_path,family "
                             "FROM jobs WHERE status IN ('tailored','queued') AND url LIKE 'http%'").fetchall()
        rows = rules.queue_order(rows, p)   # approved first, then fit + freshness (shared with the dashboard)
        return out({'applied_today': total, 'per_platform_today': per, 'cap_left': max(0, p['caps']['per_day_total'] - total),
                    'home': str(paths.home()), 'jobs': rows, **extra})
    if cmd in APPLY_CMDS:
        try:
            r, code = APPLY_CMDS[cmd](a)
        except (IndexError, KeyError, ValueError) as ex:
            r, code = {'ok': False, 'error': _apply_error(ex, cmd, a)}, 1
        return out(r, code)
    if cmd == 'answers-todo':
        import answers
        why = _load_yaml('answers.yaml')[1]
        if why:   # a broken file would look like "nothing left to answer"
            return out({'ok': False, 'error': why}, 1)
        return out({'todo': answers.todo(), 'sources': answers.sources()})
    if cmd == 'set-answer':
        # set-answer <dotted.key> '<value>' --source resume|linkedin|website|memory|facts|you [--evidence '<quote>']
        import answers
        args, opt = _opts(a)
        return out(answers.set_key(args[0], args[1], opt.get('source'), opt.get('evidence')))
    if cmd == 'suggest-answer':
        # suggest-answer <dotted.key> '<question for the user>' '<likely answer>' --source S [--evidence E] [--options '[..]']
        import answers
        args, opt = _opts(a)
        with db.connect() as c:
            qid = answers.suggest(c, args[0], args[1], args[2], opt.get('source', 'inferred'), opt.get('evidence'),
                                  json.loads(opt['options']) if opt.get('options') else None)
        return out({'ok': True, 'question_id': qid})
    if cmd == 'questions':
        import answers
        with db.connect() as c:
            return out(answers.open_grouped(c))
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
        return dashboard(a)
    import features
    fc = features.commands()
    if cmd in fc:
        r = fc[cmd][0](a)
        if isinstance(r, tuple):
            return out(r[0], r[1])
        return out(r)
    out({'error': f'unknown command {cmd}'}, 2)


if __name__ == '__main__':
    _prepare()
    try:
        sys.exit(main(sys.argv[1:]) or 0)
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception as err:
        msg, expected = explain(err, sys.argv[1] if len(sys.argv) > 1 else '', sys.argv[2:])
        if not expected or os.environ.get('JH_DEBUG'):
            import traceback
            traceback.print_exc()
        out({'ok': False, 'error': msg}, 1)
