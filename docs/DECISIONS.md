# Decisions

Format: date, decision, why, alternatives, status. Newest last. Entries before 2026-11-02 are reconstructed from
the repo history (`CHANGELOG.md`, `docs/PIPELINE.md`) and marked *inherited*.

## Inherited (pre-audit)

* **Evidence labels: "face match" vs "image derivative", never merged.** Prevents overstating image similarity as identity.
* **Restricted RFC 8785 canonicalisation, named as such.** Floats rejected; honest label beats a false "JCS" claim.
* **Fail-closed verification, exit code 6 = inconclusive.** An unreachable chain is never a pass.
* **Only `keccak256(url)` goes on-chain, never face data.**
* **Merkle batching (RFC 6962) for anchoring.** Amortises gas; leaf binds the URL commitment.
* **Default engine stays permissive (OpenCV YuNet+SFace); InsightFace weights opt-in** because they are non-commercial research only.

## 2026-11-02: Phase 0 (reproducibility)

* **Split EVM test extras into `requirements-evm.txt`.** `eth-tester[py-evm]` -> `safe-pysha3` fails to build on Windows (verified), which broke
  `pip install -r requirements-dev.txt` entirely and left the project's `.venv` half-installed. Dev install is now pure wheels.
  Cost: contract tests silently skip locally; mitigated by a CI step that fails if they skip.
* **README test-count claim qualified.** Re-run: Windows 665 passed/1 skipped; Ubuntu+EVM 688 passed/7 skipped of 695 collected. 695 passing requires the git-ignored C2PA sample and `node`. Also found: `constraints.txt` (resolved on 3.13) does not install on Python 3.14; use 3.13 until re-resolved.
* **`.req-tmp.txt` and `*.mp4` git-ignored.** The untracked 130 MB recording must not be committed by accident. Nothing deleted.

## 2026-11-03: decisions taken while executing the approved roadmap

The owner asked for the whole plan to be executed in one pass. The five open questions of 2026-11-02 were answered
with the recommendations below. Each is reversible and each is the owner's to overturn.

### D1. Anchoring: OpenTimestamps is the recommended backend; the EVM registry stays as an option

* **Chosen:** `--anchor ots` (Bitcoin via OpenTimestamps) added and recommended; `--anchor chain` stays the default of
  `register` for backward compatibility; `attest` defaults to `none` (fully offline).
* **Why:** an anchor can only prove "this hash existed by time T". OpenTimestamps proves exactly that with no wallet,
  no gas, no contract to deploy or trust and no testnet whose lifetime is uncertain (Ethereum announced end of support
  for Sepolia on 2026-09-30; the effect on Base Sepolia was not confirmed). Verification is a Merkle path plus one
  Bitcoin header; the proof file is independent of this project.
* **Why the default was not flipped:** `register` writing to a network by default would send data to third parties
  without consent and break every existing record and test. Flipping the default is a v3 decision.
* **Alternatives considered:**
  * *Sigstore Rekor v2* (GA, tile-based, no gas). A transparency log with inclusion proofs; built for software-signing
    entries, and I did not confirm that the public instance accepts arbitrary image-record entries. It also returns no
    signed timestamp itself (a separate timestamp service is needed). **Not implemented**; the Merkle code here is
    already RFC 6962-shaped, so a Rekor backend would be a thin adapter if the log accepts the entry type.
  * *EAS on a mainnet L2 (Base).* Adds attester identity and schemas, at the price of a gas wallet, an operator and a
    per-record fee (secondary sources put Base transfers at roughly $0.001-$0.02; not measured by me). Worth it only if a
    verifier needs an on-chain attester identity, which the Ed25519 signature already provides off-chain.
  * *Keep the self-deployed contract.* Fine as a demo; a testnet registry is not a product. It remains selectable.
* **Verified live:** with the owner's approval, one record hash was submitted on 2026-11-03 and accepted by all three
  public calendars. On 2026-12-28 it was upgraded and verified against the real header of Bitcoin block 974343.

### D2. The one-to-many search stays, but is opt-in, secondary, and separated from the core

> Replaced by D10 and D20 on 2026-12-28: the search is the point of the program again, with rules about whose face it may
> follow.

* **Chosen:** the product's centre is `attest` + the verifier, which never process a face. The search-and-face-match
  "trace" flow remains behind per-provider consent flags and is labelled as the only face-analysing part (UI, README,
  `docs/PRIVACY.md`).
* **Why:** removing it deletes a working, tested, measured feature; keeping it as the default contradicts "never
  identification". Making it explicit and optional is the honest middle.
* **Residual risk:** a reviewer can still say a face-similarity search over provider results is face recognition.
  It produces a similarity measurement and never names anyone, but it is biometric processing of third parties' images.

### D3. LICENSE

Left to the owner at the time, who has since added MIT. The InsightFace weights are non-commercial and are never shipped with the code.

### D4. `assets/demo_*.png`: left in place

They show third parties' photographs from public posts (the README already warns). Deleting files needs the owner.

### D5. Node and browser tooling: approved implicitly by "complete the plan"

`node --test` (Node >= 24, no extra package) runs the verifier tests. Playwright (Python) drives an installed
Chrome/Edge; no browser download.

### D6. No AI-image detector

* **Chosen:** "synthetic-media signals" are *declarations read from the file* (C2PA `digitalSourceType`, XMP
  `DigitalSourceType`, generator chunks written by local tools). They are labelled `is_detector: false` and
  `absence_proves_nothing: true`.
* **Why:** 2026 benchmarks report open detectors failing on newer generators and collapsing under compression (e.g.
  one study found 18-30% average accuracy on current commercial generators; NTIRE 2026 reports a large
  clean-vs-distorted robustness gap). Shipping one would require publishing error rates that I could not honestly make
  look good, and downloading third-party weights I could not vet. Google's SynthID Detector (public 2026-10-07)
  only recognises media from adopting vendors and has no local path, so it cannot be a private signal.
* **Revisit if:** a detector with a measured, published error rate on a held-out, recompressed set can be added behind a
  flag, with its failure cases printed next to its score.

### D7. The browser verifier does exact-byte binding only; no ONNX, no face model, no pHash

* **Why:** the wedge says the verifier never identifies anyone; shipping a face model into the verification page would
  contradict that and add a large attack surface. pHash in JS would have to match OpenCV's DCT bit-for-bit, which is
  unproven. Near-copy matching stays in the CLI.
* **Brief said:** "WASM/ONNX Runtime Web". Not done, deliberately; documented here so it is not mistaken for an omission.

### D8. Signatures: Ed25519 over the record hash, key pinned out of band

* **Why:** the hash proves consistency, not authorship. Ed25519 is in WebCrypto (Chrome 137+, Firefox, Safari), so the
  verifier needs no library. Domain-separated message (`faceproof-record-v1\0` + hash).
* **Not done:** key rotation, revocation, passphrase-protected keys, transparency for keys. Listed in THREAT_MODEL.md.

### D9. C2PA: write a pointer, read with trust anchors you supply

* **Why:** C2PA already solves hard-binding signed provenance for cameras and tools. FaceProof embeds only a reference
  (`org.faceproof.record`) and reads Content Credentials. Trust: no trust list is bundled or downloaded; pass your own
  anchors (`C2PA_TRUST_ANCHORS_FILE`). A self-made certificate is reported *untrusted*.
* **Known limit:** embedding changes the file bytes, so the embedded file's SHA-256 differs from the one in the record.
* **Not done:** reading C2PA in the browser (`@contentauth/c2pa-web` was not evaluated: bundle size, licence, and its
  default network calls for trust/CAWG checks were not verified).

## 2026-12-28: version 3.0, someone is using my face

Before this, the repository held good parts without a reason to use them: a face search that anyone could point at a
stranger, and records that proved nothing anybody needed. Version 3.0 picks one person and one problem: a photo of you is
in a fake profile or a scam ad, and you want it gone.

### D10. A search for your own face needs the camera

> D20 adds two searches that need no camera: copies of a photo, and famous people. For everybody else this still holds.

* **Chosen:** the camera has to see the face on file and see it turn four times, in the app and on the command line.
* **Why:** a tool that finds a face on the web is a tool for stalking unless it only looks for the person using it. A
  sentence in the README does not change that; a gate does.
* **Cost:** it needs a camera, and it can refuse the right person. How often is not measured yet.
* **What it is not:** the code is open and runs on the user's own computer, so whoever wants to can take the check out. A
  live face swap would pass as well. It stops casual misuse, and it says so.

### D11. The points propose, the pixels confirm

* **Chosen:** a turn to the side counts when the nose moved across the face *and* the two views do not fit one flat sheet.
* **Why:** the first version trusted the five points of the face detector. A script that tries every pair of tilts showed
  that a print which starts out tilted can mislead the detector. The detector has learned what faces look like, so it is
  no witness against a picture of a face; an alignment of the pixels has learned nothing.
* **Not chosen:** a trained anti-spoofing model. The free ones come without error rates that hold outside their own
  data, and it would be one more model whose decision nobody can explain.
* **Checked:** BENCHMARKS B12.

### D12. The threshold depends on how many faces were compared

* **Chosen:** two lines. *Possible* is the engine's usual threshold. *Match* moves up so that the chance of any stranger
  crossing it in the whole case stays at or below 1% (the Šidák correction, `src/verification/odds.py`).
* **Why:** LFW accuracy is about one comparison. A search makes hundreds, and with the usual threshold the default engine
  would call a stranger a match in 8% of searches with 100 faces.
* **Cost:** more real matches end up as *possible*. They are still shown, so the person can look.
* **Known weakness:** the tail beyond 1 in 1,000 is extrapolated from 3,000 pairs, and a search engine returns lookalikes.
  That is why D13 exists.

### D13. A match becomes evidence only when the person says so

* **Chosen:** nothing is stored until the person has seen both faces and answered "that is me". The record contains that
  answer next to the measurement, as a separate statement.
* **Why:** a score cannot tell twins apart, and a wrong takedown letter hurts somebody. The person in the photo is the one
  expert on the question.

### D14. The evidence is the page, not a screenshot

* **Chosen:** the server's own answers are stored as a web archive (WARC 1.1), and its hash is sealed with the record.
* **Why:** anybody can draw a screenshot. A WARC holds the headers and bytes, and archive tools can open it.
* **What is still missing, and said so:** the person who complains made the copy, and HTTPS does not prove the sender to a
  third party. The Internet Archive can be asked for an independent copy. TLSNotary and signed exchanges were considered:
  the first needs a notary service and the second needs the website to take part.

### D15. Bitcoin through OpenTimestamps, right after the match

* **Chosen:** the app offers to lock a finding when it is kept (D1 explains the choice of OpenTimestamps).
* **Why a blockchain at all:** the person making the evidence has a reason to back-date it, and so does the other side to
  claim that they did. The date must come from something neither controls. That is the one thing a public chain is good
  at, and the only thing it is used for here.
* **Alternatives:** a trusted timestamp server (RFC 3161) works too, but then somebody has to trust that company and its
  certificates in ten years. A server of our own would prove nothing.

### D16. Names stay out

* The program has no list of people, no accounts and no names that it could attach to a face. It never answers "who is
  this?". It can only check the name of a famous person that the user typed (D20), and that name is in the record if one of
  their pages is kept.

### D17. Block explorers are asked at the same time

* **Chosen:** those that answer must agree. Once one has answered the others get five more seconds, and a silent one is
  not asked again in the same check.
* **Why:** with one of the two unreachable, a check took over two minutes.
* **Cost:** a slow explorer that would have disagreed can be missed. For full independence, check the `.ots` file against
  your own node.

### D18. The website is the program, played back

* **Chosen:** the public page runs the app's own interface on a recording of its built-in example. The recording holds the
  real answers of the real program (`scripts/record_example.py`).
* **Why:** a demo with a live backend would mean receiving strangers' faces on a server, which this project exists to
  avoid. A mock-up would be a promise instead of a proof.

### D19. The Windows app is a PyInstaller folder in a ZIP

* **Chosen:** PyInstaller, one folder, opening in the user's own browser. A button on the page and an icon next to the
  clock quit it.
* **Not Tauri:** it would need Rust and the Microsoft C++ build tools, and the Python side would still have to be frozen
  with PyInstaller to run as a sidecar. Its gain is a window of its own, which the app does not need.
* **Not one single `.exe`:** that form unpacks all 230 MB to a temporary folder at every start.
* **Left out:** web3 and onnxruntime (optional features) and OpenCV's video reader (29 MB, never used). YuNet and SFace are
  in it, because nothing works without a face model and their licences allow it. The InsightFace weights may never be
  shipped; the build stops if it finds them, a key or an `.env` file in its output.
* **Cost:** unsigned, so Windows warns the first time. OpenCV needs Windows' media libraries, which the "N" editions lack.

### D20. Three things to look for, each with its own condition

The project began as "put in a photo of a star, get every link". The camera rule of D10 had closed that door along with the
one it was meant to close. The two are different: finding a photo is not finding a person, and a star is not a stranger.

* **This photo.** Any photo, no condition. Only the picture is compared, and nothing is said about anybody's face. This is
  what TinEye and Google Lens do for everyone.
* **A famous person.** The user types the name, and the face in the photo has to match the pictures Wikidata has of that
  person, at the strict line of D12. Famous means: an entry with a picture, articles in at least five languages, and an
  adult or no longer alive. Every name that is tried raises the line, so guessing names does not work.
* **Me.** The camera check of D10.
* **Why a name first, and not "who is this?":** a program that puts names to faces is the thing to avoid. Here the user
  brings the name, and the program can only say yes or no to it.
* **Why Wikidata:** it is public, free, needs no key and names its sources. Five languages is a round number, not a measured
  one; it lets actors and athletes in and keeps most private people with an entry out.
* **Known gap:** people who are known in one country and have fewer than five articles are refused. Then "this photo" is
  what is left.
* **The letters stay with the person.** For a famous face the program writes no takedown letter: nobody should complain in
  somebody else's name.

### D21. The photo goes straight to the search service

* **Chosen:** SerpApi takes an upload and returns an id that Google Lens can read, for 10 minutes.
* **Before:** the photo was put on a public file host first, because Lens wanted a web address. Anybody who had the address
  could open it, and the hosts promised little.
* **Removed with it:** three upload clients, two settings and one consent flag.

### D22. Many small questions instead of one

* **Chosen:** for a famous person up to twelve searches run side by side: Lens for exact copies, Lens for similar pictures,
  Lens with the name, Google Images with the name, and Google Images limited to one platform at a time, for eight platforms.
  The answers are dealt out in turn, so that no platform is crowded out by a busy one, and pages found twice are merged.
* **Why:** one question returns what Google ranks first, and nothing makes it look at every platform. In the one real search
  that was counted (BENCHMARKS.md B13) the photo alone led to 440 pages with the face, the name brought that to 520, and the
  eight platforms to 803.
* **Cost:** twelve of the 250 searches in SerpApi's free month. The slip says the number before it is spent, and the
  platforms can be left out, which makes it four.
* **If some fail,** the rest still count, and the desk says how many failed.
* **Not chosen:** logging in to platforms or crawling them. It breaks their terms, and private accounts are private.

### D23. The desk pins up different pictures, and the list keeps every page

* **Chosen:** matches whose faces score 0.8 or more against each other are taken to show the same picture. The 24 places on
  the desk go to the closest page of each picture first. The list of links still has all pages.
* **Why:** a famous portrait is on hundreds of pages. Sorted by score alone, the desk showed one portrait 24 times. In the
  search of BENCHMARKS.md B13 it was on more than 300 of 803 pages; all of them together showed about 135 pictures.
* **Where 0.8 comes from:** that same search. In the 16 largest groups even the two least alike faces came from one picture,
  with a caption, a crop or other colours. The smaller model agrees: with the same limit it joins 99.7% of the pairs that the
  larger one scores at 0.9 or more, and 0.1% of those it scores below 0.7.
* **Limits:** the faces decide, not the pixels, so two frames of one film can count as one picture, and a photo that is
  very small can count as another one. That is why the desk says "about". No record mentions it.
* **Not chosen:** hiding the repeated pages. Somebody who wants a picture taken down needs every address.
