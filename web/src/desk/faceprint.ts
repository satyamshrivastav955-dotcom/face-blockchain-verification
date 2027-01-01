// The faceprint: 32 rings, five-fold, drawn from every number the engine read from a face (src/cases/faceprint.py).
// Two of them on top of each other show how alike two faces measured: the red between the lines is the difference.

const STEPS = 420;

export function ring(weights: number[], radius: number, gap: number): [number, number][] {
  const out: [number, number][] = [];
  for (let i = 0; i <= STEPS; i++) {
    const t = (i / STEPS) * Math.PI * 2;
    let v = 0;
    for (let k = 0; k < 8; k++) {
      const a = (k + 1) * 5 * t;
      v += weights[2 * k] * Math.cos(a) + weights[2 * k + 1] * Math.sin(a);
    }
    const r = radius + v * gap * 13;
    out.push([r * Math.cos(t), r * Math.sin(t)]);
  }
  return out;
}

/** Draws one or two prints ring by ring. Returns a function that stops the drawing. */
export function drawPrints(canvas: HTMLCanvasElement, first: number[][], second: number[][] | null, atOnce: boolean): () => void {
  const width = canvas.clientWidth;
  const dpr = Math.min(3, devicePixelRatio || 1);
  const g = canvas.getContext("2d");
  if (!g || !width) return () => undefined;
  canvas.width = canvas.height = width * dpr;
  g.setTransform(dpr, 0, 0, dpr, (width * dpr) / 2, (width * dpr) / 2);
  const outer = width / 2 - 34;
  const inner = outer * 0.2;
  const gap = (outer - inner) / (first.length - 1);
  const trace = (points: [number, number][]) => {
    points.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y)));
    g.closePath();
  };
  let n = 0;
  let next = 0;
  const step = () => {
    for (let q = 0; q < (atOnce ? first.length : 2) && n < first.length; q++, n++) {
      const a = ring(first[n], inner + n * gap, gap);
      const b = second && ring(second[n], inner + n * gap, gap);
      g.globalCompositeOperation = "multiply";
      if (b) {
        g.beginPath();
        trace(a);
        trace(b);
        g.fillStyle = "rgba(196,40,27,.3)";
        g.fill("evenodd");
      }
      g.lineWidth = 0.85;
      for (const [line, colour] of [[a, "#24364f"], [b, "#a02a1e"]] as const) {
        if (!line) continue;
        g.strokeStyle = colour;
        g.beginPath();
        trace(line);
        g.stroke();
      }
    }
    if (n < first.length) next = requestAnimationFrame(step);
  };
  step();
  return () => cancelAnimationFrame(next);
}
