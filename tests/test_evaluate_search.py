"""The counting behind BENCHMARKS.md B13, on two made-up answers."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from src.search import Quest

spec = importlib.util.spec_from_file_location(
    "evaluate_search", Path(__file__).resolve().parent.parent / "scripts" / "evaluate_search.py"
)
evaluate_search = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evaluate_search)


def answer(*pages):
    return {"images_results": [{"link": p, "title": "x", "thumbnail": "https://t.example/1"} for p in pages]}


def saved(quest):
    """Answers as the first run writes them: the photo alone finds a and b, the name b and c, the platforms nothing."""
    questions = evaluate_search.SerpApiLensProvider("k").questions(quest)
    found = [answer("https://a.example/1", "https://b.example/2?utm_source=x"), {}, {}]
    found.append(answer("https://www.b.example/2", "https://c.example/3"))
    return {"searches": [{"question": q, "answer": found[i] if i < 4 else {}} for i, q in enumerate(questions)]}


def test_saved_answers_are_read_without_asking_anybody(tmp_path, monkeypatch):
    import requests

    monkeypatch.setattr(requests, "request", lambda *a, **k: 1 / 0)
    monkeypatch.setattr(requests.Session, "request", lambda *a, **k: 1 / 0)
    quest = Quest(name="Grace Hopper", platforms=True)
    result = evaluate_search.Saved(saved(quest)).search(tmp_path / "photo.jpg", max_results=50, quest=quest)
    assert [c.page_url for c in result.candidates] == [
        "https://a.example/1",
        "https://www.b.example/2",
        "https://c.example/3",
    ]


def test_the_counts_name_nobody_but_the_person_and_hold_no_address():
    def page(url, title="", outcome="same_face", picture=1, copy=False):
        return {
            "page_url": url,
            "name": title,
            "outcome": outcome,
            "picture": picture,
            "same_photo": copy,
            "standing": "strong" if outcome == "same_face" else "none",
            "platform": "Other websites",
        }

    pages = [
        page("https://a.example/1", copy=True),
        page("https://b.example/2", "HOPPER, Grace"),
        page("https://c.example/3", "Grace Hopper", outcome="different_face", picture=0),
    ]
    answers = saved(Quest(name="Grace Hopper", platforms=True))
    counts = evaluate_search.count({"exhibits": pages, "lines": {}}, answers, "Grace Hopper")
    assert (counts["pages"], counts["matches"], counts["copies_of_the_photo"]) == (3, 2, 1)
    assert counts["different_pictures"] == 1
    assert counts["named_in_title_or_address"] == {
        "matches": 1,
        "pictures_with_such_a_page": 1,
        "matches_with_those_pictures": 2,
    }
    first, by_name = counts["questions"][0], counts["questions"][3]
    assert (first["pages"], first["with_the_face"], first["found_by_no_other"]) == (2, 2, 1)
    assert (by_name["pages"], by_name["with_the_face"], by_name["found_by_no_other"]) == (2, 1, 0)
    assert "example" not in str(counts)
