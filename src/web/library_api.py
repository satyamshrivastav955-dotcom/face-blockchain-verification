"""HTTP routes for the local library. Every route is a direct call into :class:`LibraryService`."""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, Response
from starlette.concurrency import run_in_threadpool

from ..evidence.record import check_local_integrity
from ..library import AddResult, LibraryService
from ..library.export import certificate_html, finding_bundle, ots_proof, proof_bundle, record_json, safe_stem
from ..library.report import KINDS_FOR, finding_sheet, relation, takedown_letter
from ..library.service import EVIDENCE_FILES
from ..trust import check_signature
from .uploads import max_upload_bytes, read_limited

__all__ = ["build_library_router"]

_ID = re.compile(r"^[0-9a-f]{32}$")
_PIN = re.compile(r"^[0-9a-fA-F]{64}$")
_PRIVATE = ("record_json",)


def _attachment(data: bytes, media_type: str, filename: str) -> Response:
    # safe_stem keeps letters of any script; headers are latin-1, so send an ASCII name plus the RFC 5987 form.
    from urllib.parse import quote

    ascii_name = filename.encode("ascii", "ignore").decode("ascii").lstrip("-.") or "faceproof"
    disposition = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"
    return Response(data, media_type=media_type, headers={"Content-Disposition": disposition})


def build_library_router(library: LibraryService) -> APIRouter:
    api = APIRouter(prefix="/api")
    store = library.store

    def checked(record_id: str) -> str:
        if not _ID.match(record_id):
            raise HTTPException(404, "no such record")
        return record_id

    def item(row: dict[str, Any]) -> dict[str, Any]:
        """A row as the interface needs it: no raw JSON, and the signer resolved to a name if known."""
        out = {k: v for k, v in row.items() if k not in _PRIVATE}
        out["has_original"] = bool(row["has_original"])
        out["signer"] = library.describe_signer(row["signer_key"])
        return out

    def summary(row: dict[str, Any]) -> dict[str, Any]:
        """A row of the locker. For a finding: the page it is about, without opening the whole record."""
        out = item(row)
        if row["kind"] == "finding":
            payload = library.record_of(row)["payload"]
            match = payload.get("match") or {}
            out["finding"] = {
                "page_url": match.get("matched_url", ""),
                "domain": match.get("matched_domain", ""),
                "standing": (match.get("decision") or {}).get("standing", ""),
                "score": match.get("face_similarity", ""),
                "same_photo": bool(match.get("image_derivative_check_passed")),
                "example": bool(payload.get("test_mode")),
                "about": relation(payload),
            }
        return out

    def detail(row: dict[str, Any]) -> dict[str, Any]:
        record = library.record_of(row)
        payload = record["payload"]
        local = check_local_integrity(record)
        signature = check_signature(record, local.recomputed_hash).state if local.ok else "invalid"
        return {
            **summary(row),
            # Recomputed on every read, so the page never shows a remembered answer.
            "intact": local.ok,
            "signature_state": signature,
            "author": payload.get("author", ""),
            "content_credentials": (payload.get("source_image") or {}).get("content_credentials"),
            "synthetic_media_signals": payload.get("synthetic_media_signals"),
            "record": record,
        }

    def added(result: AddResult) -> dict[str, Any]:
        return {"created": result.created, "problem": result.problem, "record": item(result.record)}

    # -- the library ---------------------------------------------------------------

    @api.get("/library")
    def list_library(kind: str = "", limit: int = 200, offset: int = 0) -> dict:
        if kind not in ("", "finding", "image"):
            raise HTTPException(422, "unknown kind")
        rows = store.list_records(kind=kind, limit=min(max(limit, 1), 500), offset=max(offset, 0))
        return {"items": [summary(r) for r in rows], "counts": store.counts()}

    @api.post("/library", status_code=201)
    async def add(
        image: UploadFile = File(...),
        title: str = Form(""),
        note: str = Form(""),
        sign: bool = Form(False),
        timestamp: bool = Form(False),
    ) -> dict:
        data = await read_limited(image, max_upload_bytes(), "This file")
        result = await run_in_threadpool(
            library.add_image,
            data,
            filename=image.filename or "",
            title=title,
            note=note,
            sign=sign,
            timestamp=timestamp,
        )
        return added(result)

    @api.post("/library/refresh")
    def refresh_pending() -> dict:
        ids = store.ids_in_state("pending")
        states = [library.refresh(i)["anchor_state"] for i in ids]
        return {"checked": len(states), "confirmed": states.count("confirmed")}

    @api.get("/library/{record_id}")
    def read(record_id: str) -> dict:
        return detail(library.require(checked(record_id)))

    @api.delete("/library/{record_id}")
    def delete(record_id: str) -> dict:
        if not store.delete_record(checked(record_id)):
            raise HTTPException(404, "no such record")
        return {"deleted": True}

    @api.post("/library/{record_id}/timestamp")
    def timestamp(record_id: str) -> dict:
        return detail(library.timestamp(checked(record_id)))

    @api.post("/library/{record_id}/refresh")
    def refresh(record_id: str) -> dict:
        return detail(library.refresh(checked(record_id)))

    @api.post("/library/{record_id}/verify")
    def verify(record_id: str) -> dict:
        return library.verify_stored(checked(record_id))

    # -- files ------------------------------------------------------------------------

    @api.get("/library/{record_id}/preview.jpg")
    def preview(record_id: str) -> Response:
        blob = store.preview(checked(record_id))
        if blob is None:
            raise HTTPException(404, "no preview")
        # The preview of a record id never changes, so the browser may keep it for the session.
        return Response(blob, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

    def stem(row: dict[str, Any]) -> str:
        return safe_stem(row["title"], row["sha256"][:12])

    @api.get("/library/{record_id}/original")
    def original(record_id: str) -> Response:
        row = library.require(checked(record_id))
        data = library.original(row)
        if data is None:
            raise HTTPException(404, "the original was not kept")
        return _attachment(data, row["mime"] or "application/octet-stream", row["filename"] or f"{stem(row)}.img")

    @api.get("/library/{record_id}/record.json")
    def record_file(record_id: str) -> Response:
        row = library.require(checked(record_id))
        return _attachment(record_json(library.record_of(row)), "application/json", f"{stem(row)}.record.json")

    @api.get("/library/{record_id}/timestamp.ots")
    def ots_file(record_id: str) -> Response:
        row = library.require(checked(record_id))
        proof = ots_proof(library.record_of(row))
        if proof is None:
            raise HTTPException(404, "this record has no Bitcoin timestamp")
        return _attachment(proof, "application/vnd.opentimestamps.ots", f"{stem(row)}.ots")

    def sheet(row: dict[str, Any]) -> str:
        record, signer = library.record_of(row), library.describe_signer(row["signer_key"])
        verifier = library.settings.verifier_url
        if row["kind"] == "finding":
            return finding_sheet(
                row, record, signer, library.evidence(row["id"], "comparison.jpg"), verifier_url=verifier
            )
        return certificate_html(row, record, signer, store.preview(row["id"]), verifier_url=verifier)

    @api.get("/library/{record_id}/sheet")
    def printable(record_id: str) -> HTMLResponse:
        # A static page: no scripts, no requests, only the inlined picture and styles.
        policy = "default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
        return HTMLResponse(sheet(library.require(checked(record_id))), headers={"Content-Security-Policy": policy})

    @api.get("/library/{record_id}/proof.zip")
    def bundle(record_id: str) -> Response:
        row = library.require(checked(record_id))
        record, verifier = library.record_of(row), library.settings.verifier_url
        if row["kind"] == "finding":
            files = {name: library.evidence(record_id, name) or b"" for name in EVIDENCE_FILES}
            data = finding_bundle(row, record, sheet(row), files, verifier_url=verifier)
        else:
            signer = library.describe_signer(row["signer_key"])
            data = proof_bundle(
                row, record, signer, store.preview(record_id), library.original(row), verifier_url=verifier
            )
        return _attachment(data, "application/zip", f"{stem(row)}-proof.zip")

    @api.get("/library/{record_id}/evidence/{name}")
    def evidence(record_id: str, name: str) -> Response:
        data = library.evidence(checked(record_id), name)
        if data is None:
            raise HTTPException(404, "no such file")
        if name == "comparison.jpg":
            return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})
        return _attachment(data, EVIDENCE_FILES[name], name)

    @api.post("/library/{record_id}/letter")
    def letter(
        record_id: str, kind: str = Form("impersonation"), name: str = Form(""), contact: str = Form("")
    ) -> dict[str, Any]:
        """The takedown letter as text. What is typed here goes into the answer and nowhere else."""
        row = library.require(checked(record_id))
        record = library.record_of(row)
        if row["kind"] != "finding" or kind not in KINDS_FOR.get(relation(record["payload"]), ()):
            raise HTTPException(422, "there is no letter for this")
        return takedown_letter(
            row,
            record,
            kind=kind,
            name=name,
            contact=contact,
            own_record=library.on_record_since(str(record["payload"]["source_image"]["sha256"])),
            verifier_url=library.settings.verifier_url,
        )

    # -- settings --------------------------------------------------------------------------------

    @api.get("/settings")
    def settings() -> dict:
        return {
            "preferences": library.preferences(),
            "signer": library.signer(),
            "library": {"path": str(store.data_dir), "bytes": store.size_on_disk(), "counts": store.counts()},
        }

    @api.patch("/settings")
    def save_settings(values: dict[str, Any]) -> dict:
        library.save_preferences(values)
        return settings()

    @api.post("/search-key")
    def search_key(key: str = Form("")) -> dict[str, bool]:
        """Store the SerpApi key for this computer. It can be replaced or removed here, never read back."""
        library.settings.save_search_key(key)
        return {"ready": bool(library.settings.serpapi_key)}

    @api.post("/signing-key", status_code=201)
    def create_key() -> dict:
        library.create_key()
        return settings()

    return api
