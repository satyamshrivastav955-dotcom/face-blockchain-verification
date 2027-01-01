#!/usr/bin/env python3
"""
Record the built-in example for the website:  python scripts/record_example.py [--lock | --refresh]

The website shows the real desk, but a static page cannot run a face engine. So this runs the real program on its
own six photos, through the same HTTP routes the desk uses, and writes down every answer to
web/site/public/example/. Nothing on the website is invented: change a rule in src/ and record again.

By default nothing leaves this computer and the four records carry no timestamp.

--lock      Also send the four 32-byte fingerprints to the public OpenTimestamps servers.
--refresh   A few hours later: fetch the finished Bitcoin proofs for the records made with --lock.

The records are kept in output/example-recording/ (not in git) so that --refresh can find them.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from src.config import DEFAULT_VERIFIER_URL, Settings  # noqa: E402
from src.library.report import KINDS  # noqa: E402
from src.web.app import create_app  # noqa: E402

OUT = ROOT / "web" / "site" / "public" / "example"
WORK = ROOT / "output" / "example-recording"
SESSION = WORK / "session.json"
NAME, CONTACT = "{{name}}", "{{contact}}"  # the website puts in what the visitor types


class Desk:
    """The HTTP routes, with every failure turned into an exception."""

    def __init__(self, client: TestClient) -> None:
        self.client = client

    def __call__(self, method: str, path: str, **form: Any) -> Any:
        answer = self.client.request(method, f"/api{path}", data=form or None)
        answer.raise_for_status()
        return answer.json()

    def file(self, path: str) -> bytes:
        answer = self.client.get(f"/api{path}")
        answer.raise_for_status()
        return answer.content


def play(desk: Desk, *, lock: bool) -> dict[str, Any]:
    """Open the example, search it, look at every match and keep all of them."""
    subject = desk("POST", "/cases/example")
    case = f"/cases/{subject['id']}"
    write("photo.jpg", desk.file(f"{case}/photo"))
    desk("POST", f"{case}/search", may_search=True)
    while (view := desk("GET", case))["search"]["state"] not in ("done", "failed"):
        time.sleep(0.05)
    if view["search"]["state"] == "failed":
        raise SystemExit(view["search"]["message"])
    comparisons, records = {}, {}
    for exhibit in view["exhibits"]:
        key = exhibit["key"]
        write(f"{key}.jpg", desk.file(f"{case}/photos/{key}/preview.jpg"))
        if exhibit["face"]:
            comparisons[key] = desk("GET", f"{case}/photos/{key}/comparison")
        if exhibit["outcome"] in ("same_face", "same_photo"):
            desk("POST", f"{case}/photos/{key}/answer", answer="me")
            kept = desk("POST", f"{case}/photos/{key}/keep", timestamp=lock, archive=False)
            if kept["problem"]:
                raise SystemExit(kept["problem"])
            records[key] = kept["record_id"]
    return {"subject": subject, "view": view, "comparisons": comparisons, "records": records}


def write(name: str, data: bytes) -> None:
    """Write one public file, unless it names a folder of this computer."""
    for private in (str(Path.home()), str(ROOT)):
        for spelling in (private, private.replace("\\", "\\\\"), private.replace("\\", "/")):
            if spelling.encode() in data:
                raise SystemExit(f"{name} would publish a path of this computer: {spelling}")
    path = OUT / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def describe(desk: Desk, record_id: str) -> dict[str, Any]:
    """Everything the locker can show about one record, and its files."""
    base = f"/library/{record_id}"
    for name in ("proof.zip", "evidence/page.warc.gz", "evidence/comparison.jpg"):
        write(f"{record_id}/{name.rsplit('/', 1)[-1]}", desk.file(f"{base}/{name}"))
    write(f"{record_id}/sheet.html", desk.file(f"{base}/sheet"))
    verified = desk("POST", f"{base}/verify")
    return {
        "detail": desk("GET", base),
        "verified": {k: verified[k] for k in ("verdict", "anchor_state", "checks")},
        "letters": {k: desk("POST", f"{base}/letter", kind=k, name=NAME, contact=CONTACT) for k in KINDS},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--lock", action="store_true", help="send the fingerprints to the OpenTimestamps servers")
    mode.add_argument("--refresh", action="store_true", help="fetch the finished Bitcoin proofs")
    args = parser.parse_args()
    if args.refresh and not SESSION.is_file():
        print("There is nothing to refresh. Record with --lock first.", file=sys.stderr)
        return 1
    if not args.refresh:
        for folder in (WORK, OUT):  # both are written by this script only
            shutil.rmtree(folder, ignore_errors=True)
        WORK.mkdir(parents=True)

    # Settings built by hand, not with load_settings: no .env, so no key of yours can end up in a public file.
    settings = Settings(
        root=ROOT, data_path=WORK / "locker", models_path=ROOT / "models", verifier_url=DEFAULT_VERIFIER_URL
    )
    with TestClient(create_app(settings)) as client:
        desk = Desk(client)
        if args.refresh:
            session = json.loads(SESSION.read_text(encoding="utf-8"))
            for record_id in session["records"].values():
                desk("POST", f"/library/{record_id}/refresh")
        else:
            session = play(desk, lock=args.lock)
            SESSION.write_text(json.dumps(session), encoding="utf-8")
        kept = {key: describe(desk, record_id) for key, record_id in session["records"].items()}
    first = next(iter(session["records"].values()))
    shutil.copyfile(OUT / first / "proof.zip", OUT / "proof.zip")  # a fixed address for the page to link to
    recording = {**session, "records": kept}
    write("recording.json", json.dumps(recording, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))

    engine = session["subject"]["engine"]["name"]
    states = sorted({k["detail"]["anchor_state"] for k in kept.values()})
    size = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file()) // 1024
    print(f"{len(session['view']['exhibits'])} photos, {len(kept)} records, {engine}, timestamp: {', '.join(states)}")
    print(f"{size} KB in {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
