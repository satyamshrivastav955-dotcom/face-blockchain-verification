"""
The public website in a real browser: the recorded example from the first click to a checked proof file.

The page may only ever ask its own server for its own files. Skips when Playwright, an installed Chrome/Edge or
the built pages (``cd web && npm run build:site && npm run build:verifier``) are missing.
"""

from __future__ import annotations

import functools
import http.server
import json
import re
import threading
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

WEB = Path(__file__).resolve().parent.parent / "web"
pytestmark = pytest.mark.skipif(
    not (WEB / "dist-site" / "index.html").exists() or not (WEB / "dist-verifier" / "index.html").exists(),
    reason="build the website first (cd web && npm run build:site && npm run build:verifier)",
)
expect = sync_api.expect


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002 - signature mandated by the base class
        pass


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as pw:
        for channel in ("chrome", "msedge"):
            try:
                b = pw.chromium.launch(channel=channel)
                break
            except Exception:  # noqa: BLE001
                b = None
        if b is None:
            pytest.skip("no installed Chrome or Edge for Playwright")
        yield b
        b.close()


@pytest.fixture
def visit(browser):
    """Open a built folder. Fails at the end if the page asked anyone else for anything, or wrote an error."""
    servers, pages = [], []

    def go(folder: str, **size):
        handler = functools.partial(_Quiet, directory=str(WEB / folder))
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        view = {"width": size.get("width", 1366), "height": size.get("height", 820)}
        page = browser.new_page(viewport=view, reduced_motion="reduce")  # nothing to wait for
        page.asked, page.errors, page.home = [], [], f"http://127.0.0.1:{server.server_port}/"
        page.on("request", lambda r: page.asked.append((r.method, r.url)))
        page.on("pageerror", lambda e: page.errors.append(str(e)))
        page.on("console", lambda m: page.errors.append(m.text) if m.type == "error" else None)
        page.goto(page.home)
        pages.append(page)
        return page

    yield go
    for page in pages:
        assert not page.errors, page.errors
        strangers = [u for m, u in page.asked if m != "GET" or not u.startswith((page.home, "data:"))]
        assert not strangers, strangers
        page.close()
    for server in servers:
        server.shutdown()


def play(page):
    page.get_by_role("button", name="Run the example").click()
    page.get_by_role("button", name="Look for Grace Hopper").click()
    page.get_by_role("heading", name="Found Grace Hopper on 4 pages.").wait_for(timeout=20_000)


def test_from_the_first_click_to_a_checked_proof(visit, tmp_path):
    page = visit("dist-site")
    assert page.get_by_role("button", name="Use my camera").count() == 0, "a recording cannot look at anyone"
    play(page)
    page.locator(".photo.yes").first.click()
    page.get_by_role("button", name="Yes, that’s Grace Hopper").click()
    page.get_by_role("button", name="Keep as evidence").click()
    page.get_by_role("button", name="Ask for it to be taken down").click()
    page.get_by_label("Your name").fill("Ada Example")
    expect(page.get_by_label("The letter")).to_have_value(re.compile(r"Ada Example\n\[how to reach you\]$"))
    page.get_by_role("button", name="Check all of it again").click()
    expect(page.locator(".checks")).to_contain_text("The saved page is the one the record describes")
    with page.expect_download() as waiting:
        page.get_by_role("link", name="Proof file", exact=True).click()
    proof = tmp_path / "proof.zip"
    waiting.value.save_as(proof)

    checker = visit("dist-verifier")
    checker.set_input_files("#files", str(proof))
    expect(checker.locator("#result")).to_contain_text("this is the saved page it describes")
    expect(checker.locator("#result")).to_contain_text("Made from the built-in example")


def test_the_story_is_there_and_its_links_lead_somewhere(visit):
    page = visit("dist-site")
    for heading in (
        "From one photo to a list of links",
        "99.65% accurate, on what?",
        "Why a blockchain",
        "What it won’t do",
    ):
        assert page.get_by_role("heading", name=heading).count() == 1
    assert page.locator(".story > .strings .cord").count() == 6
    assert page.get_by_role("button", name="Choose a photo").count() == 0, "a recording cannot search"
    expect(page.get_by_text("to search with your own photo, you need the program")).to_be_visible()
    page.get_by_role("link", name="Search my own photo").click()
    expect(page.get_by_role("heading", name="Search with your own photo")).to_be_in_viewport()
    assert page.get_by_role("link", name="Download for Windows").get_attribute("href").endswith("/releases/latest")
    page.get_by_role("link", name="How it works").click()
    page.locator(".drawn").scroll_into_view_if_needed()
    expect(page.locator(".drawn figcaption b").first).to_have_text(re.compile(r"0\.\d\d"))
    example = page.get_by_role("link", name="Get one from the example").get_attribute("href")
    assert (WEB / "dist-site" / example).is_file()
    assert page.get_by_role("link", name="Check a proof file").get_attribute("href") == "verifier/"


def test_on_a_phone(visit):
    page = visit("dist-site", width=390, height=844)
    assert page.get_by_role("button", name="Run the example").bounding_box()["y"] < 800, "visible without scrolling"
    play(page)
    assert page.evaluate("document.documentElement.scrollWidth") <= 390, "nothing sticks out sideways"
    page.locator(".photo.yes").first.click()
    expect(page.get_by_role("heading", name="The same face")).to_be_visible()


def test_the_numbers_on_the_page_are_the_numbers_of_the_program():
    """The website is plain HTML, so nothing else would notice if a rule changed."""
    from src.verification.odds import CALIBRATIONS, LEAST_FMR, chance_of_any, lines_for

    html = (WEB / "site" / "index.html").read_text(encoding="utf-8")
    rows = re.findall(
        r'<tr><th scope="row">([\d,]+)</th><td[^>]*>([\d.]+)%</td><td>([\d.]+)%<small>line at ([\d.]+)', html
    )
    assert [r[0] for r in rows] == ["1", "25", "100", "1,000"]
    engine = type("Engine", (), {"name": "onnx-arcface-r50"})()
    calibration = CALIBRATIONS[engine.name]
    for faces, fixed, moving, line in rows:
        n = int(faces.replace(",", ""))
        lines = lines_for(engine, n, possible=0.25)
        for shown, fmr in ((fixed, calibration.fmr_at(0.25)), (moving, calibration.fmr_at(lines.strong))):
            digits = len(shown.partition(".")[2])
            assert round(100 * chance_of_any(max(fmr, LEAST_FMR), n), digits) == float(shown)
        assert round(lines.strong, 2) == float(line)

    benchmark = json.loads((WEB.parent / "docs/results/lfw_benchmark.json").read_text(encoding="utf-8"))
    accuracy = benchmark["engines"]["arcface-r50"]["accuracy_10fold_mean"]
    assert f"{100 * accuracy:.2f}% of the {benchmark['pairs']:,} photo pairs" in html
    copies = json.loads((WEB.parent / "docs/results/provenance_eval.json").read_text(encoding="utf-8"))
    either = [v["either"] for v in copies["positives"].values()]
    assert f"{sum(e['k'] for e in either):,} of {sum(e['n'] for e in either):,}" in html
    recording = json.loads((WEB / "site/public/example/recording.json").read_text(encoding="utf-8"))
    assert recording["subject"]["engine"]["name"] == engine.name
