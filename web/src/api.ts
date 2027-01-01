// What the pages need from the program behind them. Shapes mirror src/web/case_api.py and library_api.py.
// There are two implementations: `http` below, and the recorded example on the website (recorded.ts).

export type Outcome = "same_face" | "same_photo" | "different_face" | "other_photo" | "no_face" | "failed";
export type Standing = "strong" | "possible" | "none";
/** Yes and no, whatever the question was: "me" also stands for "the same photo" and "that is the famous person". */
export type Answer = "" | "me" | "not_me";
/** What a search looks for: copies of the photo, every photo of a famous person, or every photo of the person here. */
export type Aim = "photo" | "famous" | "me";

export interface FaceMarks {
  box: [number, number, number, number];
  points: [number, number][];
}
export interface Exhibit {
  key: string;
  name: string;
  origin: "yours" | "web";
  outcome: Outcome;
  standing: Standing;
  score: number;
  /** The chance that any of the faces compared belongs to a stranger who scores this high. */
  chance: number | null;
  faces: number;
  size: [number, number];
  face: FaceMarks | null;
  same_photo: boolean;
  /** Matches with the same number show the same picture, as far as the face tells. 0: not a match. */
  picture: number;
  page_url: string;
  domain: string;
  platform: string;
  problem: string;
  answer: Answer;
  record_id: string;
}
export interface SearchState {
  aim: Aim;
  state: "waiting" | "sending" | "checking" | "done" | "failed";
  message: string;
  provider: string;
  total: number;
  checked: number;
}
export interface CaseView {
  id: string;
  name: string;
  example: boolean;
  live_ok: boolean;
  person: { name: string; description: string; article: string } | null;
  lines: { possible: number; strong: number; faces: number; extrapolated: boolean };
  search: SearchState | null;
  exhibits: Exhibit[];
}
export interface Subject extends CaseView {
  others: number;
  ambiguous: boolean;
  face: FaceMarks;
  print: number[][];
  crop: string;
  engine: { name: string; commercial_use: boolean; device: string };
}
export interface LiveProgress {
  state: "centre" | "turn" | "passed" | "failed";
  ask: "" | "left" | "right" | "up" | "down";
  done: number;
  total: number;
  hint: string;
  restarted: boolean;
  yaw: number;
  nod: number;
  face?: FaceMarks | null;
}
export interface Disclosure {
  provider: string;
  ready: boolean;
  problem: string;
  searches: number;
  items: { service: string; what_is_sent: string }[];
}

export type AnchorState = "none" | "pending" | "confirmed" | "failed";
export interface Row {
  id: string;
  kind: "image" | "finding";
  title: string;
  filename: string;
  sha256: string;
  width: number;
  height: number;
  bytes: number;
  note: string;
  record_hash: string;
  anchor_state: AnchorState;
  anchor_note: string;
  submitted_at: number | null;
  block_height: number | null;
  block_time: number | null;
  has_original: boolean;
  sealed_at: string;
  added_at: number;
  signer: { relation: "you" | "unknown" | "unsigned"; name: string; key_id: string };
  finding?: { page_url: string; domain: string; standing: Standing; score: string; same_photo: boolean; example: boolean; about: Aim };
}
export interface Detail extends Row {
  intact: boolean;
  signature_state: string;
  record: { payload: Payload };
}
export interface Payload {
  created_at?: string;
  match?: { matched_url: string; matched_image_url: string; decision?: { faces_compared: number; strong_line: string } };
  page_copy?: {
    state: "saved" | "failed";
    problem: string;
    title: string;
    captured_at: string;
    page_names_the_image: boolean;
    independent_copy?: { state: string; url?: string; problem?: string };
  };
  subject?: { live_check: string; says: string };
}
export interface Verified {
  verdict: string;
  anchor_state: string;
  checks: Record<string, { status: "pass" | "fail" | "error" | "skipped"; detail: string }>;
}
export interface Letter {
  subject: string;
  body: string;
  note: string;
  test_only: boolean;
  send_to: { name: string; url: string; email: string; why: string };
}
export type LetterKind = "impersonation" | "photo" | "face";
export interface Settings {
  preferences: { timestamp_new: boolean; signer_name: string };
  signer: { configured: boolean; key_id?: string; problem: string };
  library: { path: string; bytes: number; counts: { finding: number; image: number } };
}
export interface Health {
  version: string;
  packaged: boolean;
  can_quit: boolean;
  engines: { id: string; name: string; commercial_use: boolean; in_use: boolean }[];
  search: { provider: string; ready: Record<string, boolean> };
}

export interface Backend {
  /** True on the website, where the built-in example is played back and nothing can be uploaded. */
  recorded: boolean;
  health(): Promise<Health>;

  open(photo: File): Promise<Subject>;
  openExample(): Promise<Subject>;
  read(id: string): Promise<CaseView>;
  close(id: string): void;
  photo(id: string): string;
  preview(id: string, key: string): string;
  add(id: string, photo: File): Promise<{ key: string; case: CaseView }>;
  comparison(id: string, key: string): Promise<{ crop: string; print: number[][] }>;
  answer(id: string, key: string, answer: Answer): Promise<CaseView>;
  keep(id: string, key: string, ask: { timestamp: boolean; archive: boolean }): Promise<{ record_id: string; problem: string; case: CaseView }>;
  startLive(id: string): Promise<LiveProgress>;
  frame(id: string, frame: Blob): Promise<LiveProgress>;
  famous(id: string, name: string): Promise<CaseView>;
  disclosure(id: string, aim: Aim, everywhere: boolean): Promise<Disclosure>;
  search(id: string, aim: Aim, everywhere: boolean): Promise<CaseView>;
  /** Stop opening pages and go on with those that are there. */
  enough(id: string): Promise<CaseView>;
  /** The address of the list of links as a file, or nothing where there is no such file. */
  links(id: string): string;

  list(): Promise<Row[]>;
  record(id: string): Promise<Detail>;
  file(id: string, name: string): string;
  verify(id: string): Promise<Verified>;
  lock(id: string): Promise<Detail>;
  refresh(id: string): Promise<Detail>;
  remove(id: string): Promise<void>;
  putOnRecord(photo: File, ask: { sign: boolean; timestamp: boolean }): Promise<{ created: boolean; problem: string; record: Row }>;
  letter(id: string, kind: LetterKind, name: string, contact: string): Promise<Letter>;
  settings(): Promise<Settings>;
  saveSettings(values: Partial<Settings["preferences"]>): Promise<Settings>;
  createKey(): Promise<Settings>;
  saveSearchKey(key: string): Promise<{ ready: boolean }>;
  quit(): Promise<void>;
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

type Fields = Record<string, string | boolean | Blob>;
async function ask<T>(method: string, path: string, body?: Fields | object, json = false): Promise<T> {
  let sent: BodyInit | undefined;
  if (body && json) sent = JSON.stringify(body);
  else if (body) {
    const form = new FormData();
    for (const [k, v] of Object.entries(body as Fields)) form.append(k, v instanceof Blob ? v : String(v));
    sent = form;
  }
  let response: Response;
  try {
    response = await fetch(`/api${path}`, { method, body: sent, headers: json ? { "Content-Type": "application/json" } : undefined });
  } catch {
    throw new ApiError("FaceProof has stopped running. Start it again, then reload this page.", 0);
  }
  const answer = await response.json().catch(() => ({}));
  if (!response.ok) throw new ApiError(typeof answer.detail === "string" ? answer.detail : "That did not work. Try it once more.", response.status);
  return answer as T;
}
const get = <T>(path: string) => ask<T>("GET", path);
const post = <T>(path: string, body?: Fields) => ask<T>("POST", path, body);

export const http: Backend = {
  recorded: false,
  health: () => get("/health"),

  open: (photo) => post("/cases", { photo }),
  openExample: () => post("/cases/example"),
  read: (id) => get(`/cases/${id}`),
  // Also called while the page is closing, so the photographs do not outlive the tab.
  close: (id) => void fetch(`/api/cases/${id}`, { method: "DELETE", keepalive: true }).catch(() => undefined),
  photo: (id) => `/api/cases/${id}/photo`,
  preview: (id, key) => `/api/cases/${id}/photos/${key}/preview.jpg`,
  add: (id, photo) => post(`/cases/${id}/photos`, { photo }),
  comparison: (id, key) => get(`/cases/${id}/photos/${key}/comparison`),
  answer: (id, key, answer) => post(`/cases/${id}/photos/${key}/answer`, { answer }),
  keep: (id, key, wanted) => post(`/cases/${id}/photos/${key}/keep`, wanted),
  startLive: (id) => post(`/cases/${id}/live`),
  frame: (id, frame) => post(`/cases/${id}/live/frame`, { frame }),
  famous: (id, name) => post(`/cases/${id}/famous`, { name }),
  disclosure: (id, aim, everywhere) => get(`/cases/${id}/search/disclosure?${new URLSearchParams({ aim, everywhere: String(everywhere) })}`),
  // Only called from the button under the list of everything that will be sent.
  search: (id, aim, everywhere) => post(`/cases/${id}/search`, { aim, everywhere, may_search: true }),
  enough: (id) => post(`/cases/${id}/search/stop`),
  links: (id) => `/api/cases/${id}/links.csv`,

  list: async () => (await get<{ items: Row[] }>("/library")).items,
  record: (id) => get(`/library/${id}`),
  file: (id, name) => `/api/library/${id}/${name}`,
  verify: (id) => post(`/library/${id}/verify`),
  lock: (id) => post(`/library/${id}/timestamp`),
  refresh: (id) => post(`/library/${id}/refresh`),
  remove: async (id) => void (await ask("DELETE", `/library/${id}`)),
  putOnRecord: (image, wanted) => post("/library", { image, ...wanted }),
  letter: (id, kind, name, contact) => post(`/library/${id}/letter`, { kind, name, contact }),
  settings: () => get("/settings"),
  saveSettings: (values) => ask("PATCH", "/settings", values, true),
  createKey: () => post("/signing-key"),
  saveSearchKey: (key) => post("/search-key", { key }),
  quit: async () => void (await post("/quit")),
};
