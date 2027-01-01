# Interview pack

Answers to the questions this project invites. Every number is in [BENCHMARKS.md](../BENCHMARKS.md) with the command that
reproduces it. Where something was not done, the answer says so. Don't claim more than this page does: the limits are the
strongest part of the project, because they show that somebody looked.

## The pitch, in half a minute

> You put in a photo, say of a film star, and get the links to where that face is on the web, sorted by platform. Google
> gives me candidate pages; my program opens every picture, measures every face in it, and throws out the strangers. It also
> does this for your own face, after a camera check, because finding a page is only half of it if somebody uses your photo:
> it saves the page, seals it with one hash, puts that hash into a Bitcoin block, and writes the takedown letter. It runs on
> your computer; there is no server that collects faces.

## The demo, in two minutes

1. Open the [website](https://satyamshrivastav955-dotcom.github.io/face-blockchain-verification/) and run the example.
   Four of six photos get a string, one is another person, one has no face.
2. Open a tag: two faces, a score, a question. Say yes and keep it.
   With a key and a network: put down a photo of a star, type the name, and open the list of links.
3. Show the finding in the locker: the page copy, the letter, the proof file.
4. Drop the proof file on the checker page. Then change one character in `record.json` and drop it again.
5. If there is time: `python scripts/many_faces.py`, and tell the story behind that table.

## Draw this

```
photo ─► face ─► 512 numbers ─┐
famous name ─► Wikidata's pictures, same face? ─┤ one of the two,
camera ─► same face? depth? ────────────────────┤ or copies of the photo only
                              ▼
   2-12 questions ─► pages ─► every face measured ─► line for N faces ─► links ─► YOU: is it right?
                                                                         │
              letter ◄─ sealed record (SHA-256) ◄─ page saved as WARC ◄──┘
                              │ 32 bytes
                              ▼
                       OpenTimestamps ─► Bitcoin ─► anyone checks it in a browser
```

Say while drawing: **the model measures, the person decides, and the chain only supplies the date.**

## The hard questions

### Is this a stalking tool?

It could be one, so it follows a face in two cases only. Your own: you turn your head four times in a random order, and the
program checks that it is the same face and that it has depth. Or a famous one: you type the name, and the photo has to match
the pictures Wikidata has of that person. With a photo of your neighbour you get copies of that one photo, like on TinEye,
and no face is compared. The honest limit: the code is open and runs on your own computer, so whoever wants to can take the
check out. It stops casual misuse, not somebody determined. The other half of the answer is what it does not do: it never
says who somebody is, and it stores nothing about a page until you confirm it.

### Why do I have to type the star's name? Couldn't it recognise them?

It could, and that would make it a program that puts names to faces. Then the photo of a stranger is one lookalike away from
a name. This way it only answers yes or no to a name that you brought. The name is also useful: Google Images
can only be asked with words, and only words can be limited to one platform.

### Does it really search the whole internet?

No, and nothing does. It asks Google Lens and Google Images, through SerpApi, up to twelve questions, and Google knows what it
has indexed. Private accounts are never in there, and of Instagram and Facebook only a part. What I add is asking platform by
platform, so that none of them is crowded out, and checking every result, because search engines return lookalikes and wrong
names.

I counted it once, for Grace Hopper. The photo alone led to 440 pages with her face. Asking for the name too made it 520, and
asking platform by platform 803. Google had suggested 1,126 pages. The other 323 showed somebody else, often at the conference
that is named after her, or nobody. That is one very famous person, so I don't claim the same for others.

### How do you know the 803 are right?

I don't know it for each of them. They show about 135 different pictures, because a famous portrait is on hundreds of pages.
For 128 of those pictures, which cover 796 of the pages, at least one page names her in its title or address. That check does
not use the face at all. It is good evidence and no proof: a title can name somebody who is not in the picture. 52 of the 803
are only marked *possible*, because 1,334 faces were compared and the line moves up with that.

### A thousand pages from strangers' servers: how is that fast and safe?

Twelve are opened at a time, while one thread measures the faces in order, so the result does not depend on who answers
first. Every address is checked before and after each redirect and can't lead into a private network. In the first real run a few
sites that never answered held up everything, for up to 20 seconds each. Now each picture has a deadline, and a site that
refuses three times in a row is not asked again in that search. And if you have seen enough, you can stop and keep what is there.

### Why does it need a blockchain?

For one thing only: a date that neither side controls. If I complain about a page, the other side can say I made the
evidence up last week. A server of mine would prove nothing, because I run it. With OpenTimestamps the hash of my
record sits in a Bitcoin block, and nobody can move that date, including me. No photo, name or address goes on the chain,
only 32 bytes. It is free and needs no wallet. A trusted timestamp server (RFC 3161) would also work; then you have to trust
that company and its certificates.

### And the smart contract?

That was the first version, for a hackathon. It is still in the repository, with Merkle batching at about 74 gas per
record in a batch of 1,000, tested on an in-process EVM. I replaced it for the app because it proves the same thing and
costs a wallet, gas and trust in my deployment. **It was never deployed.**

### 99.65% accurate? On what?

On LFW: 6,000 pairs of photos, "same person or not", 10-fold cross-validation, with ArcFace-R50. The engine that comes with
it, SFace, gets 99.32%. I measured that myself on raw images through the whole pipeline. But LFW compares two photos, and
the product compares one face with hundreds. If a stranger passes with probability p, at least one of n passes with
1 - (1 - p)^n. With the usual threshold and 100 faces, that is 3.6% for ArcFace and 8.3% for SFace. So the threshold rises
with the number of faces, to keep the whole case at or below 1%. It is the Šidák correction.

### Do you trust that 1%?

Not fully, and the program doesn't either. LFW gives me 3,000 pairs of different people, so I measured down to 1 in 1,000,
and below that I extrapolate with a normal tail. Real tails are usually fatter. Also, a search engine returns lookalikes and
not random strangers. That is why a match is a question to the person and never a decision. The next step is to compare all
pairs of LFW identities.

### Can I pass the camera check with a photo?

I tried. A tilted print doesn't gain depth: eyes, mouth and nose move together, and when a head turns the nose slides across
the rest. My first version measured that from the five points of the face detector, and straight prints failed. Then I wrote
a script that tries every pair of tilts, and prints that *started* tilted got through single turns: the detector has
learned what faces look like, so it guesses a turned head. The fix was a second witness that has learned nothing. It
aligns the two views pixel by pixel and asks whether one flat sheet explains both. With ArcFace, 0 of 304,531 pairs of
tilts now pass a turn to the side; with the small engine 25 of 468,700, and the check needs a turn to each side.

### And with a deepfake?

Yes, a live face swap fed in as a camera would pass. So would a video of the person that happens to have the right turns:
there are 62 orders, so about once in 62 attempts. I did not measure how often it refuses the right person either; that
needs a group of people. It is not a certified liveness test, and I don't call it one.

### Couldn't you fake the evidence yourself?

The page copy, yes. It holds the server's answer with its headers, which is more than a screenshot, but I made the copy and
HTTPS doesn't prove the sender to a third party. So the program can ask the Internet Archive for a second copy that I have no
control over. What I can't fake is an earlier date, or a change after the date.

### What does "verified" on the checker page mean?

That the record is unchanged since it was sealed, that the saved page belongs to it, and that its hash existed by the time of
a Bitcoin block. It does not mean that the claim is true. The page says so under the result, and a check that could not run is
"inconclusive", never a pass.

### How do you know the checker is right?

It is a second implementation in TypeScript next to the Python one, and both are tested on the same vectors. That paid off
at once: the browser said "verified" for a signature by the wrong pinned key, because it looked at "valid signature" before
the pin. The Python version refused it, and the shared vectors showed the difference.

### Why not simply use Google Lens or PimEyes?

Google Lens looks for similar pictures and doesn't say whether it is the same face. FaceProof uses it to get pages and then
measures the faces itself, and puts the links in one list. PimEyes does search by face, on a server that has indexed everybody's, and anyone can upload
anyone. I didn't want to build that. The price is that I find fewer pages, and I say so.

### What would break in production?

There is no production by design: one person, one computer, no login. If it had to be a service, the hard parts would be
legal before technical: biometric data of people who never agreed. Technically I would need accounts, encryption at rest, a
queue for the searches, and a camera check that a client can't switch off, which is an unsolved problem without trusted
hardware.

### What did you get wrong?

Pick one, they are all real:

* The camera check above: my test was weaker than the attacker I had in mind.
* I built the project around accuracy on pairs before I asked which question the user has.
* I made the camera check a rule for every search, and with it threw out the first thing the project could do: finding a
  star. A gate has to fit the risk, and a photo of a star is not a photo of my neighbour.
* The photo used to go to a public file host first, because Google Lens wants a web address. Anybody with the address could
  open it. The search service had an upload all along.
* I treated the contract as the point of the project, when all it gave me was a date.
* The website once said the contract was deployed on Base Sepolia. It never was.

### Why did you build it with these tools?

FastAPI and Python because the vision libraries are there. React for the desk because it has a lot of state that moves. No
framework at all for the checker, because the page that people have to trust should be small enough to read: about 23 KB
without libraries, with a security policy that allows requests to two hosts. SQLite because it is one user. Everything
else is in [DECISIONS.md](DECISIONS.md).

### Did you write all of this yourself?

Answer this one truthfully, in your own words, including which tools and assistants you used. The follow-up will be a
detail, so make sure you can explain the files below.

## Know these six files

| File | Be able to explain |
|---|---|
| `src/verification/odds.py` | The formula, why the line moves, what is extrapolated |
| `src/cases/presence.py`, `src/cases/sheet.py` | Why an affine map leaves the nose where it is; what ECC does; what still passes |
| `src/evidence/hashing.py` | Why the JSON needs one exact form before it is hashed, and why floats are refused |
| `src/anchors/ots.py` | From the hash to the block: a Merkle path and one block header |
| `src/vision/netguard.py` | What SSRF is, and why checking the address once is not enough (DNS rebinding) |
| `src/cases/famous.py` | What counts as famous, and why every picture tried raises the line |

## Numbers

| Claim | Say it like this |
|---|---|
| Face matching | 99.65% on LFW with ArcFace-R50, 99.32% with SFace. Own measurement, 6,000 pairs, 10-fold |
| Copies of a photo | 3,597 of 3,600 edited copies recognised, 0 of 600 unrelated photos accepted (at most about 0.5%). LFW portraits only |
| Tilted prints | 0 of 304,531 pairs of tilts pass a sideways turn with ArcFace, 25 of 468,700 with SFace. Two portraits, simulated camera |
| Tests | See B6 in BENCHMARKS.md for the current count |
| A real search | Grace Hopper, 1 January 2027: 1,126 pages suggested, 803 with her face, about 135 different pictures. One person only |
| Bitcoin | One record of a test image is confirmed in block 974343. Check it live: `python -m src.main verify --record docs/examples/live-ots-attestation.json --image tests/data/query.png` |

**Don't say:** "deployed on Ethereum", "legally valid", "detects deepfakes", "liveness detection" without the limits, "finds
every page", "works for everyone equally well".

## For the resume

* Built FaceProof: one photo in, the pages where that face is out, by platform. It asks up to twelve searches in parallel,
  checks every result with face recognition on the user's computer, and keeps tamper-evident evidence of a page in Bitcoin
  through OpenTimestamps. Python, FastAPI, React, OpenCV, ONNX Runtime.
* Measured 99.65% on LFW, then showed that a fixed threshold still means a 3.6% to 8.3% chance of a false match per 100
  faces, and replaced it with a line that keeps a whole search at or below 1% (extrapolated below 1 in 1,000).
* Broke my own camera check by simulating 773,000 pairs of tilted prints, and fixed it with a second, geometric test on the
  pixels: 0 of 304,531 pairs pass a sideways turn with ArcFace, 25 of 468,700 with SFace.
* Wrote the proof checker twice, in Python and in dependency-free TypeScript, on shared test vectors that caught a signature
  bug.
