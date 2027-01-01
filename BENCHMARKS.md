# Benchmarks

Single source of truth for every number quoted in the README or on a resume. A number appears here only if
a command in this repo reproduces it. Detailed methodology and caveats for the face and pHash work live in
[docs/EVALUATION.md](docs/EVALUATION.md); raw LFW output is [docs/results/lfw_benchmark.json](docs/results/lfw_benchmark.json).

## Environment

| | |
|---|---|
| Machine | Windows 11 Home 10.0.26300, Intel64 Family 6 Model 191 CPU, NVIDIA RTX 4050 Laptop GPU (6 GB) |
| Python / key libs | 3.13.13, OpenCV 5.0.0.93, NumPy 2.2.6, ONNX Runtime 1.31.1 (LFW run recorded 1.23.2), c2pa-python 0.38.0 |
| Single machine | Cross-machine variance has **not** been measured |

## Status of each result

| ID | Result | Reproduce | Status |
|---|---|---|---|
| B1 | LFW 10-fold: SFace 99.32%, ArcFace-R50 99.65%, R100 99.63% | `python scripts/benchmark_face.py --engines opencv,arcface-r50,arcface-r100 --json out.json` | Taken from the repo's recorded run (2026-10-30). **Not re-run** in the 2026-11-02 audit |
| B2 | Stress tests (downscale, rotate, JPEG, blur, occlusion), 600 pairs each | same script | As B1. ~1-point differences are noise |
| B3 | pHash on synthetic images (12 transforms, 40 images) | `python scripts/evaluate_phash.py --threshold 12 --images 40` | Recorded; synthetic data, shows mechanism only |
| B4 | Geometric verification inliers | `tests/test_geometry.py` | Synthetic mechanism check. **Real-photo results are B7 below** |
| B5 | Gas: single 74,464; Merkle batch ~74 gas/record at N=1000 | `tests/test_registry_evm.py` | Needs `requirements-evm.txt`. Contract tests **ran and passed** on Ubuntu/WSL 2026-11-02 (gas assertions are inside them); exact gas figures not separately printed |
| B6 | Test suite, version 3.0: **Windows 986 passed / 1 skipped** (skip = EVM module; includes 26 real-browser tests and 7 tests of the built Windows app); ruff, ruff-format, mypy clean; `npm test` 33/33 | `pytest tests -q`, `ruff check src tests scripts`, `mypy`, `npm --prefix web test` | **Run 2027-01-01**. The contract tests were last run locally on Ubuntu on 2026-11-03 and run in CI on every push |
| B7 | Image-derivative recall / false accepts on real photographs (LFW-based labelled set, 300 sources, 3,600 positives, 683 negatives) | `python scripts/evaluate_provenance.py --sources 300 --seed 20261103 --json docs/results/provenance_eval.json` | **Run 2026-11-03**; see section B7 |
| B8 | The checker page agrees with the Python reference (canonical bytes, signature, OTS, saved page, tamper cases) | `npm --prefix web test` and `pytest tests/test_verifier_browser.py` (6 tests, real Chrome) | **Run 2027-01-01**: all pass |
| B9 | Tamper suite: 6 forgeries rejected, control passes | `python -m src.main tamper-demo --suite attestation --image tests/data/query.png` | **Run 2026-11-03**; also in `tests/test_attest_and_signing.py` |
| B10 | One face against many: the chance of a false match with a fixed line and with the moving one | `python scripts/many_faces.py` | **Worked out 2026-12-28** from the rates of B1; see section B10 |
| B11 | OpenTimestamps on the live network: one record submitted 2026-11-03, confirmed in Bitcoin block 974343 (2026-11-03 04:24 UTC), verified 2026-12-28 | `python -m src.main verify --record docs/examples/live-ots-attestation.json --image tests/data/query.png` | **Run 2026-12-28** (needs network) |
| B12 | Camera check: no print of a portrait passes a turn to the side with ArcFace; 25 of 773,231 pairs of tilts do with one of the two engines | `python scripts/evaluate_camera_check.py --json docs/results/camera_check.json` | **Run 2026-12-28** on two portraits; see section B12 |
| B13 | One real search for a famous person: 1,126 pages suggested, 803 of them with her face | `python scripts/evaluate_search.py` with the saved answers | **Run 2027-01-01** for one person; see section B13 |

## B7. Image-derivative decision on real photographs (labelled set)

Question: given a source photo S and a candidate C, does the pipeline's derivative test (pHash distance <= 12 OR
SIFT+RANSAC geometric match, the project defaults, untuned) say "C is S, edited or re-encoded"?

* **Reproduce:** `python scripts/fetch_lfw.py` then `python scripts/evaluate_provenance.py --sources 300 --seed 20261103 --json docs/results/provenance_eval.json`
* **Data:** 300 randomly chosen LFW photos (250x250 web news photos; a public research set, not redistributed here).
  Labels are by construction: 12 transformations of S are positives; a random photo of a *different* person and a
  *different photo of the same person* are negatives. No human labelling.
* **Environment:** Python 3.13.13, OpenCV 5.0.0, Windows-11-10.0.26300-SP0; 144.3 s wall time on a shared, busy machine.
* **Statistics:** Wilson 95% intervals; "0 of N" is reported with the rule-of-three upper bound, not as zero.

### Recall on edited copies (true positives; n = 300 each)

| Transformation | pHash only | Geometric only | Pipeline (either) [95% CI] |
|---|---|---|---|
| identical copy | 100.0% (300/300) | 100.0% (300/300) | **100.0% (300/300)** [98.7, 100.0] |
| jpeg q50 | 100.0% (300/300) | 100.0% (300/300) | **100.0% (300/300)** [98.7, 100.0] |
| jpeg q20 | 100.0% (300/300) | 100.0% (300/300) | **100.0% (300/300)** [98.7, 100.0] |
| resize 50% | 100.0% (300/300) | 100.0% (300/300) | **100.0% (300/300)** [98.7, 100.0] |
| resize 25% | 100.0% (300/300) | 85.0% (255/300) | **100.0% (300/300)** [98.7, 100.0] |
| blur sigma 2 | 100.0% (300/300) | 97.3% (292/300) | **100.0% (300/300)** [98.7, 100.0] |
| brightness +30 | 100.0% (300/300) | 100.0% (300/300) | **100.0% (300/300)** [98.7, 100.0] |
| crop 90% | 71.0% (213/300) | 100.0% (300/300) | **100.0% (300/300)** [98.7, 100.0] |
| crop 70% | 0.0% (0/300) | 100.0% (300/300) | **100.0% (300/300)** [98.7, 100.0] |
| rotate 10 deg | 21.0% (63/300) | 100.0% (300/300) | **100.0% (300/300)** [98.7, 100.0] |
| mirror | 0.0% (0/300) | 100.0% (300/300) | **100.0% (300/300)** [98.7, 100.0] |
| screenshot-like | 0.7% (2/300) | 99.0% (297/300) | **99.0% (297/300)** [97.1, 99.7] |

### False accepts (negatives)

| Negative class | n | pHash | Geometric | Pipeline (either) |
|---|---|---|---|---|
| Unrelated photo | 600 | 0.0% (0/600) | 0.0% (0/600) | **0.0% (0/600)** [0.0, 0.6], upper bound ~0.5% |
| Same person, different photo | 83 | 1.2% (1/83) | 1.2% (1/83) | **1.2% (1/83)** [0.2, 6.5] |

Closest unrelated pair: pHash distance 16/64 (limit 12); most geometric inliers on any
unrelated pair: 14 (limit 25).

### Exact SHA-256 binding (the browser verifier and `verify --image`)

0 of 3300 edited copies
were accepted as the original (upper bound 0.09%). This is by design: exact binding has
**zero tolerance**, so a re-encoded or screenshotted copy never matches the attested bytes. Near-copy matching is a
separate, weaker tool (pHash / geometric) with the error rates above.

### How to read this, and what it does not show

* pHash alone misses crops, rotations, mirrored copies and screenshot-like re-captures; the geometric test recovers
  them. On this data the combination catches every transformation tested at >= 99%, with no unrelated false accept in 600.
* This **replaces the earlier synthetic-only evidence** for the geometric verifier (docs/EVALUATION.md section 2b) with
  real photographs, but only of one kind: face-centred, 250 px, mostly frontal news photos.
* **Not measured:** phone photos, memes, screenshots of text or UI, logos, repeated textures (where geometric
  false matches are most likely), adversarially chosen negatives, large crops below 70%, stacked edits
  (crop + rotate + recompress), and heavily re-lit versions.
* The same-person hard negative has only 83 trials (few LFW identities have two photos among random picks), so its
  interval is wide. The single accept (`Mikhail_Kasyanov_0004` vs `_0003`, pHash distance 6, 31 geometric inliers) was
  inspected by eye: two frames of the same press event with near-identical framing, background and clothing. It is
  arguably a correct "related image" hit that the labelling scheme calls a negative, not a clear error. Treat the
  same-person rate as unmeasured at useful precision, not as 1.2%.
* This is a *provenance-of-the-image* test. Whether two photos show the same person is a different question
  measured in B1/B2 (and only on LFW).

## B10. One face against many

Question: B1 compares two photos. A search compares one face with every face on every page it returns. How often does at
least one stranger get called a match?

* **Reproduce:** `python scripts/many_faces.py`
* **Method:** arithmetic, not a new measurement. If a stranger passes a line with probability *p*, at least one of *n*
  passes with probability 1 - (1 - *p*)^*n*. *p* comes from the 3,000 LFW pairs of different people in B1. FaceProof
  turns this around: it takes the line at which the whole case stays at or below 1% (`src/verification/odds.py`).

| Faces compared | SFace, fixed at 0.363 | SFace, moving line | ArcFace-R50, fixed at 0.25 | ArcFace-R50, moving line |
|---|---|---|---|---|
| 1 | 0.09% | 0.09% (0.363) | 0.04% | 0.04% (0.250) |
| 10 | 0.9% | 0.9% (0.363) | 0.4% | 0.4% (0.250) |
| 25 | 2.1% | 1.0% (0.382) | 0.9% | 0.9% (0.250) |
| 60 | 5.0% | 1.0% (0.402) | 2.2% | 1.0% (0.272) |
| 100 | 8.3% | 1.0% (0.414) | 3.6% | 1.0% (0.286) |
| 1,000 | 58% | 1.0% (0.461) | 31% | 1.0% (0.342) |

What this does not show:

* **Every row relies on extrapolation.** The smallest rate that was measured is 1 in 1,000, which is three pairs. Below
  it the scores of strangers are treated as normally distributed. Real tails are usually fatter, so the true chance is
  probably higher. A comparison of all pairs of LFW identities would measure it to about 1 in a million.
* LFW strangers are random. A search engine returns people who look alike, which is harder.
* The price is missed matches: at 1,000 faces a photo of you that scores between 0.250 and 0.342 is shown as *possible*,
  not as a match. How often that happens was not measured beyond LFW.

## B12. The camera check

Question: can a printed photograph of the person, held up to the camera and tilted, pass?

* **Reproduce:** `python scripts/evaluate_camera_check.py --json docs/results/camera_check.json` (about half a minute)
* **Data:** two public-domain portraits, tilted by computer in steps of 5 degrees up to 65 sideways and 60 back, seen by a
  simulated 640 by 480 camera, with both face engines.
* **The attack:** every pair of tilts, one to be accepted as looking ahead and the other as a turn. The print may start out
  tilted, which is stronger than tilting a straight one.

| Engine, portrait | Pairs of tilts | A turn to the side by the five points alone | And not flat by the pixels | Starting poses with both sides |
|---|---|---|---|---|
| SFace, Hopper | 260,380 | 185 | 14 | 1 of 470 |
| SFace, Collins | 208,320 | 52 | 11 | 0 of 420 |
| ArcFace-R50, Hopper | 153,061 | 2 | 0 | 0 of 269 |
| ArcFace-R50, Collins | 151,470 | 3 | 0 | 0 of 255 |

Every order the check draws contains a turn to each side, so a print can only pass from a starting pose that has both.

* **What this replaced.** The first version trusted the five points of the face detector and was only tested with prints
  that started straight; none of those passed. Prints that started tilted got through single turns in 0.1% to 1% of all
  pairs. The pixel test, the rule for the starting pose and the rule for the order were added because of that.
* The 25 pairs that are left all need the print at 45 degrees or more at one end, where the small detector (YuNet)
  misreads it.
* **Nods are not proof of depth.** Prints can imitate them (28 to 875 pairs per direction and row). They only make the
  order harder to guess: there are 62 orders, so a recording that turns at random is right about once in 62 attempts.
* **Not measured:** how often the right person is refused. That needs people; heads were only simulated
  (`tests/test_sheet.py`). Also not in it: bent prints, masks, real cameras, other faces, and a live face swap, which is
  expected to pass. This is not a presentation attack test in the sense of ISO/IEC 30107-3 and must not be called one.

## B13. One real search for a famous person

Question: what comes back for one photo and one name, and is it her?

* **Reproduce:** `python scripts/evaluate_search.py photo.jpg "Grace Hopper" --answers output/hopper.json --json docs/results/real_search.json`.
  The first run uses 12 SerpApi searches and keeps the answers; later runs read them. The pages are opened again each time,
  so the numbers move a little.
* **Data:** her public-domain Navy portrait, twelve questions asked on 2027-01-01, ArcFace-R50 on the GPU. Counts only are in
  [docs/results/real_search.json](docs/results/real_search.json), because the answers contain text that belongs to others.

| | Pages |
|---|---|
| Suggested by the search engine, each counted once | 1,126 |
| **Her face, by the measurement** | **803** (751 *match*, 52 *possible*) |
| &nbsp;&nbsp;of these, copies of the photo that was put in | 425 |
| Somebody else | 226 |
| No face found | 97 |

The 803 pages show about 135 different pictures. They are on Facebook (182), Instagram (73), YouTube (44), Reddit (40),
LinkedIn (38), X (36), Pinterest (36), Wikipedia (35), TikTok (21), nine on other platforms, and 289 on other websites.

| Question | Pages | With her face | Found by no other question |
|---|---|---|---|
| Lens, exact copies | 398 | 397 | 372 |
| Lens, similar pictures | 60 | 55 | 16 |
| Lens, similar pictures, with the name | 57 | 57 | 24 |
| Images, the name | 85 | 69 | 41 |
| Images, the name on Facebook | 89 | 78 | 66 |
| on Instagram | 80 | 61 | 54 |
| on Pinterest | 83 | 35 | 32 |
| on X | 79 | 34 | 34 |
| on YouTube | 83 | 30 | 29 |
| on Reddit | 76 | 25 | 24 |
| on LinkedIn | 42 | 25 | 24 |
| on TikTok | 79 | 21 | 20 |

The photo alone (the first two) leads to 440 of the 803, the first four questions to 520.

**Is it her?** A check without the face: 566 of the 803 pages name her in their title or address, in Latin letters. Pages that
show the same picture belong together, and 128 of the 135 pictures, with 796 of the pages, have at least one page that names
her. This is support and not proof. The matches were not all looked at, so no error rate is claimed.

What this does not show:

* **One search for one very famous person.** Nothing follows from it for anybody else.
* How many pages exist, and so how many were missed. Some of the 226 and 97 will be her, turned away, tiny or drawn.
* 204 of the 226 name her in their title or address all the same. At least 73 of them are about the conference named after
  her; others show people who talk about her. Asking by name brings them, and comparing faces takes them out again.

**How long it takes.** Seven runs opened and compared all 1,126 pages: four in 81 to 97 seconds, three in 210 to 221. The
program was the same, and so were the results. Without the network the same comparison also ran up to four times slower at
some moments than at others, so the difference comes from this laptop and what else it was doing. Before the changes of this
version, the first 200 pages alone took 236 seconds. Asking the twelve questions comes on top, and was not timed by itself.

## Not measured (do not claim)

* Copy recognition on anything but LFW portraits (B7): phone photos, screenshots of text, logos and repeated textures are the biggest gaps.
* How many of the pages that show a face a web search finds. Nobody knows how many there are. B13 counts what came back.
* The camera check on real people (B12).
* Any demographic breakdown of face matching; IJB-C, CFP-FP, AgeDB; masks; age gaps.
* Any AI-image *detector*: none is implemented, on purpose (docs/DECISIONS.md D6). Only declared metadata signals exist and they are not scored.
* CPU-only ArcFace latency.

## Rules

1. Report negative results.
2. A result changes status only after its command is run and the output is recorded here with date and hardware.
