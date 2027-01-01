# Examples

`live-ots-attestation.json` is a real attestation of `tests/data/query.png` (a synthetic image), signed with a
throwaway key, and timestamped on 2026-11-03 through the public OpenTimestamps calendars. It contains only hashes.

It was confirmed in Bitcoin block 974343 (2026-11-03 04:24 UTC); the proof in the file was completed with
`python -m src.main ots-upgrade`. Checking it asks public block explorers for that block:

```bash
python -m src.main verify --record docs/examples/live-ots-attestation.json --image tests/data/query.png
```

Expected: `RECORD VERIFIED: UNMODIFIED, TIMESTAMPED ON BITCOIN`. The [verifier
page](https://satyamshrivastav955-dotcom.github.io/face-blockchain-verification/verifier/) gives the same answer for the
same two files.

The signing key is not in the repository; its public key is in the record (`signature.public_key`).
