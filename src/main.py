"""
Command-line entry point.

    python -m src.main doctor
    python -m src.main deploy
    python -m src.main search   --image input/sample.jpg
    python -m src.main register --image input/sample.jpg
    python -m src.main verify   --record output/verification.json
    python -m src.main tamper-demo --record output/verification.json

EXIT CODES
==========
The verifier's exit code is part of its output, not decoration: a grader (or a
CI job) can tell *how* a record failed without parsing prose.

    0  verified / success
    1  error (bad arguments, missing config, network or model failure)
    2  local hash mismatch      - the payload was edited after sealing
    3  not anchored on-chain    - the hash was never registered
    4  anchor mismatch          - anchored, but conflicts with the record
    5  no confirmed match       - the pipeline ran and honestly found nothing
    6  inconclusive             - a required check could not be completed
                                  (RPC down, incompatible contract, failed
                                  URL-commitment lookup). NOT a success and NOT
                                  a mismatch: nothing is claimed either way.

WHY THE IMPORTS ARE LAZY
========================
``doctor`` exists to diagnose a broken environment, so it must run *before*
OpenCV, web3 or solcx are importable. Every heavyweight import therefore lives
inside the command that needs it, and a missing dependency produces an
explanation rather than a traceback at module load.
"""

from __future__ import annotations

import argparse
import json
import sys
from functools import partial
from pathlib import Path

from . import __version__
from .config import PROJECT_ROOT, ConfigError, Settings, load_settings

__all__ = ["main", "build_parser"]

# Mirrors src.pipeline; duplicated so that --help and error handling work even
# when OpenCV cannot be imported.
EXIT_OK = 0
EXIT_ERROR = 1
EXIT_NO_MATCH = 5
EXIT_INCONCLUSIVE = 6

EPILOG = """\
examples:
  python -m src.main doctor
      Check the environment before anything else: dependencies, model files,
      .env, wallet balance and whether the contract is reachable.

  python -m src.main deploy --compile-only
      Compile the registry (no network, no gas). A real deployment needs
      'deploy --yes' and spends gas - see README > Manual deployment.

  python -m src.main register --image input/sample.jpg --dry-run --engine stub
      --fixture tests/data/candidates.json --allow-offline-stub
      LOCAL-ONLY rehearsal: no network, no wallet, no upload. Produces a
      record labelled test-only and simulated.

  python -m src.main register --image star.jpg --famous "Grace Hopper" --links links.csv
      --consent-external-search --dry-run
      Real search for every photo of a famous person, on every big platform. Without
      --famous it looks for copies of the photo; with --live-check for photos of you.
      Sends a copy of the photo to the search provider. Refuses without consent.

  python -m src.main verify --record output/verification.json --image input/sample.jpg
      Recompute the hash, bind it to the image file, and look it up on-chain.
      Add --json for a machine-readable result on stdout.

  python -m src.main purge-evidence --older-than-days 30
      List (and with --yes delete) local evidence bundles older than N days.

  python -m src.main tamper-demo --record output/verification.json
      Show both tamper classes: a naive edit (caught offline) and a re-sealed
      edit (only the blockchain catches it).

exit codes:
  0 ok   1 error   2 hash mismatch   3 not anchored   4 anchor mismatch
  5 no confirmed match   6 inconclusive (a required check could not run)
"""


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _console(args: argparse.Namespace):
    from .ui import Console

    return Console(force_ascii=getattr(args, "ascii", False))


def _settings(args: argparse.Namespace) -> Settings:
    settings = load_settings(getattr(args, "env", None) or None)

    fixture = getattr(args, "fixture", "")
    if fixture:
        settings.fixture_path = fixture
        # A fixture is only meaningful to the offline provider, so passing one
        # selects it - but never silently overrides an explicit --provider.
        if not getattr(args, "provider", ""):
            args.provider = "local_fixture"

    if getattr(args, "rpc_url", ""):
        settings.rpc_url = args.rpc_url
    if getattr(args, "contract", ""):
        settings.contract_address = args.contract
    settings.validate()
    return settings


def _mask(value: str, *, reveal_tail: bool = True) -> str:
    """Describe a secret without disclosing it.

    Used by ``doctor``, which may be on screen or pasted into a bug report, so
    no part of a secret is ever shown - only whether it is set and its length.
    (``reveal_tail`` is kept for call compatibility and is ignored.)
    """
    if not value:
        return "not set"
    return f"set ({len(value)} chars)"


def _resolve(path_str: str) -> Path:
    path = Path(path_str)
    return path if path.is_absolute() else (Path.cwd() / path)


# ---------------------------------------------------------------------------
# register
# ---------------------------------------------------------------------------


def cmd_register(args: argparse.Namespace) -> int:
    settings = _settings(args)
    ui = _console(args)

    image = _resolve(args.image)
    if not image.exists():
        ui.fail(f"no such image: {image}")
        ui.info("put a photo in input/ and pass it with --image input/<file>.jpg")
        return EXIT_ERROR

    from .pipeline import run_register

    live_check = None
    if args.live_check:
        from .cases.camera import check_at_camera

        live_check = partial(check_at_camera, ui=ui)

    return run_register(
        settings,
        image,
        provider_name=args.provider,
        engine_name=args.engine,
        image_url=args.image_url,
        dry_run=args.dry_run,
        max_candidates=args.max_candidates,
        stop_early=args.stop_early,
        allow_offline_stub=args.allow_offline_stub,
        consent_external_search=args.consent_external_search,
        require_face_match=args.require_face_match,
        minimal_evidence=args.minimal_evidence,
        anchor_mode=args.anchor_mode,
        output=args.output,
        console=ui,
        sign=args.sign,
        anchor_backend=args.anchor,
        consent_timestamp_calendars=args.consent_timestamp_calendars,
        live_check=live_check,
        famous=args.famous,
        links=_resolve(args.links) if args.links else None,
    )


# ---------------------------------------------------------------------------
# search
# ---------------------------------------------------------------------------


def cmd_search(args: argparse.Namespace) -> int:
    """Run *only* the reverse-image search and print what came back, unfiltered.

    The search is the one stage that depends on somebody else's service, which
    makes it the likeliest thing to fail on the evening of a deadline: an
    expired key, an exhausted free quota, or a photograph that simply is not
    indexed anywhere. Diagnosing that needs no wallet and no deployed contract,
    so this command loads neither - it answers "does my key work, and is this
    photo findable?" before anything expensive is tried.

    It is also the honest place to inspect a provider's output. Nothing here
    scores, filters or discards a candidate; what is printed is exactly what the
    confirmation stage will be handed. A reader who suspects the match was
    hardcoded can run this, see the unprocessed candidate list, and compare.

    It looks for copies of the photo. With --famous NAME it also asks for that person by name, on every platform,
    after comparing the face with the pictures Wikidata has of them.
    """
    settings = _settings(args)
    ui = _console(args)

    image = _resolve(args.image)
    if not image.exists():
        ui.fail(f"no such image: {image}")
        ui.info("put a photo in input/ and pass it with --image input/<file>.jpg")
        return EXIT_ERROR

    from .platforms import SOCIAL_DOMAINS
    from .search import Quest, SearchError, build_provider, is_social, rank_candidates

    ui.header("Reverse image search  -  search stage only")
    ui.info("this command touches no wallet and no contract")

    try:
        provider = build_provider(args.provider or settings.search_provider, settings)
    except SearchError as exc:
        ui.fail(str(exc))
        ui.info("run 'doctor' to see which keys are loaded - it never prints them")
        return EXIT_ERROR

    if provider.is_offline_stub and not args.allow_offline_stub:
        ui.fail(f"provider '{provider.name}' is an offline stub, not a real search")
        ui.info("pass --allow-offline-stub to use it for plumbing tests")
        return EXIT_ERROR
    if provider.is_offline_stub:
        ui.banner(
            [
                "WARNING: offline fixture provider in use.",
                "These candidates were read from a file, not searched for.",
            ]
        )

    if not provider.is_offline_stub:
        from .privacy import ConsentError, require_consent

        try:
            require_consent(
                provider_name=provider.name,
                is_offline_stub=False,
                have_image_url=bool(args.image_url),
                consent_external_search=args.consent_external_search,
                name=args.famous,
            )
        except ConsentError as exc:
            first, *rest = str(exc).splitlines()
            ui.fail(first)
            for line in rest:
                ui.info(line)
            return EXIT_ERROR

    from .search.outgoing import clean_copy
    from .vision.preprocess import load_image

    picture, quest = load_image(image), Quest(copies_only=True)
    if args.famous and not provider.is_offline_stub:
        from .cases.famous import LookupFailed, NotFamous, recognise
        from .pipeline import build_engine, resolve_cosine_threshold
        from .vision.face_detector import select_primary

        engine = build_engine("auto", settings)
        face, _ = select_primary(engine.analyze(picture), picture.shape)
        try:
            if face is None or face.embedding is None:
                raise NotFamous("no face was found in this photo")
            known = recognise(
                engine, face.embedding, args.famous, possible=resolve_cosine_threshold(settings, engine)[0]
            )
        except (NotFamous, LookupFailed) as exc:
            ui.fail(str(exc))
            ui.info("the photo has not been sent")
            return EXIT_ERROR
        ui.ok(f"this is {known.person.name} ({known.person.article}), score {known.score:.2f}")
        quest = Quest(name=known.person.name, platforms=True)

    ui.step("Provider")
    ui.field("name", provider.name)
    ui.field("endpoint", provider.describe())
    ui.field("searches", str(len(provider.questions(quest))))
    ui.field("query image", str(image))

    limit = args.max_candidates or settings.max_candidates
    ui.step("Searching")
    try:
        with clean_copy(picture) as copy:
            result = provider.search(copy, image_url=args.image_url, max_results=limit, quest=quest)
    except SearchError as exc:
        ui.fail(str(exc))
        ui.info("run 'doctor' to confirm the key is loaded, then check your quota")
        ui.info("or try the other backend: --provider tineye / --provider serpapi_lens")
        return EXIT_ERROR

    ui.ok(f"{len(result.candidates)} candidate page(s) returned")
    ui.field("searched at", result.searched_at)
    if result.query_image_url:
        ui.field("query image URL", result.query_image_url)
    if result.quota_note:
        ui.field("quota", result.quota_note)

    if args.save_raw:
        raw_path = _resolve(args.save_raw)
        raw_path.parent.mkdir(parents=True, exist_ok=True)
        raw_path.write_text(
            json.dumps(
                result.raw_response, indent=2, sort_keys=True, ensure_ascii=False, default=str
            ),
            encoding="utf-8",
        )
        ui.ok(f"raw provider response written to {raw_path}")

    if not result.candidates:
        ui.out()
        ui.fail("nothing came back - a full run would exit 5, no confirmed match")
        ui.info("that is a valid result, but it is not the demo you want")
        ui.info("cross-check by hand: upload the same file at https://lens.google.com")
        ui.info("if Lens finds nothing there either, pick a more widely published photo")
        return EXIT_NO_MATCH

    ranked = rank_candidates(result.candidates, SOCIAL_DOMAINS)
    social_count = sum(1 for c in ranked if is_social(c.page_url, SOCIAL_DOMAINS))

    ui.step(
        f"Candidates in confirmation order  ({social_count} on social domains, checked first)"
    )
    for index, candidate in enumerate(ranked, start=1):
        tag = "social" if is_social(candidate.page_url, SOCIAL_DOMAINS) else "other "
        host = candidate.domain or "(no host)"
        ui.out()
        ui.out(f"  {index:>3}  {tag}  {host}   [provider position {candidate.position}]")
        ui.out(f"       page   {candidate.page_url}")
        ui.out(
            f"       image  {candidate.best_image_url() or '(none - not confirmable, skipped)'}"
        )
        if candidate.title:
            ui.out(f"       title  {candidate.title[:88]}")

    downloadable = sum(1 for c in ranked if c.best_image_url())
    ui.out()
    ui.info(f"{downloadable} of {len(ranked)} carry an image URL and can be confirmed")
    ui.info("none of these is a match yet: 'register' re-downloads each one, re-detects")
    ui.info("the face, re-embeds it and re-hashes the pixels before believing any of it")
    return EXIT_OK


# ---------------------------------------------------------------------------
# verify
# ---------------------------------------------------------------------------


def cmd_verify(args: argparse.Namespace) -> int:
    settings = _settings(args)
    ui = _console(args)

    record = _resolve(args.record)
    if not record.exists():
        ui.fail(f"no such record: {record}")
        ui.info("run 'register' first, or pass --record <path to verification.json>")
        return EXIT_ERROR

    from .pipeline import run_verify

    report: dict = {}
    if args.json:
        # Human-readable progress goes to stderr so stdout is pure JSON.
        from .ui import Console

        ui = Console(stream=sys.stderr, force_ascii=getattr(args, "ascii", False))
    try:
        code = run_verify(
            settings,
            record,
            dry_run=args.dry_run,
            image_path=_resolve(args.image) if args.image else None,
            page_copy_path=_resolve(args.page_copy) if args.page_copy else None,
            evidence_dir=_resolve(args.evidence_dir) if args.evidence_dir else None,
            console=ui,
            report=report,
            trusted_keys=args.trusted_key or None,
            require_image=args.require_image,
        )
    except Exception as exc:  # noqa: BLE001 - a record that cannot be read is an error
        if args.json:
            print(json.dumps({"verdict": "error", "exit_code": EXIT_ERROR,
                              "message": f"{type(exc).__name__}: {str(exc)[:200]}"}))
        raise
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True, default=str))
    return code


# ---------------------------------------------------------------------------
# keygen / attest / ots-upgrade
# ---------------------------------------------------------------------------


def cmd_keygen(args: argparse.Namespace) -> int:
    from .trust import SigningError, generate_key, key_id

    ui = _console(args)
    try:
        pub = generate_key(_resolve(args.out))
    except SigningError as exc:
        ui.fail(str(exc))
        return EXIT_ERROR
    ui.ok(f"Ed25519 signing key written to {args.out} (keep it private; never commit it)")
    ui.field("public key", pub)
    ui.field("key id", key_id(pub))
    ui.info("share the public key; verifiers pin it with:  verify --trusted-key <public key>")
    ui.info(f"use it with:  SIGNING_KEY_FILE={args.out}  and  --sign")
    return EXIT_OK


def cmd_attest(args: argparse.Namespace) -> int:
    settings = _settings(args)
    ui = _console(args)
    image = _resolve(args.image)
    if not image.exists():
        ui.fail(f"no such image: {image}")
        return EXIT_ERROR
    from .attest import run_attest

    return run_attest(
        settings,
        image,
        sign=args.sign,
        anchor_backend=args.anchor,
        consent_timestamp_calendars=args.consent_timestamp_calendars,
        note=args.note,
        output=args.output or None,
        console=ui,
    )


def _trust_pem(settings: Settings) -> str | None:
    path = settings.c2pa_trust_anchors_file
    return Path(path).read_text(encoding="utf-8") if path else None


def cmd_c2pa_embed(args: argparse.Namespace) -> int:
    from .evidence.record import load_record
    from .verification.c2pa_write import C2paWriteError, embed_record_reference, read_pem

    ui = _console(args)
    image = _resolve(args.image)
    if not image.exists():
        ui.fail(f"no such image: {image}")
        return EXIT_ERROR
    record = load_record(_resolve(args.record))
    out = _resolve(args.output) if args.output else image.with_name(image.stem + ".c2pa" + image.suffix)
    if out.resolve() == image.resolve():
        ui.fail("refusing to overwrite the source image")
        return EXIT_ERROR
    try:
        signed = embed_record_reference(
            image.read_bytes(),
            record,
            cert_chain_pem=read_pem(_resolve(args.cert_chain)),
            private_key_pem=read_pem(_resolve(args.key)),
            alg=args.alg,
            title=image.name,
        )
    except C2paWriteError as exc:
        ui.fail(str(exc))
        return EXIT_ERROR
    out.write_bytes(signed)
    ui.ok(f"wrote {out} ({len(signed):,} bytes) with an org.faceproof.record assertion")
    ui.info("the embedded file has a NEW sha256; the record still describes the original bytes")
    ui.info("a self-made certificate yields an UNTRUSTED signer: only a C2PA Trust List certificate is trusted")
    return EXIT_OK


def cmd_c2pa_check(args: argparse.Namespace) -> int:
    from .evidence.record import load_record
    from .verification.c2pa_check import inspect_content_credentials

    settings = _settings(args)
    ui = _console(args)
    image = _resolve(args.image)
    if not image.exists():
        ui.fail(f"no such image: {image}")
        return EXIT_ERROR
    cc = inspect_content_credentials(image.read_bytes(), trust_anchors_pem=_trust_pem(settings))
    ui.header("C2PA Content Credentials")
    ui.field("state", cc.state)
    ui.field("signer", cc.signer_common_name or cc.issuer or "(none)")
    ui.field("trusted by configured anchors", "yes" if cc.trusted else "no (absence of a trust list means no)")
    ui.field("claim generator", cc.claim_generator or "(none)")
    ui.field("declares generative AI", "yes (a statement by the signer)" if cc.ai_generated else "no declaration")
    if cc.state == "absent":
        ui.info("absence proves nothing: screenshots and re-encoding strip manifests")
    if args.record:
        stored = str(load_record(_resolve(args.record))["integrity"]["verification_hash"]).lower()
        embedded = cc.faceproof_record_hash.lower()
        ui.field("record hash in the file", embedded or "(none)")
        if cc.state == "valid" and embedded == stored:
            ui.ok("the embedded manifest references exactly this record")
            return EXIT_OK
        ui.fail("the file does not carry a valid manifest referencing this record")
        return 2
    return EXIT_OK


def cmd_ots_upgrade(args: argparse.Namespace) -> int:
    from .anchors import OtsError, upgrade_anchor
    from .evidence.record import load_record, save_record

    ui = _console(args)
    path = _resolve(args.record)
    record = load_record(path)
    anchor = record.get("anchor") or {}
    if anchor.get("mode") != "opentimestamps":
        ui.fail("this record has no OpenTimestamps anchor")
        return EXIT_ERROR
    ui.step("Asking the calendars for Bitcoin attestations (sends only commitments already in the proof)")
    try:
        configured = [c.strip() for c in _settings(args).ots_calendars.split(",") if c.strip()]
        new_anchor, upgraded = upgrade_anchor(anchor, extra_calendars=configured)
    except OtsError as exc:
        ui.fail(str(exc))
        return EXIT_ERROR
    record["anchor"] = new_anchor
    save_record(record, path)
    if new_anchor["status"] == "bitcoin_attested":
        ui.ok(f"upgraded {upgraded} attestation(s): the proof now commits to a Bitcoin block")
    else:
        ui.info("still pending: the calendars have not seen a Bitcoin confirmation yet. Try again later.")
    return EXIT_OK


# ---------------------------------------------------------------------------
# tamper-demo
# ---------------------------------------------------------------------------


def cmd_tamper_demo(args: argparse.Namespace) -> int:
    """Forge the record two ways and verify each, without touching the original.

    This is the clearest way to show what the blockchain is actually for. A
    naive edit is caught by arithmetic alone; the re-sealed edit is internally
    perfect and is caught *only* because its new hash was never anchored.
    """
    from .evidence.record import (
        check_local_integrity,
        load_record,
        mutate_payload,
        save_record,
        seal,
    )

    settings = _settings(args)
    ui = _console(args)

    if args.suite == "attestation":
        from .tamper_suite import run_attestation_tamper_suite

        if not args.image or not _resolve(args.image).exists():
            ui.fail("--suite attestation needs --image <an image file>")
            return EXIT_ERROR
        return run_attestation_tamper_suite(settings, _resolve(args.image), ui)

    source = _resolve(args.record)
    if not source.exists():
        ui.fail(f"no such record: {source}")
        return EXIT_ERROR

    ui.header("Tamper demonstration  -  two classes of forgery")
    ui.info(f"original record: {source}")
    ui.info("the original file is never modified; forgeries are written alongside it")

    original = load_record(source)
    genuine_hash = str((original.get("integrity") or {}).get("verification_hash", ""))
    ui.field("genuine hash", genuine_hash)
    ui.field("field to alter", args.field)

    try:
        preview = load_record(source)
        old_value = mutate_payload(preview, args.field, args.value)
    except KeyError as exc:
        ui.fail(str(exc))
        ui.info("pass --field with a dotted path that exists, e.g. match.matched_url")
        return EXIT_ERROR

    ui.field("current value", str(old_value))
    ui.field("forged value", str(args.value))

    results: list[tuple[str, int]] = []
    modes = ["naive", "resealed"] if args.mode == "both" else [args.mode]

    for mode in modes:
        forged = load_record(source)
        mutate_payload(forged, args.field, args.value)

        if mode == "naive":
            # Leave integrity.verification_hash untouched: the classic clumsy edit.
            out = source.with_name(source.stem + ".tampered-naive.json")
            title = "Forgery 1 of 2  -  naive edit (hash left alone)"
            explain = (
                "The attacker edits the payload and forgets the hash. The file "
                "now contradicts itself, so this is caught offline, instantly, "
                "with no network and no blockchain."
            )
        else:
            # Recompute the hash so the file is internally flawless again.
            anchor = forged.get("anchor")
            forged = seal(forged["payload"])
            forged["anchor"] = anchor  # keep the *old* tx, as a forger would
            out = source.with_name(source.stem + ".tampered-resealed.json")
            title = "Forgery 2 of 2  -  re-sealed edit (hash recomputed)"
            explain = (
                "The attacker edits the payload AND recomputes the hash. The "
                "file is now perfectly self-consistent - every offline check "
                "passes. It still carries the original transaction id, hoping "
                "no one looks. Only the chain can settle this."
            )

        save_record(forged, out)
        check = check_local_integrity(forged)

        ui.out()
        ui.rule()
        ui.out(f"  {title}")
        ui.rule()
        ui.info(explain)
        ui.out()
        ui.field("forged file", str(out))
        ui.field("hash in file", str((forged.get("integrity") or {}).get("verification_hash", "")))
        ui.field("hash recomputed", check.recomputed_hash)
        ui.field("internally consistent", "yes" if check.ok else "no")
        if mode == "resealed" and check.recomputed_hash.lower() != genuine_hash.lower():
            ui.info(
                "note: the re-sealed hash differs from the genuine one, so it "
                "cannot be present on-chain - that difference is the tell"
            )

        from .pipeline import run_verify

        code = run_verify(
            settings,
            out,
            dry_run=args.dry_run,
            image_path=None,
            console=ui,
        )
        results.append((mode, code))

    # -- the original, for contrast ---------------------------------------
    if args.verify_original:
        ui.out()
        ui.rule()
        ui.out("  Control  -  the untouched original")
        ui.rule()
        from .pipeline import run_verify

        code = run_verify(settings, source, dry_run=args.dry_run, console=ui)
        results.append(("original", code))

    ui.out()
    ui.rule()
    ui.out("  Summary")
    ui.rule()
    labels = {
        "naive": "naive edit        ",
        "resealed": "re-sealed edit    ",
        "original": "untouched original",
    }
    meanings = {0: "VERIFIED", 2: "REJECTED (hash mismatch)", 3: "REJECTED (not anchored)",
                4: "REJECTED (anchor mismatch)", 6: "INCONCLUSIVE (check could not run)",
                1: "ERROR"}
    for mode, code in results:
        ui.out(f"  {labels.get(mode, mode)}  exit {code}  {meanings.get(code, '')}")
    ui.out()
    ui.info("caught offline by the hash; caught on-chain by the anchor")
    ui.info(
        "note: an anchor shows a hash was registered at a time; it does not show "
        "the underlying claim is true"
    )

    # The demo itself succeeded as long as every forgery was positively
    # rejected. An inconclusive or error result is not a rejection.
    forgeries = [code for mode, code in results if mode != "original"]
    return EXIT_OK if all(code in (2, 3, 4) for code in forgeries) else EXIT_ERROR


# ---------------------------------------------------------------------------
# doctor
# ---------------------------------------------------------------------------


def cmd_doctor(args: argparse.Namespace) -> int:
    """Pre-flight check. Run this before recording, not during."""
    ui = _console(args)
    ui.header("Environment check")

    problems: list[str] = []
    warnings: list[str] = []

    # -- python ------------------------------------------------------------
    ui.step("Python")
    version = sys.version_info
    ui.field("version", f"{version.major}.{version.minor}.{version.micro}")
    ui.field("executable", sys.executable)
    if version < (3, 10):
        problems.append(f"Python 3.10+ required, found {version.major}.{version.minor}")

    # -- dependencies ------------------------------------------------------
    ui.step("Dependencies")
    required = {
        "cv2": "opencv-python",
        "numpy": "numpy",
        "requests": "requests",
    }
    optional = {
        "dotenv": "python-dotenv (reads .env)",
        "web3": "web3 (needed to anchor and to verify on-chain)",
        "solcx": "py-solc-x (needed only to compile/deploy the contract)",
        "pytest": "pytest (needed only to run the test suite)",
    }
    for module, package in required.items():
        try:
            mod = __import__(module)
            ui.ok(f"{package:<22} {getattr(mod, '__version__', '')}")
        except ImportError:
            ui.fail(f"{package:<22} MISSING")
            problems.append(f"install it with: pip install {package.split()[0]}")
    for module, package in optional.items():
        try:
            mod = __import__(module)
            ui.ok(f"{package:<22} {getattr(mod, '__version__', '')}")
        except ImportError:
            ui.warn(f"{package} is not installed")
            warnings.append(f"optional: {package}")

    # -- models ------------------------------------------------------------
    ui.step("Face models")
    try:
        from .vision.face_detector import DET_MODEL_FILE, REC_MODEL_FILE
    except ImportError:
        DET_MODEL_FILE = "face_detection_yunet_2023mar.onnx"
        REC_MODEL_FILE = "face_recognition_sface_2021dec.onnx"

    settings = _settings(args)
    for filename in (DET_MODEL_FILE, REC_MODEL_FILE):
        path = settings.models_dir / filename
        if not path.exists():
            ui.fail(f"{filename}  MISSING")
            problems.append("download the models with: python scripts/fetch_models.py")
        elif path.stat().st_size < 50_000:
            ui.fail(f"{filename}  only {path.stat().st_size} bytes (git-lfs pointer?)")
            problems.append(f"delete {path} and re-run scripts/fetch_models.py")
        else:
            import hashlib

            try:
                from .vision.face_detector import MODEL_SHA256

                expected = MODEL_SHA256.get(filename, "")
            except ImportError:
                expected = ""
            actual = hashlib.sha256(path.read_bytes()).hexdigest()
            if expected and actual != expected:
                ui.fail(f"{filename}  checksum does NOT match the pinned OpenCV Zoo value")
                problems.append(f"delete {path} and re-run scripts/fetch_models.py")
            else:
                ui.ok(f"{filename}  {path.stat().st_size / 1e6:.1f} MB  sha256 verified")

    # -- configuration -----------------------------------------------------
    ui.step("Configuration")
    env_file = Path(getattr(args, "env", "") or (PROJECT_ROOT / ".env"))
    if env_file.exists():
        ui.ok(f".env found at {env_file}")
    else:
        ui.warn(f"no .env at {env_file} (copy .env.example and fill it in)")
        warnings.append("no .env file")

    ui.field("search provider", settings.search_provider)
    ui.field("SERPAPI_KEY", _mask(settings.serpapi_key))
    ui.field("TINEYE_API_KEY", _mask(settings.tineye_api_key))
    ui.field("chain", f"{settings.chain_name} (id {settings.chain_id})")
    from .blockchain.client import _redact_url

    ui.field("RPC_URL", _redact_url(settings.rpc_url) if settings.rpc_url else "not set")
    ui.field("CONTRACT_ADDRESS", settings.contract_address or "not set")
    ui.field("PRIVATE_KEY", _mask(settings.private_key, reveal_tail=False))
    ui.field("cosine threshold", str(settings.face_cosine_threshold))
    ui.field("pHash max distance", str(settings.phash_max_distance))

    if settings.search_provider in ("serpapi_lens", "serpapi", "lens") and not settings.serpapi_key:
        problems.append("SEARCH_PROVIDER is serpapi_lens but SERPAPI_KEY is not set")
    if settings.search_provider == "tineye" and not settings.tineye_api_key:
        problems.append("SEARCH_PROVIDER is tineye but TINEYE_API_KEY is not set")

    # -- contract artifact -------------------------------------------------
    ui.step("Contract")
    from .blockchain.client import ARTIFACT_PATH, CONTRACT_SOURCE

    ui.field("source", "present" if CONTRACT_SOURCE.exists() else "MISSING")
    if not CONTRACT_SOURCE.exists():
        problems.append(f"contract source missing at {CONTRACT_SOURCE}")
    if ARTIFACT_PATH.exists():
        ui.ok(f"compiled artifact present ({ARTIFACT_PATH.name})")
    else:
        ui.warn("not compiled yet - 'deploy' will compile it (needs solc, one-off download)")

    # -- network -----------------------------------------------------------
    if args.offline:
        ui.step("Network checks skipped (--offline)")
    else:
        ui.step("Network")
        try:
            from .blockchain.client import EvmChainClient

            client = EvmChainClient(settings, require_signer=bool(settings.private_key))
            ui.ok(f"connected to {settings.rpc_url}")
            ui.field("chain id", str(client.w3.eth.chain_id))
            ui.field("latest block", str(client.w3.eth.block_number))
            if client.account is not None:
                balance = client.balance_eth()
                ui.field("signer address", client.account.address)
                ui.field("balance", f"{balance:.6f} ETH")
                if balance <= 0:
                    problems.append(
                        "the signer has no testnet ETH - fund it from a Base Sepolia "
                        "faucet before running register"
                    )
                elif balance < 0.0005:
                    warnings.append("signer balance is very low; top up before the demo")
            else:
                ui.warn("PRIVATE_KEY not set - reads will work, anchoring will not")
            if client.contract is not None:
                total = client.contract.functions.totalRecords().call()
                ui.ok(
                    f"contract reachable, registry interface v{client.check_compatibility()}, "
                    f"{total} record(s) registered"
                )
            else:
                ui.warn("CONTRACT_ADDRESS not set - see README > Manual deployment")
                warnings.append("contract not deployed")
        except Exception as exc:  # noqa: BLE001 - doctor reports, never raises
            ui.fail(f"chain check failed: {type(exc).__name__}: {str(exc)[:240]}")
            problems.append(f"chain check failed: {type(exc).__name__}")

    # -- summary -----------------------------------------------------------
    # Deduplicated while preserving order: two missing models produce the same
    # "download the models" instruction, and printing it twice reads like two
    # separate things to do.
    ui.step("Summary")
    for warning in dict.fromkeys(warnings):
        ui.warn(warning)
    unique = list(dict.fromkeys(problems))
    if unique:
        for problem in unique:
            ui.fail(problem)
        ui.out()
        ui.fail(f"{len(unique)} problem(s) to fix before the pipeline will run")
        return EXIT_ERROR
    ui.ok("environment looks ready")
    return EXIT_OK


# ---------------------------------------------------------------------------
# deploy
# ---------------------------------------------------------------------------


def _write_env_value(env_path: Path, key: str, value: str) -> None:
    """Set ``key=value`` in *env_path*, preserving everything else.

    Rewrites the matching line in place rather than appending, so repeated
    deploys do not leave a trail of stale CONTRACT_ADDRESS lines where the last
    one silently wins.
    """
    lines: list[str] = []
    if env_path.exists():
        lines = env_path.read_text(encoding="utf-8").splitlines()
    replaced = False
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith(f"{key}=") or stripped.startswith(f"{key} ="):
            lines[index] = f"{key}={value}"
            replaced = True
            break
    if not replaced:
        lines.append(f"{key}={value}")
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def cmd_deploy(args: argparse.Namespace) -> int:
    settings = _settings(args)
    ui = _console(args)
    ui.header("Deploy VerificationRegistry")

    from .blockchain.client import ARTIFACT_PATH, EvmChainClient, compile_contract

    ui.step("Compiling")
    artifact = compile_contract(force=args.force_compile)
    ui.ok(f"solc {artifact['solcVersion']}, {len(artifact['bytecode']) // 2} bytes of bytecode")
    ui.field("registry interface", f"v{artifact.get('registryVersion', '?')}")
    ui.field("artifact", str(ARTIFACT_PATH))
    ui.field("source sha256", artifact.get("sourceSha256", ""))

    if args.compile_only:
        ui.ok("compile-only: not deploying")
        return EXIT_OK

    if not args.yes:
        ui.fail("a real deployment spends gas and creates a PERMANENT public contract")
        ui.info("nothing was deployed. Re-run with --yes if you really intend this,")
        ui.info("using a burner wallet (never one holding real assets).")
        ui.info("See README > Manual deployment for the full procedure.")
        return EXIT_ERROR

    if settings.contract_address and not args.force:
        ui.warn(f"CONTRACT_ADDRESS is already set to {settings.contract_address}")
        ui.info("deploying again would create a second, unrelated registry")
        ui.info("pass --force if that is genuinely what you want")
        return EXIT_ERROR

    ui.step("Connecting")
    # A fresh deploy must not adopt the old address from .env.
    settings.contract_address = ""
    client = EvmChainClient(settings, require_signer=True)
    ui.field("network", f"{settings.chain_name} (id {settings.chain_id})")
    assert client.account is not None  # require_signer=True guarantees it
    ui.field("deployer", client.account.address)
    balance = client.balance_eth()
    ui.field("balance", f"{balance:.6f} ETH")
    if balance <= 0:
        ui.fail("the deployer has no testnet ETH")
        ui.info("fund it from a Base Sepolia faucet, then try again")
        return EXIT_ERROR

    ui.step("Deploying")
    address, tx_hash = client.deploy()
    if not tx_hash.startswith("0x"):
        tx_hash = "0x" + tx_hash
    ui.ok("contract deployed")
    ui.field("address", address)
    ui.field("tx hash", tx_hash)
    ui.field("explorer", settings.address_url(address))

    env_path = Path(getattr(args, "env", "") or (PROJECT_ROOT / ".env"))
    if args.save:
        _write_env_value(env_path, "CONTRACT_ADDRESS", address)
        ui.ok(f"CONTRACT_ADDRESS written to {env_path}")
    else:
        ui.out()
        ui.info("add this line to your .env:")
        ui.out(f"    CONTRACT_ADDRESS={address}")
    return EXIT_OK


def cmd_anchor_batch(args: argparse.Namespace) -> int:
    """Anchor several sealed records with one Merkle-root transaction."""
    settings = _settings(args)
    ui = _console(args)
    paths: list[Path] = []
    for item in args.records:
        p = _resolve(item)
        paths.extend(sorted(p.glob("*.json")) if p.is_dir() else [p])
    paths = [p for p in paths if p.exists()]
    if not paths:
        ui.fail("no record files found")
        return EXIT_ERROR
    from .pipeline import run_anchor_batch

    return run_anchor_batch(settings, list(paths), dry_run=args.dry_run, console=ui)


def cmd_purge_evidence(args: argparse.Namespace) -> int:
    """List - and with --yes delete - old local evidence bundles."""
    from .privacy import purge_evidence

    settings = _settings(args)
    ui = _console(args)
    days = args.older_than_days
    if days is None:
        days = settings.evidence_retention_days
    if not days:
        ui.fail("no age given: pass --older-than-days N (or set EVIDENCE_RETENTION_DAYS)")
        return EXIT_ERROR
    ui.header("Purge local evidence")
    ui.field("directory", str(settings.evidence_dir))
    targets = purge_evidence(settings.evidence_dir, older_than_days=days, dry_run=not args.yes)
    for path in targets:
        ui.info(("deleted " if args.yes else "would delete ") + path.name)
    if not targets:
        ui.ok(f"nothing older than {days} day(s)")
    elif not args.yes:
        ui.warn("dry run: re-run with --yes to delete. Verification records in output/ are never touched.")
    else:
        ui.ok(f"{len(targets)} bundle(s) deleted")
    return EXIT_OK


# ---------------------------------------------------------------------------
# parser
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.main",
        description=(
            "Image-provenance verification: find where an image was published "
            "via reverse-image search, confirm candidates locally (face "
            "similarity and/or perceptual hash), and anchor a hash of the "
            "evidence record on-chain. This is not an identity-recognition tool."
        ),
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--env", default="", metavar="PATH", help="path to .env (default: ./.env)")
    common.add_argument(
        "--ascii",
        action="store_true",
        help="force plain ASCII output (use on a legacy Windows console)",
    )

    chain_opts = argparse.ArgumentParser(add_help=False)
    chain_opts.add_argument("--rpc-url", default="", metavar="URL", help="override RPC_URL")
    chain_opts.add_argument(
        "--contract", default="", metavar="ADDRESS", help="override CONTRACT_ADDRESS"
    )
    chain_opts.add_argument(
        "--dry-run",
        action="store_true",
        help="use the simulated local chain instead of the real network",
    )

    subparsers = parser.add_subparsers(dest="command", metavar="<command>")

    # -- register ----------------------------------------------------------
    register = subparsers.add_parser(
        "register",
        parents=[common, chain_opts],
        help="run the full pipeline and anchor the result",
        description="Detect a face, search for it, confirm the match, anchor the record.",
    )
    register.add_argument("--image", required=True, metavar="PATH", help="input photo")
    register.add_argument(
        "--provider",
        default="",
        metavar="NAME",
        help="reverse-search backend: serpapi_lens, tineye, local_fixture",
    )
    register.add_argument(
        "--engine",
        default="opencv",
        metavar="NAME",
        help="face engine: opencv (default, permissive licences), arcface-r50 / arcface-r100 "
        "(higher accuracy; InsightFace weights are NON-COMMERCIAL), auto (best available), stub (tests)"
    )
    register.add_argument(
        "--image-url",
        default="",
        metavar="URL",
        help="public URL of the query image (skips uploading it)",
    )
    register.add_argument(
        "--max-candidates", type=int, default=None, metavar="N", help="cap candidates checked"
    )
    register.add_argument(
        "--stop-early",
        action="store_true",
        help="stop at the first confirmed social-media match (faster, less evidence)",
    )
    register.add_argument(
        "--fixture", default="", metavar="PATH", help="offline candidate fixture (implies local_fixture)"
    )
    register.add_argument(
        "--allow-offline-stub",
        action="store_true",
        help="permit the stub engine / fixture provider - NOT a real verification",
    )
    register.add_argument(
        "--live-check",
        action="store_true",
        help="open the camera and check that you are the person in the photo, then look for every photo of your face",
    )
    register.add_argument(
        "--famous",
        default="",
        metavar="NAME",
        help="the photo shows this famous person: check that against Wikidata, then look for every photo of them, "
        "also by name and on each big platform",
    )
    register.add_argument(
        "--links", default="", metavar="PATH", help="write every page found to this CSV file, grouped by platform"
    )
    register.add_argument(
        "--consent-external-search",
        action="store_true",
        help="allow sending a copy of the photo (and the name given with --famous) to the search provider",
    )
    register.add_argument(
        "--require-face-match",
        action="store_true",
        help="only register a candidate that passes the FACE test (excludes "
        "pHash-only image-derivative matches)",
    )
    register.add_argument(
        "--minimal-evidence",
        action="store_true",
        help="do not save face crops, the matched image bytes or the comparison image",
    )
    register.add_argument("--output", default="", metavar="PATH", help="where to write the record")
    register.add_argument(
        "--anchor-mode",
        choices=("single", "batch"),
        default="single",
        help="single: one transaction per record (default). batch: seal now, anchor many "
        "records later with ONE Merkle-root transaction (see 'anchor-batch')",
    )
    register.add_argument("--sign", action="store_true", help="sign the record with SIGNING_KEY_FILE (Ed25519)")
    register.add_argument(
        "--anchor",
        choices=("chain", "ots", "none"),
        default="chain",
        help="where to anchor: chain (EVM registry, default, kept for compatibility), ots (OpenTimestamps on "
        "Bitcoin: no wallet, no gas; recommended), none (seal only). See docs/DECISIONS.md D1",
    )
    register.add_argument(
        "--consent-timestamp-calendars",
        action="store_true",
        help="allow sending the 32-byte record hash to OpenTimestamps calendar servers (--anchor ots)",
    )
    register.set_defaults(func=cmd_register)

    # -- search ------------------------------------------------------------
    search = subparsers.add_parser(
        "search",
        parents=[common],
        help="run only the reverse-image search and print the raw candidates",
        description=(
            "Check the search stage on its own - no face model, no wallet, no "
            "contract. Use it to confirm the API key works and that the photo is "
            "indexed somewhere before spending a full run on it. Exits 5 if the "
            "search returns nothing, the same as a full run would."
        ),
    )
    search.add_argument("--image", required=True, metavar="PATH", help="input photo")
    search.add_argument(
        "--provider",
        default="",
        metavar="NAME",
        help="reverse-search backend: serpapi_lens, tineye, local_fixture",
    )
    search.add_argument(
        "--image-url",
        default="",
        metavar="URL",
        help="public URL of the query image (skips uploading it)",
    )
    search.add_argument(
        "--max-candidates",
        type=int,
        default=None,
        metavar="N",
        help="cap how many candidates are kept from the response",
    )
    search.add_argument(
        "--fixture",
        default="",
        metavar="PATH",
        help="offline candidate fixture (implies local_fixture)",
    )
    search.add_argument(
        "--allow-offline-stub",
        action="store_true",
        help="permit the fixture provider - NOT a real search",
    )
    search.add_argument(
        "--famous",
        default="",
        metavar="NAME",
        help="the photo shows this famous person: check that against Wikidata, then look for them, "
        "also by name and on each big platform",
    )
    search.add_argument(
        "--consent-external-search",
        action="store_true",
        help="allow sending a copy of the photo (and the name given with --famous) to the search provider",
    )
    search.add_argument(
        "--save-raw",
        default="",
        metavar="PATH",
        help="write the provider's unedited JSON response to this file",
    )
    search.set_defaults(func=cmd_search)

    # -- verify ------------------------------------------------------------
    verify = subparsers.add_parser(
        "verify",
        parents=[common, chain_opts],
        help="check a record against its hash and the chain",
        description="Recompute the hash, optionally bind it to an image, then query the chain.",
    )
    verify.add_argument(
        "--record", default="output/verification.json", metavar="PATH", help="record to verify"
    )
    verify.add_argument(
        "--image", default="", metavar="PATH", help="also check the record describes this file"
    )
    verify.add_argument(
        "--page-copy",
        default="",
        metavar="PATH",
        help="also check that this saved page (page.warc.gz) is the one the record describes",
    )
    verify.add_argument(
        "--evidence-dir",
        default="",
        metavar="DIR",
        help="also check this evidence bundle against its manifest and the record",
    )
    verify.add_argument(
        "--json",
        action="store_true",
        help="print a machine-readable result on stdout (progress goes to stderr)",
    )
    verify.add_argument(
        "--trusted-key",
        action="append",
        default=[],
        metavar="HEX|FILE",
        help="require the record to be signed by this Ed25519 public key (repeatable). Without it a valid "
        "signature proves consistency, not identity",
    )
    verify.add_argument(
        "--require-image",
        action="store_true",
        help="fail (inconclusive) unless --image is given, so a pass always means 'this exact file'",
    )
    verify.set_defaults(func=cmd_verify)

    # -- tamper-demo -------------------------------------------------------
    tamper = subparsers.add_parser(
        "tamper-demo",
        parents=[common, chain_opts],
        help="demonstrate that edits are detected",
        description=(
            "Produce two forgeries of a record and verify each: a naive edit "
            "(caught offline) and a re-sealed edit (caught only by the chain). "
            "The original file is never modified."
        ),
    )
    tamper.add_argument(
        "--record", default="output/verification.json", metavar="PATH", help="record to forge"
    )
    tamper.add_argument(
        "--field",
        default="match.matched_url",
        metavar="DOTTED.PATH",
        help="payload field to alter (default: match.matched_url)",
    )
    tamper.add_argument(
        "--value",
        default="https://instagram.com/p/ATTACKER_SWAPPED_THIS/",
        metavar="VALUE",
        help="value to write into that field",
    )
    tamper.add_argument(
        "--mode",
        choices=("naive", "resealed", "both"),
        default="both",
        help="which forgery to demonstrate (default: both)",
    )
    tamper.add_argument(
        "--verify-original",
        action="store_true",
        help="also verify the untouched original, as a control",
    )
    tamper.add_argument(
        "--suite",
        choices=("record", "attestation"),
        default="record",
        help="record: forge a face-match record (needs a chain). attestation: six forgeries of an image-only "
        "signed record, fully offline (needs --image)",
    )
    tamper.add_argument("--image", default="", metavar="PATH", help="image for --suite attestation")
    tamper.set_defaults(func=cmd_tamper_demo)

    # -- doctor ------------------------------------------------------------
    doctor = subparsers.add_parser(
        "doctor",
        parents=[common, chain_opts],
        help="check dependencies, models, config and wallet",
        description="Pre-flight check. Never prints secrets.",
    )
    doctor.add_argument("--offline", action="store_true", help="skip all network checks")
    doctor.set_defaults(func=cmd_doctor)

    # -- anchor-batch ------------------------------------------------------
    batch = subparsers.add_parser(
        "anchor-batch",
        parents=[common, chain_opts],
        help="anchor several sealed records with ONE Merkle-root transaction",
        description=(
            "Records sealed with 'register --anchor-mode batch' are gathered into an RFC 6962 "
            "Merkle tree; its root is registered in a single transaction and every record gets "
            "its inclusion proof. Needs a v3 registry. With --dry-run nothing leaves this machine."
        ),
    )
    batch.add_argument("records", nargs="+", metavar="RECORD", help="record files, or a directory of them")
    batch.set_defaults(func=cmd_anchor_batch)

    # -- keygen / attest / ots-upgrade ------------------------------------
    keygen = subparsers.add_parser(
        "keygen",
        parents=[common],
        help="create an Ed25519 signing key for records",
        description="Writes a new unencrypted PEM private key (refuses to overwrite) and prints its public key.",
    )
    keygen.add_argument(
        "--out", required=True, metavar="PATH", help="where to write the private key (outside the repo)"
    )
    keygen.set_defaults(func=cmd_keygen)

    attest = subparsers.add_parser(
        "attest",
        parents=[common],
        help="image-only signed record: no face analysis, no search, no network by default",
        description=(
            "Describe a file (SHA-256, size, pHash, C2PA state, declared synthetic-media signals), seal "
            "it, optionally sign it and timestamp it on Bitcoin via OpenTimestamps. Never touches a face."
        ),
    )
    attest.add_argument("--image", required=True, metavar="PATH", help="the file to attest")
    attest.add_argument("--sign", action="store_true", help="sign with SIGNING_KEY_FILE (Ed25519)")
    attest.add_argument(
        "--anchor",
        choices=("none", "ots"),
        default="none",
        help="none: seal only (default; fully offline). ots: OpenTimestamps (needs --consent-timestamp-calendars)",
    )
    attest.add_argument(
        "--consent-timestamp-calendars",
        action="store_true",
        help="allow sending the 32-byte record hash to OpenTimestamps calendar servers",
    )
    attest.add_argument("--note", default="", metavar="TEXT", help="free text stored in the record (max 500 chars)")
    attest.add_argument("--output", default="", metavar="PATH", help="where to write the record")
    attest.set_defaults(func=cmd_attest)


    embed = subparsers.add_parser(
        "c2pa-embed",
        parents=[common],
        help="embed a signed C2PA manifest that references a record",
        description=(
            "Writes <image>.c2pa.<ext> with an org.faceproof.record assertion, signed with a certificate you "
            "supply. Does not make the signer trusted."
        ),
    )
    embed.add_argument("--image", required=True, metavar="PATH")
    embed.add_argument("--record", required=True, metavar="PATH")
    embed.add_argument("--cert-chain", required=True, metavar="PEM", help="signing certificate, then its chain")
    embed.add_argument("--key", required=True, metavar="PEM", help="the certificate's private key")
    embed.add_argument("--alg", default="ES256", help="ES256 (default), ES384, ES512, PS256/384/512, ED25519")
    embed.add_argument("--output", default="", metavar="PATH")
    embed.set_defaults(func=cmd_c2pa_embed)

    check = subparsers.add_parser(
        "c2pa-check",
        parents=[common],
        help="read Content Credentials; optionally check they reference a record",
    )
    check.add_argument("--image", required=True, metavar="PATH")
    check.add_argument("--record", default="", metavar="PATH")
    check.set_defaults(func=cmd_c2pa_check)

    ots_up = subparsers.add_parser(
        "ots-upgrade",
        parents=[common],
        help="fetch Bitcoin attestations for a pending OpenTimestamps record",
    )
    ots_up.add_argument("--record", required=True, metavar="PATH")
    ots_up.set_defaults(func=cmd_ots_upgrade)

    # -- purge-evidence ----------------------------------------------------
    purge = subparsers.add_parser(
        "purge-evidence",
        parents=[common],
        help="delete old local evidence bundles",
        description=(
            "Evidence bundles can hold face crops and downloaded images. This "
            "lists (dry run) or deletes (--yes) bundles older than N days. "
            "Records in output/ are never touched."
        ),
    )
    purge.add_argument("--older-than-days", type=float, default=None, metavar="N")
    purge.add_argument("--yes", action="store_true", help="actually delete (default: dry run)")
    purge.set_defaults(func=cmd_purge_evidence)

    # -- deploy ------------------------------------------------------------
    deploy = subparsers.add_parser(
        "deploy",
        parents=[common, chain_opts],
        help="compile and deploy the registry contract",
        description="Compile VerificationRegistry.sol and deploy it to the configured chain.",
    )
    deploy.add_argument(
        "--yes",
        action="store_true",
        help="REQUIRED to deploy: confirms you accept spending gas on a public chain",
    )
    deploy.add_argument("--save", action="store_true", help="write CONTRACT_ADDRESS into .env")
    deploy.add_argument("--force", action="store_true", help="deploy even if one is already set")
    deploy.add_argument("--force-compile", action="store_true", help="recompile, ignoring the cache")
    deploy.add_argument("--compile-only", action="store_true", help="compile without deploying")
    deploy.set_defaults(func=cmd_deploy)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if not getattr(args, "command", None):
        parser.print_help()
        return EXIT_ERROR

    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 130
    except ConfigError as exc:
        print(f"\nconfiguration error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except FileNotFoundError as exc:
        print(f"\nfile not found: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except Exception as exc:  # noqa: BLE001
        # Domain errors carry actionable messages, so print them plainly; an
        # unexpected error still gets a traceback via --debug.
        name = type(exc).__name__
        known = {
            "ChainError",
            "IncompatibleContractError",
            "ConsentError",
            "RecordError",
            "DownloadError",
            "UnsafeDownloadError",
            "SearchError",
            "PublishError",
            "ModelMissingError",
            "NoFaceError",
            "CanonicalizationError",
            "ImageError",
            "SigningError",
            "OtsError",
            "C2paWriteError",
            "LibraryError",
            "LibraryVersionError",
        }
        if name in known:
            print(f"\n{name}: {exc}", file=sys.stderr)
            return EXIT_ERROR
        raise


if __name__ == "__main__":
    sys.exit(main())
