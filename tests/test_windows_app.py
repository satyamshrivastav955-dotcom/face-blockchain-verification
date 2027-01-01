"""
Smoke test of the built Windows app: what a person does with it, against the real .exe.

Skipped until ``python scripts/build_app.py`` has made dist/FaceProof (or FACEPROOF_APP names another
FaceProof.exe). The app runs on a temporary library, without Python, conda or this repository on its PATH.
Calendars and the block explorer are a small server in this process, so nothing leaves the computer.
"""

from __future__ import annotations

import io
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import requests

pytest.importorskip("opentimestamps")

from src import __version__  # noqa: E402
from src.config import Settings  # noqa: E402
from src.library import LibraryService  # noqa: E402

from test_library import FakeBitcoin, png, scene  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
EXE = Path(os.environ.get("FACEPROOF_APP") or ROOT / "dist" / "FaceProof" / "FaceProof.exe")

pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or not EXE.is_file(), reason="build the Windows app first (python scripts/build_app.py)"
)


class BitcoinServer(FakeBitcoin):
    """The simulated calendar and explorer behind the HTTP interfaces that the packaged app speaks."""

    def __init__(self) -> None:
        super().__init__()
        chain = self

        class Handler(BaseHTTPRequestHandler):
            def reply(self, body: bytes) -> None:
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def timestamp(self, stamp) -> None:
                from opentimestamps.core.serialize import BytesSerializationContext

                context = BytesSerializationContext()
                stamp.serialize(context)
                self.reply(context.getbytes())

            def do_POST(self) -> None:  # /digest
                digest = self.rfile.read(int(self.headers["Content-Length"]))
                self.timestamp(chain.calendar(chain.url).submit(digest))

            def do_GET(self) -> None:
                if self.path.startswith("/timestamp/"):
                    self.timestamp(chain.calendar(chain.url).get_timestamp(bytes.fromhex(self.path.split("/")[2])))
                elif self.path.startswith("/block-height/"):
                    self.reply(b"0" * 64)
                else:  # /block/<hash>/header
                    self.reply(chain.header(0).hex().encode())

            def log_message(self, *args) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


class PackagedApp:
    def __init__(self, folder: Path, bitcoin: BitcoinServer, *args: str) -> None:
        self.data = folder / "library"
        windows = os.environ["SystemRoot"]
        self.env = {
            "SystemRoot": windows,
            "PATH": rf"{windows}\System32;{windows}",
            "TEMP": str(folder),
            "TMP": str(folder),
            "USERPROFILE": str(folder),
            "FACEPROOF_DATA_DIR": str(self.data),
            "OTS_CALENDARS": bitcoin.url,
            "OTS_EXPLORERS": bitcoin.url,
        }
        started = time.monotonic()
        self.process = self.start(*args)
        self.url = self.wait_for_address()
        self.seconds = time.monotonic() - started
        self.http = requests.Session()
        self.http.trust_env = False

    def start(self, *args: str) -> subprocess.Popen:
        return subprocess.Popen([str(EXE), "--no-browser", *args], env=self.env, cwd=self.env["TEMP"])

    def stop(self) -> None:
        self.process.kill()
        self.process.wait(10)

    def wait_for_address(self) -> str:
        deadline = time.monotonic() + 90  # a virus scanner reads every file the first time
        while time.monotonic() < deadline:
            assert self.process.poll() is None, f"the app ended: {self.log()}"
            try:
                return json.loads((self.data / "app.json").read_text(encoding="utf-8"))["url"]
            except (OSError, ValueError):
                time.sleep(0.05)
        raise AssertionError(f"the app did not start in time: {self.log()}")

    def log(self) -> str:
        path = self.data / "app.log"
        return path.read_text(encoding="utf-8") if path.is_file() else "no log"

    def get(self, path: str) -> requests.Response:
        response = self.http.get(self.url + path, timeout=60)
        assert response.status_code == 200, (path, response.text[:300], self.log())
        return response

    def post(self, path: str, **parts) -> dict:
        response = self.http.post(self.url + path, timeout=60, **parts)
        assert response.ok, (path, response.text[:300], self.log())
        return response.json()


@pytest.fixture(scope="module")
def bitcoin():
    server = BitcoinServer()
    yield server
    server.server.shutdown()


@pytest.fixture(scope="module")
def app(tmp_path_factory, bitcoin):
    running = PackagedApp(tmp_path_factory.mktemp("packaged"), bitcoin)
    print(f"\nready after {running.seconds:.1f} s")
    yield running
    running.stop()


def test_it_is_this_version_and_serves_the_interface(app):
    health = app.get("/api/health").json()
    assert health["version"] == __version__, "dist/ holds an old build"
    assert health["packaged"] and health["can_quit"]
    # Nothing comes from the developer's checkout: no search key, no research-only face models.
    assert not any(health["search"]["ready"].values())
    assert [(e["id"], e["commercial_use"], e["in_use"]) for e in health["engines"]] == [("opencv", True, True)]
    assert app.get("/api/settings").json()["library"]["path"] == str(app.data)
    for page in ("/", "/verifier/"):
        html = app.get(page).text
        script = re.search(r'src="([^"]+\.js)"', html).group(1)
        assert len(app.get(page + script.lstrip("./")).content) > 10_000


def test_the_example_from_a_face_to_a_locked_proof(app, bitcoin):
    """The desk with the real face engine that the app brings along."""
    case = app.post("/api/cases/example")
    base = f"/api/cases/{case['id']}"
    app.post(f"{base}/search", data={"may_search": "true"})
    deadline = time.monotonic() + 60
    while (view := app.get(base).json())["search"]["state"] not in ("done", "failed") and time.monotonic() < deadline:
        time.sleep(0.1)
    outcomes = {e["name"]: e["outcome"] for e in view["exhibits"]}
    assert outcomes["Another person"] == "different_face" and outcomes["Nobody in it"] == "no_face"
    assert outcomes["The same photo, cropped and mirrored"] == "same_face"
    assert outcomes["Black and white, full of grain"] == "same_face"

    match = next(e for e in view["exhibits"] if e["outcome"] == "same_face")
    app.post(f"{base}/photos/{match['key']}/answer", data={"answer": "me"})
    kept = app.post(f"{base}/photos/{match['key']}/keep", data={"timestamp": "true"})
    assert not kept["problem"]
    record_id = kept["record_id"]
    bitcoin.mined = True
    assert app.post(f"/api/library/{record_id}/refresh")["anchor_state"] == "confirmed"
    letter = app.post(f"/api/library/{record_id}/letter", data={"kind": "photo"})
    assert "https://example.com/" in letter["body"] and letter["test_only"]

    # The proof holds outside the app that made it.
    proof = zipfile.ZipFile(io.BytesIO(app.get(f"/api/library/{record_id}/proof.zip").content))
    assert proof.testzip() is None and any(n.endswith(".ots") for n in proof.namelist())
    outside = LibraryService(Settings(root=app.data.parent / "outside"), header_fetcher=bitcoin.header)
    report = outside.verify(proof.read("record.json"), page_copy=proof.read("page.warc.gz"))
    assert report["verdict"] == "verified" and report["checks"]["page_copy"]["status"] == "pass"


def test_a_photo_of_your_own_on_record(app, bitcoin):
    original = png(scene(1))
    app.post("/api/signing-key")
    added = app.post("/api/library", files={"image": ("harbour.png", original, "image/png")}, data={"sign": "true"})
    assert added["created"] and not added["problem"]
    detail = app.get(f"/api/library/{added['record']['id']}").json()
    # "unavailable" would mean that the Content Credentials library is missing from the build.
    assert detail["content_credentials"]["state"] == "absent" and detail["signature_state"] == "valid"
    proof = zipfile.ZipFile(io.BytesIO(app.get(f"/api/library/{detail['id']}/proof.zip").content))
    assert any(proof.read(n) == original for n in proof.namelist())


def test_a_web_search_does_not_start_without_a_key(app):
    photo = (ROOT / "src" / "cases" / "example" / "subject.jpg").read_bytes()
    case = app.post("/api/cases", files={"photo": ("me.jpg", photo, "image/jpeg")})
    refused = app.http.post(f"{app.url}/api/cases/{case['id']}/search", data={"may_search": "true"}, timeout=30)
    assert refused.status_code == 409 and "key" in refused.json()["detail"].lower()
    asked = app.get(f"/api/cases/{case['id']}/search/disclosure").json()
    assert not asked["ready"] and asked["items"]


def test_the_folder_holds_no_secrets_and_only_the_free_face_models():
    names = [p.relative_to(EXE.parent).as_posix().lower() for p in EXE.parent.rglob("*") if p.is_file()]
    assert len(names) > 50
    bad = re.compile(r"(^|/)\.env|\.key$|serpapi-key|insightface|arcface|w600k|glintr|keystore|localchain|library\.db")
    assert [n for n in names if bad.search(n)] == []
    assert sorted(n.rsplit("/", 1)[-1] for n in names if n.endswith(".onnx")) == [
        "face_detection_yunet_2023mar.onnx",
        "face_recognition_sface_2021dec.onnx",
    ]
    assert "licenses/yunet face detector.txt" in names and "licenses/sface face recogniser.txt" in names
    assert [n for n in names if n.endswith(".pem")] == ["_internal/certifi/cacert.pem"]
    assert "licenses/faceproof.txt" in names and "licenses/python.txt" in names


def test_a_taken_port_is_left_alone(tmp_path, bitcoin):
    with socket.socket() as other:
        other.bind(("0.0.0.0", 0))  # on every address, as Docker does
        other.listen()
        port = other.getsockname()[1]
        running = PackagedApp(tmp_path, bitcoin, f"--port={port}")
        running.stop()
        assert running.url != f"http://127.0.0.1:{port}"


def test_a_second_start_uses_the_first_and_quitting_ends_it(app):
    second = app.start()
    assert second.wait(30) == 0
    assert app.process.poll() is None and app.wait_for_address() == app.url

    refused = app.http.post(app.url + "/api/quit", headers={"Origin": "https://example.com"}, timeout=10)
    assert refused.status_code == 403 and app.process.poll() is None
    app.post("/api/quit")
    assert app.process.wait(30) == 0
    assert (app.data / "app.json").read_text(encoding="utf-8") == ""
    assert "Traceback" not in app.log()
