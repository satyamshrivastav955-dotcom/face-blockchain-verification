"""The takedown letter and the printable sheet: they may ask for a lot, but claim only what the record holds."""

from __future__ import annotations

import pytest

pytest.importorskip("opentimestamps")

from src.library.report import KINDS, finding_sheet, strength, takedown_letter, where_to_send  # noqa: E402

UNSIGNED = {"relation": "unsigned", "name": "", "public_key": "", "key_id": ""}


def row(**changes):
    return {
        "title": "A page",
        "record_hash": "0x" + "ab" * 32,
        "anchor_state": "none",
        "anchor_note": "",
        "block_height": None,
        "block_time": None,
        "submitted_at": None,
        **changes,
    }


CONFIRMED = {"anchor_state": "confirmed", "block_height": 921_334, "block_time": 1_760_000_000}


def record(*, standing="strong", faces=12, archive="not asked", page="saved", test=False, **match):
    payload = {
        "created_at": "2026-12-28T10:00:00Z",
        "source_image": {"sha256": "11" * 32},
        "face": {"engine": "onnx-arcface-r50"},
        "subject": {"live_check": "passed"},
        "match": {
            "matched_url": "https://fake.example/profile",
            "matched_domain": "fake.example",
            "matched_image_url": "https://cdn.fake.example/p.jpg",
            "matched_image_sha256": "22" * 32,
            "face_similarity": "0.7123",
            "evidence_type": "face_match",
            "image_derivative_check_passed": False,
            "decision": {"standing": standing, "faces_compared": faces, "strong_line": "0.2500"},
            **match,
        },
        "page_copy": {
            "state": page,
            "problem": "" if page == "saved" else "the site answered HTTP 403",
            "captured_at": "2026-12-28T10:01:00Z",
            "file_sha256": "33" * 32,
            "independent_copy": {"state": archive, "url": "https://web.archive.org/web/20261228100200/x"},
        },
    }
    if test:
        payload["test_mode"] = {"built_in_example": True}
    return {"payload": payload}


@pytest.mark.parametrize("kind", KINDS)
def test_every_letter_names_the_page_and_the_measurement(kind):
    letter = takedown_letter(row(), record(), kind=kind, name=" Asha R ", contact="asha@mail.example")
    body = letter["body"]
    for needed in ("https://fake.example/profile", "https://cdn.fake.example/p.jpg", "0.7123", "33" * 32, "ab" * 32):
        assert needed in body
    assert body.endswith("Asha R\nasha@mail.example") and "fake.example" in letter["subject"]
    assert ("penalty of perjury" in body) is (kind == "photo")
    assert ("Article 17" in body) is (kind == "face")


def test_a_blank_name_is_left_for_the_person_to_fill_in():
    assert takedown_letter(row(), record(), kind="face")["body"].endswith("[your name]\n[how to reach you]")


@pytest.mark.parametrize(
    ("state", "says", "never"),
    [
        ({}, "", "Bitcoin"),
        ({"anchor_state": "pending", "submitted_at": 1_760_000_000}, "not confirmed yet", "Bitcoin block 9"),
        ({"anchor_state": "failed", "anchor_note": "x"}, "", "Bitcoin"),
        (CONFIRMED, "Bitcoin block 921334", "not confirmed"),
    ],
)
def test_time_is_claimed_only_when_it_is_proven(state, says, never):
    body = takedown_letter(row(**state), record(), kind="impersonation")["body"]
    assert says in body and never not in body


def test_a_possible_match_is_never_sold_as_a_strong_one():
    weak = record(standing="possible", faces=800, face_similarity="0.2712")
    body = takedown_letter(row(), weak, kind="impersonation")["body"]
    assert "can be a stranger by chance" in body and "800 faces were compared" in body
    page = finding_sheet(row(), weak, UNSIGNED, None)
    assert "Possible match" in page and "Strong match" not in page
    assert strength(record(faces=1)["payload"]["match"]).count("One face was compared") == 1
    copy = record(standing="none", evidence_type="image_derivative")
    assert "copy of the photo on file" in strength(copy["payload"]["match"])


def test_what_was_not_saved_is_not_claimed():
    failed = record(page="failed")
    assert "I have kept the picture itself" in takedown_letter(row(), failed, kind="face")["body"]
    assert "could not be saved: the site answered HTTP 403" in finding_sheet(row(), failed, UNSIGNED, None)


def test_the_archive_is_named_only_when_it_answered():
    link = "https://web.archive.org/web/20261228100200/x"
    assert link in takedown_letter(row(), record(archive="saved"), kind="face")["body"]
    assert link not in takedown_letter(row(), record(archive="failed"), kind="face")["body"]
    assert "Archive's copy was not." in finding_sheet(row(), record(archive="saved"), UNSIGNED, None)


def test_an_earlier_record_of_the_photo_is_mentioned_once_it_is_in_a_block():
    body = lambda own: takedown_letter(row(), record(), kind="photo", own_record=own)["body"]  # noqa: E731
    assert "I put my original photograph on record before: existed by 9 October 2025" in body(row(**CONFIRMED))
    assert "on record before" not in body(row())


def test_text_from_a_page_cannot_become_part_of_the_sheet():
    nasty = '"><script>alert(1)</script>'
    page = finding_sheet(
        row(title=nasty),
        record(matched_url=nasty, matched_domain=nasty, matched_image_url=nasty, face_similarity=nasty),
        UNSIGNED,
        None,
    )
    assert "<script" not in page and "&lt;script&gt;" in page


def test_the_example_is_labelled_everywhere():
    assert takedown_letter(row(), record(test=True), kind="face")["test_only"] is True
    assert "built-in example" in finding_sheet(row(), record(test=True), UNSIGNED, None)


@pytest.mark.parametrize(
    ("domain", "name", "mail"),
    [
        ("www.instagram.com", "Instagram", ""),
        ("notinstagram.com", "notinstagram.com", "abuse@notinstagram.com"),
        ("instagram.com.evil.example", "instagram.com.evil.example", "abuse@instagram.com.evil.example"),
    ],
)
def test_where_it_goes(domain, name, mail):
    to = where_to_send(domain)
    assert (to["name"], to["email"]) == (name, mail)


def test_unknown_reasons_are_refused():
    with pytest.raises(ValueError):
        takedown_letter(row(), record(), kind="revenge")
