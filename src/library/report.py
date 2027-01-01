"""
What to do with a finding: a sheet that explains it, and a letter that asks for the page to be taken down.

Both are written from the sealed record and claim no more than it does. The letter is only text: the person
reads it, signs it and sends it. FaceProof sends nothing, and keeps neither their name nor their address.
"""

from __future__ import annotations

import base64
from html import escape
from typing import Any

from ..platforms import find_platform
from .export import PAGE_CSS, iso_utc, time_statement

__all__ = ["KINDS", "KINDS_FOR", "finding_sheet", "strength", "takedown_letter", "where_to_send"]

# Who may ask for what. A copy of a photograph says nothing about whose face it is, and only a famous person, or
# somebody who acts for them, can complain in their name.
KINDS_FOR = {"me": ("impersonation", "photo", "face"), "photo": ("photo",), "famous": ()}

KINDS = {
    "impersonation": "Someone is pretending to be me",
    "photo": "It is my photograph, used without permission",
    "face": "My face is shown without my consent",
}


def where_to_send(domain: str) -> dict[str, str]:
    """Where a complaint about a page on *domain* should go."""
    platform = find_platform(domain)
    if platform is not None and platform.help:
        why = f"{platform.name} takes reports through its help centre."
        return {"name": platform.name, "url": platform.help, "email": "", "why": why}
    return {
        "name": domain,
        "url": "",
        "email": f"abuse@{domain}" if domain else "",
        "why": "Look for a contact or legal page first. abuse@ is the standard address for complaints about a site.",
    }


def relation(payload: dict[str, Any]) -> str:
    """Whose photograph was on file: the person's own (``me``), any photograph, or that of somebody famous."""
    return str((payload.get("subject") or {}).get("relation", "me"))


def strength(match: dict[str, Any]) -> str:
    """The measurement in one or two sentences, for somebody who has never heard of a cosine."""
    decision = match.get("decision") or {}
    score, faces = match.get("face_similarity", "?"), int(decision.get("faces_compared") or 1)
    if match.get("evidence_type") == "image_derivative":
        return "The picture is a copy of the photo on file: the two line up point by point, or nearly every pixel."
    compared = "one face was" if faces == 1 else f"{faces} faces were"
    text = f"The face scored {score} on a scale where strangers sit around 0 and the same photo scores 1. "
    if decision.get("standing") == "strong":
        text += f"{compared.capitalize()} compared, and the bar for a strong match was {decision['strong_line']}."
    else:
        text += (
            f"{compared.capitalize()} compared, so a score this close can be a stranger by chance. "
            f"The bar for a strong match was {decision.get('strong_line', '?')}."
        )
    if match.get("image_derivative_check_passed"):
        text += " The picture itself is also a copy of the photo on file."
    return text


def takedown_letter(
    row: dict[str, Any],
    record: dict[str, Any],
    *,
    kind: str,
    name: str = "",
    contact: str = "",
    own_record: dict[str, Any] | None = None,
    verifier_url: str = "",
) -> dict[str, Any]:
    """The letter for one finding. *own_record* is the person's earlier record of the same photograph, if any."""
    payload = record["payload"]
    if kind not in KINDS_FOR.get(relation(payload), ()):
        raise ValueError(kind)
    match, page = payload["match"], payload.get("page_copy") or {}
    url, domain = str(match.get("matched_url", "")), str(match.get("matched_domain", ""))
    asks = {
        "impersonation": (
            f"Impersonation of me on {domain}",
            "This page uses my face to pretend to be me. I did not make it and I did not agree to it. "
            "Please remove it, and the account behind it if there is one.",
        ),
        "photo": (
            f"My photograph used without permission on {domain}",
            "This page shows a photograph I own the rights to. I did not give permission for it to be used here. "
            "Please remove it.",
        ),
        "face": (
            f"Request to remove a picture of me from {domain}",
            "This page shows my face. I did not agree to that and I ask you to remove the picture. If the GDPR or the "
            "UK GDPR applies to you, this is also a request for erasure under Article 17.",
        ),
    }
    subject, ask = asks[kind]
    when, _ = time_statement(row)
    locked = {
        "confirmed": f"Its fingerprint is in Bitcoin block {row['block_height']}. {when}, so it was not made up later.",
        "pending": "Its fingerprint has been sent to be locked into a Bitcoin block. That is not confirmed yet.",
    }.get(row["anchor_state"], "")
    saved = (
        f"a copy of the page as your server sent it on {iso_utc(page['captured_at'])} (SHA-256 {page['file_sha256']})"
        if page.get("state") == "saved"
        else "the picture itself"
    )
    archive = page.get("independent_copy") or {}
    lines = [
        "Hello,",
        "",
        ask,
        "",
        f"Page:     {url}",
        f"Picture:  {match.get('matched_image_url', '')}",
        f"Found:    {iso_utc(str(payload.get('created_at', '')))}",
        "",
        f"I have compared the picture with my photograph. {strength(match)}"
        if relation(payload) == "photo"
        else f"I have compared the picture with my own and it is me. {strength(match)} That is a measurement to help "
        "you check, not a proof of identity.",
        "",
        f"I have kept {saved}. The record of it has the fingerprint {row['record_hash']}."
        + (f" {locked}" if locked else ""),
    ]
    if archive.get("state") == "saved":
        lines += ["", f"The Internet Archive has an independent copy: {archive['url']}"]
    if own_record is not None and own_record.get("block_time"):
        earlier = time_statement(own_record)[0]
        lines += ["", f"I put my original photograph on record before: {earlier[0].lower()}{earlier[1:]}."]
    if verifier_url:
        lines += ["", f"The attached proof file can be checked at {verifier_url} without an account or an upload."]
    if kind == "photo":
        lines += [
            "",
            "I believe in good faith that this use is not authorised by the copyright owner, its agent or the law. "
            "The information in this notice is accurate and, under penalty of perjury, I am the owner of the copyright "
            "or authorised to act for the owner.",
        ]
    lines += ["", "Please tell me when it is done.", "", name.strip()[:120] or "[your name]"]
    lines += [contact.strip()[:200] or "[how to reach you]"]
    note = {
        "photo": "Only the owner of the copyright can send this one. That is usually whoever took the photo, "
        "not whoever is in it.",
        "impersonation": "Most sites handle this fastest. Some ask for a photo ID: send that only through their form.",
        "face": "Rules differ by country, and news and public places are often exceptions. This is not legal advice.",
    }[kind]
    return {
        "subject": subject,
        "body": "\n".join(lines),
        "note": note,
        "send_to": where_to_send(domain),
        "test_only": bool(payload.get("test_mode")),
    }


def finding_sheet(
    row: dict[str, Any],
    record: dict[str, Any],
    signer: dict[str, Any],
    comparison: bytes | None,
    *,
    verifier_url: str = "",
) -> str:
    """One printable page about one finding, readable without this program."""
    payload = record["payload"]
    match, page = payload["match"], payload.get("page_copy") or {}
    archive = page.get("independent_copy") or {}
    when, when_detail = time_statement(row)
    url = escape(str(match.get("matched_url", "")))
    picture = (
        f'<img alt="The face on file and the face that was found" src="data:image/jpeg;base64,'
        f'{base64.b64encode(comparison).decode("ascii")}">'
        if comparison
        else '<div class="none">No comparison was kept.</div>'
    )
    kept = (
        f"Saved on {escape(iso_utc(page['captured_at']))}, as the server sent it"
        if page.get("state") == "saved"
        else f"The page could not be saved: {escape(str(page.get('problem', 'not tried')))}"
    )
    rows = [
        ("Page", f"<code>{url}</code>"),
        ("Picture", f"<code>{escape(str(match.get('matched_image_url', '')))}</code>"),
        ("Copy of the page", kept),
        ("SHA-256 of that copy", f"<code>{escape(str(page.get('file_sha256', '')))}</code>"),
        (
            "Independent copy",
            f"<code>{escape(str(archive.get('url', '')))}</code>" if archive.get("state") == "saved" else "None",
        ),
        ("SHA-256 of the picture", f"<code>{escape(str(match.get('matched_image_sha256', '')))}</code>"),
        ("Fingerprint of the record", f"<code>{escape(row['record_hash'].removeprefix('0x'))}</code>"),
        ("Signed with key", escape(signer["key_id"]) if signer.get("key_id") else "Not signed"),
        ("Measured with", escape(str((payload.get("face") or {}).get("engine", "")))),
    ]
    table = "".join(f"<tr><th>{k}</th><td>{v}</td></tr>" for k, v in rows)
    banner = (
        '<p class="test">This was made from the built-in example. It is not about a real page.</p>'
        if payload.get("test_mode")
        else ""
    )
    where = f'<a href="{escape(verifier_url)}">{escape(verifier_url)}</a>' if verifier_url else "the verifier page"
    standing = (match.get("decision") or {}).get("standing", "")
    who, how = _confirmed_by(payload)
    verdict = {"strong": "Strong match", "possible": "Possible match"}.get(standing, "Copy of the photo on file")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(row["title"])} - FaceProof</title><style>{PAGE_CSS}</style></head>
<body><main>{banner}
<h1>{escape(str(match.get("matched_domain", "")))}</h1>
<p class="kind">What was found on this page, and how sure it is</p>
<div class="top">{picture}<div>
<div class="fact"><h2>Match</h2><strong>{verdict}</strong><p>{escape(strength(match))}</p></div>
<div class="fact"><h2>Confirmed by</h2><strong>{escape(who)}</strong>
<p>{escape(how)}</p></div>
<div class="fact"><h2>Time</h2><strong>{escape(when)}</strong><p>{escape(when_detail)}</p></div>
</div></div>
<table>{table}</table>
<div class="two"><section><h2>Check it yourself</h2><ol>
<li>Open {where}. It runs in your browser and uploads nothing.</li>
<li>Drop in the proof ZIP.</li>
<li>page.warc.gz opens in any web archive viewer.</li></ol></section>
<section><h2>What this does not show</h2><ul>
<li>Who runs the page, or that the account belongs to anyone in particular.</li>
<li>That the server really sent this page. The copy was made by whoever kept it{_witnessed(archive)}</li>
<li>Anyone's identity. A score is a measurement by one model.</li></ul></section></div>
<footer>This page is a summary. The proof is record.json together with the files next to it.</footer>
</main></body></html>
"""


def _confirmed_by(payload: dict[str, Any]) -> tuple[str, str]:
    said = payload.get("subject") or {}
    check = str(said.get("live_check", "not recorded"))
    if relation(payload) == "photo":
        return "Somebody who looked", "They looked at both pictures and said they are the same photograph."
    if relation(payload) == "famous":
        return "Somebody who looked", (
            f"They looked at both faces and said: {said.get('says', '')}. The face on file scored "
            f"{said.get('face_score_against_wikidata', '?')} against Wikidata's pictures ({said.get('wikidata', '')})."
        )
    return "The person it shows", f"They looked at both faces and said it is them. Camera check: {check}."


def _witnessed(archive: dict[str, str]) -> str:
    return "; the Internet Archive's copy was not." if archive.get("state") == "saved" else "."
