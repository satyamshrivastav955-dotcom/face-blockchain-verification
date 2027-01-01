"""Every page a search found the photograph or the face on, as a list to read or to open in a spreadsheet."""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable
from pathlib import Path

from ..platforms import OTHER, PLATFORMS, platform_name
from .candidate_matcher import Confirmation, ConfirmationStatus

__all__ = ["by_platform", "links_csv", "what_matched", "write_links"]


def what_matched(hit: Confirmation) -> str:
    if hit.status == ConfirmationStatus.IMAGE_DERIVATIVE:
        return "same photo"
    face = "same face" if hit.standing == "strong" else "possibly the same face"
    return f"{face}, same photo" if hit.derivative_check_passed else face


def by_platform(hits: Iterable[Confirmation]) -> dict[str, list[Confirmation]]:
    """Confirmed pages under the name of their platform: the big ones in a fixed order, everything else last."""
    order = [p.name for p in PLATFORMS] + [OTHER]
    groups: dict[str, list[Confirmation]] = {name: [] for name in order}
    for hit in hits:
        if hit.confirmed:
            groups[platform_name(hit.candidate.page_url)].append(hit)
    return {name: found for name, found in groups.items() if found}


def _plain(text: str) -> str:
    """Titles come from strangers. A spreadsheet runs a cell that starts like a formula, so none may."""
    text = " ".join(text.split())
    return f"'{text}" if text[:1] in ("=", "+", "-", "@") else text


def links_csv(hits: Iterable[Confirmation]) -> str:
    out = io.StringIO()
    sheet = csv.writer(out, lineterminator="\r\n")
    sheet.writerow(["platform", "page", "title", "match", "face score", "picture"])
    for name, found in by_platform(hits).items():
        for hit in found:
            score = f"{hit.face_similarity:.2f}" if hit.embeddable_faces else ""
            picture = hit.measured_url or hit.candidate.best_image_url()
            cells = [name, hit.candidate.page_url, hit.candidate.title, what_matched(hit), score, picture]
            sheet.writerow([_plain(c) for c in cells])
    return out.getvalue()


def write_links(path: Path, hits: Iterable[Confirmation]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(links_csv(hits), encoding="utf-8-sig", newline="")  # the mark makes Excel read it as UTF-8
