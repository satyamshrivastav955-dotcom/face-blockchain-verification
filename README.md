# FaceProof

**Where on the web is this face? One photo in, a list of links out, and proof of the pages that matter.**

Put down a photo of a star, of yourself, or any other. FaceProof searches the web and the big platforms for it, opens every picture that comes back, measures the faces in it on your computer, and lists the pages by platform. A page that matters can be kept as evidence with a date nobody can move. There is no account and no server behind it.

[**Try the example in your browser**](https://satyamshrivastav955-dotcom.github.io/face-blockchain-verification/) · [Check a proof file](https://satyamshrivastav955-dotcom.github.io/face-blockchain-verification/verifier/) · [Install](#install) · [Measured results](#measured-results) · [What it can't do](#what-it-cant-do)

![The desk: a case file with a portrait, and red strings to four photos of the same face, each tagged with its score](assets/readme/desk.webp)

<sub>The built-in example. The portraits are in the public domain: Grace Hopper (US Navy) and Eileen Collins (NASA). `python scripts/capture_screenshots.py` takes these pictures from the running program.</sub>

## What it does

There are three things to look for:

| Look for | You get | It asks for |
|---|---|---|
| **This photo** | Copies of it, also cropped, mirrored or saved again | Nothing. Works for any photo |
| **A famous person** | Photos of them, across the web and the big platforms | Their name. The face has to match the pictures [Wikidata](https://www.wikidata.org) has of them |
| **Me** | Photos with your face in them | A camera check: you turn your head four times, in an order drawn at random |

Then, for each of them:

1. **Search.** Google Lens looks for the picture. For a famous person, Google Images also looks for the name, on the whole web and once each on Instagram, Facebook, X, YouTube, TikTok, Reddit, LinkedIn and Pinterest. TinEye works as well, for copies of a photo.
2. **Measure.** Search engines guess. FaceProof opens up to 1,500 pictures, finds every face in them and measures each one itself. Strangers are put aside.
3. **List.** The pages that are left, sorted by platform, to open, to copy, or to save as a spreadsheet.
4. **Keep.** For a page that matters, it saves what the server sent, not a screenshot that anyone could draw. The page, the picture and the measurement are sealed together, and the seal goes into a Bitcoin block.
5. **Report.** If it is your face or your photo, it also writes the takedown letter. You read it and send it yourself.

You can also skip the search and lay down photos that you found yourself. That needs no key, no camera and no internet.

| Two faces, one score, and your answer | A letter ready to send |
|---|---|
| ![A photo from a page next to the photo on file, with the score and the question whether it is the same person](assets/readme/plate.webp) | ![A finding in the evidence locker with its takedown letter](assets/readme/letter.webp) |

## Install

### On Windows, without Python

Get `FaceProof-3.0.0-windows.zip` (111 MB) from the [releases page](https://github.com/satyamshrivastav955-dotcom/face-blockchain-verification/releases), extract it and double-click **FaceProof**. If there is no release for this version yet, [build it](#building-the-windows-app).

The app isn't signed with a paid certificate, so Windows may say "Windows protected your PC" the first time. If the ZIP came from this project's own page, choose *More info*, then *Run anyway*.

### From the source code

This works on Windows, macOS and Linux with Python 3.11 to 3.13 and Node.js 24.

```bash
git clone https://github.com/satyamshrivastav955-dotcom/face-blockchain-verification
cd face-blockchain-verification
pip install -r requirements-web.txt -c constraints.txt
python scripts/fetch_models.py
npm --prefix web ci
npm --prefix web run build
npm --prefix web run build:verifier
python -m src.web --open
```

It opens at `http://127.0.0.1:8765`. The example and your own photos work right away. A web search needs your own key from [SerpApi](https://serpapi.com) or [TinEye](https://services.tineye.com), which you can enter in the app. SerpApi's free plan has 250 searches a month. A famous person on every platform uses 12 of them, or 4 without the platforms; a photo or your own face uses 2.

`python scripts/sandbox.py` starts the same program with a temporary locker and a simulated Bitcoin, to try everything without sending anything.

## Measured results

The commands, the intervals and what was not measured are in [BENCHMARKS.md](BENCHMARKS.md).

| Question | Result | Data |
|---|---|---|
| Are these two photos the same person? | **99.65%** right with ArcFace-R50, 99.32% with the engine it comes with (SFace) | LFW, 6,000 pairs, 10-fold |
| Is this an edited copy of my photo? | **3,597 of 3,600** recognised: cropped, tilted, mirrored, blurred, shrunk, re-saved or put into a screenshot | 300 LFW photos, 12 versions each |
| Does it take an unrelated photo for a copy? | **0 of 600** (at most about 0.5%) | LFW |
| What does a real search for a famous person bring? | **803 links** to pages that show her face, out of 1,126 suggested. Her photo alone finds 440 of them, her name 80 more, asking each platform another 283 | One search, one person: Grace Hopper, 1 January 2027 |
| Can a tilted print pass a turn to the side? | **0 of 304,531** pairs of tilts with ArcFace, 25 of 468,700 with SFace. The check needs a turn to each side | Two portraits, a simulated camera |

### 99.65% of what?

LFW compares two photos at a time. A search compares one face with everyone on every page it brings back, and each of them is one more chance for a stranger to look alike. With one fixed threshold, this is the chance that at least one stranger is called a match:

| Faces compared | SFace, fixed at 0.363 | ArcFace-R50, fixed at 0.25 | Either, with FaceProof's moving line |
|---|---|---|---|
| 1 | 0.09% | 0.04% | the same |
| 25 | 2.1% | 0.9% | 1% or less |
| 100 | 8.3% | 3.6% | 1% |
| 1,000 | 58% | 31% | 1% |

So the line for a *match* rises with the number of faces compared. A score between the old line and the new one is shown as *possibly the same*. [`src/verification/odds.py`](src/verification/odds.py) does this, and `python scripts/many_faces.py` prints the table.

It is worked out from 3,000 LFW pairs of different people, and rates below 1 in 1,000 are extrapolated. A search engine also returns people who look alike, which is harder than LFW. That is why the last word is yours.

## Why a blockchain

You could make a file today and say you made it in March. Evidence you made yourself needs a date that you don't control.

FaceProof hashes everything it sealed into 32 bytes and sends only that, through [OpenTimestamps](https://opentimestamps.org), into a Bitcoin block. It costs nothing and needs no wallet. After that, nobody can move the date, including you, and nobody has to trust FaceProof: the proof file can be checked in [any browser](https://satyamshrivastav955-dotcom.github.io/face-blockchain-verification/verifier/) or with the standard OpenTimestamps tools.

A real one is in [`docs/examples`](docs/examples/README.md), confirmed in Bitcoin block 974343:

```bash
python -m src.main verify --record docs/examples/live-ots-attestation.json --image tests/data/query.png
```

The Solidity registry from the first version is still here, as an option on the command line. It is tested on an in-process EVM and has never been deployed.

## What leaves your computer

| When you | It sends | To |
|---|---|---|
| Compare your own photos, or run the example | Nothing | |
| Do the camera check | Nothing. The pictures go to the program on your computer and are not stored | |
| Say who a famous person is | The name, not the photo | Wikidata. Its pictures of them come from Wikimedia Commons and are compared on your computer |
| Search the web | A copy of the photo without its metadata, and for a famous person the name | SerpApi and through it Google, or TinEye, after you agree. SerpApi says the link to an uploaded photo expires after 10 minutes |
| Look at the results | A normal request for each picture | The websites that were found |
| Keep a page as evidence | A normal visit to that page | The page's own server |
| Ask for a second copy | The address of the page | The Internet Archive |
| Lock evidence | A 32-byte hash | Public OpenTimestamps servers |
| Check a lock | A Bitcoin block number | Two public block explorers |

Photos, faces and face vectors stay in memory and are gone when you close the case. Only the pages you confirmed, and photos of your own that you put on record, are stored, in `~/.faceproof`. The program listens on your own machine only and has **no login**, so don't expose it to a network. More: [privacy](docs/PRIVACY.md), [threat model](docs/THREAT_MODEL.md).

## What it can't do

- **Find every page.** It finds what Google or TinEye has seen. Private accounts are never in there, and of Instagram and Facebook only a part. "Not found" doesn't mean "not there".
- **Tell you who a stranger is.** You say who it is and it checks that. It follows a face only if the face is famous or your own; for anybody else it finds copies of the one photo.
- **Tell twins apart.** They beat any threshold. That is one reason it asks you.
- **Stop a prepared attacker.** A live face swap fed in as a camera would pass the check, and so would someone who edits the code. It makes the honest way the easy one; it is not a bank's identity check. It was tested against prints, not yet on a group of people.
- **Prove who sent the page.** You made the copy. For a second witness, it can ask the Internet Archive for one of its own.
- **See every page as you do.** Pages drawn by scripts or shown only to signed-in visitors are saved mostly empty. The picture that was measured is stored either way.
- **Work equally well for everyone.** Accuracy was measured on LFW, which is not balanced, and not per group.

It has not had an independent security audit, and it is not legal advice.

## How it works

```mermaid
flowchart LR
  photo[Your photo] --> face["Find and measure the face<br/>YuNet + SFace, or SCRFD + ArcFace"]
  face --> aim{"What are you<br/>looking for?"}
  aim -- this photo --> search
  aim -- a famous person --> wiki{"Matches Wikidata's<br/>pictures of them?"}
  aim -- me --> live{"Same face at the camera,<br/>and it has depth?"}
  wiki -- yes --> search["Google Lens, Google Images,<br/>8 platforms, after you agree"]
  live -- yes --> search
  search --> pages["Download the pictures<br/>guarded, on your computer"]
  pages --> measure["Measure every face,<br/>or line up the photos"]
  measure --> line{"Above the line for<br/>this many faces?"}
  line --> links["Links by platform<br/>copy, spreadsheet"]
  links --> you{You: is it right?}
  you -- yes --> seal["Page as a web archive + measurement<br/>canonical JSON, SHA-256"]
  seal --> btc["Bitcoin<br/>through OpenTimestamps"]
  seal --> letter[Takedown letter]
  btc --> proof["Proof file,<br/>checked in any browser"]
```

- **A famous person** is somebody with a Wikidata entry, articles in at least five languages and a picture there, who is an adult or no longer alive. The face in your photo has to match those pictures at the strict line, so a made-up name doesn't open the search.
- **The camera check** measures depth. When a head turns, the nose slides across the rest of the face; on a tilted print everything moves together. Two independent measurements have to agree: the five points of the face detector, and whether the pixels fit one flat sheet. The order of the turns is random, and a wrong turn starts over.
- **Copies of the photo** are found by a perceptual hash, and by matching SIFT features and fitting one geometric transform with RANSAC. "Same face" and "same photo" are different findings and are never mixed.
- **Downloads** come from addresses that strangers chose, so they are treated as hostile: IP pinning, redirects checked again, no private networks, and limits on size, pixels and time.
- **A record** is canonical JSON (a restricted RFC 8785 profile) hashed with SHA-256. It holds the scores, the line, the number of faces, the model hashes, the hash of the saved page and your answer. Change one character and the check fails.
- **The checker** is a separate page of about 23 KB with no libraries in it. Its security policy forbids every host but the two block explorers, and it lists each request it makes. A check that can't run is *inconclusive*, never a pass.

More detail: [design of each stage](docs/PIPELINE.md), [record format](docs/RECORD_FORMAT.md), [decisions and why](docs/DECISIONS.md), [evaluation](docs/EVALUATION.md).

## Better face models

`fetch_models.py` gets OpenCV's YuNet (MIT) and SFace (Apache-2.0), which may be used for anything. `python scripts/fetch_insightface.py` adds SCRFD and ArcFace. They are more accurate, above all on small and tilted faces, but their weights are for **non-commercial research only**. The program picks the best one it finds and writes its name, hash and licence into each record.

## Command line

| Command | Purpose |
|---|---|
| `search`, `register` | Search the web for a photo. `--famous "Name"` looks for a famous person instead. `register` also measures what comes back, writes the links with `--links links.csv` and seals the best match as a record; its `--live-check` looks for your own face |
| `verify` | Check a record, optionally with its image (`--image`) and an expected signer (`--trusted-key`); `--json` for scripts |
| `keygen`, `attest`, `ots-upgrade` | Make a signing key; seal one photo of your own; finish a waiting timestamp |
| `c2pa-embed`, `c2pa-check` | Write and read Content Credentials |
| `anchor-batch`, `deploy` | Optional: register records on an EVM chain |
| `tamper-demo` | Try to forge a record in six ways and show each one being rejected |
| `purge-evidence`, `doctor` | Delete old search files; check the setup |

Run them as `python -m src.main <command>`. `verify` exits with 0 when everything passed, 2 when the record or image was changed, 3 when there is no confirmed timestamp, 4 when an anchor conflicts and 6 when a check could not run. `register` exits with 5 when it finds no match. Any other error is 1.

## Settings

The app's Settings page has what most people need. These environment variables, or lines in `.env`, cover the rest; [`.env.example`](.env.example) lists all of them.

| Variable | Default | Meaning |
|---|---|---|
| `FACEPROOF_DATA_DIR` | `~/.faceproof` | Where the evidence and the signing key live. Back it up |
| `SERPAPI_KEY`, `TINEYE_API_KEY` | | Search keys |
| `FACE_ENGINE` | `auto` | `opencv`, `arcface-r50`, `arcface-r100`, or the best one present |
| `MAX_CANDIDATES` | `1500` | How many pages of one search are opened and compared, up to 3,000 |
| `VERIFIER_URL` | the hosted page | The checker's address in proof files and letters |
| `OTS_CALENDARS`, `OTS_EXPLORERS` | public defaults | Timestamp servers and block explorers |

## Development

```bash
pip install -r requirements-dev.txt -c constraints.txt
python -m pytest tests -q
ruff check src tests scripts && ruff format --check src tests scripts && mypy
npm --prefix web test
```

The tests need no network, key, camera or wallet. With `playwright` installed, the browser tests drive the built desk, checker and website in Chrome or Edge, and fail if a request leaves the machine. [CONTRIBUTING.md](CONTRIBUTING.md) has the rest.

| Path | What is there |
|---|---|
| `src/cases/` | A case: famous people, the camera check, comparing, keeping a page, the built-in example |
| `src/library/` | The evidence locker: storage, timestamps, letters, proof files |
| `src/vision/`, `src/verification/` | Face models, copies of a photo, the line for many faces, safe downloads, Content Credentials |
| `src/evidence/`, `src/trust/`, `src/anchors/` | Record sealing, signatures, OpenTimestamps |
| `src/web/`, `web/src/` | The desk: FastAPI and React |
| `web/src/verifier/` | The checker page |
| `web/src/site/`, `web/site/` | The website: the same desk, playing back a recording |
| `src/desktop/`, `scripts/build_app.py` | The Windows app |
| `src/search/`, `src/platforms.py` | The search services, what each search asks them, and which site is which platform |
| `src/pipeline.py` | The command line's search |

### Building the Windows app

On Windows, after the steps under [From the source code](#from-the-source-code):

```bash
pip install -r requirements-build.txt pytest requests -c constraints.txt
python scripts/build_app.py
python -m pytest tests/test_windows_app.py
```

This makes `dist/FaceProof` and the ZIP next to it. The test starts the built program, runs the example, keeps a page and reads its proof file.

## Licence

[MIT](LICENSE). Third-party parts keep their own: OpenCV and SFace (Apache-2.0), YuNet (MIT), and the optional InsightFace weights (non-commercial research only).
