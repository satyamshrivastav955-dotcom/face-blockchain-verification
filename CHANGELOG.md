# Changelog

All notable changes. Format follows [Keep a Changelog](https://keepachangelog.com/); this project follows
semantic versioning for its record schema and CLI exit codes (a breaking change to either bumps the major
version).

## [3.0.0] - 2027-01-01

One photo in, a list of links out, and proof of the pages that matter. The app and the website are new.

### Breaking
* **A search compares faces only for a famous person or for the person at the camera.** `register` needs `--famous "Name"`
  or `--live-check` for that; without them it looks for copies of the photo.
* **The photo goes straight to SerpApi** and no longer to a public file host first. `PUBLISH_PROVIDER`, `IMGBB_API_KEY` and
  `--consent-public-upload` are gone, and so is `src/publish.py`. `--consent-external-search` covers the upload.
* `MAX_CANDIDATES` is 1,500 by default and at most 3,000. An old `.env` that still holds the 25 and the face threshold of 0.363
  from the former template gets the new defaults.
* **The line for a face match moves up with the number of faces compared** (`src/verification/odds.py`), so a search over
  many pages can now say *possible* where it said *match*. Records state the policy, the lines and the number of faces.
* The app's API is new (`/api/cases`, `/api/library`); the job API and the old interface are gone.

### Added
* **The desk** (`src/cases/`, `web/src/desk/`): put a photo on file, compare it with your own photos or with what a web
  search returns, and see the two faces side by side. A built-in example works offline.
* **Three kinds of search:** copies of any photo, photos of a famous person, photos of yourself.
* **Famous people** by name: the photo is checked against the pictures Wikidata has, then Google Lens and Google Images are
  asked, also once for each of eight platforms (`src/cases/famous.py`, `src/search/serpapi_lens.py`).
* **A list of all links,** sorted by platform, to copy or to save as a spreadsheet; `register --links` on the command line.
* **A long search can be watched and ended.** The links are there as they come in, and "That's enough" goes on with them.
* **Different pictures first.** The desk tells which pages show the same picture and pins up one of each.
* **A camera check** with four turns in a random order. It measures depth from how the nose moves across the face, and
  from whether the pixels fit one flat sheet, so that a held-up photograph does not pass (`src/cases/presence.py`, which
  also says what does pass). `scripts/evaluate_camera_check.py` attacks it with tilted prints.
* **Page copies.** A confirmed page is saved as a web archive (WARC) with the server's own answers, and sealed with the
  measurement. The Internet Archive can be asked for a second copy.
* **Takedown letters** for impersonation, for a stolen photo and for a picture of you, with where to send them.
* **An evidence locker** in `~/.faceproof` (`FACEPROOF_DATA_DIR`): findings, page copies, letters, printable sheets and
  photos of your own put on record. Timestamps finish by themselves while the app is open, and each finding exports as
  one ZIP that the app and the checker page both read.
* **A Windows app** that needs no Python, Node or terminal (`scripts/build_app.py`), with the two freely licensed face
  models in it.
* **A website that is the program itself**, playing back a recording of the built-in example (`scripts/record_example.py`).
* The checker reads proof ZIPs, checks the saved page and shows what a finding claims.
* An optional `author` in attestation records, labelled as unverified.
* `scripts/sandbox.py` (the app with a temporary locker and a simulated Bitcoin), `scripts/many_faces.py`, and browser
  tests of the desk, the checker and the website.

### Changed
* Google Lens is asked for exact copies and for similar pictures, not for one of them only.
* Checking 1,126 pages takes one and a half to four minutes; before, the first 200 alone took four. Twelve pictures are opened at a time instead of
  six, none is waited for longer than 20 seconds, and a site that refuses three in a row is not asked again in that search:
  the search engine's small copy is measured instead.
* Block explorers are asked at the same time, and a silent one is waited for once. With one of the two unreachable,
  checking a timestamp took over two minutes and now takes seconds.
* The container image contains the two freely licensed models. Before, it looked for them in a folder that nothing
  filled.
* `verify` no longer calls attestation records "historical".

### Fixed
* The website said the EVM registry was deployed on Base Sepolia. It never was.
* `scripts/fetch_lfw.py`, which the benchmark instructions refer to, was missing.
* A critical advisory for the development server (Vite) is resolved by updating it.

### Verified
* A search for a famous person with a real key, on 2027-01-01: BENCHMARKS.md B13, `scripts/evaluate_search.py`.
* The OpenTimestamps round trip on the live network: `docs/examples/live-ots-attestation.json`, submitted on 2026-11-03,
  verifies against Bitcoin block 974343.

### Not done
* The Windows app is unsigned and was tested on one Windows 11 computer. The container image was not built after this
  change. The camera check was not tested on a group of people. One person was searched for with a real key, and nobody
  who is hardly photographed.

## [2.1.0] - 2026-11-03

### Added
* **`attest`**: image-only record (SHA-256, pHash, C2PA state, declared synthetic-media metadata). No face analysis, no filename, no network by default. Schema `faceproof/attestation/v1`.
* **Ed25519 record signatures** (`keygen`, `--sign`, `verify --trusted-key`), domain-separated, bound to the recomputed hash.
* **OpenTimestamps anchoring** (`--anchor ots`, `ots-upgrade`): pending is never a pass; Bitcoin headers cross-checked across two explorers; unreachable explorers are inconclusive.
* **C2PA writing** (`c2pa-embed`, `org.faceproof.record` assertion) and trust-anchor-aware reading (`c2pa-check`, `C2PA_TRUST_ANCHORS_FILE`).
* **Static client-side verifier** (`web/verifier`, built to `web/dist-verifier`): hash, signature, image binding and OpenTimestamps in the browser, a CSP that forbids other hosts, a live network log; cross-checked against Python-generated vectors.
* **`verify --require-image`**, and a "NOT bound to an image" notice on any pass without one.
* **`tamper-demo --suite attestation`**: six offline forgeries.
* **`scripts/evaluate_provenance.py`**: labelled evaluation on real photographs with Wilson intervals; results in `docs/results/provenance_eval.json`.
* Web app: **Attest an image** page, drag-and-drop fields, signer pinning, `/api/attest`, `/verifier/` mount.
* Docs: THREAT_MODEL, PRIVACY, DECISIONS, ROADMAP, BENCHMARKS, INTERVIEW_PACK. `deploy/` Dockerfiles and compose (unbuilt).

### Changed
* `requirements-dev.txt` no longer needs a C compiler; the in-process EVM moved to `requirements-evm.txt`; CI fails if contract tests skip.
* `verify` reports a `signature` check and `bound_to_image`; the README test count was corrected.

### Not done
* A live OpenTimestamps submission, Docker builds, CI on GitHub, an AI-image detector (by decision), browser-side C2PA.

## [2.0.0] - 2026-10-30

### Breaking
* **Registry interface v2/v3.** The plaintext source URL is no longer sent on-chain: `register` takes
  `keccak256(url)` (`bytes32`). A v1 deployment is detected and rejected; records anchored on v1 cannot be
  chain-verified through this build. v3 adds Merkle-batch anchoring and is a strict superset of v2. **Neither
  is deployed.**
* **Record schema `faceverify/v2`** and algorithm label `sha256-jcs-rfc8785-restricted-v1` (the canonicalizer
  is a restricted RFC 8785 profile and is named as such). Records sealed by earlier builds still verify
  locally under their original rules.
* **Verification fails closed.** A failed or impossible chain/URL-commitment check is *inconclusive* (new exit
  code **6**), not a pass. Unknown integrity algorithms fail.
* `PUBLISH_PROVIDER` now defaults to `none`; external search and public upload need explicit consent flags.
* `deploy` refuses to spend gas without `--yes`.

### Added
* **Match outcomes:** `confirmed_face_match` vs `confirmed_image_derivative`, with wording that never promotes
  image similarity to a face match; deterministic candidate selection; `--require-face-match`.
* **Geometric verification** (SIFT + RANSAC) as a second derivative basis that recovers crops, rotations and
  mirrored copies; recorded with inlier counts.
* **C2PA Content Credentials** read on the source and matched images.
* **ArcFace/SCRFD engines** on ONNX Runtime (CUDA optional): `arcface-r50`, `arcface-r100`, `auto`. Per-engine
  thresholds; licence recorded in every record. Subject-face selection by prominence.
* **Merkle-batched anchoring** (RFC 6962): `register --anchor-mode batch`, `anchor-batch`, inclusion-proof
  verification.
* **SSRF-guarded fetching:** IP-pinned connections, redirect revalidation, size/pixel/time limits; bounded
  parallel candidate downloads.
* **Local web app** (FastAPI + React/TypeScript), `verify --json`, `verify --evidence-dir`,
  `purge-evidence`, `--minimal-evidence`.
* Benchmark harness (`scripts/benchmark_face.py`) with LFW results in `docs/results/`; checksum-pinned model
  fetchers; reproducible dependency constraints; CI workflow; documentation under `docs/`.

### Changed
* Secrets are never printed (`doctor` shows only "set (N chars)"); RPC URLs are reduced to scheme and host.
* Records no longer store a raw face-embedding hash under `embedding_sha256`; the field is
  `embedding_commitment_sha256` and is documented as a commitment, not anonymisation.
* Whole codebase formatted and linted uniformly (ruff: E, F, W, B, I, UP) and type-checked (mypy).

### Fixed
* A URL-commitment lookup failure was reported as success.
* Duplicate-registration detection relied on revert text that real RPCs do not provide.
* Candidate image paths from a search response could read local files; only the offline fixture may now.

### Not done
* No contract deployment; no face benchmark beyond LFW; geometric verification validated on synthetic images
  only; CI not yet run on GitHub; no `LICENSE` file (owner's decision).

## [1.0.0]
Initial command-line pipeline: YuNet + SFace, reverse-image search, local confirmation, hash anchoring.
