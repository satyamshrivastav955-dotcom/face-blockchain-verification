"""
Google, through SerpApi: Lens for the picture, and Google Images for a name.

SerpApi has a documented API, so nothing is scraped here and the raw answers can be kept as evidence. One search
by a person is several questions to Google, because no single one has every page:

* Lens, *exact matches*: pages that show this very picture;
* Lens, *visual matches*: pictures that look like it;
* for a famous person, the same with the name added, Google Images for the name, and Google Images for the name
  on each big platform.

The photograph goes to SerpApi's own upload address, and what comes back is an id that expires after ten minutes.
It is never put on a public website.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from ..platforms import SEARCHED_BY_NAME
from ..record import utc_now
from .base import ANYTHING, Candidate, Quest, ReverseSearchProvider, SearchError, SearchResult, in_turn, page_key

ENDPOINT = "https://serpapi.com/search.json"
UPLOAD = "https://serpapi.com/image"

# SerpApi has changed which key holds the matches over time, and one answer can carry several blocks.
# Reading all of them in a fixed order is more durable than betting on one name.
_RESULT_KEYS = (
    "exact_matches",
    "visual_matches",
    "images_results",
    "image_results",
    "image_sources",
)
_NOTHING = "returned any results"  # how SerpApi words an empty answer: as an error, although nothing went wrong


class SerpApiLensProvider(ReverseSearchProvider):
    name = "serpapi_google_lens"

    def __init__(self, api_key: str, *, timeout: int = 60, workers: int = 4) -> None:
        if not api_key:
            raise SearchError(
                "SERPAPI_KEY is not set. Get a key at https://serpapi.com/manage-api-key and put it in .env"
            )
        self.api_key = api_key
        self.timeout = timeout
        self.workers = workers

    def describe(self) -> str:
        return ENDPOINT

    def questions(self, quest: Quest) -> list[dict[str, str]]:
        # A cached answer would not show that a search really ran.
        lens = {"engine": "google_lens", "no_cache": "true"}
        asked = [{**lens, "type": "exact_matches"}, {**lens, "type": "visual_matches"}]
        if quest.name:
            name = quest.name.replace('"', " ").strip()
            images = {"engine": "google_images"}
            asked += [{**lens, "type": "visual_matches", "q": name}, {**images, "q": f'"{name}"'}]
            if quest.platforms:
                asked += [{**images, "q": f'"{name}" site:{p.domains[0]}'} for p in SEARCHED_BY_NAME]
        return asked

    def search(
        self,
        image_path: Path,
        *,
        image_url: str = "",
        max_results: int = 25,
        quest: Quest = ANYTHING,
    ) -> SearchResult:
        picture = {"url": image_url} if image_url else {"image_id": self._upload(Path(image_path))}
        questions = self.questions(quest)

        def ask(question: dict[str, str]) -> tuple[Any, SearchError | None]:
            try:
                return self._ask({**question, **(picture if question["engine"] == "google_lens" else {})}), None
            except SearchError as exc:
                return None, exc

        with ThreadPoolExecutor(max_workers=self.workers, thread_name_prefix="search") as pool:
            answers = list(pool.map(ask, questions))
        failed = [exc for _data, exc in answers if exc is not None]
        if len(failed) == len(answers):
            raise failed[0]
        found = [self._parse(data) for data, _exc in answers]
        return SearchResult(
            provider=self.name,
            endpoint=ENDPOINT,
            searched_at=utc_now(),
            # Copies first when copies are what is wanted; otherwise every question gets the same share.
            candidates=in_turn([[c for pages in found for c in pages]] if quest.copies_only else found, max_results),
            raw_response={
                "searches": [
                    {"question": q, "answer": data, "problem": str(exc or "")}
                    for q, (data, exc) in zip(questions, answers, strict=True)
                ]
            },
            query_image_url=image_url,
            searches=len(questions),
            problems=[str(exc) for exc in failed],
        )

    def _upload(self, path: Path) -> str:
        try:
            files = {"image": ("photo.jpg", path.read_bytes(), "image/jpeg")}
        except OSError as exc:
            raise SearchError(f"no such image: {path}") from exc
        data = self._send("post", UPLOAD, files=files, data={"api_key": self.api_key})
        image_id = str(data.get("image_id") or "")
        if not image_id:
            raise SearchError("SerpApi took the photo but gave no id for it")
        return image_id

    def _ask(self, question: dict[str, str]) -> dict[str, Any]:
        return self._send("get", ENDPOINT, params={**question, "api_key": self.api_key})

    def _send(self, method: str, address: str, **what: Any) -> dict[str, Any]:
        import requests

        try:
            resp = getattr(requests, method)(address, timeout=self.timeout, **what)
        except Exception as exc:
            # Only the kind of error: its text can hold the address, and the address holds the key.
            raise SearchError(f"SerpApi request failed ({type(exc).__name__}); check connectivity") from exc
        if resp.status_code == 401:
            raise SearchError("SerpApi rejected the key (HTTP 401)")
        if resp.status_code == 429:
            raise SearchError(
                "SerpApi quota exhausted (HTTP 429). Wait for next month's searches, top up the account, or set "
                "SEARCH_PROVIDER to tineye."
            )
        try:
            data = resp.json()
        except ValueError as exc:
            if resp.status_code != 200:
                raise SearchError(f"SerpApi returned HTTP {resp.status_code}: {resp.text[:120]}") from exc
            raise SearchError(f"SerpApi response was not JSON: {resp.text[:120]}") from exc
        problem = str(data.get("error") or "") if isinstance(data, dict) else "unexpected answer"
        if problem and _NOTHING not in problem:
            raise SearchError(f"SerpApi error: {problem}")
        if resp.status_code != 200 and not problem:
            raise SearchError(f"SerpApi returned HTTP {resp.status_code}: {resp.text[:120]}")
        return data

    @staticmethod
    def _parse(data: Any) -> list[Candidate]:
        out: list[Candidate] = []
        seen: set[str] = set()
        if not isinstance(data, dict):
            return out
        for key in _RESULT_KEYS:
            block = data.get(key)
            if not isinstance(block, list):
                continue
            for item in block:
                if not isinstance(item, dict):
                    continue
                page_url = str(item.get("link") or item.get("source_url") or "").strip()
                if not page_url or page_key(page_url) in seen:
                    continue
                seen.add(page_key(page_url))
                out.append(
                    Candidate(
                        page_url=page_url,
                        image_url=str(item.get("image") or item.get("original") or ""),
                        title=str(item.get("title") or ""),
                        source=str(item.get("source") or key),
                        thumbnail=str(item.get("thumbnail") or ""),
                        position=int(item.get("position") or (len(out) + 1)),
                        raw=item,
                    )
                )
        return out
