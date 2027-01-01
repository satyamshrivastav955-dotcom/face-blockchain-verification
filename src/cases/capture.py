"""
Keep a copy of the page before it disappears.

A timestamp proves when some bytes existed. It says nothing about where they came from, so the bytes have to
be worth something: not a screenshot, which anyone can draw, but the server's own answers, headers and all,
in the format web archives use (WARC, ISO 28500). Any archive tool can open the file and replay the page.

Two honest limits, both written into the record:

* The copy was made by the person who complains. HTTPS proves the site to the browser, not to a third party
  afterwards. That is why the Internet Archive can be asked for a second, independent copy.
* A page that is drawn by scripts, or shown only to signed-in visitors, comes back mostly empty. The picture
  that was measured is stored either way.
"""

from __future__ import annotations

import gzip
import hashlib
import html
import re
import time
import uuid
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urljoin, urlsplit

from .. import __version__
from ..evidence.hashing import sha256_bytes
from ..evidence.record import utc_now
from ..vision.preprocess import DownloadError, guarded_hops

__all__ = ["PageCopy", "ask_internet_archive", "copy_page", "warc_file"]

MAX_PAGE_BYTES = 10 * 1024 * 1024
PAGE_SECONDS = 40
ARCHIVE_SECONDS = 150
HEADERS = {
    "User-Agent": f"Mozilla/5.0 (compatible; FaceProof/{__version__})",
    "Accept": "text/html,application/xhtml+xml,*/*;q=0.5",
    "Accept-Encoding": "identity",  # store what a reader can read without unpacking it
}
_ARCHIVED = re.compile(r"^https?://web\.archive\.org/web/(\d{14})[a-z_]*/.+")


@dataclass
class Exchange:
    """One request and the server's answer to it, as they went over the wire."""

    url: str
    at: str
    status: int
    reason: str
    headers: list[tuple[str, str]]
    body: bytes = field(repr=False)


@dataclass
class PageCopy:
    """What was kept of one page. ``warc`` is the file; everything else describes it."""

    state: str  # saved, or failed
    warc: bytes = field(repr=False)
    captured_at: str
    final_url: str = ""
    status: int = 0
    title: str = ""
    page_sha256: str = ""
    names_the_image: bool = False
    problem: str = ""

    def to_json(self, archive: dict[str, str] | None = None) -> dict[str, Any]:
        """The part that is sealed into the record. It pins the WARC file by its hash."""
        return {
            "state": self.state,
            "captured_at": self.captured_at,
            "format": "WARC/1.1, gzip",
            "file_sha256": sha256_bytes(self.warc),
            "file_bytes": len(self.warc),
            "final_url": self.final_url,
            "http_status": self.status,
            "title": self.title,
            "page_sha256": self.page_sha256,
            "page_names_the_image": self.names_the_image,
            "problem": self.problem,
            "independent_copy": archive or {"state": "not asked"},
        }


def _from_the_web(url: str, deadline: float) -> Iterator[tuple[str, Any]]:
    from ..vision.netguard import make_guarded_session

    with make_guarded_session() as session:
        yield from guarded_hops(url, session, headers=HEADERS, deadline=deadline, max_redirects=5)


Fetch = Callable[[str, float], Iterator[tuple[str, Any]]]


def copy_page(page_url: str, image_url: str, image: bytes, *, fetch: Fetch = _from_the_web) -> PageCopy:
    """Fetch *page_url* and pack it with the picture that was measured. Never raises for a page that fails.

    *fetch* yields ``(url, response)`` for every redirect and for the page itself.
    """
    started, problem = utc_now(), ""
    exchanges: list[Exchange] = []
    deadline = time.monotonic() + PAGE_SECONDS
    try:
        for url, resp in fetch(page_url, deadline):
            exchanges.append(_exchange(url, resp, deadline))
    except DownloadError as exc:
        problem = str(exc)
    last = exchanges[-1] if exchanges else None
    if last is not None and not problem and last.status != 200:
        problem = f"the site answered HTTP {last.status}"
    text = _text(last) if last else ""
    return PageCopy(
        state="failed" if problem else "saved",
        warc=warc_file(exchanges, image_url, image, started),
        captured_at=started,
        final_url=last.url if last else "",
        status=last.status if last else 0,
        title=_title(text),
        page_sha256=sha256_bytes(last.body) if last else "",
        names_the_image=_names(text, last.url if last else page_url, image_url),
        problem=problem[:200],
    )


def _exchange(url: str, resp: Any, deadline: float) -> Exchange:
    body = bytearray()
    for chunk in resp.iter_content(64 * 1024):
        body += chunk
        if len(body) > MAX_PAGE_BYTES:
            raise DownloadError(f"the page is larger than {MAX_PAGE_BYTES // 2**20} MiB")
        if time.monotonic() > deadline:
            raise DownloadError("the page took too long")
    raw: Any = getattr(getattr(resp, "raw", None), "headers", None)
    pairs = list(raw.iteritems()) if hasattr(raw, "iteritems") else list(resp.headers.items())
    return Exchange(url, utc_now(), int(resp.status_code), str(getattr(resp, "reason", "") or ""), pairs, bytes(body))


def _text(exchange: Exchange) -> str:
    kind = next((v for k, v in exchange.headers if k.lower() == "content-type"), "")
    if "html" not in kind.lower():
        return ""
    charset = re.search(r"charset=[\"']?([\w-]+)", kind, re.I)
    try:
        return exchange.body.decode(charset.group(1) if charset else "utf-8", "replace")
    except LookupError:
        return exchange.body.decode("utf-8", "replace")


def _title(text: str) -> str:
    found = re.search(r"<title[^>]*>(.*?)</title>", text, re.I | re.S)
    return " ".join(html.unescape(found.group(1)).split())[:200] if found else ""


def _names(text: str, page_url: str, image_url: str) -> bool:
    """The page's own HTML refers to the picture that was measured. Many sites add pictures with scripts."""
    if not text or not image_url:
        return False
    readable = html.unescape(text).replace("\\/", "/")
    if image_url in readable:
        return True
    wanted = urlsplit(image_url)
    for value in re.findall(r"""(?:src|href|content|poster|data-[\w-]+)\s*=\s*["']([^"'\s>]+)""", readable, re.I):
        try:
            found = urlsplit(urljoin(page_url, value))
        except ValueError:
            continue
        if (found.hostname, found.path) == (wanted.hostname, wanted.path) and len(found.path) > 1:
            return True
    return False


# -- WARC -------------------------------------------------------------------------------------------------


def warc_file(exchanges: Iterable[Exchange], image_url: str, image: bytes, at: str) -> bytes:
    """The exchanges and the measured picture as one WARC 1.1 file, each record its own gzip member."""
    software = f"software: FaceProof/{__version__}\r\nformat: WARC File Format 1.1\r\n"
    records = [_record("warcinfo", "", at, "application/warc-fields", software.encode())]
    for e in exchanges:
        parts = urlsplit(e.url)
        target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        ask = "".join(f"{k}: {v}\r\n" for k, v in {"Host": parts.netloc, **HEADERS}.items())
        request = f"GET {target} HTTP/1.1\r\n{ask}\r\n".encode("utf-8", "replace")
        # The body is stored in one piece, so the header that describes how it was cut up for sending is renamed.
        answer = "".join(
            f"{'X-Archive-Orig-Transfer-Encoding' if k.lower() == 'transfer-encoding' else k}: {v}\r\n"
            for k, v in e.headers
        )
        response = f"HTTP/1.1 {e.status} {e.reason}\r\n{answer}\r\n".encode("utf-8", "replace") + e.body
        records.append(_record("request", e.url, e.at, "application/http;msgtype=request", request))
        records.append(_record("response", e.url, e.at, "application/http;msgtype=response", response, payload=e.body))
    if image:
        records.append(_record("resource", image_url, at, _mime(image), image, payload=image))
    return b"".join(gzip.compress(r, mtime=0) for r in records)


def _record(kind: str, url: str, at: str, mime: str, block: bytes, *, payload: bytes | None = None) -> bytes:
    head = [
        "WARC/1.1",
        f"WARC-Type: {kind}",
        f"WARC-Record-ID: <urn:uuid:{uuid.uuid4()}>",
        f"WARC-Date: {at}",
        *([f"WARC-Target-URI: {url}"] if url else []),
        f"WARC-Block-Digest: sha256:{hashlib.sha256(block).hexdigest()}",
        *([f"WARC-Payload-Digest: sha256:{hashlib.sha256(payload).hexdigest()}"] if payload is not None else []),
        f"Content-Type: {mime}",
        f"Content-Length: {len(block)}",
    ]
    return "\r\n".join(head).encode("utf-8") + b"\r\n\r\n" + block + b"\r\n\r\n"


def _mime(data: bytes) -> str:
    known = ((b"\xff\xd8", "image/jpeg"), (b"\x89PNG", "image/png"), (b"GIF8", "image/gif"), (b"RIFF", "image/webp"))
    return next((mime for magic, mime in known if data.startswith(magic)), "application/octet-stream")


# -- a second pair of eyes ----------------------------------------------------------------------------------


def ask_internet_archive(page_url: str, *, session: Any = None) -> dict[str, str]:
    """Ask the Internet Archive to save the page now. The only step whose result does not depend on trusting us.

    It publishes the address and a public copy of the page, so it runs only when the person asked for it.
    """
    owned = session is None
    if owned:
        from ..vision.netguard import make_guarded_session

        session = make_guarded_session()
    try:
        # The guarded session checks the address of every connection, redirects included.
        ask = f"https://web.archive.org/save/{page_url}"
        with session.get(ask, headers=HEADERS, timeout=ARCHIVE_SECONDS, stream=True) as resp:
            places = (str(resp.url), "https://web.archive.org" + str(resp.headers.get("Content-Location") or ""))
            status = resp.status_code
        host = urlsplit(page_url).hostname or page_url
        found = next((m for m in map(_ARCHIVED.match, places) if m and host in m.group(0)), None)
        if found is None:
            return {"state": "failed", "reason": f"the Internet Archive answered HTTP {status} without a copy"}
        at = datetime.strptime(found.group(1), "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
        return {"state": "saved", "url": found.group(0), "archived_at": at.strftime("%Y-%m-%dT%H:%M:%SZ")}
    except Exception as exc:  # noqa: BLE001 - the finding is kept without it
        return {"state": "failed", "reason": f"the Internet Archive could not be reached ({type(exc).__name__})"}
    finally:
        if owned:
            session.close()
