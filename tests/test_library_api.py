"""The evidence locker over HTTP: what the interface calls, driven through the real app."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
pytest.importorskip("opentimestamps")

from fastapi.testclient import TestClient  # noqa: E402

from src.config import Settings  # noqa: E402
from src.library import LibraryService  # noqa: E402
from src.web.app import create_app  # noqa: E402

from test_library import FakeBitcoin  # noqa: E402

DATA = Path(__file__).resolve().parent / "data"
QUERY = (DATA / "query.png").read_bytes()


@pytest.fixture
def bitcoin():
    return FakeBitcoin()


@pytest.fixture
def client(tmp_path, bitcoin):
    settings = Settings(root=tmp_path, ots_calendars="https://calendar.example")
    library = LibraryService(settings, calendar_factory=bitcoin.calendar, header_fetcher=bitcoin.header)
    with TestClient(create_app(settings, library=library)) as c:
        yield c


def add(client, data=QUERY, name="query.png", **fields):
    return client.post("/api/library", files={"image": (name, io.BytesIO(data), "image/png")}, data=fields)


def test_add_list_open_delete(client):
    created = add(client, note="On the pier")
    assert created.status_code == 201 and created.json()["created"] is True
    record_id = created.json()["record"]["id"]
    assert add(client).json()["created"] is False

    listing = client.get("/api/library").json()
    assert len(listing["items"]) == 1 and listing["counts"] == {"finding": 0, "image": 1}
    assert client.get("/api/library", params={"kind": "finding"}).json()["items"] == []
    assert client.get("/api/library", params={"kind": "x"}).status_code == 422
    assert "record_json" not in listing["items"][0] and listing["items"][0]["signer"]["relation"] == "unsigned"

    page = client.get(f"/api/library/{record_id}").json()
    assert page["note"] == "On the pier" and page["record"]["payload"]["source_image"]["sha256"] == page["sha256"]
    assert page["content_credentials"]["state"] and page["intact"] is True

    assert client.get(f"/api/library/{record_id}/preview.jpg").headers["content-type"] == "image/jpeg"
    assert client.get(f"/api/library/{record_id}/original").content == QUERY
    assert client.delete(f"/api/library/{record_id}").status_code == 200
    assert client.get(f"/api/library/{record_id}").status_code == 404


@pytest.mark.parametrize("bad", ["0" * 32, "nothex", "..%2f..%2flibrary.db", "0" * 33])
def test_unknown_and_malformed_ids_are_404(client, bad):
    for path in ("", "/preview.jpg", "/original", "/record.json", "/proof.zip", "/sheet"):
        assert client.get(f"/api/library/{bad}{path}").status_code == 404
    assert client.get(f"/api/library/{bad}/evidence/page.warc.gz").status_code == 404


def test_sign_timestamp_confirm_and_export(client, bitcoin):
    assert add(client, sign="true").status_code == 400  # no key yet
    settings = client.post("/api/signing-key")
    assert settings.status_code == 201 and settings.json()["signer"]["configured"] is True
    assert "PRIVATE" not in settings.text
    assert client.post("/api/signing-key").status_code == 400

    record_id = add(client, name="घाट.png", sign="true").json()["record"]["id"]
    assert client.get(f"/api/library/{record_id}/timestamp.ots").status_code == 404
    assert client.post(f"/api/library/{record_id}/timestamp").json()["anchor_state"] == "pending"
    assert client.post("/api/library/refresh").json() == {"checked": 1, "confirmed": 0}
    bitcoin.mined = True
    done = client.post(f"/api/library/{record_id}/refresh").json()
    assert done["anchor_state"] == "confirmed" and done["signer"]["relation"] == "you"
    assert client.post(f"/api/library/{record_id}/verify").json()["verdict"] == "verified"

    bundle = client.get(f"/api/library/{record_id}/proof.zip")
    assert bundle.headers["content-disposition"].startswith("attachment")
    with zipfile.ZipFile(io.BytesIO(bundle.content)) as z:
        assert json.loads(z.read("record.json")) == done["record"]
    page = client.get(f"/api/library/{record_id}/sheet")
    assert page.headers["content-security-policy"].startswith("default-src 'none'")


def test_settings_round_trip(client):
    body = client.patch("/api/settings", json={"signer_name": "Asha", "timestamp_new": False}).json()
    assert body["preferences"] == {"signer_name": "Asha", "timestamp_new": False}
    assert body["library"]["counts"] == {"finding": 0, "image": 0} and body["signer"]["configured"] is False
    assert client.patch("/api/settings", json={"signer_name": 5}).status_code == 400


def test_there_is_no_letter_about_your_own_photo(client):
    record_id = add(client).json()["record"]["id"]
    assert client.post(f"/api/library/{record_id}/letter").status_code == 422


def test_changes_from_other_sites_are_refused(client):
    record_id = add(client).json()["record"]["id"]
    evil = {"Origin": "https://evil.example"}
    assert client.delete(f"/api/library/{record_id}", headers=evil).status_code == 403
    assert client.patch("/api/settings", json={"signer_name": "x"}, headers=evil).status_code == 403
    assert client.post("/api/signing-key", headers=evil).status_code == 403
