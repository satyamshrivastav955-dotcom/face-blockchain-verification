"""
Take the README and website pictures from the running program:  python scripts/capture_screenshots.py

Needs the built interface (cd web && npm ci && npm run build && npm run build:verifier), the face models and
`pip install playwright`, which uses the Chrome or Edge you already have.

Everything shown is the real interface and the real face engine on the built-in example, with a simulated
Bitcoin (scripts/sandbox.py). No personal pictures, no evidence of yours and no network are involved.
"""

from __future__ import annotations

import functools
import http.server
import io
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import uvicorn  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from PIL import Image  # noqa: E402
from playwright.sync_api import Browser, Page, sync_playwright  # noqa: E402

from scripts.sandbox import build  # noqa: E402

OUT = ROOT / "assets" / "readme"
WIDTH = 1600


def save(page: Page, name: str, **options) -> None:
    page.wait_for_timeout(900)  # for the string to be pulled tight and the ink to dry
    shot = Image.open(io.BytesIO(page.screenshot(**options))).convert("RGB")
    if shot.width > WIDTH:
        shot = shot.resize((WIDTH, round(shot.height * WIDTH / shot.width)), Image.Resampling.LANCZOS)
    path = OUT / f"{name}.webp"
    shot.save(path, quality=86, method=6)
    print(f"{path.name}  {path.stat().st_size // 1024} KB")


def serve(app: FastAPI) -> str:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    return f"http://127.0.0.1:{port}"


def button(page: Page, name: str) -> None:
    page.get_by_role("button", name=name).click()


def desk_screens(browser: Browser, url: str, proof: Path) -> None:
    """The example from the first click to the letter. Leaves its proof file at *proof*."""
    page = browser.new_context(viewport={"width": 1440, "height": 860}, device_scale_factor=2).new_page()
    page.goto(url)
    button(page, "Run the example")
    button(page, "Look for Grace Hopper")
    page.get_by_role("heading", name="Found Grace Hopper on 4 pages.").wait_for(timeout=60_000)
    page.mouse.move(1420, 20)
    save(page, "desk")
    page.locator(".photo.yes").nth(2).click()  # the hardest one: 80 pixels wide
    page.locator(".theirs img").wait_for()
    page.mouse.move(5, 5)
    page.wait_for_timeout(1500)
    save(page, "plate")
    button(page, "Yes, that’s Grace Hopper")
    button(page, "Keep as evidence")
    button(page, "Ask for it to be taken down")
    button(page, "Look now")  # the simulated Bitcoin has a block ready
    page.get_by_text("Locked in Bitcoin block").wait_for()
    page.mouse.move(5, 5)
    save(page, "letter")
    with page.expect_download() as waiting:
        page.get_by_role("link", name="Proof file", exact=True).click()
    waiting.value.save_as(proof)
    page.context.close()


def checker_screen(browser: Browser, proof: Path, header: bytes) -> None:
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *_args) -> None:
            pass

    handler = functools.partial(Quiet, directory=str(ROOT / "web" / "dist-verifier"))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    page = browser.new_context(viewport={"width": 860, "height": 1120}, device_scale_factor=2).new_page()

    def explorer(route, request) -> None:
        body = "a" * 64 if "/block-height/" in request.url else header.hex()
        route.fulfill(status=200, body=body, headers={"access-control-allow-origin": "*"})

    page.route("https://**/*", explorer)
    page.goto(f"http://127.0.0.1:{server.server_address[1]}/index.html")
    page.set_input_files("#files", str(proof))
    page.wait_for_selector("#result[data-verdict=verified]")
    save(page, "checker")
    server.shutdown()


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="faceproof-shots-", ignore_cleanup_errors=True) as folder:
        app, library, bitcoin = build(folder, delay=0)
        url, proof = serve(app), Path(folder) / "FaceProof-proof.zip"
        with sync_playwright() as pw:
            browser = None
            for channel in ("chrome", "msedge"):
                try:
                    browser = pw.chromium.launch(channel=channel)
                    break
                except Exception:  # noqa: BLE001
                    continue
            if browser is None:
                raise SystemExit("neither Chrome nor Edge could be started")
            desk_screens(browser, url, proof)
            rows = library.store.list_records()
            checker_screen(browser, proof, bitcoin.header(rows[0]["block_height"]))
            browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
