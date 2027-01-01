"""
The sealed statement about one page: what was compared, what was measured, what is claimed and what is not.

Both the command line (:func:`src.pipeline.run_register`) and the desk (:mod:`src.cases`) build their records
here, so a finding means the same thing wherever it was made.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ..blockchain.client import url_commitment
from ..evidence.hashing import fmt_score, sha256_bytes
from ..evidence.record import build_payload
from ..search import SearchResult
from ..vision.face_detector import Face, StubFaceEngine, embedding_fingerprint
from ..vision.preprocess import ImageError, decode_image_safely, image_info, phash, phash_hex
from .c2pa_check import ContentCredentials, inspect_content_credentials
from .candidate_matcher import Confirmation, claim_for, limitations_for
from .odds import Lines

__all__ = ["SourcePhoto", "SearchFacts", "finding_payload"]


@dataclass
class SourcePhoto:
    """The photograph that was put on file, and the face in it."""

    filename: str
    data: bytes = field(repr=False)
    image: np.ndarray = field(repr=False)
    faces: list[Face]
    face: Face
    sha256: str = ""
    phash: int = 0
    credentials: ContentCredentials | None = None

    def __post_init__(self) -> None:
        self.sha256 = self.sha256 or sha256_bytes(self.data)
        self.phash = self.phash or phash(self.image)
        self.credentials = self.credentials or inspect_content_credentials(self.data)

    @property
    def embedding(self) -> np.ndarray:
        assert self.face.embedding is not None
        return self.face.embedding


@dataclass
class SearchFacts:
    """What the search returned, and how much of it could be measured."""

    result: SearchResult
    raw_sha256: str
    candidates_sha256: str
    checked: int
    unmeasured: int
    offline: bool
    compared_faces: bool = True


def finding_payload(
    *,
    source: SourcePhoto,
    engine: Any,
    threshold_source: str,
    search: SearchFacts,
    hit: Confirmation,
    lines: Lines,
    phash_max_distance: int,
    require_face_match: bool = False,
    extra: dict[str, Any] | None = None,
    test_only: Iterable[str] = (),
) -> dict[str, Any]:
    """The payload for one accepted page. *extra* adds top-level sections (the page copy, the person's answer)."""
    info = image_info(source.image)
    stub = engine.name == StubFaceEngine.name
    basis = hit.derivative_basis or "phash"
    claim = claim_for(hit.status, basis)
    if stub:
        claim = "TEST ONLY - stub engine, no real face analysis was performed: " + claim
    matched = None
    if hit.candidate_image_bytes:
        try:
            matched = decode_image_safely(hit.candidate_image_bytes)
        except ImageError:  # the digest is still recorded
            pass
    test_mode = {"stub_engine": stub, "offline_fixture_provider": search.offline, **dict.fromkeys(test_only, True)}
    payload = build_payload(
        source_image={
            "filename": source.filename,
            "sha256": source.sha256,
            "bytes": len(source.data),
            "width": info["width"],
            "height": info["height"],
            "phash": f"{source.phash:016x}",
            "content_credentials": source.credentials.to_json() if source.credentials else None,
        },
        face={
            "engine": engine.name,
            "models": engine.model_versions(),
            "face_count": len(source.faces),
            "encodable_face_count": sum(f.embedding is not None for f in source.faces),
            "primary": source.face.to_json(),
            "primary_det_score": fmt_score(source.face.det_score),
            "embedding_dim": int(source.embedding.size),
            # A SHA-256 commitment to the embedding. It is NOT anonymisation:
            # it reveals nothing useful on its own, but whoever holds the same
            # embedding can confirm it, so treat it as personal data.
            "embedding_commitment_sha256": embedding_fingerprint(source.embedding),
            "embedding_on_chain": False,
            "model_license": str(getattr(engine, "model_license", "")),
            "commercial_use": bool(getattr(engine, "commercial_use", False)),
            "threshold_source": threshold_source,
        },
        search={
            "provider": search.result.provider,
            "endpoint": search.result.endpoint,
            "searched_at": search.result.searched_at,
            "query_image_url": search.result.query_image_url,
            "raw_response_sha256": search.raw_sha256,
            "candidates_returned": len(search.result.candidates),
            "candidates_confirmed": search.checked,
            "candidates_unmeasured": search.unmeasured,
            "candidates_sha256": search.candidates_sha256,
            "offline_stub": search.offline,
            "faces_compared": bool(search.compared_faces),
        },
        match={
            "evidence_type": hit.evidence_type,
            "decision_rule": hit.status,
            "decision": lines.to_json(hit.face_similarity),
            "face_check_passed": bool(hit.face_check_passed),
            "image_derivative_check_passed": bool(hit.derivative_check_passed),
            "matched_url": hit.candidate.page_url,
            "matched_url_commitment": url_commitment(hit.candidate.page_url),
            "matched_domain": hit.candidate.domain,
            "matched_image_url": hit.measured_url or hit.candidate.best_image_url(),
            "matched_image_sha256": hit.candidate_image_sha256,
            "matched_image_phash": phash_hex(matched) if matched is not None else "",
            "is_social_media": bool(hit.social),
            "face_similarity": fmt_score(hit.face_similarity),
            "face_cosine_threshold": fmt_score(lines.possible),
            "phash_distance": int(hit.phash_distance or 0),
            "phash_max_distance": int(phash_max_distance),
            "faces_in_matched_image": int(hit.faces_in_candidate),
            "provider_position": int(hit.candidate.position),
            "require_face_match": bool(require_face_match),
            "candidate_content_credentials": (
                inspect_content_credentials(hit.candidate_image_bytes).to_json() if hit.candidate_image_bytes else None
            ),
            "claim": claim,
            "limitations": limitations_for(hit.status, basis, hit.standing, compare_faces=search.compared_faces),
            "derivative_basis": hit.derivative_basis,
            "geometric_inliers": int(hit.geo_inliers),
            "geometric_matches": int(hit.geo_matches),
            "geometric_mirrored": bool(hit.geo_mirrored),
        },
        evidence_type=hit.evidence_type,
        test_mode=test_mode if any(test_mode.values()) else None,
    )
    return {**payload, **(extra or {})}
