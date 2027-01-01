"""
The desk, used the way a person uses it, in a real browser with a pretend camera.

The web, the face engine and Bitcoin are the stand-ins of test_cases.py. Every request the page makes is
recorded: it may only ever talk to its own server.

Skips when Playwright, an installed Chrome/Edge or the built app (``cd web && npm run build``) is missing.
"""

from __future__ import annotations

import io
import re
import socket
import threading
import time
import zipfile
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
uvicorn = pytest.importorskip("uvicorn")
pytest.importorskip("opentimestamps")

from src.cases.presence import Progress  # noqa: E402
from src.web.app import DIST_DIR, create_app  # noqa: E402

from test_cases import ME, bitcoin, desk, picture  # noqa: E402, F401 - fixtures

pytestmark = pytest.mark.skipif(not (DIST_DIR / "index.html").exists(), reason="build the app first (npm run build)")

expect = sync_api.expect


class Turns:
    """A live check that asks for four turns and is satisfied by any frame, so that the page can be watched doing it."""

    plan = [
        Progress("centre"),
        Progress("turn", "left", 0, yaw=0.5),
        Progress("centre", done=1),
        Progress("turn", "up", 1, nod=0.5),
        Progress("passed", done=4),
    ]

    def __init__(self, _on_file, *, threshold):
        self.frames = 0

    def see(self, _faces, _image):
        self.frames += 1
        return self.plan[min(self.frames // 5, len(self.plan) - 1)]


@pytest.fixture(scope="module")
def browser():
    camera = ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"]
    with sync_api.sync_playwright() as pw:
        for channel in ("chrome", "msedge"):
            try:
                b = pw.chromium.launch(channel=channel, args=camera)
                break
            except Exception:  # noqa: BLE001
                b = None
        if b is None:
            pytest.skip("no installed Chrome or Edge for Playwright")
        yield b
        b.close()


class App:
    """A running server, and a page open on it."""

    def __init__(self, folder: Path, browser, desk, width: int = 1440, height: int = 900) -> None:  # noqa: F811
        self.folder, self.desk = folder, desk
        desk._live_check = Turns
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        app = create_app(desk.settings, library=desk.library, cases=desk, on_quit=self.stop)
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        deadline = time.time() + 15
        while not self.server.started and time.time() < deadline:
            time.sleep(0.02)
        self.url = f"http://127.0.0.1:{port}"
        self.context = browser.new_context(
            accept_downloads=True, viewport={"width": width, "height": height}, reduced_motion="reduce"
        )
        self.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=self.url)
        self.page = self.context.new_page()
        self.requests: list[str] = []
        self.errors: list[str] = []
        self.page.on("request", lambda r: self.requests.append(r.url))
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.goto(self.url)

    def press(self, name: str, within=None) -> None:
        (within or self.page).get_by_role("button", name=name, exact=True).click()

    def choose(self, button: str, *photos: bytes) -> None:
        paths = []
        for i, data in enumerate(photos):
            paths.append(self.folder / f"photo-{i}.png")
            paths[-1].write_bytes(data)
        with self.page.expect_file_chooser() as chooser:
            self.press(button)
        chooser.value.set_files(paths)

    def title(self, text: str) -> None:
        expect(self.page.get_by_role("heading", level=1)).to_have_text(text, timeout=20_000)

    def download(self, link: str) -> bytes:
        with self.page.expect_download() as download:
            self.page.get_by_role("link", name=link, exact=True).click()
        return Path(download.value.path()).read_bytes()

    def stop(self) -> None:
        self.server.should_exit = True

    def close(self) -> None:
        self.context.close()
        self.stop()
        self.thread.join(10)
        outside = [u for u in self.requests if not u.startswith((self.url, "blob:", "data:"))]
        assert outside == [], "the page contacted another host"
        assert self.errors == []


@pytest.fixture
def app(tmp_path, browser, desk):  # noqa: F811
    running = App(tmp_path, browser, desk)
    yield running
    running.close()


def look_for(app: App, aim: str):
    """Put my photo down and open the slip that says what is sent, with *aim* chosen."""
    app.choose("Choose a photo", ME)
    app.title("On file.")
    app.press("Search the web")
    slip = app.page.get_by_role("region", name="What are you looking for?")
    slip.get_by_role("radio", name=aim).check()
    return slip


def search(app: App) -> None:
    look_for(app, "Me")
    app.press("Agree, then show it’s me")
    app.title("Found you on 2 pages.")


def test_from_a_face_to_a_letter(app, bitcoin):  # noqa: F811
    page = app.page
    seen = threading.Event()

    class Held(Turns):
        """Stays on the first turn until the test has seen it: an order can come and go between two looks."""

        def see(self, faces, image):
            if not seen.is_set():
                self.frames = min(self.frames, 5)
            return super().see(faces, image)

    app.desk._live_check = Held
    app.title("Where on the web is this face?")

    # The list of what is sent comes first, and nothing has been sent when it is shown.
    slip = look_for(app, "Me")
    expect(slip).to_contain_text("a copy of your photo without its metadata")
    expect(slip).to_contain_text("This uses 2 searches")
    assert not app.desk.web.asked

    app.press("Agree, then show it’s me")
    camera = page.get_by_role("region", name="Camera")
    expect(camera.get_by_role("status")).to_have_text("Turn your head left")
    expect(camera.locator(".marks")).to_be_visible()  # the face the engine sees is drawn on the picture
    assert not app.desk.web.asked
    seen.set()
    app.title("Found you on 2 pages.")
    assert len(app.desk.web.asked) == 1

    ledger = page.locator(".ledger").first
    expect(ledger).to_contain_text("Same face2")
    expect(ledger).to_contain_text("Could not be opened1")
    expect(page.get_by_role("button", name="3 others put aside")).to_be_visible()

    page.get_by_role("button", name=re.compile("^Compare Page 1 ")).click()
    plate = page.get_by_role("dialog", name="The same face")
    expect(plate).to_contain_text("less than 1 in 10,000")
    expect(plate.get_by_role("img", name=re.compile("Two faceprints"))).to_be_visible()
    app.press("That’s me", plate)
    expect(plate.get_by_label("Lock it on Bitcoin")).to_be_checked()
    expect(plate.get_by_label("Ask the Internet Archive for a copy too")).not_to_be_checked()
    app.press("Keep as evidence", plate)
    app.press("Ask for it to be taken down", plate)
    assert not app.desk.archived

    locker = page.get_by_role("dialog", name="Evidence locker")
    expect(locker).to_contain_text("On its way into a Bitcoin block.")
    letter = locker.get_by_label("The letter", exact=True)
    expect(letter).to_have_value(re.compile("https://photos.example.org/me"))
    locker.get_by_label("Your name").fill("Asha R")
    locker.get_by_label("It is my photograph, used without permission").check()
    expect(letter).to_have_value(re.compile(r"penalty of perjury[\s\S]*Asha R"))
    app.press("Copy the letter", locker)
    assert "Asha R" in page.evaluate("navigator.clipboard.readText()")
    with zipfile.ZipFile(io.BytesIO(app.download("Proof file"))) as proof:
        assert {"record.json", "page.warc.gz", "finding.html"} <= set(proof.namelist())

    bitcoin.mined = True
    app.press("Look now", locker)
    expect(locker).to_contain_text("Locked in Bitcoin block 921,334.")
    app.press("Check all of it again", locker)
    expect(locker.locator(".checks .pass")).to_have_count(3)
    page.keyboard.press("Escape")
    expect(locker.get_by_role("button", name=re.compile("photos.example.org"))).to_contain_text("Bitcoin block 921,334")
    page.keyboard.press("Escape")
    expect(locker).to_have_count(0)
    expect(page.get_by_role("button", name="Evidence locker (1)")).to_be_visible()
    app.title("Found you on 2 pages.")  # the desk was there all along


def test_leaving_the_camera_check_sends_nothing(app):
    app.desk._live_check = type("Never", (Turns,), {"plan": [Progress("failed", hint="This is not the face on file.")]})
    look_for(app, "Me")
    app.press("Agree, then show it’s me")
    camera = app.page.get_by_role("region", name="Camera")
    expect(camera.get_by_role("status")).to_have_text("This is not the face on file.")
    expect(camera.get_by_role("button", name="Try again")).to_be_enabled()
    app.press("Cancel", camera)
    app.title("On file.")
    assert not app.desk.web.asked


def test_a_face_put_on_file_with_the_camera(app):
    app.press("Use my camera")
    app.press("Take the photo")
    app.title("On file.")
    expect(app.page.get_by_alt_text("The face on file")).to_be_visible()


def test_photos_from_this_computer_need_no_search(app):
    page = app.page
    app.choose("Choose a photo", ME)
    app.choose("Check photos I have", picture(80, seed=1), picture(5, seed=2), picture(seed=3))
    app.title("Found this face in 1 photo.")
    page.get_by_role("button", name=re.compile("^Compare photo-0")).click()
    plate = page.get_by_role("dialog", name="The same face")
    expect(plate).to_contain_text("Search the web to see where it is")
    expect(plate.get_by_role("button", name="That’s me")).to_have_count(0)
    page.keyboard.press("Escape")
    app.press("2 others put aside")
    page.get_by_role("button", name=re.compile("^photo-1")).click()
    expect(page.get_by_role("dialog", name="Not the same face")).to_contain_text("where strangers are")
    assert not app.desk.web.asked


def test_a_middling_score_is_shown_as_a_question(app):
    page = app.page
    app.choose("Choose a photo", ME)
    crowds = [picture(*range(1, 9), seed=100 + i) for i in range(20)]
    app.choose("Check photos I have", picture(27, seed=1), *crowds)
    app.title("Found this face in 1 photo.")
    tag = page.get_by_role("button", name=re.compile("^Compare photo-0"))
    expect(tag).to_have_text("0.27 ?")
    tag.click()
    expect(page.get_by_role("dialog", name="Possibly the same face")).to_contain_text("a hint, not an answer")


def test_not_me_cuts_the_string(app):
    page = app.page
    search(app)
    page.get_by_role("button", name=re.compile("^Compare Page 2 ")).click()
    app.press("Not me", page.get_by_role("dialog"))
    app.press("Back to the desk", page.get_by_role("dialog"))
    app.title("Found you on 1 page.")
    expect(page.locator(".ledger").first).to_contain_text("You said it is not you1")
    expect(page.get_by_role("button", name=re.compile("^Compare"))).to_have_count(1)


def test_a_photo_of_a_star_to_every_link(app):
    page = app.page
    app.desk.web.pages = {
        "https://www.instagram.com/p/one": picture(86, seed=1),
        "https://www.instagram.com/p/two": picture(70, seed=2),
        "https://www.youtube.com/watch?v=x": picture(3, 61, seed=3),
        "https://fans.example.org/gallery": picture(80, seed=4),
        "https://shop.example.net/stranger": picture(9, seed=5),
    }
    slip = look_for(app, "A famous person")
    expect(slip.get_by_role("button", name="Agree and search")).to_have_count(0)  # not before we know who it is
    slip.get_by_label("Who is it?").fill("Somebody Else")
    app.press("Check", slip)
    expect(slip.get_by_role("alert")).to_contain_text("This does not look like Somebody Else")
    slip.get_by_label("Who is it?").fill("Grace Hopper")
    app.press("Check", slip)
    expect(slip).to_contain_text("This is Grace Hopper, computer scientist.")
    expect(slip).to_contain_text("This uses 12 searches")
    slip.get_by_label("Ask platform by platform too").uncheck()
    expect(slip).to_contain_text("This uses 4 searches")
    slip.get_by_label("Ask platform by platform too").check()
    assert not app.desk.web.asked
    app.press("Agree and search", slip)
    app.title("Found Grace Hopper on 4 pages.")
    [(_photo, _name, quest)] = app.desk.web.asked
    assert (quest.name, quest.platforms) == ("Grace Hopper", True)
    expect(page.get_by_role("term").filter(has_text="Instagram")).to_be_visible()

    app.press("All 4 links")
    links = page.get_by_role("dialog", name="4 pages")
    expect(links.get_by_role("link", name=re.compile("^Page"))).to_have_count(4)
    app.press("Copy all links", links)
    assert page.evaluate("navigator.clipboard.readText()").splitlines() == [
        "https://www.instagram.com/p/one",
        "https://www.instagram.com/p/two",
        "https://www.youtube.com/watch?v=x",
        "https://fans.example.org/gallery",
    ]
    links.get_by_role("button", name=re.compile("^Instagram")).click()
    expect(links.get_by_role("link", name=re.compile("^Page"))).to_have_count(2)
    expect(links.get_by_role("link", name="Page 1")).to_have_attribute("href", "https://www.instagram.com/p/one")
    table = app.download("Save as a spreadsheet").decode("utf-8-sig").splitlines()
    assert len(table) == 5 and "https://www.youtube.com/watch?v=x" in table[3]

    # From the list to the comparison and back to the list.
    links.get_by_role("button", name="Compare Page 1").click()
    plate = page.get_by_role("dialog", name="The same face")
    app.press("Yes, that’s Grace Hopper", plate)
    app.press("Keep as evidence", plate)
    expect(plate.get_by_role("button", name="Open the evidence")).to_be_visible()
    app.press("Back to the list", plate)
    expect(links).to_be_visible()
    app.press("Back to the desk", links)
    page.get_by_role("button", name="Evidence locker (1)").click()
    locker = page.get_by_role("dialog", name="Evidence locker")
    expect(locker.get_by_label("The letter", exact=True)).to_have_count(0)  # nobody complains in her name


def test_a_long_search_can_be_watched_and_stopped(app):
    """Hundreds of pages take a minute or two. The links are there as they come, and one can have enough of it."""
    page, more = app.page, threading.Event()

    class Slow(dict):
        def get(self, url, default=None):
            if int(url.rsplit("/", 1)[1]) > 15:
                more.wait(20)
            return super().get(url, default)

    app.desk.settings.max_candidates = 40
    app.desk.web.pages = Slow({f"https://site{i}.example.org/{i}": picture(80, seed=i) for i in range(1, 41)})
    try:
        slip = look_for(app, "A famous person")
        slip.get_by_label("Who is it?").fill("Grace Hopper")
        app.press("Check", slip)
        app.press("Agree and search", slip)
        progress = page.get_by_label("Progress")
        expect(progress).to_contain_text("Pages opened15 of 40")
        expect(progress).to_contain_text("With Grace Hopper15")
        app.press("15 links so far")
        links = page.get_by_role("dialog", name="15 pages")
        expect(links.get_by_role("link", name=re.compile("^Page"))).to_have_count(15)
        app.press("Back to the desk", links)
        app.press("That’s enough")
        app.title("Found Grace Hopper on 15 pages.")
        expect(page.get_by_text("You stopped after 15 of 40 pages.")).to_be_visible()
        expect(page.get_by_role("button", name="That’s enough")).to_have_count(0)
    finally:
        more.set()


def test_any_photo_without_saying_who_it_is(app):
    app.desk.web.pages = {
        "https://www.reddit.com/r/pics/1": ME,
        "https://blog.example.org/other": picture(86, seed=1),  # the same person in another picture
    }
    slip = look_for(app, "This photo")
    expect(slip).to_contain_text("This uses 2 searches")
    app.press("Agree and search", slip)
    app.title("Found it on 1 page.")
    ledger = app.page.locator(".ledger").first
    expect(ledger).to_contain_text("Same photo1")
    expect(ledger).to_contain_text("A different photo1")  # and nothing is said about whose face it is
    app.press("1 other put aside")
    app.page.get_by_role("button", name=re.compile("^Page 2")).click()
    expect(app.page.get_by_role("dialog", name="A different photo")).to_be_visible()


def test_a_photo_of_your_own_on_record(app, bitcoin):  # noqa: F811
    page = app.page
    app.press("Evidence locker")
    app.choose("Put a photo on record", picture(seed=5))
    locker = page.get_by_role("dialog", name="Evidence locker")
    app.press("Lock it on Bitcoin", locker)
    bitcoin.mined = True
    app.press("Look now", locker)
    expect(locker).to_contain_text("It existed by 9 October 2025")
    assert app.download("The original") == picture(seed=5)
    app.press("Delete from the locker", locker)
    app.press("Delete it", locker)
    expect(locker.get_by_role("button", name="Put a photo on record")).to_be_visible()
    assert app.desk.library.store.counts() == {"finding": 0, "image": 0}


def test_the_search_key_is_asked_for_where_it_is_needed(app):
    from src.search import build_provider

    page, desk = app.page, app.desk  # noqa: F811
    desk.settings.serpapi_key = ""
    desk._make_provider = lambda name: build_provider(name, desk.settings)
    app.choose("Choose a photo", ME)
    app.press("Search the web")
    page.get_by_label("SerpApi key").fill("a b")
    app.press("Save")
    expect(page.get_by_role("alert")).to_contain_text("does not look like a SerpApi key")
    page.get_by_label("SerpApi key").fill("k3y" * 12)
    app.press("Save")
    expect(page.get_by_role("button", name="Agree and search")).to_be_visible()


def test_settings_and_quitting(app):
    page = app.page
    app.press("Settings")
    sheet = page.get_by_role("dialog", name="Settings")
    app.press("Create a signing key", sheet)
    expect(sheet).to_contain_text("New evidence is signed with your key")
    sheet.get_by_label("Name on your signed photos").fill("Asha")
    sheet.get_by_label("Tick “Lock it on Bitcoin” for me").click()
    expect(sheet.get_by_label("Tick “Lock it on Bitcoin” for me")).not_to_be_checked()
    assert app.desk.library.preferences()["timestamp_new"] is False
    app.press("Quit FaceProof", sheet)
    expect(sheet).to_contain_text("FaceProof has stopped")
    app.thread.join(10)
    app.press("Back to the desk", sheet)
    app.press("Run the example")
    expect(page.get_by_role("alert")).to_contain_text("FaceProof has stopped running")


def test_closing_the_page_forgets_the_photographs(app):
    app.choose("Choose a photo", ME)
    app.title("On file.")
    assert len(app.desk._cases) == 1
    app.page.goto("about:blank")
    app.requests = [u for u in app.requests if u != "about:blank"]
    deadline = time.time() + 5
    while app.desk._cases and time.time() < deadline:
        time.sleep(0.05)
    assert not app.desk._cases


def test_the_built_in_example(app):
    app.press("Run the example")
    app.title("On file.")
    app.press("Look for Grace Hopper")
    app.title("Found Grace Hopper on 6 pages.")  # the stand-in engine calls everyone her; test_real_models.py does not
    expect(app.page.get_by_role("button", name="Search the web")).to_have_count(0)
    assert not app.desk.web.asked


@pytest.mark.parametrize("width", [360, 768])
def test_on_a_small_screen_it_is_a_page(tmp_path, browser, desk, width):  # noqa: F811
    app = App(tmp_path, browser, desk, width, 800)
    fits = lambda: app.page.evaluate("document.documentElement.scrollWidth <= innerWidth")  # noqa: E731
    try:
        assert fits()
        search(app)
        assert fits()
        expect(app.page.locator(".strings path")).to_have_count(0)
        app.page.get_by_role("button", name=re.compile("^Page 1: same face")).click()
        app.press("That’s me", app.page.get_by_role("dialog"))
        app.press("Keep as evidence", app.page.get_by_role("dialog"))
        app.press("Ask for it to be taken down", app.page.get_by_role("dialog"))
        expect(app.page.get_by_label("The letter", exact=True)).to_be_visible()
        drawer = app.page.locator(".drawerbody")
        assert drawer.evaluate("d => d.scrollWidth <= d.clientWidth")
    finally:
        app.close()
