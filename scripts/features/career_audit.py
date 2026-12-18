"""Career audit: requirements that recur across your matched jobs, split by what facts.yaml already shows.

Looks at jobs scored in the last 60 days with fit >= maybe_fit. Terms come from each job's out/<job>/keywords.json
(required / preferred, with synonyms). For a job without that file, short skill names are picked out of its knockouts.json
and the free-text `gaps` / `must_haves_met` / `knockouts` / `requirements` in fit_reasons; remarks about pay, location,
years or the posting are not skills and are skipped. Each term counts once per job, then is classified against facts.yaml:
  have        appears in facts.yaml (any text or skill item)
  maybe_have  a close variant appears ("A/B tests" vs "A/B testing", most words of a phrase, an acronym)
  gaps        not in facts.yaml
Nothing is ever added to facts.yaml. "I have this" on a gap creates a Questions suggestion (answer_key facts_gap.<term>);
the user's description is written to data/facts_additions.md for them to merge into facts.yaml themselves.

GET  /api/audit[?days=60]   -> {window_days, min_fit, jobs_considered, jobs_with_keywords, gaps, maybe_have, strengths, actions}
POST /api/audit/gap {term}  -> {ok, question_id, question}
CLI: audit [days] | audit-ask '<term>'
"""
import datetime as dt, difflib, json, re

import db, paths

WINDOW_DAYS = 60
TOP_GAPS, TOP_STRENGTHS = 15, 10
KEY_PREFIX = 'facts_gap.'
STOP = set('''a an and or of the to in on for with from by as at into our your their its experience experienced
knowledge skills skill ability strong proven solid good excellent hands understanding familiarity working plus years year
yrs level using use'''.split())
NO = re.compile(r"(no|n|nope|none|not really|i don'?t|i do not|no experience|not yet)[.!]?", re.I)
YES_ONLY = re.compile(r"(yes|y|yep|yeah|i do|i have|i have this|sure)[.!]?", re.I)


def _norm(s):
    s = re.sub(r'\s+', ' ', str(s or '').lower().replace('‑', '-')).strip(' .,;:!?"\'')
    return s


def _key(term):
    k = _norm(term)
    k = re.sub(r'\s*\((?:required|preferred|must|nice to have)\)$', '', k)
    if len(k) > 4 and k.endswith('s') and not k.endswith('ss'):
        k = k[:-1]
    return k


def slug(term):
    return re.sub(r'[^a-z0-9]+', '_', _norm(term)).strip('_')[:60]


def _stem(w):
    for suf in ('ations', 'ation', 'ments', 'ment', 'ings', 'ing', 'ers', 'er', 'ies', 'es', 'ed', 's'):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[:-len(suf)]
    return w


def _job_dir(jid):
    return paths.out_dir() / re.sub(r'[^A-Za-z0-9_.-]+', '_', jid)


# words that mark a scoring remark, not a skill: logistics, the posting itself, or a sentence
_REMARK = re.compile(r"""\b(?:years?|yrs?|months?|salary|pay|paid|budget range|floor|rate|location|locations|relocat\w+|visa|sponsor\w*|
on-?site|remote|hybrid|office|commut\w*|travel|time ?zone|nationality|citizen\w*|authori[sz]\w+|eligib\w+|permit|whatsapp|telegram|
post(?:ed|ing)|repost\w*|stale|agency|deadline|notice|hours|contract|seniority|senior|junior|overqualified|underqualified|degree|
role|job|company|employer|team size|candidate|recruiter|description|unclear|unknown|unspecified|fit|match\w*|overlap|
is|are|was|were|be|has|have|had|you|your|they|it|but|may|might|would|could|should|not|never|only|than|asks?|wants?|prefers?|
mentions?|seems?|leans?|most|mostly|few|less|more|too|very|below|above|within|because|if|when|which|that|this|there)\b""", re.I | re.X)


def _clean_phrase(s):
    """The skill named in a free-text reason ("No Kubernetes experience" -> "kubernetes"), or None when it is a remark
    ("Salary below your floor", "Role leans more to operations")."""
    s = re.sub(r'\s*\([^)]*\)', '', _norm(s))
    s = re.sub(r'^(?:no|lacks?|lacking|missing|limited|without|requires?|required|needs?|must have|some|basic|strong|proven)\s+', '', s)
    s = re.sub(r'\s+(?:experience|exp|skills?|knowledge|background|required|preferred)$', '', s)
    s = s.strip(' .,;:')
    if not s or len(s) > 40 or len(s.split()) > 4 or re.search(r'[,;:!?]|\s[-\u2013]\s|\d+\s?[+%]', s) or _REMARK.search(s):
        return None
    return s


def _terms_for_job(jid, reasons):
    """[(display term, tier, synonyms)] for one job, each term once."""
    out = []
    d = _job_dir(jid)
    kw_file = d / 'keywords.json'
    has_kw = False
    if kw_file.exists():
        try:
            kw = json.loads(kw_file.read_text())
            has_kw = True
            for tier in ('required', 'preferred'):
                for it in kw.get(tier) or []:
                    it = it if isinstance(it, dict) else {'term': it}
                    if str(it.get('term', '')).strip():
                        out.append((str(it['term']).strip(), tier, [str(x) for x in it.get('synonyms') or []]))
        except (ValueError, AttributeError):
            pass
    ko = d / 'knockouts.json'
    if not out and ko.exists():
        try:
            data = json.loads(ko.read_text())
            items = data if isinstance(data, list) else data.get('knockouts') or data.get('items') or []
            for it in items:
                t = it if isinstance(it, str) else (it.get('term') or it.get('requirement') or it.get('text') or '')
                if (p := _clean_phrase(t)):
                    out.append((p, 'required', []))
        except (ValueError, AttributeError):
            pass
    for k in () if has_kw and out else ('gaps', 'must_haves_met', 'knockouts', 'requirements'):
        v = (reasons or {}).get(k) or []
        for t in [v] if isinstance(v, str) else v:
            if isinstance(t, str) and (p := _clean_phrase(t)):
                out.append((p, 'required', []))
    seen, uniq = set(), []
    for t, tier, syn in out:
        k = _key(t)
        if k and k not in seen:
            seen.add(k)
            uniq.append((t, tier, syn))
    return uniq, has_kw


class _Facts:
    def __init__(self):
        import ats, facts
        self._has = ats._has
        try:
            b = facts.Bank()
        except FileNotFoundError:
            b = None
        # what the facts show, minus the lists of things the user must NOT claim
        shown = {k: v for k, v in (b.facts if b else {}).items() if k not in ('avoid_claims', 'claim_rules')}
        self.corpus = ats._norm('\n'.join(facts._walk(shown, [])))
        self.items = sorted(b.skill_items.values(), key=str.lower) if b else []
        self.words = {w.lower().strip(".'-/") for w in facts.WORD.findall(self.corpus)}
        self.stems = {_stem(w) for w in self.words}
        self.avoid = [a.lower() for a in (b.avoid if b else [])]

    def have(self, term, syn=()):
        for t in (term, *syn):
            k = _norm(t)
            if k and (self._has(self.corpus, k) or self._has(self.corpus, _key(k)) or self._has(self.corpus, _key(k) + 's')):
                return True
        return False

    def close(self, term):
        """Closest thing facts.yaml has, for a 'maybe you have this' hint, or None."""
        k = _key(term)
        low = {i.lower(): i for i in self.items}
        m = difflib.get_close_matches(k, list(low), n=1, cutoff=0.8)
        if m:
            return low[m[0]]
        toks = [w for w in re.findall(r"[a-z0-9+#./-]+", k) if w not in STOP and len(w) > 2]
        if len(toks) == 1 and _stem(toks[0]) in self.stems and len(_stem(toks[0])) >= 4:
            w = next(x for x in sorted(self.words) if _stem(x) == _stem(toks[0]))
            return w
        if len(toks) >= 2:
            hit = [w for w in toks if w in self.words or _stem(w) in self.stems]
            if len(hit) >= max(2, round(len(toks) * 2 / 3)):
                return ', '.join(hit)
            acro = ''.join(w[0] for w in toks)
            if len(acro) >= 2 and (acro in self.words or acro + 's' in self.words):
                return acro.upper()
        return None

    def avoided(self, term):
        k = _norm(term)
        return any(a == k or re.search(r'(?<![a-z0-9])' + re.escape(a) + r'(?![a-z0-9])', k) for a in self.avoid)


def _state_file():
    return paths.home() / 'data' / 'career_audit.json'


def _state():
    p = _state_file()
    try:
        return json.loads(p.read_text())
    except (FileNotFoundError, ValueError):
        return {'asked': {}}


def _save_state(s):
    p = _state_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(s, ensure_ascii=False, indent=1))


def _question_states(c):
    out = {}
    for r in c.execute("SELECT answer_key, answer, confirmed FROM questions WHERE answer_key LIKE ? ORDER BY id",
                       (KEY_PREFIX + '%',)):
        s = r['answer_key'][len(KEY_PREFIX):]
        if not r['confirmed']:
            out[s] = 'asked'
        else:
            out[s] = 'declined' if NO.fullmatch((r['answer'] or '').strip()) else 'confirmed'
    return out


def audit(days=WINDOW_DAYS):
    import rules
    prof = rules.profile()
    min_fit = (prof.get('thresholds') or {}).get('maybe_fit', 55)
    since = (dt.datetime.now().astimezone() - dt.timedelta(days=int(days))).isoformat(timespec='seconds')
    F = _Facts()
    agg = {}
    with db.connect() as c:
        rows = c.execute("SELECT id, title, company, fit_score, fit_reasons, found_at FROM jobs WHERE fit_score >= ? "
                         "AND found_at >= ? AND status NOT IN ('duplicate', 'filtered_out') ORDER BY fit_score DESC",
                         (min_fit, since)).fetchall()
        qstate = _question_states(c)
    with_kw = 0
    for r in rows:
        try:
            reasons = json.loads(r['fit_reasons']) if r['fit_reasons'] else {}
        except ValueError:
            reasons = {}
        terms, has_kw = _terms_for_job(r['id'], reasons if isinstance(reasons, dict) else {})
        with_kw += has_kw
        for t, tier, syn in terms:
            a = agg.setdefault(_key(t), {'term': t, 'jobs': 0, 'required': 0, 'preferred': 0, 'synonyms': set(), 'examples': []})
            a['jobs'] += 1
            a[tier] += 1
            a['synonyms'].update(syn)
            if len(a['examples']) < 3:
                a['examples'].append({'job_id': r['id'], 'title': r['title'], 'company': r['company'], 'fit': r['fit_score']})
    have, maybe, gaps = [], [], []
    for k, a in agg.items():
        row = {'term': a['term'], 'jobs': a['jobs'], 'required': a['required'], 'preferred': a['preferred'],
               'examples': a['examples']}
        if F.have(a['term'], sorted(a['synonyms'])):
            have.append(row)
            continue
        close = F.close(a['term'])
        if close:
            maybe.append({**row, 'closest': close})
            continue
        st = qstate.get(slug(a['term']), 'open')
        gaps.append({**row, 'slug': slug(a['term']), 'status': st, 'avoid': F.avoided(a['term']),
                     'can_confirm': st in ('open', 'asked') and not F.avoided(a['term'])})
    rank = lambda x: (-x['jobs'], -x['required'], x['term'].lower())  # noqa: E731
    have.sort(key=rank); maybe.sort(key=rank); gaps.sort(key=rank)
    res = {'window_days': int(days), 'min_fit': min_fit, 'jobs_considered': len(rows), 'jobs_with_keywords': with_kw,
           'terms_seen': len(agg), 'gaps': gaps[:TOP_GAPS], 'maybe_have': maybe[:TOP_GAPS], 'strengths': have[:TOP_STRENGTHS],
           'generated_at': db.now()}
    res['actions'] = actions(res)
    return res


def actions(r):
    """Up to three plain suggestions, most useful first, each once. Never suggests claiming something the facts don't show."""
    if not r['jobs_considered']:
        return [f'No matched jobs from the last {r["window_days"]} days yet. Run /job-hunt:daily in Claude to find and score jobs (or '
                'paste one into Resume Studio); once a few score well, this page shows what they keep asking for.']
    if not r['terms_seen']:
        return ['Your matched jobs have no requirement lists yet. Run /job-hunt:daily in Claude, or tailor a resume to one of them: '
                'tailoring lists each job\'s requirements, and this page compares them with your facts.']
    out = []
    open_gaps = [g for g in r['gaps'] if g['can_confirm'] and g['jobs'] >= 2] or [g for g in r['gaps'] if g['can_confirm']]
    if open_gaps:
        g = open_gaps[0]
        out.append(f'Check "{g["term"]}" ({g["jobs"]} of your matched jobs ask for it). If you really have it, click '
                   '"I have this" and describe where you used it; it goes to facts_additions.md for you to add to facts.yaml.')
    if r['maybe_have']:
        m = r['maybe_have'][0]
        out.append(f'{m["jobs"]} job{"s" if m["jobs"] != 1 else ""} ask for "{m["term"]}" and your facts say "{m["closest"]}". If they mean the same thing, '
                   "use the job's wording in a bullet or skill item in facts.yaml so the requirement is visibly covered.")
    if r['strengths']:
        top = ', '.join(s['term'] for s in r['strengths'][:3])
        out.append(f'Lead with {top}: they are your most-demanded proven strengths. Put them early in the summary and core skills.')
    hard = [g for g in r['gaps'] if g['avoid'] or g['status'] == 'declined']
    if hard and len(out) < 3:
        g = hard[0]
        out.append(f'"{g["term"]}" appears in {g["jobs"]} jobs and you don\'t have it: a short course or certification could '
                   'help, or narrow the role families that require it.')
    if r['jobs_considered'] and r['jobs_with_keywords'] < r['jobs_considered'] / 2 and len(out) < 3:
        out.append(f'Only {r["jobs_with_keywords"]} of {r["jobs_considered"]} matched jobs have a list of requirements; tailor more jobs '
                   'so the audit sees their requirements.')
    if len(out) < 3 and r['jobs_considered'] < 10:
        n = r['jobs_considered']
        out.append(f'This is based on {n} job{"s" if n != 1 else ""}. Look again after the next few daily runs: patterns get clearer with more jobs.')
    return out[:3]


def ask(term):
    """'I have this' on a gap: a Questions suggestion the user confirms with a description."""
    import answers
    r = audit()
    g = next((x for x in r['gaps'] if _key(x['term']) == _key(term)), None)
    if not g:
        raise ValueError(f'"{term}" is not an open gap in the current audit')
    if g['avoid']:
        raise ValueError(f'"{g["term"]}" is on your avoid_claims list in facts.yaml')
    ex = ', '.join(f"{e['title']} at {e['company']}" for e in g['examples'])
    q = (f'Do you have experience with {g["term"]}? It appeared in {g["jobs"]} matched job{"s" if g["jobs"] != 1 else ""}. '
         'If yes, say where and how you used it (one or two true sentences); if not, answer "No".')
    with db.connect() as c:
        qid = answers.suggest(c, KEY_PREFIX + g['slug'], q, '', 'career audit', evidence=f'e.g. {ex}')
    s = _state()
    s.setdefault('asked', {})[g['slug']] = {'term': g['term'], 'jobs': g['jobs'], 'examples': g['examples'], 'at': db.now()}
    _save_state(s)
    return {'ok': True, 'question_id': qid, 'question': q}


def additions_file():
    return paths.home() / 'data' / 'facts_additions.md'


HEADER = """# Facts to add (from the career audit)

Nothing here is on your resume yet. For each entry, add only what is true to facts.yaml yourself: a skill item under
`skills`, or a bullet under the job where you used it. Then run `jh.py validate-facts`, and delete the entry here.
"""


def on_answer(c, q, text):
    """answers.answer hook for facts_gap.* suggestions. 'No' records a decline; a description goes to facts_additions.md."""
    s = q['answer_key'][len(KEY_PREFIX):]
    info = _state().get('asked', {}).get(s) or {'term': s.replace('_', ' '), 'jobs': None, 'examples': []}
    text = text.strip()
    if NO.fullmatch(text):
        c.execute('UPDATE questions SET answer=?, confirmed=1 WHERE id=?', (text, q['id']))
        db.event(c, None, 'career_audit', {'term': info['term'], 'answer': 'no'})
        return {'ok': True, 'saved_as': None, 'declined': True, 'answered_questions': 1, 'unblocked_jobs': []}
    if YES_ONLY.fullmatch(text) or len(text) < 12:
        raise ValueError(f'Describe where and how you used {info["term"]} (one or two true sentences), so it can be '
                         'added to facts.yaml accurately. Or answer "No".')
    import ats
    if ats.injection_hits(text):
        raise ValueError('That text reads as an instruction to AI screeners; describe your experience for a person.')
    p = additions_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    seen = f"appeared in {info['jobs']} matched jobs" if info.get('jobs') else 'from the career audit'
    ex = '; '.join(f"{e['title']} at {e['company']}" for e in info.get('examples') or [])
    entry = (f"\n## {info['term']} ({db.now()[:10]})\n- {seen.capitalize()}{f', e.g. {ex}' if ex else ''}.\n"
             f"- Your description: {text}\n- Where it could go: a skill item in facts.yaml `skills`, and/or a bullet under the "
             "job where you used it (keep the wording true; numbers only if you can back them up).\n")
    with p.open('a') as f:
        if p.stat().st_size == 0:
            f.write(HEADER)
        f.write(entry)
    c.execute('UPDATE questions SET answer=?, confirmed=1 WHERE id=?', (text, q['id']))
    db.event(c, None, 'career_audit', {'term': info['term'], 'answer': 'recorded', 'file': 'data/facts_additions.md'})
    return {'ok': True, 'saved_as': 'data/facts_additions.md', 'declined': False, 'answered_questions': 1,
            'unblocked_jobs': [], 'note': 'Not added to facts.yaml: merge it yourself, then run validate-facts.'}


def _cli_audit(args):
    return audit(int(args[0]) if args and args[0].isdigit() else WINDOW_DAYS)


def _cli_ask(args):
    if not args:
        return {'error': "usage: audit-ask '<term>'"}, 2
    return ask(' '.join(args))


COMMANDS = {
    'audit': (_cli_audit, 'audit [days]                         career audit: recurring requirements you have / may have / lack'),
    'audit-ask': (_cli_ask, "audit-ask '<term>'                   \"I have this\" on a gap: asks you to confirm in Questions"),
}
ROUTES = [('GET', r'^/api/audit$', lambda params, body: audit(int(params.get('days') or WINDOW_DAYS))),
          ('POST', r'^/api/audit/gap$', lambda params, body: ask((body or {}).get('term') or ''))]
ANSWER_HANDLERS = {KEY_PREFIX: on_answer}
