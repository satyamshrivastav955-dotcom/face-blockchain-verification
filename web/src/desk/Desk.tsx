// The desk: one face on file, photographs laid next to it, and string to the ones it is in.

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import type { Aim, CaseView, Exhibit, Subject } from "../api";
import { calm, Problem, said, useBackend, usePicker } from "../bits";
import { aimOf, byPlatform, matched, nameOf, number, pins, plural } from "../words";
import { frame, jitter, NARROW, printSize, spread, turnOf, twoAbreast, type Box, type Point } from "./layout";
import { Links } from "./Links";
import { Plate } from "./Plate";
import { Marks, Print } from "./Print";
import { Slip } from "./Slip";
import { Strings, type Lying } from "./Strings";
import { Live, Shoot } from "./Viewfinder";

const PORTRAIT = { w: 224, h: 236 };
const PILED = 96;
const ROOM = 60; // photographs that fit on the desk; the list of links has all of them
const PINNED = 24; // matches that can be told apart when they are pinned up
type Step = "desk" | "shoot" | "slip" | "live";

interface Props {
  kept: number;
  lockByDefault: boolean;
  onKept: () => void;
  go: (to: string) => void;
}

const running = (view: CaseView | null) => !!view?.search && !["done", "failed"].includes(view.search.state);

export function Desk({ kept, lockByDefault, onKept, go }: Props) {
  const api = useBackend();
  const [subject, setSubject] = useState<Subject | null>(null);
  const [view, setView] = useState<CaseView | null>(null);
  const [step, setStep] = useState<Step>("desk");
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const [queued, setQueued] = useState(0);
  const [phases, setPhases] = useState<Record<string, number>>({});
  const [moved, setMoved] = useState<Record<string, Point>>({});
  const [open, setOpen] = useState("");
  const [allOut, setAllOut] = useState(false);
  const [listed, setListed] = useState(false);
  const [hashes, setHashes] = useState<Record<string, string>>({});
  const [over, setOver] = useState(false);

  // -- the size of the desk and the pin on the portrait ---------------------------------------
  const desk = useRef<HTMLDivElement>(null);
  const file = useRef<HTMLElement>(null);
  const pin = useRef<HTMLSpanElement>(null);
  const [room, setRoom] = useState({ w: innerWidth, h: innerHeight, left: 450, pin: { x: 220, y: 90 } });
  const measure = useCallback(() => {
    if (!desk.current || !file.current || !pin.current) return;
    const d = desk.current.getBoundingClientRect();
    const p = pin.current.getBoundingClientRect();
    const next = {
      w: desk.current.clientWidth,
      h: desk.current.clientHeight,
      left: file.current.offsetLeft + file.current.offsetWidth,
      pin: { x: p.left - d.left + p.width / 2, y: p.top - d.top + p.height / 2 },
    };
    setRoom((old) => (JSON.stringify(old) === JSON.stringify(next) ? old : next));
  }, []);
  useLayoutEffect(() => {
    measure();
    const seen = new ResizeObserver(measure);
    seen.observe(desk.current!);
    seen.observe(file.current!);
    return () => seen.disconnect();
  }, [measure]);
  const narrow = room.w <= NARROW;
  const field = useMemo<Box>(() => ({ x: room.left + 56, y: 40, w: room.w - room.left - 92, h: room.h - 80 }), [room]);

  // -- opening and closing a case ----------------------------------------------------------------
  const clear = useCallback(() => {
    setView(null);
    setSubject(null);
    setPhases({});
    setMoved({});
    setHashes({});
    setOpen("");
    setListed(false);
    setAllOut(false);
    setQueued(0);
    setStep("desk");
  }, []);
  const caseId = subject?.id;
  useEffect(() => {
    if (!caseId) return;
    const leave = () => api.close(caseId);
    addEventListener("pagehide", leave);
    return () => {
      removeEventListener("pagehide", leave);
      leave();
    };
  }, [api, caseId]);

  const begin = async (make: () => Promise<Subject>) => {
    if (busy) return;
    setBusy(true);
    setProblem("");
    try {
      const got = await make();
      clear();
      setSubject(got);
      setView(got);
    } catch (e) {
      setProblem(said(e));
    } finally {
      setBusy(false);
    }
  };
  const fail = useCallback(
    (e: unknown) => {
      setProblem(said(e));
      if ((e as { status?: number }).status === 404) clear();
    },
    [clear],
  );

  // -- photographs from this computer --------------------------------------------------------------
  const line = useRef<Promise<unknown>>(Promise.resolve());
  const lay = (files: File[]) => {
    if (api.recorded) return;
    if (!subject) return void begin(() => api.open(files[0]));
    if (view?.example) return setProblem("The example only holds its own photos. Start a new case for yours.");
    setProblem("");
    setAllOut(false);
    setQueued((n) => n + files.length);
    for (const f of files)
      line.current = line.current.then(async () => {
        try {
          setView((await api.add(subject.id, f)).case);
        } catch (e) {
          fail(new Error(`${f.name}: ${said(e)}`));
        } finally {
          setQueued((n) => Math.max(0, n - 1));
        }
      });
  };
  const one = usePicker((f) => void begin(() => api.open(f[0])));
  const many = usePicker(lay, true);
  useEffect(() => {
    let depth = 0;
    const holds = (e: DragEvent) => !api.recorded && !!e.dataTransfer?.types.includes("Files");
    const enter = (e: DragEvent) => holds(e) && (depth++, setOver(true));
    const leave = (e: DragEvent) => holds(e) && --depth <= 0 && setOver(false);
    const hover = (e: DragEvent) => e.preventDefault();
    const drop = (e: DragEvent) => {
      e.preventDefault();
      depth = 0;
      setOver(false);
      const files = [...(e.dataTransfer?.files ?? [])].filter((f) => f.type.startsWith("image/"));
      if (files.length) laying.current(files);
    };
    const all = { dragenter: enter, dragleave: leave, dragover: hover, drop } as const;
    for (const [k, f] of Object.entries(all)) addEventListener(k, f as EventListener);
    return () => {
      for (const [k, f] of Object.entries(all)) removeEventListener(k, f as EventListener);
    };
  }, [api]);
  const laying = useRef(lay);
  laying.current = lay;

  // -- the web search ---------------------------------------------------------------------------------
  const [wanted, setWanted] = useState<{ aim: Aim; everywhere: boolean }>({ aim: "me", everywhere: true });
  const search = async ({ aim, everywhere } = wanted) => {
    if (!subject) return;
    setStep("desk");
    setAllOut(false);
    setProblem("");
    try {
      setView(await api.search(subject.id, aim, everywhere));
    } catch (e) {
      fail(e);
    }
  };
  const looking = running(view);
  useEffect(() => {
    if (!looking || !caseId) return;
    let gone = false;
    let timer = 0;
    const ask = async () => {
      try {
        const next = await api.read(caseId);
        if (gone) return;
        setView(next);
        if (running(next)) timer = window.setTimeout(ask, 350 + next.exhibits.length); // a long list takes longer to draw
      } catch (e) {
        if (!gone) fail(e);
      }
    };
    timer = window.setTimeout(ask, 200);
    return () => {
      gone = true;
      clearTimeout(timer);
    };
  }, [api, looking, caseId, fail]);

  // -- one photograph at a time is laid down, marked and answered --------------------------------------
  const exhibits = view?.exhibits ?? [];
  const first = exhibits.slice(0, ROOM);
  const next = first.find((e) => (phases[e.key] ?? -1) < 2);
  const waiting = first.filter((e) => (phases[e.key] ?? -1) < 2).length;
  const phase = next ? (phases[next.key] ?? -1) : 2;
  useEffect(() => {
    if (!next) return;
    const pace = calm ? 0 : waiting > 25 ? 0.07 : waiting > 10 ? 0.3 : 1;
    const delay = [140, 460, next.face ? 520 : 80][phase + 1] * pace;
    const t = setTimeout(() => setPhases((p) => ({ ...p, [next.key]: phase + 1 })), delay);
    return () => clearTimeout(t);
    // eslint-disable-next-line
  }, [next?.key, phase]);

  const web = exhibits.filter((e) => e.origin === "web").length;
  const total = exhibits.length + queued + (looking ? Math.max(0, (view?.search?.total ?? 0) - web) : 0);
  const expected = Math.min(ROOM, total);
  const examining = !!next || queued > 0 || looking;

  // -- where everything lies -----------------------------------------------------------------------------
  const isMine = (e: Exhibit) => matched(e) && e.answer !== "not_me";
  const mine = exhibits.filter(isMine);
  const gathered = !examining && !allOut && mine.length > 0 && (mine.length < exhibits.length || mine.length > PINNED);
  const best = gathered ? pins(mine, PINNED).best : mine;
  const onDesk = gathered ? exhibits.filter((e) => (isMine(e) ? best.includes(e) : first.includes(e))) : first;
  const lying = useMemo<Lying[]>(() => {
    if (narrow) return onDesk.map((exhibit, index) => ({ exhibit, index, size: twoAbreast(room.w), at: { x: 0, y: 0 }, turn: turnOf(index) * 0.5 }));
    if (!gathered) {
      const { size, at } = spread(expected, field);
      return onDesk.map((exhibit, index) => ({ exhibit, index, size, at: moved[exhibit.key] ?? at[index], turn: turnOf(index) }));
    }
    const { size, at } = spread(best.length, { ...field, w: field.w - 168 }, { largest: 280 });
    let shown = 0;
    let under = 0;
    return onDesk.map((exhibit, index) => {
      if (isMine(exhibit)) return { exhibit, index, size, at: moved[exhibit.key] ?? at[shown++], turn: turnOf(index) };
      const n = under++;
      const corner = { x: field.x + field.w - 128, y: field.y + field.h - 156 };
      return { exhibit, index, size: PILED, at: { x: corner.x + jitter(n, 6) * 11, y: corner.y + jitter(n, 7) * 9 }, turn: jitter(n, 8) * 15 };
    });
    // eslint-disable-next-line
  }, [exhibits, expected, field, gathered, moved, narrow, room.w]);
  const phaseOf = (e: Exhibit) => phases[e.key] ?? (first.includes(e) ? -1 : 2);
  const shown = lying.filter((p) => phaseOf(p.exhibit) >= 0);
  const piled = gathered ? exhibits.length - mine.length : 0;

  // String is only drawn once the prints have stopped moving.
  const arrangement = `${gathered}/${gathered ? best.length : expected}/${field.w}x${field.h}`;
  const [settled, setSettled] = useState(arrangement);
  useEffect(() => {
    if (settled === arrangement) return;
    setMoved({});
    const t = setTimeout(() => setSettled(arrangement), calm ? 0 : 640);
    return () => clearTimeout(t);
  }, [arrangement, settled]);
  const tied = settled === arrangement && !narrow ? shown.filter((p) => isMine(p.exhibit) && phaseOf(p.exhibit) === 2) : [];

  // -- the lamp ----------------------------------------------------------------------------------------------
  const under = next && lying.find((p) => p.exhibit.key === next.key && (phases[next.key] ?? -1) >= 0);
  const centre = { x: field.x + field.w / 2, y: field.y + field.h / 2 };
  const lamp =
    step !== "desk"
      ? { ...centre, r: step === "slip" ? 760 : 620 }
      : under
        ? { x: under.at.x + printSize(under.size).w / 2, y: under.at.y + printSize(under.size).h / 2, r: 330 }
        : exhibits.length
          ? { x: room.w * 0.52, y: room.h * 0.42, r: Math.max(room.w, 900) * 1.05 }
          : { x: room.pin.x, y: room.pin.y + 140, r: 1200 };

  // -- a seal needs the hash of its record ----------------------------------------------------------------------
  const sealed = exhibits.filter((e) => e.record_id && !hashes[e.key]);
  useEffect(() => {
    for (const e of sealed) api.record(e.record_id).then((r) => setHashes((h) => ({ ...h, [e.key]: r.record_hash })), () => undefined);
    // eslint-disable-next-line
  }, [sealed.map((e) => e.key).join()]);

  const [title, say] = words({ subject, view, step, exhibits, mine, examining, busy, recorded: api.recorded });
  const opened = exhibits.find((e) => e.key === open);
  const idle = step === "desk" && !examining;
  const finder = Math.max(240, Math.min(560, narrow ? room.w - 52 : field.w - 40, ((narrow ? innerHeight : room.h) - 270) / 0.75));
  const aim = aimOf(view);
  const places = byPlatform(exhibits);
  const pages = places.reduce((n, [, found]) => n + found.length, 0);
  const count = (f: (e: Exhibit) => boolean) => exhibits.filter((e) => e.answer !== "not_me" && f(e)).length;
  const counts: [string, number][] = [
    ["Same face", count((e) => e.outcome === "same_face" && e.standing !== "possible")],
    ["Possibly the same", count((e) => e.outcome === "same_face" && e.standing === "possible")],
    [aim === "photo" ? "Same photo" : "Same photo, face unclear", count((e) => e.outcome === "same_photo")],
    ["Someone else", count((e) => e.outcome === "different_face")],
    ["A different photo", count((e) => e.outcome === "other_photo")],
    [{ photo: "You said it is not the same", famous: "You said it is somebody else", me: "You said it is not you" }[aim], exhibits.filter((e) => e.answer === "not_me").length],
    ["No face in it", count((e) => e.outcome === "no_face")],
    ["Could not be opened", count((e) => e.outcome === "failed")],
  ];

  return (
    <div ref={desk} className={over ? "desk over" : "desk"} style={{ "--lx": `${lamp.x}px`, "--ly": `${lamp.y}px`, "--lr": `${lamp.r}px` } as CSSProperties}>
      <section ref={file} className="file" aria-label="Case file">
        <div className="scroll" onScroll={measure}>
          <div className="head">
            <span className="wordmark">
              Face<b>Proof</b>
            </span>
            {subject && <span className="no">{subject.example ? "example" : `case ${subject.id.slice(0, 6)}`}</span>}
          </div>
          <Portrait subject={subject} caption={nameOf(view)} src={subject ? api.photo(subject.id) : ""} pin={pin} />
          <h1>{title}</h1>
          <p className="say" aria-live="polite">
            {say}
          </p>
          <Problem>{problem || (!examining ? view?.search?.message : "")}</Problem>
          {looking && view?.search?.state === "checking" && view.search.total > 12 && (
            <>
              <dl className="ledger" aria-label="Progress">
                <div>
                  <dt>Pages opened</dt>
                  <i />
                  <dd>
                    {number(view.search.checked)} of {number(view.search.total)}
                  </dd>
                </div>
                <div>
                  <dt>{{ photo: "With this photo", famous: `With ${nameOf(view)}`, me: "With you" }[aim]}</dt>
                  <i />
                  <dd>{number(pages)}</dd>
                </div>
              </dl>
              <div className="do">
                {pages > 0 && (
                  <button type="button" className="btn solid" onClick={() => setListed(true)}>
                    {pages === 1 ? "The link so far" : `${number(pages)} links so far`}
                  </button>
                )}
                <button type="button" className="btn" onClick={() => api.enough(subject!.id).then(setView, fail)}>
                  That’s enough
                </button>
              </div>
            </>
          )}
          {!examining && exhibits.length > 0 && (
            <dl className="ledger">
              {counts
                .filter(([, n], i) => n > 0 || (aim !== "photo" && (i === 0 || i === 3)) || (aim === "photo" && i === 2))
                .map(([k, n]) => (
                  <div key={k}>
                    <dt>{k}</dt>
                    <i />
                    <dd>{number(n)}</dd>
                  </div>
                ))}
            </dl>
          )}
          {!examining && places.length > 1 && (
            <dl className="ledger where" aria-label="Where">
              {places.slice(0, 6).map(([k, found]) => (
                <div key={k}>
                  <dt>{k}</dt>
                  <i />
                  <dd>{number(found.length)}</dd>
                </div>
              ))}
            </dl>
          )}
          {idle && (
            <div className="do">
              {!subject && !api.recorded && (
                <>
                  <button type="button" className="btn solid" disabled={busy} onClick={() => (setProblem(""), setStep("shoot"))}>
                    Use my camera
                  </button>
                  <button type="button" className="btn" disabled={busy} onClick={one.choose}>
                    Choose a photo
                  </button>
                </>
              )}
              {!subject && api.recorded && (
                <>
                  {narrow && (
                    <button type="button" className="btn solid" disabled={busy} onClick={() => begin(api.openExample)}>
                      Run the example
                    </button>
                  )}
                  <a className="btn" href="#run">
                    Search my own photo
                  </a>
                </>
              )}
              {pages > 0 && (
                <button type="button" className="btn solid" onClick={() => setListed(true)}>
                  {pages === 1 ? "The link" : `All ${number(pages)} links`}
                </button>
              )}
              {subject && !web && (
                <button type="button" className="btn solid" onClick={() => (view?.example ? void search() : setStep("slip"))}>
                  {view?.example ? `Look for ${nameOf(view)}` : "Search the web"}
                </button>
              )}
              {subject && !view?.example && (
                <button type="button" className="btn" onClick={many.choose}>
                  Check photos I have
                </button>
              )}
              {subject && web > 0 && !view?.example && (
                <button type="button" className="btn" onClick={() => setStep("slip")}>
                  Search again
                </button>
              )}
              {subject && (
                <button type="button" className={web || view?.example ? "btn" : "plain"} onClick={clear}>
                  New case
                </button>
              )}
            </div>
          )}
          <footer>
            <nav>
              <button type="button" className="plain" onClick={() => go("locker")}>
                Evidence locker{kept > 0 && ` (${kept})`}
              </button>
              {api.recorded ? (
                <a className="plain" href="#how">
                  How it works
                </a>
              ) : (
                <button type="button" className="plain" onClick={() => go("settings")}>
                  Settings
                </button>
              )}
            </nav>
            <p>{api.recorded ? "You are looking at a recording of the real program, on its six built-in photos. Nothing is uploaded." : "Photos stay on this computer unless you agree to send one. They are forgotten when you close the case."}</p>
          </footer>
        </div>
      </section>

      {idle && !exhibits.length && !(narrow && api.recorded) && (
        <div className="invite" style={narrow ? undefined : { left: centre.x, top: centre.y, width: Math.min(460, field.w) }}>
          <p>{!subject ? api.recorded ? "Watch it pick Grace Hopper out of six photos." : "Or watch it pick Grace Hopper out of six photos." : view?.example ? "Six pages are waiting. Grace Hopper is on four of them." : "Or lay down photos and screenshots you already have."}</p>
          {(!subject || !view?.example) && (
            <div className="do">
              {!subject ? (
                <button type="button" className="btn solid" disabled={busy} onClick={() => begin(api.openExample)}>
                  Run the example
                </button>
              ) : (
                <button type="button" className="btn solid" onClick={many.choose}>
                  Choose photos
                </button>
              )}
            </div>
          )}
        </div>
      )}
      {idle && !exhibits.length && !narrow && <Chalk field={field} />}
      {!narrow && examining && exhibits.length < expected && (
        <Slots field={field} total={expected} from={shown.length} />
      )}

      {step === "slip" && subject && (
        <div className="centre" style={narrow ? undefined : { left: centre.x, top: centre.y }}>
          <Slip
            view={view!}
            onView={setView}
            onCancel={() => setStep("desk")}
            onAgree={(aim, everywhere) => {
              setWanted({ aim, everywhere });
              if (aim === "me" && !view!.live_ok) setStep("live");
              else void search({ aim, everywhere });
            }}
          />
        </div>
      )}
      {(step === "shoot" || step === "live") && (
        <div className="centre" style={narrow ? undefined : { left: centre.x, top: centre.y }}>
          {step === "shoot" ? (
            <Shoot width={finder} onCancel={() => setStep("desk")} onShot={(photo) => void begin(() => api.open(photo)).then(() => setStep("desk"))} />
          ) : (
            <Live width={finder} caseId={subject!.id} onCancel={() => setStep("desk")} onPassed={() => void search()} />
          )}
        </div>
      )}

      {step === "desk" && (
        <>
          <div className="prints-on-desk">
            {shown.map((p) => (
              <Print
                key={p.exhibit.key}
                {...p}
                order={p.index}
                src={api.preview(subject!.id, p.exhibit.key)}
                phase={Math.max(0, phaseOf(p.exhibit))}
                refused={aim === "me" ? "NOT ME" : "NOT A MATCH"}
                piled={gathered && !isMine(p.exhibit)}
                fixed={narrow || (gathered && !isMine(p.exhibit))}
                hash={hashes[p.exhibit.key] ?? ""}
                onOpen={() => (gathered && !isMine(p.exhibit) && !narrow ? setAllOut(true) : setOpen(p.exhibit.key))}
                onMove={(to) => setMoved((m) => ({ ...m, [p.exhibit.key]: to }))}
              />
            ))}
          </div>
          <Strings from={room.pin} tied={tied} all={shown} onOpen={setOpen} />
          {(piled > 0 || (allOut && !examining && mine.length > 0)) && !narrow && (
            <button type="button" className="aside" style={{ right: 26, bottom: 18 }} onClick={() => setAllOut((v) => !v)}>
              {allOut ? "Put the others aside" : `${plural(piled, "other")} put aside`}
            </button>
          )}
        </>
      )}
      <div className="lamp" />

      {one.input}
      {many.input}
      {opened && subject && view && (
        <Plate
          subject={subject}
          view={view}
          exhibit={opened}
          back={listed ? "Back to the list" : "Back to the desk"}
          hash={hashes[opened.key] ?? ""}
          lockByDefault={lockByDefault}
          onView={setView}
          onKept={onKept}
          onClose={() => setOpen("")}
          onLocker={(id) => (setOpen(""), setListed(false), go(`locker/${id}`))}
        />
      )}
      {listed && view && <Links view={view} onOpen={setOpen} onClose={() => setListed(false)} />}
    </div>
  );
}

function words({ subject, view, step, exhibits, mine, examining, busy, recorded }: { subject: Subject | null; view: CaseView | null; step: Step; exhibits: Exhibit[]; mine: Exhibit[]; examining: boolean; busy: boolean; recorded: boolean }): [string, string] {
  const aim = aimOf(view);
  const who = nameOf(view);
  if (step === "live") return ["First, show it’s you.", "Looking for a face that isn’t famous only works for the person it belongs to. What the camera sees is measured and forgotten."];
  if (step === "slip") return ["Nothing has been sent.", "Say what to look for, and read what that sends. The search starts only after you agree."];
  if (step === "shoot") return ["Where on the web is this face?", "One photo is enough. Even light, no sunglasses."];
  if (!subject && recorded) return ["Where on the web is this face?", "FaceProof searches the web, measures every face it gets back, and lists the links. This page only plays an example: to search with your own photo, you need the program."];
  if (!subject) return ["Where on the web is this face?", busy ? "Finding the face in that photo." : "Put down a photo of a famous person, of yourself, or any other. FaceProof searches the web and the big platforms for it, measures what comes back, and lists the links."];
  const search = view?.search;
  if (examining && search && (search.state === "waiting" || search.state === "sending")) return ["Asking around.", aim === "famous" ? `Google and the big platforms are being asked for ${who}. That can take a minute.` : "A search engine is looking for pages with this picture. That can take half a minute."];
  if (examining && search && aim === "photo" && exhibits.some((e) => e.origin === "web")) return ["Looking.", `The search engine only suggests pages. Each of the ${number(search.total)} pictures is opened and lined up with yours here.`];
  if (examining) return ["Looking.", search && !exhibits.every((e) => e.origin === "yours") ? `The search engine only suggests pages. Every face on all ${number(search.total)} of them is found, lined up and measured here.` : "Every face in every photo is found, lined up and measured against the one on file."];
  if (!exhibits.length && search?.state === "failed") return ["The search stopped.", "Nothing was found, and nothing was ruled out."];
  if (!exhibits.length && search) return ["No pages came back.", "The search engine knows no page with a picture like this one. It does not know every page."];
  if (!exhibits.length)
    return ["On file.", subject.others ? `There ${subject.others === 1 ? "is 1 other face" : `are ${subject.others} other faces`} in this photo. The one marked in red is the one being looked for.` : "The five red points are where every face is lined up before it is measured."];
  const onWeb = exhibits.some((e) => e.origin === "web");
  const missed = onWeb ? " No search engine knows every page." : "";
  if (!mine.length && onWeb && aim === "photo") return ["No copies found.", `${plural(exhibits.length, "picture was", "pictures were")} compared with yours, and none is a copy.${missed} To find other photos of the same person, search again and say who it is.`];
  if (!mine.length) return [aim === "me" ? "You’re not in these." : aim === "famous" ? `No ${who} here.` : "Not in these.", `${plural(view?.lines.faces ?? 0, "face")} measured, none above the line. Small, blurred or turned-away faces can be missed.${missed}`];
  const found = `${{ photo: onWeb ? "Found it" : "Found this face", famous: `Found ${who}`, me: "Found you" }[aim]} ${onWeb ? "on" : "in"} ${plural(mine.length, onWeb ? "page" : "photo")}.`;
  const unseen = onWeb && search && search.checked < search.total ? `You stopped after ${number(search.checked)} of ${number(search.total)} pages. ` : "";
  const { different } = pins(mine, PINNED);
  const more =
    unseen +
    (mine.length <= PINNED
      ? ""
      : aim !== "photo" && different > PINNED
        ? `They show about ${number(different)} different pictures, and the ${PINNED} closest are pinned up. The list has every page. `
        : `The ${PINNED} closest are pinned up. The list has all of them. `);
  const undecided = mine.filter((e) => e.origin === "web" && !e.answer).length;
  const keepable = mine.filter((e) => e.origin === "web" && e.answer === "me" && !e.record_id).length;
  if (undecided) return [found, `${more}Open the links, or pick a tag to see the two pictures side by side.`];
  if (keepable) return [found, "Keep the pages that matter as evidence, before they change."];
  if (mine.some((e) => e.record_id)) return [found, aim === "famous" && !view?.example ? "What you kept is in the evidence locker." : "What you kept is in the evidence locker, with a letter ready to send."];
  return [found, "Pick a tag to see the two faces measured against each other."];
}

function Portrait({ subject, caption, src, pin }: { subject: Subject | null; caption: string; src: string; pin: React.RefObject<HTMLSpanElement | null> }) {
  const [photo, setPhoto] = useState<{ src: string; size: [number, number] } | null>(null);
  const view = subject && photo?.src === src ? frame(PORTRAIT, photo.size, subject.face.box, 0.56) : null;
  return (
    <div className="portrait">
      <span ref={pin} className="pin" style={{ visibility: subject ? "visible" : "hidden" }} />
      <div className="pic" style={{ width: PORTRAIT.w, height: PORTRAIT.h }}>
        {subject ? (
          <>
            <img
              src={src}
              alt="The face on file"
              onLoad={(e) => setPhoto({ src, size: [e.currentTarget.naturalWidth, e.currentTarget.naturalHeight] })}
              style={view ? { left: view.x, top: view.y, width: view.w, height: view.h } : { opacity: 0 }}
            />
            {view && <Marks key={src} face={subject.face} view={view} {...PORTRAIT} />}
          </>
        ) : (
          <svg className="outline" viewBox="0 0 100 110" fill="none" stroke="currentColor" strokeWidth="2" strokeDasharray="5 5" aria-hidden="true">
            <ellipse cx="50" cy="44" rx="25" ry="32" />
            <path d="M6 108c3-24 22-30 44-30s41 6 44 30" />
          </svg>
        )}
      </div>
      <div className="cap">{subject ? caption : "A photo goes here"}</div>
    </div>
  );
}

const CORNERS: [number, number][] = [[0.14, 0.2], [0.5, 0.13], [0.86, 0.21], [0.13, 0.8], [0.5, 0.88], [0.87, 0.79]];
function Chalk({ field }: { field: Box }) {
  const size = Math.min(220, field.w / 4, field.h / 3.2);
  return CORNERS.map(([x, y], i) => (
    <div
      key={i}
      className="chalk"
      style={{ width: size, height: size * 1.14, left: field.x + field.w * x - size / 2, top: field.y + field.h * y - size * 0.57, "--turn": `${jitter(i, 9) * 8}deg` } as CSSProperties}
    />
  ));
}
/** Empty places for the photographs that are still to come. */
function Slots({ field, total, from }: { field: Box; total: number; from: number }) {
  const { size, at } = spread(total, field);
  const { w, h } = printSize(size);
  return at.slice(from).map((p, i) => <div key={from + i} className="chalk" style={{ width: w, height: h, left: p.x, top: p.y, "--turn": `${turnOf(from + i)}deg` } as CSSProperties} />);
}
