"""
What the app does with the evidence it keeps: store a finding or one of the user's own photos, lock it, check it.

This is a thin layer. Sealing, signing, timestamping and verifying are the same functions the CLI
uses (:mod:`src.attest`, :mod:`src.trust`, :mod:`src.anchors`, :func:`src.pipeline.run_verify`);
this module decides when they run and keeps the results.

Network: only :meth:`LibraryService.timestamp` and :meth:`LibraryService.refresh` contact anyone, and
they send nothing but hashes. Both run only for records the user asked to timestamp.
"""

from __future__ import annotations

import io
import json
import sqlite3
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePath
from typing import Any

import cv2
import numpy as np

from ..anchors import DEFAULT_CALENDARS, DEFAULT_EXPLORERS, OtsError, check_ots_anchor, submit_digest, upgrade_anchor
from ..anchors.ots import explorer_header_fetcher
from ..attest import build_attestation_payload
from ..config import Settings
from ..evidence.hashing import sha256_bytes
from ..evidence.record import MAX_RECORD_BYTES, RecordError, seal
from ..pipeline import run_verify
from ..trust import generate_key, key_id, load_private_key, public_key_hex, sign_record
from ..ui import Console
from ..vision.preprocess import decode_image_safely
from .store import LibraryStore

__all__ = [
    "AddResult",
    "LibraryError",
    "LibraryService",
    "RecordNotFound",
    "DEFAULT_PREFERENCES",
    "EVIDENCE_FILES",
    "make_preview",
]

PREVIEW_SIDE = 1024
MAX_TITLE = 200
MAX_NOTE = 500
MAX_NAME = 80
# Calendars publish to Bitcoin within hours, so asking sooner or more often than this is wasted traffic.
FIRST_CHECK_AFTER = 45 * 60
CHECK_AGAIN_AFTER = 30 * 60

DEFAULT_PREFERENCES: dict[str, Any] = {
    "timestamp_new": True,  # "Lock it on Bitcoin" starts ticked; the person still sees it and presses the button
    "signer_name": "",  # name written into new signed records
}
# What may be stored with a finding, and how it is served. Nothing else can be written or read by name.
EVIDENCE_FILES = {
    "page.warc.gz": "application/warc",
    "comparison.jpg": "image/jpeg",
    "search-results.json": "application/json",
}


class LibraryError(ValueError):
    """The request cannot be carried out; the message is meant for the user."""


class RecordNotFound(LookupError):
    """There is no record with this id."""


@dataclass
class AddResult:
    record: dict[str, Any]
    created: bool
    problem: str = ""  # the image was added, but a requested extra (the timestamp) was not


def _sniff_mime(data: bytes) -> tuple[str, str]:
    """(mime, extension) from the file's own signature, never from the name the browser sent."""
    if data.startswith(b"\xff\xd8"):
        return "image/jpeg", ".jpg"
    if data.startswith(b"\x89PNG"):
        return "image/png", ".png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", ".webp"
    if data[:3] == b"GIF":
        return "image/gif", ".gif"
    if data[:2] == b"BM":
        return "image/bmp", ".bmp"
    return "application/octet-stream", ".img"


def make_preview(image: np.ndarray, side: int = PREVIEW_SIDE, quality: int = 86) -> bytes:
    h, w = image.shape[:2]
    scale = side / max(h, w)
    if scale < 1.0:
        size = (max(1, round(w * scale)), max(1, round(h * scale)))
        image = cv2.resize(image, size, interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", image, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    if not ok:
        raise LibraryError("could not create a preview of this image")
    return buf.tobytes()


def _clean(text: str, limit: int) -> str:
    """One line, no control characters, bounded length."""
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())[:limit]


class LibraryService:
    def __init__(
        self,
        settings: Settings,
        *,
        calendar_factory: Callable[[str], Any] | None = None,
        header_fetcher: Callable[[int], bytes] | None = None,
    ) -> None:
        self.settings = settings
        self.store = LibraryStore(settings.data_dir)
        self._calendar_factory = calendar_factory
        self._header_fetcher = header_fetcher
        # Two refreshes of one record at the same time would only race to write the same answer.
        self._anchor_lock = threading.Lock()

    # -- signing key ---------------------------------------------------------

    @property
    def _created_key(self) -> Path:
        return self.settings.data_dir / "keys" / "signing-key.pem"

    def signer(self) -> dict[str, Any]:
        """The key new records are signed with. Never returns private material."""
        path = self.settings.signing_key_path
        if path is None:
            return {"configured": False, "source": "", "path": str(self._created_key), "problem": ""}
        info = {
            "configured": True,
            "source": "file" if self.settings.signing_key_file else "library",
            "path": str(path),
        }
        try:
            public = public_key_hex(load_private_key(path))
        except ValueError as exc:
            return {**info, "configured": False, "problem": str(exc)}
        return {**info, "problem": "", "public_key": public, "key_id": key_id(public)}

    def create_key(self) -> dict[str, Any]:
        if self.settings.signing_key_path is not None:
            raise LibraryError("a signing key already exists")
        generate_key(self._created_key)
        return self.signer()

    # -- preferences -------------------------------------------------------------

    def preferences(self) -> dict[str, Any]:
        stored = self.store.preferences()
        return {k: stored.get(k, default) for k, default in DEFAULT_PREFERENCES.items()}

    def save_preferences(self, values: dict[str, Any]) -> dict[str, Any]:
        clean: dict[str, Any] = {}
        for key, value in values.items():
            default = DEFAULT_PREFERENCES.get(key)
            if default is None or not isinstance(value, type(default)):
                raise LibraryError(f"unknown or invalid preference: {key}")
            clean[key] = _clean(value, MAX_NAME) if isinstance(value, str) else value
        self.store.save_preferences(clean)
        return self.preferences()

    def describe_signer(self, public_key: str) -> dict[str, Any]:
        """Whether a public key is the user's own."""
        if not public_key:
            return {"relation": "unsigned", "name": "", "public_key": "", "key_id": ""}
        out = {"relation": "unknown", "name": "", "public_key": public_key, "key_id": key_id(public_key)}
        if public_key == self.signer().get("public_key"):
            return {**out, "relation": "you", "name": self.preferences()["signer_name"]}
        return out

    # -- adding images -----------------------------------------------------------

    def _trust_anchors(self) -> str | None:
        path = self.settings.c2pa_trust_anchors_file
        return Path(path).read_text(encoding="utf-8") if path else None

    def seal_image(self, data: bytes, *, note: str = "", sign: bool = False) -> dict[str, Any]:
        """Describe, seal and optionally sign an image. Local only; stores nothing."""
        author = self.preferences()["signer_name"] if sign else ""
        payload = build_attestation_payload(
            data, note=note.strip()[:MAX_NOTE], author=author, trust_anchors_pem=self._trust_anchors()
        )
        record = seal(payload)
        if sign:
            path = self.settings.signing_key_path
            if path is None:
                raise LibraryError("there is no signing key yet")
            sign_record(record, load_private_key(path))
        return record

    def add_image(
        self,
        data: bytes,
        *,
        filename: str = "",
        title: str = "",
        note: str = "",
        sign: bool = False,
        timestamp: bool = False,
    ) -> AddResult:
        """Seal *data* and store it. Adding the same bytes twice returns the first record."""
        existing = next((r for r in self.store.by_image(sha256_bytes(data)) if r["kind"] == "image"), None)
        if existing:
            return AddResult(existing, created=False)
        image = decode_image_safely(data, label="this file")
        record = self.seal_image(data, note=note, sign=sign)
        name = _clean(PurePath(filename.replace("\\", "/")).name, MAX_TITLE)
        try:
            row = self._insert(
                record,
                kind="image",
                title=_clean(title, MAX_TITLE) or _clean(PurePath(name).stem, MAX_TITLE) or "Untitled image",
                filename=name,
                picture=image,
                data=data,
            )
        except sqlite3.IntegrityError:  # the same file was added by a parallel request
            existing = next(r for r in self.store.by_image(sha256_bytes(data)) if r["kind"] == "image")
            return AddResult(existing, created=False)
        problem = ""
        if timestamp:
            try:
                row = self.timestamp(row["id"])
            except LibraryError as exc:
                problem = str(exc)
        return AddResult(row, created=True, problem=problem)

    def _insert(
        self,
        record: dict[str, Any],
        *,
        kind: str,
        title: str,
        filename: str = "",
        picture: np.ndarray | None = None,
        data: bytes | None = None,
    ) -> dict[str, Any]:
        payload = record["payload"]
        source = payload.get("source_image") or {}
        if data is not None:
            self.store.save_original(source["sha256"], data)
        row = {
            "id": uuid.uuid4().hex,
            "kind": kind,
            "title": title,
            "filename": filename,
            "mime": _sniff_mime(data)[0] if data else "",
            "sha256": str(source.get("sha256", "")).lower(),
            "phash": str(source.get("phash", "")),
            "width": int(source.get("width") or 0),
            "height": int(source.get("height") or 0),
            "bytes": int(source.get("bytes") or 0),
            "note": str(payload.get("note", "")),
            "record_hash": record["integrity"]["verification_hash"].lower(),
            "record_json": json.dumps(record, ensure_ascii=False, sort_keys=True),
            "signer_key": str((record.get("signature") or {}).get("public_key", "")).lower(),
            "has_original": int(data is not None),
            "preview": make_preview(picture) if picture is not None else None,
            "sealed_at": str(payload.get("created_at", "")),
            "added_at": time.time(),
        }
        self.store.insert_record(row)
        return self.require(row["id"])

    def keep_finding(
        self, record: dict[str, Any], *, title: str, picture: np.ndarray, files: dict[str, bytes]
    ) -> dict[str, Any]:
        """Sign a sealed finding if there is a key, and store it with the files it was made from."""
        unknown = set(files) - set(EVIDENCE_FILES)
        if unknown:
            raise ValueError(f"unknown evidence files: {sorted(unknown)}")
        if self.settings.signing_key_path is not None:
            sign_record(record, load_private_key(self.settings.signing_key_path))
        row = self._insert(record, kind="finding", title=_clean(title, MAX_TITLE) or "A finding", picture=picture)
        self.store.save_evidence(row["id"], files)
        return row

    def evidence(self, record_id: str, name: str) -> bytes | None:
        """One of the files kept for a finding."""
        path = self.store.evidence_path(self.require(record_id)["id"], name) if name in EVIDENCE_FILES else None
        return path.read_bytes() if path is not None and path.is_file() else None

    def on_record_since(self, sha256: str) -> dict[str, Any] | None:
        """The user's own earlier record of this photograph, if they put it on record before."""
        return next(iter(self.store.by_image(sha256)), None)

    # -- reading and editing --------------------------------------------------------

    def require(self, record_id: str) -> dict[str, Any]:
        row = self.store.get(record_id)
        if row is None:
            raise RecordNotFound(record_id)
        return row

    def record_of(self, row: dict[str, Any]) -> dict[str, Any]:
        return json.loads(row["record_json"])

    def original(self, row: dict[str, Any]) -> bytes | None:
        path = self.store.original_path(row["sha256"])
        return path.read_bytes() if row["has_original"] and path.is_file() else None

    # -- timestamps ---------------------------------------------------------------

    def _calendars(self) -> list[str]:
        return [c.strip() for c in self.settings.ots_calendars.split(",") if c.strip()] or list(DEFAULT_CALENDARS)

    def _headers(self) -> Callable[[int], bytes]:
        explorers = [e.strip() for e in self.settings.ots_explorers.split(",") if e.strip()] or list(DEFAULT_EXPLORERS)
        return self._header_fetcher or explorer_header_fetcher(explorers)

    def timestamp(self, record_id: str) -> dict[str, Any]:
        """Submit the record's hash to the OpenTimestamps calendars. Sends 32 bytes per calendar."""
        with self._anchor_lock:
            row = self.require(record_id)
            if row["anchor_state"] not in ("none", "failed"):
                raise LibraryError("this record already has a timestamp")
            record = self.record_of(row)
            try:
                anchor = submit_digest(row["record_hash"], self._calendars(), calendar_factory=self._calendar_factory)
            except OtsError as exc:
                raise LibraryError(
                    f"No timestamp server could be reached. The record is saved without one. ({exc})"
                ) from exc
            record["anchor"] = anchor
            self.store.update_record(
                record_id,
                record_json=json.dumps(record, ensure_ascii=False, sort_keys=True),
                anchor_state="pending",
                anchor_note="",
                submitted_at=time.time(),
                checked_at=None,
            )
        return self.require(record_id)

    def refresh(self, record_id: str) -> dict[str, Any]:
        """Ask whether a pending timestamp has reached Bitcoin, and check the proof against the block."""
        with self._anchor_lock:
            row = self.require(record_id)
            record = self.record_of(row)
            anchor = record.get("anchor") or {}
            if anchor.get("mode") != "opentimestamps" or row["anchor_state"] == "confirmed":
                return row
            changes: dict[str, Any] = {"checked_at": time.time(), "anchor_note": ""}
            try:
                anchor, _ = upgrade_anchor(
                    anchor, calendar_factory=self._calendar_factory, extra_calendars=self._calendars()
                )
                record["anchor"] = anchor
                changes["record_json"] = json.dumps(record, ensure_ascii=False, sort_keys=True)
                check = check_ots_anchor(anchor, row["record_hash"], header_fetcher=self._headers())
            except OtsError as exc:
                changes.update(anchor_state="failed", anchor_note=str(exc)[:300])
            else:
                if check.state == "bitcoin":
                    changes.update(
                        anchor_state="confirmed", block_height=check.block_height, block_time=check.block_time
                    )
                elif check.state == "fail":
                    changes.update(anchor_state="failed", anchor_note=check.detail[:300])
                elif check.state == "error":
                    changes["anchor_note"] = check.detail[:300]
            self.store.update_record(record_id, **changes)
        return self.require(record_id)

    def refresh_due(self, *, now: float | None = None) -> int:
        """Refresh pending records that have waited long enough. Returns how many were confirmed."""
        now = now or time.time()
        confirmed = 0
        for record_id in self.store.due_for_check(now - FIRST_CHECK_AFTER, now - CHECK_AGAIN_AFTER):
            try:
                confirmed += self.refresh(record_id)["anchor_state"] == "confirmed"
            except RecordNotFound:  # deleted meanwhile
                continue
        return confirmed

    # -- verification ----------------------------------------------------------------

    def verify(
        self,
        record_bytes: bytes,
        image_bytes: bytes | None = None,
        *,
        settings: Settings | None = None,
        simulated: bool = False,
        trusted_keys: list[str] | None = None,
        require_image: bool = False,
        page_copy: bytes | None = None,
    ) -> dict[str, Any]:
        """Run the real verifier on in-memory files and add what this library knows about the signer."""
        if len(record_bytes) > MAX_RECORD_BYTES:
            raise RecordError("this record is too large")
        report: dict[str, Any] = {}
        with tempfile.TemporaryDirectory(prefix="faceproof-verify-") as tmp:
            record_path = Path(tmp) / "record.json"
            record_path.write_bytes(record_bytes)
            image_path = None
            if image_bytes is not None:
                image_path = Path(tmp) / "image.img"
                image_path.write_bytes(image_bytes)
            page_path = None
            if page_copy is not None:
                page_path = Path(tmp) / "page.warc.gz"
                page_path.write_bytes(page_copy)
            report["exit_code"] = run_verify(
                settings or self.settings,
                record_path,
                dry_run=simulated,
                image_path=image_path,
                console=Console(io.StringIO()),  # the report says it all; the text is for the command line
                report=report,
                trusted_keys=trusted_keys,
                require_image=require_image,
                ots_header_fetcher=self._header_fetcher,
                page_copy_path=page_path,
            )
        report.pop("record_file", None)  # a temporary path means nothing to the reader
        report["signer"] = self.describe_signer((report.get("signature") or {}).get("public_key", ""))
        return json.loads(json.dumps(report, default=str))

    def verify_stored(self, record_id: str) -> dict[str, Any]:
        row = self.require(record_id)
        return self.verify(
            row["record_json"].encode("utf-8"),
            self.original(row),
            page_copy=self.evidence(record_id, "page.warc.gz"),
        )
