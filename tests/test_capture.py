"""The page copy: a real WARC of what the server said, and an honest note when it said nothing useful."""

from __future__ import annotations

import gzip
import hashlib
import re
from types import SimpleNamespace

import pytest

from src.cases import capture
from src.cases.capture import ask_internet_archive, copy_page
from src.evidence.hashing import canonicalize, sha256_bytes
from src.vision.preprocess import DownloadError

PAGE = "https://pages.example.org/a?b=1"
IMAGE_URL = "https://cdn.example.org/img/portrait-1.jpg"
IMAGE = b"\xff\xd8 not really a jpeg \x00\xff"


def answer(status=200, body=b"", headers=None, reason="OK"):
    return SimpleNamespace(
        status_code=status, reason=reason, headers=headers or {}, iter_content=lambda size: iter([body])
    )


def serve(*hops):
    def fetch(_url, _deadline):
        yield from hops

    return fetch


def html(body, **headers):
    return answer(200, body, {"Content-Type": "text/html; charset=utf-8", **headers})


def records(warc: bytes):
    """A deliberately independent reader: headers, then exactly Content-Length bytes, then two line breaks."""
    data, out = gzip.decompress(warc), []
    while data:
        head, _, rest = data.partition(b"\r\n\r\n")
        version, *lines = head.decode().split("\r\n")
        assert version == "WARC/1.1"
        fields = dict(line.split(": ", 1) for line in lines)
        size = int(fields["Content-Length"])
        assert rest[size : size + 4] == b"\r\n\r\n"
        out.append((fields, rest[:size]))
        data = rest[size + 4 :]
    return out


def test_the_file_is_a_complete_web_archive():
    body = b"<title> Someone &amp; me </title><img src='/img/portrait-1.jpg'>"
    hop = answer(302, b"moved", {"Location": PAGE}, "Found")
    copy = copy_page(PAGE, IMAGE_URL, IMAGE, fetch=serve(("https://sho.rt/x", hop), (PAGE, html(body))))
    kinds = [(f["WARC-Type"], f.get("WARC-Target-URI")) for f, _ in records(copy.warc)]
    assert kinds == [
        ("warcinfo", None),
        ("request", "https://sho.rt/x"),
        ("response", "https://sho.rt/x"),
        ("request", PAGE),
        ("response", PAGE),
        ("resource", IMAGE_URL),
    ]
    for fields, block in records(copy.warc):
        assert fields["WARC-Block-Digest"] == f"sha256:{hashlib.sha256(block).hexdigest()}"
    response = records(copy.warc)[4][1]
    assert response.startswith(b"HTTP/1.1 200 OK\r\n") and response.endswith(b"\r\n\r\n" + body)
    assert records(copy.warc)[3][1].startswith(b"GET /a?b=1 HTTP/1.1\r\nHost: pages.example.org\r\n")
    assert records(copy.warc)[5][1] == IMAGE
    assert (copy.state, copy.final_url, copy.title) == ("saved", PAGE, "Someone & me")


def test_each_record_can_be_opened_on_its_own():
    copy = copy_page(PAGE, IMAGE_URL, IMAGE, fetch=serve((PAGE, html(b"hi"))))
    assert copy.warc.count(b"\x1f\x8b\x08") >= 4


def test_what_is_sealed_pins_the_file_and_has_no_floats():
    copy = copy_page(PAGE, IMAGE_URL, IMAGE, fetch=serve((PAGE, html(b"hi"))))
    sealed = copy.to_json()
    canonicalize(sealed)
    assert sealed["file_sha256"] == sha256_bytes(copy.warc) and sealed["file_bytes"] == len(copy.warc)
    assert sealed["independent_copy"] == {"state": "not asked"}


@pytest.mark.parametrize(
    ("page", "named"),
    [
        (f'<img src="{IMAGE_URL}">', True),
        (f'<img src="{IMAGE_URL}?w=300">', True),
        ('<script>{"u":"https:\\/\\/cdn.example.org\\/img\\/portrait-1.jpg"}</script>', True),
        ('<img src="//cdn.example.org/img/portrait-1.jpg">', True),
        ('<img src="/img/portrait-1.jpg">', False),  # the same path on another host is another picture
        ("<div id=app></div>", False),
    ],
)
def test_does_the_page_name_the_picture(page, named):
    assert copy_page(PAGE, IMAGE_URL, IMAGE, fetch=serve((PAGE, html(page.encode())))).names_the_image is named


def test_a_wall_is_saved_and_called_a_wall():
    copy = copy_page(PAGE, IMAGE_URL, IMAGE, fetch=serve((PAGE, answer(403, b"sign in", reason="Forbidden"))))
    assert copy.state == "failed" and copy.problem == "the site answered HTTP 403"
    assert b"sign in" in gzip.decompress(copy.warc)


def test_an_unreachable_or_endless_page_leaves_the_picture(monkeypatch):
    def broken(_url, _deadline):
        raise DownloadError("refused URL: private address")
        yield

    copy = copy_page(PAGE, IMAGE_URL, IMAGE, fetch=broken)
    assert copy.state == "failed" and "private address" in copy.problem
    assert [f["WARC-Type"] for f, _ in records(copy.warc)] == ["warcinfo", "resource"]
    monkeypatch.setattr(capture, "MAX_PAGE_BYTES", 10)
    big = copy_page(PAGE, IMAGE_URL, IMAGE, fetch=serve((PAGE, html(b"x" * 11))))
    assert big.state == "failed" and "larger" in big.problem


def test_the_guard_refuses_private_addresses():
    """No fake here: the real fetcher, stopped before it connects."""
    copy = copy_page("http://127.0.0.1:8765/api/health", "", b"")
    assert copy.state == "failed" and "refused" in copy.problem


class Session:
    def __init__(self, url="", status=200, headers=None, error=None):
        self.url, self.status, self.headers, self.error, self.asked = url, status, headers or {}, error, []

    def get(self, url, **_kwargs):
        self.asked.append(url)
        if self.error:
            raise self.error
        from contextlib import nullcontext

        return nullcontext(SimpleNamespace(url=self.url, status_code=self.status, headers=self.headers))


@pytest.mark.parametrize(
    "session",
    [
        Session(f"https://web.archive.org/web/20261228101112/{PAGE}"),
        Session("https://web.archive.org/save/x", headers={"Content-Location": f"/web/20261228101112/{PAGE}"}),
    ],
)
def test_the_independent_copy(session):
    out = ask_internet_archive(PAGE, session=session)
    assert out["state"] == "saved" and out["archived_at"] == "2026-12-28T10:11:12Z"
    assert re.match(r"https://web\.archive\.org/web/\d{14}/", out["url"])
    assert session.asked == [f"https://web.archive.org/save/{PAGE}"]


@pytest.mark.parametrize(
    "session",
    [
        Session("https://web.archive.org/save/x", status=429),
        Session("https://web.archive.org/web/20261228101112/https://other.example/"),
        Session(error=OSError("no route")),
    ],
)
def test_no_copy_is_reported_as_no_copy(session):
    assert ask_internet_archive(PAGE, session=session)["state"] == "failed"
