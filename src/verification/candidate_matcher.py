"""
Independent local confirmation of search candidates.

THE POINT OF THIS MODULE
========================
A reverse-image search returns pages it *believes* contain the query image. If
the pipeline simply took the first result, the evidence would amount to "a
search engine said so". So every candidate is re-checked locally, from scratch:

1. download the candidate image from the page's own image URL (through the
   SSRF-guarded downloader);
2. run the same detector and embedder used on the query image;
3. score face similarity (cosine) against the query embedding;
4. score perceptual-hash distance between the two images.

The scores of *rejected* candidates are retained too: the full score table is
what lets a reader see that no answer was predetermined.

TWO KINDS OF EVIDENCE - DELIBERATELY NOT CONFLATED
==================================================
The two measurements answer different questions, so an accepted candidate is
labelled by *which* one supported it:

``confirmed_face_match``
    cosine similarity >= threshold for at least one face in the candidate
    image. Survives crops, rescaling and recolouring. Claim: "a face in the
    candidate image is similar to the query face under this model and
    threshold". It is a similarity measurement - never an identity statement.

``confirmed_image_derivative``
    perceptual-hash Hamming distance <= threshold *and the face test did not
    pass*. Catches the same picture re-encoded or resized when the face is too
    small, blurred or angled to detect. Claim: "the candidate image is
    perceptually similar to the query image". It says **nothing** about faces
    or people: a pHash-only match is image similarity, not biometric
    confirmation.

If both tests pass the candidate is a face match (the stronger kind) and the
record also notes that the derivative test passed. Both scores are always
recorded; the rule that fired is named in the record.

SELECTION POLICY (deterministic)
================================
Eligible outcomes default to both confirmed kinds; ``--require-face-match``
restricts registration to face matches. Among eligible candidates the order is:

1. face match before image derivative (stronger evidence first);
2. a strong face match before a possible one (see :mod:`.odds`: the bar rises with the faces compared);
3. social-media domains before others;
4. higher face similarity;
5. lower pHash distance;
6. earlier provider position, then page URL and image URL (pure tie-breaks, so
   the choice never depends on input order).
"""

from __future__ import annotations

import math
import threading
from concurrent.futures import Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

import numpy as np

from ..evidence.hashing import fmt_score, sha256_bytes
from ..search import Candidate, is_social
from ..search.base import domain_of
from .geometry import GeometricMatcher, GeoResult
from .odds import lines_for
from ..vision.face_detector import Face, best_similarity
from ..vision.preprocess import (
    DownloadError,
    ImageError,
    UnsafeDownloadError,
    decode_image_safely,
    fetch_image,
    hamming,
    phash,
)

__all__ = [
    "Confirmation",
    "ConfirmationStatus",
    "EVIDENCE_TYPE",
    "classify",
    "claim_for",
    "limitations_for",
    "confirm_candidates",
    "faces_compared",
    "select_best",
    "score_table",
]


class ConfirmationStatus:
    """Why a candidate was accepted or not. Recorded verbatim as evidence.

    ``confirmed_*`` and ``rejected_*`` are measurement outcomes. ``skipped_*``
    mean the measurement could not be made (technical failure) - they are not
    negative matches.
    """

    FACE_MATCH = "confirmed_face_match"
    IMAGE_DERIVATIVE = "confirmed_image_derivative"
    LOW_SIMILARITY = "rejected_low_similarity"
    NO_FACE = "rejected_no_face_in_candidate"
    OTHER_IMAGE = "rejected_different_image"  # only the pictures were compared, and they are two different ones
    NO_IMAGE_URL = "skipped_no_image_url"
    DOWNLOAD_FAILED = "skipped_download_failed"
    URL_BLOCKED = "skipped_url_blocked"
    ANALYSIS_FAILED = "skipped_analysis_failed"

    CONFIRMED = (FACE_MATCH, IMAGE_DERIVATIVE)
    REJECTED = (LOW_SIMILARITY, NO_FACE, OTHER_IMAGE)
    SKIPPED = (NO_IMAGE_URL, DOWNLOAD_FAILED, URL_BLOCKED, ANALYSIS_FAILED)


EVIDENCE_TYPE = {
    ConfirmationStatus.FACE_MATCH: "face_match",
    ConfirmationStatus.IMAGE_DERIVATIVE: "image_derivative",
}


def _finite(value: float) -> bool:
    return isinstance(value, (int, float)) and math.isfinite(value)


def classify(
    *,
    face_similarity: float,
    embeddable_faces: int,
    phash_distance: int | None,
    cosine_threshold: float,
    phash_max_distance: int,
    geometric_passed: bool = False,
    compare_faces: bool = True,
) -> str:
    """Pure decision rule: measurements in, status out.

    Boundaries are inclusive (``>=`` / ``<=``). A non-finite similarity, or a
    candidate with no embeddable face, can never pass the face test, however
    the threshold is configured.
    """
    face_ok = embeddable_faces > 0 and _finite(face_similarity) and face_similarity >= cosine_threshold
    derivative_ok = (phash_distance is not None and 0 <= phash_distance <= phash_max_distance) or geometric_passed
    if face_ok:
        return ConfirmationStatus.FACE_MATCH
    if derivative_ok:
        return ConfirmationStatus.IMAGE_DERIVATIVE
    if not compare_faces:
        return ConfirmationStatus.OTHER_IMAGE
    if embeddable_faces == 0:
        return ConfirmationStatus.NO_FACE
    return ConfirmationStatus.LOW_SIMILARITY


def claim_for(status: str, basis: str = "phash") -> str:
    """The sentence a record may assert for an accepted outcome.

    Wording depends on the evidence type and never promotes image similarity to
    a face match.
    """
    if status == ConfirmationStatus.FACE_MATCH:
        return (
            "a face in the image at matched_image_url, published on matched_url, "
            "scored at or above the recorded face-similarity threshold against the "
            "primary face in source_image under the recorded models; this is a "
            "similarity measurement supporting image provenance, not a statement "
            "of any person's identity"
        )
    if status == ConfirmationStatus.IMAGE_DERIVATIVE and basis == "geometric":
        return (
            "the image at matched_image_url, published on matched_url, shares rendered "
            "content with source_image: local features match under a single geometric "
            "transform (see the recorded inlier counts), consistent with a cropped, "
            "rotated, mirrored or resized copy; face matching did NOT independently "
            "confirm a match, so this asserts shared image content only, not that the "
            "same face or person appears"
        )
    if status == ConfirmationStatus.IMAGE_DERIVATIVE:
        return (
            "the image at matched_image_url, published on matched_url, is "
            "perceptually similar to source_image (perceptual-hash distance within "
            "the recorded threshold), consistent with a resized, re-encoded or "
            "cropped copy; face matching did NOT independently confirm a match, so "
            "this asserts image similarity only, not that the same face or person "
            "appears"
        )
    raise ValueError(f"no claim is defined for status {status!r}")


def limitations_for(
    status: str, basis: str = "phash", standing: str = "strong", *, compare_faces: bool = True
) -> list[str]:
    no_face_test = (
        "the face test did not pass or was not possible for this candidate"
        if compare_faces
        else "no face was compared: this search only looked for copies of the photograph"
    )
    common = [
        "a local record proves what the pipeline measured, not that the claim is true",
        "thresholds are model- and data-dependent and are not calibrated for any population",
    ]
    if status == ConfirmationStatus.FACE_MATCH and standing == "possible":
        common.insert(0, "with this many faces compared, a score this close can be a stranger by chance")
    if status == ConfirmationStatus.IMAGE_DERIVATIVE and "geometric" in basis:
        return [
            "local-feature matching shows shared rendered content, not facial similarity",
            "repeated textures, text or logos can produce spurious feature matches",
            no_face_test,
            *common,
        ]
    if status == ConfirmationStatus.IMAGE_DERIVATIVE:
        return [
            "perceptual hashing measures image similarity, not facial similarity",
            no_face_test,
            *common,
        ]
    return [
        "face similarity is a model score, not proof of identity",
        "faces may be confused across look-alikes, ages, poses and image quality",
        *common,
    ]


@dataclass
class Confirmation:
    """Outcome of independently checking one candidate."""

    candidate: Candidate
    status: str
    face_similarity: float = 0.0
    phash_distance: int | None = None
    faces_in_candidate: int = 0
    geo_inliers: int = 0
    geo_matches: int = 0
    geo_mirrored: bool = False
    derivative_basis: str = ""  # "phash", "geometric" or "phash+geometric" when the derivative test passed
    embeddable_faces: int = 0
    candidate_image_sha256: str = ""
    candidate_image_bytes: bytes | None = field(default=None, repr=False)
    candidate_face: Face | None = field(default=None, repr=False)
    social: bool = False
    error: str = ""
    face_check_passed: bool = False
    derivative_check_passed: bool = False
    measured_url: str = ""  # the address the measured picture really came from
    standing: str = "none"  # strong, possible or none, given how many faces the whole search compared

    @property
    def confirmed(self) -> bool:
        return self.status in ConfirmationStatus.CONFIRMED

    @property
    def evidence_type(self) -> str:
        return EVIDENCE_TYPE.get(self.status, "")

    @property
    def failed(self) -> bool:
        """True when the measurement could not be made (not a negative result)."""
        return self.status in ConfirmationStatus.SKIPPED

    def to_json(self) -> dict[str, Any]:
        """Hashable summary: no floats, no raw bytes, no embeddings."""
        return {
            "page_url": self.candidate.page_url,
            "image_url": self.measured_url or self.candidate.best_image_url(),
            "domain": self.candidate.domain,
            "provider_position": int(self.candidate.position),
            "is_social": bool(self.social),
            "status": self.status,
            "evidence_type": self.evidence_type,
            "face_similarity": fmt_score(self.face_similarity),
            "phash_distance": (int(self.phash_distance) if self.phash_distance is not None else -1),
            "faces_in_candidate": int(self.faces_in_candidate),
            "face_check_passed": bool(self.face_check_passed),
            "standing": self.standing,
            "derivative_check_passed": bool(self.derivative_check_passed),
            "derivative_basis": self.derivative_basis,
            "geo_inliers": int(self.geo_inliers),
            "geo_matches": int(self.geo_matches),
            "geo_mirrored": bool(self.geo_mirrored),
            "candidate_image_sha256": self.candidate_image_sha256,
            **({"error": self.error[:200]} if self.error else {}),
        }


def _load_candidate_image(url: str, *, allow_local_files: bool) -> tuple[bytes, np.ndarray]:
    """Fetch a candidate image from the web, or from disk for offline fixtures.

    Local paths are honoured ONLY when the offline fixture provider produced the
    candidates; for any real provider a non-HTTP image URL is refused, so a
    hostile search response cannot make the tool read local files.
    """
    if url.lower().startswith(("http://", "https://")):
        return fetch_image(url)
    if not allow_local_files:
        raise UnsafeDownloadError("refused URL: only http(s) image URLs are fetched")

    path = Path(url)
    if not path.is_file():
        raise DownloadError("no local candidate image at the given path")
    try:
        raw = path.read_bytes()
        return raw, decode_image_safely(raw, label="local candidate image")
    except (OSError, ImageError) as exc:
        raise DownloadError(f"could not read local candidate image: {exc}") from exc


def faces_compared(confirmations: Iterable[Confirmation]) -> int:
    """How many faces were measured against the query face, which is what makes a chance match likelier."""
    return sum(c.embeddable_faces for c in confirmations)


class _Refusals:
    """Which sites did not hand out their pictures in this search. Asking each of them a hundred times helps nobody."""

    ENOUGH = 3

    def __init__(self) -> None:
        self._count: dict[str, int] = {}
        self._lock = threading.Lock()

    def note(self, url: str, *, opened: bool) -> None:
        host = domain_of(url)
        with self._lock:
            if self._count.get(host, 0) < self.ENOUGH:
                self._count[host] = 0 if opened else self._count.get(host, 0) + 1

    def given_up(self, url: str) -> bool:
        with self._lock:
            return self._count.get(domain_of(url), 0) >= self.ENOUGH


def _load_best(
    candidate: Candidate, *, allow_local_files: bool, refusals: _Refusals | None = None
) -> tuple[str, bytes, np.ndarray]:
    """The full picture if the site hands it out, otherwise the search engine's small copy of it."""
    url, refusals = candidate.best_image_url(), refusals or _Refusals()
    other_copy = candidate.thumbnail if candidate.thumbnail != url else ""
    try:
        if other_copy and refusals.given_up(url):
            raise DownloadError(f"{domain_of(url)} does not hand out its pictures")
        got = _load_candidate_image(url, allow_local_files=allow_local_files)
        refusals.note(url, opened=True)
        return url, *got
    except DownloadError as exc:
        if not isinstance(exc, UnsafeDownloadError):
            refusals.note(url, opened=False)
        if not other_copy:
            raise
        try:
            small = _load_candidate_image(other_copy, allow_local_files=allow_local_files)
        except DownloadError:
            small = None
        if small is None:
            raise  # why the picture itself failed says more than why the small copy did
        return other_copy, *small


@dataclass
class _Opened:
    """One candidate's picture, and how it compares as a picture. Faces come later, in one place."""

    url: str
    raw: bytes
    image: np.ndarray
    distance: int
    geo: GeoResult


def _open(
    candidate: Candidate,
    *,
    allow_local_files: bool,
    refusals: _Refusals,
    query_phash: int,
    phash_max_distance: int,
    geo: GeometricMatcher | None,
) -> _Opened:
    url, raw, image = _load_best(candidate, allow_local_files=allow_local_files, refusals=refusals)
    try:
        distance = hamming(query_phash, phash(image))
    except Exception as exc:  # noqa: BLE001
        raise _NotAnalysed(type(exc).__name__) from exc
    result = GeoResult()
    if geo is not None and not 0 <= distance <= phash_max_distance:
        # Recovers the crops, rotations and mirrored copies pHash misses. Run even when the face will match:
        # "my face" and "my photograph" are different complaints, and the second one is easier to win.
        try:
            result = geo.match(image)
        except Exception:  # noqa: BLE001 - geometric verification is best-effort evidence
            result = GeoResult(reason="geometric matching failed")
    return _Opened(url, raw, image, distance, result)


class _NotAnalysed(RuntimeError):
    """The picture is here and could not be compared. Holds the name of the error."""


def _skipped(candidate: Candidate, social: bool, status: str, error: str = "") -> Confirmation:
    return Confirmation(candidate=candidate, status=status, social=social, error=error)


def confirm_candidates(
    *,
    query_embedding: np.ndarray,
    query_phash: int,
    candidates: list[Candidate],
    engine: Any,
    cosine_threshold: float,
    phash_max_distance: int,
    social_domains: tuple[str, ...],
    query_image: np.ndarray | None = None,
    max_candidates: int = 25,
    stop_early: bool = False,
    allow_local_files: bool = False,
    compare_faces: bool = True,
    download_workers: int = 12,
    progress: Callable[[str], None] | None = None,
    on_checked: Callable[[Confirmation, bytes, np.ndarray | None, Face | None], None] | None = None,
    enough: Callable[[], bool] = lambda: False,
) -> list[Confirmation]:
    """Check each candidate independently and return every result, in order.

    ``on_checked`` is called for every candidate as soon as it is measured, with its bytes, its decoded image
    and its closest face (the last two are ``None`` when there are none). ``standing`` is only known once
    every face has been counted, so it is set on the returned list.

    ``enough`` is asked before each candidate and while a page keeps us waiting; when it says yes, what has
    been checked so far is returned.

    With ``compare_faces=False`` the pictures are compared and no face is looked at: the question is then
    where this photograph is, and whose face is in the others is nobody's business.

    Rejections and technical failures are returned alongside confirmations on
    purpose. To bound memory, raw candidate bytes and face crops are kept only
    for confirmed candidates.
    """
    say = progress or (lambda _msg: None)
    results: list[Confirmation] = []

    def add(confirmation: Confirmation, raw: bytes = b"", image: np.ndarray | None = None, face: Face | None = None):
        results.append(confirmation)
        if on_checked is not None:
            on_checked(confirmation, raw, image, face)

    geo = GeometricMatcher(query_image) if query_image is not None else None
    total = min(len(candidates), max_candidates)

    # Downloads and the comparison of whole pictures are independent of each other, so they run in
    # a thread pool a few candidates ahead of the face engine. Results are still consumed and
    # reported strictly in candidate order, so the order never depends on who answers first.
    # (Whether the full picture or the search engine's copy was measured can, and is recorded.)
    # The sliding window bounds how many decoded images are held at once.
    work = list(candidates[:max_candidates])
    workers = max(1, int(download_workers))
    window = workers * 3
    refusals = _Refusals()
    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="candidate-dl")
    pending: dict[int, Future] = {}
    submitted: set[int] = set()

    def _fill_window(upto: int) -> None:
        for i in range(1, min(upto, len(work)) + 1):
            if i in submitted:
                continue
            submitted.add(i)
            url = work[i - 1].best_image_url()
            if url:
                pending[i] = pool.submit(
                    _open,
                    work[i - 1],
                    allow_local_files=allow_local_files,
                    refusals=refusals,
                    query_phash=query_phash,
                    phash_max_distance=phash_max_distance,
                    geo=geo,
                )

    _fill_window(window)
    try:
        for index, candidate in enumerate(work, start=1):
            if enough():
                break
            social = is_social(candidate.page_url, social_domains)
            _fill_window(index + window - 1)
            image_url = candidate.best_image_url()
            label = f"[{index}/{total}] {candidate.domain or '?'}"

            if not image_url:
                say(f"  {label}: no image URL, skipping (not a negative result)")
                add(_skipped(candidate, social, ConfirmationStatus.NO_IMAGE_URL))
                continue

            coming = pending.pop(index)
            while not wait((coming,), timeout=0.2).done and not enough():
                pass
            if not coming.done():
                break
            try:
                opened = coming.result()
            except UnsafeDownloadError as exc:
                say(f"  {label}: URL refused by the safety guard ({exc})")
                add(_skipped(candidate, social, ConfirmationStatus.URL_BLOCKED, str(exc)))
                continue
            except _NotAnalysed as exc:
                say(f"  {label}: analysis failed ({exc})")
                add(_skipped(candidate, social, ConfirmationStatus.ANALYSIS_FAILED, f"analysis failed: {exc}"))
                continue
            except Exception as exc:  # noqa: BLE001 - a bad candidate must not abort the run
                say(f"  {label}: download failed ({exc})")
                add(_skipped(candidate, social, ConfirmationStatus.DOWNLOAD_FAILED, str(exc)))
                continue

            raw, image, distance, geo_result = opened.raw, opened.image, opened.distance, opened.geo
            try:
                faces = engine.analyze(image) if compare_faces else []
                embeddable = [f for f in faces if f.embedding is not None]
                similarity, matched_face = best_similarity(query_embedding, embeddable)
            except Exception as exc:  # noqa: BLE001
                say(f"  {label}: analysis failed ({type(exc).__name__})")
                add(
                    _skipped(
                        candidate, social, ConfirmationStatus.ANALYSIS_FAILED, f"analysis failed: {type(exc).__name__}"
                    )
                )
                continue

            face_ok = len(embeddable) > 0 and _finite(similarity) and similarity >= cosine_threshold
            phash_ok = 0 <= distance <= phash_max_distance
            status = classify(
                face_similarity=similarity,
                embeddable_faces=len(embeddable),
                phash_distance=distance,
                cosine_threshold=cosine_threshold,
                phash_max_distance=phash_max_distance,
                geometric_passed=geo_result.passed,
                compare_faces=compare_faces,
            )
            derivative_ok = phash_ok or geo_result.passed
            basis = "+".join(b for b, ok in (("phash", phash_ok), ("geometric", geo_result.passed)) if ok)
            confirmed = status in ConfirmationStatus.CONFIRMED

            confirmation = Confirmation(
                candidate=candidate,
                status=status,
                face_similarity=similarity if _finite(similarity) else 0.0,
                phash_distance=distance,
                faces_in_candidate=len(faces),
                embeddable_faces=len(embeddable),
                candidate_image_sha256=sha256_bytes(raw),
                measured_url=opened.url,
                candidate_image_bytes=raw if confirmed else None,
                candidate_face=matched_face if confirmed else None,
                social=social,
                face_check_passed=face_ok,
                derivative_check_passed=derivative_ok,
                geo_inliers=geo_result.inliers,
                geo_matches=geo_result.matches,
                geo_mirrored=geo_result.mirrored,
                derivative_basis=basis,
            )
            add(confirmation, raw, image, matched_face)

            verdict = {
                ConfirmationStatus.FACE_MATCH: "FACE MATCH ",
                ConfirmationStatus.IMAGE_DERIVATIVE: "IMG DERIV. ",
            }.get(status, "rejected   ")
            say(
                f"  {label}: {verdict} cos={fmt_score(confirmation.face_similarity)}  "
                f"pHash={distance:2d}/64  faces={len(faces)}"
                f"{'  [social]' if social else ''}"
            )

            if stop_early and confirmed and social:
                say("  stopping early on first confirmed social match")
                break

    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    lines = lines_for(engine, faces_compared(results), possible=cosine_threshold)
    for c in results:
        c.standing = lines.standing(c.face_similarity) if c.embeddable_faces else "none"
    return results


def select_best(
    confirmations: Iterable[Confirmation],
    *,
    allowed: tuple[str, ...] = ConfirmationStatus.CONFIRMED,
) -> Confirmation | None:
    """Pick the candidate to register, or ``None``. Deterministic; see module doc."""
    eligible = [c for c in confirmations if c.status in allowed]
    if not eligible:
        return None

    def key(c: Confirmation) -> tuple:
        return (
            0 if c.status == ConfirmationStatus.FACE_MATCH else 1,
            c.standing == "possible",
            not c.social,
            -c.face_similarity,
            c.phash_distance if c.phash_distance is not None else 65,
            int(c.candidate.position),
            c.candidate.page_url,
            c.candidate.best_image_url() or "",
        )

    return min(eligible, key=key)


def score_table(confirmations: list[Confirmation], limit: int = 30) -> str:
    """Render the scores as a fixed-width table for the terminal."""
    header = f"  {'#':>2}  {'cosine':>7}  {'pHash':>6}  {'faces':>5}  {'soc':>3}  {'status':<32}  domain"
    lines = [header, "  " + "-" * (len(header) - 2)]
    for i, c in enumerate(confirmations[:limit], start=1):
        distance = "-" if c.phash_distance is None else f"{c.phash_distance}/64"
        lines.append(
            f"  {i:>2}  {fmt_score(c.face_similarity):>7}  {distance:>6}  "
            f"{c.faces_in_candidate:>5}  {'yes' if c.social else ' no':>3}  "
            f"{c.status:<32}  {c.candidate.domain[:34]}"
        )
    if len(confirmations) > limit:
        lines.append(f"  ... and {len(confirmations) - limit} more")
    return "\n".join(lines)
