# Contributing

## Set up

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\Activate.ps1
make install-dev            # or: pip install -r requirements-dev.txt -c constraints.txt
make models                 # the face models: the app needs them, most tests do not
npm --prefix web ci         # only for the desk, the checker and the website
```

`make help` lists every target. `make check` runs what CI runs for Python: ruff, ruff format, mypy and the
hermetic test suite (no network, keys, wallet or gas). The contract tests need `eth-tester[py-evm]` (`make install-evm`, Linux/macOS/WSL) and skip,
with a reason, when it is missing; CI fails if they skip.

To work on the interface, run `make sandbox` and open http://127.0.0.1:8766: the real app with a temporary locker and
a simulated Bitcoin. After changing it, run `make recording` (the website plays that recording) and `make screenshots`
(the pictures in the README).

The three `tests/test_*_browser.py` files drive the built desk, checker and website in Chrome or Edge. They need
`pip install playwright` and `make web`, and are skipped without them; CI fails if they skip.

CI also builds the Windows app on a Windows machine and runs `tests/test_windows_app.py` against it. To do the same
yourself, see "Building the Windows app" in the README.

After changing the camera check, run `python scripts/evaluate_camera_check.py`: it tries every pair of tilts of a printed
portrait. A change that lets more of them through needs a very good reason.

## Principles that review will hold you to

1. **Nothing fabricated.** No invented benchmark numbers, example scores, transaction hashes or "sample" data
   presented as real. Anything simulated or test-only is labelled as such in code, output and records.
   Numbers in docs come from a command that is named next to them.
2. **Fail closed.** A check that could not run is *inconclusive*, never a pass. Technical failures are not
   negative results.
3. **Distinguish kinds of evidence.** The same face, the same photo, a C2PA state and "this is me" are different
   claims and are worded differently everywhere.
4. **Privacy by default.** Nothing leaves the machine without explicit consent that names what is sent. No
   comparing of faces from the web without the camera check or the rule for famous people (docs/DECISIONS.md D20). No embeddings, face crops or plaintext URLs on-chain or in logs. No secrets in output.
5. **Test behaviour, not strings.** Add a regression test with every fix; prefer running the code (including
   the in-process EVM) over asserting that source text exists.
6. **Say what was not measured.** Limits belong next to the claim.

## Style

* `ruff format` and `ruff check` (rules E, F, W, B, I, UP) must be clean; `mypy` must pass.
* Match the surrounding code's comment density and naming. Comments explain *why*, not what.
* Keep the CLI entry point `python -m src.main` stable; new exit codes need documenting in the README,
  `src/main.py` and `docs/`.
* Do not commit models, datasets, `.env`, generated records or evidence (`.gitignore` covers them).

## Licensing

The repository is MIT licensed and contributions are accepted under the same licence. InsightFace weights are non-commercial research only: never add or redistribute them.
