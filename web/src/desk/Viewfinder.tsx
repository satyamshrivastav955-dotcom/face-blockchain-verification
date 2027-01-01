// The camera: to put a face on file, and to show that the person on file is the one sitting here.

import { useEffect, useRef, useState } from "react";
import type { FaceMarks, LiveProgress } from "../api";
import { said, useBackend } from "../bits";
import { Marks } from "./Print";

const ASK = { left: "Turn your head left", right: "Turn your head right", up: "Look up", down: "Look down" } as const;
const TILT = { up: 0, right: 90, down: 180, left: 270 } as const;
const FRAME_EVERY = 90; // ms; the engine answers faster than this on most machines

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

function grab(video: HTMLVideoElement, width: number, quality: number): Promise<Blob> {
  const canvas = document.createElement("canvas");
  canvas.width = Math.min(width, video.videoWidth);
  canvas.height = Math.round((canvas.width * video.videoHeight) / video.videoWidth);
  canvas.getContext("2d")!.drawImage(video, 0, 0, canvas.width, canvas.height);
  return new Promise((ok, no) => canvas.toBlob((b) => (b ? ok(b) : no(new Error("The camera gave no picture."))), "image/jpeg", quality));
}

/** The picture on screen is a mirror; the frame that was measured is not. */
const mirrored = (f: FaceMarks): FaceMarks => ({
  box: [1 - f.box[0] - f.box[2], f.box[1], f.box[2], f.box[3]],
  points: f.points.map(([x, y]) => [1 - x, y]),
});

function useCamera(onProblem: (text: string) => void) {
  const video = useRef<HTMLVideoElement>(null);
  const [ready, setReady] = useState(false);
  const tell = useRef(onProblem);
  tell.current = onProblem;
  useEffect(() => {
    let stream: MediaStream | null = null;
    let gone = false;
    (async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 1280 }, height: { ideal: 960 }, facingMode: "user" } });
        if (gone || !video.current) return stream.getTracks().forEach((t) => t.stop());
        video.current.srcObject = stream;
        await video.current.play();
        if (!gone) setReady(true);
      } catch (e) {
        if (gone) return;
        const name = e instanceof DOMException ? e.name : "";
        tell.current(
          name === "NotAllowedError"
            ? "The browser did not allow the camera. Allow it in the address bar, then try again."
            : name === "NotFoundError"
              ? "No camera was found on this computer."
              : "The camera could not be started. Another program may be using it.",
        );
      }
    })();
    return () => {
      gone = true;
      stream?.getTracks().forEach((t) => t.stop());
    };
  }, []);
  return { video, ready };
}

export function Shoot({ width, onShot, onCancel }: { width: number; onShot: (photo: File) => void; onCancel: () => void }) {
  const [problem, setProblem] = useState("");
  const { video, ready } = useCamera(setProblem);
  return (
    <Finder width={width} video={video} title={problem || "Look straight at the camera"} bad={!!problem}>
      <button
        type="button"
        className="btn solid"
        disabled={!ready}
        onClick={async () => {
          try {
            onShot(new File([await grab(video.current!, 1280, 0.94)], "camera.jpg", { type: "image/jpeg" }));
          } catch (e) {
            setProblem(said(e));
          }
        }}
      >
        Take the photo
      </button>
      <button type="button" className="btn" onClick={onCancel}>
        Cancel
      </button>
    </Finder>
  );
}

export function Live({ width, caseId, onPassed, onCancel }: { width: number; caseId: string; onPassed: () => void; onCancel: () => void }) {
  const api = useBackend();
  const [problem, setProblem] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [seen, setSeen] = useState<LiveProgress | null>(null);
  const { video, ready } = useCamera(setProblem);
  const passed = useRef(onPassed);
  passed.current = onPassed;

  useEffect(() => {
    if (!ready) return;
    let gone = false;
    (async () => {
      try {
        setSeen(await api.startLive(caseId));
        while (!gone) {
          const started = performance.now();
          const next = await api.frame(caseId, await grab(video.current!, 640, 0.85));
          if (gone) return;
          setSeen(next);
          if (next.state === "passed") {
            await wait(900);
            if (!gone) passed.current();
            return;
          }
          if (next.state === "failed") return;
          await wait(Math.max(0, FRAME_EVERY - (performance.now() - started)));
        }
      } catch (e) {
        if (!gone) setProblem(said(e));
      }
    })();
    return () => {
      gone = true;
    };
  }, [ready, attempt, api, caseId, video]);

  const state = seen?.state ?? "centre";
  const title = problem || (state === "passed" ? "It’s you." : state === "failed" ? seen!.hint : seen?.ask ? ASK[seen.ask] : seen?.done ? "Now back to the middle" : "Look straight at the camera");
  const turned = !seen?.ask ? 0 : { left: seen.yaw, right: -seen.yaw, up: seen.nod, down: -seen.nod }[seen.ask];
  return (
    <Finder
      width={width}
      video={video}
      face={seen?.face}
      title={title}
      bad={!!problem || state === "failed"}
      hint={!problem && state !== "failed" ? seen?.hint : ""}
      ask={state === "turn" ? seen!.ask : ""}
      turned={turned}
      steps={{ done: state === "passed" ? (seen?.total ?? 4) : (seen?.done ?? 0), total: seen?.total ?? 4 }}
    >
      {(problem || state === "failed") && (
        <button type="button" className="btn solid" onClick={() => (setProblem(""), setSeen(null), setAttempt((n) => n + 1))} disabled={!ready}>
          Try again
        </button>
      )}
      <button type="button" className="btn" onClick={onCancel}>
        Cancel
      </button>
    </Finder>
  );
}

interface FinderProps {
  width: number;
  video: React.RefObject<HTMLVideoElement | null>;
  face?: FaceMarks | null;
  title: string;
  hint?: string;
  bad?: boolean;
  ask?: LiveProgress["ask"];
  turned?: number;
  steps?: { done: number; total: number };
  children: React.ReactNode;
}

function Finder({ width, video, face, title, hint, bad, ask, turned = 0, steps, children }: FinderProps) {
  const w = width;
  const h = Math.round(width * 0.75);
  return (
    <section className="finder" aria-label="Camera" style={{ width: w + 28 }}>
      <div className="glass" style={{ width: w, height: h }}>
        <video ref={video} muted playsInline autoPlay />
        {face ? <Marks face={mirrored(face)} view={{ x: 0, y: 0, w, h }} w={w} h={h} live /> : <span className="oval" aria-hidden="true" />}
        {ask && (
          <svg className={`arrow ${ask}`} viewBox="0 0 100 100" aria-hidden="true" style={{ transform: `rotate(${TILT[ask]}deg)` }}>
            <clipPath id="turned">
              <rect x="0" y={92 - 84 * Math.min(1, Math.max(0, turned))} width="100" height="100" />
            </clipPath>
            <path d="M50 8 90 52H66V92H34V52H10Z" />
            <path className="full" d="M50 8 90 52H66V92H34V52H10Z" clipPath="url(#turned)" />
          </svg>
        )}
      </div>
      <div className="under">
        <p className={bad ? "order bad" : "order"} role="status">
          {title}
        </p>
        {steps && (
          <ol className="steps" aria-label={`${steps.done} of ${steps.total} turns done`}>
            {Array.from({ length: steps.total }, (_, i) => (
              <li key={i} className={i < steps.done ? "done" : ""} />
            ))}
          </ol>
        )}
        {hint && hint !== title && <p className="hint">{hint}</p>}
        <div className="do">{children}</div>
      </div>
    </section>
  );
}
