# How a case works, and why each stage is the way it is

Every stage below was chosen against an alternative and, where it could be measured, measured. Numbers and their
limits are in [BENCHMARKS.md](../BENCHMARKS.md) and [EVALUATION.md](EVALUATION.md); this page is about the design.

```
 your photo ──► detect ► align ► embed ► the face on file
                                             │
 what for?  this photo ──────────────────────────────────────────────────────────► copies only, no face compared
            a famous person ──► name ► Wikidata's pictures ► same face? ──────────► the search may follow the face
            me ──► camera ► same face? ► nose parallax ► not a flat sheet? ► 4 turns ──► the search may follow the face
                                             │
 2 to 12 questions, side by side ──► pages, merged ──► guarded, parallel download ──► every face in every picture
                                             │
              per picture:  cosine score ──► line for this many faces ──► match │ possible │ someone else
                            pHash, SIFT + RANSAC ──► the same photo, edited
                                             │
                    links by platform ──► you: "this is me", "this is her", "this is the same photo"
                                             │
 page saved as WARC ──► sealed record (restricted RFC 8785 + SHA-256) ──► OpenTimestamps ──► Bitcoin
                                             │
                                  takedown letter, proof ZIP
```

The app and the command line share this code. `src/cases/service.py` runs a case, `src/pipeline.py` the command line's
`register`, and both build their record in `src/verification/finding.py`, so a finding means the same thing in both.

## 1. Whose face may be followed

### A famous person (`src/cases/famous.py`)

The user types a name. Wikidata is asked for people with that name who have a picture, articles in at least five
languages, and a birthday at least 18 years ago or a date of death. Up to three pictures each of up to three people are
downloaded and compared with the photo, and one of them has to match at the *strong* line of section 3. The line counts
every picture tried in the case, so trying many names gets harder and not easier. From then on the recognised name is used,
not the typed one. The rule is explained in [DECISIONS.md](DECISIONS.md) D20.

### You: the camera check (`src/cases/presence.py`, `src/cases/sheet.py`)

The question is not "is this a living person" but "is this the person in the photo, and not a photo of them". Two
measurements answer the second half, and both must agree at every turn to the side:

* **Parallax of the nose.** The nose is written as a mix of the two eyes and the mouth:
  `nose = mouth + a (eye1 - mouth) + b (eye2 - mouth)`. Tilting or moving a flat print is close to an affine map, and an
  affine map leaves `a` and `b` alone. When a head turns, the nose is in front of that plane and slides across it.
* **One flat sheet?** The five points come from a neural network that has learned what faces look like, and a tilted
  print can mislead it. So the two views are also aligned pixel by pixel with the best projective map (ECC, from several
  starts, on images with local contrast evened out). Two views of a print then agree at 0.9 or more, two views of a turned
  head at 0.4 to 0.85.

The four turns come in one of 62 orders, a wrong one starts over with a new order, and the face must stay in view, in place
and alone. A passed check opens the search for 15 minutes. What still passes is listed in the module and in
[THREAT_MODEL.md](THREAT_MODEL.md).

## 2. Face detection and embedding

| | Original | Now (selectable) |
|---|---|---|
| Detector | YuNet (2023, small CPU model) | **SCRFD-10G** with 5-point landmarks, multi-scale letterbox, own decode + NMS |
| Alignment | OpenCV `alignCrop` | least-squares similarity transform (Umeyama) to the ArcFace 112x112 template |
| Embedder | SFace (MobileFaceNet, 128-d) | **ArcFace ResNet-50 / ResNet-100**, 512-d, optional flip test-time augmentation |
| Runtime | OpenCV DNN, CPU | **ONNX Runtime**, CUDA when present (CPU fallback), providers reported |
| Threshold | 0.363 (OpenCV's documented example; measured FAR-1e-3 point on LFW: 0.359) | per engine: FAR-1e-3 point on LFW plus a ~0.03 margin (0.25 / 0.28) |

`--engine opencv|arcface-r50|arcface-r100|auto`. `auto` picks the best engine whose weights are present.
Engines carry `commercial_use` and `model_license`; both go into every record, and the CLI prints the licence
whenever a non-commercial engine is used. **The InsightFace weights are non-commercial research only** — the
permissive `opencv` engine remains the default for exactly that reason.

### Choosing the subject face (a measured decision)

A group or street photo contains several faces. The first version used "the largest". On LFW that is wrong
often enough to matter: SCRFD finds more than one face in about 20% of LFW images (1,527 of 7,701), and scoring the largest instead of
the subject costs ArcFace-R50 2.4 points (97.3% vs 99.7% accuracy). The pipeline now
ranks faces by **prominence** — `sqrt(area)` weighted by closeness to the image centre — and warns when a second
face is within 60% of the winner so the user knows which face was used. Candidates are different: the query is
scored against *every* face in a candidate, so a subject in a crowd is not missed.

## 3. One score, many faces (`src/verification/odds.py`)

A benchmark threshold is set for one comparison. If a stranger crosses it with probability *p*, somebody among *n*
strangers crosses it with probability 1 - (1 - *p*)^*n*. So the app has two lines. *Possible* is the engine's usual
threshold. *Match* is the score at which the whole case stays at or below a 1% chance of a false match, which is the
Šidák correction. The false match rates come from the LFW run, and between and beyond the measured points the scores of
strangers are treated as normally distributed. No single face is ever called rarer than 1 in a million.

The number of faces grows while a search runs, so a picture can move from *match* to *possible*. The record stores both
lines, the number of faces and the policy's name, so the decision can be judged again later.

## 4. Asking, and downloading what strangers put online

`src/search/serpapi_lens.py` turns one case into several questions and asks them side by side:

| Looking for | Google Lens | Google Images |
|---|---|---|
| this photo | exact copies, similar pictures | |
| me | exact copies, similar pictures | |
| a famous person | the same two, and similar pictures with the name | the name; then the name on each of eight platforms |

Answers are taken in turn, one page from each question, until the limit (1,500) is reached. Pages are the same when their
addresses are the same without tracking parameters. A question that failed does not stop the others and is reported.
`src/platforms.py` says which website belongs to which platform.

Candidate pages are untrusted input (SSRF-guarded, size- and pixel-bounded, redirects re-validated). Downloads are
I/O-bound, so they run in a bounded pool a few candidates ahead of analysis; results are still consumed in order,
so output and selection are deterministic. With *simulated* 150 ms latency, 8 candidates take 0.31 s with 4
workers instead of 1.21 s sequentially (`tests/test_download_concurrency.py`). It now uses 12, and the perceptual hash and
the keypoints of section 5 are worked out there too.

Real sites are slow or refuse. A picture gets 8 seconds to answer and 20 in all. After three failures in a row a site is
not asked for full pictures again during that search, and the search engine's small copy is measured instead; the record
states which of the two it was. In the search of BENCHMARKS.md B13, 651 of 1,126 pictures were measured on the small copy;
for 377 of them the search engine gave no other address.

A person can end a long search at any time. What was compared up to then counts, and the desk says how far it got.

## 5. The same photo (`src/verification/geometry.py`)

Besides the face, the picture itself is compared with the photo on file:

* a 64-bit **perceptual hash** within the distance limit, which catches re-saved, shrunk and blurred copies;
* **SIFT keypoints**, Lowe's ratio test and a RANSAC homography, tried as-is and mirrored. It is accepted with at least 25
  inliers, an inlier ratio of 0.30 and a transform that is not degenerate. This recovers the crops, tilts and mirrored
  copies that the hash misses, and it can be explained: the record stores the counts.

"The same face" and "the same photo" are separate findings with separate wording. They also need different letters: a
photo you took can be a copyright matter, another photo of you is not.

## 6. Content Credentials (C2PA)

The source image and the matched candidate are checked for a C2PA manifest. This is the industry provenance
standard (signed, tamper-evident metadata written by cameras, editors and generative-AI tools) and it is evidence
that needs no search engine, no face model and no hash. `valid` means the signature and hashes verify, **not** that
the signer is trusted (`untrusted_signer` is reported separately); `absent` is the common case and proves nothing;
`ai_generated` is only what the signer's manifest declares.

## 7. Keeping a page (`src/cases/capture.py`)

When the user confirms a page and keeps it, it is fetched again and stored as a web archive: the request, the server's answer
with its headers, the picture that was measured, and the redirects on the way. Any WARC tool can open it. A page drawn by
scripts or shown only to signed-in visitors comes back mostly empty, and the record then says so. On request the Internet
Archive makes a second copy that the user has no control over.

## 8. Sealing and anchoring

The record is canonicalised (a **restricted** RFC 8785 profile, named as such), hashed with SHA-256 and anchored.
Two modes:

* **single** — one transaction per record (registry v2/v3 `register`).
* **Merkle batch** — `register --anchor-mode batch`, then `anchor-batch`: one transaction registers the RFC 6962
  root over N records; each record keeps a ~log2(N)-hash inclusion proof, and the leaf binds the URL commitment.
  Gas is that of one transaction however large N is (tested on an in-process EVM). Needs registry v3.

The tree is the Certificate Transparency construction (domain-separated leaf/node hashes) and is checked against
CT reference values, an independent implementation and exhaustive proofs.

For findings the app uses OpenTimestamps: one 32-byte hash, no wallet and no fee. See [DECISIONS.md](DECISIONS.md) D1 and
D15 for why, and [DEPLOYMENT.md](DEPLOYMENT.md) for the registry.

## What is deliberately *not* done

* No list of people, no gallery, and no answer to "who is this?". One face on file, for as long as the case is open.
* No claim of state-of-the-art accuracy: LFW is saturated, and IJB-C, CFP-FP and AgeDB were not run.
* No AI image detector: C2PA states what a signer declares; this tool does not guess.
* No automatic takedown requests. The letter is written, and a person reads it, signs it and sends it.
