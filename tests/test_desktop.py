"""What FaceProof.exe adds around the app: one instance, a free port, quitting, and paths in a packaged build."""

from __future__ import annotations

import http.server
import json
import socket
import threading
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("uvicorn")

from fastapi.testclient import TestClient  # noqa: E402

import src.config as config  # noqa: E402
import src.desktop.__main__ as desktop  # noqa: E402
from src.blockchain import client as chain  # noqa: E402
from src.config import Settings, load_settings  # noqa: E402
from src.desktop.instance import Instance, claim_or_find, listen  # noqa: E402
from src.web import app as web  # noqa: E402


class TestOneInstance:
    def test_a_folder_can_be_claimed_once_and_again_after_release(self, tmp_path):
        first = Instance.claim(tmp_path / "new")
        assert first is not None
        assert Instance.claim(tmp_path / "new") is None
        assert (other := Instance.claim(tmp_path / "other")) is not None
        first.release()
        assert (again := Instance.claim(tmp_path / "new")) is not None
        again.release()
        other.release()

    def test_a_second_start_gets_the_address_once_the_first_answers(self, tmp_path):
        class Health(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"version": "x"}')

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Health)
        url = f"http://127.0.0.1:{server.server_port}"
        first = Instance.claim(tmp_path)
        assert claim_or_find(tmp_path, timeout=0) is None  # it holds the folder and has said nothing yet
        first.announce(url)
        threading.Timer(0.3, server.serve_forever).start()
        assert claim_or_find(tmp_path, timeout=10) == url
        server.shutdown()
        server.server_close()
        first.release()

    def test_an_app_that_is_closing_hands_the_folder_over(self, tmp_path):
        first = Instance.claim(tmp_path)
        first.announce("http://127.0.0.1:9")
        first.withdraw()
        threading.Timer(0.3, first.release).start()
        second = claim_or_find(tmp_path, timeout=10)
        assert isinstance(second, Instance)
        second.release()

    def test_the_address_left_by_a_crash_is_not_used(self, tmp_path):
        (tmp_path / "app.json").write_text(json.dumps({"url": "http://127.0.0.1:9", "pid": 1}), encoding="utf-8")
        claimed = claim_or_find(tmp_path, timeout=0)
        assert isinstance(claimed, Instance)
        claimed.release()

    def test_a_second_start_opens_the_page_and_ends(self, tmp_path, monkeypatch):
        opened = []
        monkeypatch.setattr(desktop, "claim_or_find", lambda folder: "http://127.0.0.1:8770")
        monkeypatch.setattr(desktop, "open_page", opened.append)
        monkeypatch.setattr(desktop, "serve", lambda *a, **k: pytest.fail("started a second server"))
        assert desktop.main([]) == 0
        assert opened == ["http://127.0.0.1:8770"]


class TestPort:
    def test_the_usual_port_is_used_when_it_is_free(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        with listen(port) as sock:
            assert sock.getsockname() == ("127.0.0.1", port)

    @pytest.mark.parametrize("address", ["127.0.0.1", "0.0.0.0"])
    def test_a_taken_port_is_skipped(self, address):
        with socket.socket() as other:
            other.bind((address, 0))
            other.listen()
            port = other.getsockname()[1]
            with listen(port) as sock:
                assert sock.getsockname()[0] == "127.0.0.1" and sock.getsockname()[1] != port
            with listen(port, attempts=1) as sock:  # none of the ports tried is free: any other will do
                assert sock.getsockname()[1] != port


class TestQuit:
    def test_the_page_can_stop_the_server_only_when_asked_to_offer_it(self, tmp_path):
        stopped = []
        settings = Settings(root=tmp_path)
        with TestClient(web.create_app(settings, on_quit=lambda: stopped.append(True))) as client:
            assert client.get("/api/health").json()["can_quit"] is True
            assert client.post("/api/quit", headers={"Origin": "https://evil.example"}).status_code == 403
            assert client.get("/api/quit").status_code != 200 and stopped == []
            assert client.post("/api/quit").status_code == 202 and stopped == [True]
        with TestClient(web.create_app(settings)) as client:
            assert client.get("/api/health").json()["can_quit"] is False
            assert client.post("/api/quit").status_code in (404, 405)


class TestPaths:
    def test_a_source_checkout_keeps_its_places(self):
        root = Path(__file__).resolve().parent.parent
        assert config.PACKAGED is False and config.PROJECT_ROOT == root
        assert load_settings(root / "no-such.env").root == root
        assert web.DIST_DIR == root / "web" / "dist" and web.VERIFIER_DIST == root / "web" / "dist-verifier"
        assert chain.CONTRACT_SOURCE == root / "contracts" / "VerificationRegistry.sol"

    def test_the_windows_app_reads_env_and_models_from_the_library_folder(self, tmp_path, monkeypatch):
        folder = tmp_path / "library"
        folder.mkdir()
        (folder / ".env").write_text("TINEYE_API_KEY=from-the-library-folder\n", encoding="utf-8")
        monkeypatch.setattr(config, "PACKAGED", True)
        monkeypatch.setenv("FACEPROOF_DATA_DIR", str(folder))
        monkeypatch.setenv("TINEYE_API_KEY", "")  # restored afterwards, which load_dotenv does not do
        monkeypatch.delenv("TINEYE_API_KEY")
        settings = load_settings()
        assert settings.tineye_api_key == "from-the-library-folder"
        assert settings.data_dir == folder
        assert settings.models_dir == config.PROJECT_ROOT / "models"  # the ones the app came with
        (folder / "models").mkdir()
        (folder / "models" / "mine.onnx").write_bytes(b"model")
        assert settings.models_dir == folder / "models"

    def test_the_container_says_where_its_models_are(self, tmp_path, monkeypatch):
        monkeypatch.setenv("PROJECT_DIR", str(tmp_path))
        monkeypatch.setenv("MODELS_DIR", "")
        assert load_settings(tmp_path / "no.env").models_dir == tmp_path.resolve() / "models"
        monkeypatch.setenv("MODELS_DIR", str(tmp_path / "weights"))
        assert load_settings(tmp_path / "no.env").models_dir == (tmp_path / "weights").resolve()

    def test_missing_parts_are_explained_for_each_way_of_installing(self, monkeypatch):
        assert "pip install web3" in config.not_installed("web3", "pip install web3")
        monkeypatch.setattr(config, "PACKAGED", True)
        text = config.not_installed("web3", "pip install web3")
        assert "not included in the FaceProof Windows app" in text and "pip" not in text

    def test_arcface_is_not_offered_without_its_runtime(self, tmp_path, monkeypatch):
        monkeypatch.setattr(web, "available_engines", lambda _folder: ["arcface-r50"])
        settings = Settings(root=tmp_path)
        with TestClient(web.create_app(settings)) as client:
            assert [e["id"] for e in client.get("/api/health").json()["engines"]] == ["arcface-r50"]
        monkeypatch.setattr(web, "PACKAGED", True)
        with TestClient(web.create_app(settings)) as client:
            assert client.get("/api/health").json()["engines"] == []
