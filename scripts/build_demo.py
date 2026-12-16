"""Build the static demo: web/ with demo mode switched on, plus recorded data, into demo-dist/.

    uv run python scripts/build_demo.py [--data demo-data] [--out demo-dist]

The normal app never sees any of this: demo mode is the `window.NS_DEMO` flag set by demo-config.js, which only
this script writes. All URLs are made relative so the folder works under any sub-path (GitHub Pages).
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PORTFOLIO = "https://jeevan516.github.io/jeevan-Dutta/"

BANNER_CSS = """
.demo-banner{display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;justify-content:center;padding:8px 16px;
background:var(--surface-2);color:var(--ink);border-bottom:1px solid var(--line);font-size:.85rem}
.demo-banner a{color:var(--accent);text-decoration:underline;text-underline-offset:3px}
"""


def make_relative(html: str) -> str:
    return re.sub(r'(href|src)="/(?!/)', r'\1="./', html)


def build(data: Path, out: Path) -> None:
    snap = json.loads((data / "snapshot.json").read_text(encoding="utf-8"))
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(ROOT / "web", out)
    shutil.copytree(data, out / "data")
    html = make_relative((out / "index.html").read_text(encoding="utf-8"))
    banner = (
        f'<div class="demo-banner" role="note"><strong>Demo</strong> &middot; recorded real runs and data snapshot from '
        f"{snap['taken_at']} &middot; free text needs the local model and index &middot; "
        f'<a href="{PORTFOLIO}">back to the portfolio</a></div>'
    )
    html = html.replace(
        '<script src="./js/theme.js"></script>',
        '<script src="./demo-config.js"></script>\n  <script src="./js/theme.js"></script>',
    )
    html = html.replace('<a class="skip"', banner + '\n  <a class="skip"', 1)
    html = html.replace(
        '<link rel="stylesheet" href="./styles.css">',
        '<link rel="stylesheet" href="./styles.css">\n  <link rel="stylesheet" href="./demo.css">',
    )
    html = re.sub(r'Local only, <span class="mono">127\.0\.0\.1:8823</span>\.', "Static demo of a local app.", html)
    (out / "index.html").write_text(html, encoding="utf-8")
    (out / "demo-config.js").write_text(f"window.NS_DEMO = {json.dumps(snap)};\n", encoding="utf-8")
    (out / "demo.css").write_text(BANNER_CSS, encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="demo-data")
    ap.add_argument("--out", default="demo-dist")
    args = ap.parse_args()
    build(Path(args.data), Path(args.out))
    print(f"built {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
