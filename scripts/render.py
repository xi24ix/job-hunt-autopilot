"""Render an ATS-safe resume PDF (single column, real text layer, tagged PDF) from a resolved spec.

Uses Playwright with the user's installed Chrome or Edge, wherever it is, falling back to Playwright's own Chromium.
Tries progressively tighter layouts until the resume fits `max_pages`.

Templates (TEMPLATES) change only typography, color, spacing and header composition. Every template keeps the
same single reading column, the same section headings and body structure, real text and system fonts only.
"""
import base64, html, os, re, shutil, subprocess, sys
from pathlib import Path

# The original look, kept as the "classic" template. Do not change it: existing resumes are built with it.
CSS = '''@page{size:A4;margin:%(m)s}*{box-sizing:border-box}html{font-variant-ligatures:none;font-kerning:normal}
body{font:%(fs)spt/%(lh)s Arial,Helvetica,sans-serif;color:#1c1c22;margin:0;letter-spacing:0}
h1{font-size:21pt;line-height:1.1;margin:0;color:#23195f}.t{font-size:12pt;font-weight:700;color:#3a2fb0;margin:3pt 0 1pt}.sub{margin:0 0 3pt;color:#44444f}
.c{margin:0;padding-bottom:5pt;border-bottom:1.2pt solid #3a2fb0}a{color:#2a3fb5;text-decoration:none}
h2{font-size:11pt;color:#23195f;margin:%(h2)spt 0 3pt;padding-bottom:1.5pt;border-bottom:.6pt solid #c9c7e0;break-after:avoid}
h3{font-size:10.2pt;margin:%(h3)spt 0 0;break-after:avoid}.co{margin:0 0 2pt;color:#3a3a44;break-after:avoid}
h4{font-size:%(fs)spt;margin:%(h4)spt 0 1pt;color:#3a2fb0;break-after:avoid}
p{margin:0 0 2pt;orphans:2;widows:2}ul{margin:0 0 1pt;padding:0;list-style:none}li{margin:0 0 %(li)spt;padding-left:9pt;text-indent:-6.1pt;break-inside:avoid}.tech{color:#44444f;break-inside:avoid;break-before:avoid}
.n{white-space:nowrap}.ph{float:right;width:66pt;height:66pt;border-radius:50%%;margin:0 0 4pt 10pt;object-fit:cover;object-position:42%% 0;background:#ecebf7}'''
PRESETS = [dict(fs=9.6, lh=1.3, m='13mm 15mm', h2=8, h3=6, h4=5, li=1.4),
           dict(fs=9.4, lh=1.25, m='12mm 14mm', h2=7, h3=5, h4=4, li=1),
           dict(fs=9.2, lh=1.21, m='11mm 14mm', h2=6, h3=4.5, h4=3.2, li=.6),
           dict(fs=9, lh=1.18, m='10mm 13mm', h2=5, h3=4, h4=2.6, li=.4)]

# ---------- templates ----------
# Public metadata (the dashboard lists these). photo: the template shows the optional round photo (model['photo']).
TEMPLATES = [
    {'key': 'classic', 'name': 'Classic', 'ats': 'safe', 'photo': True,
     'description': 'Arial with indigo accents and underlined headings. The original balanced all-rounder.'},
    {'key': 'modern', 'name': 'Modern', 'ats': 'safe', 'photo': True,
     'description': 'Avenir Next / Segoe UI, teal accent, spaced-caps headings with a short accent bar.'},
    {'key': 'executive', 'name': 'Executive', 'ats': 'safe', 'photo': False,
     'description': 'Centered serif name in caps over a double rule, navy ruled headings. Formal and senior.'},
    {'key': 'minimal', 'name': 'Minimal', 'ats': 'safe', 'photo': False,
     'description': 'Monochrome Helvetica, light-weight name, airy spaced-caps headings. For conservative industries.'},
    {'key': 'compact', 'name': 'Compact', 'ats': 'safe', 'photo': False,
     'description': 'One-line header and job lines, green left-rule headings, tighter type. Fits the most per page.'},
    {'key': 'elegant', 'name': 'Elegant', 'ats': 'safe', 'photo': False,
     'description': 'Charter / Georgia serif, centered header, claret headings between hairlines. Refined.'},
    {'key': 'technical', 'name': 'Technical', 'ats': 'safe', 'photo': False,
     'description': 'Segoe UI / Helvetica Neue, cobalt accent, monospace section labels, dates and skill labels. For engineering.'},
    {'key': 'bold', 'name': 'Bold', 'ats': 'safe', 'photo': False,
     'description': 'Full-width rust header band with white type and tinted heading bars. Confident.'},
]

_FONTS = {'@SANS@': '"Helvetica Neue",Helvetica,Arial,"Liberation Sans",sans-serif',
          '@SERIF@': 'Charter,"Bitstream Charter","Iowan Old Style","Sitka Text",Georgia,Cambria,"Liberation Serif",serif',
          '@MONO@': 'Menlo,Consolas,"DejaVu Sans Mono","Liberation Mono",monospace'}


def _t(bullet_em, own):
    """Shared rules for the non-classic templates + the template's own CSS.
    bullet_em: width of the "• " prefix in the body font, for a clean hanging indent.
    Placeholders: the PRESETS keys (auto-fit), plus mt/mx (top/side page margin)."""
    s = ('@page{size:A4;margin:%(m)s}*{box-sizing:border-box}'
         'html{font-variant-ligatures:none;font-kerning:normal;-webkit-print-color-adjust:exact;print-color-adjust:exact}\n'
         'body{margin:0;font-size:%(fs)spt;line-height:%(lh)s;letter-spacing:0}h1,h2,h3,h4,p{margin:0}'
         'a{color:inherit;text-decoration:none}\n'
         '.hd{break-inside:avoid;display:flow-root}h2{margin:%(h2)spt 0 3pt;break-after:avoid}'
         'h3{margin:%(h3)spt 0 0;break-after:avoid}.co{margin:0 0 2pt;break-after:avoid}\n'
         'h4{font-size:%(fs)spt;margin:%(h4)spt 0 1pt;break-after:avoid}p{margin:0 0 2pt;orphans:2;widows:2}'
         'ul{margin:0 0 1pt;padding:0;list-style:none}\n'
         'li{margin:0 0 %(li)spt;padding-left:calc(BWem + 2.8pt);text-indent:-BWem;break-inside:avoid}'
         '.tech{break-inside:avoid;break-before:avoid}.n,.ci,.cd{white-space:nowrap}\n'
         '.ph{float:right;width:64pt;height:64pt;border-radius:50%%;margin:0 0 4pt 12pt;object-fit:cover;object-position:42%% 0}'
         ).replace('BW', str(bullet_em)) + own
    for k, v in _FONTS.items():
        s = s.replace(k, v)
    return s


_STYLE = {
    'classic': dict(css=CSS),

    'modern': dict(sep=' | ', css=_t(.75, '''
body{font-family:"Avenir Next","Segoe UI","Helvetica Neue","Noto Sans",Arial,sans-serif;color:#1d2427}b{font-weight:600}
.hd{padding-bottom:8pt;border-bottom:.75pt solid #cfdcda}
h1{font-size:24pt;line-height:1.05;font-weight:600;letter-spacing:-.012em;color:#0f1a1c}
.t{font-size:11.5pt;font-weight:600;color:#0f766e;margin-top:4pt}.sub{color:#4b5759;margin-top:1pt}
.c{color:#36423f;margin-top:5pt}.sep{color:#8fa3a0}
h2{font-size:8.8pt;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:#0f766e;padding-top:5pt;
background:linear-gradient(#0f766e,#0f766e) no-repeat 0 0/16pt 1.6pt}
h3{font-size:10.4pt;font-weight:600;color:#0f1a1c}.co{color:#4b5759}.cd{color:#0f766e;font-weight:500}
h4{font-weight:600;color:#1d2427}.tech{color:#4b5759}.ph{background:#e6efee}''')),

    'executive': dict(sep=' | ', css=_t(.628, '''
body{font-family:@SANS@;color:#1e232b}
.hd{text-align:center;padding-bottom:7pt;border-bottom:3pt double #1c2e4a}
h1{font-family:@SERIF@;font-size:22pt;line-height:1.1;font-weight:400;letter-spacing:.06em;text-transform:uppercase;color:#1c2e4a}
.t{font-size:10pt;font-weight:600;letter-spacing:.06em;text-transform:uppercase;color:#1c2e4a;margin-top:4pt}
.sub{color:#4a5260;margin-top:2pt}.c{color:#333a45;margin-top:4pt}.sep{color:#8a94a6}
h2{font-size:9.6pt;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:#1c2e4a;padding-bottom:2pt;border-bottom:.8pt solid #1c2e4a}
h3{font-size:10.2pt;font-weight:700;color:#141a22}.co{color:#3f4754}.cd{font-weight:600;color:#1c2e4a}
h4{font-weight:600;color:#1c2e4a}.tech{color:#4a5260}''')),

    'minimal': dict(sep=' | ', css=_t(.628, '''
body{font-family:@SANS@;color:#1a1a1a}
.hd{padding-bottom:9pt;border-bottom:.5pt solid #1a1a1a}
h1{font-size:25pt;line-height:1.05;font-weight:300;letter-spacing:-.015em;color:#000}
.t{font-size:11pt;font-weight:500;color:#1a1a1a;margin-top:4pt}.sub{color:#555;margin-top:1pt}
.c{color:#444;margin-top:6pt}.sep{color:#9a9a9a}
h2{font-size:8.4pt;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:#1a1a1a;margin:calc(%(h2)spt + 3pt) 0 4pt}
h3{font-size:10.2pt;font-weight:700;color:#000}.co{color:#555}
h4{font-weight:700;color:#333}.tech{color:#555}''')),

    'compact': dict(sep=' | ', one_line=True, css=_t(.628, '''
body{font-family:Arial,"Helvetica Neue",Helvetica,"Liberation Sans",sans-serif;color:#1c2321;
font-size:calc(%(fs)spt - .3pt);line-height:calc(%(lh)s - .05)}
.hd{padding-bottom:4pt;border-bottom:1pt solid #2b5c45}
h1{display:inline;font-size:17pt;line-height:1.2;font-weight:700;color:#173326}
.t{display:inline;font-size:11pt;font-weight:700;color:#2b5c45;margin-left:4pt;padding-left:7pt;border-left:1pt solid #a9c2b5}
.sub{color:#46524d;margin-top:1pt}.c{color:#36403c}.sep{color:#93a69c}
h2{font-size:9.2pt;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:#2b5c45;line-height:1.2;
border-left:2.4pt solid #2b5c45;padding-left:5pt;margin:calc(%(h2)spt * .75) 0 2pt}
h3{display:inline-block;font-size:calc(%(fs)spt + .3pt);font-weight:700;color:#14201b;margin-top:calc(%(h3)spt * .75)}
.co{display:inline;color:#46524d;margin-left:2pt;padding-left:5pt;border-left:.8pt solid #a9c2b5}
.co+ul,.co+h4,.co+p{break-before:avoid}h4{font-size:inherit;color:#2b5c45;margin-top:calc(%(h4)spt * .7)}
.tech{color:#46524d}''')),

    'elegant': dict(sep=' · ', css=_t(.868, '''
body{font-family:@SERIF@;color:#231f1e}
.hd{text-align:center;padding-bottom:3pt}
h1{font-size:26pt;line-height:1.08;font-weight:400;letter-spacing:.02em;color:#1b1515}
.t{font-size:11.5pt;font-style:italic;color:#7a1f33;margin-top:3pt}.sub{color:#5a5250;margin-top:1pt}
.c{color:#3d3735;margin-top:5pt}.sep{color:#b08f97}
h2{display:flex;align-items:center;gap:9pt;font-size:9.6pt;font-weight:400;letter-spacing:.06em;text-transform:uppercase;color:#7a1f33;margin-bottom:4pt}
h2::before,h2::after{content:"";flex:1;border-top:.5pt solid #d8c6ca}
h3{font-size:10.6pt;font-weight:700;color:#1b1515}.co{font-style:italic;color:#4d4543}
h4{font-style:italic;font-weight:400;color:#7a1f33}.tech{color:#4d4543}''')),

    'technical': dict(sep=' | ', css=_t(.634, '''
body{font-family:"Segoe UI",Roboto,"Noto Sans","Helvetica Neue",Arial,sans-serif;color:#1b2230}
.hd{padding-bottom:7pt;border-bottom:.75pt solid #c9d3e6}
h1{font-size:22pt;line-height:1.08;font-weight:700;letter-spacing:-.015em;color:#0d1626}
.t{font-size:11pt;font-weight:600;color:#1849a9;margin-top:3pt}
.sub{font-family:@MONO@;font-size:.86em;color:#4a5568;margin-top:3pt}.c{color:#333d4d;margin-top:4pt}.sep{color:#9aa6bb}
h2{display:flex;align-items:center;gap:7pt;font-family:@MONO@;font-size:8.4pt;font-weight:600;letter-spacing:.04em;text-transform:uppercase;color:#1849a9}
h2::after{content:"";flex:1;border-top:.6pt solid #c9d3e6}
h3{font-size:10.4pt;font-weight:600;color:#0d1626}.co{color:#4a5568}.cd{font-family:@MONO@;font-size:.88em;color:#1849a9}
h4{font-weight:600;color:#1b2230;padding-left:5pt;border-left:1.6pt solid #1849a9}.tech{color:#4a5568}
.tech b,.sk b{font-family:@MONO@;font-size:.88em;font-weight:600;color:#1849a9}''')),

    'bold': dict(sep=' | ', css=_t(.628, '''
@page{margin:%(mt)s 0}@page:first{margin-top:0}
body{font-family:@SANS@;color:#1f1b18;padding:0 %(mx)s}
.hd{background:#9a3412;color:#fff;margin:0 calc(-1 * %(mx)s) 6pt;padding:%(mt)s %(mx)s 11pt}
h1{font-size:27pt;line-height:1.02;font-weight:700;letter-spacing:-.02em;color:#fff}
.t{font-size:12pt;font-weight:600;color:#ffe4d6;margin-top:4pt}.sub{color:#fcd5c2;margin-top:1pt}
.c{color:#fff;margin-top:7pt}.sep{color:#f0a585}
h2{font-size:9.4pt;font-weight:700;letter-spacing:.05em;text-transform:uppercase;color:#7c2d12;background:#f8ebe4;padding:2.2pt 6pt 2pt;margin-bottom:4pt}
h3{font-size:10.4pt;font-weight:700;color:#14110f}.co{color:#55493f}.cd{color:#9a3412;font-weight:600}
h4{font-weight:700;color:#9a3412}.tech{color:#55493f}''')),
}
assert [t['key'] for t in TEMPLATES] == list(_STYLE)


def get_template(key):
    """Template metadata by key; ValueError listing the valid keys otherwise."""
    for t in TEMPLATES:
        if t['key'] == key:
            return t
    raise ValueError(f"unknown resume template {key!r}; valid templates: {', '.join(t['key'] for t in TEMPLATES)}")


def css(key, preset):
    """The template's stylesheet for one auto-fit preset."""
    get_template(key)
    mt, mx = (preset['m'].split() * 2)[:2]
    return _STYLE[key]['css'] % dict(preset, mt=mt, mx=mx)


# ---------- markup ----------
LONG = 95   # a token longer than this (a web address, usually) is wider than the page, so it may break


def e(x):
    """Escape, and keep hyphenated/slashed tokens (Next.js, CI/CD) on one line unless they are too long for it."""
    def keep(m):
        t = m.group(1)
        return f'<span class="n">{t}</span>' if len(t) <= LONG else re.sub(r'([-/])', r'\1<wbr>', t)
    s = re.sub(r'(\w+(?:[-/]\w+)+)', keep, html.escape(str(x)))
    return re.sub(r'[\w@.]{%d,}' % LONG, lambda m: '<wbr>'.join(re.findall(r'.{1,%d}' % (LONG // 2), m.group(0))), s)


def _href(url):
    """facts.yaml web addresses are written with or without https://."""
    url = str(url).strip()
    return html.escape(url if re.match(r'(?:https?://|mailto:|tel:)', url, re.I) else 'https://' + url)


def _bullets(xs):
    o, ul = '', False
    for x in xs:
        if x.startswith('Tech: '):
            if ul:
                o += '</ul>'; ul = False
            o += f'<p class="tech"><b>Tech:</b> {e(x[6:])}</p>'
        else:
            if not ul:
                o += '<ul>'; ul = True
            o += f'<li>• {e(x)}</li>'
    return o + ('</ul>' if ul else '')


def _link(text, url):
    return f'<a href="{_href(url)}">{e(text)}</a>' if url else e(text)


def _header(m, photo_data, key):
    """classic keeps its original header markup; the others wrap it in <header> with styled separators."""
    if key == 'classic':
        L = [_link(c.get('text'), c.get('url')) for c in m['contact']]
        k = m.get('contact_split') or len(L)
        contact = ' | '.join(L[:k]) + ('<br>' + ' | '.join(L[k:]) if L[k:] else '')
        h = (f'<img class="ph" alt="" src="{photo_data}">' if photo_data else '')
        h += f'<h1>{e(m["name"])}</h1><p class="t">{e(m["title"])}</p>'
        if m.get('sub'):
            h += f'<p class="sub">{e(m["sub"])}</p>'
        return h + f'<p class="c">{contact}</p>'
    st = _STYLE[key]
    sep = f'<span class="sep">{st["sep"]}</span>'
    L = [f'<span class="ci">{_link(c.get("text"), c.get("url"))}</span>' for c in m['contact']]
    k = len(L) if st.get('one_line') else (m.get('contact_split') or len(L))
    contact = sep.join(L[:k]) + ('<br>' + sep.join(L[k:]) if L[k:] else '')
    h = '<header class="hd">'
    if photo_data and get_template(key)['photo']:
        h += f'<img class="ph" alt="" src="{photo_data}">'
    # the space keeps name and title apart in the text layer when a template sets them on one line
    h += f'<h1>{e(m["name"])}</h1> <p class="t">{e(m["title"])}</p>'
    if m.get('sub'):
        h += f'<p class="sub">{e(m["sub"])}</p>'
    return h + f'<p class="c">{contact}</p></header>'


def _education(m):
    if not m['education']:
        return ''
    h = '<h2>Education</h2>'
    for d in m['education']:
        dates = ' - '.join(e(x) for x in (d.get('start'), d.get('end')) if x)
        school = f", {e(d['school'])}" if d.get('school') else ''
        note = f" {e(d['note'])}." if d.get('note') else ''
        h += f"<p><b>{e(d['degree'])}</b>{school}{', ' + dates if dates else ''}.{note}</p>"
    return h


def page_html(m, photo_data=None, template='classic'):
    key = get_template(template)['key']
    h = _header(m, photo_data, key)
    if m.get('summary'):
        h += f'<h2>Professional Summary</h2><p>{e(m["summary"])}</p>'
    if m.get('core'):
        h += f'<h2>Core Skills</h2><p>{e(m["core"])}</p>'
    if not m['experience']:   # a first resume: studies carry it, so they come before the skills list
        h += _education(m)
    else:
        h += '<h2>Professional Experience</h2>'
    for j in m['experience']:
        loc = f', {e(j["location"])}' if j.get('location') else ''
        if key == 'classic':  # original markup, byte for byte
            h += f'<h3>{e(j["title"])}</h3><p class="co">{e(j["company"])}{loc} | {e(j["start"])} - {e(j["end"])}</p>'
        else:  # spans let templates style company and dates; the space separates them when set on one line
            h += (f'<h3>{e(j["title"])}</h3> <p class="co"><span class="cn">{e(j["company"])}{loc}</span> | '
                  f'<span class="cd">{e(j["start"])} - {e(j["end"])}</span></p>')
            if not (j.get('intro') or j['groups'] or j['bullets']):
                h += '<div></div>'   # a role with no bullets still ends its line when a template sets roles on one line
        if j.get('intro'):
            h += f'<p>{e(j["intro"])}</p>'
        if j['bullets']:   # before the projects: printed after them, they would read as part of the last project
            h += _bullets(j['bullets'])
        for head, url, xs in j['groups']:
            h += f'<h4>{e(head)}' + (f' | <a href="{_href(url)}">{e(url)}</a>' if url else '') + '</h4>' + _bullets(xs)
    if m['skills']:
        sk = '' if key == 'classic' else ' class="sk"'
        h += '<h2>Skills</h2>' + ''.join(f'<p{sk}><b>{e(t)}:</b> {e(x)}</p>' for t, x in m['skills'])
    if m['experience']:
        h += _education(m)
    if m['certifications']:
        h += '<h2>Certifications</h2>' + ''.join(f'<p>{e(x)}</p>' for x in m['certifications'])
    if m['publications']:
        h += '<h2>Publications</h2>' + ''.join(
            f"<p>{e(p['title'])}" + (f", <a href=\"{_href(p['url'])}\">{e(p['url'])}</a>" if p.get('url') else '') + '</p>'
            for p in m['publications'])
    if m.get('languages'):
        h += f'<h2>Languages</h2><p>{e(m["languages"])}</p>'
    return h


def pages(pdf):
    out = subprocess.run(['pdfinfo', str(pdf)], capture_output=True, text=True).stdout
    return int(re.search(r'Pages:\s+(\d+)', out)[1])


def _browsers_elsewhere():
    """Chrome-family browsers outside the standard folders: moved to another drive or the user's own Applications (macOS), or
    installed under another name (Linux)."""
    if sys.platform == 'darwin':
        for app, name in (('com.google.Chrome', 'Google Chrome'), ('com.microsoft.edgemac', 'Microsoft Edge')):
            try:
                found = subprocess.run(['mdfind', f"kMDItemCFBundleIdentifier == '{app}'"], capture_output=True, text=True, timeout=10).stdout
            except (OSError, subprocess.TimeoutExpired):
                return
            for path in found.splitlines():
                exe = Path(path) / 'Contents' / 'MacOS' / name
                if exe.exists():
                    yield str(exe)
    else:
        for name in ('google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser', 'microsoft-edge'):
            if shutil.which(name):
                yield shutil.which(name)


def launch_browser(p):
    """(browser, where it was found) for making PDFs: installed Chrome, then Edge, one elsewhere, then Playwright's own."""
    for ch in ('chrome', 'msedge'):
        try:
            return p.chromium.launch(channel=ch), ch
        except Exception:
            pass
    for exe in _browsers_elsewhere():
        try:
            return p.chromium.launch(executable_path=exe), exe
        except Exception:
            pass
    return p.chromium.launch(), 'chromium'


def render(model, pdf, home=None, template='classic'):
    """Write the PDF in the given template (see TEMPLATES); returns the page count."""
    t = get_template(template)
    from playwright.sync_api import sync_playwright
    photo = None
    if model.get('photo') and home and t['photo']:
        p = Path(home) / model['photo']
        if p.exists():
            photo = f'data:image/{"jpeg" if p.suffix.lower() in (".jpg", ".jpeg") else "png"};base64,' + base64.b64encode(p.read_bytes()).decode()
    body = page_html(model, photo, t['key'])
    limit = model.get('max_pages', 2)
    pdf = Path(pdf)
    tmp = pdf.with_name(f'.{pdf.stem}.{os.getpid()}.tmp.pdf')   # the old PDF stays until the new one passes every check
    try:
        with sync_playwright() as p:
            b, _ = launch_browser(p)
            pg = b.new_page()
            n = None
            for s in PRESETS:
                pg.set_content(f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{html.escape(model["name"])} - '
                               f'{html.escape(model["title"])} Resume</title><style>{css(t["key"], s)}</style></head><body>{body}</body></html>')
                pg.pdf(path=str(tmp), prefer_css_page_size=True, print_background=True, tagged=True)
                n = pages(tmp)
                if n <= limit:
                    break
            b.close()
        guard(tmp)
        os.replace(tmp, pdf)
    finally:
        tmp.unlink(missing_ok=True)
    return n


class HiddenTextError(ValueError):
    pass


def guard(pdf):
    """Every rendered PDF must pass the hidden-text check (ats.hidden_text); a failing PDF is deleted, never kept."""
    import ats
    r = ats.hidden_text(pdf)
    if not r['ok']:
        Path(pdf).unlink(missing_ok=True)
        raise HiddenTextError(f"resume PDF refused: {r['summary']}")
    return r


def pdf_text(pdf):
    return subprocess.run(['pdftotext', '-enc', 'UTF-8', str(pdf), '-'], capture_output=True, text=True).stdout
