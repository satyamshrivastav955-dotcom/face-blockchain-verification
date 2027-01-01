# Security policy

## Scope and status

FaceProof finds pages that show a photo, a famous person or your own face, and keeps evidence of them. It is a research/portfolio project: it has **not** had an
independent security audit, the registry contract has **not** been deployed, and the local web app has
**no authentication** and must not be exposed to a network.

## Reporting a vulnerability

Please report privately rather than in a public issue. Use GitHub's private vulnerability reporting for
this repository (Security tab → "Report a vulnerability"), or contact the maintainer through the address on
their GitHub profile. Include a description, steps to reproduce, affected files or commands, and the impact
you expect. Please do not include real personal photographs or secrets in a report.

You can expect an acknowledgement, and a fix or a documented decision, as the maintainer's time allows; there
is no service-level commitment.

## What is in scope

* Ways around the camera check or the rule for famous people that are not already listed in `docs/THREAT_MODEL.md`
  (`src/cases/presence.py`, `src/cases/sheet.py`, `src/cases/famous.py`), and any way to compare faces from the web without
  one of the two in unchanged code
* The SSRF guard and image-decoding limits (`src/vision/netguard.py`, `src/vision/preprocess.py`)
* Consent gates and secret redaction (`src/privacy.py`, `src/main.py`, provider modules)
* Record, canonicalization and bundle integrity (`src/evidence/`)
* The registry contract and its client (`contracts/`, `src/blockchain/`)
* Signing and anchoring (`src/trust/`, `src/anchors/`), the C2PA bridge (`src/verification/c2pa_*.py`) and the static verifier (`web/src/verifier/`, `web/verifier/`): see `docs/THREAT_MODEL.md` for the known weak points
* The local web API (`src/web/`): host/origin checks, upload handling, temp-file lifecycle
* The evidence locker (`src/library/`) and page copies (`src/cases/capture.py`): what is stored, what an exported proof
  contains, reading of proof files from others

## What is out of scope

* Passing the camera check by editing the code, or with a live face swap: both are known (`docs/THREAT_MODEL.md` T25, T28)
* Weaknesses of third-party services (search providers, Wikidata, RPC nodes) or of the
  non-commercial InsightFace weights
* Face-recognition accuracy, bias or demographic performance: see `docs/EVALUATION.md` for what was and was
  not measured
* Anything requiring the web app to be deliberately exposed beyond loopback

## Handling secrets

Never commit `.env`, private keys or API keys. Use a burner wallet funded from a testnet faucet for any
deployment. `doctor` and all error paths are designed never to print secret values; a violation of that is a
reportable bug.
