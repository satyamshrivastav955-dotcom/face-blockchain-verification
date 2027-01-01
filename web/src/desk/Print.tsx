import { useRef, type CSSProperties, type PointerEvent } from "react";
import type { Exhibit, FaceMarks } from "../api";
import { score } from "../words";
import { Wax } from "../bits";
import { frame, pictureSize, type Box, type Point } from "./layout";

/** Red pencil: the five points every face is lined up on, and the corners of its box. */
export function Marks({ face, view, w, h, live = false }: { face: FaceMarks; view: Box; w: number; h: number; live?: boolean }) {
  const at = ([x, y]: readonly number[]) => [view.x + x * view.w, view.y + y * view.h];
  const [left, right, nose, mouthLeft, mouthRight] = face.points.map(at);
  const line = (...points: number[][]) => `M${points.map((p) => p.map((v) => v.toFixed(1)).join(" ")).join("L")}`;
  const [bx, by] = at(face.box);
  const bw = face.box[2] * view.w;
  const bh = face.box[3] * view.h;
  const c = Math.min(bw, bh) * 0.2;
  const corners = `M${bx} ${by + c}V${by}H${bx + c}M${bx + bw - c} ${by}H${bx + bw}V${by + c}M${bx + bw} ${by + bh - c}V${by + bh}H${bx + bw - c}M${bx + c} ${by + bh}H${bx}V${by + bh - c}`;
  const strokes: [string, number][] = [
    [line(left, right), 0],
    [line(left, nose, right), 0.12],
    [line(nose, mouthLeft), 0.24],
    [line(nose, mouthRight), 0.24],
    [line(mouthLeft, mouthRight), 0.34],
    [corners, 0.4],
  ];
  return (
    <svg className={live ? "marks live" : "marks"} viewBox={`0 0 ${w} ${h}`} aria-hidden="true">
      {strokes.map(([d, delay], i) => (
        <path key={i} d={d} pathLength={1} style={{ animationDelay: `${delay}s` }} />
      ))}
      {[left, right, nose, mouthLeft, mouthRight].map(([x, y], i) => (
        <circle key={i} cx={x} cy={y} r={2.6} />
      ))}
    </svg>
  );
}

const STAMPS = { different_face: "SOMEONE ELSE", other_photo: "A DIFFERENT PHOTO", no_face: "NO FACE HERE", failed: "COULD NOT OPEN" } as const;

interface Props {
  exhibit: Exhibit;
  src: string;
  size: number;
  at: Point;
  turn: number;
  /** 0: laid down. 1: the face is marked. 2: the answer is in. */
  phase: number;
  piled: boolean;
  fixed: boolean;
  order: number;
  hash: string;
  /** What a "no" is stamped as. */
  refused: string;
  onOpen: () => void;
  onMove: (to: Point) => void;
}

export function Print({ exhibit: e, src, size, at, turn, phase, piled, fixed, order, hash, refused, onOpen, onMove }: Props) {
  const grip = useRef<{ dx: number; dy: number; x: number; y: number } | null>(null);
  const dragged = useRef(false);
  const node = useRef<HTMLButtonElement>(null);
  const window = pictureSize(size);
  const view = frame(window, e.size, e.face?.box);
  const same = phase === 2 && (e.outcome === "same_face" || e.outcome === "same_photo");
  const stamp = phase < 2 ? "" : e.answer === "not_me" ? refused : same ? "" : STAMPS[e.outcome as keyof typeof STAMPS];

  const down = (ev: PointerEvent) => {
    if (ev.button || fixed) return;
    grip.current = { dx: ev.clientX - at.x, dy: ev.clientY - at.y, x: ev.clientX, y: ev.clientY };
    dragged.current = false;
    node.current?.setPointerCapture(ev.pointerId);
  };
  const move = (ev: PointerEvent) => {
    const g = grip.current;
    if (!g || (!dragged.current && Math.hypot(ev.clientX - g.x, ev.clientY - g.y) < 5)) return;
    dragged.current = true;
    node.current?.classList.add("held");
    onMove({ x: ev.clientX - g.dx, y: ev.clientY - g.dy });
  };
  const drop = () => {
    grip.current = null;
    node.current?.classList.remove("held");
  };

  const label = phase < 2 ? `${e.name}, being examined` : `${e.name}: ${stamp ? stamp.toLowerCase() : e.outcome === "same_photo" ? "same photo" : `same face, score ${score(e.score)}`}`;
  return (
    <button
      ref={node}
      type="button"
      className={["photo", same && e.answer !== "not_me" ? "yes" : phase === 2 ? "no" : "", piled ? "piled" : ""].join(" ")}
      style={{ left: at.x, top: at.y, zIndex: piled ? 10 : 12, "--turn": `${turn}deg`, "--order": order } as CSSProperties}
      aria-label={label}
      data-score={!same ? undefined : e.outcome === "same_photo" ? "copy" : score(e.score)}
      onPointerDown={down}
      onPointerMove={move}
      onPointerUp={drop}
      onPointerCancel={drop}
      onClick={() => {
        if (!dragged.current && phase === 2) onOpen();
        dragged.current = false;
      }}
    >
      {same && e.answer !== "not_me" && <span className="pin" />}
      <span className="pic" style={{ width: window.w, height: window.h }}>
        {e.outcome === "failed" ? (
          <span className="blank">{e.domain || e.name}</span>
        ) : (
          <img src={src} alt="" draggable={false} style={{ left: view.x, top: view.y, width: view.w, height: view.h }} />
        )}
        {phase >= 1 && e.face && <Marks face={e.face} view={view} w={window.w} h={window.h} />}
        {stamp && <span className={e.outcome === "different_face" || e.answer === "not_me" ? "stamp" : "stamp grey"}>{stamp}</span>}
        {e.record_id && <Wax hash={hash} size={58} />}
      </span>
      <span className="cap" style={{ width: window.w }}>
        {e.domain && e.domain !== "example.com" ? e.domain : e.name}
      </span>
    </button>
  );
}
