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


def home() -> Path:
    env = os.environ.get('JOB_HUNT_HOME')
    if env:
        return Path(env).expanduser()
    if POINTER.exists():
        p = POINTER.read_text().strip()
        if p:
            return Path(p).expanduser()
    return Path.home() / 'JobHunt'


def set_home(path) -> Path:
    p = Path(path).expanduser().resolve()
    POINTER.parent.mkdir(parents=True, exist_ok=True)
    POINTER.write_text(str(p))
    return p


def f(name) -> Path:
    return home() / name


def db_path() -> Path:
    return home() / 'data' / 'jobs.db'


def out_dir() -> Path:
    return home() / 'out'


def resumes_dir() -> Path:
    return home() / 'resumes'
