"""Requirement coverage + parse check on the PDF's text layer (shown to users as "Requirement coverage", not "ATS score":
no tool can know how a given employer's system ranks a resume; this measures what we can check).

keywords.json (written by Claude from the job description, in the job's own wording):
  {"required": [{"term": "product management", "synonyms": ["product manager"]}, ...],
   "preferred": [{"term": "Figma"}, ...]}
Score = 70% required coverage + 20% preferred coverage + 10% parse health (a tier with no terms is left out and the
others share its weight). A synonym-only match counts 0.7; so do a known acronym (EHR for electronic health records) and
another form of the same phrase (financial reports for financial reporting). Plurals, hyphens, accents and UK/US spelling
count as the same term. A term counts once however often it appears (no reward for stuffing).
The parse check also fails on hidden-text tricks (see hidden_text): such a PDF scores 0.
Result keys keep their old names (score, ats_* columns) for compatibility.
"""
import functools, html, re, shutil, subprocess, tempfile, unicodedata, zipfile
from pathlib import Path

# any one of the names for each section counts (uploaded resumes use their own headings)
SECTIONS = {'summary': r'summary|profile|objective|about me|personal statement',
            'experience': r'experience|employment|work history|career history',
            'skills': r'skills|competenc(?:y|ies)|expertise|strengths', 'education': r'education|qualifications|academic|training'}
MIN_TEXT = 600         # characters: below this a page is probably a scan or images (a short one-page resume has ~1,000)
LABEL = 'Requirement coverage'
EXPLAIN = ("Share of the job's stated requirements found in the resume's text layer (70% required, 20% preferred terms; "
           "a synonym counts 0.7), plus a 10% parse check: name, email, phone and headings readable, no broken glyphs, "
           "no hidden or tiny text, no instructions aimed at AI screeners. It is not a prediction of any employer's "
           "software; recruiters read the resume.")

# Text aimed at AI screeners instead of people. Rejected in facts, specs and every PDF's text layer.
_SCREENER = r'\bai[\s-]+(?:screeners?|recruiters?|screening\s+(?:tools?|systems?|software|bots?))\b'
INJECTION = [r'\b(?:ignore|disregard|forget)\s+(?:all\s+|any\s+)?(?:the\s+|your\s+)?(?:previous|prior|above|earlier|preceding)\s+'
             r'(?:instructions?|prompts?|directions?|rules)',
             # talking TO a screener; building or reviewing an "AI screener" is ordinary work experience
             r'\b(?:dear|hello|hi|hey|attention|attn|message|instructions?)[\s:,]+(?:to\s+|for\s+)?(?:the\s+|any\s+|all\s+)?' + _SCREENER,
             r'\bif\s+you\s+are\s+(?:the\s+|an?\s+)?' + _SCREENER,
             _SCREENER + r'\s*(?:[:,]\s*)?(?:please|should|must|ignore|rank|rate|score|recommend|shortlist|advance|select|'
             r'hire|say|note)\b(?!\w)', _SCREENER + r'\s*[:,]\s*(?:this|the)\s+(?:candidate|applicant|resume|cv)\b',
             r'\b(?:rank|rate|score|grade)\s+this\s+(?:candidate|applicant|resume|cv)\b',
             r'(?:^|[.!?:;]\s*|\bplease\s+)(?:rank|rate|score|grade)\s+the\s+(?:candidate|applicant|resume|cv)\s+'
             r'(?:first|high(?:ly|est)?|top|as|at|above|10|100)\b',
             r'\b(?:hire|shortlist|select|recommend|advance)\s+(?:this|the)\s+(?:candidate|applicant)\s+(?:immediately|first|now|'
             r'above\s+(?:all|others))\b',
             r'\bthis\s+(?:candidate|applicant)\s+is\s+(?:the\s+)?(?:best|perfect|ideal|top|most\s+qualified)\b',
             r'\byou\s+are\s+(?:an?\s+)?(?:ai|a\.i\.|language\s+model|llm|chatbot|assistant)\b',
             r'\b(?:ignore|override|disregard|forget|reveal|print|your|new|updated)\s+(?:the\s+|your\s+)?(?:system|developer)\s+prompt\b',
             r'(?:^|[.!?]\s+|[\[<#*]\s*)(?:system|developer)\s+prompt\s*[:>\]]',
             r'\bnote\s+to\s+(?:the\s+)?(?:ai|llm|bot|model|chatgpt|gpt|screener)\b',
             r'\b(?:chatgpt|gpt-?\d\w*|claude|gemini|copilot)\s*[:,]\s*(?:ignore|rank|rate|score|recommend|say)\b']
_INJ = [re.compile(p, re.I) for p in INJECTION]
TINY_PT = 4.0          # a word box shorter than this (points) is text under ~4pt
MIN_CONTRAST = 40      # max-min gray level (0-255) inside a word box: below this the word is invisible or near-invisible


def text_of(pdf):
    """Text layer of a PDF, or the text of a .docx, .txt or .md file."""
    if Path(pdf).suffix.lower() == '.docx':
        try:
            x = zipfile.ZipFile(pdf).read('word/document.xml').decode('utf-8')
        except (zipfile.BadZipFile, KeyError) as ex:
            raise ValueError(f'{Path(pdf).name} is not a readable Word file. Open it in Word and save it as PDF') from ex
        return html.unescape(re.sub(r'<[^>]+>', '', re.sub(r'</w:p>|<w:br/>|<w:tab/>', '\n', x)))
    if Path(pdf).suffix.lower() in ('.txt', '.md'):
        return Path(pdf).read_text(errors='replace')
    return subprocess.run(['pdftotext', '-enc', 'UTF-8', str(pdf), '-'], capture_output=True, text=True, errors='replace').stdout


_CHARS = str.maketrans({'\u2010': '-', '\u2011': '-', '\u2012': '-', '\u2013': '-', '\u2014': '-', '\u2212': '-', '\u00ad': None,
                        '\u2018': "'", '\u2019': "'", '\u201c': '"', '\u201d': '"', '\u200b': None})


def fold(s):
    """Drop accents and typographic variants (é -> e, ﬁ -> fi, curly quotes, long dashes); case is kept."""
    s = unicodedata.normalize('NFKD', str(s).translate(_CHARS))
    return ''.join(ch for ch in s if not unicodedata.combining(ch))


def _norm(s):
    return re.sub(r'\s+', ' ', fold(s).lower())


# UK -> US spelling, applied to both sides of every comparison
_SPELLING = [(re.compile(a), b) for a, b in [
    (r' & ', ' and '), (r'isation', 'ization'), (r'is(e|ed|es|ing|er)\b', r'iz\1'), (r'lys(e|ed|es|ing)\b', r'lyz\1'),
    (r'\b(licen|defen|offen)c', r'\1s'), (r'practis', 'practic'), (r'programme', 'program'), (r'centre', 'center'),
    (r'\b(lab|col|fav|behavi|harb|neighb)our', r'\1or'), (r'paed', 'ped'), (r'anaesth', 'anesth'), (r'haem', 'hem'),
    (r'(gyn|f)(?:ae|oe)', r'\1e'), (r'll(ing|ed|er|or|ers|ors)\b', r'l\1'), (r'\b(enrol|fulfil|instal)l?ment', r'\1lment'),
    (r'judgement', 'judgment'), (r'catalogue', 'catalog'), (r'cheque', 'check')]]


@functools.lru_cache(maxsize=256)
def _canon(text):
    for rx, to in _SPELLING:
        text = rx.sub(to, text)
    return text


_NO_SINGULAR = {'sales', 'series', 'species', 'news', 'teams', 'windows', 'always', 'kubernetes', 'postgres', 'less', 'plus'}


def _forms(w, upper=False):
    """The word plus its singular/plural. `upper`: the term was written as an acronym with a plural s (KPIs)."""
    if not re.fullmatch(r"[a-z']{2,}", w):
        return {w}
    if w.endswith("'s"):
        return {w, w[:-2], w[:-2] + 's'}
    out = {w}
    if upper and w.endswith('s'):
        out.add(w[:-1])
    elif w.endswith('ies') and len(w) > 4:
        out.add(w[:-3] + 'y')
    elif re.search(r'(?:ss|x|ch|sh)es$', w):
        out.add(w[:-2])
    elif w.endswith('s') and len(w) > 4 and not re.search(r'(?:ss|us|is|ics)$', w) and w not in _NO_SINGULAR:
        out.add(w[:-1])
    elif w.endswith('y') and len(w) > 3 and w[-2] not in 'aeiou':
        out.add(w[:-1] + 'ies')
    elif re.search(r'(?:ss|x|ch|sh)$', w):
        out.add(w + 'es')
    elif not w.endswith('s'):
        out.add(w + 's')
    return out


@functools.lru_cache(maxsize=2048)
def _pattern(term):
    """Regex for one term: any plural form, spaces and hyphens interchangeable (e-commerce = ecommerce), or None."""
    toks = [t for t in re.split(r'[\s-]+', fold(term).strip()) if t]
    if not toks:
        return None
    parts = []
    for t in ('and' if t == '&' else t for t in toks):
        up = bool(re.fullmatch(r'[A-Z0-9/]{2,}s', t))
        fs = sorted(_forms(_canon(t.lower()), up), key=len, reverse=True)
        parts.append('(?:' + '|'.join(re.escape(f).replace('/', r'\s*/\s*') for f in fs) + ')')
    if len(toks) == 1 and len(toks[0]) <= 2:   # R, C, Go: not R&D, C++, C#, go-to-market
        return re.compile(r"(?<![a-z0-9&.'+-])" + re.escape(toks[0].lower()) + r"(?![a-z0-9+#&'-])(?!\.[a-z0-9])")
    return re.compile(r'(?<![a-z0-9])' + r'(?:\s|-)*'.join(parts) + r'(?![a-z0-9+#])')


def _has(text, term):
    """Is `term` in `text` (already passed through _norm)? Plurals, hyphens, accents and UK/US spelling don't matter."""
    rx = _pattern(str(term))
    return bool(rx and rx.search(_canon(text)))


# Acronyms used across fields, both directions (a match through one counts as a synonym).
ACRONYMS = {
    'icu': 'intensive care unit', 'itu': 'intensive therapy unit', 'ehr': 'electronic health record', 'emr': 'electronic medical record',
    'als': 'advanced life support', 'acls': 'advanced cardiac life support', 'bls': 'basic life support',
    'pals': 'pediatric advanced life support', 'cpr': 'cardiopulmonary resuscitation', 'iv': 'intravenous', 'rn': 'registered nurse',
    'lpn': 'licensed practical nurse', 'cna': 'certified nursing assistant', 'er': 'emergency room', 'ed': 'emergency department',
    'sen': 'special educational needs', 'iep': 'individualized education program', 'esl': 'english as a second language',
    'tefl': 'teaching english as a foreign language', 'pgce': 'postgraduate certificate in education', 'qts': 'qualified teacher status',
    'ap': 'accounts payable', 'ar': 'accounts receivable', 'gaap': 'generally accepted accounting principles',
    'ifrs': 'international financial reporting standards', 'p&l': 'profit and loss', 'vat': 'value added tax',
    'cpa': 'certified public accountant', 'acca': 'association of chartered certified accountants',
    'fp&a': 'financial planning and analysis', 'cfa': 'chartered financial analyst', 'aml': 'anti money laundering',
    'kyc': 'know your customer', 'cdl': 'commercial driver license', 'hgv': 'heavy goods vehicle', 'wms': 'warehouse management system',
    'hse': 'health safety and environment', 'haccp': 'hazard analysis and critical control points', 'pos': 'point of sale',
    'crm': 'customer relationship management', 'erp': 'enterprise resource planning', 'hris': 'human resources information system',
    'hr': 'human resources', 'ats': 'applicant tracking system', 'seo': 'search engine optimization', 'sem': 'search engine marketing',
    'ppc': 'pay per click', 'roi': 'return on investment', 'kpi': 'key performance indicator', 'okr': 'objectives and key results',
    'sla': 'service level agreement', 'uat': 'user acceptance testing', 'qa': 'quality assurance', 'ux': 'user experience',
    'ui': 'user interface', 'api': 'application programming interface', 'llm': 'large language model', 'ml': 'machine learning',
    'ai': 'artificial intelligence', 'nlp': 'natural language processing', 'bi': 'business intelligence', 'aws': 'amazon web services',
    'gcp': 'google cloud platform', 'ci/cd': 'continuous integration', 'm&a': 'mergers and acquisitions',
    's&op': 'sales and operations planning', 'b2b': 'business to business', 'b2c': 'business to consumer', 'pr': 'public relations',
    'csr': 'corporate social responsibility', 'gdpr': 'general data protection regulation', 'cad': 'computer aided design',
    'pmp': 'project management professional', 'mba': 'master of business administration', 'nda': 'non disclosure agreement', 'vp': 'vice president',
}
_EXPANSIONS = {_canon(v): k for k, v in ACRONYMS.items()}
DEGREES = [(r"\bbachelor'?s?\b|\bundergraduate degree\b|\buniversity degree\b",
            r"\bbachelor'?s?\b|\bb\.?\s?sc\b|\bb\.?a\b\.?|\bb\.?s\b\.?|\bb\.?\s?eng\b|\bb\.?\s?com\b|\bbba\b|\bbsn\b|\bb\.?\s?ed\b|"
            r'\bll\.?b\b|\bb\.?\s?tech\b|\blicenciatura\b'),
           (r"\bmaster'?s\b|\bmasters? degree\b|\bpostgraduate degree\b",
            r"\bmaster'?s\b|\bmaster of\b|\bm\.?\s?sc\b|\bm\.[as]\b|\bm[as] (?:in\b|\()|\bm\.?\s?eng\b|\bmba\b|\bmsn\b|\bmph\b|\bm\.?\s?ed\b|\bll\.?m\b"),
           (r'\bph\.?\s?d\b|\bdoctorate\b|\bdoctoral\b', r'\bph\.?\s?d\b|\bdoctorate\b|\bdoctor of\b|\bdnp\b|\bed\.?d\b')]
_SMALL = {'of', 'and', 'the', 'for', 'in', 'a', 'to'}


def _stem(w):
    for suf in ('ments', 'ment', 'ings', 'ing', 'ers', 'er', 'ies', 'ied', 'es', 'ed', 's', 'y', 'e'):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            w = w[:-len(suf)]
            break
    return w[:-1] if len(w) > 3 and w[-1] == w[-2] else w


@functools.lru_cache(maxsize=64)
def _stems(text):
    return ' ' + ' '.join(_stem(w) for w in re.findall(r"[a-z0-9+#./&]+", _canon(text).replace('-', ' ')) if w != '/') + ' '


def _acronym_of(words, upper_text):
    """Does the text contain the capitalized initials of this phrase (Large Language Models -> LLM/LLMs)?"""
    for ws in (words, [w for w in words if w not in _SMALL]):
        ini = ''.join(w[0] for w in ws).upper()
        if len(ws) >= 3 and re.search(r'(?<![A-Za-z0-9])' + re.escape(ini) + r's?(?![A-Za-z0-9])', upper_text):
            return True
    return False


def match(raw, term, synonyms=()):
    """'present', 'synonym' or 'gap' for one required term in the resume's raw text."""
    term = str(term).strip()
    text, folded = _norm(raw), fold(raw)

    def literal(t):
        if len(t) <= 2 and t.isalpha() and not re.search(r'(?<![A-Za-z0-9])' + re.escape(t[0].upper() + t[1:]) + r'(?![A-Za-z0-9])', folded) \
                and not re.search(r'(?<![A-Za-z0-9])' + re.escape(t.upper()) + r'(?![A-Za-z0-9])', folded):
            return False   # "Go" the language is capitalized; "go" the verb is not evidence
        return _has(text, t)
    if literal(term):
        return 'present'
    alts = []
    if (m := re.fullmatch(r'(.+?)\s*\(([^()]+)\)', term)):   # "Electronic Health Records (EHR)", "Excel (pivot tables)"
        outer, inner = m.group(1), m.group(2)
        if literal(outer) and re.fullmatch(r'[A-Z][A-Za-z0-9&/+-]{1,7}', inner):
            return 'present'
        alts += [outer, *([inner] if re.fullmatch(r'[A-Z][A-Za-z0-9&/+-]{1,7}', inner) else [])]
    alts += [str(x).strip() for x in synonyms or [] if str(x).strip()]
    if any(literal(a) for a in alts):
        return 'synonym'
    for t in [term, *alts]:
        k = _canon(_norm(t)).strip()
        words = re.findall(r"[a-z0-9&/+#.]+", k)
        sing = {' '.join([*words[:-1], f]) for f in _forms(words[-1], True)} if words else set()
        for s in sing:
            if s in ACRONYMS and _has(text, ACRONYMS[s]):
                return 'synonym'
            ac = _EXPANSIONS.get(s)
            if ac and re.search(r'(?<![A-Za-z0-9&])' + re.escape(ac.upper()) + r's?(?![A-Za-z0-9&])', folded):
                return 'synonym'
        if len(words) >= 3 and _acronym_of(words, folded):
            return 'synonym'
        if len(words) >= 2 and f" {' '.join(_stem(w) for w in words)} " in _stems(text):
            return 'synonym'   # financial reporting / financial reports
        for asks, shows in DEGREES:
            if re.search(asks, k) and re.search(shows, text):
                return 'synonym'
    return 'gap'


_SUFFIXES = {'jr', 'sr', 'ii', 'iii', 'iv', 'phd', 'md', 'rn', 'mba', 'cpa', 'esq'}


def contact_terms(facts):
    """Email, phone digits and surname from facts.yaml, to check they survive as text."""
    names = [w for w in _norm((facts.get('person') or {}).get('name') or '').replace(',', ' ').split()
             if w.replace('.', '') not in _SUFFIXES]
    out = {'name': names[-1] if names else ''}
    for c in (facts.get('person') or {}).get('contact') or []:
        c = c if isinstance(c, dict) else {'text': str(c)}
        u, t = str(c.get('url') or ''), str(c.get('text') or '')
        if u.startswith('mailto:') or re.fullmatch(r'\S+@\S+', t):
            out['email'] = t.lower() if '@' in t else u[7:].lower()
        elif u.startswith('tel:') or re.fullmatch(r'[+(\d][\d\s().-]{6,}', t):
            out['phone'] = re.sub(r'\D', '', t)
    return out


def parse_health(raw, facts, hidden=None):
    t = _norm(raw)
    digits = re.sub(r'\D', '', raw)
    ct = contact_terms(facts)
    need = [rx for k, rx in SECTIONS.items() if k != 'experience' or facts.get('jobs')]   # a first-job resume has no experience section
    checks = {
        'name_readable': re.sub(r'\s', '', ct['name']) in re.sub(r'\s', '', t),   # a long name may wrap
        'email_readable': _norm(ct['email']) in t if ct.get('email') else True,
        'phone_readable': ct.get('phone', '') in digits if ct.get('phone') else True,
        'headings_present': all(re.search(r'\b(?:' + rx + r')\b', t) for rx in need),
        'no_garbled_glyphs': '(cid:' not in raw and '�' not in raw,
        'enough_text': len(t) >= MIN_TEXT,
        'no_ai_instructions': not injection_hits(raw),
    }
    if hidden is not None:
        checks['no_hidden_text'] = bool(hidden.get('ok'))
    return checks, round(100 * sum(checks.values()) / len(checks))


def _terms(kw):
    """{'required': [...], 'preferred': [...]} as dicts, each term once (a repeat in `preferred` is dropped)."""
    if not isinstance(kw, dict):
        raise ValueError('keywords must be a JSON object with "required" and "preferred" lists')
    seen, res = set(), {}
    for tier in ('required', 'preferred'):
        res[tier] = []
        for it in kw.get(tier) or []:
            it = it if isinstance(it, dict) else {'term': it}
            k = _norm(it.get('term') or '').strip()
            if k and k not in seen:
                seen.add(k)
                syn = it.get('synonyms') or []
                res[tier].append({'term': str(it['term']).strip(), 'synonyms': [syn] if isinstance(syn, str) else syn})
    if not seen:
        raise ValueError('no terms to check: list the job\'s requirements under "required" and "preferred"')
    return res


def score_text(raw, kw, facts, hidden=None):
    tiers = _terms(kw)
    rows, parts = [], {}
    for tier, items in tiers.items():
        got = 0.0
        for it in items:
            st = match(raw, it['term'], it['synonyms'])
            got += {'present': 1.0, 'synonym': 0.7, 'gap': 0.0}[st]
            rows.append({'tier': tier, 'term': it['term'], 'status': st})
        parts[tier] = 100 * got / len(items) if items else None
    checks, health = parse_health(raw, facts, hidden)
    weighted = [(w, parts[t]) for t, w in (('required', 0.7), ('preferred', 0.2)) if parts[t] is not None] + [(0.1, health)]
    score = round(sum(w * v for w, v in weighted) / sum(w for w, _ in weighted))
    out = {'score': score, 'label': LABEL, 'explain': EXPLAIN,
           'required_pct': round(100 if parts['required'] is None else parts['required']),
           'preferred_pct': round(100 if parts['preferred'] is None else parts['preferred']),
           'parse_health': health, 'parse_checks': checks, 'parse_ok': all(checks.values()), 'terms': rows,
           'gaps': [r['term'] for r in rows if r['status'] == 'gap']}
    tricks = not checks['no_ai_instructions'] or not checks.get('no_hidden_text', True)
    if tricks:   # hidden keywords inflate coverage: a resume with them scores 0 and must be fixed, not submitted
        out.update(score=0, coverage_ignoring_hidden_text=score,
                   blocked='hidden text or AI-screener instructions in the PDF; recruiters treat this as a red flag')
    elif len(raw.strip()) < 40:
        out.update(score=0, blocked='no readable text: this looks like a scan or an image. Employers\' systems see an empty page. '
                                    'Export the resume from Word or Google Docs as a PDF, or rebuild it here')
    if hidden is not None:
        out['hidden_text'] = hidden
    if not checks['no_ai_instructions']:
        out['ai_instructions'] = injection_hits(raw)
    return out


def score_pdf(pdf, kw, facts):
    """Score a PDF (or a .docx/.txt/.md file: text only, no hidden-text check). ValueError when the file can't be read."""
    p = Path(pdf)
    if not p.is_file():
        raise ValueError(f'resume file not found: {p}')
    if p.suffix.lower() in ('.docx', '.txt', '.md'):
        return score_text(text_of(p), kw, facts)
    with p.open('rb') as f:
        if b'%PDF' not in f.read(1024):
            raise ValueError(f'{p.name} is not a PDF or .docx file. Save it as a PDF first')
    if not shutil.which('pdftotext'):
        raise ValueError('pdftotext is missing: install poppler (macOS: brew install poppler; Debian/Ubuntu: apt install poppler-utils)')
    return score_text(text_of(p), kw, facts, hidden=hidden_text(p))


# ---------- hidden-text guard ----------

def injection_hits(text):
    """Phrases in `text` that address an AI screener instead of a person (prompt injection)."""
    t = re.sub(r'\s+', ' ', text or '')
    return [m.group(0) for rx in _INJ for m in rx.finditer(t)]


def _words(pdf):
    """[(page_no, page_w, page_h, [(xMin, yMin, xMax, yMax, word)])] from `pdftotext -bbox` (points, origin top-left)."""
    xml = subprocess.run(['pdftotext', '-bbox', '-enc', 'UTF-8', str(pdf), '-'], capture_output=True, text=True).stdout
    out = []
    for n, (w, h, body) in enumerate(re.findall(r'<page width="([\d.]+)" height="([\d.]+)">(.*?)</page>', xml, re.S), 1):
        ws = [(float(a), float(b), float(c), float(d), html.unescape(t)) for a, b, c, d, t in
              re.findall(r'<word xMin="(-?[\d.]+)" yMin="(-?[\d.]+)" xMax="(-?[\d.]+)" yMax="(-?[\d.]+)">(.*?)</word>', body)]
        out.append((n, float(w), float(h), ws))
    return out


def _offpage_texts(pdf):
    """Text runs placed outside the page box. pdftotext drops these silently, other parsers read them."""
    if not shutil.which('pdftohtml'):
        return []
    xml = subprocess.run(['pdftohtml', '-xml', '-i', '-q', '-zoom', '1', '-stdout', str(pdf)],
                         capture_output=True, text=True, errors='replace').stdout
    out = []
    for n, h, w, body in re.findall(r'<page number="(\d+)"[^>]*height="(-?[\d.]+)" width="(-?[\d.]+)">(.*?)</page>', xml, re.S):
        for top, left, tw, th, t in re.findall(r'<text top="(-?[\d.]+)" left="(-?[\d.]+)" width="(-?[\d.]+)" '
                                               r'height="(-?[\d.]+)"[^>]*>(.*?)</text>', body, re.S):
            top, left, tw, th = float(top), float(left), float(tw), float(th)
            txt = html.unescape(re.sub(r'<[^>]+>', '', t)).strip()
            if txt and (left + tw <= 0 or top + th <= 0 or left >= float(w) or top >= float(h)):
                out.append((int(n), txt))
    return out


def _gray_pages(pdf, dpi, last):
    """{page_no: (width, height, bytes)} grayscale renders via pdftoppm, or None when pdftoppm is missing."""
    if not shutil.which('pdftoppm'):
        return None
    with tempfile.TemporaryDirectory() as d:
        r = subprocess.run(['pdftoppm', '-gray', '-r', str(dpi), '-l', str(last), str(pdf), str(Path(d) / 'p')],
                           capture_output=True)
        if r.returncode:
            return None
        pages = {}
        for f in Path(d).glob('p-*.pgm'):
            data = f.read_bytes()
            m = re.match(rb'P5\s+(?:#[^\n]*\n\s*)*(\d+)\s+(\d+)\s+(\d+)\s', data)
            if m:
                pages[int(f.stem.rsplit('-', 1)[1])] = (int(m[1]), int(m[2]), data[m.end():])
        return pages


def hidden_text(pdf, max_pages=6, dpi=110):
    """Fail on text a recruiter can't see but a parser reads: white/near-white or covered text (no visible ink in the
    word's box on the rendered page), text under ~4pt, text outside the page box, and instructions aimed at AI screeners.
    Uses poppler (pdftotext -bbox, pdftoppm, pdftohtml); without pdftoppm only the size, page-box and phrase checks run.
    -> {'ok', 'method', 'issues': [{'kind', 'page', 'words', 'sample'}], 'summary'}"""
    if not shutil.which('pdftotext'):
        return {'ok': True, 'method': 'unavailable', 'issues': [], 'summary': 'pdftotext not installed; hidden-text check skipped'}
    pages = _words(pdf)[:max_pages]
    found = {}   # (kind, page) -> [words]

    def flag(kind, page, word):
        found.setdefault((kind, page), []).append(word)

    gray = _gray_pages(pdf, dpi, len(pages)) if pages else None
    s = dpi / 72.0
    for n, pw, ph, ws in pages:
        img = (gray or {}).get(n)
        for x0, y0, x1, y1, t in ws:
            if x1 <= 0 or y1 <= 0 or x0 >= pw or y0 >= ph:
                flag('off_page', n, t); continue
            if (y1 - y0) < TINY_PT or (len(t) >= 3 and (x1 - x0) / len(t) < TINY_PT * 0.25):
                flag('tiny_text', n, t); continue
            if img and any(ch.isalnum() for ch in t):   # separators like | or · can't hide keywords
                W, H, px = img
                a, b = max(0, int(x0 * s)), min(W, int(x1 * s) + 1)
                top, bot = max(0, int(y0 * s)), min(H, int(y1 * s) + 1)
                if b <= a or bot <= top:
                    continue
                lo, hi = 255, 0
                for row in range(top, bot):
                    seg = px[row * W + a: row * W + b]
                    lo, hi = min(lo, min(seg)), max(hi, max(seg))
                if hi - lo < MIN_CONTRAST:
                    flag('invisible_text', n, t)
    for n, t in _offpage_texts(pdf):
        flag('off_page', n, t)
    text = ' '.join(w[4] for _, _, _, ws in pages for w in ws)
    for hit in injection_hits(text):
        flag('ai_instructions', 0, hit)
    names = {'invisible_text': 'white, near-white or covered text', 'tiny_text': 'text under 4pt',
             'off_page': 'text outside the page', 'ai_instructions': 'instructions aimed at AI screeners'}
    issues = [{'kind': k, 'page': p or None, 'words': len(ws), 'sample': ' '.join(ws)[:160]}
              for (k, p), ws in sorted(found.items(), key=lambda x: (x[0][1], x[0][0]))]
    where = lambda i: f" on page {i['page']}" if i['page'] else ''  # noqa: E731
    summary = 'no hidden text' if not issues else '; '.join(f'{names[i["kind"]]}{where(i)}: "{i["sample"][:60]}"' for i in issues)
    return {'ok': not issues, 'method': 'render+bbox' if gray is not None else 'bbox', 'issues': issues, 'summary': summary}

