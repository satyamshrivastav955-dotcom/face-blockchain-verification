import { isZip, readProofZip } from "../proof-zip";
import { WAX, waxPaths } from "../wax";
import { explorerFetcher, verifyRecord, type Report } from "./core";

const EXPLORERS = ["https://blockstream.info/api", "https://mempool.space/api"];
const MAX_RECORD = 5 * 1024 * 1024;
const MAX_FILE = 200 * 1024 * 1024;

type Tone = "good" | "wait" | "bad" | "quiet";

const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const input = $<HTMLInputElement>("files");
const pin = $<HTMLInputElement>("pin");
const resultEl = $("result");
const problemEl = $("problem");

let record: { name: string; text: string } | null = null;
let image: { name: string; bytes: Uint8Array } | null = null;
let page: { name: string; bytes: Uint8Array } | null = null;
let turn = 0;
let requests = 0;

function el<K extends keyof HTMLElementTagNameMap>(tag: K, cls?: string, text?: string): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}
const NS = "http://www.w3.org/2000/svg";
function shape(parent: Element, tag: string, attributes: Record<string, string | number>): SVGElement {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attributes)) e.setAttribute(k, String(v));
  parent.append(e);
  return e;
}
/** The record's hash in wax. When something does not fit, the seal is in two pieces. */
function wax(hash: string, broken: boolean): SVGSVGElement {
  const svg = document.createElementNS(NS, "svg");
  for (const [k, v] of Object.entries({ class: "wax", width: "132", height: "132", viewBox: "0 0 100 100", "aria-hidden": "true" })) svg.setAttribute(k, v);
  const { edge, marks } = waxPaths(hash);
  const crack = "44,-10 54,18 43,33 57,47 46,62 58,78 49,110";
  const halves = broken ? [["left", `-10,-10 ${crack} -10,110`], ["right", `110,-10 ${crack} 110,110`]] : [["", ""]];
  for (const [side, outline] of halves) {
    const g = shape(svg, "g", { class: side ? `half ${side}` : "whole" });
    if (side) {
      shape(shape(g, "clipPath", { id: `half-${side}` }), "polygon", { points: outline });
    }
    const wax = shape(g, "g", side ? { "clip-path": `url(#half-${side})` } : {});
    shape(wax, "path", { d: edge, fill: WAX.rim, stroke: WAX.rim, "stroke-width": 4, "stroke-linejoin": "round" });
    shape(wax, "circle", { cx: 50, cy: 50, r: 34, fill: WAX.face, stroke: WAX.groove, "stroke-width": 2.5 });
    shape(wax, "path", { d: WAX.shineAt, fill: "none", stroke: WAX.shine, "stroke-width": 3, "stroke-linecap": "round", opacity: 0.7 });
    shape(wax, "path", { d: marks, stroke: WAX.mark, "stroke-width": 1.5 });
  }
  return svg;
}
function problem(text: string) {
  problemEl.textContent = text;
  problemEl.hidden = !text;
}

// Every network request this page makes is shown to the user. The wrapper logs and delegates;
// the CSP is what actually forbids anything else.
const loggedFetch: typeof fetch = async (target, init) => {
  const url = String(target instanceof Request ? target.url : target);
  $("netlog").append(el("li", undefined, `GET ${url}`));
  $("netcount").textContent = `${++requests} ${requests === 1 ? "request" : "requests"}`;
  return fetch(target, { ...init, method: "GET", credentials: "omit", referrerPolicy: "no-referrer" });
};

async function take(files: File[]) {
  problem("");
  try {
    let nextRecord = null as typeof record;
    let nextImage = null as typeof image;
    let nextPage = null as typeof page;
    for (const f of files) {
      if (f.size > MAX_FILE) throw new Error(`“${f.name}” is larger than this page can check (200 MB).`);
      const bytes = new Uint8Array(await f.arrayBuffer());
      if (isZip(bytes)) {
        const proof = await readProofZip(bytes);
        nextRecord = { name: `record.json from ${f.name}`, text: new TextDecoder().decode(proof.record) };
        if (proof.image) nextImage = { name: proof.image.name, bytes: proof.image.data };
        if (proof.pageCopy) nextPage = { name: proof.pageCopy.name, bytes: proof.pageCopy.data };
      } else if (/\.json$/i.test(f.name) || f.type === "application/json") {
        if (f.size > MAX_RECORD) throw new Error(`“${f.name}” is too large to be a record.`);
        nextRecord = { name: f.name, text: new TextDecoder().decode(bytes) };
      } else if (/\.warc(\.gz)?$/i.test(f.name)) {
        nextPage = { name: f.name, bytes };
      } else {
        nextImage = { name: f.name, bytes };
      }
    }
    // A new record belongs with the files it came with, not with those checked before.
    if (nextRecord && record) image = page = null;
    if (nextRecord) record = nextRecord;
    if (nextImage) image = nextImage;
    if (nextPage) page = nextPage;
  } catch (e) {
    return problem((e as Error).message);
  }
  await run();
}

function showChosen() {
  const list = $("chosen");
  list.replaceChildren();
  const add = (label: string, name: string, remove: () => void) => {
    const li = el("li");
    const text = el("span", "grow");
    text.append(el("span", "clip", name), el("small", undefined, label));
    const button = el("button", "link", "Remove");
    button.type = "button";
    button.setAttribute("aria-label", `Remove ${name}`);
    button.addEventListener("click", () => {
      remove();
      void run();
    });
    li.append(text, button);
    list.append(li);
  };
  if (record) add("Record", record.name, () => (record = null));
  if (page) add("Saved page", page.name, () => (page = null));
  if (image) add("Image", image.name, () => (image = null));
}

const day = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "UTC" });
const utc = (iso: string) => (Number.isNaN(Date.parse(iso)) ? iso : `${day.format(Date.parse(iso))} UTC`);
const sentence = (s: string) => (s ? s.charAt(0).toUpperCase() + s.slice(1).replace(/([^.])$/, "$1.") : "");

function headline(r: Report): [Tone, string] {
  const c = r.checks;
  if (c.local_integrity.status === "fail") return ["bad", c.local_integrity.detail.includes("modified") ? "This record was changed after it was sealed." : "This is not a FaceProof record this page can read."];
  if (c.image_binding.status === "fail") return ["bad", "This is not the file the record describes."];
  if (c.page_copy?.status === "fail") return ["bad", "The saved page was changed, or belongs to another record."];
  if (c.page_copy?.status === "error") return ["wait", "This record does not describe a saved page."];
  if (c.signature.status === "fail") return ["bad", pin.value.trim() ? "This record was not signed by the key you expected." : "The signature on this record is not valid."];
  const found = !!c.page_copy;
  const bound = found ? c.page_copy.status === "pass" : c.image_binding.status === "pass";
  const file = found ? (bound ? "and this is the saved page it describes" : "but no saved page was compared with it") : bound ? "and this is the exact file it describes" : "but no image was compared with it";
  if (r.verdict === "verified") return [bound ? "good" : "wait", `The record is genuine, ${file}.`];
  if (r.verdict === "failed") return ["bad", "The timestamp does not belong to this record."];
  if (r.verdict === "inconclusive") return ["wait", `The record is intact, ${file}. Its time could not be checked.`];
  return [bound ? "good" : "wait", `The record is intact, ${file}.`];
}

function facts(r: Report): [Tone, string, string][] {
  const c = r.checks;
  const out: [Tone, string, string][] = [];
  if (c.local_integrity.status !== "pass") return [[c.local_integrity.status === "fail" ? "bad" : "wait", "Record", sentence(c.local_integrity.detail)]];
  out.push(["good", "Unchanged since it was sealed", "The record’s contents still produce its original hash."]);
  if (c.page_copy?.status === "pass") out.push(["good", "The saved page is the same, byte for byte", "The page and its picture are exactly the ones this record was made from."]);
  else if (c.page_copy?.status === "fail") out.push(["bad", "A different saved page", "Its SHA-256 is not the one in the record. Something in the file was changed, or it was swapped."]);
  else if (c.page_copy) out.push(["quiet", "No saved page compared", "Add page.warc.gz from the proof file to confirm it is the one this record describes."]);
  if (c.image_binding.status === "pass") out.push(["good", "Same file, byte for byte", "The image has exactly the SHA-256 written in the record."]);
  else if (c.image_binding.status === "fail") out.push(["bad", "A different file", "Even re-saving, resizing or cropping an image makes it a different file."]);
  else if (!c.page_copy) out.push(["quiet", "No image compared", "Add the image to confirm it is the one this record describes."]);
  if (c.image_binding.status === "fail" || c.page_copy?.status === "fail" || c.page_copy?.status === "error") return out;
  if (c.signature.status === "pass") out.push(["good", "Signed", `By the key ${r.facts.key_id}. ${pin.value.trim() ? "It is the key you expected." : "The proof alone can’t tell you whose key that is."}`]);
  else if (c.signature.status === "skipped") out.push(["quiet", "Not signed", "Nothing here shows who made this record."]);
  else out.push([c.signature.status === "fail" ? "bad" : "wait", "Signature not accepted", sentence(c.signature.detail)]);
  if (c.signature.status === "fail") return out;
  const anchor = c.anchor;
  if (anchor.status === "pass") out.push(["good", `Existed by ${utc(r.facts.block_time)}`, `Its hash is in Bitcoin block ${Number(r.facts.bitcoin_block).toLocaleString("en-GB")}. It cannot have been made after that.`]);
  else if (anchor.detail.startsWith("PENDING")) out.push(["wait", "Not in a Bitcoin block yet", "It was submitted, but this copy of the proof was made before a block contained it. Ask the sender for a newer copy."]);
  else if (r.verdict === "not_anchored") out.push(["quiet", "No timestamp", "Nothing here shows when this record existed."]);
  else out.push([anchor.status === "fail" ? "bad" : "wait", anchor.status === "fail" ? "Timestamp does not match" : "Time could not be checked", sentence(anchor.detail)]);
  return out;
}

type Fact = [label: string, value: unknown, code?: boolean];
const when = (value: unknown) => value && utc(String(value));
const round = (value: unknown) => Number(value).toFixed(2);

function claims(r: Report, parsed: any): Fact[] {
  const p = parsed.payload ?? {};
  const hash: Fact = ["Record hash", r.facts.recomputed_hash?.replace(/^0x/, ""), true];
  const key: Fact = ["Public key", parsed.signature?.public_key, true];
  if (!p.page_copy)
    return [["Author, as they typed it", p.author], ["Note", p.note], ["Found at", p.match?.matched_url], ["Sealed, by the maker’s clock", when(p.created_at)], ["Image SHA-256", p.source_image?.sha256, true], hash, key];
  const rule = p.match?.decision;
  const witness = p.page_copy.independent_copy;
  return [
    ["Page", p.match?.matched_url],
    ["Its title", p.page_copy.title],
    ["Copied on, by the maker’s clock", when(p.page_copy.captured_at)],
    ["Copied by", witness?.state === "saved" ? `The person who made this record, and the Internet Archive: ${witness.url}` : "The person who made this record. There is no second, independent copy."],
    ["If the page is missing", p.page_copy.state === "failed" && `Only the picture was saved: ${p.page_copy.problem}`],
    ["Picture measured", p.match?.matched_image_url],
    ["Face score", rule && `${round(p.match.face_similarity)}. With ${rule.faces_compared} faces compared, a strong match starts at ${round(rule.strong_line)}.`],
    ["The person on file says", p.subject?.says],
    ["Camera check of that person", p.subject?.live_check],
    hash,
    key,
  ];
}

function show(r: Report, parsed: any) {
  resultEl.replaceChildren();
  resultEl.hidden = false;
  resultEl.dataset.verdict = r.verdict;
  const [tone, text] = headline(r);
  const intact = r.checks.local_integrity.status === "pass";
  if (intact && parsed.payload?.test_mode) resultEl.append(el("p", "testnote", "Made from the built-in example or with test parts. It proves nothing about a real page."));
  const top = el("div", `verdict ${tone}`);
  top.append(wax(r.facts.recomputed_hash ?? "", tone === "bad"), el("h2", undefined, text));
  const list = el("ul", "facts");
  for (const [t, title, detail] of facts(r)) {
    const li = el("li", t);
    li.append(el("strong", undefined, title), el("p", undefined, detail));
    list.append(li);
  }
  resultEl.append(top, list);

  // What the record claims is only worth showing once its hash holds.
  if (!intact) return;
  const dl = el("dl", "details");
  for (const [label, value, code] of claims(r, parsed)) {
    if (!value) continue;
    const row = el("div");
    const dd = el("dd");
    dd.append(code ? el("code", undefined, String(value)) : document.createTextNode(String(value)));
    row.append(el("dt", undefined, label), dd);
    dl.append(row);
  }
  resultEl.append(el("h3", undefined, "What the record says"), dl);
}

async function run() {
  const mine = ++turn;
  showChosen();
  resultEl.hidden = true;
  problem("");
  if (!record) return problem(image || page ? "Now add the proof ZIP or the record (.json) that came with this file." : "");
  const key = pin.value.trim();
  if (key && !/^[0-9a-fA-F]{64}$/.test(key)) return problem("A public key is 64 characters, using only 0-9 and a-f.");
  let parsed: unknown;
  try {
    parsed = JSON.parse(record.text);
  } catch {
    return problem(`“${record.name}” is not a FaceProof record.`);
  }
  const report = await verifyRecord(parsed, { image: image?.bytes ?? null, pageCopy: page?.bytes ?? null, trustedKeys: key ? [key] : [], fetchHeader: explorerFetcher(EXPLORERS, loggedFetch) });
  if (mine === turn) show(report, parsed);
}

$("choose").addEventListener("click", () => input.click());
input.addEventListener("change", () => {
  const files = [...(input.files ?? [])];
  input.value = "";
  if (files.length) void take(files);
});
pin.addEventListener("input", () => record && void run());
const drop = $("drop");
let depth = 0;
addEventListener("dragenter", () => drop.classList.toggle("over", ++depth > 0));
addEventListener("dragleave", () => drop.classList.toggle("over", --depth > 0));
addEventListener("dragover", (e) => e.preventDefault());
addEventListener("drop", (e) => {
  e.preventDefault();
  depth = 0;
  drop.classList.remove("over");
  const files = [...(e.dataTransfer?.files ?? [])];
  if (files.length) void take(files);
});

if (!crypto?.subtle) problem("This page needs HTTPS (or localhost) to check hashes and signatures.");
