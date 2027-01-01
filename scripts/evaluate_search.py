#!/usr/bin/env python3
"""
One real search for a famous person, counted:

    python scripts/evaluate_search.py photo.jpg "Grace Hopper" --answers output/hopper.json --json out.json

The first run sends the photo and the name to SerpApi, uses 12 of your searches, asks before it does, and writes the
answers to the file given with --answers. Every later run with that file reads it and sends SerpApi nothing. Both open
the pictures on the pages that came back, so the numbers move a little when pages change or disappear.

WHAT IS COUNTED
===============
* How many different pages each of the twelve questions returned, how many of those show the face, and how many of them
  no other question found. That says which questions are worth their price.
* How the faces were judged, on which platforms, and how many different pictures they show.
* A check that does not use the face: how many of the matches have a page whose title or address names the person.

WHAT THIS DOES NOT SHOW
=======================
* How many pages exist. Nobody knows that, so there is no recall here.
* That every match is right. A title can name somebody who is not in the picture, and a picture of the right person can
  have a title in another script. Look at the list (--links) for that.
* Anything about another person. Somebody less photographed has fewer pages and a worse photo.

The answers hold text and addresses from Google, so keep them out of git. The counts hold neither.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.cases import CaseService  # noqa: E402
from src.cases.service import CaseError  # noqa: E402
from src.config import load_settings  # noqa: E402
from src.library import LibraryService  # noqa: E402
from src.search.base import page_key  # noqa: E402
from src.search.serpapi_lens import SerpApiLensProvider  # noqa: E402


class Saved(SerpApiLensProvider):
    """The same provider, with the answers out of a file."""

    def __init__(self, answers: dict[str, Any]) -> None:
        super().__init__("not used")
        self._answers = {json.dumps(s["question"], sort_keys=True): s["answer"] for s in answers["searches"]}

    def _upload(self, path: Path) -> str:
        return "saved"

    def _ask(self, question: dict[str, str]) -> dict[str, Any]:
        question = {k: v for k, v in question.items() if k != "image_id"}
        return self._answers.get(json.dumps(question, sort_keys=True)) or {}


def count(view: dict[str, Any], answers: dict[str, Any], name: str) -> dict[str, Any]:
    """Numbers only: no address, no title and no picture goes into the result."""
    pages = view["exhibits"]
    matches = [e for e in pages if e["outcome"] in ("same_face", "same_photo")]
    found = {page_key(e["page_url"]) for e in matches}
    asked = [{page_key(c.page_url) for c in SerpApiLensProvider._parse(s["answer"])} for s in answers["searches"]]
    questions = []
    for i, search in enumerate(answers["searches"]):
        q = search["question"]
        others: set[str] = set().union(*(a for j, a in enumerate(asked) if j != i))
        questions.append(
            {
                "question": " ".join(
                    [q["engine"], *([q["type"]] if "type" in q else []), *([q["q"]] if "q" in q else [])]
                ),
                "pages": len(asked[i]),
                "with_the_face": len(asked[i] & found),
                "found_by_no_other": len((asked[i] & found) - others),
            }
        )
    surname = name.casefold().split()[-1]
    named = [surname in f"{e['name']} {e['page_url']}".casefold() for e in matches]
    of_picture: dict[int, list[bool]] = defaultdict(list)
    for e, n in zip(matches, named, strict=True):
        of_picture[e["picture"]].append(n)
    return {
        "person": name,
        "pages": len(pages),
        "outcomes": dict(Counter(e["outcome"] for e in pages)),
        "standing": dict(Counter(e["standing"] for e in matches)),
        "lines": view["lines"],
        "matches": len(matches),
        "copies_of_the_photo": sum(e["same_photo"] for e in matches),
        "different_pictures": len(of_picture),
        "platforms": dict(Counter(e["platform"] for e in matches).most_common()),
        "named_in_title_or_address": {
            "matches": sum(named),
            "pictures_with_such_a_page": sum(any(n) for n in of_picture.values()),
            "matches_with_those_pictures": sum(len(n) for n in of_picture.values() if any(n)),
        },
        "questions": questions,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("photo", type=Path)
    parser.add_argument("name", help="the famous person, as Wikidata spells it")
    parser.add_argument("--answers", type=Path, required=True, help="SerpApi's answers: read if there, else written")
    parser.add_argument("--json", type=Path, help="write the counts here")
    parser.add_argument("--links", type=Path, help="write the list of links here, as a spreadsheet")
    parser.add_argument("--yes", action="store_true", help="send the photo and the name without asking")
    args = parser.parse_args()
    settings = load_settings(ROOT / ".env")
    saved = json.loads(args.answers.read_text(encoding="utf-8")) if args.answers.is_file() else None
    if saved is None and not args.yes:
        print(f"This sends the photo and the name {args.name} to SerpApi and uses 12 searches.")
        if input("Type yes to go on: ").strip().lower() != "yes":
            return 1

    with tempfile.TemporaryDirectory() as folder:
        settings.data_path = Path(folder)
        source = (lambda _name: Saved(saved)) if saved else None
        desk = CaseService(settings, LibraryService(settings), provider_factory=source)
        try:
            case = desk.open(args.photo.read_bytes(), args.photo.name)
            desk.name_famous(case, args.name)
            started = time.monotonic()
            run = desk.start_search(case, aim="famous", may_search=True, provider="serpapi")
            while run.running:
                time.sleep(1)
                print(f"\r{run.checked} of {run.total} pages opened", end="", flush=True)
            took = round(time.monotonic() - started)
            print()
            if run.state == "failed" or run.facts is None:
                raise CaseError(run.message or "The search stopped.", 502)
            answers = saved or run.facts.result.raw_response
            if saved is None:
                args.answers.parent.mkdir(parents=True, exist_ok=True)
                args.answers.write_text(json.dumps(answers, ensure_ascii=False, default=str), encoding="utf-8")
            counts = {
                **count(desk.view(case), answers, args.name),
                "engine": desk.about_engine(),
                "seconds": took,
                "searches_asked_now": 0 if saved else run.facts.result.searches,
            }
            if args.links:
                args.links.write_text(desk.links(case), encoding="utf-8-sig")
        except CaseError as exc:
            print(exc, file=sys.stderr)
            return 1
        finally:
            desk.shutdown()
    text = json.dumps(counts, indent=2, ensure_ascii=False)
    print(text)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(text + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
