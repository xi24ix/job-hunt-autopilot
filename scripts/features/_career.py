"""Shared helpers for the "after you apply" features: follow-ups, interview prep, warm paths.

Not a feature module itself (the leading underscore keeps it out of the feature loader). Everything here prepares
context and checks drafts; nothing sends a message, an email or a connection request.
"""
import datetime as dt, html, json, re
from pathlib import Path
from urllib.parse import urlparse

import db, paths

CAREER_KINDS = ('followup', 'interview_prep', 'outreach')

_MONTH = (r'(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|'
          r'oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)')
_DATES = [re.compile(p, re.I) for p in (
    r'\b\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?' + _MONTH + r'\b\.?(?:,?\s+\d{4})?',
    r'\b' + _MONTH + r'\.?\s+\d{1,2}(?:st|nd|rd|th)?\b(?:,?\s+\d{4})?',
    r'\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?)?',
    r'\b\d{1,2}[/.]\d{1,2}[/.]\d{2,4}\b',
    r'\b\d{1,2}(?::\d{2})?\s*(?:am|pm)\b',
    r'\b\d{1,2}:\d{2}\b',
)]
# Job boards and ATS hosts: their URLs are not the employer's own site.
BOARD_HOSTS = ('linkedin.', 'indeed.', 'bayt.', 'gulftalent.', 'naukrigulf.', 'naukri.', 'glassdoor.', 'greenhouse.io',
               'lever.co', 'ashbyhq.', 'workable.', 'myworkdayjobs.', 'workday.', 'icims.', 'taleo.', 'smartrecruiters.',
               'successfactors.', 'remotive.', 'remoteok.', 'himalayas.', 'weworkremotely.', 'jobvite.', 'bamboohr.',
               'recruitee.', 'teamtailor.', 'breezy.hr', 'example.com', 'manual:')


# ---------- time ----------
def now_dt():
    return dt.datetime.now().astimezone()


def iso(d):
    return d.isoformat(timespec='seconds')


def parse_mtime(p):
    return dt.datetime.fromtimestamp(Path(p).stat().st_mtime).astimezone()


def parse(ts):
    """ISO timestamp (with or without zone) -> aware datetime, or None."""
    if not ts:
        return None
    try:
        d = dt.datetime.fromisoformat(str(ts).replace('Z', '+00:00'))
    except ValueError:
        try:
            d = dt.datetime.fromisoformat(str(ts)[:10])
        except ValueError:
            return None
    return d if d.tzinfo else d.astimezone()


# ---------- config / args ----------
def profile():
    try:
        import rules
        return rules.profile() or {}
    except Exception:
        return {}


def opts(a):
    """Split ['x', '--force', '--channel', 'email'] into (['x'], {'force': '', 'channel': 'email'})."""
    args, opt, i = [], {}, 0
    while i < len(a):
        if a[i].startswith('--'):
            nxt = a[i + 1] if i + 1 < len(a) else None
            if nxt is None or nxt.startswith('--'):
                opt[a[i][2:]] = ''; i += 1
            else:
                opt[a[i][2:]] = nxt; i += 2
        else:
            args.append(a[i]); i += 1
    return args, opt


def file_url(p):
    try:
        rel = Path(p).resolve().relative_to(paths.home().resolve())
    except ValueError:
        return None
    from urllib.parse import quote
    return '/files/' + quote(str(rel))


# ---------- context for drafting agents ----------
def job_brief(j):
    keep = ('id', 'title', 'company', 'location', 'work_mode', 'platform', 'url', 'apply_url', 'apply_type', 'status',
            'fit_score', 'family', 'variant', 'applied_at', 'outcome', 'outcome_at', 'salary_text', 'notes', 'careers_url')
    return {k: j.get(k) for k in keep if k in j}


def employer_site(j):
    """The employer's own site, when the apply/job URL points at it (not a job board or ATS)."""
    for u in (j.get('apply_url'), j.get('url')):
        if not u or not str(u).startswith('http'):
            continue
        host = (urlparse(u).hostname or '').lower()
        if host and not any(b in host for b in BOARD_HOSTS):
            return f'https://{host}'
    return None


def job_context(c, jid, desc_chars=4000):
    j = db.get(c, jid)
    out = job_brief(j)
    out['description'] = (j.get('description') or '')[:desc_chars] or None
    try:
        out['fit_reasons'] = json.loads(j['fit_reasons']) if j.get('fit_reasons') else None
    except ValueError:
        out['fit_reasons'] = j.get('fit_reasons')
    out['employer_site'] = employer_site(j)
    spec = db.job_dir(jid) / 'spec.json'
    if spec.exists():   # which facts the tailored resume they received used
        try:
            s = json.loads(spec.read_text())
            out['resume_spec'] = {'base': s.get('base'), 'title': s.get('title'), 'summary': s.get('summary'),
                                  'bullets': [b for je in s.get('jobs') or [] for b in
                                              (je.get('bullets') or []) + [x for g in je.get('groups') or [] for x in g.get('bullets') or []]]}
        except ValueError:
            pass
    if j.get('resume_path'):
        out['resume_url'] = file_url(paths.home() / j['resume_path'])
    return out


def facts_context(variant=None):
    """What a drafting agent may claim: the fact bank plus the person, schools and employers."""
    import facts
    b = facts.Bank()
    F = b.facts
    P = F.get('person') or {}
    d = b.dump()
    v = (F.get('variants') or {}).get(variant) if variant else None
    return {
        'name': P.get('name'), 'headline': P.get('headline'),
        'contact': [ct.get('text') for ct in P.get('contact') or []],
        'variant': {'key': variant, 'title': v.get('title'), 'summary': v.get('summary')} if v else None,
        'employers': [{'company': j.get('company'), 'title': j.get('title'), 'start': j.get('start'), 'end': j.get('end')}
                      for j in F.get('jobs') or []],
        'schools': [{'school': e.get('school'), 'degree': e.get('degree'), 'end': e.get('end')} for e in F.get('education') or []],
        'certifications': F.get('certifications') or [],
        'languages': F.get('languages'),
        'bullets': d['bullets'],
        'skill_items': d['skill_items'],
        'avoid_claims': d['avoid_claims'],
    }


# ---------- truth check for free text ----------
def strip_dates(text):
    for rx in _DATES:
        text = rx.sub(' ', text)
    return text


def _drop_sentence_starts(msg, text):
    """Drop ordinary words flagged only because they start a sentence or bullet (e.g. ['Shared'])."""
    import ast, re
    m = re.search(r"\[(.*)\]\s*$", msg)
    if not m:
        return msg
    try:
        terms = ast.literal_eval('[' + m.group(1) + ']')
    except Exception:
        return msg
    def starts_only(t):
        # True when the word is a plain capitalized word and every occurrence opens a sentence or bullet.
        if not (isinstance(t, str) and t.isalpha() and t[:1].isupper() and not t.isupper()):
            return False
        hits = list(re.finditer(r'\b' + re.escape(t) + r'\b', text))
        return bool(hits) and all(re.search(r'(^|[.!?:\n•*-])\s*$', text[:x.start()]) for x in hits)
    keep = [t for t in terms if not starts_only(t)]
    if not keep:
        return ''
    return msg[:m.start()] + repr(keep)


def claim_check(text, field='draft', bank=None):
    """Check generated free text against facts.yaml. Returns (errors, warnings).

    Blocking: numbers, degrees/certifications/licences and avoid-list terms that facts.yaml does not back, and claim rules.
    Not blocking: names and terms facts.yaml doesn't contain (employer names, contact names and job terms are expected
    in a message; they are listed as a warning so the user can see them). Dates and times are ignored.
    """
    import facts
    b = bank or facts.Bank()
    errs, warns = [], []
    b.check_text(field, strip_dates(text or ''), errs, warns)
    errors = [e for e in errs if 'names/terms not in facts.yaml' not in e]
    names = [_drop_sentence_starts(e, text or '') for e in errs if 'names/terms not in facts.yaml' in e]
    names = [e for e in names if e]
    warnings = [e.replace('names/terms not in facts.yaml', 'names/terms not in facts.yaml (fine for the employer or a contact, '
                          'never for your own experience)') for e in names]
    return errors, warnings


def words(text):
    return len(re.findall(r"\S+", text or ''))


# ---------- Studio tasks ----------
def tasks_for(kind, **match):
    """Tasks of this kind whose request matches every key in `match`, newest first."""
    with db.connect() as c:
        rows = c.execute('SELECT id, status, request, result, error, created_at, finished_at FROM tasks WHERE kind=? '
                         'ORDER BY id DESC LIMIT 200', (kind,)).fetchall()
    out = []
    for r in rows:
        try:
            req = json.loads(r['request'] or '{}')
        except ValueError:
            continue
        if all(str(req.get(k)) == str(v) for k, v in match.items()):
            d = dict(r)
            d['request'] = req
            try:
                d['result'] = json.loads(d['result']) if d['result'] else None
            except ValueError:
                pass
            out.append(d)
    return out


def task_brief(t):
    return {k: t.get(k) for k in ('id', 'status', 'error', 'created_at', 'finished_at')} if t else None


def queue_task(req, reuse=True):
    """Queue a Studio task (run by `claude -p` through the dashboard's worker). Returns (task_id, reused: bool).

    Inside the dashboard server the worker is woken at once. From the CLI the task is only queued: the dashboard picks
    it up when it runs (starting a worker here would mark the dashboard's running task as dead)."""
    import studio
    if reuse:
        match = {k: v for k, v in req.items() if k in ('job_id', 'followup_id', 'mode')}
        live = [t for t in tasks_for(req['kind'], **match) if t['status'] in ('queued', 'running')]
        if live:
            return live[0]['id'], True
    return studio.create(req, start=bool(getattr(studio, '_started', False))), False


def cancel_queued(kind, **match):
    import studio
    n = 0
    for t in tasks_for(kind, **match):
        if t['status'] == 'queued':
            studio.cancel(t['id']); n += 1
    return n


def health_event_cmd():
    """`health-event` comes from the platform-health feature when installed."""
    try:
        import features
        return 'health-event' in features.commands()
    except Exception:
        return False


# ---------- markdown -> safe HTML (for prep.html) ----------
def _inline(s):
    s = html.escape(s, quote=True)
    s = re.sub(r'`([^`]+)`', r'<code>\1</code>', s)
    s = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', s)
    s = re.sub(r'(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])', r'<em>\1</em>', s)

    def link(m):
        url = html.unescape(m.group(2))
        if not re.match(r'https?://', url, re.I):
            return m.group(1)
        return f'<a href="{html.escape(url, quote=True)}" rel="noopener noreferrer" target="_blank">{m.group(1)}</a>'
    return re.sub(r'\[([^\]]+)\]\(([^)\s]+)\)', link, s)


def md_to_html(md):
    """Small, strict Markdown subset: headings, paragraphs, lists (one nesting level), checkboxes, tables, quotes, rules.
    All text is escaped; only http(s) links are kept. No raw HTML passes through."""
    out, para, lists, i = [], [], [], 0
    lines = (md or '').replace('\r\n', '\n').split('\n')

    def flush_para():
        if para:
            out.append('<p>' + _inline(' '.join(para)) + '</p>'); para.clear()

    def close_lists(depth=0):
        while len(lists) > depth:
            out.append(f'</{lists.pop()}>')

    while i < len(lines):
        ln = lines[i]
        st = ln.strip()
        m_h = re.match(r'^(#{1,6})\s+(.*)$', st)
        m_li = re.match(r'^(\s*)([-*+]|\d+[.)])\s+(.*)$', ln)
        if not st:
            flush_para(); close_lists(); i += 1; continue
        if m_h:
            flush_para(); close_lists()
            n = len(m_h.group(1))
            text = m_h.group(2).strip()
            slug = re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-')[:60]
            out.append(f'<h{n} id="{slug}">{_inline(text)}</h{n}>'); i += 1; continue
        if re.match(r'^(-{3,}|\*{3,}|_{3,})$', st):
            flush_para(); close_lists(); out.append('<hr>'); i += 1; continue
        if st.startswith('|') and i + 1 < len(lines) and re.match(r'^\s*\|?\s*:?-{2,}', lines[i + 1]):
            flush_para(); close_lists()
            cells = lambda r: [x.strip() for x in r.strip().strip('|').split('|')]
            head = cells(st)
            out.append('<table><thead><tr>' + ''.join(f'<th>{_inline(x)}</th>' for x in head) + '</tr></thead><tbody>')
            i += 2
            while i < len(lines) and lines[i].strip().startswith('|'):
                out.append('<tr>' + ''.join(f'<td>{_inline(x)}</td>' for x in cells(lines[i])) + '</tr>'); i += 1
            out.append('</tbody></table>'); continue
        if st.startswith('>'):
            flush_para(); close_lists()
            q = []
            while i < len(lines) and lines[i].strip().startswith('>'):
                q.append(lines[i].strip()[1:].strip()); i += 1
            out.append('<blockquote>' + _inline(' '.join(q)) + '</blockquote>'); continue
        if m_li:
            flush_para()
            depth = 1 + (1 if len(m_li.group(1).replace('\t', '    ')) >= 2 and lists else 0)
            tag = 'ol' if m_li.group(2)[0].isdigit() else 'ul'
            close_lists(depth)
            if len(lists) < depth:
                lists.append(tag); out.append(f'<{tag}>')
            body = m_li.group(3)
            m_cb = re.match(r'^\[([ xX])\]\s+(.*)$', body)
            if m_cb:
                mark = '&#9745;' if m_cb.group(1).lower() == 'x' else '&#9744;'
                out.append(f'<li class="task"><span class="box">{mark}</span> {_inline(m_cb.group(2))}</li>')
            else:
                out.append(f'<li>{_inline(body)}</li>')
            i += 1; continue
        if lists and ln.startswith('  '):   # continuation of a list item
            out[-1] = out[-1][:-5] + ' ' + _inline(st) + '</li>'; i += 1; continue
        close_lists()
        para.append(st); i += 1
    flush_para(); close_lists()
    return '\n'.join(out)


PAGE_CSS = '''
:root{--bg:#fbfaf7;--fg:#1d1c1a;--muted:#6b675f;--line:#e4e0d6;--accent:#2f5d50;--chip:#eef3f0}
@media (prefers-color-scheme:dark){:root{--bg:#161615;--fg:#ecebe6;--muted:#a19d93;--line:#2f2e2a;--accent:#8cc5b2;--chip:#1f2a26}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,Roboto,sans-serif}
main{max-width:860px;margin:0 auto;padding:40px 28px 80px}
header.meta{color:var(--muted);font-size:13px;margin-bottom:8px;letter-spacing:.02em}
h1{font-size:30px;line-height:1.2;margin:0 0 24px;letter-spacing:-.01em}
h2{font-size:20px;margin:40px 0 12px;padding-top:16px;border-top:1px solid var(--line);color:var(--accent)}
h3{font-size:17px;margin:24px 0 8px}
h4,h5,h6{font-size:15px;margin:18px 0 6px}
p,ul,ol,table,blockquote{margin:0 0 14px}
ul,ol{padding-left:22px}
li{margin:4px 0}
li.task{list-style:none;margin-left:-22px}
li.task .box{display:inline-block;width:20px;color:var(--accent)}
code{font:13px/1.4 ui-monospace,SFMono-Regular,Menlo,monospace;background:var(--chip);padding:1px 5px;border-radius:4px}
table{border-collapse:collapse;width:100%;font-size:14px}
th,td{border-bottom:1px solid var(--line);padding:8px 10px;text-align:left;vertical-align:top}
th{color:var(--muted);font-weight:600;font-size:12px;text-transform:uppercase;letter-spacing:.04em}
blockquote{border-left:3px solid var(--accent);padding:4px 14px;color:var(--muted)}
a{color:var(--accent)}
hr{border:0;border-top:1px solid var(--line);margin:28px 0}
nav.toc{font-size:13px;color:var(--muted);margin:0 0 8px}
nav.toc a{color:var(--muted);text-decoration:none;margin-right:12px;white-space:nowrap}
nav.toc a:hover{color:var(--accent)}
@media print{body{background:#fff;color:#000}main{padding:0}h2{break-after:avoid}nav.toc{display:none}}
'''


def html_page(title, md, meta=''):
    body = md_to_html(md)
    toc = ''.join(f'<a href="#{m.group(1)}">{m.group(2)}</a>' for m in re.finditer(r'<h2 id="([^"]*)">(.*?)</h2>', body))
    return ('<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; img-src data:">'
            f'<title>{html.escape(title)}</title><style>{PAGE_CSS}</style></head><body><main>'
            f'<header class="meta">{html.escape(meta)}</header>'
            + (f'<nav class="toc">{toc}</nav>' if toc else '') + body + '</main></body></html>\n')
