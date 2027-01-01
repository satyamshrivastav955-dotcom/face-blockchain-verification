import { useCallback, useEffect, useState } from "react";
import type { Health, Settings } from "../api";
import { KeyForm, Problem, said, useBackend } from "../bits";
import { plural, size } from "../words";

export function SettingsPage() {
  const api = useBackend();
  const [s, setS] = useState<Settings | null>(null);
  const [h, setH] = useState<Health | null>(null);
  const [name, setName] = useState("");
  const [problem, setProblem] = useState("");
  const [changing, setChanging] = useState(false);
  const [stopped, setStopped] = useState(false);
  const load = useCallback(() => {
    api.settings().then((x) => (setS(x), setName(x.preferences.signer_name)), (e) => setProblem(said(e)));
    api.health().then(setH, (e) => setProblem(said(e)));
  }, [api]);
  useEffect(load, [load]);
  const save = (act: Promise<Settings>) => act.then(setS, (e) => setProblem(said(e)));
  if (stopped) return <p className="none">FaceProof has stopped. You can close this page.</p>;
  if (!s || !h) return <Problem>{problem}</Problem>;
  const engine = h.engines.find((e) => e.in_use);
  const provider = h.search.provider;
  return (
    <article className="sheet settings">
      <Problem>{problem}</Problem>
      <section>
        <h3>Web search</h3>
        {h.search.ready[provider] && !changing ? (
          <p>
            A key for {provider === "tineye" ? "TinEye" : "SerpApi"} is set.{" "}
            {provider !== "tineye" && (
              <button type="button" className="plain" onClick={() => setChanging(true)}>
                Use another
              </button>
            )}
          </p>
        ) : provider === "tineye" ? (
          <p>TinEye is chosen, but TINEYE_API_KEY is not set in the .env file.</p>
        ) : (
          <KeyForm onSaved={() => (setChanging(false), load())} />
        )}
      </section>
      <section>
        <h3>Locking on Bitcoin</h3>
        <label className="tick">
          <input type="checkbox" checked={s.preferences.timestamp_new} onChange={(e) => save(api.saveSettings({ timestamp_new: e.target.checked }))} />
          <span>
            <strong>Tick “Lock it on Bitcoin” for me</strong>
            You still see the box, and can clear it, each time you keep something.
          </span>
        </label>
      </section>
      <section>
        <h3>Your signature</h3>
        {s.signer.configured ? (
          <>
            <p>New evidence is signed with your key {s.signer.key_id}. It shows that every record comes from the same person, not who that person is.</p>
            <form
              className="inline"
              onSubmit={(e) => {
                e.preventDefault();
                save(api.saveSettings({ signer_name: name }));
              }}
            >
              <label htmlFor="signer">Name on your signed photos</label>
              <div>
                <input id="signer" value={name} onChange={(e) => setName(e.target.value)} />
                <button className="btn" disabled={name === s.preferences.signer_name}>
                  Save
                </button>
              </div>
            </form>
          </>
        ) : (
          <>
            <p>Sign what you keep, so that you can show later that all of it came from you. The key is made here and never leaves this computer.</p>
            <button type="button" className="btn" onClick={() => save(api.createKey())}>
              Create a signing key
            </button>
          </>
        )}
      </section>
      <section>
        <h3>On this computer</h3>
        <dl>
          <dt>Evidence</dt>
          <dd>
            {plural(s.library.counts.finding, "page")} and {plural(s.library.counts.image, "photo")}, {size(s.library.bytes)} in <code>{s.library.path}</code>
          </dd>
          <dt>Face engine</dt>
          <dd>{engine ? `${engine.name}. ${engine.commercial_use ? "" : "Its model may only be used for non-commercial purposes."}` : "Not installed. Run: python scripts/fetch_models.py"}</dd>
          <dt>Version</dt>
          <dd>{h.version}</dd>
        </dl>
        {h.can_quit && (
          <button type="button" className="btn" onClick={() => api.quit().then(() => setStopped(true), (e) => setProblem(said(e)))}>
            Quit FaceProof
          </button>
        )}
      </section>
    </article>
  );
}
