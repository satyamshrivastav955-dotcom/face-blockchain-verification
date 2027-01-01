# Privacy and legal posture

> **Not legal advice.** This is an engineering description of what the software does with personal data,
> plus the legal framing the maintainer worked from. The legal summary of India's DPDP Act below comes from
> secondary sources (compliance-vendor summaries, retrieved 2026-11-02), **not from the Gazette text**. Read
> the primary text, or ask counsel, before relying on any date or section number here.

## 1. The position in one paragraph

FaceProof finds pages that show a photo, a famous person or the user's **own** face. It processes biometric data, so the
limits are built in: faces on the web are compared only for the person at the camera and for people whose face is public
already (section 3), faces are measured on the user's own computer, face data stays in memory, and nothing is stored about
a page until the user has confirmed it. It has no list of people and never answers "who is this?". Sealing a photo of your own (`attest`) and the checker page do not
look at faces at all.

## 2. What data exists, where, and for how long

| Data | Created by | Where it lives | Leaves the machine? | Retention |
|---|---|---|---|---|
| Your photo in a case | you | memory of the program | Only when you agree to a web search: a copy without metadata goes to the search service | Gone when you close the case, quit, or leave it for two hours |
| Camera pictures | the camera check | memory of the program | **Never** | Measured and dropped one by one. For a turn to the side, one earlier picture is kept until the next look ahead |
| Face vectors | local model | memory of the program | **Never** saved, sent or put on a chain | As the photo |
| The name of a famous person | you | memory of the program | To Wikidata when you check it, and to the search service when you agree to the search | As the photo; in the record if you keep a page about them |
| Photos of other people on the pages found | the search | memory of the program | No | As the photo, unless you keep that page |
| A finding: the record, the saved page, the picture, the comparison, the list of search results | you, by confirming a page and keeping it | `~/.faceproof` (or `FACEPROOF_DATA_DIR`), unencrypted | Only its 32-byte hash, if you lock it. Its web address goes to the Internet Archive if you ask for a second copy | Until you delete it in the app, or the folder |
| Photos of your own on record | you | the same folder | Only the hash, if you lock it | Until you delete them |
| Embedding commitment | SHA-256 of a rounded text form of the face vector | inside a finding | Only if you share the record | Treat it as personal data: whoever holds the same vector can confirm it. It is a commitment, not anonymisation |
| Your search key | you | `~/.faceproof`, or `.env` | To the search service only | Until you remove it |
| Signing key | the app or `keygen` | the same folder, or a file you choose | No | Yours; unencrypted at rest |
| Warnings and errors of the last run | the Windows app | `app.log` in the same folder | No | Replaced at every start. An error can name a file or folder |
| Files of a command-line search | `register` | `evidence/<run>/` | No | Until you run `purge-evidence`; `--minimal-evidence` keeps none |
| Anything on a blockchain | locking, or `register --anchor chain` | public ledger | Yes, public and permanent | **Forever.** A SHA-256 hash, and with the registry `keccak256(url)`; never a face, vector, image or address |
| The checker page | your browser | memory | Only requests for public Bitcoin block headers, listed on the page | Nothing is stored; there is no analytics, cookie or account |

A **public timestamp or ledger entry cannot be deleted**. That is the point of an anchor, and it is the main
tension with erasure rights (section 5).

## 3. Biometric data handling

* **Whose face may be followed.** The user's own, after the camera check. And that of a famous person: somebody with a
  Wikidata entry and picture and articles in at least five languages, who is an adult or no longer alive, and whose public
  pictures match the photo. For any other photo the program looks for copies of that photo and measures no face on the web.
  Being famous is not consent; it is the reason why these pictures are public, and any search engine shows them for the name.
* Face vectors are computed only on the user's machine and are never written to disk.
* A finding contains a hash of the vector over a rounded text form. This hides the vector but **does not anonymise** it.
  Records say `"embedding_on_chain": false`.
* Models: OpenCV YuNet + SFace (permissive licences) come with it; the InsightFace weights are **non-commercial
  research only** and are opt-in. The licence is written into every record.
* **Measured error rates are not fairness claims.** LFW is not demographically balanced and no per-group evaluation was
  run (see `BENCHMARKS.md`). NIST's own 2026 reporting notes persistent demographic differentials across the field. Do
  not use a match to make decisions about other people.
* The camera check is not a certified liveness test (BENCHMARKS B12). There is no age, gender or emotion inference and no
  gallery of people.

## 4. What the program will not say (a design rule, enforced in text)

* A match is worded as "a face in the image scored at or above the recorded threshold against the face on file under
  this model". The statement that it is the same person comes from the person, and the record keeps the two apart.
* "Same photo" is worded as a statement about the picture, not about people.
* Every record lists its limitations, and the takedown letter calls the score a measurement and not a proof of identity.
* A search looks at **other people's faces too**: everyone on the pages it brings back is measured once, to say that they
  are not you. That is the part a reviewer will question. The answer is that it happens on the user's machine, in memory,
  and leaves nothing behind.

## 5. India: DPDP Act 2023 and Rules 2025 (secondary-source summary)

What the sources agree on:

* The Act has **no separate "sensitive personal data" or biometric category**: biometric/face data is personal
  data like any other and the general obligations apply. Heightened duties come from being designated a
  Significant Data Fiduciary (s.10).
* The DPDP Rules were notified on 13 November 2025 and phase in over about 18 months: some provisions
  immediately, the consent-manager framework from about November 2026, and the **core obligations (notice,
  consent, security safeguards, breach notification, data-principal rights, erasure) from about May 2027**.
  Sources differ by a day on exact dates.
* Consent must be free, specific, informed, unconditional and unambiguous; notices must state purposes, data
  categories, retention and how to withdraw. Erasure is required when consent is withdrawn or the purpose is no
  longer served (s.8(7)), subject to other laws.

What this means for a deployer of FaceProof (not for a person using it on their own photos):

| Obligation (as understood) | How the software helps | What it does not do |
|---|---|---|
| Notice and consent before processing | A search does not run without agreement and shows exactly what is sent and to whom | It cannot obtain consent from the *people in the photograph*. That is the operator's duty |
| Purpose limitation, data minimisation | A search follows one face, the user's own or a famous one; pages that were not confirmed leave nothing on disk | Nothing stops somebody who changes the code |
| Erasure | `purge-evidence` deletes local bundles; deleting an entry in the app removes its record, page copy, picture and preview; an open case is forgotten after two hours; records are plain files you can delete | **Anchored hashes cannot be erased.** Mitigation: they are hashes, and an attestation hash reveals nothing about content. A finding commits to a record that is personal data, so lock findings about yourself, not about others |
| Security safeguards | Local-first design, SSRF-guarded downloads, signed records, threat model | No authentication in the local app; no encryption at rest; no audit log |
| Breach notification | n/a locally | An operator running a shared service needs their own process |
| Children's data | n/a | No age detection. Do not process images of children without verifiable parental consent |

**Recommended use:** your own face and photos, and public figures in their public role, on your own computer. For somebody
else, for example as a parent or as a support organisation, have the person present and get their consent first; the camera
check requires it anyway.

## 6. Other jurisdictions (flag only; not analysed)

If you operate outside India or process images of people in the EU/UK (GDPR: biometric data used to identify is
special-category data), the US (Illinois BIPA and similar), or elsewhere, different rules apply and several are
stricter. Nothing here covers them.

## 7. Deletion, in practice

```bash
python -m src.main purge-evidence --older-than-days 0.001 --yes   # local evidence bundles (a value of 0 is refused)
rm output/*.json                                                  # records made on the command line are ordinary files
```

In the app, delete an entry from its page. Deleting `~/.faceproof` removes the whole locker, **including the
signing key the app made**.

Then delete the signing key if you want to retire an identity. Anything already timestamped or anchored
remains, by design.

## 8. Third parties you may contact (all opt-in)

| Service | Receives | When |
|---|---|---|
| Search service (SerpApi and through it Google, or TinEye) | the photo without metadata, the name of a famous person if that is what you look for, and your key. SerpApi says the link to an uploaded photo expires after 10 minutes; it does not say when the photo itself is deleted | a web search, after you agree |
| Wikidata and Wikimedia Commons | the name you typed, requests for their pictures of that person, and your IP address. Not the photo | when you say who a famous person is |
| Websites the search found | a request from your IP address for the picture, and for the page when you keep it | a web search |
| Internet Archive | the address of the page. **Its copy is public** | only if you tick it when keeping a page |
| OpenTimestamps calendars | the 32-byte record hash and your IP address | when you lock something. While a timestamp is waiting the app asks these servers again about every half hour |
| Bitcoin block explorers | a block height and your IP address | checking a Bitcoin timestamp |
| EVM RPC node | the record hash and URL commitment | the optional registry, command line only |

No third party gets a retention or deletion promise from FaceProof; check theirs.
