"""Resume facts (facts.yaml), the fact bank, spec resolution and the truth check.

A resume "spec" (a base variant in facts.yaml, or a per-job tailoring) may only:
  * pick, drop and reorder jobs' group headings and bullets that exist in facts.yaml
    (a bullet may appear under any heading of its own job, never under another job);
  * pick and reorder skill items that exist in facts.yaml;
  * rewrite free-text fields (title, sub, summary, core, job title, job intro, skill group names)
    using only words, numbers, names and terms that already appear somewhere in facts.yaml.
    Numbers are compared by value and unit, however they are written: "20%" = "20 percent" = "twenty percent" and
    "$2M" = "2 million dollars", but "20%" is not "20 people" and "$2M" is not "EUR 2M". Years of experience may also be
    worked out from the job dates. A title may not use a level (Senior, Manager, Director...) the person never held.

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
import copy, datetime as dt, json, re, sys
from pathlib import Path
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ats, paths  # noqa: E402

# Claims that need evidence: (claim, what in facts.yaml backs it). Rejected in free text otherwise.
_same = [r'\bMBA\b', r'\bchartered\b', r'\bPMP\b', r'\bPRINCE2\b', r'\bITIL\b', r'\bCPA\b', r'\bCFA\b', r'\bACCA\b', r'\bCISSP\b',
         r'\bCISA\b', r'\bSix Sigma\b', r'\bScrum Master\b', r'\bCSM\b', r'\bAWS Certified\b', r'\bboard[- ]certified\b']
EVIDENCE = [(p, p) for p in _same] + [(asks, shows) for asks, shows in ats.DEGREES] + [
    (r'\bcertifi(?:ed|cation|cate)s?\b', r'certifi|licen[cs]|diploma|accredit'),
    (r'\blicen[cs]ed\b', r'licen[cs]|\bregistered\b|\bRN\b|\bCDL\b|\bHGV\b|\badmitted to\b'),
    (r'\bregistered\s+(?:nurse|midwife)\b', r'\bregistered\s+(?:nurse|midwife)|\bRN\b|\bNMC\b|\bRM\b'),
    (r'\baward[- ]winning\b', r'\bawards?\b|\bprize\b|\bwinner\b|\bwon\b'), (r'\b(?:security[- ])?clear(?:ance|ed)\b', r'\bclear(?:ance|ed)\b'),
    (r'\bfluent(?:ly)?\b', r'\bfluent|\bnative|\bbilingual|\bmother tongue|\bC[12]\b'), (r'\bbilingual\b', r'\bbilingual|\bfluent|\bnative|\bmother tongue|\bC[12]\b'),
    (r'\bnative\s+(?:\w+\s+)?speaker|\bnative(?:ly)?\s+in\b', r'\bnative\b(?!\s+app)|\bmother tongue')]

# Level words a title may only use when the person held that level.
LEVELS = {'senior': r'senior|sr', 'lead': r'lead|leader', 'principal': r'principal', 'supervisor': r'supervisor', 'manager': r'manager|mgr',
          'head': r'head', 'director': r'director', 'vice president': r'vice[- ]president|vp|svp|evp', 'chief': r'chief|c[eftoim]o|coo|chro',
          'president': r'(?<!vice )(?<!vice-)president', 'founder': r'(?:co-?)?founder'}
_LEVEL = {k: re.compile(r'\b(?:' + v + r')\b', re.I) for k, v in LEVELS.items()}

# Products and tools: naming one is always a claim, also in lower case or at the start of a sentence.
TOOLS = set("""python java javascript typescript golang kotlin php perl matlab sql mysql postgresql mongodb redis kafka hadoop
airflow dbt snowflake databricks bigquery redshift tableau qlik kubernetes docker terraform ansible jenkins git github gitlab
aws azure gcp linux pytorch tensorflow django angular vue graphql figma sketchup invision photoshop illustrator indesign lightroom
canva autocad revit solidworks catia ansys jira confluence asana trello clickup salesforce hubspot zendesk marketo mailchimp
hootsuite semrush ahrefs shopify woocommerce magento wordpress sap netsuite quickbooks xero freshbooks myob workday bamboohr
greenhouse successfactors peoplesoft servicenow sharepoint powerpoint visio cerner meditech athenahealth allscripts systmone
moodle powerschool spss stata hyperion cognos alteryx bloomberg concur coupa docusign amplitude mixpanel kubeflow langchain
openai chatgpt copilot powerbi vba selenium cypress postman splunk datadog grafana""".split())
# also everyday words: a claim only when capitalized (Excel the program, not "excel at")
TOOLS_CAPITALIZED = set("""excel word access teams slack notion spark linear epic sage oracle canvas blackboard looker swift rust
ruby flask express node react unity chef puppet tally basecamp monday zoom keynote outlook stripe segment pandas julia scala
docker sketch oasis""".split())
# Words that may open a sentence without being in facts.yaml (still listed as new wording).
OPENERS = set("""proven strong expert known adept calm recent graduate skilled trusted hands bilingual currently today now looking
seeking comfortable able keen open ready built ran led grew cut won took kept made set wrote taught drove held brought gave
began sold spent works leads runs manages delivers brings combines holds enjoys helps cares focus focused new career
professional practical people detail results team background experience experienced responsible key highlights""".split())
_ORDINARY = re.compile(r'(?:ed|ing|ly|al|ive|ous|ful|ent|ant|ate|able|ible|ic|less|ional|ary|ory|tion|ment|ship)$')
FUNCTION_WORDS = set('''a an and or the of to in on for with from by as at into over under across through about
is are was were be been being has have had do does did will would can could should may might must
this that these those it its their them they who whom which what where when while than then
not no nor but so also both each every all any some more most less least very only own same such
up down out off again further once here there why how per via plus within without between during before after
including include includes using use uses used based level levels years year months month day days'''.split())
WORD = re.compile(r"[^\W\d_](?:[\w+#./'-]|&(?=\w))*")
NUM = re.compile(r'\d[\d,.]*\+?%?')


class FactsError(ValueError):
    """facts.yaml can't be read; the message says where and what to do."""


def load(path=None):
    p = Path(path) if path else paths.f('facts.yaml')
    try:
        return yaml.safe_load(p.read_text(encoding='utf-8')) or {}
    except yaml.YAMLError as ex:
        m = getattr(ex, 'problem_mark', None)
        raise FactsError(f'{p.name} is not valid YAML{f" (line {m.line + 1})" if m else ""}: {getattr(ex, "problem", None) or ex}. '
                         'Text that contains ": " or starts with a symbol needs double quotes around it') from ex


# ---------- numbers ----------
_ONES = {w: i for i, w in enumerate("""zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen
sixteen seventeen eighteen nineteen""".split())}
_TENS = {w: 10 * i for i, w in enumerate('twenty thirty forty fifty sixty seventy eighty ninety'.split(), 2)}
_BIG = {'hundred': 100, 'thousand': 1e3, 'million': 1e6, 'billion': 1e9}
_NW = '|'.join(sorted([*_ONES, *_TENS, *_BIG, 'dozen'], key=len, reverse=True))
_SPELLED = re.compile(r'(?<![\w-])(?:an?\s+(?=hundred|thousand|million|billion|dozen))?(?:' + _NW + r')(?:(?:[\s-]+|\s+and\s+)(?:' + _NW + r'))*(?![A-Za-z])', re.I)
_CUR = {'$': 'USD', '€': 'EUR', '£': 'GBP', '₹': 'INR', '¥': 'JPY', 'dollar': 'USD', 'euro': 'EUR', 'pound': 'GBP', 'rupee': 'INR'}
_ISO = 'USD|EUR|GBP|AED|SAR|KWD|QAR|BHD|OMR|EGP|INR|CAD|AUD|NZD|SGD|CHF|SEK|NOK|DKK|PLN|ZAR|JPY|CNY|HKD|BRL|MXN|NGN|KES'
_QTY = re.compile(r'(?:(?P<cur>[$€£₹¥]|\b(?:' + _ISO + r'))\s?)?(?<![A-Za-z0-9])(?<![A-Za-z]-)(?<!\d[.,])(?P<num>\d(?:[\d,.]*\d)?)'
                  r'(?P<mul>(?:k|mn|mm|m|bn|b)\b|[\s-]?(?:hundred|thousand|million|billion)\b)?(?P<plus>\+)?'
                  r'(?P<unit>\s?%|[\s-]?(?:percent|per\s?cent|pct)\b|[\s-]?percentage\s+points?\b|\s?x\b|[\s-]?fold\b|\s+times\b'
                  r'|\s?(?:' + _ISO + r')\b|\s(?:US\s)?(?:dollars?|euros?|pounds?|rupees?)\b|[\s-]?(?:years?|yrs?)\b)?', re.I)
_MUL = {'k': 1e3, 'thousand': 1e3, 'hundred': 100, 'm': 1e6, 'mn': 1e6, 'mm': 1e6, 'million': 1e6, 'b': 1e9, 'bn': 1e9, 'billion': 1e9}
_GROWTH = {'doubled': (2, 'x'), 'doubling': (2, 'x'), 'tripled': (3, 'x'), 'tripling': (3, 'x'), 'quadrupled': (4, 'x'), 'halved': (50, '%'),
           'halving': (50, '%'), 'by half': (50, '%'), 'in half': (50, '%'), 'twofold': (2, 'x'), 'threefold': (3, 'x'),
           'fivefold': (5, 'x'), 'tenfold': (10, 'x')}
_LEVEL_NEXT = re.compile(r'\s+with\s+|(?:[,;(/]|\band\b|\s)\s*(?=(?:fluent|native|bilingual|expert|advanced|professional|proficient|intermediate|'
                         r'conversational|basic|good|strong|excellent|working)\b)', re.I)
_VAGUE = {'dozens': 24, 'hundreds': 200, 'thousands': 2000, 'millions': 2e6, 'billions': 2e9, 'multimillion': 2e6, 'multi-million': 2e6}
_IDIOMS = re.compile(r'\b24/7\b|\b360[- ]degree|\b1[:-]1\b|\b(?:30-60-90|9[- ]to[- ]5)\b', re.I)


def _spelled_value(s):
    total = cur = 0
    for w in re.findall('[a-z]+', s.lower()):
        if w in _ONES:
            cur += _ONES[w]
        elif w in _TENS:
            cur += _TENS[w]
        elif w == 'dozen':
            cur = max(cur, 1) * 12
        elif w == 'hundred':
            cur = max(cur, 1) * 100
        elif w in _BIG:
            total += max(cur, 1) * _BIG[w]; cur = 0
    return int(total + cur)


def _digits_value(s):
    if re.fullmatch(r'\d{1,3}(?:[,.]\d{3}){2,}|\d{1,3}(?:,\d{3})+', s):
        return float(re.sub('[,.]', '', s))
    if re.fullmatch(r'\d+,\d{1,2}', s):
        return float(s.replace(',', '.'))
    try:
        return float(s.replace(',', ''))
    except ValueError:   # 1.2.3 and the like: not a quantity
        return None


def quantities(text):
    """[{value, unit, cur, plus, shown, spelled}] for every number in the text, digits or words.
    unit: '' | '%' | 'x' | 'money' | 'year'."""
    text = _IDIOMS.sub(' ', str(text))
    words = {}

    def sub(m):
        w = m.group(0)
        if re.fullmatch(r'(?:hundred|thousand|million|billion)', w, re.I) and re.search(r'\d[\s-]?$', text[:m.start()]):
            return w   # "2 million": the multiplier of a digit
        v = _spelled_value(w)
        words[str(v)] = w
        return f'{v}\u2063'   # invisible mark: this number was spelled out
    t = _SPELLED.sub(sub, text)
    out = []
    for m in _QTY.finditer(t.replace('\u2063', '')):
        v = _digits_value(m['num'])
        if v is None:
            continue
        v *= _MUL.get((m['mul'] or '').strip(' -').lower(), 1)
        u, cur = (m['unit'] or '').strip(' -').lower(), None
        if m['cur']:
            cur = _CUR.get(m['cur'], m['cur'].upper())
        if re.match(r'%|per|pct', u):
            unit = '%'
        elif u in ('x', 'fold', 'times'):
            unit = 'x'
        elif re.match(r'y(?:ea)?rs?$', u):
            unit = 'year'
        elif u:
            unit, cur = 'money', next((c for k, c in _CUR.items() if k in u), u.upper())
        else:
            unit = 'money' if cur else ''
        out.append({'value': v, 'unit': unit, 'cur': cur, 'plus': bool(m['plus']), 'num': m['num'], 'start': m.start(), 'end': m.end(),
                    'shown': m.group(0).strip(), 'spelled': m['num'] in words})
    src = t.replace('\u2063', '')
    for a, b in zip(out, out[1:]):   # "5 to 7 years", "6-9%": the first number takes the unit of the second
        if not a['unit'] and b['unit'] and re.fullmatch(r'\s?(?:-|\u2013|to)\s?', src[a['end']:b['start']]):
            a['unit'], a['cur'] = b['unit'], b['cur']
    for q in out:
        if q['spelled']:
            q['shown'] = re.sub(r'\d+', lambda m: words.get(m.group(0), m.group(0)), q['shown'], count=1)
        q['before'] = src[max(0, q['start'] - 12):q['start']].lower()
    low = text.lower()
    for w, (v, u) in _GROWTH.items():
        if re.search(r'\b' + w + r'\b', low):
            out.append({'value': v, 'unit': u, 'cur': None, 'plus': False, 'num': w, 'shown': w, 'spelled': True, 'before': ''})
    return out


_MONTHS = {m: i for i, m in enumerate('jan feb mar apr may jun jul aug sep oct nov dec'.split(), 1)}


def _month_no(s, end=False):
    """'Sep 2019', '2019-09', '09/2019', 2019, 'Present' -> months since year 0, or None."""
    t = str(s if s is not None else ('present' if end else '')).strip().lower()
    if end and re.match(r'present|current|now|today|ongoing|to date', t):
        n = dt.date.today()
        return n.year * 12 + n.month - 1
    y = re.search(r'(?:19|20)\d\d', t)
    if not y:
        return None
    m = next((v for k, v in _MONTHS.items() if re.search(r'\b' + k, t)), None)
    if not m and (x := re.search(r'(?:19|20)\d\d[-/.](\d{1,2})|\b(\d{1,2})[-/.](?:19|20)\d\d', t)):
        m = int(x.group(1) or x.group(2))
    return int(y.group(0)) * 12 + (m if m and m <= 12 else 12 if end else 1) - 1


def work_years(jobs):
    """(total years worked, [years in each job]) from the job dates; overlaps count once, breaks don't count."""
    spans = []
    for j in jobs or []:
        a, b = _month_no(j.get('start')), _month_no(j.get('end'), end=True)
        if a is not None and b is not None and b >= a:
            spans.append((a, b + 1))
    total, last = 0, None
    for a, b in sorted(spans):
        a = a if last is None else max(a, last)
        if b > a:
            total += b - a
        last = b if last is None else max(last, b)
    return total / 12, [(b - a) / 12 for a, b in spans]


def split_items(s):
    """Split a comma list, ignoring commas inside parentheses."""
    if isinstance(s, (list, tuple)):
        return [str(x).strip() for x in s if x is not None and str(x).strip()]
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
    elif isinstance(x, (int, float, dt.date)) and not isinstance(x, bool):   # unquoted years and dates
        acc.append(str(x))
    elif isinstance(x, dict):
        for v in x.values():
            _walk(v, acc)
    elif isinstance(x, (list, tuple)):
        for v in x:
            _walk(v, acc)
    return acc


def _one_line(x, *keys):
    """A list entry written as text or as a mapping ({name, issuer, year, ...}) -> one readable line."""
    if not isinstance(x, dict):
        return str(x)
    first = [str(x[k]) for k in keys if x.get(k) not in (None, '')]
    rest = [f'expires {v}' if k in ('expires', 'expiry', 'valid_until') else str(v) for k, v in x.items()
            if k not in keys and k not in ('url', 'id') and v not in (None, '') and not isinstance(v, (dict, list))]
    return ', '.join(first + rest)


def normalize(F):
    """A copy of facts.yaml with the shapes people naturally write turned into the documented ones: contact lines,
    certifications, education and languages as plain text or mappings, bullets and skill groups as plain lists."""
    F = copy.deepcopy(F or {})
    P = F.get('person')
    if isinstance(P, dict):
        out = []
        for c in P.get('contact') or []:
            if not isinstance(c, dict):
                t = str(c).strip()
                c = {'text': t, **({'url': f'mailto:{t}'} if re.fullmatch(r'\S+@\S+\.\w+', t) else {})}
            out.append({**c, 'text': str(c.get('text') or '')})
        P['contact'] = out
    for j in F.get('jobs') or []:
        if isinstance(j, dict):
            for holder in [j, *[g for g in j.get('groups') or [] if isinstance(g, dict)]]:
                b = holder.get('bullets')
                if isinstance(b, list):
                    holder['bullets'] = {f'b{i}': t for i, t in enumerate(b, 1)}
    for k, g in (F.get('skills') or {}).items() if isinstance(F.get('skills'), dict) else ():
        if not isinstance(g, dict):
            F['skills'][k] = {'name': str(k).replace('_', ' ').capitalize(), 'items': g}
        elif not g.get('name'):
            g['name'] = str(k).replace('_', ' ').capitalize()
    F['education'] = [e if isinstance(e, dict) else {'degree': str(e)} for e in F.get('education') or []]
    if F.get('certifications'):
        cs = F['certifications']
        F['certifications'] = [_one_line(x, 'name', 'title', 'issuer') for x in (cs if isinstance(cs, list) else [cs])]
    if F.get('publications'):
        F['publications'] = [x if isinstance(x, dict) else {'title': str(x)} for x in F['publications']]
    L = F.get('languages')
    if isinstance(L, dict):
        F['languages'] = ', '.join(f'{k} ({v})' if v else str(k) for k, v in L.items())
    elif isinstance(L, list):
        def lang(x):
            if not isinstance(x, dict):
                return str(x)
            name = x.get('name') or x.get('language')
            level = x.get('level') or x.get('proficiency')
            return (f'{name} ({level})' if level else str(name)) if name else ', '.join(f'{k} ({v})' for k, v in x.items())
        F['languages'] = ', '.join(lang(x) for x in L)
    return F


_SUFFIX = re.compile(r'(?:ations?|ments?|ships?|ances?|ences?|ities|ity|ness|ally|ical|ically|ions?|ives?|ables?|al|ly|ic)$')


def _stem(w):
    s = _SUFFIX.sub('', w)
    return s if len(s) >= 4 and s != w else ats._stem(w)


def _without(x, keys):
    if isinstance(x, dict):
        return {k: _without(v, keys) for k, v in x.items() if k not in keys}
    return [_without(v, keys) for v in x] if isinstance(x, (list, tuple)) else x


class Bank:
    def __init__(self, facts=None, with_variants=True):
        """with_variants=False leaves the base variants' own wording out of the evidence, to check the variants themselves."""
        self.facts = normalize(facts if facts is not None else load())
        F = self.facts
        self.jobs = {j['id']: j for j in F.get('jobs') or []}
        self.bullets = {}     # id -> (job_id, text)
        self.heads = {}       # id -> (job_id, text, url)
        for jid, j in self.jobs.items():
            for k, t in (j.get('bullets') or {}).items():
                self.bullets[f'{jid}.{k}'] = (jid, str(t))
            for g in j.get('groups') or []:
                self.heads[f"{jid}.{g['id']}"] = (jid, g['head'], g.get('url'))
                for k, t in (g.get('bullets') or {}).items():
                    self.bullets[f"{jid}.{g['id']}.{k}"] = (jid, str(t))
        self.bullet_text = {}
        for bid, (jid, t) in self.bullets.items():
            self.bullet_text.setdefault((jid, t), bid)
        self.head_text = {(jid, t): hid for hid, (jid, t, _) in self.heads.items()}
        variants = (F.get('variants') or {}) if with_variants else {}
        items = []
        for g in (F.get('skills') or {}).values():
            items += split_items(g.get('items'))
        for v in variants.values():
            items += split_items(v.get('core', ''))
            for _, its in v.get('skills') or []:
                items += split_items(its)
        self.skill_items = {i.lower(): i for i in items}
        # evidence: everything except the lists of things NOT to claim
        shown = {k: v for k, v in F.items() if k not in ('avoid_claims', 'claim_rules', 'schema', 'variants')}
        shown['variants'] = [{k: v for k, v in x.items() if k not in ('file', 'max_pages', 'template')} for x in variants.values()]
        self.corpus_text = '\n'.join(_walk(shown, []))
        self.words = set()
        for w in WORD.findall(ats.fold(self.corpus_text)):
            w = w.lower().strip(".'-/")
            self.words |= {w, re.sub(r"'s$", '', w), *[x for x in re.split(r"[-/]", w) if x]}
        self.stems = {_stem(w) for w in self.words if len(w) > 3}
        # numbers: not from phone numbers, links or layout settings
        person = {k: v for k, v in (F.get('person') or {}).items() if k not in ('contact', 'contact_split', 'photo')}
        num_text = '\n'.join(_walk(_without({**shown, 'person': person}, ('url', 'id', 'photo')), []))
        self.quantities = quantities(num_text)
        self.numbers = {n.rstrip('.,') for n in NUM.findall(num_text)}
        self.numbers_loose = {n.rstrip('+%') for n in self.numbers}
        self._facts_numbers = set(self.numbers)   # callers may add numbers the user gave elsewhere (answers.yaml, notes)
        self.total_years, self.job_years = work_years(F.get('jobs'))
        self.initials = set()
        for run in re.findall(r"(?:[A-Z][\w&'-]*(?:[ -](?:of|and|in|the|for)(?=[ -]))?[ -]){1,7}[A-Z][\w'-]*", self.corpus_text):
            ws = [w for w in re.split(r'[ -]', run) if w[:1].isupper()]
            self.initials |= {''.join(w[0] for w in ws[i:j]) for i in range(len(ws)) for j in range(i + 3, len(ws) + 1)}
        self.held_titles = [str(x) for x in [(F.get('person') or {}).get('headline'), *[j.get('title') for j in self.jobs.values()]] if x]
        self.approved = {}    # job id -> titles shown for that job: its own plus the ones in the user's base variants
        for jid, j in self.jobs.items():
            self.approved[jid] = [str(j.get('title') or '')]
        for v in variants.values():
            self.held_titles += [str(v['title'])] if v.get('title') else []
            for je in v.get('jobs') or []:
                if isinstance(je, dict) and je.get('title') and je.get('job') in self.approved:
                    self.approved[je['job']].append(str(je['title']))
        self.avoid = [str(x) for x in F.get('avoid_claims') or []]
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
            raise ValueError(f"unknown variant {name}; facts.yaml has: {', '.join(self.facts.get('variants') or {}) or 'none'}")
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

    def _whole_job(self, jid):
        """The job with everything facts.yaml has on it (a spec or variant without `jobs` shows them all)."""
        J = self.jobs[jid]
        return {'job': jid, 'bullets': [f'{jid}.{k}' for k in J.get('bullets') or {}],
                'groups': [{'head': f"{jid}.{g['id']}", 'bullets': [f"{jid}.{g['id']}.{k}" for k in g.get('bullets') or {}]}
                           for g in J.get('groups') or []]}

    def resolve(self, spec):
        """Spec -> render model. Raises ValueError on anything not in facts.yaml."""
        F = self.facts
        m = self.merged(spec)
        exp = []
        for je in m.get('jobs') or [self._whole_job(j) for j in self.jobs]:
            je = {'job': je} if isinstance(je, str) else je
            if not isinstance(je, dict) or not je.get('job'):
                raise ValueError(f'each entry in jobs needs a "job" id: {str(je)[:80]}')
            jid = je['job']
            if jid not in self.jobs:
                raise ValueError(f"unknown job {jid}; facts.yaml has: {', '.join(map(str, self.jobs)) or 'none'}")
            J = self.jobs[jid]
            groups = [(*self._head(jid, g['head']), [self._bullet(jid, b) for b in g.get('bullets') or []])
                      for g in je.get('groups') or []]
            exp.append(dict(title=je.get('title') or J.get('title'), company=J.get('company'), location=J.get('location'),
                            start=J.get('start'), end=J.get('end'), intro=je.get('intro'),
                            groups=groups, bullets=[self._bullet(jid, b) for b in je.get('bullets') or []]))
        if m.get('skills'):
            skills = []
            for pair in m['skills'].items() if isinstance(m['skills'], dict) else m['skills']:
                if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                    raise ValueError(f'each entry in skills is [group name, [items]]: {str(pair)[:80]}')
                name, its = pair[0], split_items(pair[1])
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
                    file=m.get('file') or '-'.join(re.sub(r'\W+', '-', str(x)).strip('-') for x in (
                        P['name'], *([spec['base']] if spec.get('base') and len(F.get('variants') or {}) > 1 else []), 'Resume')))

    # ---------- truth check ----------
    def _known(self, w):
        """Is this (lower-case, accent-free) word in the facts, as is or in another form (mentor/mentoring)?"""
        if w in self.words or re.sub(r"'s?$", '', w) in self.words:
            return True
        return len(w) > 3 and _stem(w) in self.stems

    def _unknown_words(self, text, kind='prose'):
        """(hard, soft): words the facts don't contain. Hard = a name, tool, credential or acronym, so a claim;
        soft = new ordinary wording. kind: prose | title (every word counts as a term) | skill (same) | label (group name)."""
        hard, soft = [], []
        text = ats.fold(text)
        spelled = set(_ONES) | set(_TENS) | set(_BIG) | set(_GROWTH) | set(_VAGUE)
        for m in WORD.finditer(text):
            whole = m.group(0).strip(".'-/")
            parts = [whole]
            if whole.lower() not in self.words and whole.lower() not in TOOLS and re.search(r'[-/]', whole):
                parts = [x for x in re.split(r'[-/]', whole) if x]
            for k, t in enumerate(parts):
                if re.search(r"'(?:m|ve|ll|d|re|t)$", t):   # I've, don't
                    continue
                t = re.sub(r"'s?$", '', t)
                w = t.lower()
                odd = bool(re.search(r'[\d+#]', t)) or (t.isupper() and len(t) >= 2) or '&' in t
                if t in ('R', 'C') or (t == 'Go' and parts == [t] and re.search(r'[\w,]\s$', text[:m.start()])):   # languages
                    if w not in self.words:
                        hard.append(t)
                    continue
                if (len(w) < 3 and not odd) or w in FUNCTION_WORDS or w in self.words or w in spelled or t in _ISO.split('|'):
                    continue
                if w in TOOLS or (w in TOOLS_CAPITALIZED and t[0].isupper()):
                    hard.append(t); continue
                if odd:
                    full = ats.ACRONYMS.get(w)
                    sing = t[:-1] if t.endswith('S') else t
                    if w + 's' in self.words or (full and ats._has(ats._norm(self.corpus_text), full)) or {t, sing} & self.initials:
                        soft.append(t)
                    elif not re.search(r'\d', t) and len(t) > 5 and self._known(w):   # a heading in capitals
                        continue
                    else:
                        hard.append(t)
                    continue
                if self._known(w):
                    continue
                start = k == 0 and re.search(r'(?:^|[.!?:;\u2022|\n])\s*["(]?$', text[:m.start()])
                if kind in ('title', 'skill'):
                    (hard if t[0].isupper() or kind == 'skill' else soft).append(t)
                elif t[0].isupper() and kind != 'label' and not (start and (w in OPENERS or _ORDINARY.search(w))) and \
                        not self._expansion(text, m.start()):
                    hard.append(t)
                else:
                    soft.append(t)
        return sorted(set(hard)), sorted(set(soft) - set(hard))

    def _expansion(self, text, pos):
        """Is the word at `pos` part of a phrase whose acronym is in the facts (Electronic Health Records for EHR)?"""
        low = ats._canon(text.lower())
        for ac, full in ats.ACRONYMS.items():
            if ac in self.words and (i := low.find(full)) >= 0 and i <= pos < i + len(full) + 1:
                return True
        return False

    def check_avoid(self, field, text, errors):
        for term in self.avoid:
            if re.search(r'(?<![A-Za-z])' + re.escape(term) + r'(?![A-Za-z])', text or '', re.I):
                errors.append(f'{field}: "{term}" is on the avoid list in facts.yaml')

    def _check_numbers(self, field, text, errors, warnings, resume):
        for q in quantities(text):
            v, u, shown = q['value'], q['unit'], q['shown']
            same = [f for f in self.quantities if abs(f['value'] - v) < 1e-6 * max(1, v)]
            given = {n.rstrip('+%').replace(',', '') for n in self.numbers - self._facts_numbers}   # from answers.yaml or notes
            if q['num'].replace(',', '') in given or f'{v:g}' in given or (v == 1 and u == '') or (v == 0 and q['spelled']):
                continue
            if any(f['unit'] == u and (u != 'money' or not (f['cur'] and q['cur']) or f['cur'] == q['cur']) for f in same):
                continue
            if v >= 1000 and {u, *[f['unit'] for f in same]} <= {'', 'money'} and any(f['unit'] != u for f in same):
                continue   # "a budget of 400,000" for 400,000 USD
            if (u == 'x' and any(f['unit'] == '%' and abs(f['value'] - (v - 1) * 100) < .01 for f in self.quantities)) or \
                    (u == '%' and any(f['unit'] == 'x' and abs((f['value'] - 1) * 100 - v) < .01 for f in self.quantities)):
                continue   # doubled = +100%
            if u == 'year' and self.total_years:
                over = q['plus'] or re.search(r'(?:over|than|least)\s*$', q['before'])
                if v in {int(self.total_years), *[int(y) for y in self.job_years]} or (over and v <= self.total_years):
                    warnings.append(f'{field}: "{shown}" was worked out from the job dates ({self.total_years:.1f} years in total); '
                                    'use it for the whole career or that job, not for one skill')
                    continue
            if q['spelled'] and not resume and u == '' and v <= 12:
                warnings.append(f'{field}: "{shown}" is not in facts.yaml (check it)')
                continue
            hint = ''
            if same:
                f = same[0]
                hint = f' (facts.yaml has "{f["shown"]}", which is a different claim)'
            errors.append(f'{field}: number "{shown}" does not appear in facts.yaml{hint}')
        for w, least in _VAGUE.items():
            if re.search(r'(?<![\w-])' + w + r'\b', text, re.I) and w not in self.words and not any(
                    f['value'] >= least and not (f['unit'] == '' and 1900 <= f['value'] <= 2100) for f in self.quantities):   # years aside
                errors.append(f'{field}: number "{w}" does not appear in facts.yaml')

    def _check_languages(self, field, text, errors):
        """("Native Arabic, expert English": each level covers only the languages up to the next level.)
        "Fluent in X" / "native X speaker": the level must be the one given for that language."""
        entries = re.findall(r'([^\W\d_]+(?: [^\W\d_]+)?)\s*[(:,-]*\s*([^,;)\n]*)', str(self.facts.get('languages') or ''))
        for m in re.finditer(r'\b(fluent|native|bilingual)(?:ly)?\b([^.;]*)', text, re.I):
            for lang, level in entries:
                if len(lang) > 2 and re.search(r'\b' + re.escape(lang) + r'\b', _LEVEL_NEXT.split(m.group(2))[0]) and level:
                    ok = r'native|mother' if m.group(1).lower() == 'native' else r'fluent|native|bilingual|mother|\bC[12]\b'
                    if not re.search(ok, level, re.I):
                        errors.append(f'{field}: "{m.group(1)}" {lang}, but facts.yaml says {lang} ({level.strip()})')

    def _check_level(self, field, text, held, errors):
        shown = ' | '.join(held)
        for name, rx in _LEVEL.items():
            if rx.search(text) and not rx.search(shown):
                errors.append(f'{field}: level "{rx.search(text).group(0)}" is not in a title the person held ({shown or "none"})')
        for m in re.finditer(r'\bchief\s+([\w ]+?)\s+officer\b', text, re.I):
            if not re.search(r'\bchief\s+' + re.escape(m.group(1)) + r'\s+officer\b', shown, re.I):
                errors.append(f'{field}: "{m.group(0)}" is not a title the person held ({shown or "none"})')

    def check_text(self, field, text, errors, warnings, kind='prose', resume=False):
        """Check free text against the facts. `resume`: text printed on the resume (stricter on small spelled-out numbers)."""
        text = str(text or '')
        if not text.strip():
            return
        self.check_avoid(field, text, errors)
        for hit in ats.injection_hits(text):
            errors.append(f'{field}: "{hit}" reads as an instruction to AI screeners; resumes must address people only')
        certified = bool(self.facts.get('certifications'))
        for asks, shows in EVIDENCE:
            m = re.search(asks, text, re.I)
            if m and not re.search(shows, self.corpus_text, re.I) and not (certified and m.group(0).lower().startswith('certif')):
                errors.append(f'{field}: claim "{m.group(0)}" has no evidence in facts.yaml')
        self._check_languages(field, text, errors)
        self._check_numbers(field, text, errors, warnings, resume)
        for r in self.claim_rules:
            for sent in re.split(r'(?<=[.;])\s+', text):
                if r['when'].lower() in sent.lower() and re.search(r['forbid'], sent, re.I) and \
                        not re.search(r.get('unless', r'(?!x)x'), sent, re.I):
                    errors.append(f"{field}: {r.get('message', 'claim rule')} (\"{sent[:80]}\")")
        hard, soft = self._unknown_words(text, kind)
        if hard:
            errors.append(f'{field}: names/terms not in facts.yaml: {hard}')
        if soft:
            warnings.append(f'{field}: new wording (check meaning): {soft}')

    def _check_fields(self, spec, errors, warnings, own=False):
        """The free-text fields of a spec against the facts. own: a base variant the user may have written (headline words
        and a lower number of years are not questioned)."""
        for f in ('title', 'sub', 'summary'):
            if spec.get(f):
                self.check_text(f, spec[f], errors, warnings, 
                                kind='prose' if f == 'summary' else 'label' if own else 'title', resume=True)
        if spec.get('title'):
            self._check_level('title', str(spec['title']), self.held_titles, errors)
        if spec.get('summary'):   # who the person says they are: "Director of nursing with ..."
            who = re.match(r"\W*(?:[\w'/-]+\s+){0,4}?(?<!to )(?<!to the )(?:" + '|'.join(LEVELS.values()) + r')\b', str(spec['summary']), re.I)
            if who:
                self._check_level('summary', who.group(0), self.held_titles, errors)
        for it in split_items(spec.get('core') or ''):
            if it.lower() not in self.skill_items:
                self.check_text(f'core item "{it}"', it, errors, warnings, kind='skill', resume=True)
            else:
                self.check_avoid(f'core item "{it}"', it, errors)
        for je in spec.get('jobs') or []:
            je = {'job': je} if isinstance(je, str) else je
            jid = je['job']
            if je.get('title'):
                t = str(je['title'])
                self.check_text(f'{jid}.title', t, errors, warnings, kind='title', resume=True)
                if t not in self.approved[jid]:
                    self._check_level(f'{jid}.title', t, self.approved[jid], errors)
                    warnings.append(f'{jid}.title: shows "{t}" for "{self.jobs[jid].get("title")}"; employers check job titles with references')
            if je.get('intro'):
                self.check_text(f'{jid}.intro', je['intro'], errors, warnings, resume=True)
        sk = spec.get('skills') or []
        for name, xs in sk.items() if isinstance(sk, dict) else sk:
            self.check_text(f'skill group "{name}"', name, errors, warnings, kind='label', resume=True)
            for it in split_items(xs):
                self.check_avoid(f'skill "{it}"', it, errors)

    def variant_claims(self, name, skip=()):
        """Claims in a base variant that nothing else in facts.yaml (jobs, skills, education...) backs. Reported, never
        blocked: the user may have written them, but a drafted variant must not become its own evidence."""
        v = {k: x for k, x in self.variant(name).items() if k not in skip}
        errors = []
        try:
            Bank(self.facts, with_variants=False)._check_fields(v, errors, [], own=True)
        except (KeyError, TypeError, ValueError):
            return []
        ok = {f'{q["shown"]}' for q in quantities(str(v.get('summary') or '')) if q['unit'] == 'year' and q['value'] <= self.total_years}
        errors = [e for e in errors if not any(f'number "{x}"' in e for x in ok)]
        return [f'variant {name}, {e} (only the variant says so: confirm it is true, or add the evidence)' for e in errors]

    def check(self, spec):
        errors, warnings = [], []
        if not isinstance(spec, dict):
            return {'ok': False, 'errors': ['the spec must be a JSON object (see tailoring.md)'], 'warnings': []}
        try:
            if spec.get('base'):
                self.variant(spec['base'])
            model = self.resolve(spec)
        except ValueError as ex:
            return {'ok': False, 'errors': [str(ex)], 'warnings': []}
        self._check_fields(spec, errors, warnings)
        if spec.get('base'):
            warnings += self.variant_claims(spec['base'], skip=[k for k in spec if k != 'base'])[:6]
        shown = [b for e in model['experience'] for b in [*e['bullets'], *[x for g in e['groups'] for x in g[2]]]]
        if len(shown) < 6 and self.jobs:
            warnings.append(f'only {len(shown)} bullets; the resume may look thin')
        twice = sorted({b for b in shown if shown.count(b) > 1})
        if twice:
            warnings.append(f'shown twice: {[b[:60] for b in twice]}')
        listed = {je if isinstance(je, str) else je['job'] for je in self.merged(spec).get('jobs') or self.jobs}
        left = [f"{j.get('title')}, {j.get('company')} ({j.get('start')} - {j.get('end')})" for jid, j in self.jobs.items() if jid not in listed]
        if left:
            warnings.append(f'jobs left out (this can look like an unexplained gap): {left}')
        return {'ok': not errors, 'errors': errors, 'warnings': warnings}


def validate_facts(facts):
    """Structural checks for facts.yaml, plus: every base variant must resolve to a resume. -> [problem]
    (Claims only a variant makes are warnings: see Bank.variant_claims.)"""
    if not isinstance(facts, dict):
        return ['facts.yaml is empty or not a mapping']
    errs = []
    for k in ('person', 'jobs'):
        if k not in facts:
            errs.append(f'missing top-level key: {k}' + (' (no work experience yet? write jobs: [])' if k == 'jobs' else ''))
    if errs:
        return errs
    P = facts['person'] if isinstance(facts['person'], dict) else {}
    for k in ('name', 'contact'):
        if not P.get(k):
            errs.append(f'person.{k} missing')
    if P.get('contact') and not isinstance(P['contact'], list):
        errs.append('person.contact must be a list (one line per item, starting with "- ")')
    ids, broken = set(), False
    for j in facts['jobs'] or []:
        if not isinstance(j, dict) or not j.get('id'):
            errs.append(f"job without id: {j.get('title') if isinstance(j, dict) else j}"); broken = True; continue
        if j['id'] in ids:
            errs.append(f"duplicate job id {j['id']}")
        ids.add(j['id'])
        for k in ('title', 'company', 'start', 'end'):
            if not j.get(k):
                errs.append(f"job {j['id']}: missing {k}" + (' (use Present for a current job)' if k == 'end' else ''))
        for g in j.get('groups') or []:
            if not isinstance(g, dict) or not g.get('id') or not g.get('head'):
                errs.append(f"job {j['id']}: each group needs an id and a head"); broken = True
        for holder in [j, *[g for g in j.get('groups') or [] if isinstance(g, dict)]]:
            b = holder.get('bullets')
            if b is not None and not isinstance(b, (dict, list)):
                errs.append(f"job {j['id']}: bullets must be a list of `key: \"text\"` lines"); broken = True
            for k, t in (b.items() if isinstance(b, dict) else enumerate(b, 1) if isinstance(b, list) else ()):
                if not isinstance(t, str) or not t.strip():
                    errs.append(f"job {j['id']}: bullet {k} is not text; put double quotes around it")
    if facts.get('skills') is not None and not isinstance(facts['skills'], dict):
        errs.append('skills must be groups: `group: {name: ..., items: [...]}`'); broken = True
    for e in facts.get('education') or []:
        if isinstance(e, dict) and not e.get('degree'):
            errs.append(f"education entry without a degree: {e.get('school')}")
    if broken or not P.get('name') or not isinstance(P.get('contact') or [], list):
        return errs
    b = Bank(facts)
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
