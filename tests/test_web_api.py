"""The local web server itself: what it refuses, what it hides and what it tells the page about this computer."""

from __future__ import annotations

import io
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
pytest.importorskip("multipart")

from fastapi.testclient import TestClient  # noqa: E402

from src.config import Settings  # noqa: E402
from src.web import uploads  # noqa: E402
from src.web.app import create_app  # noqa: E402

DATA = Path(__file__).resolve().parent / "data"
QUERY = (DATA / "query.png").read_bytes()
SECRETS = {
    "serpapi_key": "SERPSECRET123456",
    "tineye_api_key": "TINEYESECRET98765",
    "private_key": "0x" + "ab" * 32,
}


def make_settings(tmp_path: Path) -> Settings:
    s = Settings()
    s.root = tmp_path / "project"
    s.root.mkdir()
    s.chain_name = "test-chain"
    for key, value in SECRETS.items():
        setattr(s, key, value)
    return s


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(make_settings(tmp_path))) as c:
        yield c


def upload(client, data=QUERY, path="/api/library", field="image", **kwargs):
    return client.post(path, files={field: ("p.png", io.BytesIO(data), "image/png")}, **kwargs)


def test_health_reports_state_without_secrets(client):
    body = client.get("/api/health")
    assert body.status_code == 200
    for secret in SECRETS.values():
        assert secret not in body.text and secret not in client.get("/api/settings").text
    data = body.json()
    assert data["search"]["ready"] == {"serpapi_lens": True, "tineye": True}
    assert data["can_quit"] is False and data["packaged"] is False and data["engines"] == []


def test_without_face_models_the_desk_says_how_to_get_them(client):
    r = upload(client, path="/api/cases", field="photo")
    assert r.status_code == 503 and "face models are not installed" in r.json()["detail"]


def test_unexpected_host_header_is_rejected(client):
    assert client.get("/api/health", headers={"Host": "evil.example.com"}).status_code == 400


def test_cross_origin_post_is_rejected_but_local_origin_is_fine(client):
    assert upload(client, headers={"Origin": "https://evil.example.com"}).status_code == 403
    assert upload(client, headers={"Origin": "null"}).status_code == 403
    assert upload(client, headers={"Origin": "http://localhost:5173"}).status_code == 201


def test_security_headers(client):
    headers = client.get("/api/health").headers
    assert headers["x-content-type-options"] == "nosniff" and headers["cache-control"] == "no-store"
    policy = headers["content-security-policy"]
    # The browser is told to load nothing from elsewhere.
    assert "default-src 'self'" in policy and "frame-ancestors 'none'" in policy and "http" not in policy


def test_uploads_are_real_images_of_a_sane_size(client, monkeypatch):
    assert upload(client, data=b"").status_code == 422
    assert upload(client, data=b"not an image at all").status_code == 422
    monkeypatch.setattr(uploads, "MAX_UPLOAD_BYTES", 1000)
    assert upload(client).status_code == 413


def test_no_route_takes_an_address_to_fetch(client):
    """A local server that opens whatever address it is handed is a door into the network it runs in."""
    schema = client.app.openapi()
    names = {p["name"] for path in schema["paths"].values() for op in path.values() for p in op.get("parameters", [])}
    names |= {field for body in schema["components"]["schemas"].values() for field in body.get("properties", {})}
    assert {"case_id", "photo", "provider", "may_search", "everywhere"} <= names
    assert not [n for n in names if "url" in n or "address" in n or "path" in n]


def test_the_api_describes_itself_to_nobody(client):
    assert [client.get(p).status_code for p in ("/docs", "/openapi.json", "/redoc")] == [404] * 3


def test_internal_errors_do_not_leak_details(tmp_path, monkeypatch):
    app = create_app(make_settings(tmp_path))
    monkeypatch.setattr(app.state.cases, "get", lambda _id: (_ for _ in ()).throw(RuntimeError("secret path C:/x")))
    with TestClient(app, raise_server_exceptions=False) as client:
        r = client.get(f"/api/cases/{'a' * 32}")
    assert r.status_code == 500 and "secret path" not in r.text


def test_a_search_key_can_be_stored_and_forgotten_but_never_read(tmp_path, monkeypatch):
    from src.config import load_settings

    for name in ("SERPAPI_KEY", "PROJECT_DIR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FACEPROOF_DATA_DIR", str(tmp_path / "home"))
    empty = tmp_path / "empty.env"
    empty.write_text("", encoding="utf-8")
    key = "k3y" * 12
    with TestClient(create_app(load_settings(empty))) as client:
        ready = lambda: client.get("/api/health").json()["search"]["ready"]["serpapi_lens"]  # noqa: E731
        assert ready() is False
        assert client.post("/api/search-key", data={"key": "two words"}).status_code == 400
        assert client.post("/api/search-key", data={"key": key}).json() == {"ready": True} and ready() is True
        assert key not in client.get("/api/settings").text + client.get("/api/health").text
        assert load_settings(empty).serpapi_key == key  # the next start still has it
        client.post("/api/search-key", data={"key": ""})
        assert ready() is False and load_settings(empty).serpapi_key == ""
