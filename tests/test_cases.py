"""The desk: who may search, how matches are graded, what is kept and what is forgotten. No network, no models."""

from __future__ import annotations

import gzip
import io
import json
import threading
import time
import zipfile

import cv2
import numpy as np
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
pytest.importorskip("opentimestamps")

from fastapi.testclient import TestClient  # noqa: E402

from src.cases import CaseError, CaseService  # noqa: E402
from src.cases import service as service_module  # noqa: E402
from src.cases.capture import copy_page  # noqa: E402
from src.cases.famous import Famous, FamousPerson, LookupFailed, NotFamous  # noqa: E402
from src.cases.faceprint import faceprint  # noqa: E402
from src.cases.presence import Progress  # noqa: E402
from src.config import Settings  # noqa: E402
from src.library import LibraryService  # noqa: E402
from src.library.report import finding_sheet, takedown_letter  # noqa: E402
from src.search import Candidate, ReverseSearchProvider, SearchError, SearchResult  # noqa: E402
from src.vision.face_detector import Face, cosine_similarity  # noqa: E402
from src.vision.preprocess import DownloadError, decode_image_safely  # noqa: E402
from src.web.app import create_app  # noqa: E402

from test_library import FakeBitcoin  # noqa: E402

DIM = 512


def picture(*faces: int, seed: int = 0) -> bytes:
    """A picture whose faces are written into its first pixels: each number is a similarity to me, in percent."""
    image = np.random.default_rng(seed).integers(40, 200, (240, 320, 3)).astype(np.uint8)
    image[0, :8] = 0
    for i, score in enumerate(faces):
        image[0, i] = (1, score, seed % 250)
    return cv2.imencode(".png", image)[1].tobytes()


class PixelEngine:
    """Reads those pixels back. Behaves like the ArcFace engine everywhere else, calibration included."""

    name = "onnx-arcface-r50"
    default_threshold = 0.25
    commercial_use = False
    model_license = "test"

    def model_versions(self):
        return {"detector": "pixels", "recognizer": "pixels"}

    def analyze(self, image):
        if image.shape != (240, 320, 3):  # one of the example's real photographs: call every one of them me
            return self.analyze(decode_image_safely(ME))
        out = []
        for i, (there, score, seed) in enumerate(image[0, :8].tolist()):
            if there != 1:
                break
            other = np.random.default_rng(seed + 7 * i + 1).normal(size=DIM)
            other[0] = 0
            other /= np.linalg.norm(other)
            s = score / 100
            vector = np.sqrt(max(0.0, 1 - s * s)) * other
            vector[0] = s
            x = 30 + 34 * i
            points = [(x + 5, 60), (x + 25, 60), (x + 15, 72), (x + 7, 84), (x + 23, 84)]
            out.append(Face((x, 40, 30, 60), 0.9, points, embedding=vector.astype(np.float32)))
        return out


ME = picture(100)
PAGES = {
    "https://photos.example.org/me": picture(86, seed=1),
    "https://club.example.org/group": picture(3, 61, 12, seed=2),
    "https://shop.example.net/stranger": picture(9, seed=3),
    "https://food.example.net/coffee": picture(seed=4),
    "https://gone.example.net/404": None,
}


class Web(ReverseSearchProvider):
    name = "serpapi_google_lens"

    def __init__(self, pages=None, fail=""):
        self.pages, self.fail, self.asked, self.problems = PAGES if pages is None else pages, fail, [], []

    def questions(self, quest):
        return [{}] * (2 + 2 * bool(quest.name) + 8 * quest.platforms)

    def search(self, image_path, *, image_url="", max_results=25, quest=None):
        self.asked.append((image_path.read_bytes(), image_path.name, quest))
        if self.fail:
            raise SearchError(self.fail)
        found = [
            Candidate(page, page.replace("https://", "https://cdn.") + ".png", f"Page {i}", position=i)
            for i, page in enumerate(self.pages, start=1)
        ]
        return SearchResult(
            self.name,
            "https://serpapi.com/search",
            "2026-12-28T10:00:00Z",
            found,
            {"n": len(found)},
            problems=self.problems,
        )


class Agreeable:
    """A live check that passes on the second frame."""

    def __init__(self, on_file, *, threshold):
        self.frames = 0

    def see(self, _faces, _image):
        self.frames += 1
        return Progress("passed" if self.frames >= 2 else "centre")


class Page:
    status_code, reason = 200, "OK"
    headers = {"Content-Type": "text/html; charset=utf-8"}

    def __init__(self, body):
        self.body = body

    def iter_content(self, _size):
        yield self.body


def fetch(url, _deadline):
    yield url, Page(f"<title>A page</title><img src='{url.replace('https://', 'https://cdn.')}.png'>".encode())


@pytest.fixture
def bitcoin():
    return FakeBitcoin()


@pytest.fixture
def desk(tmp_path, bitcoin, monkeypatch):
    """The service with a web made of :data:`PAGES`. ``desk.web`` is the search engine."""
    settings = Settings(root=tmp_path, serpapi_key="k", ots_calendars="https://calendar.example")
    library = LibraryService(settings, calendar_factory=bitcoin.calendar, header_fetcher=bitcoin.header)
    web, archived = Web(), []

    def download(url):
        data = web.pages.get(url.replace("https://cdn.", "https://").removesuffix(".png"))
        if data is None:
            raise DownloadError("HTTP 404")
        return data, decode_image_safely(data)

    monkeypatch.setattr("src.verification.candidate_matcher.fetch_image", download)
    cases = CaseService(
        settings,
        library,
        engine_factory=PixelEngine,
        provider_factory=lambda _name: web,
        page_copier=lambda *a, **k: copy_page(*a, **{"fetch": fetch, **k}),
        archiver=lambda url: archived.append(url) or {"state": "saved", "url": "https://web.archive.org/web/1/x"},
        live_check=Agreeable,
        recogniser=recogniser,
    )
    cases.web, cases.archived = web, archived
    yield cases
    cases.shutdown()


HOPPER = FamousPerson(
    "Q11641", "Grace Hopper", "computer scientist", "https://en.wikipedia.org/wiki/Grace_Hopper", 75, ()
)


def recogniser(_engine, _embedding, name, *, possible, tried, count):
    """Knows one famous person, and compares one picture for every name."""
    if name == "offline":
        raise LookupFailed("Wikidata could not be reached (Timeout)")
    count()
    if name != "Grace Hopper":
        raise NotFamous(f"This does not look like {name}")
    return Famous(HOPPER, 0.71, tried + 1)


def pass_live(desk, case):
    desk.start_live(case)
    for _ in range(2):
        desk.see(case, ME)
    assert case.live_ok


def search(desk, case, aim="me", **options):
    desk.start_search(case, aim=aim, **{"may_search": True, **options})
    deadline = time.monotonic() + 20
    while case.search.running and time.monotonic() < deadline:
        time.sleep(0.01)
    return {e.hit.candidate.page_url: e for e in case.exhibits.values() if e.hit}


# -- who may search --------------------------------------------------------------------------------


class TestTheGate:
    """A photo alone finds its copies. A face is only looked for when it is yours, or famous."""

    def test_any_photo_can_be_looked_for_and_no_face_is_compared(self, desk):
        case = desk.open(ME)
        found = search(desk, case, aim="photo")
        assert desk.web.asked[0][2].copies_only and case.search.state == "done"
        outcomes = {url.split("/")[-1]: e.outcome for url, e in found.items()}
        assert outcomes == dict.fromkeys(["me", "group", "stranger", "coffee"], "other_photo") | {"404": "failed"}
        assert all(e.face is None and e.faces == 0 and e.score == 0 for e in found.values())
        assert desk.view(case)["lines"]["faces"] == 0

    def test_a_copy_is_found_without_looking_at_faces(self, desk):
        case = desk.open(ME)
        desk.web.pages = {"https://www.instagram.com/p/1": ME, "https://news.example.org/a": picture(100, seed=8)}
        found = search(desk, case, aim="photo")
        assert found["https://www.instagram.com/p/1"].outcome == "same_photo"
        assert found["https://news.example.org/a"].outcome == "other_photo"
        shown = {e["domain"]: e["platform"] for e in desk.view(case)["exhibits"]}
        assert shown == {"instagram.com": "Instagram", "news.example.org": "Other websites"}

    def test_a_photo_alone_never_starts_a_face_search(self, desk):
        case = desk.open(ME)
        for aim, why in (("me", "camera check"), ("famous", "which famous person"), ("everyone", "Say what to look")):
            with pytest.raises(CaseError, match=why) as refused:
                desk.start_search(case, aim=aim, may_search=True)
            assert refused.value.status in (403, 422) and not desk.web.asked

    def test_an_unfinished_check_is_not_a_check(self, desk):
        case = desk.open(ME)
        desk.start_live(case)
        desk.see(case, ME)
        with pytest.raises(CaseError, match="camera check"):
            search(desk, case)

    def test_starting_the_check_again_closes_the_gate(self, desk):
        case = desk.open(ME)
        pass_live(desk, case)
        desk.start_live(case)
        assert not case.live_ok

    def test_a_passed_check_expires(self, desk, monkeypatch):
        case = desk.open(ME)
        pass_live(desk, case)
        monkeypatch.setattr(service_module, "LIVE_SECONDS", 0)
        assert not case.live_ok

    def test_the_check_belongs_to_one_face(self, desk):
        mine, theirs = desk.open(ME), desk.open(picture(5, seed=9))
        pass_live(desk, mine)
        desk.name_famous(mine, "Grace Hopper")
        for aim in ("me", "famous"):
            with pytest.raises(CaseError):
                search(desk, theirs, aim=aim)

    @pytest.mark.parametrize("aim", ["photo", "me", "famous"])
    def test_consent_is_always_needed(self, desk, aim):
        case = desk.open(ME)
        pass_live(desk, case)
        desk.name_famous(case, "Grace Hopper")
        with pytest.raises(CaseError, match="Nothing was sent"):
            search(desk, case, aim=aim, may_search=False)
        assert not desk.web.asked

    def test_the_example_can_only_search_itself(self, desk):
        case = desk.open_example()
        found = search(desk, case)
        assert found and all(url.startswith("https://example.com/") for url in found)
        assert not desk.web.asked and desk.view(case)["person"]["name"] == "Grace Hopper"

    def test_what_is_sent_is_a_clean_copy(self, desk):
        case = desk.open(ME)
        search(desk, case, aim="photo")
        ((data, name, _quest),) = desk.web.asked
        assert data != ME and data[:2] == b"\xff\xd8" and name == "photo.jpg"


class TestFamousPeople:
    def test_the_name_that_is_asked_for_is_the_one_that_was_recognised(self, desk):
        case = desk.open(ME)
        desk.name_famous(case, "Grace Hopper")
        search(desk, case, aim="famous")
        quest = desk.web.asked[0][2]
        assert quest.name == "Grace Hopper" and quest.platforms and not quest.copies_only
        assert {e.outcome for e in case.shown()} == {"same_face", "different_face", "no_face", "failed"}
        assert desk.view(case)["person"] == {
            "name": "Grace Hopper",
            "description": "computer scientist",
            "article": "https://en.wikipedia.org/wiki/Grace_Hopper",
        }

    def test_a_wrong_name_closes_the_gate_again(self, desk):
        case = desk.open(ME)
        desk.name_famous(case, "Grace Hopper")
        with pytest.raises(CaseError, match="does not look like") as refused:
            desk.name_famous(case, "Somebody Else")
        assert refused.value.status == 422 and case.famous is None and case.pictures_tried == 2
        with pytest.raises(CaseError, match="which famous person"):
            search(desk, case, aim="famous")

    def test_a_lookup_that_failed_says_nothing_about_the_person(self, desk):
        with pytest.raises(CaseError, match="says nothing about the person") as failed:
            desk.name_famous(desk.open(ME), "offline")
        assert failed.value.status == 502

    def test_the_price_is_known_before_anything_is_sent(self, desk):
        case = desk.open(ME)
        assert [desk.cost(case, "serpapi_lens", "photo", True)[1], desk.cost(case, "serpapi_lens", "me", True)[1]] == [
            2,
            2,
        ]
        desk.name_famous(case, "Grace Hopper")
        items, wide, missing = desk.cost(case, "serpapi_lens", "famous", True)
        assert wide == 12 and desk.cost(case, "serpapi_lens", "famous", False)[1] == 4 and not missing
        assert "the name Grace Hopper" in items[0].what_is_sent and not desk.web.asked


# -- comparing and grading ----------------------------------------------------------------------------


class TestComparing:
    def test_every_face_in_a_photo_is_tried_and_counted(self, desk):
        case = desk.open(ME)
        assert desk.add_photo(case, picture(4, 70, seed=5), "group.png").outcome == "same_face"
        assert desk.add_photo(case, picture(7, seed=6), "x.png").outcome == "different_face"
        assert desk.add_photo(case, picture(seed=7), "sky.png").outcome == "no_face"
        assert desk.view(case)["lines"]["faces"] == 3

    def test_a_middling_match_is_demoted_as_the_case_grows(self, desk):
        """0.27 is enough among a few faces. Among hundreds, some stranger will reach it."""
        case = desk.open(ME)
        shot = desk.add_photo(case, picture(27, seed=1), "maybe.png")
        standing = lambda: next(e for e in desk.view(case)["exhibits"] if e["key"] == shot.key)["standing"]  # noqa: E731
        assert standing() == "strong"
        for i in range(40):
            desk.add_photo(case, picture(1, 2, 3, 4, 5, 6, 7, 8, seed=100 + i), f"{i}.png")
        assert desk.view(case)["lines"]["faces"] == 321 and standing() == "possible"

    def test_a_desk_is_not_endless(self, desk, monkeypatch):
        monkeypatch.setattr(service_module, "MAX_EXHIBITS", 1)
        case = desk.open(ME)
        desk.add_photo(case, ME, "1")
        with pytest.raises(CaseError, match="holds 1 of your own photos"):
            desk.add_photo(case, ME, "2")

    def test_pages_from_the_web_take_no_room_from_your_own_photos(self, desk, monkeypatch):
        monkeypatch.setattr(service_module, "MAX_EXHIBITS", 1)
        case = desk.open(ME)
        search(desk, case, aim="photo")
        assert len(case.exhibits) == 5
        desk.add_photo(case, ME, "1")

    def test_no_face_no_case(self, desk):
        with pytest.raises(CaseError, match="No face was found"):
            desk.open(picture())

    def test_faceprints_are_as_alike_as_the_vectors(self):
        rng = np.random.default_rng(0)
        for size in (128, 512):
            a, b = rng.normal(size=size), rng.normal(size=size)
            b = a * 0.6 + b * 0.8
            drawn = cosine_similarity(np.array(faceprint(a)).ravel(), np.array(faceprint(b)).ravel())
            assert drawn == pytest.approx(cosine_similarity(a, b), abs=1e-3)
            assert np.array(faceprint(a)).shape == (32, 16)


class TestSearching:
    def test_results_are_checked_here_not_believed(self, desk):
        case = desk.open(ME)
        pass_live(desk, case)
        outcomes = {url.split("/")[-1]: e.outcome for url, e in search(desk, case).items()}
        assert outcomes == {
            "me": "same_face",
            "group": "same_face",
            "stranger": "different_face",
            "coffee": "no_face",
            "404": "failed",
        }
        assert case.search.state == "done" and case.search.checked == 5

    def test_a_failed_search_is_not_an_empty_one(self, desk):
        case = desk.open(ME)
        pass_live(desk, case)
        desk.web.fail = "SerpApi quota exhausted (HTTP 429)"
        search(desk, case)
        assert case.search.state == "failed" and "did not finish" in case.search.message

    def test_pages_that_cannot_be_opened_are_not_a_no(self, desk):
        case = desk.open(ME)
        pass_live(desk, case)
        desk.web.pages = {"https://gone.example.net/404": None}
        search(desk, case)
        assert case.search.state == "failed" and "none of their pictures" in case.search.message

    def test_a_search_that_partly_failed_says_so(self, desk):
        case = desk.open(ME)
        desk.web.problems = ["SerpApi quota exhausted (HTTP 429)"]
        search(desk, case, aim="photo")
        assert case.search.state == "done" and "pages can be missing" in case.search.message

    def test_the_list_of_links_leaves_out_what_was_turned_down(self, desk):
        case = desk.open(ME)
        pass_live(desk, case)
        found = search(desk, case)
        desk.answer(case, found["https://photos.example.org/me"].key, "not_me")
        rows = desk.links(case).splitlines()
        assert len(rows) == 2 and "https://club.example.org/group" in rows[1] and ",same face," in rows[1]

    def test_searching_again_replaces_what_was_not_kept(self, desk):
        case = desk.open(ME)
        desk.add_photo(case, ME, "mine.png")
        pass_live(desk, case)
        search(desk, case)
        search(desk, case)
        assert sum(e.origin == "web" for e in case.exhibits.values()) == 5
        assert sum(e.origin == "yours" for e in case.exhibits.values()) == 1

    def test_the_same_picture_is_recognised_on_other_pages(self, desk):
        """A famous photograph is everywhere. The desk pins up different ones first, so it has to tell."""
        case = desk.open(ME)
        pass_live(desk, case)
        desk.web.pages = {
            "https://a.example.org/1": picture(80, seed=5),
            "https://b.example.org/2": picture(75, seed=5),  # the same face, measured a little differently
            "https://c.example.org/3": picture(62, seed=3),  # the same person, and clearly another picture
            "https://d.example.org/4": picture(9, seed=4),
        }
        search(desk, case)
        assert [(e["outcome"], e["picture"]) for e in desk.view(case)["exhibits"]] == [
            ("same_face", 1),
            ("same_face", 1),
            ("same_face", 2),
            ("different_face", 0),
        ]

    def test_enough_keeps_what_is_there(self, desk, monkeypatch):
        """Stopping is not failing: the pages opened so far count, and can be kept."""
        case = desk.open(ME)
        pass_live(desk, case)
        desk.web.pages = {f"https://site{i}.example.org/p": picture(80, seed=i) for i in range(30)}
        desk.settings.max_candidates = 30
        lay = desk._lay

        def stop_after_three(*args):
            lay(*args)
            if len(case.exhibits) == 3:
                desk.stop_search(case)

        monkeypatch.setattr(desk, "_lay", stop_after_three)
        found = search(desk, case)
        assert len(found) == 3 and case.search.state == "done" and not case.search.message
        assert (case.search.checked, case.search.total) == (3, 30)
        first = next(iter(found.values()))
        desk.answer(case, first.key, "me")
        assert desk.keep(case, first.key)[0].record_id

    def test_closing_the_case_stops_the_search(self, desk):
        case = desk.open(ME)
        pass_live(desk, case)
        desk.close(case.id)
        search(desk, case)
        assert not case.exhibits and not case.search.running and not desk.web.asked
        with pytest.raises(CaseError, match="closed"):
            desk.get(case.id)

    def test_the_page_can_be_read_while_results_arrive(self, desk):
        case = desk.open(ME)
        pass_live(desk, case)
        desk.web.pages = {f"https://site{i}.example.org/p": picture(i, seed=i) for i in range(40)}
        desk.settings.max_candidates = 40
        desk.start_search(case, aim="me", may_search=True)
        seen = set()
        while case.search.running:
            seen.add(len(desk.view(case)["exhibits"]))
            time.sleep(0.001)
        assert len(desk.view(case)["exhibits"]) == 40 and max(seen) <= 40

    def test_forgotten_after_a_while_and_when_there_are_too_many(self, desk, monkeypatch):
        first = desk.open(ME)
        monkeypatch.setattr(service_module, "MAX_CASES", 2)
        desk.open(ME)
        last = desk.open(ME)
        with pytest.raises(CaseError):
            desk.get(first.id)
        monkeypatch.setattr(service_module, "IDLE_SECONDS", -1)
        with pytest.raises(CaseError):
            desk.get(last.id)


# -- keeping evidence ------------------------------------------------------------------------------------


@pytest.fixture
def searched(desk):
    case = desk.open(ME)
    pass_live(desk, case)
    found = search(desk, case)
    return desk, case, {url.split("/")[-1]: e for url, e in found.items()}


class TestKeeping:
    def test_only_after_the_person_said_it_is_them(self, searched):
        desk, case, found = searched
        with pytest.raises(CaseError, match="say whether they match"):
            desk.keep(case, found["me"].key)
        desk.answer(case, found["me"].key, "not_me")
        with pytest.raises(CaseError, match="say whether they match"):
            desk.keep(case, found["me"].key)

    @pytest.mark.parametrize("which", ["stranger", "coffee", "404"])
    def test_a_page_that_did_not_match_cannot_become_evidence(self, searched, which):
        desk, case, found = searched
        desk.answer(case, found[which].key, "me")
        with pytest.raises(CaseError, match="that matched"):
            desk.keep(case, found[which].key)

    def test_the_page_the_picture_and_the_decision_are_sealed(self, searched, bitcoin):
        desk, case, found = searched
        desk.answer(case, found["group"].key, "me")
        kept, problem = desk.keep(case, found["group"].key, timestamp=True, archive=True)
        assert not problem and desk.archived == ["https://club.example.org/group"]
        library, row = desk.library, desk.library.require(kept.record_id)
        payload = library.record_of(row)["payload"]
        assert payload["match"]["matched_url"] == "https://club.example.org/group"
        assert payload["match"]["decision"]["faces_compared"] == 5
        assert payload["subject"]["live_check"] == "passed" and "test_mode" not in payload
        page = payload["page_copy"]
        assert page["state"] == "saved" and page["page_names_the_image"] and page["title"] == "A page"
        assert page["independent_copy"]["state"] == "saved"
        assert PAGES["https://club.example.org/group"] in gzip.decompress(library.evidence(row["id"], "page.warc.gz"))

        assert library.verify_stored(row["id"])["verdict"] == "not_anchored"  # submitted, not in a block yet
        bitcoin.mined = True
        library.refresh(row["id"])
        report = library.verify_stored(row["id"])
        assert report["verdict"] == "verified" and report["checks"]["page_copy"]["status"] == "pass"

    def test_a_changed_page_copy_is_noticed(self, searched):
        desk, case, found = searched
        desk.answer(case, found["me"].key, "me")
        kept, _ = desk.keep(case, found["me"].key)
        path = desk.library.store.evidence_path(kept.record_id, "page.warc.gz")
        path.write_bytes(path.read_bytes() + b"!")
        report = desk.library.verify_stored(kept.record_id)
        assert report["verdict"] == "local_hash_mismatch" and report["checks"]["page_copy"]["status"] == "fail"

    def test_kept_once_and_then_fixed(self, searched):
        desk, case, found = searched
        key = found["me"].key
        desk.answer(case, key, "me")
        desk.keep(case, key)
        with pytest.raises(CaseError, match="already"):
            desk.keep(case, key)
        with pytest.raises(CaseError, match="already"):
            desk.answer(case, key, "not_me")

    def test_a_double_click_keeps_one(self, searched):
        desk, case, found = searched
        key = found["me"].key
        desk.answer(case, key, "me")
        copy = desk._copy_page
        desk._copy_page = lambda *a, **k: time.sleep(0.1) or copy(*a, **k)
        results = []

        def click():
            try:
                results.append(desk.keep(case, key)[0].record_id)
            except CaseError as exc:
                results.append(exc.status)

        clicks = [threading.Thread(target=click) for _ in range(3)]
        for t in clicks:
            t.start()
        for t in clicks:
            t.join()
        assert len(results) == 3 and results.count(409) == 2 and desk.library.store.counts()["finding"] == 1

    def test_an_unreachable_calendar_does_not_lose_the_evidence(self, searched, bitcoin):
        desk, case, found = searched
        bitcoin.online = False
        desk.answer(case, found["me"].key, "me")
        kept, problem = desk.keep(case, found["me"].key, timestamp=True)
        assert "saved without one" in problem and desk.library.require(kept.record_id)["anchor_state"] == "none"

    def test_a_page_that_is_gone_still_leaves_the_picture(self, searched):
        desk, case, found = searched

        def gone(url, _deadline):
            raise DownloadError("request to photos.example.org failed (ConnectTimeout)")
            yield

        desk._copy_page = lambda *a, **k: copy_page(*a, fetch=gone)
        desk.answer(case, found["me"].key, "me")
        kept, _ = desk.keep(case, found["me"].key)
        page = desk.library.record_of(desk.library.require(kept.record_id))["payload"]["page_copy"]
        assert page["state"] == "failed" and "ConnectTimeout" in page["problem"]
        stored = gzip.decompress(desk.library.evidence(kept.record_id, "page.warc.gz"))
        assert PAGES["https://photos.example.org/me"] in stored

    def test_a_picture_let_go_to_save_memory_is_fetched_again_and_has_to_be_the_same(self, desk, monkeypatch):
        monkeypatch.setattr(service_module, "MAX_HELD", 0)
        case = desk.open(ME)
        pass_live(desk, case)
        found = search(desk, case)["https://photos.example.org/me"]
        assert found.hit.candidate_image_bytes is None and case.held == 0
        desk.answer(case, found.key, "me")
        monkeypatch.setattr(service_module, "fetch_image", lambda _url: (picture(86, seed=99), None))
        with pytest.raises(CaseError, match="has changed since"):
            desk.keep(case, found.key)
        asked = []
        page = PAGES["https://photos.example.org/me"]
        monkeypatch.setattr(service_module, "fetch_image", lambda url: (asked.append(url) or page, None))
        kept, problem = desk.keep(case, found.key)
        assert kept.record_id and not problem and asked == ["https://cdn.photos.example.org/me.png"]

    def test_not_while_the_search_is_running(self, searched):
        desk, case, found = searched
        desk.answer(case, found["me"].key, "me")
        case.search.state = "checking"
        with pytest.raises(CaseError, match="still running"):
            desk.keep(case, found["me"].key)
        case.search.state = "done"

    def test_nothing_else_reaches_the_disk(self, searched, tmp_path):
        """Not the photo on file, not a face vector, not the pages that were not claimed."""
        desk, case, found = searched
        desk.answer(case, found["me"].key, "me")
        desk.keep(case, found["me"].key)
        kept = b"".join(p.read_bytes() for p in tmp_path.rglob("*") if p.is_file() and p.suffix != ".gz")
        assert ME not in kept and PAGES["https://shop.example.net/stranger"] not in kept
        vector = desk.engine.analyze(decode_image_safely(ME))[0].embedding
        assert vector.tobytes() not in kept and b"faceprint" not in kept

    def test_deleting_a_finding_deletes_its_files(self, searched):
        desk, case, found = searched
        desk.answer(case, found["me"].key, "me")
        kept, _ = desk.keep(case, found["me"].key)
        folder = desk.library.store.evidence / kept.record_id
        assert len(list(folder.iterdir())) == 3
        assert desk.library.store.delete_record(kept.record_id) and not folder.exists()


class TestWhoseEvidence:
    """What was compared decides what the record says, and who may complain with it."""

    def keep(self, desk, aim):
        case = desk.open(ME)
        desk.name_famous(case, "Grace Hopper")
        desk.web.pages = {"https://www.instagram.com/p/1": ME}
        (exhibit,) = search(desk, case, aim=aim).values()
        desk.answer(case, exhibit.key, "me")
        kept, _ = desk.keep(case, exhibit.key)
        row = desk.library.require(kept.record_id)
        return row, desk.library.record_of(row)

    def test_a_copy_says_nothing_about_faces(self, desk):
        row, record = self.keep(desk, "photo")
        payload = record["payload"]
        assert payload["subject"]["relation"] == "photo" and payload["match"]["evidence_type"] == "image_derivative"
        assert payload["match"]["decision"]["faces_compared"] == 0 and payload["search"]["faces_compared"] is False
        assert any("no face was compared" in x for x in payload["match"]["limitations"])
        letter = takedown_letter(row, record, kind="photo")
        assert "with my photograph" in letter["body"] and "it is me" not in letter["body"]
        with pytest.raises(ValueError):
            takedown_letter(row, record, kind="impersonation")
        sheet = finding_sheet(row, record, {}, desk.library.evidence(row["id"], "comparison.jpg"))
        assert "same photograph" in sheet and "said it is them" not in sheet
        pair = decode_image_safely(desk.library.evidence(row["id"], "comparison.jpg"))
        assert pair.shape[1] > 2 * 224  # two whole photographs, not one face

    def test_nobody_complains_in_the_name_of_somebody_famous(self, desk, client):
        row, record = self.keep(desk, "famous")
        said = record["payload"]["subject"]
        assert said["relation"] == "famous" and said["wikidata"] == "Q11641" and said["says"] == "this is Grace Hopper"
        for kind in ("impersonation", "photo", "face"):
            assert post(client, f"/api/library/{row['id']}/letter", kind=kind).status_code == 422
        assert "Q11641" in finding_sheet(row, record, {}, None)
        assert client.get(f"/api/library/{row['id']}").json()["finding"]["about"] == "famous"
        assert desk.library.verify_stored(row["id"])["checks"]["local_integrity"]["status"] == "pass"


# -- over HTTP ----------------------------------------------------------------------------------------------


@pytest.fixture
def client(desk):
    with TestClient(create_app(desk.settings, library=desk.library, cases=desk)) as c:
        yield c


def post(client, path, *, photo=None, field="photo", **fields):
    files = {field: ("p.png", io.BytesIO(photo), "image/png")} if photo is not None else None
    return client.post(path, files=files, data=fields)


class TestOverHttp:
    def test_the_whole_way(self, client, desk):
        case = post(client, "/api/cases", photo=ME, name="Asha").json()
        base = f"/api/cases/{case['id']}"
        assert case["name"] == "Asha" and len(case["face"]["points"]) == 5 and case["engine"]["commercial_use"] is False
        assert client.get(f"{base}/photo").headers["content-type"] == "image/jpeg"

        said = client.get(f"{base}/search/disclosure", params={"aim": "me"}).json()
        assert said["ready"] and said["searches"] == 2 and len(said["items"]) == 1
        assert "expires after 10 minutes" in said["items"][0]["what_is_sent"]
        assert post(client, f"{base}/search", aim="me", may_search=True).status_code == 403

        assert client.post(f"{base}/live").json()["state"] == "centre"
        for expected in ("centre", "passed"):
            seen = post(client, f"{base}/live/frame", photo=ME, field="frame").json()
            assert seen["state"] == expected and len(seen["face"]["points"]) == 5
        assert post(client, f"{base}/search", aim="me", may_search=True).status_code == 202
        deadline = time.monotonic() + 20
        while (state := client.get(base).json())["search"]["state"] != "done" and time.monotonic() < deadline:
            time.sleep(0.02)
        hit = next(e for e in state["exhibits"] if e["domain"] == "photos.example.org")
        assert hit["outcome"] == "same_face" and hit["standing"] == "strong"
        links = client.get(f"{base}/links.csv")
        assert "attachment" in links.headers["content-disposition"]
        assert (
            links.content.decode("utf-8-sig").splitlines()[1].startswith("Other websites,https://photos.example.org/me")
        )
        photo = f"{base}/photos/{hit['key']}"
        assert client.get(f"{photo}/preview.jpg").content[:2] == b"\xff\xd8"
        assert len(client.get(f"{photo}/comparison").json()["print"]) == 32
        assert post(client, f"{photo}/keep").status_code == 409
        assert post(client, f"{photo}/answer", answer="me").status_code == 200
        kept = post(client, f"{photo}/keep", timestamp=True).json()
        assert kept["record_id"] and not kept["problem"]

        (row,) = client.get("/api/library", params={"kind": "finding"}).json()["items"]
        assert row["finding"]["domain"] == "photos.example.org" and row["anchor_state"] == "pending"
        record = f"/api/library/{kept['record_id']}"
        letter = post(client, f"{record}/letter", kind="impersonation", name="Asha R").json()
        assert "https://photos.example.org/me" in letter["body"] and "Asha R" in letter["body"]
        assert letter["send_to"]["email"] == "abuse@photos.example.org" and letter["test_only"] is False
        assert "Asha R" not in json.dumps(client.get(record).json())
        with zipfile.ZipFile(io.BytesIO(client.get(f"{record}/proof.zip").content)) as z:
            names = set(z.namelist())
            assert {"record.json", "finding.html", "page.warc.gz", "README.txt"} <= names
            assert "search-results.json" not in names
            assert b"shop.example.net" not in b"".join(z.read(n) for n in names)
        assert client.delete(base).json() == {"closed": True} and client.get(base).status_code == 404

    @pytest.mark.parametrize("path", ["", "/photo", "/photos/x/preview.jpg", "/search/disclosure"])
    @pytest.mark.parametrize("case_id", ["0" * 32, "nothex", "..%2f..%2fetc"])
    def test_unknown_cases_are_404(self, client, path, case_id):
        assert client.get(f"/api/cases/{case_id}{path}").status_code == 404

    def test_bad_uploads_get_a_sentence(self, client):
        assert post(client, "/api/cases", photo=b"not a photo").status_code == 422
        assert "No face" in post(client, "/api/cases", photo=picture()).json()["detail"]

    def test_the_example_needs_nothing_and_says_what_it_is(self, client, desk):
        case = client.post("/api/cases/example").json()
        assert case["example"] is True and case["name"] == "Grace Hopper"
        assert client.post(f"/api/cases/{case['id']}/search").status_code == 202
        assert not desk.web.asked

    def test_other_sites_cannot_use_the_desk(self, client):
        evil = {"Origin": "https://evil.example"}
        r = client.post("/api/cases", files={"photo": ("p.png", io.BytesIO(ME), "image/png")}, headers=evil)
        assert r.status_code == 403
