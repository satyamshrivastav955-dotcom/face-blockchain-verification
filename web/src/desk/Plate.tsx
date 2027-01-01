// Two faces next to each other, what was measured, and the one question only a person can answer.

import { useEffect, useRef, useState } from "react";
import type { CaseView, Exhibit, Subject } from "../api";
import { calm, Problem, said, useBackend, Wax } from "../bits";
import { aimOf, matched, nameOf, number, oneIn, plural, score } from "../words";
import { drawPrints } from "./faceprint";

interface Props {
  subject: Subject;
  view: CaseView;
  exhibit: Exhibit;
  /** Where closing leads: the desk, or the list of links it was opened from. */
  back: string;
  hash: string;
  lockByDefault: boolean;
  onView: (view: CaseView) => void;
  onKept: () => void;
  onClose: () => void;
  onLocker: (id: string) => void;
}

export function Plate({ subject, view, exhibit: e, back, hash, lockByDefault, onView, onKept, onClose, onLocker }: Props) {
  const api = useBackend();
  const dialog = useRef<HTMLDialogElement>(null);
  const [other, setOther] = useState<{ crop: string; print: number[][] } | null>(null);
  const [problem, setProblem] = useState("");
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  useEffect(() => {
    let gone = false;
    setOther(null);
    if (e.face) api.comparison(subject.id, e.key).then((c) => !gone && setOther(c), (x) => !gone && setProblem(said(x)));
    return () => {
      gone = true;
    };
  }, [api, subject.id, e.key, e.face]);

  const same = matched(e);
  const title = e.outcome === "failed" ? "This one could not be opened" : e.outcome === "no_face" ? "There is no face in this one" : e.outcome === "other_photo" ? "A different photo" : !same ? "Not the same face" : e.standing === "strong" ? "The same face" : e.standing === "possible" ? "Possibly the same face" : "The same photo";
  const real = e.page_url && !view.example;
  const whole = !e.face && (e.outcome === "same_photo" || e.outcome === "other_photo"); // photographs were compared, not faces
  return (
    <dialog ref={dialog} className="plate" aria-labelledby="platetitle" onClose={onClose} onClick={(ev) => ev.target === dialog.current && dialog.current?.close()}>
      <div className="inside">
        <header>
          <div>
            <h2 id="platetitle">{title}</h2>
            <p>
              {e.origin === "web" ? (
                <>
                  {e.name}, on {real ? <a href={e.page_url} target="_blank" rel="noreferrer noopener">{e.domain}</a> : <span>one of the example’s pages</span>}
                </>
              ) : (
                e.name
              )}
              {e.faces > 1 && `. ${e.faces} faces are in the picture; this is the closest`}
            </p>
          </div>
          <button type="button" className="btn" onClick={() => dialog.current?.close()}>
            {back}
          </button>
        </header>
        {e.outcome === "failed" ? (
          <p className="read">{e.problem || "The page did not give up its picture."} That is not a no: it was never compared.</p>
        ) : (
          <>
            <div className={e.face ? "pair" : "pair two"}>
              <figure className="mine">
                {whole ? <img className="whole" src={api.photo(subject.id)} alt="The photo on file" /> : <img src={subject.crop} alt="The face on file" />}
                <figcaption>{nameOf(view)}</figcaption>
              </figure>
              {e.face && <Prints first={subject.print} second={other?.print ?? null} same={same} />}
              <figure className="theirs">
                {e.face ? other ? <img src={other.crop} alt="The face that was found" /> : <span className="waiting" /> : <img className="whole" src={api.preview(subject.id, e.key)} alt="The picture that was found" />}
                <figcaption>{e.origin === "web" && real ? e.domain : e.name}</figcaption>
              </figure>
            </div>
            {e.face && <Ruler score={e.score} strong={view.lines.strong} possible={view.lines.possible} />}
            <p className="read">{meaning(e, view, subject.print.length * subject.print[0].length)}</p>
          </>
        )}
        <Problem>{problem}</Problem>
        {same && e.origin === "web" && <Decide {...{ subject, view, exhibit: e, hash, lockByDefault, onView, onKept, onLocker }} />}
        {same && e.origin === "yours" && <p className="read">You laid this photo down yourself, so there is no page to keep. Search the web to see where it is.</p>}
      </div>
    </dialog>
  );
}

function meaning(e: Exhibit, view: CaseView, numbers: number): string {
  if (e.outcome === "other_photo") return "The two pictures do not line up anywhere, so this is not a copy. No face in it was looked at.";
  if (!e.face) return e.outcome === "same_photo" ? "The picture is a copy of the photo on file: it lines up with it point by point. No face was needed for that." : "The engine found no face here. Very small, blurred or turned-away faces can be missed.";
  const drawn = `Each faceprint is drawn from the ${number(numbers)} numbers the engine reads from a face, and the red between them is where they differ.`;
  const compared = plural(view.lines.faces, "face was", "faces were");
  const copy = e.same_photo ? " The picture itself is also a copy of the photo on file." : "";
  if (e.standing === "strong") return `${compared} compared here. The chance that any stranger among them would score ${score(e.score)} is ${oneIn(e.chance ?? 1)}.${copy} ${drawn}`;
  if (e.standing === "possible") return `${compared} compared here, and with that many the chance that some stranger scores ${score(e.score)} is ${oneIn(e.chance ?? 1)}. So this is a hint, not an answer. Look closely.${copy}`;
  if (e.outcome === "same_photo") return "The face scored below the line, but the picture itself is a copy of the photo on file: it lines up with it point by point.";
  return `A score of ${score(e.score)} is where strangers are. ${drawn}`;
}

function Prints({ first, second, same }: { first: number[][]; second: number[][] | null; same: boolean }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => (canvas.current && second ? drawPrints(canvas.current, first, second, calm) : undefined), [first, second]);
  return <canvas ref={canvas} className="prints" role="img" aria-label={`Two faceprints overlaid, ${same ? "running close together" : "running apart"}`} />;
}

/** From strangers on the left to the identical photograph on the right, with the two lines a score can cross. */
function Ruler({ score: value, strong, possible }: { score: number; strong: number; possible: number }) {
  const x = (v: number) => 30 + ((Math.max(-0.2, v) + 0.2) / 1.2) * 940;
  const apart = strong - possible > 0.004;
  const ticks = Array.from({ length: 61 }, (_, i) => i * 2 - 20);
  return (
    <svg className="ruler" viewBox="0 0 1000 96" role="img" aria-label={`Score ${score(value)}. A strong match starts at ${score(strong)}.`}>
      {apart && <rect x={x(possible)} y={47} width={x(strong) - x(possible)} height={13} fill="#a97b1e" opacity=".3" />}
      <rect x={x(strong)} y={47} width={x(1) - x(strong)} height={13} fill="#2e5842" opacity=".24" />
      <path d={`M${x(-0.2)} 60H${x(1)}`} stroke="#211c16" strokeWidth="1.6" />
      <path d={ticks.map((t) => `M${x(t / 100)} 60v${t % 20 ? (t % 10 ? -5 : -9) : -13}`).join("")} stroke="#211c16" />
      <path d={`M${x(strong)} 34V66`} stroke="#2e5842" strokeWidth="2.5" />
      {apart && <path d={`M${x(possible)} 40V66`} stroke="#8a6212" strokeWidth="2" />}
      <text x={x(0)} y="82" textAnchor="middle">
        strangers sit around 0
      </text>
      <text x={x(strong) + 6} y="82">
        strong from {score(strong)}
      </text>
      <text x={x(1)} y="82" textAnchor="end">
        the identical photo
      </text>
      <path d={`M${x(value)} 47l-8 -15h16z`} fill="#a02a1e" />
      <text className="num" x={Math.min(960, x(value))} y="23" textAnchor="middle">
        {score(value)}
      </text>
    </svg>
  );
}

function Decide({ subject, view, exhibit: e, hash, lockByDefault, onView, onKept, onLocker }: Omit<Props, "onClose" | "back">) {
  const api = useBackend();
  const [lock, setLock] = useState(lockByDefault);
  const [archive, setArchive] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const aim = aimOf(view);
  const who = {
    photo: { ask: "Is this the same photo?", say: "The program lined the two pictures up. You have the last word.", yes: "Yes, the same", no: "No" },
    famous: { ask: `Is this ${nameOf(view)}?`, say: "A score is a measurement. It cannot tell twins apart.", yes: `Yes, that’s ${nameOf(view)}`, no: "No" },
    me: { ask: "Is this you?", say: "A score is a measurement. Only you can say this.", yes: "That’s me", no: "Not me" },
  }[aim];

  const answer = (a: Exhibit["answer"]) => {
    setProblem("");
    api.answer(subject.id, e.key, a).then(onView, (x) => setProblem(said(x)));
  };
  const keep = async () => {
    setBusy(true);
    setProblem("");
    try {
      const kept = await api.keep(subject.id, e.key, { timestamp: lock, archive });
      setProblem(kept.problem);
      onView(kept.case);
      onKept();
    } catch (x) {
      setProblem(said(x));
    } finally {
      setBusy(false);
    }
  };

  if (e.record_id)
    return (
      <section className="decide kept">
        <Wax hash={hash} />
        <div>
          <h3>Kept as evidence</h3>
          <p>The page, its picture and this measurement are sealed together. Change one byte of them and the seal no longer fits.</p>
          <Problem>{problem}</Problem>
          <div className="do">
            <button type="button" className="btn solid" onClick={() => onLocker(e.record_id)}>
              {aim === "famous" && !view.example ? "Open the evidence" : "Ask for it to be taken down"}
            </button>
          </div>
        </div>
      </section>
    );
  if (e.answer !== "me")
    return (
      <section className="decide">
        <div>
          <h3>{who.ask}</h3>
          <p>{who.say}</p>
          <Problem>{problem}</Problem>
          <div className="do">
            <button type="button" className="btn solid" onClick={() => answer("me")}>
              {who.yes}
            </button>
            {e.answer === "" && (
              <button type="button" className="btn" onClick={() => answer("not_me")}>
                {who.no}
              </button>
            )}
          </div>
        </div>
      </section>
    );
  return (
    <section className="decide">
      <div>
        <h3>Keep it before it changes</h3>
        <p>Pages get edited and deleted. This saves the page and its picture as they are now, with what was measured.</p>
        {!api.recorded && (
          <label className="tick">
            <input type="checkbox" checked={lock} disabled={busy} onChange={(ev) => setLock(ev.target.checked)} />
            <span>
              <strong>Lock it on Bitcoin</strong>
              Sends a 32-byte fingerprint to public timestamp servers, nothing else. Once it is in a block, nobody can say you made this up later.
            </span>
          </label>
        )}
        {!view.example && (
          <label className="tick">
            <input type="checkbox" checked={archive} disabled={busy} onChange={(ev) => setArchive(ev.target.checked)} />
            <span>
              <strong>Ask the Internet Archive for a copy too</strong>
              An independent witness is stronger proof. It also puts another public copy of the page online, so think twice if the picture itself hurts you.
            </span>
          </label>
        )}
        <Problem>{problem}</Problem>
        <div className="do">
          <button type="button" className="btn solid" disabled={busy} onClick={keep}>
            {busy ? "Saving the page…" : "Keep as evidence"}
          </button>
          <button type="button" className="btn" disabled={busy} onClick={() => answer("")}>
            Go back
          </button>
        </div>
      </div>
    </section>
  );
}
