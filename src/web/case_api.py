"""HTTP routes for the desk. Every route is a direct call into :class:`CaseService`."""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from ..cases import Case, CaseService
from ..cases.service import AIMS, face_view
from ..search import PROVIDERS
from .uploads import max_upload_bytes, read_limited

__all__ = ["build_case_router"]

_CASE_ID = re.compile(r"^[0-9a-f]{32}$")
_KEY = re.compile(r"^[0-9a-f]{16}$")
MAX_FRAME_BYTES = 2 * 1024 * 1024


def build_case_router(cases: CaseService) -> APIRouter:
    api = APIRouter(prefix="/api/cases")

    def find(case_id: str) -> Case:
        if not _CASE_ID.match(case_id):
            raise HTTPException(404, "no such case")
        return cases.get(case_id)

    def checked(key: str) -> str:
        if not _KEY.match(key):
            raise HTTPException(404, "no such photo")
        return key

    # -- the face on file --------------------------------------------------------

    @api.post("", status_code=201)
    async def open_case(photo: UploadFile = File(...), name: str = Form("You")) -> dict[str, Any]:
        data = await read_limited(photo, max_upload_bytes(), "This photo")
        case = await run_in_threadpool(cases.open, data, name)
        return cases.subject_view(case)

    @api.post("/example", status_code=201)
    def open_example() -> dict[str, Any]:
        return cases.subject_view(cases.open_example())

    @api.get("/{case_id}")
    def read(case_id: str) -> dict[str, Any]:
        return cases.view(find(case_id))

    @api.delete("/{case_id}")
    def close(case_id: str) -> dict[str, bool]:
        find(case_id)
        cases.close(case_id)
        return {"closed": True}

    @api.get("/{case_id}/photo")
    def photo(case_id: str) -> Response:
        # Whatever was uploaded is served as bytes with a fixed picture type, never as a page.
        return Response(cases.portrait(find(case_id)), media_type="image/jpeg")

    # -- photos to compare ---------------------------------------------------------

    @api.post("/{case_id}/photos", status_code=201)
    async def add_photo(case_id: str, photo: UploadFile = File(...)) -> dict[str, Any]:
        case = find(case_id)
        data = await read_limited(photo, max_upload_bytes(), "This photo")
        exhibit = await run_in_threadpool(cases.add_photo, case, data, photo.filename or "")
        return {"key": exhibit.key, "case": cases.view(case)}

    @api.get("/{case_id}/photos/{key}/preview.jpg")
    def preview(case_id: str, key: str) -> Response:
        exhibit = find(case_id).exhibits.get(checked(key))
        if exhibit is None or not exhibit.preview:
            raise HTTPException(404, "no such photo")
        return Response(exhibit.preview, media_type="image/jpeg")

    @api.get("/{case_id}/photos/{key}/comparison")
    def comparison(case_id: str, key: str) -> dict[str, Any]:
        return cases.comparison_view(find(case_id), checked(key))

    @api.post("/{case_id}/photos/{key}/answer")
    def answer(case_id: str, key: str, answer: str = Form("")) -> dict[str, Any]:
        case = find(case_id)
        cases.answer(case, checked(key), answer)
        return cases.view(case)

    @api.post("/{case_id}/photos/{key}/keep")
    def keep(case_id: str, key: str, timestamp: bool = Form(False), archive: bool = Form(False)) -> dict[str, Any]:
        """Copy the page, seal the finding and store it. Contacts the page, and only the services asked for."""
        case = find(case_id)
        exhibit, problem = cases.keep(case, checked(key), timestamp=timestamp, archive=archive)
        return {"record_id": exhibit.record_id, "problem": problem, "case": cases.view(case)}

    # -- the live check ---------------------------------------------------------------

    @api.post("/{case_id}/live")
    def start_live(case_id: str) -> dict[str, Any]:
        return cases.start_live(find(case_id)).to_json()

    @api.post("/{case_id}/live/frame")
    async def frame(case_id: str, frame: UploadFile = File(...)) -> dict[str, Any]:
        case = find(case_id)
        data = await read_limited(frame, MAX_FRAME_BYTES, "This frame")
        progress, face, image = await run_in_threadpool(cases.see, case, data)
        shown = face_view(image.shape[1], image.shape[0], face) if face is not None else None
        return {**progress.to_json(), "face": shown}

    # -- a famous person ------------------------------------------------------------------

    @api.post("/{case_id}/famous")
    def famous(case_id: str, name: str = Form("")) -> dict[str, Any]:
        """Sends the name to Wikidata and compares the face on file with the pictures it has."""
        case = find(case_id)
        cases.name_famous(case, name)
        return cases.view(case)

    # -- the web search -----------------------------------------------------------------

    @api.get("/{case_id}/search/disclosure")
    def disclosure(case_id: str, aim: str = "photo", everywhere: bool = True, provider: str = "") -> dict[str, Any]:
        """What would leave this computer, before anything does."""
        name = provider or cases.settings.search_provider
        if name not in PROVIDERS or name == "local_fixture" or aim not in AIMS:
            raise HTTPException(422, "unknown search")
        items, searches, missing = cases.cost(find(case_id), name, aim, everywhere)
        return {
            "provider": name,
            "ready": not missing,
            "problem": missing,
            "searches": searches,
            "items": [{"service": i.service, "what_is_sent": i.what_is_sent} for i in items],
        }

    @api.post("/{case_id}/search", status_code=202)
    def search(
        case_id: str,
        aim: str = Form("photo"),
        everywhere: bool = Form(True),
        provider: str = Form(""),
        may_search: bool = Form(False),
    ) -> dict[str, Any]:
        case = find(case_id)
        if provider and provider not in PROVIDERS:
            raise HTTPException(422, "unknown search")
        cases.start_search(case, provider, aim=aim, everywhere=everywhere, may_search=may_search)
        return cases.view(case)

    @api.post("/{case_id}/search/stop")
    def stop(case_id: str) -> dict[str, Any]:
        case = find(case_id)
        cases.stop_search(case)
        return cases.view(case)

    @api.get("/{case_id}/links.csv")
    def links(case_id: str) -> Response:
        data = cases.links(find(case_id)).encode("utf-8-sig")
        return Response(
            data,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="faceproof-links.csv"'},
        )

    return api
