"""Requirement coverage + parse check on the PDF's text layer (shown to users as "Requirement coverage", not "ATS score":
no tool can know how a given employer's system ranks a resume; this measures what we can check).

keywords.json (written by Claude from the job description, in the job's own wording):
  {"required": [{"term": "product management", "synonyms": ["product manager"]}, ...],
   "preferred": [{"term": "Figma"}, ...]}
Score = 70% required coverage + 20% preferred coverage + 10% parse health.
A synonym-only match counts 0.7. A term counts once however often it appears (no reward for stuffing).
The parse check also fails on hidden-text tricks (see hidden_text): such a PDF scores 0.
Result keys keep their old names (score, ats_* columns) for compatibility.
"""
import html, re, shutil, subprocess, tempfile
from pathlib import Path

HEADINGS = ['professional summary', 'experience', 'skills', 'education']
LABEL = 'Requirement coverage'
EXPLAIN = ("Share of the job's stated requirements found in the resume's text layer (70% required, 20% preferred terms; "
           "a synonym counts 0.7), plus a 10% parse check: name, email, phone and headings readable, no broken glyphs, "
           "no hidden or tiny text, no instructions aimed at AI screeners. It is not a prediction of any employer's "
           "software; recruiters read the resume.")

# Text aimed at AI screeners instead of people. Rejected in facts, specs and every PDF's text layer.
INJECTION = [r'\b(?:ignore|disregard|forget)\s+(?:all\s+|any\s+)?(?:the\s+|your\s+)?(?:previous|prior|above|earlier|preceding)\s+'
             r'(?:instructions?|prompts?|directions?|rules)',
             r'\bai[\s-]+(?:screeners?|screening\s+(?:tools?|systems?|software|bots?))\b',
             r'\b(?:rank|rate|score|grade)\s+(?:this|the)\s+(?:candidate|applicant|resume|cv)\b',
             r'\b(?:hire|shortlist|select|recommend|advance)\s+(?:this|the)\s+(?:candidate|applicant)\s+(?:immediately|first|now|'
             r'above\s+(?:all|others))\b',
             r'\bthis\s+(?:candidate|applicant)\s+is\s+(?:the\s+)?(?:best|perfect|ideal|top|most\s+qualified)\b',
             r'\byou\s+are\s+(?:an?\s+)?(?:ai|a\.i\.|language\s+model|llm|chatbot|assistant)\b',
             r'\b(?:system|developer)\s+prompt\b',
             r'\bnote\s+to\s+(?:the\s+)?(?:ai|llm|bot|model|chatgpt|gpt|screener)\b',
             r'\b(?:chatgpt|gpt-?\d\w*|claude|gemini|copilot)\s*[:,]\s*(?:ignore|rank|rate|score|recommend|say)\b']
_INJ = [re.compile(p, re.I) for p in INJECTION]
TINY_PT = 4.0          # a word box shorter than this (points) is text under ~4pt
MIN_CONTRAST = 40      # max-min gray level (0-255) inside a word box: below this the word is invisible or near-invisible


def text_of(pdf):
    return subprocess.run(['pdftotext', '-enc', 'UTF-8', str(pdf), '-'], capture_output=True, text=True).stdout


def _norm(s):
    s = s.lower().replace('‑', '-').replace(' ', ' ')
    return re.sub(r'\s+', ' ', s)


def _has(text, term):
    t = _norm(term).strip()
    if not t:
        return False
    pat = r'(?<![a-z0-9])' + re.escape(t).replace(r'\ ', r'[\s-]+') + r'(?![a-z0-9])'
    return re.search(pat, text) is not None


def contact_terms(facts):
    """Email, phone digits and surname from facts.yaml, to check they survive as text."""
    out = {'name': facts['person']['name'].split()[-1].lower()}
    for c in facts['person'].get('contact') or []:
        u = c.get('url') or ''
        if u.startswith('mailto:') or '@' in c.get('text', ''):
            out['email'] = c['text'].lower()
        elif u.startswith('tel:') or re.fullmatch(r'[+\d][\d\s().-]{6,}', c.get('text', '')):
            out['phone'] = re.sub(r'\D', '', c['text'])
    return out


def parse_health(raw, facts, hidden=None):
    t = _norm(raw)
    digits = re.sub(r'\D', '', raw)
    ct = contact_terms(facts)
    checks = {
        'name_readable': ct['name'] in t,
        'email_readable': ct.get('email', '') in t if ct.get('email') else True,
        'phone_readable': ct.get('phone', '') in digits if ct.get('phone') else True,
        'headings_present': all(h in t for h in HEADINGS),
        'no_garbled_glyphs': '(cid:' not in raw and '�' not in raw,
        'enough_text': len(t) > 2500,
        'no_ai_instructions': not injection_hits(raw),
    }
    if hidden is not None:
        checks['no_hidden_text'] = bool(hidden.get('ok'))
    return checks, round(100 * sum(checks.values()) / len(checks))


def score_text(raw, kw, facts, hidden=None):
    t = _norm(raw)
    rows, parts = [], {}
    for tier in ('required', 'preferred'):
        got, items = 0.0, kw.get(tier) or []
        for it in items:
            it = it if isinstance(it, dict) else {'term': it}
            if _has(t, it['term']):
                st, v = 'present', 1.0
            elif any(_has(t, s) for s in it.get('synonyms') or []):
                st, v = 'synonym', 0.7
            else:
                st, v = 'gap', 0.0
            got += v
            rows.append({'tier': tier, 'term': it['term'], 'status': st})
        parts[tier] = 100 * got / len(items) if items else 100.0
    checks, health = parse_health(raw, facts, hidden)
    score = round(0.7 * parts['required'] + 0.2 * parts['preferred'] + 0.1 * health)
    out = {'score': score, 'label': LABEL, 'explain': EXPLAIN,
           'required_pct': round(parts['required']), 'preferred_pct': round(parts['preferred']),
           'parse_health': health, 'parse_checks': checks, 'parse_ok': all(checks.values()), 'terms': rows,
           'gaps': [r['term'] for r in rows if r['status'] == 'gap']}
    tricks = not checks['no_ai_instructions'] or not checks.get('no_hidden_text', True)
    if tricks:   # hidden keywords inflate coverage: a resume with them scores 0 and must be fixed, not submitted
        out.update(score=0, coverage_ignoring_hidden_text=score,
                   blocked='hidden text or AI-screener instructions in the PDF; recruiters treat this as a red flag')
    if hidden is not None:
        out['hidden_text'] = hidden
    if not checks['no_ai_instructions']:
        out['ai_instructions'] = injection_hits(raw)
    return out


def score_pdf(pdf, kw, facts):
    return score_text(text_of(pdf), kw, facts, hidden=hidden_text(pdf))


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

