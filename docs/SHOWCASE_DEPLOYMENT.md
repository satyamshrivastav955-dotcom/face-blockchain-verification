# The public website

<https://satyamshrivastav955-dotcom.github.io/face-blockchain-verification/> is a static site on GitHub Pages with two
parts:

| Address | Source | What it is |
|---|---|---|
| `/` | `web/site/`, `web/src/site/` | The app's own desk, playing back a recording of its built-in example, and the story below it |
| `/verifier/` | `web/verifier/`, `web/src/verifier/` | The checker that proof files and letters point to |

The app itself is **never** deployed: it has no login and is meant for one person on one computer. The website has no
backend, sends no request to another host and receives no photos.

## Deploying

A push to `main` that changes the site, the screenshots or the checker runs `.github/workflows/deploy-showcase.yml`,
which builds both, puts them together and publishes them. It can also be started by hand from the Actions tab ("Deploy
website"). The repository's Pages source must be set to **GitHub Actions** (Settings, Pages).

## Previewing

```bash
npm --prefix web ci
npm --prefix web run build:site
npm --prefix web run build:verifier
python scripts/build_site.py
python -m http.server --directory _site
```

`scripts/build_site.py` copies a fixed list of files, so nothing else in the repository is ever published.
`tests/test_site_browser.py` opens the result in a real browser and compares the numbers on the page with the results in
`docs/results/`.

## The recording

`python scripts/record_example.py` plays the built-in example in the real program and stores its answers, pictures and
proof files in `web/site/public/example/`. Run it again after a change to the API, the records or the letters. It sends
nothing. With `--lock` it submits the hashes of the four findings to the public OpenTimestamps servers, and with
`--refresh` some hours later it fetches the finished Bitcoin proofs, so that the website can offer a proof that is really
locked.

## Screenshots

`python scripts/capture_screenshots.py` retakes every picture in the README from the running app, on the built-in example
and a simulated Bitcoin. It needs `pip install playwright` and the web builds.

## Hosting the checker elsewhere

The checker is the folder `web/dist-verifier`: any static host works, and `deploy/Dockerfile.verifier` serves it with
nginx. Set `VERIFIER_URL` so that proof files point to your copy.
