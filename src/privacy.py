"""
Consent for what leaves this computer, and local evidence retention.

A web search sends a copy of the photograph to a search service, and for a famous person their name. That is
not "ordinary local computation", so it does not run unless the caller passes explicit consent. Local-only work
(face analysis, hashing, the offline fixture provider, simulated chain, local verification) needs none.

This module deliberately promises nothing about what a third party does with the data afterwards (retention,
deletion, indexing): that is governed by their terms, which this project does not control. It only states what
is *sent*.
"""

from __future__ import annotations

import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

__all__ = [
    "ConsentError",
    "DataDisclosure",
    "disclosure_for",
    "require_consent",
    "purge_evidence",
]


class ConsentError(RuntimeError):
    """An external-processing step was requested without explicit consent."""


@dataclass(frozen=True)
class DataDisclosure:
    service: str
    what_is_sent: str


_COPY = "a copy of your photo without its metadata"
_SEARCH_SENDS = {
    "serpapi_google_lens": (
        "SerpApi (serpapi.com) and, through it, Google",
        "plus your SerpApi API key. SerpApi says the link to an uploaded photo expires after 10 minutes; "
        "it does not say when the photo itself is deleted",
    ),
    "tineye": ("TinEye (api.tineye.com)", "plus your TinEye API key"),
}


def disclosure_for(provider_name: str, *, name: str = "", have_image_url: bool = False) -> list[DataDisclosure]:
    """What would leave this machine for one search. *name* is the famous person whose name is asked for as well."""
    service, rest = _SEARCH_SENDS.get(provider_name, (provider_name, ""))
    what = "the address you gave for the photo" if have_image_url else _COPY
    if name:
        what += f", and the name {name}"
    return [DataDisclosure(service, f"{what}, {rest}" if rest else what)]


def require_consent(
    *,
    provider_name: str,
    is_offline_stub: bool,
    consent_external_search: bool,
    name: str = "",
    have_image_url: bool = False,
) -> list[DataDisclosure]:
    """Raise :class:`ConsentError` unless consent was given.

    Returns the disclosures that apply (empty for offline providers).
    """
    if is_offline_stub:
        return []
    items = disclosure_for(provider_name, name=name, have_image_url=have_image_url)
    if not consent_external_search:
        lines = ["this step sends data to a third party and needs your explicit consent:"]
        lines += [f"  - {item.service}: {item.what_is_sent}  (pass --consent-external-search)" for item in items]
        lines.append(
            "nothing has been sent. For a local-only test run use "
            "--fixture <file> --allow-offline-stub --engine stub --dry-run."
        )
        raise ConsentError("\n".join(lines))
    return items


# ---------------------------------------------------------------------------
# Evidence retention
# ---------------------------------------------------------------------------

_RUN_DIR = re.compile(r"^\d{8}T\d{6}Z(_[0-9a-f]{1,8})?$")


def purge_evidence(evidence_dir: Path, *, older_than_days: float, dry_run: bool = True) -> list[Path]:
    """Delete evidence run directories older than *older_than_days*.

    Only directories named like a run id (``YYYYMMDDTHHMMSSZ[_hash]``) directly
    inside *evidence_dir* are considered; symlinks and anything else are left
    alone. ``dry_run`` (the default) only reports. The *record* file written to
    ``output/`` is never touched - only the supporting evidence bundle.
    """
    if older_than_days < 0:
        raise ValueError("older_than_days must be >= 0")
    root = Path(evidence_dir)
    if not root.is_dir():
        return []
    cutoff = time.time() - older_than_days * 86400
    removed: list[Path] = []
    for child in sorted(root.iterdir()):
        if child.is_symlink() or not child.is_dir() or not _RUN_DIR.match(child.name):
            continue
        if child.stat().st_mtime > cutoff:
            continue
        removed.append(child)
        if not dry_run:
            shutil.rmtree(child)
    return removed
