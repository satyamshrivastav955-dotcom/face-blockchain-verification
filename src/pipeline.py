"""
Pipeline orchestration for ``register`` and ``verify``.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

from . import ATTESTATION_SCHEMA
from .blockchain.client import ChainError, EvmChainClient, build_chain_client
from .config import PACKAGED, ConfigError, Settings
from .evidence.batch import BatchError, build_batch, check_record_proof, merkle_block
from .evidence.bundle import EvidenceBundle, new_run_id, verify_bundle
from .evidence.hashing import canonicalize, fmt_score, sha256_bytes, sha256_file
from .evidence.record import (
    Status,
    attach_anchor,
    check_local_integrity,
    load_record,
    save_record,
    seal,
)
from .platforms import SOCIAL_DOMAINS
from .privacy import ConsentError, require_consent
from .search import (
    ANYTHING,
    Quest,
    ReverseSearchProvider,
    SearchError,
    SearchResult,
    build_provider,
    is_social,
    rank_candidates,
)
from .search.outgoing import clean_copy
from .ui import Console
from .verification.c2pa_check import inspect_content_credentials
from .verification.candidate_matcher import (
    ConfirmationStatus,
    confirm_candidates,
    faces_compared,
    score_table,
    select_best,
)
from .verification.finding import SearchFacts, SourcePhoto, finding_payload
from .verification.links import by_platform, what_matched, write_links
from .verification.odds import lines_for
from .vision.face_detector import (
    OpenCVFaceEngine,
    StubFaceEngine,
    embedding_fingerprint,
    select_primary,
)
from .vision.preprocess import (
    decode_image_safely,
    image_info,
    load_image,
    phash,
    side_by_side,
)

__all__ = [
    "EXIT_OK",
    "EXIT_ERROR",
    "EXIT_NO_MATCH",
    "EXIT_INCONCLUSIVE",
    "build_engine",
    "resolve_cosine_threshold",
    "search_with",
    "run_register",
    "run_verify",
    "run_anchor_batch",
]

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_NO_MATCH = 5
EXIT_INCONCLUSIVE = Status.INCONCLUSIVE.exit_code  # 6

_VERDICT_NAMES = {
    Status.OK: "verified",
    Status.LOCAL_HASH_MISMATCH: "local_hash_mismatch",
    Status.NOT_ANCHORED: "not_anchored",
    Status.ANCHOR_MISMATCH: "anchor_mismatch",
    Status.INCONCLUSIVE: "inconclusive",
}


def chosen_engine(name: str, settings: Settings) -> str:
    """The engine a name stands for. ``auto`` takes ArcFace when its weights are installed, else SFace."""
    key = (name or "opencv").lower()
    if key != "auto":
        return key
    from .vision.onnx_engine import available_engines

    ready = [] if PACKAGED else available_engines(settings.models_dir)  # the Windows app leaves onnxruntime out
    return next((k for k in ("arcface-r50", "arcface-r100") if k in ready), "opencv")


def build_engine(name: str, settings: Settings, *, allow_stub: bool = False):
    """Instantiate the face engine.

    The stub engine is gated behind an explicit flag: it is not a face detector,
    and silently falling back to it would produce a record that looks real.
    """
    key = chosen_engine(name, settings)
    if key in ("arcface-r50", "arcface-r100"):
        from .vision.onnx_engine import OnnxFaceEngine

        return OnnxFaceEngine(settings.models_dir, key)
    if key in ("opencv", "yunet", "sface", "default"):
        return OpenCVFaceEngine(settings.models_dir)
    if key == "stub":
        if not allow_stub:
            raise ConfigError(
                "the stub face engine is for offline tests only. Pass "
                "--allow-offline-stub if you really mean to use it."
            )
        return StubFaceEngine()
    raise ConfigError(f"unknown face engine {name!r} (expected opencv, arcface-r50, arcface-r100, auto or stub)")


def resolve_cosine_threshold(settings: Settings, engine) -> tuple[float, str]:
    """(threshold, source): an explicit FACE_COSINE_THRESHOLD wins, else the engine's benchmarked default."""
    if settings.face_threshold_explicit:
        return settings.face_cosine_threshold, "explicit"
    default = getattr(engine, "default_threshold", None)
    if default is None:
        return settings.face_cosine_threshold, "settings"
    return float(default), "engine_default"


def search_with(
    provider: ReverseSearchProvider,
    image: np.ndarray,
    *,
    limit: int,
    image_url: str = "",
    quest: Quest = ANYTHING,
) -> SearchResult:
    """Run one search with a copy of the photograph that carries no metadata. Consent is the caller's business."""
    with clean_copy(image) as copy:
        return provider.search(copy, image_url=image_url, max_results=limit, quest=quest)


# ---------------------------------------------------------------------------
# register
# ---------------------------------------------------------------------------


def run_register(
    settings: Settings,
    image_path: str | Path,
    *,
    provider_name: str = "",
    engine_name: str = "opencv",
    image_url: str = "",
    dry_run: bool = False,
    max_candidates: int | None = None,
    stop_early: bool = False,
    allow_offline_stub: bool = False,
    consent_external_search: bool = False,
    require_face_match: bool = False,
    minimal_evidence: bool = False,
    anchor_mode: str = "single",
    output: str | Path | None = None,
    console: Console | None = None,
    sign: bool = False,
    anchor_backend: str = "chain",
    consent_timestamp_calendars: bool = False,
    live_check: Callable[[Any, np.ndarray, float], str] | None = None,
    famous: str = "",
    links: str | Path | None = None,
) -> int:
    """Search the web for one photograph, check every result here, and seal the best one.

    What a real search looks for depends on whose photograph it is. Copies of the photograph are looked for in
    any case. Other photographs of the same face are only looked for when ``live_check(engine, embedding,
    threshold)`` returns "" (the person is at the camera; anything else is the reason they are not), or when the
    face is that of the person called *famous* (:mod:`src.cases.famous`).
    """
    ui = console or Console()
    path = Path(image_path)
    if anchor_backend not in ("chain", "ots", "none"):
        raise ConfigError(f"unknown anchor backend {anchor_backend!r} (expected chain, ots or none)")
    if anchor_backend == "ots" and not consent_timestamp_calendars:
        ui.fail("a timestamp needs third-party calendar servers; pass --consent-timestamp-calendars")
        ui.info("what would be sent: the 32-byte record hash only - never the image, a face or a URL")
        ui.info("nothing has been sent")
        return EXIT_ERROR
    signing_key = None
    if sign:
        from .trust import load_private_key

        if settings.signing_key_path is None:
            ui.fail("--sign needs a key: set SIGNING_KEY_FILE or run 'keygen --out <path>' first")
            return EXIT_ERROR
        signing_key = load_private_key(settings.signing_key_path)
    limit = max_candidates or settings.max_candidates
    settings.validate()

    ui.header("Image provenance verification  -  REGISTER")

    # -- stage 1: the input image -----------------------------------------
    ui.step("Reading input image")
    image = load_image(path)
    info = image_info(image)
    image_sha256 = sha256_file(path)
    query_phash = phash(image)
    ui.ok(f"{path.name}  {info['width']}x{info['height']}  {path.stat().st_size:,} bytes")
    ui.info(f"sha256  {image_sha256}")
    ui.info(f"pHash   {query_phash:016x}")
    credentials = inspect_content_credentials(path.read_bytes())
    if credentials.state == "valid":
        ui.ok(
            f"C2PA Content Credentials present: signed by {credentials.issuer or credentials.signer_common_name or '?'}"
            f" ({credentials.claim_generator or 'unknown tool'})"
        )
        if credentials.untrusted_signer:
            ui.warn(
                "the signing certificate is not on a trust list: the manifest is consistent, not necessarily trusted"
            )
        if credentials.ai_generated:
            ui.warn("the manifest declares this image AI-generated (a statement by its signer)")
    elif credentials.state == "invalid":
        ui.warn("C2PA manifest present but FAILS validation (altered after signing, or malformed)")
    else:
        ui.info(f"C2PA Content Credentials: {credentials.state} (absence proves nothing)")

    run_id = new_run_id(image_sha256)
    bundle = EvidenceBundle(settings.evidence_dir, run_id)

    # -- stage 2: face detection and embedding (local) ---------------------
    ui.step("Detecting and encoding face (local)")
    engine = build_engine(engine_name, settings, allow_stub=allow_offline_stub)
    stub_engine = isinstance(engine, StubFaceEngine)
    cosine_threshold, threshold_source = resolve_cosine_threshold(settings, engine)
    if not getattr(engine, "commercial_use", True) and not stub_engine:
        ui.warn(f"model licence: {getattr(engine, 'model_license', 'non-commercial')}")
    if stub_engine:
        ui.banner(
            [
                "WARNING: using the STUB face engine.",
                "This is a test harness, not a face detector.",
                "Any record produced is NOT a real verification.",
            ]
        )

    faces = engine.analyze(image)
    embeddable = [f for f in faces if f.embedding is not None]
    if not embeddable:
        ui.fail("no face detected in the input image - nothing to verify")
        ui.info("try a clearer, front-facing photo where the face is at least 60px wide")
        return EXIT_ERROR

    primary, ambiguous = select_primary(embeddable, image.shape)
    assert primary is not None and primary.embedding is not None
    ui.ok(f"{len(faces)} face(s) detected, {len(embeddable)} encodable")
    if ambiguous:
        ui.warn(
            "several comparably prominent faces found: the one nearest the centre and largest is used "
            "as the query face (crop the photo if that is not the subject)"
        )
    elif len(embeddable) > 1:
        ui.info(f"{len(embeddable)} faces found; using the most prominent (largest, nearest the centre)")
    x, y, w, h = primary.bbox
    ui.info(f"primary face bbox x={x} y={y} w={w} h={h}  score={fmt_score(primary.det_score)}")
    ui.info(f"embedding: {primary.embedding.size}-d via {engine.name}")
    ui.info(f"embedding commitment sha256 {embedding_fingerprint(primary.embedding)[:32]}...")
    ui.info("(the embedding itself is never saved, published or written on-chain)")
    if not minimal_evidence:
        bundle.write_image("query_face.png", primary.aligned)

    # -- stage 3: reverse image search (third party unless offline) --------
    ui.step("Reverse image search")
    provider = build_provider(provider_name or settings.search_provider, settings)
    quest = Quest()

    if provider.is_offline_stub:
        if not allow_offline_stub:
            ui.fail(f"provider '{provider.name}' is an offline stub and cannot produce a genuine match")
            ui.info("pass --allow-offline-stub to use it for plumbing tests")
            return EXIT_ERROR
        ui.banner(
            [
                "WARNING: offline fixture provider in use.",
                "No real reverse-image search was performed.",
                "Records produced are labelled test-only.",
            ]
        )
    else:
        try:
            disclosures = require_consent(
                provider_name=provider.name,
                is_offline_stub=False,
                have_image_url=bool(image_url),
                consent_external_search=consent_external_search,
                name=famous,
            )
        except ConsentError as exc:
            first, *rest = str(exc).splitlines()
            ui.fail(first)
            for line in rest:
                ui.info(line)
            return EXIT_ERROR
        ui.warn("EXTERNAL PROCESSING - consent given for:")
        for item in disclosures:
            ui.info(f"{item.service}: {item.what_is_sent}")
        refused = ""
        if live_check:
            refused = live_check(engine, primary.embedding, cosine_threshold)
            quest = Quest()
            if not refused:
                ui.ok("the person in the photo is at the camera: looking for every photo with this face")
        elif famous:
            from .cases.famous import LookupFailed, NotFamous, recognise

            try:
                known = recognise(engine, primary.embedding, famous, possible=cosine_threshold)
            except (NotFamous, LookupFailed) as exc:
                refused = str(exc)
            else:
                quest = Quest(name=known.person.name, platforms=True)
                ui.ok(f"this is {known.person.name} ({known.person.article}), score {known.score:.2f}")
        else:
            quest = Quest(copies_only=True)
            ui.info("looking for copies of this photo; no face on the web is compared")
            ui.info("to find other photos of the same face: --live-check (it is you) or --famous NAME")
            if require_face_match:
                refused = "--require-face-match needs --live-check or --famous NAME"
        if refused:
            ui.fail(refused)
            ui.info("the photo has not been sent")
            return EXIT_ERROR

    ui.info(f"provider: {provider.name}  endpoint: {provider.describe()}")
    try:
        result = search_with(provider, image, limit=limit, image_url=image_url, quest=quest)
    except SearchError as exc:
        # A provider failure is NOT a negative result.
        ui.fail(f"the search could not be completed: {exc}")
        ui.info("this is a technical failure, not evidence that the image has no matches")
        return EXIT_ERROR
    for problem in result.problems:
        ui.warn(f"part of the search failed: {problem}")

    raw_bytes = json.dumps(result.raw_response, indent=2, sort_keys=True, ensure_ascii=False, default=str).encode(
        "utf-8"
    )
    bundle.write_bytes("search_response.raw.json", raw_bytes)
    raw_sha256 = sha256_bytes(raw_bytes)

    ui.ok(f"{len(result.candidates)} candidate page(s) returned")
    ui.info(f"raw response archived, sha256 {raw_sha256[:32]}...")
    if not result.candidates:
        ui.fail("the search returned no candidates at all")
        ui.info("this image may not be indexed anywhere; try a widely published photo")
        bundle.finalize()
        return EXIT_NO_MATCH

    ranked = rank_candidates(result.candidates, SOCIAL_DOMAINS)
    social_count = sum(1 for c in ranked if is_social(c.page_url, SOCIAL_DOMAINS))
    ui.info(f"{social_count} of them are on social-media domains (checked first)")

    # -- stage 4: independent confirmation (local) -------------------------
    ui.step("Confirming candidates locally (re-detect, re-embed, re-hash)")
    ui.info("a search hit is only a lead; each one is verified independently below")
    confirmations = confirm_candidates(
        query_embedding=primary.embedding,
        query_phash=query_phash,
        candidates=ranked,
        engine=engine,
        cosine_threshold=cosine_threshold,
        phash_max_distance=settings.phash_max_distance,
        social_domains=SOCIAL_DOMAINS,
        query_image=image,
        max_candidates=limit,
        stop_early=stop_early,
        allow_local_files=bool(provider.is_offline_stub),
        compare_faces=not quest.copies_only,
        progress=ui.out,
    )

    ui.out()
    ui.out(score_table(confirmations))
    pages = by_platform(confirmations)
    if pages:
        ui.step(f"Where it is: {sum(map(len, pages.values()))} page(s)")
        for platform, found in pages.items():
            ui.out(f"\n  {platform} ({len(found)})")
            for c in found:
                ui.out(f"    {c.candidate.page_url}   [{what_matched(c)}]")
    if links:
        write_links(Path(links), confirmations)
        ui.ok(f"links written to {links}")

    candidate_json = [c.to_json() for c in confirmations]
    candidates_canonical = canonicalize(candidate_json)
    bundle.write_bytes("candidates.canonical.json", candidates_canonical)
    bundle.write_json("candidates.json", candidate_json)
    candidates_sha256 = sha256_bytes(candidates_canonical)

    allowed = (ConfirmationStatus.FACE_MATCH,) if require_face_match else ConfirmationStatus.CONFIRMED
    best = select_best(confirmations, allowed=allowed)
    failed = [c for c in confirmations if c.failed]
    measured = len(confirmations) - len(failed)

    if best is None:
        ui.out()
        if measured == 0:
            ui.fail("no candidate could be evaluated - this is NOT a negative result")
            ui.info(
                f"{len(failed)} candidate(s) were skipped (no image URL, download "
                "failure or blocked URL); see the table above"
            )
            bundle.write_json(
                "no_match_report.json",
                {
                    "source_image_sha256": image_sha256,
                    "searched_at": result.searched_at,
                    "provider": result.provider,
                    "candidates_considered": len(confirmations),
                    "candidates_sha256": candidates_sha256,
                    "outcome": "inconclusive_no_candidate_evaluated",
                },
            )
            bundle.finalize()
            ui.info(f"evidence written to {bundle.dir}")
            return EXIT_ERROR

        ui.fail("no candidate passed independent confirmation")
        if not quest.copies_only:
            ui.info(
                f"best face similarity was "
                f"{fmt_score(max((c.face_similarity for c in confirmations), default=0.0))}, "
                f"threshold is {fmt_score(cosine_threshold)}"
            )
        if require_face_match and any(c.status == ConfirmationStatus.IMAGE_DERIVATIVE for c in confirmations):
            ui.info("an image-derivative candidate exists but --require-face-match excludes it")
        if failed:
            ui.info(f"{len(failed)} candidate(s) could not be checked at all")
        ui.info("refusing to write an unconfirmed claim to the blockchain")
        bundle.write_json(
            "no_match_report.json",
            {
                "source_image_sha256": image_sha256,
                "searched_at": result.searched_at,
                "provider": result.provider,
                "candidates_considered": len(confirmations),
                "candidates_unmeasured": len(failed),
                "candidates_sha256": candidates_sha256,
                "outcome": "no_confirmed_match",
            },
        )
        bundle.finalize()
        ui.info(f"evidence written to {bundle.dir}")
        return EXIT_NO_MATCH

    is_face = best.status == ConfirmationStatus.FACE_MATCH
    ui.out()
    if is_face:
        ui.ok(f"FACE MATCH on {best.candidate.domain}")
    else:
        ui.ok(f"IMAGE-DERIVATIVE match on {best.candidate.domain}")
        if quest.copies_only:
            ui.info("this search compared pictures, not faces")
        else:
            ui.warn("perceptual-hash similarity only: the face test did NOT confirm a match")
        ui.info("this is registered as an image-similarity claim, not a face match")
    ui.field("matched post", best.candidate.page_url)
    if not quest.copies_only:
        ui.field(
            "face similarity",
            f"{fmt_score(best.face_similarity)} (threshold {fmt_score(cosine_threshold)})"
            f" - {'PASSED' if best.face_check_passed else 'not passed'}",
        )
    if is_face and best.standing == "possible":
        ui.warn(
            f"{faces_compared(confirmations)} faces were compared, so a score this close can be a stranger by chance: "
            "look at the two faces before relying on it"
        )
    ui.field(
        "pHash distance",
        f"{best.phash_distance}/64 (max {settings.phash_max_distance})"
        f" - {'PASSED' if best.derivative_check_passed else 'not passed'}",
    )

    if not minimal_evidence:
        bundle.write_image("matched_face.png", best.candidate_face.aligned if best.candidate_face else None)
        if best.candidate_image_bytes:
            bundle.write_bytes("matched_image.original", best.candidate_image_bytes)
        # Faces when the claim is about a face; the whole pictures when it is about the picture.
        pair = (primary.aligned, best.candidate_face.aligned if best.candidate_face else None)
        if not is_face and best.candidate_image_bytes:
            pair = (image, decode_image_safely(best.candidate_image_bytes))
        comparison = side_by_side(
            *pair,
            similarity=fmt_score(best.face_similarity),
            threshold=fmt_score(cosine_threshold),
            phash_distance=int(best.phash_distance or 0),
            matched_url=best.candidate.page_url,
            tile=224 if is_face else 360,
            candidate_caption=f"found on {best.candidate.domain}",
        )
        bundle.write_image("comparison.png", comparison)
    else:
        ui.info("--minimal-evidence: face crops, matched image bytes and comparison image not saved")

    # -- stage 5: build and seal the record --------------------------------
    ui.step("Building the verification record")
    lines = lines_for(engine, faces_compared(confirmations), possible=cosine_threshold)
    payload = finding_payload(
        source=SourcePhoto(path.name, path.read_bytes(), image, faces, primary, image_sha256, query_phash, credentials),
        engine=engine,
        threshold_source=threshold_source,
        search=SearchFacts(
            result=result,
            raw_sha256=raw_sha256,
            candidates_sha256=candidates_sha256,
            checked=len(confirmations),
            unmeasured=len(failed),
            offline=bool(provider.is_offline_stub),
            compared_faces=not quest.copies_only,
        ),
        hit=best,
        lines=lines,
        phash_max_distance=settings.phash_max_distance,
        require_face_match=require_face_match,
    )

    record = seal(payload)
    verification_hash = record["integrity"]["verification_hash"]
    ui.ok(
        f"payload canonicalized ({record['integrity']['canonical_length']} bytes, {record['integrity']['algorithm']})"
    )
    ui.field("evidence type", best.evidence_type)
    ui.field("verification hash", verification_hash)

    if signing_key is not None:
        from .trust import sign_record

        sign_record(record, signing_key)
        ui.ok(f"record signed with key {record['signature']['key_id']} (Ed25519)")

    # -- stage 6: anchor ---------------------------------------------------
    if anchor_backend in ("ots", "none"):
        out_path = Path(output) if output else (settings.output_dir / "verification.json")
        if anchor_backend == "ots":
            from .anchors import DEFAULT_CALENDARS, OtsError, submit_digest

            ui.step("Timestamping with OpenTimestamps (sends only the record hash)")
            calendars = [c.strip() for c in settings.ots_calendars.split(",") if c.strip()] or list(DEFAULT_CALENDARS)
            try:
                record["anchor"] = submit_digest(verification_hash, calendars)
            except OtsError as exc:
                ui.fail(str(exc))
                return EXIT_ERROR
            ui.ok(f"accepted by {len(record['anchor']['calendars'])} calendar(s); status: pending")
            ui.info("Bitcoin confirmation takes hours: run 'ots-upgrade --record <file>' later")
        else:
            ui.step("Anchoring skipped (--anchor none): the record is sealed but has no time evidence")
        save_record(record, out_path)
        bundle.write_json("verification.json", record)
        bundle.finalize()
        ui.step("Done")
        ui.field("record", str(out_path))
        ui.field("evidence", str(bundle.dir))
        return EXIT_OK

    if anchor_mode == "batch":
        ui.step("Anchoring deferred (Merkle batch)")
        ui.info("this record is sealed but NOT anchored yet; it will be anchored with others in one transaction")
        ui.info("run:  python -m src.main anchor-batch <record files...>")
        record["anchor"] = {"mode": "merkle_batch", "status": "pending"}
        out_path = Path(output) if output else (settings.output_dir / "verification.json")
        save_record(record, out_path)
        bundle.write_json("verification.json", record)
        bundle.finalize()
        ui.step("Done")
        ui.field("record", str(out_path))
        ui.field("evidence", str(bundle.dir))
        return EXIT_OK

    ui.step("Anchoring on-chain" if not dry_run else "Anchoring (SIMULATED local chain)")
    client = build_chain_client(settings, dry_run=dry_run)
    if dry_run:
        ui.warn("--dry-run: writing to a SIMULATED local file, not a blockchain")
    described = client.describe()
    ui.info(f"network {described.get('network')} (chain id {described.get('chain_id')})")
    ui.info("only the payload hash and a keccak256 URL commitment are sent - not the URL")
    if isinstance(client, EvmChainClient) and client.account is not None:
        try:
            ui.info(f"signer {client.account.address}  balance {client.balance_eth():.6f} ETH")
        except Exception:  # noqa: BLE001
            pass

    anchor = client.register(verification_hash, best.candidate.page_url)
    ui.ok(f"transaction confirmed in block {anchor.block_number}")
    ui.field("tx hash", anchor.tx_hash)
    if anchor.explorer_url:
        ui.field("explorer", anchor.explorer_url)
    if anchor.gas_used:
        ui.field("gas used", f"{anchor.gas_used:,}")

    attach_anchor(record, anchor.to_json())
    out_path = Path(output) if output else (settings.output_dir / "verification.json")
    save_record(record, out_path)
    bundle.write_json("verification.json", record)
    bundle.write_json("anchor.json", anchor.to_json())
    bundle.finalize()

    ui.step("Done")
    ui.field("record", str(out_path))
    ui.field("evidence", str(bundle.dir))
    ui.out()
    ui.out(f"  Verify it with:  python -m src.main verify --record {out_path}")
    return EXIT_OK


# ---------------------------------------------------------------------------
# verify
# ---------------------------------------------------------------------------


def _check(status: str, detail: str = "") -> dict[str, str]:
    return {"status": status, "detail": detail}


def run_verify(
    settings: Settings,
    record_path: str | Path,
    *,
    dry_run: bool = False,
    image_path: str | Path | None = None,
    evidence_dir: str | Path | None = None,
    console: Console | None = None,
    report: dict[str, Any] | None = None,
    trusted_keys: list[str] | None = None,
    require_image: bool = False,
    ots_header_fetcher: Any = None,
    page_copy_path: str | Path | None = None,
) -> int:
    """Verify a record. Returns an exit code and fills *report* (if given).

    Check statuses are ``pass``, ``fail``, ``error`` (the check could not be
    completed) or ``skipped`` (not requested / not reached). ``verified`` is
    returned only when local integrity, the chain anchor and the URL commitment
    all *passed*; an ``error`` anywhere yields ``inconclusive``, never success.
    """
    ui = console or Console()
    report = report if report is not None else {}
    checks: dict[str, dict[str, str]] = {
        "local_integrity": _check("skipped"),
        "signature": _check("skipped", "record is unsigned"),
        "image_binding": _check("skipped", "not requested (pass --image)"),
        "page_copy": _check("skipped", "not requested (pass --page-copy)"),
        "evidence_bundle": _check("skipped", "not requested (pass --evidence-dir)"),
        "merkle_inclusion": _check("skipped", "not a batch-anchored record"),
        "chain_anchor": _check("skipped"),
        "url_commitment": _check("skipped"),
    }
    report.update(
        {"checks": checks, "simulated": False, "test_only": False, "anchor_mode": "single", "bound_to_image": False}
    )
    # Why the time check ended the way it did. "Not timestamped yet" and "the timestamp is wrong" share an
    # exit code by design (neither is time evidence), but a reader must be able to tell them apart:
    # not_checked | none | pending | confirmed | conflict | unavailable
    report["anchor_state"] = "not_checked"

    def finish(status: Status, *, message: str = "") -> int:
        if status is Status.OK:
            report["anchor_state"] = "confirmed"
        elif status is Status.ANCHOR_MISMATCH:
            report["anchor_state"] = "conflict"
        report["verdict"] = _VERDICT_NAMES[status]
        report["exit_code"] = status.exit_code
        if message:
            report["message"] = message
        _verdict(ui, status, report)
        return status.exit_code

    ui.header("Image provenance verification  -  VERIFY")

    record = load_record(record_path)
    payload = record["payload"]
    anchor = record.get("anchor") or {}
    match = payload.get("match") or {}
    matched_url = match.get("matched_url", "")
    report["record_file"] = str(record_path)
    is_attestation = record.get("schema") == ATTESTATION_SCHEMA
    report["evidence_type"] = payload.get("evidence_type") or (
        "none (the record describes one image)" if is_attestation else "unspecified (historical record)"
    )
    report["test_only"] = bool(payload.get("test_mode"))

    ui.step("Record")
    ui.field("file", str(record_path))
    ui.field("schema", str(record.get("schema", "")))
    ui.field("evidence type", str(report["evidence_type"]))
    if not is_attestation:
        ui.field("decision rule", str(match.get("decision_rule", "")))
        ui.field("matched url", str(matched_url))
    ui.field("created at", str(payload.get("created_at", "")))
    if payload.get("test_mode"):
        ui.banner(
            [
                "TEST-ONLY RECORD: produced with a stub engine and/or offline fixture.",
                "It was not made by real face analysis or a real search.",
            ]
        )

    # -- step 1: local self-consistency -----------------------------------
    ui.step("Step 1  -  recomputing the hash from the payload")
    check = check_local_integrity(record)
    report["record_hash"] = check.recomputed_hash or check.stored_hash
    ui.field("algorithm", check.algorithm or "(none)")
    ui.field("stored hash", check.stored_hash or "(none)")
    ui.field("recomputed hash", check.recomputed_hash or "(not computed)")
    for note in check.notes:
        ui.warn(note)

    if not check.ok:
        reason = check.error or "the payload does not match its stored hash"
        checks["local_integrity"] = _check("fail", reason)
        ui.fail(f"INTEGRITY FAILURE  -  {reason}")
        ui.info("this record has been modified since it was sealed, or cannot be checked")
        return finish(Status.LOCAL_HASH_MISMATCH)
    checks["local_integrity"] = _check("pass", "payload matches its stored hash")
    ui.ok("HASH MATCH  -  payload is internally consistent")

    # -- step 2: optional binding to the image on disk ---------------------
    if image_path:
        ui.step("Step 2  -  checking the record against the image file")
        declared = str((payload.get("source_image") or {}).get("sha256", ""))
        actual = sha256_file(image_path)
        ui.field("record image sha256", declared)
        ui.field("file image sha256", actual)
        if declared.lower() != actual.lower():
            checks["image_binding"] = _check("fail", "image digest differs from the record")
            ui.fail("this record does not describe that image file")
            return finish(Status.LOCAL_HASH_MISMATCH)
        checks["image_binding"] = _check("pass", "image file matches source_image.sha256")
        ui.ok("the record describes exactly this image file")
    elif require_image:
        checks["image_binding"] = _check("error", "required (--require-image) but no --image was given")
        ui.fail("image binding is required but no --image was given")
        ui.info("without it this proves a record is self-consistent, not that it describes any image you hold")
        return finish(Status.INCONCLUSIVE, message="image binding required")
    else:
        ui.step("Step 2  -  image binding NOT checked (pass --image to check it)")
        ui.warn("this record is not bound to any image you hold; it only proves the record is unchanged")
    report["bound_to_image"] = checks["image_binding"]["status"] == "pass"

    # -- step 2 (second half): optional binding to the saved page -------------
    if page_copy_path:
        declared = str((payload.get("page_copy") or {}).get("file_sha256", "")).lower()
        if not declared:
            checks["page_copy"] = _check("error", "this record does not describe a saved page")
            ui.fail("a page copy was given, but this record does not describe one")
            return finish(Status.INCONCLUSIVE, message="the record has no page copy to compare with")
        if declared != sha256_file(page_copy_path).lower():
            checks["page_copy"] = _check("fail", "the saved page is not the one the record describes")
            ui.fail("the saved page was changed, or belongs to another record")
            return finish(Status.LOCAL_HASH_MISMATCH)
        checks["page_copy"] = _check("pass", "the saved page matches page_copy.file_sha256")
        ui.ok("the saved page is exactly the one the record describes")

    # -- step 2a: signature --------------------------------------------------
    from .trust import SigningError, check_signature

    try:
        sig = check_signature(record, check.recomputed_hash, trusted_keys)
    except SigningError as exc:
        checks["signature"] = _check("error", str(exc)[:200])
        ui.fail(f"cannot check the signature: {exc}")
        return finish(Status.INCONCLUSIVE, message=str(exc)[:200])
    report["signature"] = {
        "state": sig.state,
        "pinned": sig.pinned,
        "key_id": sig.key_id,
        "public_key": sig.public_key,
    }
    if sig.state == "unsigned":
        ui.step("Step 2a  -  record is unsigned (no author)")
    elif not sig.ok:
        checks["signature"] = _check("fail", sig.detail)
        ui.fail(f"SIGNATURE FAILURE  -  {sig.detail}")
        return finish(Status.LOCAL_HASH_MISMATCH)
    else:
        checks["signature"] = _check("pass", sig.detail)
        ui.step("Step 2a  -  signature")
        ui.ok(f"key {sig.key_id}: {sig.detail}")
        if sig.pinned is None:
            ui.warn("the signer key is not pinned; pass --trusted-key to require a known author")

    # -- step 2b: optional evidence bundle ---------------------------------
    if evidence_dir:
        ui.step("Step 2b  -  checking the evidence bundle against its manifest")
        bundle_check = verify_bundle(evidence_dir, record)
        if not bundle_check.ok:
            checks["evidence_bundle"] = _check("fail", "; ".join(bundle_check.problems)[:300])
            for problem in bundle_check.problems:
                ui.fail(problem)
            ui.info("the manifest alone cannot prove the bundle is pristine; see README")
            return finish(Status.LOCAL_HASH_MISMATCH)
        checks["evidence_bundle"] = _check(
            "pass", f"{bundle_check.files_checked} file(s) match the manifest and the record"
        )
        ui.ok(f"{bundle_check.files_checked} file(s) match the manifest and the record")

    report["anchor_state"] = "none" if not anchor else "unavailable"
    # -- step 3 (alternative): OpenTimestamps -------------------------------
    if anchor.get("mode") == "opentimestamps":
        return _verify_ots_anchor(ui, settings, check, anchor, checks, report, finish, ots_header_fetcher)
    if record.get("schema") == ATTESTATION_SCHEMA and not anchor:
        # An image-only attestation never touches the EVM registry; with no anchor block it has no
        # time evidence at all. (Face-match records keep their hash-lookup behaviour: the registry
        # is permissionless, so a record that lost its anchor block can still be found by hash.)
        checks["chain_anchor"] = _check("fail", "record carries no anchor")
        ui.fail("NOT ANCHORED  -  this record carries no anchor, so it has no time evidence")
        ui.info("it can still be consistent (and signed); it just cannot show it existed by any date")
        return finish(Status.NOT_ANCHORED)

    # -- step 3: the chain ------------------------------------------------
    ui.step("Step 3  -  looking the hash up on-chain")
    if anchor.get("simulated") and not dry_run:
        ui.warn("this record was anchored to the SIMULATED chain; re-checking there")
        dry_run = True
    report["simulated"] = bool(dry_run)

    try:
        # No private key is needed to read: verification is permissionless.
        client = build_chain_client(settings, dry_run=dry_run, require_signer=False)
    except ConfigError:
        raise
    except ChainError as exc:
        checks["chain_anchor"] = _check("error", str(exc)[:300])
        checks["url_commitment"] = _check("error", "not run: chain unavailable")
        ui.fail(f"cannot complete the chain check: {exc}")
        return finish(Status.INCONCLUSIVE, message=str(exc)[:300])

    described = client.describe()
    report["chain"] = {
        k: described.get(k)
        for k in ("network", "chain_id", "contract_address", "registry_version")
        if described.get(k) is not None
    }
    ui.info(f"network {described.get('network')} (chain id {described.get('chain_id')})")
    ui.info(f"contract {described.get('contract_address') or described.get('store')}")

    if anchor.get("mode") == "merkle_batch":
        report["anchor_mode"] = "merkle_batch"
        return _verify_batch_anchor(ui, client, check, matched_url, anchor, checks, report, finish, dry_run)

    try:
        chain_record = client.lookup(check.recomputed_hash)
    except ChainError as exc:
        checks["chain_anchor"] = _check("error", str(exc)[:300])
        checks["url_commitment"] = _check("error", "not run: lookup failed")
        ui.fail(f"chain lookup could not be completed: {exc}")
        ui.info("this is NOT a mismatch and NOT a success; the check did not run")
        return finish(Status.INCONCLUSIVE, message=str(exc)[:300])

    if not chain_record.exists:
        checks["chain_anchor"] = _check("fail", "hash is not registered")
        ui.fail("NOT ANCHORED  -  this hash is not registered on-chain")
        ui.info(
            "either the record was never registered, or its payload was altered and "
            "re-sealed - a re-sealed record is internally consistent but its new hash "
            "was never anchored, which is exactly what the chain is here to catch"
        )
        if anchor.get("tx_hash"):
            ui.info(f"the record claims tx {anchor['tx_hash']}")
        if anchor.get("registry_version") is None and not dry_run:
            ui.info(
                "this record has no registry_version: if it was anchored on an older "
                "(v1) deployment, this build's v2 contract cannot see that registration"
            )
        return finish(Status.NOT_ANCHORED)

    checks["chain_anchor"] = _check("pass", "hash found on-chain")
    ui.ok("ANCHORED  -  hash found on-chain")
    ui.field("submitter", chain_record.submitter)
    ui.field("block number", str(chain_record.block_number))
    ui.field("block timestamp", _fmt_ts(chain_record.timestamp))
    report["chain"].update(
        {
            "submitter": chain_record.submitter,
            "block_number": chain_record.block_number,
            "block_timestamp": chain_record.timestamp,
            "tx_hash": anchor.get("tx_hash", ""),
            "explorer_url": anchor.get("explorer_url", ""),
        }
    )
    if anchor.get("explorer_url"):
        ui.field("explorer", str(anchor["explorer_url"]))

    # Cross-check the URL, so a record cannot keep a valid anchor while
    # pointing the reader at a different post. A check that does not run is
    # NEVER treated as a pass.
    if not isinstance(matched_url, str) or not matched_url:
        checks["url_commitment"] = _check("fail", "record has no matched_url to check")
        ui.fail("the record has no matched_url, so the URL commitment cannot match")
        return finish(Status.ANCHOR_MISMATCH)
    try:
        url_ok = client.matches_url(check.recomputed_hash, matched_url)
    except Exception as exc:  # noqa: BLE001
        checks["url_commitment"] = _check("error", str(exc)[:300])
        ui.fail(f"the URL commitment check could not be completed: {exc}")
        ui.info("the record is anchored, but this record is NOT fully verified")
        return finish(Status.INCONCLUSIVE, message=str(exc)[:300])
    if not url_ok:
        checks["url_commitment"] = _check("fail", "on-chain commitment differs from matched_url")
        ui.fail("the on-chain URL commitment does NOT match the record's matched_url")
        return finish(Status.ANCHOR_MISMATCH)
    checks["url_commitment"] = _check("pass", "keccak256(matched_url) equals the on-chain commitment")
    ui.ok("the on-chain URL commitment matches the record's matched_url")

    claimed_block = anchor.get("block_number")
    if isinstance(claimed_block, int) and claimed_block != chain_record.block_number:
        ui.warn(f"the record claims block {claimed_block} but the chain says {chain_record.block_number}")
        report.setdefault("warnings", []).append("anchor block number differs from the chain")

    return finish(Status.OK)


def _verify_ots_anchor(ui, settings, check, anchor, checks, report, finish, header_fetcher) -> int:
    """Verification for a record anchored with OpenTimestamps (no chain client, no wallet)."""
    from .anchors import DEFAULT_EXPLORERS
    from .anchors.ots import check_ots_anchor, explorer_header_fetcher

    report["anchor_mode"] = "opentimestamps"
    ui.step("Step 3  -  OpenTimestamps proof")
    explorers = tuple(e.strip() for e in settings.ots_explorers.split(",") if e.strip()) or DEFAULT_EXPLORERS
    fetcher = header_fetcher or explorer_header_fetcher(explorers)
    result = check_ots_anchor(anchor, check.recomputed_hash, header_fetcher=fetcher)
    report["ots"] = {
        "state": result.state,
        "block_height": result.block_height,
        "block_time": result.block_time,
        "detail": result.detail,
    }
    report["anchor_state"] = {"bitcoin": "confirmed", "pending": "pending", "error": "unavailable"}.get(
        result.state, "conflict"
    )
    checks["url_commitment"] = _check("skipped", "not applicable to an OpenTimestamps anchor")
    if result.state == "bitcoin":
        checks["chain_anchor"] = _check("pass", result.detail)
        ui.ok(f"ANCHORED  -  the record hash existed by Bitcoin block {result.block_height}")
        ui.field("block time", _fmt_ts(int(result.block_time or 0)))
        ui.info("block header taken from public explorers; verify the .ots with your own node for full independence")
        return finish(Status.OK)
    if result.state == "pending":
        checks["chain_anchor"] = _check("fail", result.detail)
        ui.fail("PENDING  -  stamped, but not confirmed in a Bitcoin block yet")
        ui.info("run 'ots-upgrade --record <file>' after a few hours, then verify again")
        return finish(Status.NOT_ANCHORED)
    if result.state == "error":
        checks["chain_anchor"] = _check("error", result.detail)
        ui.fail(f"cannot complete the Bitcoin check: {result.detail}")
        return finish(Status.INCONCLUSIVE, message=result.detail[:300])
    checks["chain_anchor"] = _check("fail", result.detail)
    ui.fail(f"TIMESTAMP FAILURE  -  {result.detail}")
    return finish(Status.ANCHOR_MISMATCH)


def _verify_batch_anchor(ui, client, check, matched_url, anchor, checks, report, finish, dry_run) -> int:
    """Chain verification for a record anchored through a Merkle batch."""
    ui.step("Step 3b  -  Merkle inclusion, then the batch root on-chain")
    merkle = anchor.get("merkle")
    if not isinstance(merkle, dict):
        report["anchor_state"] = "pending"
        checks["merkle_inclusion"] = _check("fail", "record is pending: no merkle proof yet")
        checks["chain_anchor"] = _check("fail", "batch not anchored yet")
        ui.fail("PENDING  -  this record was queued for a batch that has not been anchored")
        ui.info("run 'anchor-batch' on it, then verify again")
        return finish(Status.NOT_ANCHORED)
    if not isinstance(matched_url, str) or not matched_url:
        checks["merkle_inclusion"] = _check("fail", "record has no matched_url")
        return finish(Status.ANCHOR_MISMATCH)
    from .blockchain.client import url_commitment as _commit

    proof = check_record_proof(check.recomputed_hash, _commit(matched_url), merkle)
    if not proof.ok:
        checks["merkle_inclusion"] = _check("fail", proof.reason)
        checks["url_commitment"] = _check("fail", "not bound: inclusion proof failed")
        ui.fail(f"INCLUSION PROOF FAILED  -  {proof.reason}")
        return finish(Status.ANCHOR_MISMATCH)
    checks["merkle_inclusion"] = _check(
        "pass", f"leaf (hash + URL commitment, recomputed) is in the root; {len(merkle['proof'])}-hash proof"
    )
    ui.ok(f"INCLUSION  -  the record is leaf {merkle['index']} of {merkle['size']} under {proof.root[:18]}...")
    try:
        batch = client.lookup_batch(proof.root)
    except ChainError as exc:
        checks["chain_anchor"] = _check("error", str(exc)[:300])
        ui.fail(f"batch lookup could not be completed: {exc}")
        return finish(Status.INCONCLUSIVE, message=str(exc)[:300])
    if not batch.exists:
        checks["chain_anchor"] = _check("fail", "batch root is not registered")
        ui.fail("NOT ANCHORED  -  the batch root is not registered on-chain")
        return finish(Status.NOT_ANCHORED)
    checks["chain_anchor"] = _check("pass", f"batch root found on-chain (covers {batch.size} records)")
    checks["url_commitment"] = _check("pass", "bound by the Merkle leaf (keccak256(matched_url) is part of it)")
    ui.ok("ANCHORED  -  the batch root is on-chain")
    ui.field("batch size", str(batch.size))
    ui.field("submitter", batch.submitter)
    ui.field("block number", str(batch.block_number))
    ui.field("block timestamp", _fmt_ts(batch.timestamp))
    report.setdefault("chain", {}).update(
        {
            "submitter": batch.submitter,
            "block_number": batch.block_number,
            "block_timestamp": batch.timestamp,
            "tx_hash": anchor.get("tx_hash", ""),
            "explorer_url": anchor.get("explorer_url", ""),
            "batch_root": proof.root,
            "batch_size": batch.size,
        }
    )
    if int(merkle["size"]) != batch.size:
        report.setdefault("warnings", []).append("merkle size in the record differs from the on-chain batch size")
    return finish(Status.OK)


def run_anchor_batch(
    settings: Settings,
    record_paths: list[str | Path],
    *,
    dry_run: bool = False,
    console: Console | None = None,
) -> int:
    """Anchor several sealed records with ONE transaction and write each its inclusion proof."""
    ui = console or Console()
    ui.header("Image provenance verification  -  ANCHOR BATCH")
    settings.validate()
    entries: list[tuple[str, str]] = []
    records: list[tuple[Path, dict]] = []
    from .blockchain.client import url_commitment as _commit

    for rp in record_paths:
        path = Path(rp)
        record = load_record(path)
        check = check_local_integrity(record)
        anchor = record.get("anchor") or {}
        match = (record["payload"].get("match")) or {}
        url = match.get("matched_url")
        if not check.ok:
            ui.fail(f"{path.name}: failed local integrity ({check.error or 'hash mismatch'}); not batching")
            return EXIT_ERROR
        if anchor.get("merkle") or anchor.get("tx_hash"):
            ui.fail(f"{path.name}: already anchored; nothing to do")
            return EXIT_ERROR
        if not isinstance(url, str) or not url:
            ui.fail(f"{path.name}: no matched_url; cannot build its leaf")
            return EXIT_ERROR
        entries.append((check.recomputed_hash, _commit(url)))
        records.append((path, record))
    try:
        plan = build_batch(entries)
    except BatchError as exc:
        ui.fail(str(exc))
        return EXIT_ERROR

    ui.step(f"Batch of {plan.size} record(s)")
    ui.field("merkle root", plan.root)
    client = build_chain_client(settings, dry_run=dry_run)
    if dry_run:
        ui.warn("--dry-run: writing to the SIMULATED local chain, not a blockchain")
    ui.info("one transaction covers every record in this batch")
    anchor_result = client.register_batch(plan.root, plan.size)
    ui.ok(f"transaction confirmed in block {anchor_result.block_number}")
    ui.field("tx hash", anchor_result.tx_hash)
    if anchor_result.explorer_url:
        ui.field("explorer", anchor_result.explorer_url)
    if anchor_result.gas_used:
        ui.field("gas used", f"{anchor_result.gas_used:,}  (~{anchor_result.gas_used // plan.size:,} per record)")
    for index, (path, record) in enumerate(records):
        block = anchor_result.to_json()
        block.pop("url_commitment", None)
        block.update({"mode": "merkle_batch", "merkle": merkle_block(plan, index)})
        attach_anchor(record, block)
        save_record(record, path)
        ui.ok(f"{path.name}: leaf {index} of {plan.size}, {len(plan.proofs[index])}-hash proof written")
    ui.out()
    ui.out("  Verify any of them with:  python -m src.main verify --record <file>")
    return EXIT_OK


def _fmt_ts(timestamp: int) -> str:
    if not timestamp:
        return "0"
    return f"{timestamp}  ({datetime.fromtimestamp(timestamp, tz=timezone.utc):%Y-%m-%d %H:%M:%S} UTC)"


def _verdict(ui: Console, status: Status, report: dict[str, Any]) -> None:
    checks = report.get("checks", {})
    ui.out()
    ui.rule()
    if status is Status.OK:
        if report.get("anchor_mode") == "opentimestamps":
            ui.out(f"  {ui.tick} RECORD VERIFIED: UNMODIFIED, TIMESTAMPED ON BITCOIN (OpenTimestamps)")
        else:
            ui.out(f"  {ui.tick} RECORD VERIFIED: UNMODIFIED, ANCHORED, URL COMMITMENT MATCHES")
        passed = [n for n, c in checks.items() if c["status"] == "pass"]
        ui.out(f"    Passed: {', '.join(n.replace('_', ' ') for n in passed)}.")
        if not report.get("bound_to_image"):
            ui.out("    NOT bound to an image: pass --image to check the record describes your file.")
        not_run = [n for n, c in checks.items() if c["status"] == "skipped"]
        if not_run:
            ui.out(f"    Not checked: {', '.join(not_run)}.")
        ui.out("    This shows the record is unchanged since it was registered. It does")
        ui.out("    not prove the underlying claim (see 'What this does not prove').")
        if report.get("simulated"):
            ui.out()
            ui.out("    SIMULATED: this was checked against a local JSON file, NOT a")
            ui.out("    blockchain. It is a rehearsal, not an on-chain anchor.")
        if report.get("test_only"):
            ui.out("    TEST-ONLY: the record itself came from a stub engine/fixture.")
    elif status is Status.LOCAL_HASH_MISMATCH:
        ui.out(f"  {ui.cross} RECORD FAILED LOCAL CHECKS (modified, wrong image, or unverifiable)")
    elif status is Status.NOT_ANCHORED:
        ui.out(f"  {ui.cross} RECORD IS NOT ANCHORED ON-CHAIN")
    elif status is Status.INCONCLUSIVE:
        ui.out("  ? VERIFICATION INCONCLUSIVE: a required check could not be completed")
        for name, check in checks.items():
            if check["status"] == "error":
                ui.out(f"    - {name}: {check['detail'][:100]}")
        ui.out("    Nothing is claimed either way. Fix the cause and re-run.")
    else:
        ui.out(f"  {ui.cross} RECORD CONFLICTS WITH THE ON-CHAIN ANCHOR")
    ui.out(f"    exit code {status.exit_code}")
    ui.rule()
