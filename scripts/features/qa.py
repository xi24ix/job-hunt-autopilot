"""Questions & answer bank editing: everything in answers.yaml as a typed, grouped list, plus add / edit / delete.

Structured keys (identity.first_name, work_authorization.us_authorized, ...) get human labels from `LABELS` /
`LEAF_LABELS` (the same wording the dashboard shows as "Saves to: Work authorization in Kuwait"; `label(key)` is the one
place it is computed). They can be edited or cleared back to ASK, never deleted.

The `learned:` block (question -> answer) can be added to, edited and deleted. answers.yaml keeps its plain
question: answer layout; extra details (options, who wrote it, when) live in data/answer_meta.json keyed by the
question's normalized meaning (answers.norm), and `uses` counts how often forms asked it (questions table).
Edits keep comments and layout: structured keys go through answers.set_key (yamledit), the learned block through
answers._write_learned (rewrites only that block).
"""
import json, re

import yaml

import answers, db, paths

# Section labels (first part of a dotted key). Mirrors KEY_SECTION in the dashboard, plus every template section.
LABELS = {
    'identity': 'About you', 'work_authorization': 'Work authorization', 'availability': 'Availability',
    'experience': 'Experience', 'profile': 'Profile', 'salary': 'Salary', 'compensation': 'Pay', 'education': 'Education',
    'relocation': 'Relocation', 'contact': 'Contact details', 'eeo': 'Voluntary disclosures',
    'eeo_and_demographics': 'Voluntary disclosures', 'certifications': 'Certifications', 'languages': 'Languages',
    'consent': 'Consent boxes', 'cover_letter': 'Cover letter', 'learned': 'Your saved answers',
}
# Leaf labels (rest of the key after the section). Mirrors KEY_LEAF in the dashboard, plus a few template keys.
LEAF_LABELS = {
    'years_product': 'years in product management', 'notice_period': 'notice period', 'languages': 'languages',
    'phone_country_code': 'phone country code', 'phone_local': 'phone number without country code',
    'date_of_birth': 'date of birth', 'driving_license': 'driving license', 'total_years': 'total years of experience',
    'people_managed_max': 'most people managed', 'highest_level': 'highest education level',
    'expected_onsite_monthly': 'expected monthly pay (onsite)', 'expected_remote_monthly': 'expected monthly pay (remote)',
    'pmp': 'PMP',
}
PLACES = {'us': 'US', 'uk': 'UK', 'eu': 'EU', 'uae': 'UAE', 'ksa': 'Saudi Arabia', 'home_country': 'your home country'}
WA_SUFFIX = {'authorized': '', 'needs_sponsorship': ': needs sponsorship', 'visa': ': visa', 'citizen': ': citizen'}


def _cap(s):
    return s[:1].upper() + s[1:]


def label(key):
    """Human label for a dotted answers.yaml key: 'work_authorization.kuwait' -> 'Work authorization in Kuwait'."""
    if not key:
        return ''
    sec, *rest = str(key).split('.')
    head = LABELS.get(sec) or _cap(sec.replace('_', ' '))
    if not rest:
        return head
    sub = '.'.join(rest)
    if sec == 'work_authorization' and len(rest) == 1:
        for suf, tail in WA_SUFFIX.items():
            if sub == suf:
                break
            if sub.endswith('_' + suf):
                place = sub[:-len(suf) - 1]
                return f"{head} in {PLACES.get(place) or _cap(place.replace('_', ' '))}{tail}"
        if sub in ('willing_to_relocate', 'remote_from_home_country'):
            return f"{head}, {sub.replace('_', ' ')}"
        return f"{head} in {PLACES.get(sub) or _cap(sub.replace('_', ' '))}"
    leaf = LEAF_LABELS.get(sub) or LEAF_LABELS.get(rest[-1]) or ' '.join(rest).replace('_', ' ')
    if sec == 'experience' and len(rest) == 2 and rest[0] == 'years_by_skill':
        leaf = f"years with {rest[1].replace('_', ' ')}"
    return f'{head}, {leaf}'


# ---------- reading ----------

def _file():
    return paths.f('answers.yaml')


def _data():
    return yaml.safe_load(_file().read_text()) or {}


def _hints():
    """{dotted key: trailing comment} from answers.yaml."""
    out, stack = {}, []
    for line in _file().read_text().splitlines():
        m = re.match(r'^(\s*)([A-Za-z0-9_]+):\s*(.*?)\s*(#.*)?$', line)
        if not m:
            continue
        ind = len(m[1]) // 2
        stack = stack[:ind] + [m[2]]
        if m[4]:
            out['.'.join(stack)] = m[4].lstrip('# ').strip()
    return out


def _type(v):
    if isinstance(v, bool):
        return 'bool'
    if isinstance(v, (int, float)):
        return 'number'
    if isinstance(v, list):
        return 'list'
    if isinstance(v, str) and ('\n' in v.strip() or len(v) > 120):
        return 'long_text'
    return 'text'


def _leaves(d, prefix):
    for k, v in d.items():
        key = f'{prefix}.{k}'
        if isinstance(v, dict) and v:
            yield from _leaves(v, key)
        else:
            yield key, v


def _meta_path():
    return paths.home() / 'data' / 'answer_meta.json'


def _meta():
    p = _meta_path()
    try:
        m = json.loads(p.read_text()) if p.exists() else {}
    except ValueError:
        return {}
    # keyed by the question's meaning today: entries written with older matching rules move to their new key
    return {(answers.norm(v['question']) if v.get('question') else k): v for k, v in m.items() if isinstance(v, dict)}


def _save_meta(m):
    _meta_path().parent.mkdir(parents=True, exist_ok=True)
    _meta_path().write_text(json.dumps(m, ensure_ascii=False, indent=1, sort_keys=True))


def structured():
    """[{key, label, items: [{key, label, value, type, is_ask, empty, hint, source}]}] for every section but learned."""
    data, hints, src = _data(), _hints(), answers.sources()
    out = []
    for sec, v in data.items():
        if sec == 'learned':
            continue
        items = []
        pairs = list(_leaves(v, sec)) if isinstance(v, dict) else [(sec, v)]
        for key, val in pairs:
            items.append({'key': key, 'label': label(key), 'value': val, 'type': _type(val), 'is_ask': val == 'ASK',
                          'empty': val in (None, '', [], {}), 'hint': hints.get(key), 'source': src.get(key)})
        out.append({'key': sec, 'label': LABELS.get(sec) or _cap(sec.replace('_', ' ')), 'items': items})
    return out


def learned(c=None):
    """[{id, norm, question, answer, options, source, created_at, updated_at, uses}] in file order."""
    meta = _meta()
    own = c or db.connect()
    try:
        rows = [{**dict(r), 'key': answers._meaning(own, r)} for r in own.execute(answers.ROWS + 'WHERE q.answer_key IS NULL ORDER BY q.id')]
    finally:
        if not c:
            own.close()
    out = []
    for q, a in answers._learned().items():
        n = answers.norm(q)
        m = meta.get(n) or {}
        hits = [r for r in rows if r['key'] == n]
        opts = m.get('options')
        if opts is None:
            for r in reversed(hits):
                if r['options']:
                    try:
                        opts = json.loads(r['options'])
                    except ValueError:
                        pass
                    break
        confirmed = [r for r in hits if r['confirmed']]
        out.append({'id': n, 'norm': n, 'question': q, 'answer': a, 'options': opts,
                    'source': m.get('source') or ('form' if hits else 'imported'),
                    'created_at': m.get('created_at') or (hits[0]['ts'] if hits else None),
                    'updated_at': m.get('updated_at') or (confirmed[-1]['ts'] if confirmed else None),
                    'uses': len(hits)})
    return out


def listing():
    with db.connect() as c:
        L = learned(c)
        open_q = answers.open_grouped(c)
    S = structured()
    n_items = sum(len(s['items']) for s in S)
    return {'sections': S, 'learned': L, 'open_questions': open_q,
            'counts': {'structured': n_items, 'ask': sum(i['is_ask'] for s in S for i in s['items']),
                       'learned': len(L), 'open_questions': len(open_q)},
            'labels': {'sections': LABELS, 'leaves': LEAF_LABELS}, 'threshold': answers.THRESHOLD}


# ---------- editing ----------

def _similar(question, skip_norm=None):
    key = answers.norm(question)
    return next(((1.0, q, a) for q, a in answers._learned().items() if answers.norm(q) == key and key != skip_norm), None)


def _entry(norm_):
    return next((e for e in learned() if e['norm'] == norm_), None)


def _refuse_secret(question, field_type=None):
    if answers._is_secret(question, field_type):
        raise ValueError(answers.SECRET_MSG)


def add(question, answer, options=None, source='you'):
    """Add a user-written Q&A to `learned`. A similar saved question is returned instead ({duplicate_of}) to update."""
    q, a = str(question or '').strip(), answer
    if isinstance(a, str):
        a = a.strip()
    if not q:
        raise ValueError('question is empty')
    if a in (None, ''):
        raise ValueError('answer is empty')
    if options is not None and not isinstance(options, list):
        raise ValueError('options must be a list')
    _refuse_secret(q)
    if answers.is_followup(q):
        raise ValueError('"If yes, explain" has no meaning alone: write the question it belongs to as well')
    hit = _similar(q)
    if hit:
        return {'ok': False, 'duplicate_of': _entry(answers.norm(hit[1])), 'score': round(hit[0], 2),
                'message': 'A question with the same meaning is already saved: update it instead.'}
    L = answers._learned()
    L[q] = a
    answers._write_learned(L)
    n, t = answers.norm(q), db.now()
    m = _meta()
    m[n] = {'question': q, 'options': options, 'source': source, 'created_at': t, 'updated_at': t}
    _save_meta(m)
    res = {'ok': True, 'entry': _entry(n)}
    # Open form questions that mean the same are answered too (and jobs waiting only on them are unblocked).
    with db.connect() as c:
        same = [r['id'] for r in c.execute(answers.ROWS + "WHERE q.confirmed=0 AND q.answer_key IS NULL "
                                           "AND q.source IN ('needs_you','drafted') ORDER BY q.id") if answers._meaning(c, r) == n]
        r = answers.answer(c, same[0], str(a)) if same else None
    if r:
        res['answered_open'] = {k: r[k] for k in ('answered_questions', 'unblocked_jobs') if k in r}
        # answers.answer saves the form's wording; keep one entry per meaning, preferring the user's own wording
        L = answers._learned()
        if r['saved_as'] != q and r['saved_as'] in L:
            L.pop(r['saved_as'])
            L[q] = a
            answers._write_learned(L)
        res['entry'] = _entry(n)
    return res


def _structured_keys():
    return {k for s in structured() for k in [i['key'] for i in s['items']]}


def update(key=None, norm_=None, answer=None, question=None, options=None):
    """Edit a structured key (key=dotted) or a learned entry (norm=its id)."""
    if answer is None or (isinstance(answer, str) and not answer.strip() and not key):
        raise ValueError('answer is empty')
    if key:
        if key == 'learned' or key.startswith('learned.'):
            raise ValueError('use norm to edit a learned answer')
        if key not in _structured_keys():
            raise KeyError(f'answers.yaml key {key}')
        val = answer.strip() if isinstance(answer, str) else answer
        answers.set_key(key, val, 'you', 'edited on dashboard/chat')
        return {'ok': True, 'key': key, 'label': label(key), 'value': val}
    if not norm_:
        raise ValueError('give key (structured) or norm (learned)')
    L = answers._learned()
    old = next((q for q in L if answers.norm(q) == norm_), None)
    if old is None:
        raise KeyError(f'learned answer {norm_}')
    a = answer.strip() if isinstance(answer, str) else answer
    newq = str(question).strip() if question else old
    if newq != old:
        _refuse_secret(newq)
        hit = _similar(newq, skip_norm=norm_)
        if hit:
            return {'ok': False, 'duplicate_of': _entry(answers.norm(hit[1])), 'score': round(hit[0], 2),
                    'message': 'Another saved question has the same meaning: edit that one instead.'}
    L = {(newq if q == old else q): (a if q == old else v) for q, v in L.items()}
    answers._write_learned(L)
    m = _meta()
    prev = m.pop(norm_, {})
    n = answers.norm(newq)
    m[n] = {**prev, 'question': newq, 'source': prev.get('source') or 'form', 'updated_at': db.now(),
            **({'options': options} if options is not None else {})}
    m[n].setdefault('created_at', None)
    _save_meta(m)
    return {'ok': True, 'entry': _entry(n)}


def clear(key):
    """Set a structured key back to ASK (structured keys are never deleted)."""
    if not key or key not in _structured_keys():
        raise KeyError(f'answers.yaml key {key}')
    answers.set_key(key, 'ASK', 'you', 'cleared on dashboard/chat')
    return {'ok': True, 'key': key, 'label': label(key), 'value': 'ASK'}


def delete(norm_=None, key=None):
    if key:
        raise ValueError(f'{key} is a structured answer: it can be cleared (back to ASK), not deleted')
    if not norm_:
        raise ValueError('norm is required')
    L = answers._learned()
    gone = [q for q in L if answers.norm(q) == norm_]
    if not gone:
        raise KeyError(f'learned answer {norm_}')
    answers._write_learned({q: v for q, v in L.items() if q not in gone})
    m = _meta()
    if m.pop(norm_, None) is not None:
        _save_meta(m)
    return {'ok': True, 'deleted': gone}


def log_question(question, answer=None, job_id=None, options=None, field_type=None):
    """Log a question by hand (e.g. one asked on a call or a form outside the plugin). With an answer, it is saved to
    the bank straight away (like answering it on the Questions page)."""
    q = str(question or '').strip()
    if not q:
        raise ValueError('question is empty')
    _refuse_secret(q, field_type)
    with db.connect() as c:
        if job_id:
            db.get(c, job_id)
        a = answer.strip() if isinstance(answer, str) else answer
        src = 'needs_you' if job_id else 'drafted'
        qid = answers.log(c, job_id, q, None, src, options, field_type)
        c.execute('UPDATE questions SET evidence=? WHERE id=?', ('you: added by hand', qid))
        if a not in (None, ''):
            r = answers.answer(c, qid, str(a))
            return {'ok': True, 'id': qid, **{k: v for k, v in r.items() if k != 'ok'}}
    return {'ok': True, 'id': qid, 'open': True}


# ---------- CLI ----------

def _opts(a):
    args, opt, i = [], {}, 0
    while i < len(a):
        if a[i].startswith('--'):
            opt[a[i][2:]] = a[i + 1] if i + 1 < len(a) else ''; i += 2
        else:
            args.append(a[i]); i += 1
    return args, opt


def _cli(fn):
    def run(a):
        try:
            r = fn(a)
        except (ValueError, KeyError, IndexError) as ex:
            return {'ok': False, 'error': str(ex).strip("'") or 'missing argument'}, 1
        return (r, 1) if isinstance(r, dict) and r.get('ok') is False else r
    return run


def _cmd_list(a):
    r = listing()
    if '--ask' in a:
        r['sections'] = [{**s, 'items': [i for i in s['items'] if i['is_ask']]} for s in r['sections']]
    return r


def _cmd_add(a):
    args, opt = _opts(a)
    return add(args[0], args[1], json.loads(opt['options']) if opt.get('options') else None)


def _cmd_update(a):
    args, opt = _opts(a)
    k = args[0]
    is_key = '.' in k and ' ' not in k and k.split('.')[0] in _data()
    return update(key=k if is_key else None, norm_=None if is_key else k, answer=args[1], question=opt.get('question'),
                  options=json.loads(opt['options']) if opt.get('options') else None)


def _cmd_delete(a):
    return delete(norm_=a[0])


def _cmd_clear(a):
    return clear(a[0])


def _cmd_log(a):
    args, opt = _opts(a)
    return log_question(args[0], args[1] if len(args) > 1 else None, opt.get('job'),
                        json.loads(opt['options']) if opt.get('options') else None)


COMMANDS = {
    'answers-list': (_cli(_cmd_list), 'answers-list [--ask]               the whole answer bank: structured keys (labelled) + learned'),
    'answer-add': (_cli(_cmd_add), "answer-add '<question>' '<answer>' [--options '[..]']   add your own Q&A (refuses near-duplicates)"),
    'answer-update': (_cli(_cmd_update), "answer-update <norm|dotted.key> '<answer>' [--question Q]   edit a saved answer"),
    'answer-delete': (_cli(_cmd_delete), 'answer-delete <norm>               remove a learned answer'),
    'answer-clear': (_cli(_cmd_clear), 'answer-clear <dotted.key>          set a structured answer back to ASK'),
    'question-log': (_cli(_cmd_log), "question-log '<question>' ['<answer>'] [--job <id>]   log a question by hand"),
}


# ---------- dashboard routes ----------

def _b(body):
    return body or {}


ROUTES = [
    ('GET', r'^/api/answers$', lambda params, body: listing()),
    ('GET', r'^/api/answers/labels$', lambda params, body: {'sections': LABELS, 'leaves': LEAF_LABELS}),
    ('POST', r'^/api/answers$', lambda params, body: add(_b(body).get('question'), _b(body).get('answer'), _b(body).get('options'))),
    ('POST', r'^/api/answers/update$', lambda params, body: update(
        key=_b(body).get('key'), norm_=_b(body).get('norm') or _b(body).get('id'), answer=_b(body).get('answer'),
        question=_b(body).get('question'), options=_b(body).get('options'))),
    ('POST', r'^/api/answers/clear$', lambda params, body: clear(_b(body).get('key'))),
    ('POST', r'^/api/answers/delete$', lambda params, body: delete(
        norm_=_b(body).get('norm') or _b(body).get('id'), key=_b(body).get('key'))),
    ('POST', r'^/api/questions$', lambda params, body: log_question(
        _b(body).get('question'), _b(body).get('answer'), _b(body).get('job_id'), _b(body).get('options'),
        _b(body).get('field_type'))),
]
