"""Settings page backend: profile.yaml as typed, UI-ready fields, and validated comment-preserving edits.

GET  /api/settings              -> {sections: [{key, title, help, fields: [field]}], profile_version, path}
     field = {key (dotted path), label, help, type: text|number|list|select|toggle|money, value, options?, min?, max?,
              required?, group?, item_type?}
POST /api/settings {changes: {"caps.per_day_total": 12, ...}, profile_version?}
     -> {ok: true, warnings, profile_version, changed}  or  {ok: false, errors: [{key, error}], warnings}
     All-or-nothing: nothing is written unless every change is valid. The first change of a session (this process, or
     after 30 idle minutes) saves profile.backup-<timestamp>.yaml next to profile.yaml; the last 5 are kept.
CLI: settings | settings-set <dotted.key> '<json value>'
"""
import datetime as dt, hashlib, json, os, re, tempfile
from pathlib import Path

import yaml

import paths, yamledit

KEEP_BACKUPS = 5
SESSION_IDLE = dt.timedelta(minutes=30)
_session = {'last_change': None}

PLATFORM_NAMES = {'linkedin': 'LinkedIn', 'indeed': 'Indeed', 'bayt': 'Bayt', 'gulftalent': 'GulfTalent',
                  'naukrigulf': 'Naukri Gulf', 'remote_boards': 'Remote boards', 'remote_board': 'Remote boards',
                  'direct': 'Employer sites (Greenhouse, Lever, Ashby)'}
CAP_MAX = 40
LINKEDIN_WARN = 20
LOWERCASE = {'locations.remote_allowed_markers', 'locations.remote_description_markers', 'locations.remote_blocking_markers',
             'hard_reject_phrases', 'title_exclude'}   # matched against lowercased text by rules.py


def _file():
    return paths.f('profile.yaml')


def _load():
    p = _file()
    if not p.exists():
        raise ValueError(paths.home_problem() or 'profile.yaml not found in your data folder; run /job-hunt:setup first')
    bad = yamledit.problem(p)
    if bad:
        olds = sorted(p.parent.glob('profile.backup-*.yaml'))
        raise ValueError(bad + (f' Or go back to your last good copy: rename {olds[-1].name} to profile.yaml.' if olds else ''))
    text = yamledit.read(p)
    return text, yaml.safe_load(text) or {}


def version(text):
    return hashlib.sha1(text.encode()).hexdigest()[:12]


def _get(d, dotted, default=None):
    cur = d
    for k in dotted.split('.'):
        if isinstance(cur, list):
            try:
                cur = cur[int(k)]
            except (ValueError, IndexError):
                return default
        elif isinstance(cur, dict) and k in cur:
            cur = cur[k]
        else:
            return default
    return cur


def _variants():
    try:
        import facts
        return list((facts.load().get('variants') or {}).keys())
    except Exception:
        return []


def _currencies():
    try:
        import rules
        return [c for c, _ in rules.CURRENCIES]
    except Exception:
        return ['USD', 'EUR', 'GBP']


def _pname(k):
    return PLATFORM_NAMES.get(k, k.replace('_', ' ').title())


# ---------- describe ----------

def describe(p=None, text=None):
    if p is None:
        text, p = _load()
    F = lambda key, label, typ, help='', **kw: {'key': key, 'label': label, 'help': help, 'type': typ,  # noqa: E731
                                                 'value': _get(p, key), **kw}
    caps = p.get('caps') or {}
    fams = p.get('role_families') or []
    fam_keys = [f.get('key') for f in fams if isinstance(f, dict)]
    plats = p.get('platforms') or {}
    variants = _variants()

    loc = [F('candidate.base_city', 'Base city', 'text', 'The city used in your job searches.'),
           F('candidate.country', 'Country', 'text'),
           F('candidate.timezone', 'Time zone', 'text', 'Region/City, e.g. Asia/Kuwait or Europe/London.'),
           F('candidate.nationality', 'Nationality (optional)', 'text',
             'E.g. Indian. Lets jobs open only to other nationalities be skipped. Used only for that filter.'),
           F('locations.onsite_hybrid_allowed', 'Onsite / hybrid places', 'list',
             'Cities or countries where you accept onsite or hybrid work. A job elsewhere is filtered out.', required=True),
           F('locations.remote_allowed_markers', 'Remote regions you can work from', 'list',
             'A remote job is kept when its location names one of these (e.g. worldwide, europe, united states).', required=True),
           F('locations.remote_description_markers', 'Phrases that mean "open to my region"', 'list',
             'Used only when the location just says "Remote": the description must contain one of these.'),
           F('locations.remote_blocking_markers', 'Phrases that rule a remote job out', 'list',
             'A remote job is skipped when any of these appears (e.g. us only, security clearance).'),
           F('remote_families', 'Roles to also search as remote', 'list',
             'Remote jobs get far more applicants: pick only your strongest roles.', options=fam_keys)]

    cur = _currencies()
    sal = [F(f'salary_floor.{k}', f'Lowest {k} salary (per month)', 'money',
             'Jobs that state a lower salary in the same currency are skipped. Jobs with no stated salary are kept.', options=cur, min=0)
           for k in ('onsite', 'remote')]

    capf = [F('caps.per_day_total', 'Most applications per day', 'number',
              'Platforms restrict accounts that apply too fast. Keep it low.', min=1, max=CAP_MAX),
            F('caps.per_day_target', 'Daily target', 'number', 'Aim for this many; never more than the daily maximum.',
              min=1, max=CAP_MAX)]
    for k in (caps.get('per_platform_per_day') or {}):
        capf.append(F(f'caps.per_platform_per_day.{k}', f'{_pname(k)} per day', 'number',
                      '0 pauses this platform.' + (f' Above {LINKEDIN_WARN} raises the risk of a LinkedIn restriction.'
                                                   if k == 'linkedin' else ''), min=0, max=CAP_MAX, group='Per platform'))
    capf += [F('caps.per_company_max', 'Applications per company', 'number', 'Within the window below.', min=1, max=10),
             F('caps.per_company_days', 'Per-company window (days)', 'number', min=1, max=365),
             F('caps.pause_between_applications_sec', 'Pause between applications (seconds, min and max)', 'list',
               'Two numbers: a random pause in this range between applications.', item_type='number', min=10, max=900)]

    thr = [F('thresholds.shortlist_fit', 'Shortlist at fit score', 'number', 'Jobs at or above this are tailored and queued.',
             min=0, max=100),
           F('thresholds.maybe_fit', 'Keep as "maybe" from fit score', 'number', 'Kept for you to look at; never applied to automatically.',
             min=0, max=100),
           F('thresholds.min_ats_after', 'Minimum requirement coverage', 'number',
             "The tailored resume must cover at least this share of the job's stated requirements (and pass the parse "
             'check) before it can be submitted.', min=0, max=100),
           F('thresholds.missing_degree', "When a job asks for a degree you don't have", 'select',
             'filter: skip the job. list: keep it when the rest matches well and show the degree as a gap; your resume, website and past '
             'work are the proof. Forms are still answered truthfully. Licenses to practise are not affected.',
             options=['filter', 'list'], **({} if _get(p, 'thresholds.missing_degree') else {'value': 'filter'})),
           F('thresholds.max_posting_age_days', 'Maximum posting age (days)', 'number', 'Older posts are filtered out.',
             min=1, max=60),
           F('thresholds.first_search_days', 'First search looks back (days)', 'number',
             'The first time a job site is searched, and up to 30 days when it has few jobs for you. Later runs look at what is new '
             'since the last one.', min=1, max=30, **({} if _get(p, 'thresholds.first_search_days') else {'value': 7}))]

    order = [k for k in (p.get('platform_order') or []) if k in plats] + [k for k in plats if k not in (p.get('platform_order') or [])]
    plf = [F('platform_order', 'Search order', 'list', 'Platforms are searched in this order.', options=list(plats))]
    plf[0]['value'] = order
    for k in order:
        conf = plats.get(k) or {}
        plf.append(F(f'platforms.{k}.enabled', f'{_pname(k)}: search it', 'toggle', group=_pname(k)))
        for sk, sv in conf.items():
            if sk == 'enabled' or not isinstance(sv, str):
                continue
            plf.append(F(f'platforms.{k}.{sk}', sk.replace('_', ' ').capitalize(), 'text',
                         'Search address. {q} = your search words, {q_slug} = the same with dashes, {location} = your city. Leave as is '
                         'unless searches return nothing.', group=_pname(k)))

    famf = []
    for i, f in enumerate(fams):
        g = f.get('label') or f.get('key') or f'Family {i + 1}'
        famf += [F(f'role_families.{i}.label', 'Name', 'text', group=g, required=True),
                 F(f'role_families.{i}.key', 'Key', 'text', 'Short internal name, e.g. data_analyst. Left empty, it is made from the name.', group=g,
                   required=True),
                 F(f'role_families.{i}.priority', 'Priority', 'number', '1 = most important.', min=1, max=9, group=g),
                 F(f'role_families.{i}.variant', 'Resume version to start from', 'select' if variants else 'text',
                   'One of the base resumes in your facts.yaml.', group=g, **({'options': variants} if variants else {})),
                 F(f'role_families.{i}.queries', 'Search words', 'list', 'Job titles to search for. Each one is searched for jobs posted since the last run (a week or more the first time).',
                   group=g, required=True)]

    filt = [F('title_exclude', 'Skip titles containing', 'list', 'E.g. intern, driver. Capital letters do not matter.'),
            F('hard_reject_phrases', 'Reject posts containing', 'list', 'Phrases such as "nationals only". Capital letters do not matter.'),
            F('blacklist_companies', 'Never apply to', 'list', 'Company names. Endings such as Ltd or Inc do not matter.')]

    sections = [
        {'key': 'locations', 'title': 'Locations', 'help': 'Where you can work. These are hard filters.', 'fields': loc},
        {'key': 'salary', 'title': 'Lowest salary', 'help': 'Per month, before tax. For a yearly amount, divide by 12.',
         'fields': sal},
        {'key': 'caps', 'title': 'Daily limits', 'help': 'How many applications, and how fast.', 'fields': capf},
        {'key': 'thresholds', 'title': 'How picky to be', 'help': 'Jobs get a fit score from 0 to 100. Higher numbers mean fewer, better matches.', 'fields': thr},
        {'key': 'platforms', 'title': 'Platforms', 'help': 'Where to search, and in what order.', 'fields': plf},
        {'key': 'role_families', 'title': 'Role families',
         'help': 'The kinds of roles you search for. To add or remove a family, send the whole list as "role_families".',
         'fields': famf},
        {'key': 'filters', 'title': 'Filters', 'help': 'Titles, phrases and companies to skip.', 'fields': filt},
    ]
    return {'sections': sections, 'profile_version': version(text if text is not None else yamledit.read(_file())),
            'path': str(_file())}


def _specs(desc):
    return {f['key']: f for s in desc['sections'] for f in s['fields']}


# ---------- validate ----------

def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _check_value(spec, v):
    """Returns (normalized value, error or None, [warnings])."""
    t, key, warn = spec['type'], spec['key'], []
    if t == 'number':
        if isinstance(v, str) and re.fullmatch(r'-?\d+', v.strip()):
            v = int(v)
        if not _is_num(v) or (isinstance(v, float) and not v.is_integer()):
            return v, 'must be a whole number', warn
        v = int(v)
        if 'min' in spec and v < spec['min'] or 'max' in spec and v > spec['max']:
            return v, f"must be between {spec.get('min', 0)} and {spec.get('max', 'any number')}", warn
        if key == 'caps.per_platform_per_day.linkedin' and v > LINKEDIN_WARN:
            warn.append(f'LinkedIn cap {v} is above {LINKEDIN_WARN}/day: LinkedIn restricts accounts that apply fast. '
                        'Consider 10 or fewer.')
        return v, None, warn
    if t == 'toggle':
        if not isinstance(v, bool):
            return v, 'must be true or false', warn
        return v, None, warn
    if t == 'text':
        if v is None:
            v = ''
        if not isinstance(v, str):
            return v, 'must be text', warn
        v = v.strip()
        if len(v) > 500:
            return v, 'is too long (max 500 characters)', warn
        if spec.get('required') and not v:
            return v, 'cannot be empty', warn
        if key == 'candidate.timezone' and v and _bad_timezone(v):
            warn.append(f'"{v}" is not a time zone name this computer knows; use Region/City, e.g. Asia/Kuwait.')
        if key.startswith('platforms.') and v and not re.match(r'https?://', v):
            return v, 'must be a URL starting with https://', warn
        if re.fullmatch(r'role_families\.\d+\.key', key) and not re.fullmatch(r'[a-z][a-z0-9_]{0,39}', v):
            return v, 'use lowercase letters, digits and underscores, starting with a letter', warn
        return v, None, warn
    if t == 'select':
        if v not in (spec.get('options') or []):
            return v, f"must be one of: {', '.join(map(str, spec.get('options') or []))}", warn
        return v, None, warn
    if t == 'money':
        if not isinstance(v, dict) or set(v) - {'currency', 'monthly'}:
            return v, 'needs a currency and a monthly amount, e.g. USD 4000', warn
        out = {}
        cur = str(v.get('currency', '')).strip().upper()
        if not re.fullmatch(r'[A-Z]{3}', cur):
            return v, 'currency must be a 3-letter code such as KWD, AED or USD', warn
        if cur not in (spec.get('options') or [cur]):
            warn.append(f'{cur}: the salary filter cannot read {cur} amounts yet, so this floor will not filter anything. '
                        f"Recognized: {', '.join(spec.get('options') or [])}.")
        out['currency'] = cur
        m = v.get('monthly')
        if isinstance(m, str) and re.fullmatch(r'\d+(\.\d+)?', m.replace(',', '').strip()):
            m = float(m.replace(',', ''))
        if not _is_num(m) or m < 0 or m > 10_000_000:
            return v, 'monthly must be a number between 0 and 10,000,000', warn
        out['monthly'] = int(m) if float(m).is_integer() else m
        return out, None, warn
    if t == 'list':
        if isinstance(v, str):
            v = [x for x in re.split(r'[\n,]', v)]
        if not isinstance(v, list):
            return v, 'must be a list', warn
        if spec.get('item_type') == 'number':
            if len(v) != 2 or not all(_is_num(x) for x in v):
                return v, 'must be two numbers: [min, max]', warn
            v = [int(x) for x in v]
            if v[0] > v[1] or v[0] < spec.get('min', 0) or v[1] > spec.get('max', 10 ** 6):
                return v, f"must be min ≤ max, between {spec.get('min')} and {spec.get('max')}", warn
            return v, None, warn
        items, seen = [], set()
        for x in v:
            if not isinstance(x, (str, int, float)) or isinstance(x, bool):
                return v, 'items must be text', warn
            s = str(x).strip()
            if key in LOWERCASE:
                s = s.lower()
            if not s or s.lower() in seen:
                continue
            if len(s) > 200:
                return v, f'item too long: {s[:40]}...', warn
            seen.add(s.lower())
            items.append(s)
        if spec.get('required') and not items:
            return items, 'needs at least one item', warn
        if spec.get('options') is not None and key == 'platform_order':   # remote_families: checked after all changes
            bad = [x for x in items if x not in spec['options']]
            if bad:
                return items, f"unknown platform: {', '.join(bad)}", warn
        return items, None, warn
    return v, f'unsupported type {t}', warn


def _bad_timezone(name):
    try:
        import zoneinfo
        known = zoneinfo.available_timezones()
    except Exception:
        return False
    return bool(known) and name not in known   # Windows may have no time zone data: then nothing is checked


def _fill_keys(fams):
    """A role family added on the Settings page without a key gets one made from its name ("Data Analyst" -> data_analyst)."""
    if not isinstance(fams, list) or not all(isinstance(f, dict) for f in fams):
        return fams
    used = {f.get('key') for f in fams if f.get('key')}
    out = []
    for f in fams:
        label = str(f.get('label') or '').strip()
        if label and not str(f.get('key') or '').strip():
            base = re.sub(r'[^a-z0-9]+', '_', label.lower()).strip('_')[:36] or 'role'
            base = base if base[0].isalpha() else f'role_{base}'[:36]
            key, n = base, 2
            while key in used:
                key, n = f'{base}_{n}', n + 1
            used.add(key)
            f = {**f, 'key': key}
        out.append(f)
    return out


def _check_families(v, variants):
    if not isinstance(v, list) or not v:
        return 'keep at least one role family: without one there is nothing to search for'
    keys = set()
    for n, f in enumerate(v):
        if not isinstance(f, dict):
            return f'item {n + 1} must be an object'
        name = str(f.get('label') or '').strip()
        if not name:
            return f'role family {n + 1} needs a name'
        if not re.fullmatch(r'[a-z][a-z0-9_]{0,39}', str(f.get('key', ''))):
            return f'{name}: the key must be lowercase letters, digits and underscores, starting with a letter'
        if f['key'] in keys:
            return f'{name}: the key {f["key"]} is used twice'
        keys.add(f['key'])
        if not (_is_num(f.get('priority')) and 1 <= f['priority'] <= 9):
            return f'{name}: priority must be a number from 1 to 9'
        if variants and f.get('variant') not in variants:
            return f'{name}: choose a resume version ({", ".join(variants)})'
        q = f.get('queries')
        if not isinstance(q, list) or not [x for x in q if str(x).strip()]:
            return f'{name}: add at least one job title to search for'
    return None


def validate(changes, p, desc):
    """-> (normalized [(key, value)], errors [{key, error}], warnings [str])."""
    specs = _specs(desc)
    out, errors, warnings = [], [], []
    if not isinstance(changes, dict) or not changes:
        return [], [{'key': None, 'error': 'no changes given'}], []
    for key, v in changes.items():
        if key == 'role_families':
            v = _fill_keys(v)
            err = _check_families(v, _variants())
            if err:
                errors.append({'key': key, 'error': err})
            else:
                out.append((key, [{**f, 'queries': [str(x).strip() for x in f['queries'] if str(x).strip()]} for f in v]))
            continue
        m = re.fullmatch(r'(salary_floor\.(?:onsite|remote))\.(currency|monthly)', key)
        if m and m[1] in specs:
            cur = dict(_get(p, m[1]) or {'currency': 'USD', 'monthly': 0})
            cur[m[2]] = v
            key, v = m[1], cur
        spec = specs.get(key)
        if not spec:
            errors.append({'key': key, 'error': 'unknown setting'})
            continue
        nv, err, w = _check_value(spec, v)
        warnings += w
        if err:
            errors.append({'key': key, 'error': f"{spec['label']}: {err}"})
        else:
            out.append((key, nv))
    # a removed family leaves remote_families too (it would otherwise block the save)
    fams = next((nv for k, nv in out if k == 'role_families'), None)
    if fams is not None:
        have = {f['key'] for f in fams}
        gone = {f.get('key') for f in p.get('role_families') or [] if isinstance(f, dict)} - have
        rf = list(dict(out).get('remote_families', p.get('remote_families') or []))
        if gone & set(rf):
            out = [(k, nv) for k, nv in out if k != 'remote_families'] + [('remote_families', [k for k in rf if k not in gone])]
            warnings.append(f'Also removed from the remote search: {", ".join(k for k in rf if k in gone)}.')
    # a renamed family key follows into remote_families unless that is being changed too
    keys_changed = dict(out)
    if 'remote_families' not in keys_changed:
        rf = list(p.get('remote_families') or [])
        for key, nv in out:
            m = re.fullmatch(r'role_families\.(\d+)\.key', key)
            old = _get(p, f'role_families.{m[1]}.key') if m else None
            if old and old != nv and old in rf:
                rf[rf.index(old)] = nv
                warnings.append(f'remote_families: renamed {old} to {nv}')
        if rf != list(p.get('remote_families') or []):
            out.append(('remote_families', rf))
    return out, errors, warnings


def _cross_check(p, changed=()):
    errors, warnings = [], []
    caps, thr = p.get('caps') or {}, p.get('thresholds') or {}
    if _is_num(caps.get('per_day_target')) and _is_num(caps.get('per_day_total')) and caps['per_day_target'] > caps['per_day_total']:
        errors.append({'key': 'caps.per_day_target', 'error': 'Daily target cannot be above the most applications per day'})
    if _is_num(thr.get('maybe_fit')) and _is_num(thr.get('shortlist_fit')) and thr['maybe_fit'] > thr['shortlist_fit']:
        errors.append({'key': 'thresholds.maybe_fit', 'error': '"Maybe" score cannot be above the shortlist score'})
    keys = [f.get('key') for f in p.get('role_families') or [] if isinstance(f, dict)]
    if len(keys) != len(set(keys)):
        errors.append({'key': 'role_families', 'error': 'two role families have the same key'})
    bad = [k for k in p.get('remote_families') or [] if k not in keys]
    if bad:
        errors.append({'key': 'remote_families', 'error': f'not one of your roles: {", ".join(map(str, bad))}'})
    touched = lambda pre: any(k.startswith(pre) for k in changed)  # noqa: E731  (warn only about what changed)
    for k, n in (caps.get('per_platform_per_day') or {}).items() if touched('caps.') else ():
        if _is_num(n) and _is_num(caps.get('per_day_total')) and n > caps['per_day_total']:
            warnings.append(f'{_pname(k)} cap ({n}) is above your daily maximum ({caps["per_day_total"]}); the daily maximum wins.')
    plats = p.get('platforms') or {}
    if touched('platforms.') and plats and not any((c or {}).get('enabled') for c in plats.values()):
        warnings.append('No platform is enabled: the daily run will not search anywhere.')
    return errors, warnings


NEEDED = {'caps': ('per_day_total', 'per_platform_per_day', 'per_company_days', 'per_company_max'),
          'thresholds': ('shortlist_fit', 'maybe_fit', 'min_ats_after', 'max_posting_age_days'),
          'locations': ('onsite_hybrid_allowed', 'remote_allowed_markers', 'remote_blocking_markers')}


def check_profile(p, variants=None):
    """Plain problems that would stop a run later (used by `jh.py doctor` and the setup checklist)."""
    out = []
    for sec, names in NEEDED.items():
        d = p.get(sec)
        miss = [n for n in names if not isinstance(d, dict) or d.get(n) is None]
        if miss:
            out.append(f'profile.yaml: {", ".join(f"{sec}.{n}" for n in miss)} missing; copy from templates/profile.yaml in the plugin')
    fams = [f for f in p.get('role_families') or [] if isinstance(f, dict)]
    if not fams:
        out.append('profile.yaml: no role families, so there is nothing to search for; add at least one')
    for f in fams:
        name = f.get('label') or f.get('key') or 'a role family'
        if not f.get('key') or not f.get('queries'):
            out.append(f'profile.yaml: {name} needs a key and at least one search query')
        if variants and f.get('variant') not in variants:
            out.append(f'profile.yaml: {name} uses the resume version "{f.get("variant")}", which is not in facts.yaml '
                       f'(there: {", ".join(variants)})')
    if not any((c or {}).get('enabled') for c in (p.get('platforms') or {}).values()):
        out.append('profile.yaml: no platform is enabled, so the daily run has nowhere to search')
    return out


# ---------- apply ----------

def _backup(text):
    now = dt.datetime.now()
    last = _session['last_change']
    _session['last_change'] = now
    if last and now - last < SESSION_IDLE:
        return None
    home = _file().parent
    stamp = now.strftime('%Y%m%d-%H%M%S')
    b, n = home / f'profile.backup-{stamp}.yaml', 2
    while b.exists():
        b, n = home / f'profile.backup-{stamp}-{n}.yaml', n + 1
    b.write_text(text, encoding='utf-8')
    olds = sorted(home.glob('profile.backup-*.yaml'), key=lambda x: (x.stat().st_mtime, x.name))
    for x in olds[:-KEEP_BACKUPS]:
        x.unlink()
    return b


def apply(changes, profile_version=None):
    text, p = _load()
    if profile_version and profile_version != version(text):
        return {'ok': False, 'errors': [{'key': None, 'error': 'profile.yaml changed since you opened Settings; reload and try again'}],
                'warnings': [], 'profile_version': version(text)}
    desc = describe(p, text)
    norm, errors, warnings = validate(changes, p, desc)
    if errors:
        return {'ok': False, 'errors': errors, 'warnings': warnings, 'profile_version': version(text)}
    src = _file().resolve()   # a linked profile.yaml stays a link
    fd, tmp = tempfile.mkstemp(prefix='.profile-edit-', suffix='.yaml', dir=str(src.parent))
    os.close(fd)
    tmp = Path(tmp)
    try:
        tmp.write_text(text, encoding='utf-8')
        for key, v in norm:
            try:
                yamledit.set_path(tmp, key, v)
            except (KeyError, IndexError, ValueError) as ex:
                return {'ok': False, 'errors': [{'key': key, 'error': f'could not be saved: {ex}'}], 'warnings': warnings,
                        'profile_version': version(text)}
        new_text = yamledit.read(tmp)
        for key, _ in norm:   # an example value the user has now set is no longer "still to change"
            new_text = yamledit.unmark(new_text, key)
        tmp.write_text(new_text, encoding='utf-8')
        new = yaml.safe_load(new_text)
        errs, warns = _cross_check(new, [k for k, _ in norm])
        warnings += warns
        if errs:
            return {'ok': False, 'errors': errs, 'warnings': warnings, 'profile_version': version(text)}
        if new_text == text:
            return {'ok': True, 'warnings': warnings, 'profile_version': version(text), 'changed': [], 'backup': None}
        if yamledit.read(src) != text:   # someone else wrote it meanwhile
            return {'ok': False, 'errors': [{'key': None, 'error': 'profile.yaml changed while saving; try again'}],
                    'warnings': warnings, 'profile_version': version(yamledit.read(src))}
        b = _backup(text)
        os.replace(tmp, src)
    finally:
        tmp.unlink(missing_ok=True)
    try:
        import db
        with db.connect() as c:
            db.event(c, None, 'settings', {'changed': [k for k, _ in norm], 'backup': b.name if b else None})
    except Exception:
        pass
    return {'ok': True, 'warnings': warnings, 'profile_version': version(new_text), 'changed': [k for k, _ in norm],
            'backup': b.name if b else None}


# ---------- CLI + routes ----------

def _cli_show(args):
    return describe()


def _cli_set(args):
    if len(args) < 2:
        return {'error': "usage: settings-set <dotted.key> '<json value>'"}, 2
    try:
        v = json.loads(args[1])
    except json.JSONDecodeError:
        v = args[1]
    r = apply({args[0]: v})
    return r, 0 if r['ok'] else 1


def _route_get(params, body):
    return describe()


def _route_post(params, body):
    body = body or {}
    return apply(body.get('changes') or {}, body.get('profile_version'))


COMMANDS = {
    'settings': (_cli_show, 'settings                             profile.yaml as typed settings sections (what the dashboard shows)'),
    'settings-set': (_cli_set, "settings-set <dotted.key> '<json value>'   validated edit of profile.yaml, comments kept"),
}
ROUTES = [('GET', r'^/api/settings$', _route_get), ('POST', r'^/api/settings$', _route_post)]
