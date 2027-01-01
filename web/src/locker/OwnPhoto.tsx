import { Problem, Wax } from "../bits";
import { number, size } from "../words";
import { Lock, Recheck, Remove, useRecord } from "./shared";

export function OwnPhoto({ id, onChange, onGone }: { id: string; onChange: () => void; onGone: () => void }) {
  const { api, record: r, problem, busy, run } = useRecord(id, onChange);
  if (!r) return <Problem>{problem}</Problem>;
  return (
    <article className="sheet">
      <header>
        <Wax hash={r.record_hash} size={104} />
        <div>
          <h2>{r.title}</h2>
          <p>
            Your photo, {number(r.width)} by {number(r.height)} pixels, {size(r.bytes)}. {r.signer.relation === "you" ? `Signed with your key${r.signer.name ? ` as ${r.signer.name}` : ""}.` : "Not signed."}
          </p>
          <p className="quiet">Only this exact file is on record. A resized or re-saved copy is a different file, so keep the original.</p>
        </div>
        <img src={api.file(id, "preview.jpg")} alt={r.title} />
      </header>
      <Problem>{problem}</Problem>
      <div className="columns even">
        <section>
          <h3>The lock</h3>
          <Lock record={r} busy={busy} run={run} />
          <h3>Still intact?</h3>
          <Recheck id={id} />
        </section>
        <aside>
          <h3>What is kept</h3>
          <ul className="files">
            <li>
              <a href={api.file(id, "proof.zip")} download>
                Proof file
              </a>
              <span>The photo, its record and its lock in one ZIP.</span>
            </li>
            <li>
              <a href={api.file(id, "original")} download>
                The original
              </a>
              <span>Exactly as you added it.</span>
            </li>
            <li>
              <a href={api.file(id, "sheet")} target="_blank" rel="noreferrer">
                One-page summary
              </a>
              <span>To read or print.</span>
            </li>
          </ul>
          <Remove id={id} what="this photo and its record" onGone={onGone} />
        </aside>
      </div>
    </article>
  );
}
