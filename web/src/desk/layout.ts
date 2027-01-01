// Where things lie on the desk. Plain geometry: no DOM, so it can be tested on its own.

export interface Point {
  x: number;
  y: number;
}
export interface Box extends Point {
  w: number;
  h: number;
}

export const NARROW = 860; // below this width the desk is a page: photographs flow, no string
const EDGE = 9;
const CAPTION = 34;
const RATIO = 1.02;

/** The print around a picture of this width: a white edge, and room for a caption under it. */
export const printSize = (size: number) => ({ w: size + 2 * EDGE, h: size * RATIO + EDGE + CAPTION });
export const pictureSize = (size: number) => ({ w: size, h: size * RATIO });

/** A number from -1 to 1 that looks random and never changes for the same photograph. */
export function jitter(i: number, salt: number): number {
  const v = Math.sin((i + 1) * 127.1 + salt * 311.7) * 43758.5453;
  return (v - Math.floor(v)) * 2 - 1;
}
export const turnOf = (i: number) => jitter(i, 3) * 5;

/** Top-left corners for *n* prints in *field*, as large as they fit, laid by hand rather than by ruler. */
export function spread(n: number, field: Box, { largest = 232, smallest = 64 } = {}): { size: number; at: Point[] } {
  if (n < 1) return { size: largest, at: [] };
  let columns = 1;
  let size = 0;
  for (let c = 1; c <= n; c++) {
    const fits = Math.min(field.w / c - 34, (field.h / Math.ceil(n / c) - 78) / RATIO, largest);
    if (fits > size) {
      size = fits;
      columns = c;
    }
  }
  size = Math.max(size, smallest);
  const { w, h } = printSize(size);
  const rows = Math.ceil(n / columns);
  const cell = { w: field.w / columns, h: field.h / rows };
  const at: Point[] = [];
  for (let i = 0; i < n; i++) {
    const row = Math.floor(i / columns);
    const inRow = row === rows - 1 ? n - row * columns : columns;
    const middle = { x: field.x + ((i % columns) + 0.5 + (columns - inRow) / 2) * cell.w, y: field.y + (row + 0.5) * cell.h };
    at.push({
      x: middle.x - w / 2 + jitter(i, 1) * Math.max(0, Math.min(18, (cell.w - w) / 3)),
      y: middle.y - h / 2 + jitter(i, 2) * Math.max(0, Math.min(18, (cell.h - h) / 3)),
    });
  }
  return { size, at };
}

/** On a narrow screen: the picture width at which two prints fit next to each other. */
export const twoAbreast = (width: number) => Math.max(96, Math.min(210, (width - 48) / 2 - 2 * EDGE));

/** The pin at the top of a print that lies at *at*, turned by *degrees* around its middle. */
export function pinOf(at: Point, size: number, degrees: number): Point {
  const { w, h } = printSize(size);
  const a = (degrees * Math.PI) / 180;
  return { x: at.x + w / 2 + Math.sin(a) * (h / 2), y: at.y + h / 2 - Math.cos(a) * (h / 2) };
}

/** A string that hangs a little between two pins, its shadow, and where its tag sits. */
export function hang(from: Point, to: Point): { cord: string; shade: string; tag: Point } {
  const length = Math.hypot(to.x - from.x, to.y - from.y);
  const middle = { x: (from.x + to.x) / 2, y: (from.y + to.y) / 2 + 2 * (16 + length * 0.045) };
  const t = length > 0 ? Math.max(0.5, 1 - 82 / length) : 0.5; // close to its own photograph
  const u = 1 - t;
  const f = (v: number) => v.toFixed(1);
  return {
    cord: `M${f(from.x)} ${f(from.y)}Q${f(middle.x)} ${f(middle.y)} ${f(to.x)} ${f(to.y)}`,
    shade: `M${f(from.x)} ${f(from.y + 3)}Q${f(middle.x + 5)} ${f(middle.y + 16)} ${f(to.x)} ${f(to.y + 3)}`,
    tag: { x: u * u * from.x + 2 * u * t * middle.x + t * t * to.x, y: u * u * from.y + 2 * u * t * middle.y + t * t * to.y },
  };
}

/**
 * How a whole photograph lies behind a window of this size: it always fills the window, and when there is a face
 * the face is in view and at least *share* of the window's height, as far as the picture allows.
 */
export function frame(window: { w: number; h: number }, photo: readonly [number, number], box?: readonly number[], share = 0.3): Box {
  const cover = Math.max(window.w / photo[0], window.h / photo[1]);
  if (!box) {
    const w = photo[0] * cover;
    const h = photo[1] * cover;
    return { x: (window.w - w) / 2, y: (window.h - h) / 2, w, h };
  }
  const [bx, by, bw, bh] = box;
  const wanted = Math.min((window.h * share) / (bh * photo[1]), (window.w * share * 1.1) / (bw * photo[0]));
  const scale = Math.max(cover, Math.min(wanted, cover * 4));
  const w = photo[0] * scale;
  const h = photo[1] * scale;
  const hold = (v: number, least: number) => Math.min(0, Math.max(least, v));
  return { x: hold(window.w / 2 - (bx + bw / 2) * w, window.w - w), y: hold(window.h / 2 - (by + bh / 2) * h, window.h - h), w, h };
}
