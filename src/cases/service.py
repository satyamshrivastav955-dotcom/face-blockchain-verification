"""
A case, from the first photograph to the sealed evidence.

One photograph is put on file. Others are compared with it: ones the person lays down themselves, or ones a web
search returned. What a search looks for depends on whose photograph it is:

``photo``
    Copies of this photograph. Open to any photo, and no face on the web is looked at.
``famous``
    Every photo of this face, after :mod:`.famous` found it to be the face of the famous person who was named.
``me``
    Every photo of this face, after the live check of :mod:`.presence` saw it at the camera.

A match becomes evidence only after somebody has looked at the two pictures and said yes. What is then kept is the
page, the picture, the measurement and the decision rule, sealed by hash and, if they want, locked to a Bitcoin
block.

What stays in memory and dies with the case: photographs, faces, face vectors and every result that was not
kept. What reaches the disk: only the evidence for pages somebody said yes to (:class:`..library.LibraryService`).
"""

from __future__ import annotations

import base64
import json
import secrets
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

from ..config import ConfigError, Settings
from ..evidence.hashing import canonicalize, fmt_score, sha256_bytes
from ..evidence.record import seal, utc_now
from ..library import LibraryError, LibraryService
from ..library.service import make_preview
from ..pipeline import build_engine, resolve_cosine_threshold, search_with
from ..platforms import SOCIAL_DOMAINS, platform_name
from ..privacy import ConsentError, DataDisclosure, disclosure_for, require_consent
from ..search import ANYTHING, Quest, SearchError, build_provider
from ..verification.candidate_matcher import Confirmation, ConfirmationStatus, confirm_candidates
from ..verification.finding import SearchFacts, SourcePhoto, finding_payload
from ..verification.links import links_csv
from ..verification.odds import Lines, lines_for
from ..vision.face_detector import Face, ModelMissingError, best_similarity, select_primary
from ..vision.onnx_engine import align_face
from ..vision.preprocess import DownloadError, decode_image_safely, fetch_image
from .capture import ask_internet_archive, copy_page
from .example import SUBJECT, ExampleProvider, example_page, subject_photo
from .faceprint import faceprint
from .famous import Famous, LookupFailed, NotFamous, recognise
from .presence import LiveCheck, Progress

__all__ = ["Case", "CaseError", "CaseService", "Exhibit"]

MAX_CASES = 12
MAX_EXHIBITS = 60  # of the user's own photos
MAX_HELD = 400 * 1024 * 1024  # bytes of pictures from the web in one case; the rest is fetched again when needed
SAME_PICTURE = 0.8  # two matches this alike show the same picture (docs/DECISIONS.md D23); only for the layout
IDLE_SECONDS = 2 * 3600
LIVE_SECONDS = 15 * 60  # how long a passed live check opens the web search
AIMS = ("photo", "famous", "me")

_OUTCOMES = {
    ConfirmationStatus.FACE_MATCH: "same_face",
    ConfirmationStatus.IMAGE_DERIVATIVE: "same_photo",
    ConfirmationStatus.LOW_SIMILARITY: "different_face",
    ConfirmationStatus.NO_FACE: "no_face",
    ConfirmationStatus.OTHER_IMAGE: "other_photo",
}


class CaseError(ValueError):
    """The request cannot be carried out; the message is meant for the person at the desk."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class Exhibit:
    """One photograph that was compared with the face on file."""

    key: str
    name: str
    origin: str  # "yours" or "web"
    outcome: str  # same_face, same_photo, different_face, other_photo, no_face or failed
    score: float = 0.0
    faces: int = 0
    face: Face | None = field(default=None, repr=False)
    size: tuple[int, int] = (1, 1)
    preview: bytes = field(default=b"", repr=False)
    crop: str = field(default="", repr=False)
    problem: str = ""
    picture: int = 0  # matches with the same number show the same picture, as far as the face tells; 0: not a match
    hit: Confirmation | None = field(default=None, repr=False)
    answer: str = ""  # what the person said: "me", "not_me" or nothing yet
    record_id: str = ""

    @property
    def matched(self) -> bool:
        return self.outcome in ("same_face", "same_photo")


@dataclass
class SearchRun:
    provider: str
    aim: str = "me"
    state: str = "waiting"  # waiting, sending, checking, done or failed
    message: str = ""
    total: int = 0
    checked: int = 0
    enough: bool = False  # the person has seen enough; what is there so far counts
    facts: SearchFacts | None = field(default=None, repr=False)
    candidates_json: bytes = field(default=b"", repr=False)

    @property
    def running(self) -> bool:
        return self.state in ("waiting", "sending", "checking")


@dataclass
class Case:
    id: str
    name: str
    source: SourcePhoto
    others: int
    ambiguous: bool
    example: bool = False
    live: LiveCheck | None = None
    live_at: float = 0.0
    live_utc: str = ""
    famous: Famous | None = None
    pictures_tried: int = 0  # of famous people, for this photograph
    exhibits: dict[str, Exhibit] = field(default_factory=dict)
    search: SearchRun | None = None
    held: int = 0  # bytes of pictures from the web
    pictures: list[np.ndarray] = field(default_factory=list, repr=False)  # one face of each different picture
    touched: float = field(default_factory=time.monotonic)
    closed: bool = False
    keeping: Any = field(default_factory=threading.Lock, repr=False)

    def shown(self) -> list[Exhibit]:
        """The photographs as they are now. A search adds to them from its own thread, so never iterate them live."""
        return list(self.exhibits.values())

    def picture_of(self, embedding: np.ndarray) -> int:
        """The number of the picture this face was seen in before, or a new one.

        A famous photograph is on hundreds of pages, cropped, captioned and recoloured. Its face stays the same
        to the model, while two photographs of one person are clearly further apart.
        """
        here = np.ravel(embedding).astype(np.float32)
        here /= float(np.linalg.norm(here)) or 1.0
        if self.pictures:
            alike = np.stack(self.pictures) @ here
            if alike.max() >= SAME_PICTURE:
                return int(alike.argmax()) + 1
        self.pictures.append(here)
        return len(self.pictures)

    @property
    def live_ok(self) -> bool:
        return bool(self.live_at) and time.monotonic() - self.live_at < LIVE_SECONDS


class _Closed(Exception):
    """The case was closed while its search was running."""


class _OneAtATime:
    """The engine, used by one thread at a time. Everything else about it is passed through."""

    def __init__(self, engine: Any) -> None:
        self._engine, self._lock = engine, threading.Lock()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._engine, name)

    def analyze(self, image: np.ndarray) -> list[Face]:
        with self._lock:
            return self._engine.analyze(image)


class CaseService:
    def __init__(
        self,
        settings: Settings,
        library: LibraryService,
        *,
        engine_factory: Callable[[], Any] | None = None,
        provider_factory: Callable[[str], Any] | None = None,
        page_copier: Callable[..., Any] = copy_page,
        archiver: Callable[[str], dict[str, str]] = ask_internet_archive,
        live_check: Callable[..., LiveCheck] = LiveCheck,
        recogniser: Callable[..., Famous] = recognise,
    ) -> None:
        self.settings = settings
        self.library = library
        self._make_engine = engine_factory or (lambda: build_engine(settings.face_engine, settings))
        self._make_provider = provider_factory or (lambda name: build_provider(name, settings))
        self._copy_page = page_copier
        self._ask_archive = archiver
        self._live_check = live_check
        self._recognise = recogniser
        self._engine: _OneAtATime | None = None
        self._cases: OrderedDict[str, Case] = OrderedDict()
        self._lock = threading.RLock()
        self._searches = ThreadPoolExecutor(max_workers=1, thread_name_prefix="faceproof-search")

    # -- the engine ------------------------------------------------------------

    @property
    def engine(self) -> _OneAtATime:
        with self._lock:
            if self._engine is None:
                try:
                    self._engine = _OneAtATime(self._make_engine())
                except (ModelMissingError, ConfigError) as exc:
                    raise CaseError(f"The face models are not installed yet. {exc}", 503) from exc
            return self._engine

    @property
    def threshold(self) -> float:
        return resolve_cosine_threshold(self.settings, self.engine)[0]

    def about_engine(self) -> dict[str, Any]:
        engine, provider = self.engine, str(getattr(self.engine, "active_provider", ""))
        return {
            "name": engine.name,
            "commercial_use": bool(getattr(engine, "commercial_use", True)),
            "device": "graphics card" if provider.startswith("CUDA") else "processor",
        }

    # -- opening and closing ------------------------------------------------------

    def open(self, data: bytes, name: str = "You", *, example: bool = False) -> Case:
        image = decode_image_safely(data, label="that file")
        try:
            faces = self.engine.analyze(image)
        except ModelMissingError as exc:
            raise CaseError(f"The face models are not installed yet. {exc}", 503) from exc
        face, ambiguous = select_primary(faces, image.shape)
        if face is None:
            raise CaseError("No face was found in that photo. Try one where the face is larger and evenly lit.", 422)
        case = Case(
            id=secrets.token_hex(16),
            name=name.strip()[:80] or "You",
            source=SourcePhoto("photo", data, image, faces, face),
            others=len(faces) - 1,
            ambiguous=ambiguous,
            example=example,
        )
        with self._lock:
            self._drop_idle()
            self._cases[case.id] = case
            while len(self._cases) > MAX_CASES:
                self._forget(next(iter(self._cases)))
        return case

    def open_example(self) -> Case:
        return self.open(subject_photo(), SUBJECT, example=True)

    def get(self, case_id: str) -> Case:
        with self._lock:
            self._drop_idle()
            case = self._cases.get(case_id)
            if case is None:
                raise CaseError("This case is closed. Put the face on file again.", 404)
            case.touched = time.monotonic()
            self._cases.move_to_end(case_id)
            return case

    def close(self, case_id: str) -> None:
        with self._lock:
            self._forget(case_id)

    def shutdown(self) -> None:
        with self._lock:
            for case_id in list(self._cases):
                self._forget(case_id)
        self._searches.shutdown(wait=False, cancel_futures=True)

    def _forget(self, case_id: str) -> None:
        case = self._cases.pop(case_id, None)
        if case is not None:
            case.closed = True  # a running search notices and stops

    def _drop_idle(self) -> None:
        old = time.monotonic() - IDLE_SECONDS
        for case_id in [c.id for c in self._cases.values() if c.touched < old]:
            self._forget(case_id)

    # -- comparing ------------------------------------------------------------------

    def lines(self, case: Case) -> Lines:
        """The two lines, given every face compared in this case so far."""
        faces = sum(e.faces for e in case.shown())
        return lines_for(self.engine, faces, possible=self.threshold)

    def add_photo(self, case: Case, data: bytes, name: str) -> Exhibit:
        """Compare a photograph the person already has. Nothing is sent anywhere and no live check is needed."""
        if sum(e.origin == "yours" for e in case.shown()) >= MAX_EXHIBITS:
            raise CaseError(f"A desk holds {MAX_EXHIBITS} of your own photos. Start a new case for more.", 409)
        image = decode_image_safely(data, label="that file")
        faces = [f for f in self.engine.analyze(image) if f.embedding is not None]
        score, face = best_similarity(case.source.embedding, faces)
        outcome = "no_face" if face is None else "same_face" if score >= self.threshold else "different_face"
        exhibit = Exhibit(secrets.token_hex(8), name.strip()[:160] or "Photo", "yours", outcome, score, len(faces))
        self._picture(case, exhibit, image, face)
        case.exhibits[exhibit.key] = exhibit
        return exhibit

    @staticmethod
    def _picture(case: Case, exhibit: Exhibit, image: np.ndarray, face: Face | None) -> None:
        exhibit.size = (image.shape[1], image.shape[0])
        exhibit.preview = make_preview(image, side=720)
        exhibit.face = face
        if face is not None:
            exhibit.crop = upright(image, face)
            if exhibit.outcome == "same_face" and face.embedding is not None:
                exhibit.picture = case.picture_of(face.embedding)

    # -- the live check -----------------------------------------------------------------

    def start_live(self, case: Case) -> Progress:
        case.live, case.live_at = self._live_check(case.source.embedding, threshold=self.threshold), 0.0
        return Progress("centre")

    def see(self, case: Case, frame: bytes) -> tuple[Progress, Face | None, np.ndarray]:
        """One camera frame. The frame is measured and forgotten."""
        if case.live is None:
            raise CaseError("Start the camera check first.", 409)
        image = decode_image_safely(frame, label="that frame")
        faces = self.engine.analyze(image)
        progress = case.live.see(faces, image)
        if progress.state == "passed" and not case.live_at:
            case.live_at, case.live_utc = time.monotonic(), utc_now()
        return progress, max(faces, key=lambda f: f.area, default=None), image

    # -- a famous person ------------------------------------------------------------------

    def name_famous(self, case: Case, name: str) -> Famous:
        """Compare the face on file with Wikidata's pictures of *name*. Sends the name, never the photograph."""

        def count() -> None:
            case.pictures_tried += 1

        case.famous = None
        try:
            case.famous = self._recognise(
                self.engine,
                case.source.embedding,
                name,
                possible=self.threshold,
                tried=case.pictures_tried,
                count=count,
            )
        except NotFamous as exc:
            raise CaseError(str(exc), 422) from exc
        except LookupFailed as exc:
            raise CaseError(f"{exc}. That says nothing about the person. Try again in a moment.", 502) from exc
        return case.famous

    # -- the web search --------------------------------------------------------------------

    def quest(self, case: Case, aim: str, everywhere: bool) -> Quest:
        """What is asked for. A name only ever comes from :meth:`name_famous`, never from the request."""
        if aim == "photo":
            return Quest(copies_only=True)
        if aim == "famous" and case.famous is not None:
            return Quest(name=case.famous.person.name, platforms=everywhere)
        return ANYTHING

    def cost(self, case: Case, provider: str, aim: str, everywhere: bool) -> tuple[list[DataDisclosure], int, str]:
        """What a search would send, how many searches it uses, and what is missing before it can run."""
        quest = self.quest(case, aim, everywhere)
        try:
            built = self._make_provider(provider)
        except SearchError as exc:  # no key yet: still say what would be sent
            name = "serpapi_google_lens" if provider == "serpapi_lens" else provider
            return disclosure_for(name, name=quest.name), 0, str(exc)
        return disclosure_for(built.name, name=quest.name), len(built.questions(quest)), ""

    def start_search(
        self, case: Case, provider: str = "", *, aim: str = "photo", everywhere: bool = True, may_search: bool
    ) -> SearchRun:
        if aim not in AIMS:
            raise CaseError("Say what to look for: photo, famous or me.", 422)
        if case.search is not None and case.search.running:
            raise CaseError("This case is already being searched.", 409)
        if case.example:
            aim = "famous"  # it plays the search for Grace Hopper, whatever it is asked
        quest = self.quest(case, aim, everywhere)
        try:
            engine = (
                ExampleProvider() if case.example else self._make_provider(provider or self.settings.search_provider)
            )
            if not case.example:
                if engine.is_offline_stub:
                    raise CaseError("That search only works in tests.", 422)
                require_consent(
                    provider_name=engine.name,
                    is_offline_stub=False,
                    consent_external_search=may_search,
                    name=quest.name,
                )
        except ConsentError as exc:
            raise CaseError("Nothing was sent. Agree to what leaves this computer first.", 403) from exc
        except SearchError as exc:
            raise CaseError(str(exc), 409) from exc
        if not case.example:
            if aim == "me" and not case.live_ok:
                raise CaseError("To look for your own face, do the camera check first.", 403)
            if aim == "famous" and case.famous is None:
                raise CaseError("Say which famous person this is first.", 403)
        for old in case.shown():
            if old.origin == "web" and not old.record_id:
                case.exhibits.pop(old.key, None)
        case.held = sum(len(e.hit.candidate_image_bytes or b"") for e in case.shown() if e.hit is not None)
        case.search = SearchRun(engine.name, aim)
        self._searches.submit(self._search, case, engine, case.search, quest)
        return case.search

    def _search(self, case: Case, provider: Any, run: SearchRun, quest: Quest) -> None:
        try:
            if case.closed:
                raise _Closed
            run.state = "sending"
            faces = not quest.copies_only
            result = search_with(provider, case.source.image, limit=self.settings.max_candidates, quest=quest)
            raw = json.dumps(result.raw_response, indent=2, sort_keys=True, ensure_ascii=False, default=str).encode()
            candidates = result.candidates[: self.settings.max_candidates]
            run.total, run.state = len(candidates), "checking"

            def on_checked(hit: Confirmation, data: bytes, image: np.ndarray | None, face: Face | None) -> None:
                if case.closed:
                    raise _Closed
                self._lay(case, hit, data, image, face)
                run.checked += 1

            results = confirm_candidates(
                query_embedding=case.source.embedding,
                query_phash=case.source.phash,
                candidates=candidates,
                engine=self.engine,
                cosine_threshold=self.threshold,
                phash_max_distance=self.settings.phash_max_distance,
                social_domains=SOCIAL_DOMAINS,
                query_image=case.source.image,
                max_candidates=self.settings.max_candidates,
                allow_local_files=provider.is_offline_stub,
                compare_faces=faces,
                on_checked=on_checked,
                enough=lambda: run.enough,
            )
            table = [c.to_json() for c in results]
            unmeasured = sum(c.failed for c in results)
            run.candidates_json = json.dumps(table, indent=2, ensure_ascii=False).encode()
            run.facts = SearchFacts(
                result=result,
                raw_sha256=sha256_bytes(raw),
                candidates_sha256=sha256_bytes(canonicalize(table)),
                checked=len(results),
                unmeasured=unmeasured,
                offline=provider.is_offline_stub,
                compared_faces=faces,
            )
            if results and unmeasured == len(results):
                # Not a negative result, and never shown as one.
                run.state, run.message = "failed", "The search found pages, but none of their pictures could be opened."
            else:
                run.state = "done"
                if result.problems:
                    run.message = (
                        f"{len(result.problems)} of {result.searches} questions to the search engine failed, so pages "
                        f"can be missing: {result.problems[0]}"
                    )
        except _Closed:
            run.state = "failed"
        except SearchError as exc:
            run.state, run.message = "failed", f"The search did not finish: {exc}"
        except Exception as exc:  # noqa: BLE001 - a crash in the thread must still end the run
            run.state, run.message = "failed", f"The search stopped unexpectedly ({type(exc).__name__})."

    def _lay(self, case: Case, hit: Confirmation, data: bytes, image: np.ndarray | None, face: Face | None) -> None:
        exhibit = Exhibit(
            key=secrets.token_hex(8),
            name=hit.candidate.title[:160] or hit.candidate.domain or "A page",
            origin="web",
            outcome=_OUTCOMES.get(hit.status, "failed"),
            score=hit.face_similarity,
            faces=hit.embeddable_faces,
            problem=hit.error[:200],
            hit=hit,
        )
        if image is not None:
            self._picture(case, exhibit, image, face)
        if hit.candidate_image_bytes is not None:
            if case.held + len(data) > MAX_HELD:
                hit.candidate_image_bytes = None
            else:
                case.held += len(data)
        case.exhibits[exhibit.key] = exhibit

    def stop_search(self, case: Case) -> None:
        """Stop opening pages and go on with those that are there."""
        if case.search is not None and case.search.state == "checking":
            case.search.enough = True

    # -- keeping evidence --------------------------------------------------------------------

    def answer(self, case: Case, key: str, answer: str) -> Exhibit:
        exhibit = self._exhibit(case, key)
        if answer not in ("me", "not_me", ""):
            raise CaseError("Answer with me or not_me.", 422)
        if exhibit.record_id:
            raise CaseError("This page is already in your evidence locker.", 409)
        exhibit.answer = answer
        return exhibit

    def _exhibit(self, case: Case, key: str) -> Exhibit:
        exhibit = case.exhibits.get(key)
        if exhibit is None:
            raise CaseError("That photo is not on this desk any more.", 404)
        return exhibit

    def keep(self, case: Case, key: str, *, timestamp: bool = False, archive: bool = False) -> tuple[Exhibit, str]:
        """Copy the page, seal what was measured, store both, and lock the hash if asked. Returns any problem."""
        with case.keeping:  # a second click waits, then finds the page already kept
            return self._keep(case, key, timestamp=timestamp, archive=archive)

    def _keep(self, case: Case, key: str, *, timestamp: bool, archive: bool) -> tuple[Exhibit, str]:
        exhibit, run = self._exhibit(case, key), case.search
        hit = exhibit.hit
        if exhibit.record_id:
            raise CaseError("This page is already in your evidence locker.", 409)
        if run is not None and run.running:
            raise CaseError("The search is still running. Wait for it, or stop it, then keep the page.", 409)
        if not exhibit.matched or hit is None or run is None or run.facts is None:
            raise CaseError("Only a page from the web search that matched can be kept as evidence.", 409)
        if exhibit.answer != "me":
            raise CaseError("Look at the two pictures first and say whether they match.", 409)
        picture = hit.candidate_image_bytes or self._same_picture_again(hit)
        lines, page_url = self.lines(case), hit.candidate.page_url
        hit.standing = lines.standing(hit.face_similarity) if hit.embeddable_faces else "none"
        image_url = hit.measured_url or hit.candidate.best_image_url()
        if case.example:
            image_url = f"https://example.com/{image_url.replace(chr(92), '/').rsplit('/', 1)[-1]}"
            hit.measured_url = image_url
            page = self._copy_page(page_url, image_url, picture, fetch=example_page)
        else:
            page = self._copy_page(page_url, image_url, picture)
        witness = self._ask_archive(page_url) if archive and not case.example else None
        payload = finding_payload(
            source=case.source,
            engine=self.engine,
            threshold_source=resolve_cosine_threshold(self.settings, self.engine)[1],
            search=run.facts,
            hit=hit,
            lines=lines,
            phash_max_distance=self.settings.phash_max_distance,
            extra={
                "page_copy": page.to_json(witness),
                "subject": {**self._statement(case, run.aim), "said_at": utc_now()},
            },
            test_only=["built_in_example"] if case.example else (),
        )
        row = self.library.keep_finding(
            seal(payload),
            title=f"{hit.candidate.domain or 'A page'}: {exhibit.name}",
            picture=decode_image_safely(picture),
            files={
                "page.warc.gz": page.warc,
                "comparison.jpg": _comparison(case.source, exhibit),
                "search-results.json": run.candidates_json,
            },
        )
        exhibit.record_id = row["id"]
        problem = ""
        if timestamp:
            try:
                self.library.timestamp(row["id"])
            except LibraryError as exc:
                problem = str(exc)
        return exhibit, problem

    @staticmethod
    def _same_picture_again(hit: Confirmation) -> bytes:
        """A picture that was let go to save memory. It only counts if it is still the one that was measured."""
        try:
            data, _ = fetch_image(hit.measured_url)
        except DownloadError as exc:
            raise CaseError(f"The picture could not be opened again: {exc}", 502) from exc
        if sha256_bytes(data) != hit.candidate_image_sha256:
            raise CaseError("The picture on this page has changed since it was measured. Search again to keep it.", 409)
        return data

    @staticmethod
    def _statement(case: Case, aim: str) -> dict[str, str]:
        """Who the photograph on file shows, and how that was established. Kept apart from the measurement."""
        if case.example:
            return {"relation": "me", "says": "this is me", "live_check": "not done, this is the built-in example"}
        if aim == "photo":
            return {
                "relation": "photo",
                "says": "this is the same photograph as the one on file",
                "live_check": "not needed, no face was compared",
            }
        if aim == "famous" and case.famous is not None:
            person = case.famous.person
            return {
                "relation": "famous",
                "says": f"this is {person.name}",
                "live_check": "not done, the face on file was compared with public pictures",
                "wikidata": person.id,
                "face_score_against_wikidata": fmt_score(case.famous.score),
            }
        return {"relation": "me", "says": "this is me", "live_check": "passed", "live_check_at": case.live_utc}

    def links(self, case: Case) -> str:
        """Every page that matched and was not turned down, as a CSV file."""
        lines, hits = self.lines(case), []
        for exhibit in case.shown():
            if exhibit.hit is not None and exhibit.matched and exhibit.answer != "not_me":
                hit = exhibit.hit
                hit.standing = lines.standing(hit.face_similarity) if hit.embeddable_faces else "none"
                hits.append(hit)
        return links_csv(hits)

    # -- what the page draws --------------------------------------------------------------------

    def view(self, case: Case) -> dict[str, Any]:
        lines, run = self.lines(case), case.search
        return {
            "id": case.id,
            "name": case.name,
            "example": case.example,
            "live_ok": case.live_ok,
            "person": person_view(case),
            "lines": {
                "possible": round(lines.possible, 4),
                "strong": round(lines.strong, 4),
                "faces": lines.faces,
                "extrapolated": lines.extrapolated,
            },
            "search": None
            if run is None
            else {
                "aim": run.aim,
                "state": run.state,
                "message": run.message,
                "provider": run.provider,
                "total": run.total,
                "checked": run.checked,
            },
            "exhibits": [self.exhibit_view(e, lines) for e in case.shown()],
        }

    @staticmethod
    def portrait(case: Case) -> bytes:
        """The photograph on file, encoded again so that nothing but a picture is ever served."""
        return make_preview(case.source.image, side=1400)

    def subject_view(self, case: Case) -> dict[str, Any]:
        source = case.source
        return {
            **self.view(case),
            "others": case.others,
            "ambiguous": case.ambiguous,
            "face": face_view(source.image.shape[1], source.image.shape[0], source.face),
            "print": faceprint(source.embedding),
            "crop": upright(source.image, source.face),
            "engine": self.about_engine(),
        }

    @staticmethod
    def exhibit_view(exhibit: Exhibit, lines: Lines) -> dict[str, Any]:
        face, hit = exhibit.face, exhibit.hit
        chance = lines.chance(exhibit.score) if face is not None else None
        return {
            "key": exhibit.key,
            "name": exhibit.name,
            "origin": exhibit.origin,
            "outcome": exhibit.outcome,
            "standing": lines.standing(exhibit.score) if face is not None else "none",
            "score": round(exhibit.score, 4),
            "chance": chance,
            "faces": exhibit.faces,
            "size": exhibit.size,
            "face": face_view(*exhibit.size, face) if face is not None else None,
            "same_photo": bool(hit and hit.derivative_check_passed),
            "picture": exhibit.picture,
            "page_url": hit.candidate.page_url if hit else "",
            "domain": hit.candidate.domain if hit else "",
            "platform": platform_name(hit.candidate.page_url) if hit else "",
            "problem": exhibit.problem,
            "answer": exhibit.answer,
            "record_id": exhibit.record_id,
        }

    def comparison_view(self, case: Case, key: str) -> dict[str, Any]:
        exhibit = self._exhibit(case, key)
        if exhibit.face is None or exhibit.face.embedding is None:
            raise CaseError("There is no face in that photo to compare.", 409)
        return {"crop": exhibit.crop, "print": faceprint(exhibit.face.embedding)}


def person_view(case: Case) -> dict[str, str] | None:
    """The famous person this photograph was found to show."""
    if case.example:
        return {"name": SUBJECT, "description": "computer scientist, in the built-in example", "article": ""}
    if case.famous is None:
        return None
    person = case.famous.person
    return {"name": person.name, "description": person.description, "article": person.article}


def face_view(width: int, height: int, face: Face) -> dict[str, Any]:
    """The box and the five points as fractions of the photograph, so any size of print can draw them."""
    x, y, w, h = face.bbox
    return {
        "box": [x / width, y / height, w / width, h / height],
        "points": [[px / width, py / height] for px, py in face.landmarks],
    }


def _upright(image: np.ndarray, face: Face, size: int = 224) -> np.ndarray | None:
    """The face turned upright and scaled the same way for every photograph, for looking at two together."""
    return align_face(image, np.asarray(face.landmarks, dtype=np.float32), size)


def _jpeg(image: np.ndarray) -> bytes:
    ok, data = cv2.imencode(".jpg", image, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
    return data.tobytes() if ok else b""


def upright(image: np.ndarray, face: Face) -> str:
    turned = _upright(image, face)
    return "" if turned is None else "data:image/jpeg;base64," + base64.b64encode(_jpeg(turned)).decode()


def _comparison(source: SourcePhoto, exhibit: Exhibit) -> bytes:
    """What was on file and what was found, side by side: two faces, or two photographs if no face was measured."""
    pair: list[np.ndarray | None]
    if exhibit.crop:
        raw = np.frombuffer(base64.b64decode(exhibit.crop.split(",", 1)[1]), np.uint8)
        pair = [_upright(source.image, source.face), cv2.imdecode(raw, cv2.IMREAD_COLOR)]
    else:
        found = cv2.imdecode(np.frombuffer(exhibit.preview, np.uint8), cv2.IMREAD_COLOR)
        pair = [_at_height(source.image), _at_height(found)]
    shown = [p for p in pair if p is not None]
    gap = np.full((224, 12, 3), 255, np.uint8)
    return _jpeg(np.hstack([shown[0], *(x for p in shown[1:] for x in (gap, p))])) if shown else b""


def _at_height(image: np.ndarray | None, height: int = 224) -> np.ndarray | None:
    if image is None:
        return None
    width = min(3 * height, max(1, round(image.shape[1] * height / image.shape[0])))
    return cv2.resize(image, (width, height), interpolation=cv2.INTER_AREA)
