// The evidence locker: what was kept, and what to do with it. A drawer that opens over the desk.

import { useCallback, useEffect, useRef, useState } from "react";
import type { Row } from "../api";
import { Problem, said, useBackend, usePicker } from "../bits";
import { day, number } from "../words";
import { Finding } from "./Finding";
import { OwnPhoto } from "./OwnPhoto";
import { SettingsPage } from "./SettingsPage";

interface Props {
  /** "locker", "locker/<id>" or "settings". */
  route: string;
  go: (to: string) => void;
  onChange: () => void;
}

export function Locker({ route, go, onChange }: Props) {
  const api = useBackend();
  const [rows, setRows] = useState<Row[] | null>(null);
  const [problem, setProblem] = useState("");
  const drawer = useRef<HTMLDialogElement>(null);
  const load = useCallback(() => {
    api.list().then(setRows, (e) => setProblem(said(e)));
    onChange();
  }, [api, onChange]);
  useEffect(load, [load, route]);
  useEffect(() => {
    const d = drawer.current;
    d?.showModal();
    return () => d?.close();
  }, []);
  const [place, id] = route.split("/");
  const body = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // In braces on purpose: scrolling returns a promise in newer browsers, and React would call it on the way out.
    if (body.current) body.current.scrollTop = 0;
  }, [route]);
  const row = id ? rows?.find((r) => r.id === id) : undefined;

  return (
    <dialog
      ref={drawer}
      className="drawer"
      aria-label={place === "settings" ? "Settings" : "Evidence locker"}
      onCancel={(e) => {
        e.preventDefault();
        go(id ? "locker" : "");
      }}
    >
      <div className="lip">
        <span>{place === "settings" ? "Settings" : "Evidence locker"}</span>
        <div>
          {id && (
            <button type="button" className="btn" onClick={() => go("locker")}>
              All evidence
            </button>
          )}
          <button type="button" className="btn solid" onClick={() => go("")}>
            Back to the desk
          </button>
        </div>
      </div>
      <div ref={body} className="drawerbody">
        <Problem>{problem}</Problem>
        {place === "settings" ? (
          <SettingsPage />
        ) : id ? (
          row?.kind === "finding" ? (
            <Finding key={id} id={id} onChange={load} onGone={() => go("locker")} />
          ) : row ? (
            <OwnPhoto key={id} id={id} onChange={load} onGone={() => go("locker")} />
          ) : (
            rows && <p className="none">This record is not in the locker any more.</p>
          )
        ) : (
          rows && <Shelves rows={rows} go={go} onChange={load} />
        )}
      </div>
    </dialog>
  );
}

const STATE = { none: "Not locked", pending: "On its way to Bitcoin", failed: "Lock is not valid" } as const;
export function LockStamp({ row }: { row: Row }) {
  return <span className={`lock ${row.anchor_state}`}>{row.anchor_state === "confirmed" ? `Bitcoin block ${number(row.block_height ?? 0)}` : STATE[row.anchor_state]}</span>;
}

function Shelves({ rows, go, onChange }: { rows: Row[]; go: (to: string) => void; onChange: () => void }) {
  const api = useBackend();
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const findings = rows.filter((r) => r.kind === "finding");
  const photos = rows.filter((r) => r.kind === "image");
  const add = usePicker(async (files) => {
    setBusy(true);
    setProblem("");
    try {
      const { signer } = await api.settings();
      const { record } = await api.putOnRecord(files[0], { sign: signer.configured, timestamp: false });
      onChange();
      go(`locker/${record.id}`);
    } catch (e) {
      setProblem(said(e));
    } finally {
      setBusy(false);
    }
  });
  return (
    <>
      <section className="shelf">
        <h2>Pages that use your face</h2>
        {findings.length ? (
          <ul className="cards">
            {findings.map((r) => (
              <li key={r.id}>
                <button type="button" className="card" onClick={() => go(`locker/${r.id}`)}>
                  <img src={api.file(r.id, "evidence/comparison.jpg")} alt="" loading="lazy" />
                  <span className="where">{r.finding?.example ? "Example page" : r.finding?.domain || r.title}</span>
                  <span className="when">Kept on {day(r.added_at)}</span>
                  <LockStamp row={r} />
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="none">Nothing yet. When a page on the desk shows your face, say “That’s me” and keep it. It lands here.</p>
        )}
      </section>
      {!api.recorded && (
        <section className="shelf">
          <h2>Your own photos, on record</h2>
          <p className="none">Put a photo on record before you post it. If it turns up on another page later, you can show that you had it first.</p>
          <Problem>{problem}</Problem>
          <ul className="cards">
            {photos.map((r) => (
              <li key={r.id}>
                <button type="button" className="card" onClick={() => go(`locker/${r.id}`)}>
                  <img src={api.file(r.id, "preview.jpg")} alt="" loading="lazy" />
                  <span className="where">{r.title}</span>
                  <span className="when">On record since {day(r.added_at)}</span>
                  <LockStamp row={r} />
                </button>
              </li>
            ))}
            <li>
              <button type="button" className="card add" disabled={busy} onClick={add.choose}>
                {busy ? "Sealing it…" : "Put a photo on record"}
              </button>
            </li>
          </ul>
          {add.input}
        </section>
      )}
    </>
  );
}
