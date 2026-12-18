"""Where the user's private job-hunt data lives (never inside the plugin folder).

Resolution order:
  1. $JOB_HUNT_HOME
  2. the path stored in ~/.job-hunt/home   (written by `jh.py init <dir>`)
  3. ~/JobHunt
Layout of a home folder:
  facts.yaml      resume facts + base resume variants (the only source for resumes and answers)
  profile.yaml    search rules, caps, role families, platforms
  answers.yaml    application-form answers
  data/jobs.db    SQLite tracker
  out/<job>/      per-job tailored resume, specs, ATS reports, screenshots
  resumes/        base variant PDFs built from facts.yaml
"""
import os
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = PLUGIN_ROOT / 'templates'
POINTER = Path.home() / '.job-hunt' / 'home'


def clean(s) -> Path:
    """A path as people paste it: surrounding quotes and spaces dropped, ~ and $VARS expanded."""
    return Path(os.path.expandvars(str(s).strip().strip('"\'').strip())).expanduser()


def configured():
    """The folder the user chose ($JOB_HUNT_HOME or the pointer file), or None when only the default applies."""
    env = os.environ.get('JOB_HUNT_HOME')
    if env and env.strip():
        return clean(env)
    try:
        p = POINTER.read_text(encoding='utf-8-sig').strip()
    except (OSError, UnicodeDecodeError):
        return None
    return clean(p) if p else None


def home() -> Path:
    return configured() or Path.home() / 'JobHunt'


def home_problem():
    """None when the data folder can be used, else one plain sentence with the next step (drive unplugged, folder moved,
    never set up). Check it before writing: otherwise a missing folder would be silently recreated empty."""
    h = home()
    try:
        if h.is_dir():
            return None
    except OSError:
        pass
    if configured():
        return (f'Your job-hunt folder was not found: {h}. If it is on an external or network drive, connect the drive and '
                'try again. If you moved the folder, run /job-hunt:setup and give its new location.')
    return 'Job Hunt is not set up yet: there is no data folder. Run /job-hunt:setup.'


def set_home(path) -> Path:
    p = clean(path).resolve()
    POINTER.parent.mkdir(parents=True, exist_ok=True)
    POINTER.write_text(str(p), encoding='utf-8')
    return p


def f(name) -> Path:
    return home() / name


def db_path() -> Path:
    return home() / 'data' / 'jobs.db'


def out_dir() -> Path:
    return home() / 'out'


def resumes_dir() -> Path:
    return home() / 'resumes'
