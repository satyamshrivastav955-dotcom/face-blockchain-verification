// Every page that was found, by platform: to read, to open, to copy, or to take along as a spreadsheet.

import { useEffect, useMemo, useRef, useState } from "react";
import type { CaseView, Exhibit } from "../api";
import { CopyButton, useBackend } from "../bits";
import { byPlatform, number, plural, score } from "../words";

const match = (e: Exhibit) => (e.outcome === "same_photo" ? "Same photo" : `${e.standing === "possible" ? "Possibly the same" : "Same face"}, ${score(e.score)}`);

export function Links({ view, onOpen, onClose }: { view: CaseView; onOpen: (key: string) => void; onClose: () => void }) {
  const api = useBackend();
  const dialog = useRef<HTMLDialogElement>(null);
  const groups = useMemo(() => byPlatform(view.exhibits), [view.exhibits]);
  const [only, setOnly] = useState("");
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  const all = groups.reduce((n, [, found]) => n + found.length, 0);
  const shown = groups.filter(([name]) => !only || name === only);
  const file = api.links(view.id);
  return (
    <dialog ref={dialog} className="plate links" aria-labelledby="linkstitle" onClose={onClose} onClick={(e) => e.target === dialog.current && dialog.current?.close()}>
      <div className="inside">
        <header>
          <div>
            <h2 id="linkstitle">{plural(all, "page")}</h2>
            <p>Every one was opened and compared here. Pick a picture to see why it counts.</p>
          </div>
          <button type="button" className="btn" onClick={() => dialog.current?.close()}>
            Back to the desk
          </button>
        </header>
        {groups.length > 1 && (
          <div className="sorts">
            <button type="button" aria-pressed={!only} onClick={() => setOnly("")}>
              All <b>{number(all)}</b>
            </button>
            {groups.map(([name, found]) => (
              <button key={name} type="button" aria-pressed={only === name} onClick={() => setOnly(only === name ? "" : name)}>
                {name} <b>{number(found.length)}</b>
              </button>
            ))}
          </div>
        )}
        <div className="found">
          {shown.map(([name, found]) => (
            <section key={name} aria-label={name}>
              <h3>{name}</h3>
              <ul>
                {found.map((e) => (
                  <li key={e.key}>
                    <button type="button" aria-label={`Compare ${e.name}`} onClick={() => onOpen(e.key)}>
                      <img src={api.preview(view.id, e.key)} alt="" loading="lazy" />
                    </button>
                    <div>
                      {view.example ? <strong>{e.name}</strong> : <a href={e.page_url} target="_blank" rel="noreferrer noopener">{e.name}</a>}
                      <span>{e.page_url.replace(/^https?:\/\/(www\.)?/, "")}</span>
                    </div>
                    <em className={e.standing === "possible" ? "maybe" : ""}>{match(e)}</em>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
        <div className="do">
          <CopyButton className="btn solid" text={shown.flatMap(([, found]) => found.map((e) => e.page_url)).join("\n")}>
            {only ? `Copy the ${only} links` : "Copy all links"}
          </CopyButton>
          {file && (
            <a className="btn" href={file} download>
              Save as a spreadsheet
            </a>
          )}
        </div>
      </div>
    </dialog>
  );
}
