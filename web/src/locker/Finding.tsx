import { useEffect, useState } from "react";
import type { Detail, Letter, LetterKind } from "../api";
import { CopyButton, Problem, said, useBackend, Wax } from "../bits";
import { utc } from "../words";
import { Lock, Recheck, Remove, useRecord } from "./shared";

export function Finding({ id, onChange, onGone }: { id: string; onChange: () => void; onGone: () => void }) {
  const { api, record: r, problem, busy, run } = useRecord(id, onChange);
  if (!r) return <Problem>{problem}</Problem>;
  const { match, page_copy: page, subject } = r.record.payload;
  const url = match?.matched_url ?? "";
  const example = !!r.finding?.example;
  const witness = page?.independent_copy;
  return (
    <article className="sheet">
      {example && <p className="testnote">Made from the built-in example. It is not about a real page.</p>}
      <header>
        <Wax hash={r.record_hash} size={104} />
        <div>
          <h2>{example ? "An example page" : r.finding?.domain}</h2>
          <p className="address">{example ? url : <a href={url} target="_blank" rel="noreferrer noopener">{url}</a>}</p>
          <p>
            {r.finding?.standing === "strong" ? "A strong match" : r.finding?.standing === "possible" ? "A possible match" : "A copy of the photo on file"}
            {r.finding?.about !== "photo" && `, score ${Number(r.finding?.score).toFixed(2)}, with ${match?.decision?.faces_compared ?? 1} faces compared`}.{" "}
            {example ? "The camera check is not part of the example." : r.finding?.about === "me" ? "You passed the camera check and said it is you." : `You looked at both and said: ${subject?.says}.`}
          </p>
        </div>
        <img src={api.file(id, "evidence/comparison.jpg")} alt="The face on file next to the face that was found" />
      </header>
      <Problem>{problem}</Problem>
      <div className="columns">
        <section>
          <h3>Ask for it to be taken down</h3>
          {r.finding?.about === "famous" ? (
            <p>
              Only the person it shows, or somebody who acts for them, can ask for this. If that is you, start a new case with your own photo, or send them the proof file.
            </p>
          ) : (
            <LetterDesk record={r} />
          )}
        </section>
        <aside>
          <h3>The lock</h3>
          <Lock record={r} busy={busy} run={run} />
          <h3>What is kept</h3>
          <ul className="files">
            <li>
              <a href={api.file(id, "proof.zip")} download>
                Proof file
              </a>
              <span>Everything below in one ZIP. Attach this to the letter.</span>
            </li>
            <li>
              {page?.state === "saved" ? (
                <>
                  <a href={api.file(id, "evidence/page.warc.gz")} download>
                    The page
                  </a>
                  <span>
                    As the server sent it on {utc(Date.parse(page.captured_at) / 1000)}.{!page.page_names_the_image && " Its code does not mention the picture directly; the page may load it later."}
                  </span>
                </>
              ) : (
                <>
                  <a href={api.file(id, "evidence/page.warc.gz")} download>
                    The picture
                  </a>
                  <span>The page itself could not be saved: {page?.problem}.</span>
                </>
              )}
            </li>
            {witness?.state === "saved" && (
              <li>
                <a href={witness.url} target="_blank" rel="noreferrer noopener">
                  Internet Archive copy
                </a>
                <span>Made by them, not by you.</span>
              </li>
            )}
            {witness?.state === "failed" && (
              <li>
                <span>The Internet Archive did not take a copy: {witness.problem}.</span>
              </li>
            )}
            <li>
              <a href={api.file(id, "sheet")} target="_blank" rel="noreferrer">
                One-page summary
              </a>
              <span>To read or print.</span>
            </li>
          </ul>
          <h3>Still intact?</h3>
          <Recheck id={id} />
          <Remove id={id} what="this evidence" onGone={onGone} />
        </aside>
      </div>
    </article>
  );
}

const KINDS: [LetterKind, string][] = [
  ["impersonation", "Someone is pretending to be me"],
  ["photo", "It is my photograph, used without permission"],
  ["face", "My face is shown without my consent"],
];

function LetterDesk({ record }: { record: Detail }) {
  const api = useBackend();
  // A copy of a photograph says nothing about whose face it is, so only its owner can complain with it.
  const kinds = record.finding?.about === "photo" ? KINDS.filter(([k]) => k === "photo") : KINDS;
  const [kind, setKind] = useState<LetterKind>(kinds[0][0]);
  const [name, setName] = useState("");
  const [contact, setContact] = useState("");
  const [letter, setLetter] = useState<Letter | null>(null);
  const [body, setBody] = useState("");
  const [problem, setProblem] = useState("");
  useEffect(() => {
    let gone = false;
    const t = setTimeout(
      () =>
        api.letter(record.id, kind, name, contact).then(
          (l) => {
            if (gone) return;
            setLetter(l);
            setBody(l.body);
          },
          (e) => !gone && setProblem(said(e)),
        ),
      250,
    );
    return () => {
      gone = true;
      clearTimeout(t);
    };
  }, [api, record.id, record.anchor_state, kind, name, contact]);
  return (
    <div className="letter">
      <fieldset>
        <legend>What is wrong?</legend>
        {kinds.map(([k, label]) => (
          <label key={k}>
            <input type="radio" name="kind" checked={kind === k} onChange={() => setKind(k)} />
            {label}
          </label>
        ))}
      </fieldset>
      {letter && <p className="quiet">{letter.note}</p>}
      <div className="two">
        <label>
          Your name
          <input value={name} autoComplete="name" onChange={(e) => setName(e.target.value)} />
        </label>
        <label>
          How they can reach you
          <input value={contact} autoComplete="email" onChange={(e) => setContact(e.target.value)} />
        </label>
      </div>
      <p className="quiet">Both go into the letter and are not stored.</p>
      <Problem>{problem}</Problem>
      {letter && (
        <>
          <div className="writing">
            <p>
              <span>Subject</span> {letter.subject}
            </p>
            <textarea aria-label="The letter" spellCheck={false} value={body} onChange={(e) => setBody(e.target.value)} rows={24} />
          </div>
          <p>
            <strong>Send it to</strong>{" "}
            {letter.send_to.url ? (
              <a href={letter.send_to.url} target="_blank" rel="noreferrer noopener">
                {letter.send_to.name}
              </a>
            ) : (
              letter.send_to.email
            )}
            . {letter.send_to.why}
          </p>
          <div className="do">
            <CopyButton className="btn solid" text={`${letter.subject}\n\n${body}`}>
              Copy the letter
            </CopyButton>
            <a className="btn" href={api.file(record.id, "proof.zip")} download>
              Download the proof file
            </a>
          </div>
          <p className="quiet">You send it yourself. FaceProof never contacts the site for you.{letter.test_only && " This one is about the example, so do not send it to anyone."}</p>
        </>
      )}
    </div>
  );
}
