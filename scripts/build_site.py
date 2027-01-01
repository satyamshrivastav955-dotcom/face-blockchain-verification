"""
Assemble the public website into _site/:  python scripts/build_site.py

The front page is the real desk playing a recording of the built-in example (web/site/), and /verifier/ is the
page that checks proof files. Build both first: cd web && npm ci && npm run build:site && npm run build:verifier
Preview it with: python -m http.server --directory _site
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "_site"
FRONT = ROOT / "web" / "dist-site"
VERIFIER = ROOT / "web" / "dist-verifier"
PREVIEW = ROOT / "assets" / "readme" / "desk.webp"  # the picture shown where the link is shared


def main() -> int:
    if not (FRONT / "index.html").is_file() or not (VERIFIER / "index.html").is_file():
        print("build it first: cd web && npm ci && npm run build:site && npm run build:verifier", file=sys.stderr)
        return 1
    if not (FRONT / "example" / "recording.json").is_file():
        print("the recording is missing: python scripts/record_example.py", file=sys.stderr)
        return 1
    shutil.rmtree(SITE, ignore_errors=True)
    shutil.copytree(FRONT, SITE)
    shutil.copytree(VERIFIER, SITE / "verifier")
    if PREVIEW.is_file():
        shutil.copyfile(PREVIEW, SITE / PREVIEW.name)
    print(f"{SITE.relative_to(ROOT)}: {sum(f.stat().st_size for f in SITE.rglob('*') if f.is_file()) // 1024} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
