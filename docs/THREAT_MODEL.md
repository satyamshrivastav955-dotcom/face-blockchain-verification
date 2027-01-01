# Threat model

Scope: FaceProof as of v3.0 (this document tracks the code; see `docs/ROADMAP.md`). It covers the search for a
face and its misuse, the record format, signing, anchoring (OpenTimestamps and the optional EVM registry), the
C2PA bridge, the client-side verifier, and the local pipeline. It is written to be attacked: every row names the control
that is meant to stop it, the test that exercises that control, and what is left over.

## 1. What is being protected, and what is claimed

A finding makes this claim, and each part can be checked on its own:

> On page *P*, as its server sent it at time *T1*, there was a picture with SHA-256 *H*. Software *M* gave a face in it
> the score *S* against a face in the photo on file, after comparing *N* faces. The user said "this is
> me" after a camera check, or "this is *Q*", a famous person whose public pictures match the photo on file. The record of
> all that existed no later than Bitcoin block time *T2* (optional).

A record of a single file claims less: that a file with SHA-256 *H* was described as *D*, by key *K* (optional), no later
than *T2* (optional). Neither one proves who somebody is, that an image is real, or when it was taken.

| Asset | Why it matters |
|---|---|
| The record (`payload`, `integrity`, `signature`, `anchor`) | A forged or altered record would misattribute or back-date evidence |
| The signing key (Ed25519, PEM file) | Whoever holds it can author records as you |
| The user's image and any face-derived data | Biometric/personal data; must not leak |
| People who never touched the program | The search must not become a tool for finding them |
| The verifier page's integrity | A tampered page could lie about verdicts or exfiltrate files |
| The locker folder (`~/.faceproof`) | It holds your evidence, your originals and, if the app made one, your signing key |

## 2. Actors

| Actor | Capability assumed |
|---|---|
| **Stalker** | Has photos of somebody else and wants to know where that person appears |
| **False accuser** | Wants a page removed that has nothing to do with them |
| **Forger** | Edits records, re-seals them, replays someone else's record or signature |
| **Back-dater** | Tries to make a record look older than it is |
| **Stripper** | Removes or breaks C2PA manifests (screenshot, re-encode) |
| **Network adversary** | Controls or degrades calendar servers, block explorers, RPC nodes, search providers |
| **Hostile content host** | Serves malicious images/URLs the pipeline downloads (SSRF, decompression bombs) |
| **Malicious web host** | Serves a modified verifier page |
| **Curious analyst** | Holds a record or on-chain data and tries to learn faces or URLs from it |
| **Local attacker** | Reads files on the user's machine |

## 3. Attack matrix

| # | Attack | Control | Test | Residual risk |
|---|---|---|---|---|
| T1 | **Naive edit**: change a payload field, leave the hash | Hash is recomputed from the canonical payload (restricted RFC 8785 + SHA-256) in Python and in the browser | `tests/test_record.py`, `web/test/core.test.ts` ("any payload edit is caught offline") | None for in-profile payloads |
| T2 | **Re-sealed edit**: change a field and recompute the hash | Ed25519 signature covers the *hash*; a forger cannot sign the new hash. If unsigned, only the anchor catches it (the new hash was never stamped) | `tests/test_attest_and_signing.py::test_edited_payload_is_rejected_even_when_resealed...`, JS twin | An **unsigned, unanchored** record has no defence. Verification reports `NOT ANCHORED` (exit 3), never a pass |
| T3 | **Wrong signer**: a valid signature from some other key | `--trusted-key` / the page's "Require a specific signer" pins the expected key; a valid-but-unpinned signature is labelled "proves consistency, not identity" | `test_other_key_is_not_pinned`, `test_pinning_the_wrong_key_fails` | Key distribution is out of band. There is **no PKI, no revocation, no rotation** |
| T4 | **Signature replay**: attach an old signature to a forged record | The signature embeds the signed hash and is checked against the *recomputed* hash, not the stored field | `test_signature_bound_to_the_hash_not_the_stored_field` | None |
| T5 | **Wrong image**: present a different file with a genuine record | Image binding compares SHA-256 of the exact bytes | `test_wrong_image_is_rejected`, browser test | The binding is to *bytes*: a resized or re-encoded copy fails by design. Use pHash/derivative matching (CLI) for near-copies |
| T6 | **Verified without an image**: a pass that binds to nothing | Verdict text says "NOT bound to an image"; `--require-image` turns a missing image into *inconclusive*; the page warns | `test_require_image_is_inconclusive_without_one` | A user can still ignore the warning |
| T7 | **Back-dating**: claim an older time | OpenTimestamps proves the record hash existed by a Bitcoin block. Pending stamps are never a pass. EVM anchors prove block time | `tests/test_ots_anchor.py`, `test_ots_pending_is_not_success_and_confirmed_is` | The anchor proves the **record hash**, not when the **picture** was taken. Someone can attest an old photo today |
| T8 | **Calendar server lies or vanishes** | Verification needs only the proof + a Bitcoin header; submission goes to several calendars; a pending proof stays pending | `test_no_calendar_answering_is_an_error` | The public calendars are trusted for *liveness* of upgrades, not for correctness |
| T9 | **Block-header source lies** | Merkle path is recomputed locally; every explorer that answers must agree; disagreement, or no answer at all, is *inconclusive*, never a pass | `test_explorers_that_answer_must_agree`, `test_unreachable_explorer_is_inconclusive_not_fail`, JS twins | When only one explorer answers, that one is believed. Both could also be compromised together. For full independence verify the `.ots` against your own node |
| T10 | **Hostile OTS proof** (oversized, deeply nested, unknown ops) | Size cap 64 KiB, depth cap 256, unsupported ops rejected, upgrade only contacts whitelisted calendar hosts (the URL inside a proof is untrusted) | `test_garbage_proof_is_a_fail_not_a_crash` | RIPEMD-160/SHA-1 steps are unsupported in the browser |
| T11 | **C2PA stripping** | Absence is reported as *absent* and described as proving nothing; the FaceProof record travels separately from the file | `test_stripping_the_manifest_is_silent_absence_not_a_pass` | A stripped file loses its embedded pointer. The record still works (hash binding) if the bytes are unchanged |
| T12 | **C2PA pixel edit after signing** | C2PA hard binding invalidates the manifest | `test_pixel_edit_after_signing_invalidates_the_manifest` | None beyond the C2PA spec's own limits |
| T13 | **Fake trust**: a self-made certificate looks official | Signers are `untrusted` unless their chain reaches a trust anchor *you* configured (`C2PA_TRUST_ANCHORS_FILE`). The project bundles and downloads no trust list | `test_self_made_certificate_is_untrusted_by_default`, `test_a_different_trust_anchor_does_not_trust_it` | Keeping the real C2PA Trust List current is the operator's job |
| T14 | **False AI label / missing AI label** | "Synthetic-media signals" are *declarations read from metadata*, flagged `is_detector: false`, `absence_proves_nothing: true`. There is no classifier | `test_png_generator_chunk_is_a_declaration`, `test_plain_image_has_no_declaration` | An attacker can add or remove a label. A label is evidence about a *claim* |
| T15 | **Verifier page exfiltrates files** | CSP `connect-src` allows only two block explorers; the page sends GETs only; a live "what this page sent" log; a browser test captures every request | `tests/test_verifier_browser.py` | A malicious *host* can serve a different page. Serve over HTTPS from a host you control, pin it with Subresource Integrity/your own build, or run `web/dist-verifier` locally |
| T16 | **Hostile image download (SSRF, DNS rebinding, bombs)** | IP-pinned, redirect-checked, size/pixel/time-bounded downloader | `tests/test_netguard.py` | Trusts the OS resolver |
| T17 | **Biometric leakage on-chain / in records** | Records hold no embedding; a finding stores a *commitment* only; attestation records contain **no face data and no filename**; chain data is hashes only | `test_payload_has_no_face_data_and_no_filename`, `tests/test_privacy_and_records.py` | A commitment is not anonymisation: whoever has the same embedding can confirm it. Treat face-match records as personal data |
| T18 | **URL commitment guessing** | `keccak256(url)` only | `tests/test_registry_evm.py` | Guessable URLs can be confirmed by brute force |
| T19 | **Key theft** | Key file created exclusively, mode 0600 where supported, never printed, git-ignored (`*.pem`, `*.key`) | `test_keygen_never_overwrites` | Keys are **unencrypted at rest**. Use disk encryption or a hardware key for anything important; there is no passphrase support yet |
| T20 | **Local web app exposed to a network** | Loopback bind, Host/Origin checks, upload limits | `tests/test_web_api.py` | **No authentication.** Do not expose it |
| T21 | **Another website drives the local app** through your browser (CSRF, DNS rebinding) | Host and Origin allow-lists on every request; no CORS headers | `tests/test_web_api.py`, `tests/test_library_api.py` | A program already running as you can call the app, and could equally read its files |
| T22 | **Hostile proof ZIP** (bomb, wrong sizes, several records) | One small ZIP reader for app and verifier: size caps, declared sizes enforced, only `record.json` and one image are read | `web/test/zip.test.ts` | None known |
| T23 | **Copy test fooled**: a lookalike picture taken for a copy, or an edit missed | A measured accept rule; "same photo" and "same face" are different findings; both pictures are always shown side by side | `tests/test_geometry.py`, `BENCHMARKS.md` B7 | Tight crops, heavy re-lighting and repeated textures |
| T24 | **Lost or damaged locker** | Records are self-contained: an exported proof can be checked without the locker | `tests/test_library_api.py` | There is no automatic backup. Without its proof file a timestamp cannot be reconstructed |
| T25 | **Searching for a stranger's face** with a photo of them | Faces on the web are compared only after the camera check, which is bound to the face on file and expires after 15 minutes, or for a famous person (T33). Without either, only copies of the same photo are looked for and no face is measured | `tests/test_cases.py`, `tests/test_privacy_and_records.py` | **The code is open**: whoever wants to can remove the check, or use a search engine directly. Copies of a photo can also lead to a page that names the person, as they do in any reverse image search. It stops casual misuse only |
| T26 | **A photograph held up to the camera** | Nose parallax and a flat-sheet test on the pixels must agree; a turn to each side in every order; proportions of a frontal face at the start | `tests/test_presence.py`, `tests/test_sheet.py`, `tests/test_real_models.py`, `BENCHMARKS.md` B12 | With the default engine, 1 of 890 starting poses had both sides open, at extreme tilts. Masks and bent prints were not tried |
| T27 | **A recording of the person** | One of 62 orders at random, a wrong turn draws a new one, four attempts per check | `test_a_recording_that_turns_every_way_runs_out_of_attempts` | A recording that turns at random passes about once in 62 attempts, and a check can be started again |
| T28 | **A live face swap** through a virtual camera | None | | Passes. Said in the README, on the website and in the code |
| T29 | **A stranger is called a match** | The line rises with the number of faces compared; nothing is stored before the person confirms | `tests/test_odds.py`, `BENCHMARKS.md` B10 | Twins and lookalikes. The rates are extrapolated below 1 in 1,000 and not measured per group |
| T30 | **A made-up page copy**: the user writes a page and says a site sent it | The record says who made the copy; the Internet Archive can be asked for an independent one | `tests/test_capture.py` | Without the second copy there is only the user's word, as with a screenshot. HTTPS does not prove the sender to third parties |
| T31 | **A swapped page file** next to a genuine record | The record holds the file's SHA-256; the app and the checker compare it | `web/test/core.test.ts`, `tests/test_verifier_browser.py` | None |
| T32 | **A false takedown request** | The letter states the score, calls it a measurement and not proof of identity, and is sent by the user in their own name | `tests/test_report.py` | A person can lie in any letter |
| T33 | **A stranger passed off as famous** by typing a star's name under their photo | The face has to match Wikidata's pictures of that person at the strict line, and every picture tried raises the line; people with articles in fewer than five languages and minors are refused; only the recognised name is searched, never what was typed | `tests/test_famous.py`, `tests/test_cases.py` | A lookalike of a star passes. Wikidata can be edited by anyone. Famous people can be harassed too, with pages that any search engine shows |
| T34 | **A list of links used for harassment** | The list holds public pages that a search engine already shows, without names, places or contact details | | It is still a convenient list. That is the price of the feature |

## 4. Trust assumptions, stated plainly

1. SHA-256, Ed25519 and Bitcoin proof-of-work are sound.
2. Your **verifier build** is the one you think it is. The browser page is only as trustworthy as the host that served it.
3. For OpenTimestamps, **at least one honest block explorer** (or your own node) supplies the real header.
4. For any "who signed this" statement, you obtained the **public key out of band**.
5. The operating system's random number generator is sound at key generation.

## 5. What FaceProof cannot defend against (do not claim otherwise)

* **Garbage in.** A record faithfully describes whatever file it was given, including a fake image.
* **Lying about identity or context.** A caption, a name or "this is me" is the author's claim.
* **Perceptual-hash collisions** and adversarial near-duplicates when using pHash/geometric matching.
  See `BENCHMARKS.md` for measured error rates and their limits.
* **AI-image detection.** There is no detector; published 2026 benchmarks show open detectors failing on new
  generators and under compression (docs/DECISIONS.md D6).
* **Coerced or compromised signers**, and **rubber-hose** attacks on the key holder.
* **Metadata privacy of the timestamp request.** Calendars see the record hash and your IP address.
* **Legal admissibility.** Nothing here is legal advice or a legal standard of proof.

## 6. Reviewer's list of the weakest points

1. The camera check and the rule for famous people are gates in open code, and the first falls to a live face swap (T25,
   T28, T33).
2. How often the camera check refuses the right person has not been measured.
3. Error rates for faces come from LFW only: not balanced, no lookalikes, no rates below 1 in 1,000.
4. The page copy is made by the person who complains (T30).
5. Unencrypted private key at rest; no key rotation or revocation.
6. Block headers come from public explorers by default.
7. The first-party verifier page is trust-on-first-use.
8. Findings are personal data even though no embedding is stored, and the locker is not encrypted.
9. EVM registry anchors cannot be checked in the browser, and neither can a perceptual hash.
