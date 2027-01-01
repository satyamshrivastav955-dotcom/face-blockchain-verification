# Roadmap and state

Last updated: 2027-01-01, for version 3.0.

## What works

* The whole way in the app: photo, what to look for, web search, the links by platform, side-by-side faces, your answer,
  page copy, sealed record, Bitcoin timestamp, takedown letter, proof ZIP. Also without a search, on photos you found
  yourself.
* The same three searches from the command line.
* Recognising a famous person against the real Wikidata, and a full search for one with a real key: twelve questions, 1,126
  pages, 803 with the face (BENCHMARKS.md B13).
* The checker page, which reads the proof ZIP in any browser, and the website, which plays back the built-in example.
* A Windows app that needs no Python, Node or terminal. It is a folder in a ZIP, unsigned, and tested on Windows 11 only.
* The OpenTimestamps round trip on the live network: the record in `docs/examples/` was submitted on 2026-11-03 and
  verified on 2026-12-28 against Bitcoin block 974343.

Test results are in [BENCHMARKS.md](../BENCHMARKS.md), the reasons behind the main choices in [DECISIONS.md](DECISIONS.md).

## What has not been tried yet

These parts are tested with stand-ins only, because they need a person, a key or somebody else's server:

* **The camera check on people.** How often it refuses the right person, on ordinary webcams and in ordinary light.
* **A search for somebody who is hardly photographed,** and the searches for a photo and for oneself with a real key. They
  ask two of the same twelve questions.
* **The Internet Archive copy** against the real service.
* **The container image** after the last change to it.

## Next, in priority order

1. **Run `scripts/evaluate_search.py` for nine more people,** some of them little known, and look at every match by hand.
   One very famous person says little about the others.
2. **Try the camera check on ten to twenty people** and publish the refusal rate. If it is high, the bars in
   `src/cases/presence.py` are the place to look, and `scripts/evaluate_camera_check.py` shows what loosening them costs.
3. **Measure the tail.** Compare all pairs of LFW identities to replace the extrapolation below 1 in 1,000 (B10).
4. **A calibration set of lookalikes**, because that is what a search engine returns.
5. **Publish the Windows app** as a GitHub release, and test it on a computer that never had Python. A code-signing
   certificate would remove the warning and costs money.
6. **Passphrase-protected signing keys**, then rotation and revocation. An encrypted locker.
7. **Backup and restore** of the locker from the Settings page. For now: copy the `~/.faceproof` folder.
8. **Checker integrity.** Publish the hash of each checker build, so people can compare the page they were served.

## Waiting for the owner

* `assets/demo_*.png` show other people's photographs from public posts (decision D4). They are no longer used anywhere.
* `showcase/` is the first website and is no longer used.
* The EVM registry is compiled and tested, and not deployed. Nothing depends on it.
