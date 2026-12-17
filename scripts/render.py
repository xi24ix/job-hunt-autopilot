"""Render an ATS-safe resume PDF (single column, real text layer, tagged PDF) from a resolved spec.

Uses Playwright with the user's installed Chrome (channel="chrome"), falling back to bundled Chromium.
Tries progressively tighter layouts until the resume fits `max_pages`.
"""
import base64, html, re, subprocess
from pathlib import Path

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


def e(x):
    """Escape, and keep hyphenated/slashed tokens (Next.js, CI/CD) on one line."""
    return re.sub(r'(\w+(?:[-/]\w+)+)', r'<span class="n">\1</span>', html.escape(str(x)))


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
    return f'<a href="{html.escape(url)}">{e(text)}</a>' if url else e(text)


def page_html(m, photo_data=None):
    L = [_link(c.get('text'), c.get('url')) for c in m['contact']]
    k = m.get('contact_split') or len(L)
    contact = ' | '.join(L[:k]) + ('<br>' + ' | '.join(L[k:]) if L[k:] else '')
    h = (f'<img class="ph" alt="" src="{photo_data}">' if photo_data else '')
    h += f'<h1>{e(m["name"])}</h1><p class="t">{e(m["title"])}</p>'
    if m.get('sub'):
        h += f'<p class="sub">{e(m["sub"])}</p>'
    h += f'<p class="c">{contact}</p>'
    if m.get('summary'):
        h += f'<h2>Professional Summary</h2><p>{e(m["summary"])}</p>'
    if m.get('core'):
        h += f'<h2>Core Skills</h2><p>{e(m["core"])}</p>'
    h += '<h2>Professional Experience</h2>'
    for j in m['experience']:
        loc = f', {e(j["location"])}' if j.get('location') else ''
        h += f'<h3>{e(j["title"])}</h3><p class="co">{e(j["company"])}{loc} | {e(j["start"])} - {e(j["end"])}</p>'
        if j.get('intro'):
            h += f'<p>{e(j["intro"])}</p>'
        for head, url, xs in j['groups']:
            h += f'<h4>{e(head)}' + (f' | <a href="https://{html.escape(url)}">{e(url)}</a>' if url else '') + '</h4>' + _bullets(xs)
        if j['bullets']:
            h += _bullets(j['bullets'])
    if m['skills']:
        h += '<h2>Skills</h2>' + ''.join(f'<p><b>{e(t)}:</b> {e(x)}</p>' for t, x in m['skills'])
    if m['education']:
        h += '<h2>Education</h2>'
        for d in m['education']:
            dates = f", {e(d.get('start'))} - {e(d.get('end'))}" if d.get('start') else (f", {e(d.get('end'))}" if d.get('end') else '')
            note = f" {e(d['note'])}." if d.get('note') else ''
            h += f"<p><b>{e(d['degree'])}</b>, {e(d.get('school', ''))}{dates}.{note}</p>"
    if m['certifications']:
        h += '<h2>Certifications</h2>' + ''.join(f'<p>{e(x)}</p>' for x in m['certifications'])
    if m['publications']:
        h += '<h2>Publications</h2>' + ''.join(
            f"<p>{e(p['title'])}" + (f", <a href=\"https://{html.escape(p['url'])}\">{e(p['url'])}</a>" if p.get('url') else '') + '</p>'
            for p in m['publications'])
    if m.get('languages'):
        h += f'<h2>Languages</h2><p>{e(m["languages"])}</p>'
    return h


def pages(pdf):
    out = subprocess.run(['pdfinfo', str(pdf)], capture_output=True, text=True).stdout
    return int(re.search(r'Pages:\s+(\d+)', out)[1])


def render(model, pdf, home=None):
    """Write the PDF; returns the page count."""
    from playwright.sync_api import sync_playwright
    photo = None
    if model.get('photo') and home:
        p = Path(home) / model['photo']
        if p.exists():
            photo = 'data:image/png;base64,' + base64.b64encode(p.read_bytes()).decode()
    body = page_html(model, photo)
    limit = model.get('max_pages', 2)
    with sync_playwright() as p:
        try:
            b = p.chromium.launch(channel='chrome')
        except Exception:
            b = p.chromium.launch()
        pg = b.new_page()
        n = None
        for s in PRESETS:
            pg.set_content(f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{html.escape(model["name"])} - '
                           f'{html.escape(model["title"])} Resume</title><style>{CSS % s}</style></head><body>{body}</body></html>')
            pg.pdf(path=str(pdf), prefer_css_page_size=True, print_background=True, tagged=True)
            n = pages(pdf)
            if n <= limit:
                break
        b.close()
    return n


def pdf_text(pdf):
    return subprocess.run(['pdftotext', '-enc', 'UTF-8', str(pdf), '-'], capture_output=True, text=True).stdout
