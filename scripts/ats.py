"""ATS-style score: keyword coverage on the PDF's text layer + parse checks.

keywords.json (written by Claude from the job description, in the job's own wording):
  {"required": [{"term": "product management", "synonyms": ["product manager"]}, ...],
   "preferred": [{"term": "Figma"}, ...]}
Score = 70% required coverage + 20% preferred coverage + 10% parse health.
A synonym-only match counts 0.7. A term counts once however often it appears (no reward for stuffing).
"""
import re, subprocess

HEADINGS = ['professional summary', 'experience', 'skills', 'education']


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


def parse_health(raw, facts):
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
    }
    return checks, round(100 * sum(checks.values()) / len(checks))


def score_text(raw, kw, facts):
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
    checks, health = parse_health(raw, facts)
    score = round(0.7 * parts['required'] + 0.2 * parts['preferred'] + 0.1 * health)
    return {'score': score, 'required_pct': round(parts['required']), 'preferred_pct': round(parts['preferred']),
            'parse_health': health, 'parse_checks': checks, 'terms': rows,
            'gaps': [r['term'] for r in rows if r['status'] == 'gap']}


def score_pdf(pdf, kw, facts):
    return score_text(text_of(pdf), kw, facts)
