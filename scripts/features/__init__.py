"""Feature modules. Each file here may define:

COMMANDS = {'name': (fn, "usage line for jh.py help")}
    fn(args: list[str]) -> JSON-able result, or (result, exit_code). Used by `jh.py <name> ...`.
ROUTES = [('GET' | 'POST', r'^/api/regex/(?P<id>[^/]+)$', fn)]
    fn(params: dict, body: dict | None, **groups) -> JSON-able result. Used by the dashboard server.
    params = query-string dict (GET) ; body = parsed JSON (POST). Raise KeyError -> 404, ValueError -> 400.
SCHEMA = "CREATE TABLE IF NOT EXISTS ..."   (applied on every db.connect)
COLUMNS = {'jobs': {'col': 'TEXT'}}         (added to existing tables on db.connect)
ANSWER_HANDLERS = {'prefix.': fn}           fn(c, question_row: dict, answer: str) -> answer result; used by answers.answer
    for suggestions whose answer_key starts with the prefix (instead of writing answers.yaml).
after_outcome(job_id, outcome) -> dict | None   called (after commit) when a job's outcome changes, by `jh.py outcome`
    and the dashboard; open your own db connection. Errors are caught and reported, never raised.

Keep each feature in its own file so features can be developed independently.
"""
import importlib, pkgutil
from pathlib import Path

_mods = None


def modules():
    global _mods
    if _mods is None:
        _mods = []
        for m in pkgutil.iter_modules([str(Path(__file__).parent)]):
            if not m.name.startswith('_'):
                _mods.append(importlib.import_module(f'features.{m.name}'))
    return _mods


def commands():
    out = {}
    for m in modules():
        out.update(getattr(m, 'COMMANDS', {}))
    return out


def routes():
    import re
    return [(meth, re.compile(pat), fn) for m in modules() for meth, pat, fn in getattr(m, 'ROUTES', [])]


def schemas():
    return [getattr(m, 'SCHEMA') for m in modules() if getattr(m, 'SCHEMA', None)]


def columns():
    out = {}
    for m in modules():
        for t, cols in (getattr(m, 'COLUMNS', None) or {}).items():
            out.setdefault(t, {}).update(cols)
    return out


def answer_handlers():
    out = {}
    for m in modules():
        out.update(getattr(m, 'ANSWER_HANDLERS', None) or {})
    return out


def after_outcome(job_id, outcome):
    """Run every feature's after_outcome hook. Returns {feature: result} for hooks that returned something."""
    out = {}
    for m in modules():
        fn = getattr(m, 'after_outcome', None)
        if not fn:
            continue
        try:
            r = fn(job_id, outcome)
        except Exception as ex:   # a feature's hook must never break recording the outcome
            r = {'error': f'{type(ex).__name__}: {ex}'}
        if r:
            out[m.__name__.rsplit('.', 1)[-1]] = r
    return out
