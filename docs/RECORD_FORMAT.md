# Verification record format, algorithms and migration

## Layout

```jsonc
{
  "schema": "faceverify/v2",                 // envelope schema
  "payload": { ... },                        // the claim - this is what gets hashed
  "integrity": {
    "algorithm": "sha256-jcs-rfc8785-restricted-v1",
    "verification_hash": "0x<64 hex>",       // SHA-256 of canonical(payload)
    "canonical_length": 2637
  },
  "anchor": { ... } | null                   // written AFTER hashing; never part of the hash
}
```

`anchor` holds where the hash was registered (network, chain id, contract, registry version, tx hash,
block, submitter, URL commitment, `simulated`). It is deliberately outside the hashed payload: a
transaction id cannot exist before the hash does. `verify` therefore never trusts it - it recomputes
the hash and asks the chain.

### Payload (schema v2)

| Section | Contents |
|---|---|
| `schema`, `created_at` | schema id, UTC time to the second |
| `evidence_type` | `face_match` or `image_derivative`: the same face, or the same picture. Never mixed |
| `test_mode` | present only for records that are not evidence: `{stub_engine, offline_fixture_provider, built_in_example}` |
| `source_image` | filename, SHA-256, size, width, height, pHash |
| `face` | engine, model file names **and SHA-256 of the loaded weights**, face counts, `embedding_commitment_sha256`, `embedding_on_chain: false` |
| `search` | provider, endpoint, search time, raw-response SHA-256, candidate-table SHA-256, counts (`candidates_unmeasured` = skipped for technical reasons), `offline_stub`, and `faces_compared`: false when only the pictures were compared |
| `match` | evidence type, `decision_rule`, both check results (`face_check_passed`, `image_derivative_check_passed`), matched URL + `matched_url_commitment` (keccak256), image URL/SHA-256/pHash, scores and thresholds (strings), `decision`, `claim`, `limitations` |
| `page_copy` | app only. What was saved of the page: `state`, `final_url`, `http_status`, `title`, `captured_at`, `format` (WARC/1.1, gzip), `file_sha256` and `file_bytes` of `page.warc.gz`, `page_sha256`, whether the page names the image, and `independent_copy` (the Internet Archive's answer, or "not asked") |
| `subject` | app only. What the user said and how it was checked: `{relation, says, said_at, live_check}`. `relation` is `me` (with `live_check_at`), `photo` (the same photograph, nothing about a person) or `famous` (with `wikidata`, the id of the person, and `face_score_against_wikidata`). A statement, kept apart from the measurement |

`match.decision` says how the score was judged, so that it can be judged again later:

| Field | Meaning |
|---|---|
| `policy` | `faceproof/many-faces/1` |
| `faces_compared` | how many faces were measured in this case |
| `possible_line`, `strong_line` | the engine's usual threshold, and the one for this many faces |
| `standing` | `strong`, `possible` or `none` |
| `case_risk` | the accepted chance that any stranger crosses the strong line |
| `chance_of_a_stranger_this_close` | the estimate for this score and this many faces; never below what 1 in 1,000,000 per face gives |
| `calibration`, `extrapolated` | the data behind the lines, and whether they lie beyond what was measured |

The record commits to the saved page, the picture and the search results by their hashes. The files travel next to it: the
proof ZIP holds `record.json`, `page.warc.gz`, `comparison.jpg`, a printable `finding.html`, a `.ots` file once there is
one, and a `README.txt`. A checker must compare `page.warc.gz` with `page_copy.file_sha256`; `comparison.jpg` and
`finding.html` are conveniences and prove nothing.

Scores are fixed-precision **strings** (`"0.9457"`); floats are not allowed in a hashed payload.

`embedding_commitment_sha256` is a SHA-256 over a fixed-precision text rendering of the face embedding.
It is a **commitment**, not anonymisation: it does not reveal the vector, but anyone who holds the same
embedding can confirm it. Treat the record as personal data. No raw embedding is saved in the record, the
evidence bundle or on-chain.

## Image records (`faceproof/attestation/v1`)

What the app writes for a photo of your own, and `attest`. The envelope, hashing and algorithm label are the same; the payload describes
one file and has no search, face or match section.

| Section | Contents |
|---|---|
| `schema`, `created_at`, `tool` | schema id, UTC time to the second, name and version of the writer |
| `source_image` | SHA-256 and size in bytes, width, height, pHash, `content_credentials` (the C2PA state that was read) |
| `synthetic_media_signals` | generator labels declared in the file's metadata; `is_detector: false` |
| `claim`, `limitations` | what the record says and does not say, in words |
| `note` | optional, up to 500 characters, typed by the person sealing it |
| `author` | optional, up to 80 characters. **A statement by the signer that nothing checks**; `limitations` then says so. The key, not the name, is what a verifier can require |

There is no filename: the app keeps it next to the record and never seals it.

A sealed record may also carry, outside the hashed payload:

* `signature`: `{algorithm: "ed25519", public_key, key_id, signature, signed_hash}`, over
  `faceproof-record-v1\0` + hash.
* `anchor` with `mode: "opentimestamps"`: `{ots, calendars, digest, status, submitted_at}`. `ots` is the standard
  detached proof in base64; an exported proof also contains it as a `.ots` file that other tools can read.

## Anchor modes

* `single` (default): `anchor` holds one transaction that registered this record's hash and URL
  commitment (`url_commitment` field).
* `merkle_batch`: `anchor.mode == "merkle_batch"`; while pending it is `{"mode": "merkle_batch",
  "status": "pending"}`. After `anchor-batch` it also holds `merkle: {root, index, size, proof[], leaf}` and
  the batch transaction's fields. Verification adds a `merkle_inclusion` check and reports
  `anchor_mode: "merkle_batch"`. See docs/DEPLOYMENT.md.

Neither mode changes the hashed payload, and neither is part of it.

## Canonicalization: what is and is not claimed

`src/evidence/hashing.py` is a **restricted profile of RFC 8785 (JCS)**, not a full implementation.
For every input it accepts, its output is byte-identical to RFC 8785 (UTF-16 key ordering, recursive
sorting, JSON string escaping, no whitespace, UTF-8). It rejects what JCS would handle but this project
does not need:

* floats (ES6 number formatting is not implemented);
* integers outside +/-(2^53 - 1) (beyond which ES6 and Python disagree);
* lone surrogates (ill-formed Unicode);
* nesting deeper than 64.

Hence the declared name `sha256-jcs-rfc8785-restricted-v1`. Checked by `tests/test_canonical_vectors.py`:
the RFC 8785 section 3.2.2 string/literal example and the 3.2.3 UTF-16 sorting example, the restrictions
above, and an independent cross-check against JavaScript's `JSON.stringify` (runs when `node` is present).
The vectors were compared with the RFC text as published at rfc-editor.org (fetched 2026-10-29). The RFC's float vectors (Appendix B) are out of profile and are asserted to be *rejected*. Reference:
<https://www.rfc-editor.org/rfc/rfc8785>.

## Algorithm labels and historical records

| Label | Used by | Verified how |
|---|---|---|
| `sha256-jcs-rfc8785-restricted-v1` | records written by this build | current rules |
| `sha256-jcs-rfc8785` | records written before this build | **historical rules** (`legacy=True`: same bytes, integers not range-checked) |
| anything else | - | **fails** with "unsupported integrity algorithm" |

A record is always verified under the algorithm it *declares*. It is never silently re-interpreted under a
different one, and re-labelling a historical record does not make it verify (tested).

## Schema versions

* `faceverify/v1` (historical): readable and verifiable locally; has no `evidence_type`; its `decision_rule`
  may be `confirmed_face_match` or `confirmed_image_derivative`, and its `claim` sentence always spoke of a
  face match - **read a v1 `confirmed_image_derivative` record's claim as image similarity only.**
  Old field `face.embedding_sha256` was renamed `embedding_commitment_sha256`.
* `faceverify/v2`: current.

Loading rejects: files over 5 MiB, invalid UTF-8/JSON, NaN/Infinity, non-object structures, a missing or
malformed `verification_hash`, unsupported schema, wrong section types, excessive nesting.

## Evidence bundle (`evidence/<run>/`)

`manifest.json` lists every file with size and SHA-256. `python -m src.main verify --evidence-dir DIR`
checks listed files (missing / modified), unlisted extra files, unsafe names in the manifest, and the
cross-links to the sealed record: `candidates.canonical.json` against `search.candidates_sha256`,
`search_response.raw.json` against `search.raw_response_sha256`, `matched_image.original` against
`match.matched_image_sha256`, and that `candidates.json` contains the matched candidate with the same
status and image digest.

**What the manifest cannot prove:** whoever can edit the bundle can also regenerate `manifest.json`, and the
manifest itself is not anchored. Only the digests committed inside the sealed (and anchored) record bind the
bundle to the claim. Files not committed that way (face crops, comparison image) are as trustworthy as
their storage.
