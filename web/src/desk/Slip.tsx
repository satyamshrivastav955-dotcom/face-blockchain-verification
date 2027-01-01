// What to look for, and what that sends to whom. Nothing leaves before the button at the bottom.

import { useEffect, useState } from "react";
import type { Aim, CaseView, Disclosure } from "../api";
import { KeyForm, Problem, said, useBackend } from "../bits";
import { plural } from "../words";

interface Props {
  view: CaseView;
  onView: (view: CaseView) => void;
  onAgree: (aim: Aim, everywhere: boolean) => void;
  onCancel: () => void;
}

export function Slip({ view, onView, onAgree, onCancel }: Props) {
  const api = useBackend();
  const person = view.person;
  const [aim, setAim] = useState<Aim>(view.search?.aim ?? (person ? "famous" : view.live_ok ? "me" : "photo"));
  const [everywhere, setEverywhere] = useState(true);
  const [what, setWhat] = useState<Disclosure | null>(null);
  const [problem, setProblem] = useState("");
  const [name, setName] = useState("");
  const [asking, setAsking] = useState(false);

  const load = () => {
    let gone = false;
    api.disclosure(view.id, aim, everywhere).then((d) => !gone && setWhat(d), (e) => !gone && setProblem(said(e)));
    return () => void (gone = true);
  };
  useEffect(load, [api, view.id, aim, everywhere, person?.name]);

  const check = async () => {
    setAsking(true);
    setProblem("");
    try {
      onView(await api.famous(view.id, name));
    } catch (e) {
      setProblem(said(e));
      api.read(view.id).then(onView, () => undefined); // a name that failed takes back the one before it
    } finally {
      setAsking(false);
    }
  };
  const choose = (to: Aim) => () => (setAim(to), setProblem(""));
  const ready = !!what?.ready && (aim !== "famous" || !!person);

  return (
    <section className="slip paper" aria-labelledby="sliptitle">
      <h2 id="sliptitle">What are you looking for?</h2>
      <div className="aims" role="radiogroup" aria-labelledby="sliptitle">
        <label>
          <input type="radio" name="aim" checked={aim === "photo"} onChange={choose("photo")} />
          <span>
            <strong>This photo</strong>
            Copies of it, also cropped, mirrored or saved again. Works for any photo.
          </span>
        </label>
        <label>
          <input type="radio" name="aim" checked={aim === "famous"} onChange={choose("famous")} />
          <span>
            <strong>A famous person</strong>
            Photos of them, across the web and the big platforms.
          </span>
        </label>
        {aim === "famous" && (
          <div className="who">
            {person ? (
              <p>
                <b>This is {person.article ? <a href={person.article} target="_blank" rel="noreferrer noopener">{person.name}</a> : person.name}</b>
                {person.description && `, ${person.description}`}. The face matches the pictures Wikidata has.{" "}
                <button type="button" className="plain" onClick={() => (setName(""), onView({ ...view, person: null }))}>
                  Somebody else
                </button>
              </p>
            ) : (
              <form onSubmit={(e) => (e.preventDefault(), void check())}>
                <label htmlFor="who">Who is it?</label>
                <div>
                  <input id="who" value={name} autoFocus autoComplete="off" placeholder="Name" disabled={asking} onChange={(e) => setName(e.target.value)} />
                  <button className="btn" disabled={asking || !name.trim()}>
                    {asking ? "Comparing…" : "Check"}
                  </button>
                </div>
                <p>The name goes to Wikidata, the photo does not. Their pictures of this person are compared with yours here.</p>
              </form>
            )}
          </div>
        )}
        <label>
          <input type="radio" name="aim" checked={aim === "me"} onChange={choose("me")} />
          <span>
            <strong>Me</strong>
            Photos with my face in them. The camera checks that it’s you.
          </span>
        </label>
      </div>
      <Problem>{problem}</Problem>
      {aim === "famous" && person && what?.provider !== "tineye" && (
        <label className="tick">
          <input type="checkbox" checked={everywhere} onChange={(e) => setEverywhere(e.target.checked)} />
          <span>
            <strong>Ask platform by platform too</strong>
            Instagram, Facebook, X, YouTube, TikTok, Reddit, LinkedIn and Pinterest, one search each.
          </span>
        </label>
      )}
      {what && (aim !== "famous" || person) && (
        <>
          <h3>What this sends</h3>
          {what.items.map((i) => (
            <p key={i.service}>
              To <strong>{i.service}</strong>: {i.what_is_sent}.
            </p>
          ))}
          {what.searches > 0 && what.provider !== "tineye" && (
            <p className="quiet">
              This uses {plural(what.searches, "search", "searches")} of your SerpApi account. Their free plan has 250 a month.
            </p>
          )}
          {!what.ready && <KeyForm onSaved={load} />}
        </>
      )}
      <div className="do">
        {ready && (
          <button type="button" className="btn solid" onClick={() => onAgree(aim, everywhere)}>
            {aim === "me" && !view.live_ok ? "Agree, then show it’s me" : "Agree and search"}
          </button>
        )}
        <button type="button" className="btn" onClick={onCancel}>
          Not now
        </button>
      </div>
    </section>
  );
}
