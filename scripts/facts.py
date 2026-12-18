"""Resume facts (facts.yaml), the fact bank, spec resolution and the truth check.

A resume "spec" (a base variant in facts.yaml, or a per-job tailoring) may only:
  * pick, drop and reorder jobs' group headings and bullets that exist in facts.yaml
    (a bullet may appear under any heading of its own job, never under another job);
  * pick and reorder skill items that exist in facts.yaml;
  * rewrite free-text fields (title, sub, summary, core, job title, job intro, skill group names)
    using only words, numbers, names and terms that already appear somewhere in facts.yaml.

Spec format:
  base: <variant name>            # optional: start from a variant in facts.yaml
  file: <pdf base name>           # optional
  title / sub / summary: str
  core: str (comma list) or list
  jobs: [{job: <id>, title?: str, intro?: str,
          groups?: [{head: <job.group id | heading text>, bullets: [<id | exact text>, ...]}],
          bullets?: [<id | exact text>, ...]}]
  skills: [[group name, [item, ...]], ...]     or   skill_groups: [<facts skills key>, ...]
  show: {publications: bool, certifications: bool, photo: bool}
  max_pages: int (default 2)
Bullet ids: <job>.<key> for direct bullets, <job>.<group>.<key> for group bullets. Heading ids: <job>.<group>.
"""
import copy, json, re, sys
from pathlib import Path
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths  # noqa: E402

# Claims that need evidence: rejected in free text unless facts.yaml itself contains the term.
EVIDENCE_TERMS = [r"\bbachelor'?s?\b", r"\bmaster'?s\b", r'\bMBA\b', r'\bPh\.?\s?D\b', r'\bdoctorate\b', r'\bcertified\b',
                  r'\bcertification\b', r'\blicensed\b', r'\bchartered\b', r'\bPMP\b', r'\bPRINCE2\b', r'\bITIL\b', r'\bCPA\b',
                  r'\bCFA\b', r'\bACCA\b', r'\bCISSP\b', r'\bCISA\b', r'\bSix Sigma\b', r'\bScrum Master\b', r'\bCSM\b',
                  r'\bAWS Certified\b', r'\bfluent\b', r'\bnative\b']
FUNCTION_WORDS = set('''a an and or the of to in on for with from by as at into over under across through about
is are was were be been being has have had do does did will would can could should may might must
this that these those it its their them they who whom which what where when while than then
not no nor but so also both each every all any some more most less least very only own same such
up down out off again further once here there why how per via plus within without between during before after
including include includes using use uses used based level levels years year months month day days'''.split())
WORD = re.compile(r"[A-Za-z][A-Za-z0-9+#./'-]*")
NUM = re.compile(r'\d[\d,.]*\+?%?')


def load(path=None):
    p = Path(path) if path else paths.f('facts.yaml')
    return yaml.safe_load(p.read_text())


def split_items(s):
    """Split a comma list, ignoring commas inside parentheses."""
    if isinstance(s, list):
        return [x.strip() for x in s if str(x).strip()]
    out, buf, depth = [], '', 0
    for ch in s or '':
        depth += (ch == '(') - (ch == ')')
        if ch == ',' and depth == 0:
            out.append(buf.strip()); buf = ''
        else:
            buf += ch
    if buf.strip():
        out.append(buf.strip())
    return out


def _walk(x, acc):
    if isinstance(x, str):
        acc.append(x)
    elif isinstance(x, dict):
        for v in x.values():
            _walk(v, acc)
    elif isinstance(x, (list, tuple)):
        for v in x:
            _walk(v, acc)
    return acc


class Bank:
    def __init__(self, facts=None):
        self.facts = facts if facts is not None else load()
        F = self.facts
        self.jobs = {j['id']: j for j in F.get('jobs') or []}
        self.bullets = {}     # id -> (job_id, text)
        self.heads = {}       # id -> (job_id, text, url)
        for jid, j in self.jobs.items():
            for k, t in (j.get('bullets') or {}).items():
                self.bullets[f'{jid}.{k}'] = (jid, t)
            for g in j.get('groups') or []:
                self.heads[f"{jid}.{g['id']}"] = (jid, g['head'], g.get('url'))
                for k, t in (g.get('bullets') or {}).items():
                    self.bullets[f"{jid}.{g['id']}.{k}"] = (jid, t)
        self.bullet_text = {}
        for bid, (jid, t) in self.bullets.items():
            self.bullet_text.setdefault((jid, t), bid)
        self.head_text = {(jid, t): hid for hid, (jid, t, _) in self.heads.items()}
        items = []
        for g in (F.get('skills') or {}).values():
            items += split_items(g.get('items'))
        for v in (F.get('variants') or {}).values():
            items += split_items(v.get('core', ''))
            for _, its in v.get('skills') or []:
                items += split_items(its)
        self.skill_items = {i.lower(): i for i in items}
        self.corpus_text = '\n'.join(_walk(F, []))
        self.words = {w.lower().strip(".'-/") for w in WORD.findall(self.corpus_text)}
        self.numbers = {n.rstrip('.,') for n in NUM.findall(self.corpus_text)}
        self.numbers_loose = {n.rstrip('+%') for n in self.numbers}
        self.avoid = list(F.get('avoid_claims') or [])
        self.claim_rules = list(F.get('claim_rules') or [])

    # ---------- views ----------
    def dump(self):
        F = self.facts
        return {
            'variants': {k: {f: v.get(f) for f in ('title', 'sub', 'file')} for k, v in (F.get('variants') or {}).items()},
            'jobs': {jid: {'title': j.get('title'), 'company': j.get('company'), 'dates': f"{j.get('start')} - {j.get('end')}"}
                     for jid, j in self.jobs.items()},
            'heads': {hid: t for hid, (_, t, _) in self.heads.items()},
            'bullets': {bid: t for bid, (_, t) in self.bullets.items()},
            'skill_groups': {k: g.get('name') for k, g in (F.get('skills') or {}).items()},
            'skill_items': sorted(self.skill_items.values(), key=str.lower),
            'avoid_claims': self.avoid,
        }

    def variant(self, name):
        v = (self.facts.get('variants') or {}).get(name)
        if v is None:
            raise ValueError(f'unknown variant {name}')
        return v

    def merged(self, spec):
        """Spec with fields defaulted from its base variant."""
        base = self.variant(spec['base']) if spec.get('base') else {}
        m = copy.deepcopy(base)
        for k, v in spec.items():
            if k != 'base':
                m[k] = v
        return m

    # ---------- resolution ----------
    def _bullet(self, jid, b):
        if b in self.bullets:
            bj, t = self.bullets[b]
            if bj != jid:
                raise ValueError(f'bullet {b} belongs to job {bj}, not {jid}')
            return t
        if (jid, b) in self.bullet_text:
            return b
        raise ValueError(f'bullet not in facts.yaml for job {jid} (use an id or exact text): {b[:90]}')

    def _head(self, jid, h):
        if h in self.heads:
            hj, t, u = self.heads[h]
            if hj != jid:
                raise ValueError(f'heading {h} belongs to job {hj}, not {jid}')
            return t, u
        if (jid, h) in self.head_text:
            _, t, u = self.heads[self.head_text[(jid, h)]]
            return t, u
        raise ValueError(f'unknown heading for job {jid}: {h}')

    def resolve(self, spec):
        """Spec -> render model. Raises ValueError on anything not in facts.yaml."""
        F = self.facts
        m = self.merged(spec)
        exp = []
        for je in m.get('jobs') or [{'job': j} for j in self.jobs]:
            jid = je['job']
            if jid not in self.jobs:
                raise ValueError(f'unknown job {jid}')
            J = self.jobs[jid]
            groups = [(*self._head(jid, g['head']), [self._bullet(jid, b) for b in g.get('bullets') or []])
                      for g in je.get('groups') or []]
            exp.append(dict(title=je.get('title') or J.get('title'), company=J.get('company'), location=J.get('location'),
                            start=J.get('start'), end=J.get('end'), intro=je.get('intro'),
                            groups=groups, bullets=[self._bullet(jid, b) for b in je.get('bullets') or []]))
        if m.get('skills'):
            skills = []
            for name, items in m['skills']:
                its = split_items(items)
                for it in its:
                    if it.lower() not in self.skill_items:
                        raise ValueError(f'skill not in facts.yaml: {it}')
                skills.append((name, ', '.join(i for i in its)))
        else:
            S = F.get('skills') or {}
            keys = m.get('skill_groups') or list(S)
            for k in keys:
                if k not in S:
                    raise ValueError(f'unknown skill group {k}')
            skills = [(S[k]['name'], ', '.join(split_items(S[k]['items']))) for k in keys]
        show = {'publications': True, 'certifications': True, 'photo': False, **(m.get('show') or {})}
        P = F['person']
        return dict(name=P['name'], title=m.get('title') or P.get('headline', ''), sub=m.get('sub', ''),
                    contact=P.get('contact') or [], contact_split=P.get('contact_split', 4),
                    photo=P.get('photo') if show['photo'] else None,
                    summary=m.get('summary', ''), core=', '.join(split_items(m.get('core', ''))),
                    experience=exp, skills=skills, education=F.get('education') or [],
                    certifications=F.get('certifications') or [] if show['certifications'] else [],
                    publications=F.get('publications') or [] if show['publications'] else [],
                    languages=F.get('languages'), max_pages=m.get('max_pages', 2),
                    file=m.get('file') or re.sub(r'\W+', '-', P['name']).strip('-') + '-Resume')

    # ---------- truth check ----------
    def _unknown_words(self, text):
        bad = []
        for t in WORD.findall(text):
            w = t.lower().strip(".'-/")
            if len(w) < 3 or w in FUNCTION_WORDS or w in self.words:
                continue
            forms = {w[:-1], w[:-2], w[:-3], w + 's', w + 'ed', w + 'ing', w[:-3] + 'e', w[:-2] + 'e', w[:-1] + 'ed',
                     w[:-3] + 'y', w[:-1] + 'd'}
            if not (forms & self.words):
                bad.append(t)
        return bad

    def check_avoid(self, field, text, errors):
        for term in self.avoid:
            if re.search(r'(?<![A-Za-z])' + re.escape(term) + r'(?![A-Za-z])', text or '', re.I):
                errors.append(f'{field}: "{term}" is on the avoid list in facts.yaml')

    def check_text(self, field, text, errors, warnings):
        if not text:
            return
        self.check_avoid(field, text, errors)
        import ats
        for hit in ats.injection_hits(text):
            errors.append(f'{field}: "{hit}" reads as an instruction to AI screeners; resumes must address people only')
        for pat in EVIDENCE_TERMS:
            if re.search(pat, text, re.I) and not re.search(pat, self.corpus_text, re.I):
                errors.append(f'{field}: claim "{re.search(pat, text, re.I).group(0)}" has no evidence in facts.yaml')
        for n in NUM.findall(text):
            n = n.rstrip('.,')
            if n not in self.numbers and n.rstrip('+%') not in self.numbers_loose:
                errors.append(f'{field}: number "{n}" does not appear in facts.yaml')
        for r in self.claim_rules:
            for sent in re.split(r'(?<=[.;])\s+', text):
                if r['when'].lower() in sent.lower() and re.search(r['forbid'], sent, re.I) and \
                        not re.search(r.get('unless', r'(?!x)x'), sent, re.I):
                    errors.append(f"{field}: {r.get('message', 'claim rule')} (\"{sent[:80]}\")")
        unk = self._unknown_words(text)
        hard = sorted({u for u in unk if u[0].isupper() or re.search(r'\d|[+#]', u)})
        soft = sorted({u for u in unk if u not in hard})
        if hard:
            errors.append(f'{field}: names/terms not in facts.yaml: {hard}')
        if soft:
            warnings.append(f'{field}: new wording (check meaning): {soft}')

    def check(self, spec):
        errors, warnings = [], []
        try:
            if spec.get('base'):
                self.variant(spec['base'])
            model = self.resolve(spec)
        except ValueError as ex:
            return {'ok': False, 'errors': [str(ex)], 'warnings': []}
        for f in ('title', 'sub', 'summary'):
            if f in spec:
                self.check_text(f, spec[f], errors, warnings)
        if 'core' in spec:
            for it in split_items(spec['core']):
                if it.lower() not in self.skill_items:
                    self.check_text(f'core item "{it}"', it, errors, warnings)
                else:
                    self.check_avoid(f'core item "{it}"', it, errors)
        for je in spec.get('jobs') or []:
            for f in ('title', 'intro'):
                if je.get(f):
                    self.check_text(f"{je['job']}.{f}", je[f], errors, warnings)
        for name, xs in spec.get('skills') or []:
            self.check_text(f'skill group "{name}"', name, errors, warnings)
            for it in xs:
                self.check_avoid(f'skill "{it}"', it, errors)
        n = sum(len(e['bullets']) + sum(len(g[2]) for g in e['groups']) for e in model['experience'])
        if n < 6:
            warnings.append(f'only {n} bullets; the resume may look thin')
        return {'ok': not errors, 'errors': errors, 'warnings': warnings}


def validate_facts(facts):
    """Structural checks for facts.yaml, plus: every base variant must pass its own truth check."""
    errs = []
    for k in ('person', 'jobs'):
        if k not in facts:
            errs.append(f'missing top-level key: {k}')
    if errs:
        return errs
    P = facts['person']
    for k in ('name', 'contact'):
        if not P.get(k):
            errs.append(f'person.{k} missing')
    ids = set()
    for j in facts['jobs']:
        if not j.get('id'):
            errs.append(f"job without id: {j.get('title')}"); continue
        if j['id'] in ids:
            errs.append(f"duplicate job id {j['id']}")
        ids.add(j['id'])
        for k in ('title', 'company', 'start', 'end'):
            if not j.get(k):
                errs.append(f"job {j['id']}: missing {k}")
    b = Bank(facts)
    import ats
    errs += [f'"{h}" reads as an instruction to AI screeners; remove it' for h in ats.injection_hits(b.corpus_text)]
    for name in (facts.get('variants') or {}):
        r = b.check({'base': name})
        if not r['ok']:
            errs += [f'variant {name}: {e}' for e in r['errors']]
    return errs


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['bank']:
        print(json.dumps(Bank().dump(), ensure_ascii=False, indent=1))
    elif a[:1] == ['check'] and len(a) == 2:
        r = Bank().check(json.loads(Path(a[1]).read_text()) if a[1].endswith('.json') else yaml.safe_load(Path(a[1]).read_text()))
        print(json.dumps(r, ensure_ascii=False, indent=1)); sys.exit(0 if r['ok'] else 1)
    elif a[:1] == ['validate']:
        errs = validate_facts(load(a[1] if len(a) > 1 else None))
        print(json.dumps({'ok': not errs, 'errors': errs}, indent=1)); sys.exit(0 if not errs else 1)
    else:
        print('usage: facts.py bank | check <spec.json|yaml> | validate [facts.yaml]')
