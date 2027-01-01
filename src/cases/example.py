"""
The built-in example: Grace Hopper, five pictures made from her portrait, one of somebody else, one of coffee.

It runs the real engine, the real decision rule and the real sealing, on pictures that come with the program.
Only the two things that would reach the internet are replaced: the search, and the pages. Every record made
from it says so, and no other photograph can be put through it.
"""

from __future__ import annotations

import html
import json
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from ..evidence.record import utc_now
from ..search import ANYTHING, Candidate, Quest, ReverseSearchProvider, SearchResult

__all__ = ["ExampleProvider", "SUBJECT", "example_page", "subject_photo"]

FOLDER = Path(__file__).resolve().parent / "example"
SUBJECT = "Grace Hopper"


def subject_photo() -> bytes:
    return (FOLDER / "subject.jpg").read_bytes()


def _pages() -> list[dict[str, str]]:
    return json.loads((FOLDER / "pages.json").read_text(encoding="utf-8"))


class ExampleProvider(ReverseSearchProvider):
    """Returns the pictures that ship with the program. No photograph is looked at and nothing is sent."""

    name = "example"
    is_offline_stub = True

    def search(
        self, image_path: Path, *, image_url: str = "", max_results: int = 25, quest: Quest = ANYTHING
    ) -> SearchResult:
        pages = _pages()
        return SearchResult(
            provider=self.name,
            endpoint="built in",
            searched_at=utc_now(),
            candidates=[
                Candidate(p["page_url"], str(FOLDER / p["image"]), p["title"], "example.com", position=i)
                for i, p in enumerate(pages, start=1)
            ],
            raw_response=pages,
        )


def example_page(url: str, _deadline: float) -> Iterator[tuple[str, Any]]:
    """Stands in for the web: serves the example's pages from memory, so the page copy can be made for real."""
    page = next((p for p in _pages() if p["page_url"] == url), None)
    title = html.escape(page["title"]) if page else "Not found"
    picture = f'<img src="{html.escape(page["image"])}" alt="">' if page else ""
    body = (
        f"<!doctype html><html><head><title>{title}</title></head><body><h1>{title}</h1>{picture}"
        "<p>A page of the FaceProof example. It was never on the internet.</p></body></html>\n"
    ).encode()
    headers = {"Content-Type": "text/html; charset=utf-8", "Content-Length": str(len(body))}
    status, reason = (200, "OK") if page else (404, "Not Found")
    yield url, SimpleNamespace(status_code=status, reason=reason, headers=headers, iter_content=lambda _size: [body])
