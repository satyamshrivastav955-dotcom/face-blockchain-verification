// The website: the desk of the real program, playing a recording, with the story in plain HTML below it.

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "../App";
import { BackendContext, calm, Fallen } from "../bits";
import { drawPrints } from "../desk/faceprint";
import { hang } from "../desk/layout";
import { score } from "../words";
import { recordedBackend, type Recording } from "./recorded";

const FOLDER = "example";
const fetched = async (): Promise<Recording> => {
  const answer = await fetch(`${FOLDER}/recording.json`);
  if (!answer.ok) throw new Error("The recording could not be loaded. Reload the page to try again.");
  return answer.json();
};
let once: Promise<Recording> | null = null;
const load = () => (once ??= fetched());
const backend = recordedBackend(load, FOLDER);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Fallen>
      <BackendContext value={backend}>
        <App />
      </BackendContext>
    </Fallen>
  </StrictMode>,
);

// Two faceprints, drawn from the recording when they come into view.
const seen = new IntersectionObserver((entries) => {
  for (const { isIntersecting, target } of entries) {
    if (!isIntersecting) continue;
    seen.unobserve(target);
    const canvas = target as HTMLCanvasElement;
    void load().then(({ subject, view, comparisons }) => {
      const faces = view.exhibits.filter((e) => comparisons[e.key]);
      // Another photo of her, in the hardest form the example has, and the only other person in it.
      const other = canvas.dataset.other === "same" ? faces.filter((e) => e.outcome === "same_face").sort((a, b) => a.score - b.score)[0] : faces.find((e) => e.outcome === "different_face");
      if (!other) return;
      canvas.nextElementSibling!.querySelector("b")!.textContent = score(other.score);
      drawPrints(canvas, subject.print, comparisons[other.key].print, calm);
    }, () => undefined);
  }
}, { rootMargin: "80px" });
document.querySelectorAll("canvas[data-other]").forEach((c) => seen.observe(c));

// String from sheet to sheet: across the top of two that lie side by side, and down to the next pair. Without this script the pages simply lie there.
const story = document.querySelector<HTMLElement>(".story")!;
const TIED = [[".how", ".drawn"], [".drawn .low", ".numbers"], [".numbers", ".copies"], [".numbers .low", ".chain"], [".chain", ".limits"], [".limits .low", ".run"]];
const NS = "http://www.w3.org/2000/svg";
const strings = document.createElementNS(NS, "svg");
strings.setAttribute("class", "strings");
strings.setAttribute("aria-hidden", "true");
story.append(strings);
function tie() {
  const from = story.getBoundingClientRect();
  const at = (place: string) => {
    const box = story.querySelector(place.endsWith(".low") ? place : `${place} .pin:not(.low)`)!.getBoundingClientRect();
    return { x: box.left - from.left + box.width / 2, y: box.top - from.top + box.height / 2 };
  };
  strings.replaceChildren();
  for (const [a, b] of TIED) {
    const { cord, shade } = hang(at(a), at(b));
    for (const [name, d] of [["shade", shade], ["cord", cord], ["twist", cord]]) {
      const path = document.createElementNS(NS, "path");
      path.setAttribute("class", name);
      path.setAttribute("d", d);
      strings.append(path);
    }
  }
}
new ResizeObserver(tie).observe(story);
