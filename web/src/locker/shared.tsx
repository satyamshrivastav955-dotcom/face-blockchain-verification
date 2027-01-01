import { useCallback, useEffect, useState } from "react";
import type { Detail, Verified } from "../api";
import { Problem, said, useBackend } from "../bits";
import { number, utc } from "../words";

/** One record of the locker, kept fresh while its lock is on the way. */
export function useRecord(id: string, onChange: () => void) {
  const api = useBackend();
  const [record, setRecord] = useState<Detail | null>(null);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState("");
  useEffect(() => {
    let gone = false;
    api.record(id).then((r) => !gone && setRecord(r), (e) => !gone && setProblem(said(e)));
    return () => {
      gone = true;
    };
  }, [api, id]);
  const run = useCallback(
    async (what: string, act: () => Promise<Detail | void>) => {
      setBusy(what);
      setProblem("");
      try {
        const next = await act();
        if (next) setRecord(next);
        onChange();
      } catch (e) {
        setProblem(said(e));
      } finally {
        setBusy("");
      }
    },
    [onChange],
  );
  return { api, record, problem, busy, run };
}

export function Lock({ record: r, busy, run }: { record: Detail; busy: string; run: (what: string, act: () => Promise<Detail | void>) => void }) {
  const api = useBackend();
  if (r.anchor_state === "confirmed")
    return (
      <p>
        <strong>Locked in Bitcoin block {number(r.block_height ?? 0)}.</strong> It existed by {utc(r.block_time ?? 0)}, and nobody can move that date, including you.
      </p>
    );
  if (r.anchor_state === "pending")
    return (
      <>
        <p>
          <strong>On its way into a Bitcoin block.</strong> That usually takes a few hours. FaceProof looks for it by itself while it is running.
        </p>
        <button type="button" className="btn" disabled={!!busy} onClick={() => run("refresh", () => api.refresh(r.id))}>
          {busy === "refresh" ? "Looking…" : "Look now"}
        </button>
      </>
    );
  return (
    <>
      <p>
        <strong>{r.anchor_state === "failed" ? "The lock does not fit this record." : "Not locked yet."}</strong> {r.anchor_note || "Without a lock, only your own clock says when this was made."}
      </p>
      {api.recorded ? (
        <p className="quiet">In the real program one click sends the fingerprint to public timestamp servers. This recording sends nothing.</p>
      ) : (
        <button type="button" className="btn" disabled={!!busy} onClick={() => run("lock", () => api.lock(r.id))}>
          {busy === "lock" ? "Sending the fingerprint…" : "Lock it on Bitcoin"}
        </button>
      )}
    </>
  );
}

const NAMES: Record<string, [good: string, bad: string]> = {
  local_integrity: ["The record is unchanged since it was sealed", "The record was changed after it was sealed"],
  page_copy: ["The saved page is the one the record describes", "The saved page was changed"],
  image_binding: ["The photo is the one the record describes, byte for byte", "The photo is not the one the record describes"],
  signature: ["Your signature on it is valid", "The signature is not valid"],
  chain_anchor: ["The Bitcoin block contains its fingerprint", "The Bitcoin block does not contain its fingerprint"],
};

/** Everything recalculated from the files on disk, on request. */
export function Recheck({ id }: { id: string }) {
  const api = useBackend();
  const [found, setFound] = useState<Verified | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  return (
    <>
      <button
        type="button"
        className="btn"
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          setProblem("");
          try {
            setFound(await api.verify(id));
          } catch (e) {
            setProblem(said(e));
          } finally {
            setBusy(false);
          }
        }}
      >
        {busy ? "Checking…" : "Check all of it again"}
      </button>
      <Problem>{problem}</Problem>
      {found && (
        <ul className="checks" aria-live="polite">
          {Object.entries(NAMES).map(([key, [good, bad]]) => {
            const c = found.checks[key];
            if (!c || c.status === "skipped") return null;
            if (key === "chain_anchor" && ["none", "pending", "not_checked"].includes(found.anchor_state))
              return found.anchor_state === "pending" ? <li key={key} className="wait">Not in a Bitcoin block yet</li> : null;
            return (
              <li key={key} className={c.status}>
                {c.status === "pass" ? good : c.status === "fail" ? bad : `Could not be checked: ${c.detail}`}
              </li>
            );
          })}
        </ul>
      )}
    </>
  );
}

export function Remove({ id, what, onGone }: { id: string; what: string; onGone: () => void }) {
  const api = useBackend();
  const [sure, setSure] = useState(false);
  const [problem, setProblem] = useState("");
  if (api.recorded) return null;
  return (
    <div className="remove">
      {sure ? (
        <>
          <span>Delete {what}? It cannot be brought back.</span>
          <button type="button" className="btn" onClick={() => api.remove(id).then(onGone, (e) => setProblem(said(e)))}>
            Delete it
          </button>
          <button type="button" className="btn" onClick={() => setSure(false)}>
            Keep it
          </button>
        </>
      ) : (
        <button type="button" className="plain" onClick={() => setSure(true)}>
          Delete from the locker
        </button>
      )}
      <Problem>{problem}</Problem>
    </div>
  );
}
