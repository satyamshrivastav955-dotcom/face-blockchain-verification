import type { CSSProperties } from "react";
import type { Exhibit } from "../api";
import { score } from "../words";
import { hang, jitter, pinOf, printSize, type Point } from "./layout";

export interface Lying {
  exhibit: Exhibit;
  at: Point;
  size: number;
  turn: number;
  index: number;
}

/** Red string from the face on file to every photograph it is in. It runs under the photographs it does not touch. */
export function Strings({ from, tied, all, onOpen }: { from: Point; tied: Lying[]; all: Lying[]; onOpen: (key: string) => void }) {
  const ropes = tied.map((p) => ({ ...p, ...hang(from, pinOf(p.at, p.size, p.turn)) }));
  return (
    <>
      <svg className="strings" aria-hidden="true">
        {ropes.map(({ exhibit, cord, shade }) => (
          <g key={exhibit.key} className={exhibit.standing === "possible" ? "maybe" : ""} mask={`url(#under-${exhibit.key})`}>
            <mask id={`under-${exhibit.key}`} maskUnits="userSpaceOnUse" x="0" y="0" width="9999" height="9999">
              <rect width="9999" height="9999" fill="#fff" />
              {all
                .filter((q) => q.exhibit.key !== exhibit.key)
                .map((q) => {
                  const { w, h } = printSize(q.size);
                  return <rect key={q.exhibit.key} x={q.at.x} y={q.at.y} width={w} height={h} transform={`rotate(${q.turn} ${q.at.x + w / 2} ${q.at.y + h / 2})`} fill="#000" />;
                })}
            </mask>
            <path className="shade" d={shade} />
            <path className="cord" d={cord} pathLength={1} />
            <path className="twist" d={cord} />
          </g>
        ))}
      </svg>
      {ropes.map(({ exhibit: e, tag, index, size }) => (
        <button
          key={e.key}
          type="button"
          className={e.standing === "possible" ? "tag maybe" : "tag"}
          style={{ left: tag.x, top: tag.y, "--turn": `${jitter(index, 5) * 7}deg` } as CSSProperties}
          aria-label={`Compare ${e.name} with the photo on file`}
          onClick={() => onOpen(e.key)}
        >
          {e.face && e.standing !== "none" ? `${score(e.score)}${e.standing === "possible" ? " ?" : ""}` : size < 150 ? "copy" : "same photo"}
        </button>
      ))}
    </>
  );
}
