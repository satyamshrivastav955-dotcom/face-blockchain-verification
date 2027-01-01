"""
FastAPI backend for the local FaceProof web app.

A thin HTTP layer: the desk is :class:`..cases.CaseService`, the evidence locker is
:class:`..library.LibraryService`, and both use the same matching, sealing and verifying as the CLI.

Local-first and defensive by default
------------------------------------
* bound to loopback by ``python -m src.web`` (``--host`` must be changed
  explicitly, and the app warns when it is);
* ``Host`` and ``Origin`` headers are checked, which blocks DNS-rebinding and
  cross-site requests to a service that only ever expects the local frontend;
* uploads are size-limited and validated as real, bounded images before use;
* no endpoint takes a URL: the only pages ever fetched are ones the search itself returned, through a
  guard that refuses private addresses;
* a web search needs an explicit yes to what is sent, and one that compares faces needs a passed camera check or
  a face that is a famous person's;
* errors are returned as short messages, never stack traces; secrets are never
  returned (``/api/health`` reports only booleans).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from .. import __version__
from ..config import PACKAGED, PROJECT_ROOT, ConfigError, Settings, load_settings
from ..evidence.record import MAX_RECORD_BYTES, RecordError
from ..cases import CaseError, CaseService
from ..library import LibraryError, LibraryService, LibraryVersionError, RecordNotFound
from ..pipeline import chosen_engine
from ..trust import SigningError
from ..vision.face_detector import DET_MODEL_FILE, REC_MODEL_FILE
from ..vision.onnx_engine import available_engines
from ..vision.preprocess import ImageError
from . import uploads
from .case_api import build_case_router
from .library_api import build_library_router
from .refresher import TimestampRefresher

__all__ = ["create_app"]

DIST_DIR = PROJECT_ROOT / "web" / "dist"
VERIFIER_DIST = PROJECT_ROOT / "web" / "dist-verifier"

# The app loads nothing from anywhere else, so the browser is told to refuse it.
_APP_POLICY = (
    "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; font-src 'self' data:; "
    "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)


class LocalOnlyMiddleware(BaseHTTPMiddleware):
    """Reject requests whose Host or Origin is not the local app."""

    def __init__(self, app, allowed_hosts: set[str]) -> None:
        super().__init__(app)
        self.allowed_hosts = allowed_hosts

    async def dispatch(self, request: Request, call_next):
        host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]").lower()
        if host not in self.allowed_hosts:
            return JSONResponse({"detail": "unexpected Host header"}, status_code=400)
        origin = request.headers.get("origin")
        if origin and request.method not in ("GET", "HEAD", "OPTIONS"):
            origin_host = re.sub(r"^https?://", "", origin).rsplit(":", 1)[0].strip("[]").lower()
            if origin_host not in self.allowed_hosts:
                return JSONResponse({"detail": "cross-origin request refused"}, status_code=403)
        response: Response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers.setdefault("Cache-Control", "no-store")
        # The verifier and the certificate carry a stricter policy of their own.
        if not request.url.path.startswith("/verifier"):
            response.headers.setdefault("Content-Security-Policy", _APP_POLICY)
        return response


def create_app(
    settings: Settings | None = None,
    *,
    allowed_hosts: set[str] | None = None,
    library: LibraryService | None = None,
    cases: CaseService | None = None,
    on_quit: Callable[[], None] | None = None,
) -> FastAPI:
    base = settings or load_settings()
    base.validate()
    library = library or LibraryService(base)
    cases = cases or CaseService(base, library)
    refresher = TimestampRefresher(library)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        refresher.start()
        yield
        refresher.stop()
        cases.shutdown()  # every face and photograph held for a case goes with it

    app = FastAPI(
        title="FaceProof (local)",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.add_middleware(
        LocalOnlyMiddleware, allowed_hosts=allowed_hosts or {"127.0.0.1", "localhost", "::1", "testserver"}
    )
    app.state.cases = cases
    app.state.library = library
    app.include_router(build_case_router(cases))
    app.include_router(build_library_router(library))

    # What the user can act on becomes a message; anything else becomes a bare 500 without details.
    def _message(status: int):
        async def handler(_request: Request, exc: Exception) -> JSONResponse:
            return JSONResponse({"detail": str(exc)}, status_code=status)

        return handler

    for error, status in (
        (LibraryError, 400),
        (SigningError, 400),
        (ConfigError, 400),
        (ImageError, 422),
        (RecordError, 422),
        (LibraryVersionError, 409),
    ):
        app.add_exception_handler(error, _message(status))

    @app.exception_handler(CaseError)
    async def _case(_request: Request, exc: CaseError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=exc.status)

    @app.exception_handler(RecordNotFound)
    async def _missing(_request: Request, _exc: Exception) -> JSONResponse:
        return JSONResponse({"detail": "no such record"}, status_code=404)

    @app.exception_handler(Exception)
    async def _unexpected(_request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse({"detail": f"internal error ({type(exc).__name__})"}, status_code=500)

    # -- status ------------------------------------------------------------

    def engines() -> list[dict[str, Any]]:
        """Face engines this machine can run."""
        ready = []
        if all((base.models_dir / f).is_file() for f in (DET_MODEL_FILE, REC_MODEL_FILE)):
            ready.append({"id": "opencv", "name": "SFace", "commercial_use": True})
        names = {"arcface-r50": "ArcFace R50", "arcface-r100": "ArcFace R100"}
        # These need onnxruntime, which the Windows app leaves out.
        arcface = [] if PACKAGED else available_engines(base.models_dir)
        ready += [{"id": e, "name": names.get(e, e), "commercial_use": False} for e in arcface]
        used = chosen_engine(base.face_engine, base)
        return [{**e, "in_use": e["id"] == used} for e in ready]

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "version": __version__,
            "packaged": PACKAGED,
            "can_quit": on_quit is not None,
            "engines": engines(),
            "search": {
                "provider": base.search_provider,
                "ready": {"serpapi_lens": bool(base.serpapi_key), "tineye": bool(base.tineye_api_key)},
            },
            "limits": {"upload_bytes": uploads.MAX_UPLOAD_BYTES, "record_bytes": MAX_RECORD_BYTES},
        }

    if on_quit is not None:
        # Only when something is there to stop the server for the user: without a terminal there is no Ctrl+C.
        @app.post("/api/quit", status_code=202)
        def quit_app() -> dict[str, bool]:
            on_quit()
            return {"stopping": True}

    # -- static frontend (if built) -------------------------------------------

    if VERIFIER_DIST.is_dir():
        # The same static, client-side verifier that can be hosted on its own. Must be mounted before "/".
        app.mount("/verifier", StaticFiles(directory=VERIFIER_DIST, html=True), name="verifier")

    if DIST_DIR.is_dir():
        app.mount("/", StaticFiles(directory=DIST_DIR, html=True), name="ui")
    else:

        @app.get("/")
        def no_frontend() -> JSONResponse:
            return JSONResponse(
                {
                    "detail": "frontend not built",
                    "hint": "cd web && npm install && npm run build, or use the CLI: python -m src.main --help",
                },
                status_code=200,
            )

    return app
