"""
Proof you can hand to someone else.

* **Certificate**: one self-contained HTML page (prints to a single A4 sheet) stating what the record
  shows, what it does not, and how to check it.
* **Proof bundle**: a ZIP with the original (if kept), the record, the certificate and, for a Bitcoin
  timestamp, a standard ``.ots`` proof next to the exact bytes it stamps. The recipient can check that
  pair with the stock OpenTimestamps client, without this project.
"""

from __future__ import annotations

import base64
import io
import json
import zipfile
from datetime import datetime, timezone
from html import escape
from pathlib import PurePath
from typing import Any

from ..evidence.hashing import canonicalize
from ..evidence.record import LEGACY_ALGORITHM

__all__ = [
    "PAGE_CSS",
    "certificate_html",
    "finding_bundle",
    "iso_utc",
    "ots_proof",
    "proof_bundle",
    "record_json",
    "safe_stem",
    "time_statement",
]

PAYLOAD_NAME = "record-payload.json"


def safe_stem(title: str, fallback: str) -> str:
    """A file name every OS accepts, derived from the record's title."""
    kept = "".join(c if c.isalnum() or c in " -_" else " " for c in title)
    return "-".join(kept.split())[:60].strip("-_") or fallback


def record_json(record: dict[str, Any]) -> bytes:
    return (json.dumps(record, indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")


def canonical_payload(record: dict[str, Any]) -> bytes:
    """The exact bytes whose SHA-256 is the record hash (and what a timestamp stamps)."""
    legacy = record["integrity"].get("algorithm") == LEGACY_ALGORITHM
    return canonicalize(record["payload"], legacy=legacy)


def ots_proof(record: dict[str, Any]) -> bytes | None:
    anchor = record.get("anchor") or {}
    if anchor.get("mode") != "opentimestamps" or not anchor.get("ots"):
        return None
    return base64.b64decode(anchor["ots"])


def _utc(seconds: float | None) -> str:
    if not seconds:
        return ""
    return f"{datetime.fromtimestamp(seconds, tz=timezone.utc):%d %B %Y, %H:%M} UTC".lstrip("0")


def iso_utc(text: str) -> str:
    try:
        return _utc(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp())
    except ValueError:
        return text


def time_statement(row: dict[str, Any]) -> tuple[str, str]:
    state = row["anchor_state"]
    if state == "confirmed":
        return (
            f"Existed by {_utc(row['block_time'])}",
            f"The record's hash is committed to by Bitcoin block {row['block_height']:,} through OpenTimestamps.",
        )
    if state == "pending":
        return (
            "Submitted, not confirmed yet",
            f"Sent to the OpenTimestamps servers on {_utc(row['submitted_at'])}. Until Bitcoin confirms it, this is "
            "not proof of time.",
        )
    if state == "failed":
        return ("Timestamp does not verify", row["anchor_note"] or "The proof does not fit this record.")
    return ("No timestamp", "Nothing here shows when this record existed.")


PAGE_CSS = """
@page { size: A4; margin: 16mm 18mm; }
* { box-sizing: border-box; }
body { margin: 0; background: #e9eaec; color: #17191c; font: 14px/1.5 "Segoe UI Variable Text", "Segoe UI", system-ui,
  -apple-system, "Helvetica Neue", Arial, sans-serif; }
main { max-width: 794px; margin: 24px auto; background: #fff; padding: 52px 56px 40px; }
h1 { font-size: 25px; line-height: 1.2; font-weight: 650; margin: 0 0 4px; letter-spacing: -.01em;
  overflow-wrap: anywhere; }
.kind { color: #5a6169; margin: 0 0 24px; }
.top { display: grid; grid-template-columns: 250px 1fr; gap: 32px; align-items: start; }
.top img { width: 100%; max-height: 300px; object-fit: contain; object-position: top left; }
.none { border: 1px solid #d5d8dc; color: #5a6169; padding: 28px 16px; }
.fact { padding: 0 0 13px; margin: 0 0 13px; border-bottom: 1px solid #e1e3e6; }
.fact:last-child { border: 0; margin: 0; padding: 0; }
.fact h2 { font-size: 13px; font-weight: 400; color: #5a6169; margin: 0; }
.fact strong { display: block; font-size: 16px; font-weight: 600; }
.fact p { margin: 2px 0 0; color: #3b4046; font-size: 13px; }
table { width: 100%; border-collapse: collapse; margin: 28px 0 0; font-size: 12.5px; }
th { text-align: left; font-weight: 400; color: #5a6169; width: 172px; padding: 6px 14px 6px 0; vertical-align: top; }
td { padding: 6px 0; overflow-wrap: anywhere; }
tr { border-top: 1px solid #e1e3e6; }
code { font: 12px/1.5 "Cascadia Mono", Consolas, "SF Mono", Menlo, monospace; }
.two { display: grid; grid-template-columns: 1fr 1fr; gap: 32px; margin-top: 26px; font-size: 12.5px; }
.two h2 { font-size: 13px; margin: 0 0 6px; }
.two ul, .two ol { margin: 0; padding-left: 17px; } .two li { margin: 0 0 4px; }
footer { margin-top: 26px; color: #5a6169; font-size: 11.5px; }
.test { margin: 0 0 24px; padding: 8px 12px; border: 2px solid #86281f; color: #86281f; }
@media print { body { background: #fff; } main { margin: 0; padding: 0; max-width: none; } }
@media (max-width: 640px) { main { padding: 24px 18px; margin: 0; } .top, .two { grid-template-columns: 1fr; } }
"""


def certificate_html(
    row: dict[str, Any],
    record: dict[str, Any],
    signer: dict[str, Any],
    preview: bytes | None,
    *,
    verifier_url: str = "",
) -> str:
    payload = record["payload"]
    source = payload.get("source_image") or {}
    author = str(payload.get("author", ""))
    key = str((record.get("signature") or {}).get("public_key", ""))
    if key:
        signed = escape(author) if author else f"Key {escape(signer['key_id'])}"
        who = "The name was typed by the signer and is not checked by anyone." if author else "The signer gave no name."
        signed_detail = f"Signed with Ed25519 key {escape(signer['key_id'])}. {who}"
    else:
        signed, signed_detail = "Not signed", "Nothing here shows who made this record."
    when, when_detail = time_statement(row)
    picture = (
        f'<img alt="The attested image" src="data:image/jpeg;base64,{base64.b64encode(preview).decode("ascii")}">'
        if preview
        else '<div class="none">The image itself is not stored with this record.</div>'
    )
    credentials = {"valid": "Present, and they verify", "invalid": "Present, but they do not verify"}.get(
        (source.get("content_credentials") or {}).get("state", ""), "None found"
    )
    declared = (payload.get("synthetic_media_signals") or {}).get("verdict") == "declared_synthetic"
    rows = [
        ("Image SHA-256", f"<code>{escape(row['sha256'])}</code>"),
        ("Record hash", f"<code>{escape(row['record_hash'].removeprefix('0x'))}</code>"),
        ("Public key", f"<code>{escape(key)}</code>" if key else "None"),
        ("Dimensions and size", f"{row['width']:,} × {row['height']:,} px, {row['bytes']:,} bytes"),
        ("Record sealed", f"{escape(iso_utc(row['sealed_at']))}, by the clock of the computer that made it"),
        ("Content Credentials", credentials),
        (
            "AI declaration",
            "The file's metadata says it was made with generative AI" if declared else "None in the metadata",
        ),
    ]
    if row["note"]:
        rows.insert(0, ("Note", escape(row["note"])))
    table = "".join(f"<tr><th>{k}</th><td>{v}</td></tr>" for k, v in rows)
    page = (
        f'<a href="{escape(verifier_url)}">{escape(verifier_url)}</a>'
        if verifier_url
        else "the FaceProof verifier page"
    )
    where = f"Open {page}. It runs in your browser and uploads nothing."
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(row["title"])} - FaceProof certificate</title><style>{PAGE_CSS}</style></head>
<body><main>
<h1>{escape(row["title"])}</h1>
<p class="kind">FaceProof image certificate</p>
<div class="top">{picture}<div>
<div class="fact"><h2>File</h2><strong>Identified by its exact contents</strong>
<p>Changing a single byte of the file gives a different SHA-256.</p></div>
<div class="fact"><h2>Signed by</h2><strong>{signed}</strong><p>{signed_detail}</p></div>
<div class="fact"><h2>Time</h2><strong>{escape(when)}</strong><p>{escape(when_detail)}</p></div>
</div></div>
<table>{table}</table>
<div class="two"><section><h2>Check it yourself</h2><ol>
<li>{where}</li>
<li>Drop in the proof ZIP, or <code>record.json</code> and the original image.</li>
<li>To be sure who signed it, get the public key from the signer directly and compare it.</li></ol></section>
<section><h2>What this does not show</h2><ul>
<li>That the image is genuine or unedited, or when it was taken.</li>
<li>Who created the image, or who appears in it.</li>
<li>Anything about resized, cropped or re-saved copies of it.</li></ul></section></div>
<footer>This page is a summary. The proof is record.json together with the original file.</footer>
</main></body></html>
"""


_README = """FaceProof proof bundle

<FILES>

CHECK IT IN A BROWSER
  1. Open {verifier}
  2. Drop in this ZIP as it is. Nothing is uploaded.

CHECK IT ON THE COMMAND LINE
  python -m src.main verify --record record.json --image <the image> --require-image
{ots}
WHAT IT SHOWS
  The image is byte for byte the one described in the record; the record has not changed since it was
  signed; and, if the timestamp is confirmed, the record existed by that Bitcoin block.

WHAT IT DOES NOT SHOW
  That the image is genuine, when it was taken, who made it, or who appears in it.
"""

_FINDING_README = """FaceProof proof bundle

<FILES>

CHECK IT IN A BROWSER
  1. Open {verifier}
  2. Drop in this ZIP as it is. Nothing is uploaded.

CHECK IT ON THE COMMAND LINE
  python -m src.main verify --record record.json --page-copy page.warc.gz
{ots}
WHAT IT SHOWS
  The saved page and picture are the ones the record describes; the record has not changed since it was
  sealed; and, if the timestamp is confirmed, all of it existed by that Bitcoin block.

WHAT IT DOES NOT SHOW
  That the server really sent this page: the copy was made by the person who complains, unless the record
  names a copy at the Internet Archive. Who runs the page. Anyone's identity.
"""

_OTS_HELP = """
CHECK THE TIMESTAMP WITHOUT FACEPROOF
  {payload} holds the exact bytes that were timestamped, and {payload}.ots is a standard
  OpenTimestamps proof for them. With the OpenTimestamps client (https://opentimestamps.org):
  ots verify {payload}.ots
"""


def _zip(row: dict[str, Any], entries: list[tuple[str, bytes, str]], readme: str) -> bytes:
    width = max(len(name) for name, _, _ in entries)
    listed = "\n".join(f"  {name:<{width}}  {what}" for name, _, what in entries)
    heading = f"{row['title']}\n{'=' * len(row['title'])}\n\n"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as bundle:
        for name, data, _ in entries:
            bundle.writestr(name, data)
        bundle.writestr("README.txt", heading + readme.replace("<FILES>", listed))
    return out.getvalue()


def _time_files(record: dict[str, Any]) -> tuple[list[tuple[str, bytes, str]], str]:
    proof = ots_proof(record)
    if proof is None:
        return [], ""
    return [
        (PAYLOAD_NAME, canonical_payload(record), "the exact bytes that were timestamped"),
        (f"{PAYLOAD_NAME}.ots", proof, "standard OpenTimestamps proof for them"),
    ], _OTS_HELP.format(payload=PAYLOAD_NAME)


def proof_bundle(
    row: dict[str, Any],
    record: dict[str, Any],
    signer: dict[str, Any],
    preview: bytes | None,
    original: bytes | None,
    *,
    verifier_url: str = "",
) -> bytes:
    """Everything somebody else needs to check one of the user's own photos."""
    entries: list[tuple[str, bytes, str]] = []
    if original is not None:
        name = PurePath(row["filename"] or "image").name
        # The stored name came from an upload; never let it collide with, or escape, the bundle layout.
        suffix = PurePath(name).suffix.lower()
        image_name = f"{safe_stem(PurePath(name).stem, 'image')}{suffix if suffix[1:].isalnum() else ''}"
        entries.append((image_name, original, "the original image, unchanged"))
    entries.append(("record.json", record_json(record), "the sealed record: fingerprint, signature and timestamp"))
    html = certificate_html(row, record, signer, preview, verifier_url=verifier_url)
    entries.append(("certificate.html", html.encode("utf-8"), "a readable summary you can print"))
    timed, help_text = _time_files(record)
    readme = _README.format(verifier=verifier_url or "the FaceProof verifier page", ots=help_text)
    return _zip(row, entries + timed, readme)


def finding_bundle(
    row: dict[str, Any], record: dict[str, Any], sheet: str, files: dict[str, bytes], *, verifier_url: str = ""
) -> bytes:
    """Everything a site needs to check one finding.

    The other pages the search returned are left out: they are none of this site's business. The record still
    commits to them by hash, so they can be shown later if anyone asks.
    """
    entries = [
        ("record.json", record_json(record), "the sealed record: what was found, how it was measured, when"),
        ("finding.html", sheet.encode("utf-8"), "a readable summary you can print"),
    ]
    about = {
        "page.warc.gz": "the page and the picture as the server sent them (web archive format)",
        "comparison.jpg": "the face on file and the face that was found",
    }
    entries += [(name, files[name], what) for name, what in about.items() if files.get(name)]
    timed, help_text = _time_files(record)
    readme = _FINDING_README.format(verifier=verifier_url or "the FaceProof verifier page", ots=help_text)
    return _zip(row, entries + timed, readme)
