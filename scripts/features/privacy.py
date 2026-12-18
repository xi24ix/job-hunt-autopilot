"""Privacy page backend: what is stored on this computer, what leaves it, and wipe / export.

GET  /api/privacy                      -> {home, stored: [{kind, label, path, files, bytes, count?}], leaves, retention, wipe}
POST /api/privacy/wipe {what, confirm} -> moves the data to <home>/.trash/<timestamp>/ (recoverable; nothing is deleted)
POST /api/privacy/export-all {}        -> zips the data folder (without .trash and earlier exports) to <home>/exports/
CLI: privacy | wipe --what receipts|studio|uploads|jobs|all --confirm "<exact phrase>" | export-all

The confirmation phrase is "WIPE <WHAT>" (e.g. WIPE RECEIPTS), shown by `privacy`; anything else is refused.
`jobs` moves the tracker database (jobs, events, questions, receipts index, Studio tasks) and the per-job folders (out/).
`all` moves everything in the data folder except .trash and exports/ (facts.yaml, profile.yaml and answers.yaml too:
run /job-hunt:setup again afterwards, or move them back from .trash).
To free the space for good, delete the .trash folder yourself; the plugin never does.
"""
import datetime as dt, os, shutil, sqlite3, zipfile
from pathlib import Path

import paths

KINDS = ('receipts', 'studio', 'uploads', 'jobs', 'all')
TRASH, EXPORTS = '.trash', 'exports'
LEAVES = [
    {'what': 'Prompts and files Claude reads when you run tasks',
     'detail': 'When you run the daily search, apply, Resume Studio or any other task, Claude Code sends the prompt and '
               'the files it reads (facts.yaml, answers.yaml, job descriptions, resumes) to Anthropic to process them, '
               'under your Claude account and its data settings.'},
    {'what': 'Job sites you visit in your own Chrome',
     'detail': 'Searching and applying happen in your normal Chrome, signed in to your accounts: those sites see your '
               'visits, and what you submit goes to the employer and its applicant-tracking system.'},
    {'what': 'Company pages Claude looks up',
     'detail': 'When you prepare for an interview or draft a follow-up, Claude looks up the company on the public web, so the '
               'company name is searched. If you give Resume Studio a link to your website or LinkedIn, Claude opens that page.'},
    {'what': 'Public remote-job boards',
     'detail': 'collect-remote downloads public job lists (Remotive, RemoteOK, Himalayas, We Work Remotely); nothing '
               'about you is sent.'},
    {'what': 'Nothing else',
     'detail': 'The dashboard runs on 127.0.0.1 only. The plugin has no server, no analytics and no telemetry.'},
]
RETENTION = ('Everything stays on this computer until you remove it: nothing expires on its own. Wipe moves data to '
             '<data folder>/.trash/<time>/ so you can restore it; delete .trash yourself to free the space. '
             'Exports are zip files in <data folder>/exports/.')


def _home():
    """The data folder; a clear error when the drive is unplugged (never an empty "nothing is stored" answer)."""
    bad = paths.home_problem()
    if bad:
        raise ValueError(bad)
    return paths.home()


def _too_wide(h):
    """True when the data folder is the user's whole home folder or a drive: wiping or zipping "everything" would be wrong."""
    h = h.resolve()
    return h == Path.home().resolve() or h == Path(h.anchor) or h.parent == Path('/Volumes')


def phrase(what):
    return f'WIPE {what.upper()}'


def _size(p):
    if not p.exists():
        return 0, 0
    if p.is_file():
        return 1, p.stat().st_size
    n = b = 0
    for f in p.rglob('*'):
        if f.is_file() and not f.is_symlink():
            n += 1; b += f.stat().st_size
    return n, b


def _receipt_dirs(h):
    out = h / 'out'
    return sorted(d for d in out.glob('*/receipt') if d.is_dir()) if out.exists() else []


def _db_counts(h):
    db = h / 'data' / 'jobs.db'
    if not db.exists():
        return {}
    try:
        c = sqlite3.connect(f'{db.resolve().as_uri()}?mode=ro', uri=True, timeout=5)   # as_uri: names with # ? % or C:\\
        tabs = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        out = {t: c.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]
               for t in ('jobs', 'events', 'questions', 'resumes', 'tasks', 'runs') if t in tabs}
        c.close()
        return out
    except sqlite3.Error:
        return {}


def inventory():
    h = _home()
    counts = _db_counts(h)
    dbf = [h / 'data' / n for n in ('jobs.db', 'jobs.db-wal', 'jobs.db-shm')]
    db_bytes = sum(f.stat().st_size for f in dbf if f.exists())
    rec = _receipt_dirs(h)
    rec_files = rec_bytes = 0
    for d in rec:
        n, b = _size(d); rec_files += n; rec_bytes += b
    out_n, out_b = _size(h / 'out')
    res_n, res_b = _size(h / 'resumes')
    st_n, st_b = _size(h / 'studio')
    up_n, up_b = _size(h / 'uploads')
    ex_n, ex_b = _size(h / EXPORTS)
    tr_n, tr_b = _size(h / TRASH)
    ans = h / 'answers.yaml'
    learned = 0
    if ans.exists():
        try:
            import yaml
            learned = len((yaml.safe_load(ans.read_text(encoding='utf-8')) or {}).get('learned') or {})
        except Exception:
            pass
    stored = [
        {'kind': 'jobs', 'label': 'Jobs tracker (jobs, status history, questions, Studio tasks)', 'path': 'data/jobs.db',
         'files': sum(1 for f in dbf if f.exists()), 'bytes': db_bytes, 'count': counts.get('jobs', 0)},
        {'kind': 'events', 'label': 'Activity log (every status change)', 'path': 'data/jobs.db', 'files': 0, 'bytes': 0,
         'count': counts.get('events', 0), 'part_of': 'jobs'},
        {'kind': 'receipts', 'label': 'Application receipts (what was sent, resume copy, confirmation)',
         'path': 'out/<job>/receipt/', 'files': rec_files, 'bytes': rec_bytes, 'count': len(rec)},
        {'kind': 'job_files', 'label': 'Per-job tailored resumes, specs and ATS reports', 'path': 'out/',
         'files': out_n - rec_files, 'bytes': out_b - rec_bytes, 'part_of': 'jobs'},
        {'kind': 'resumes', 'label': 'Base resume PDFs', 'path': 'resumes/', 'files': res_n, 'bytes': res_b,
         'count': counts.get('resumes')},
        {'kind': 'uploads', 'label': 'Files you uploaded (resumes, LinkedIn PDF)', 'path': 'uploads/', 'files': up_n,
         'bytes': up_b},
        {'kind': 'studio', 'label': 'Resume Studio outputs (resumes, specs, follow-ups, prep packs, profile alignment)',
         'path': 'studio/', 'files': st_n, 'bytes': st_b, 'count': counts.get('tasks')},
        {'kind': 'answers', 'label': 'Form answers (answers.yaml) and saved question answers', 'path': 'answers.yaml',
         'files': 1 if ans.exists() else 0, 'bytes': ans.stat().st_size if ans.exists() else 0,
         'count': learned, 'questions': counts.get('questions', 0)},
        {'kind': 'facts', 'label': 'Resume facts and search settings (facts.yaml, profile.yaml)', 'path': 'facts.yaml, profile.yaml',
         'files': sum(1 for n in ('facts.yaml', 'profile.yaml') if (h / n).exists()),
         'bytes': sum((h / n).stat().st_size for n in ('facts.yaml', 'profile.yaml') if (h / n).exists())},
        {'kind': 'exports', 'label': 'Your exports (zip files)', 'path': 'exports/', 'files': ex_n, 'bytes': ex_b},
        {'kind': 'trash', 'label': 'Wiped data you can still restore', 'path': '.trash/', 'files': tr_n, 'bytes': tr_b},
    ]
    total_n, total_b = _size(h)
    return {'home': str(h), 'total': {'files': total_n, 'bytes': total_b}, 'stored': stored, 'leaves': LEAVES,
            'retention': RETENTION,
            'wipe': [{'what': k, 'confirm': phrase(k), 'moves': _targets_label(k)} for k in KINDS]}


def _targets_label(what):
    return {'receipts': 'out/<job>/receipt/ folders', 'studio': 'studio/', 'uploads': 'uploads/',
            'jobs': 'data/jobs.db (+ -wal, -shm) and out/',
            'all': 'everything except .trash/ and exports/'}[what]


def _targets(h, what):
    if what == 'receipts':
        return _receipt_dirs(h)
    if what == 'studio':
        return [h / 'studio']
    if what == 'uploads':
        return [h / 'uploads']
    if what == 'jobs':
        return [h / 'data' / n for n in ('jobs.db', 'jobs.db-wal', 'jobs.db-shm')] + [h / 'out']
    if what == 'all':
        return [p for p in sorted(h.iterdir()) if p.name not in (TRASH, EXPORTS)]
    raise ValueError(f'what must be one of {", ".join(KINDS)}')


def _checkpoint(h):
    db = h / 'data' / 'jobs.db'
    if db.exists():
        try:
            c = sqlite3.connect(db, timeout=10)
            c.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            c.close()
        except sqlite3.Error:
            pass


def _stamp():
    return dt.datetime.now().strftime('%Y%m%d-%H%M%S')


def wipe(what, confirm):
    if what not in KINDS:
        raise ValueError(f'what must be one of {", ".join(KINDS)}')
    if confirm != phrase(what):
        raise ValueError(f'type the exact phrase "{phrase(what)}" to confirm; nothing was moved')
    h = _home().resolve()
    if what == 'all' and _too_wide(h):
        raise ValueError(f'your data folder is {h}, which also holds files that are not from Job Hunt, so "all" is refused; '
                         'wipe receipts, studio, uploads or jobs instead. Nothing was moved')
    if what in ('jobs', 'all'):
        _checkpoint(h)
    dest = h / TRASH / _stamp()
    n = 1
    while dest.exists():
        dest = h / TRASH / f'{_stamp()}-{n}'; n += 1
    moved = []
    for src in _targets(h, what):
        if not src.exists():
            continue
        rel = src.resolve().relative_to(h)
        tgt = dest / rel
        tgt.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.move(str(src), str(tgt))
        except OSError as ex:   # e.g. Windows: the dashboard still has the tracker open
            raise ValueError(f'could not move {rel} ({ex.strerror or ex}). Close the dashboard and any open resume, then try again. '
                             + (f'Already moved to {dest}: {", ".join(moved)}' if moved else 'Nothing was moved')) from None
        moved.append(rel.as_posix())
    return {'ok': True, 'what': what, 'moved': moved, 'trash': str(dest) if moved else None,
            'note': ('Moved, not deleted: restore by moving the files back from the trash folder. '
                     'Delete the .trash folder yourself to free the space.') if moved else 'Nothing to move.'}


def export_all():
    h = _home().resolve()
    if _too_wide(h):
        raise ValueError(f'your data folder is {h}, which also holds files that are not from Job Hunt, so it is not zipped as a '
                         'whole. Run /job-hunt:setup to move to a folder of its own')
    _checkpoint(h)
    out_dir = h / EXPORTS
    out_dir.mkdir(parents=True, exist_ok=True)
    z = out_dir / f'job-hunt-export-{_stamp()}.zip'
    n = 0
    with zipfile.ZipFile(z, 'w', zipfile.ZIP_DEFLATED, strict_timestamps=False) as zf:
        for root, dirs, files in os.walk(h):
            r = Path(root)
            if r == h:
                dirs[:] = [d for d in dirs if d not in (TRASH, EXPORTS)]
            for f in files:
                p = r / f
                if p.is_symlink():
                    continue
                zf.write(p, p.relative_to(h).as_posix()); n += 1
    return {'ok': True, 'path': str(z), 'url': '/files/' + z.relative_to(h).as_posix(), 'files': n,
            'bytes': z.stat().st_size, 'excluded': [TRASH, EXPORTS]}


# ---------------------------------------------------------------- CLI / API

def _opts(a):
    opt, i = {}, 0
    while i < len(a):
        if a[i].startswith('--') and i + 1 < len(a):
            opt[a[i][2:]] = a[i + 1]; i += 2
        else:
            i += 1
    return opt


def _cli_privacy(a):
    return inventory()


def _cli_wipe(a):
    o = _opts(a)
    try:
        return wipe(o.get('what', ''), o.get('confirm', ''))
    except ValueError as ex:
        return {'ok': False, 'error': str(ex)}, 1


def _cli_export(a):
    try:
        return export_all()
    except ValueError as ex:
        return {'ok': False, 'error': str(ex)}, 1


def _route_get(params, body):
    return inventory()


def _route_wipe(params, body):
    b = body or {}
    return wipe(b.get('what') or '', b.get('confirm') or '')


def _route_export(params, body):
    return export_all()


COMMANDS = {
    'privacy': (_cli_privacy, 'privacy                            what is stored locally, what leaves this computer, wipe phrases'),
    'wipe': (_cli_wipe, 'wipe --what receipts|studio|uploads|jobs|all --confirm "WIPE <WHAT>"   move to <home>/.trash/<time>/'),
    'export-all': (_cli_export, 'export-all                         zip the data folder (without .trash) to <home>/exports/'),
}
ROUTES = [('GET', r'^/api/privacy$', _route_get),
          ('POST', r'^/api/privacy/wipe$', _route_wipe),
          ('POST', r'^/api/privacy/export-all$', _route_export)]
