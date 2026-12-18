"""Render the fictional sample resume (templates/facts.yaml, variant PM) in every resume template and write a
PNG of page 1 to scripts/dashboard/assets/templates/<key>.png for the dashboard's template picker.

Run from anywhere: python3 scripts/make_previews.py [template-key ...]
Needs Playwright + Chrome/Chromium and poppler (pdftoppm). PDFs go to a temp folder and are not kept.
Uses a temporary JOB_HUNT_HOME, so the user's own data is never read.
"""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'scripts' / 'dashboard' / 'assets' / 'templates'
DPI = 80  # A4 at 80 dpi is 661 px wide


def _optimize(src, dst):
    """Palette-quantize (keeps text crisp, cuts size ~3x). Falls back to a plain copy without Pillow."""
    try:
        from PIL import Image
    except ImportError:
        shutil.copy(src, dst)
        return
    im = Image.open(src).convert('RGB')
    im.quantize(colors=128, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE).save(dst, optimize=True)


def main(keys=None):
    tmp = Path(tempfile.mkdtemp(prefix='jh-previews-'))
    os.environ['JOB_HUNT_HOME'] = str(tmp)
    shutil.copy(ROOT / 'templates' / 'facts.yaml', tmp / 'facts.yaml')
    sys.path.insert(0, str(ROOT / 'scripts'))
    import facts, render  # noqa: E402  (after JOB_HUNT_HOME is set)
    try:
        model = facts.Bank().resolve({'base': 'PM'})
        OUT.mkdir(parents=True, exist_ok=True)
        for t in render.TEMPLATES:
            if keys and t['key'] not in keys:
                continue
            pdf = tmp / f"{t['key']}.pdf"
            n = render.render(model, pdf, tmp, t['key'])
            subprocess.run(['pdftoppm', '-png', '-r', str(DPI), '-f', '1', '-l', '1', '-singlefile', str(pdf),
                            str(tmp / t['key'])], check=True)
            dst = OUT / f"{t['key']}.png"
            _optimize(tmp / f"{t['key']}.png", dst)
            print(f"{t['key']:<10} {n} page(s)  {dst.relative_to(ROOT)}  {dst.stat().st_size // 1024} KB")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    main(sys.argv[1:] or None)
