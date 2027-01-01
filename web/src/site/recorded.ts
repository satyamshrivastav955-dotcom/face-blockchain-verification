// The desk's backend on the website: the built-in example, recorded from the real program by
// scripts/record_example.py and played back. It makes no request except for the recording's own files.

import type { Answer, Backend, CaseView, Detail, Exhibit, Letter, LetterKind, Row, Subject, Verified } from "../api";

export interface Recording {
  subject: Subject;
  view: CaseView;
  comparisons: Record<string, { crop: string; print: number[][] }>;
  records: Record<string, { detail: Detail; verified: Verified; letters: Record<LetterKind, Letter> }>;
}

const ASKING = 1100; // ms before the first page comes back
const EACH = 420; // ms from one page to the next
const EMPTY = { "{{name}}": "[your name]", "{{contact}}": "[how to reach you]" } as const;

const later = <T,>(value: T, ms = 0) => new Promise<T>((r) => setTimeout(() => r(value), ms));

export function recordedBackend(load: () => Promise<Recording>, folder: string, now: () => number = () => performance.now()): Backend {
  let loading: Promise<Recording> | null = null;
  const tape = () => (loading ??= load());
  const absent = async (): Promise<never> => {
    throw new Error("This is a recording. Run the program for this.");
  };

  let started = -1;
  const answers = new Map<string, Answer>();
  const kept = new Map<string, string>(); // photograph -> record

  async function view(): Promise<CaseView> {
    const { view: v } = await tape();
    if (started < 0) return { ...v, search: null, exhibits: [] };
    const shown = Math.max(0, Math.min(v.exhibits.length, Math.floor((now() - started - ASKING) / EACH) + 1));
    const done = shown === v.exhibits.length;
    const exhibits: Exhibit[] = v.exhibits.slice(0, shown).map((e) => ({ ...e, answer: answers.get(e.key) ?? "", record_id: kept.get(e.key) ?? "" }));
    return { ...v, exhibits, search: { ...v.search!, checked: shown, state: done ? "done" : shown ? "checking" : "sending" } };
  }
  const find = async (id: string) => {
    const found = Object.values((await tape()).records).find((r) => r.detail.id === id);
    if (!found || ![...kept.values()].includes(id)) throw new Error("This record is not in the locker any more.");
    return found;
  };

  return {
    recorded: true,
    health: absent,
    open: absent,
    openExample: async () => {
      started = -1;
      answers.clear();
      return (await tape()).subject;
    },
    read: view,
    close: () => undefined,
    photo: () => `${folder}/photo.jpg`,
    preview: (_id, key) => `${folder}/${key}.jpg`,
    add: absent,
    comparison: async (_id, key) => (await tape()).comparisons[key],
    answer: (_id, key, answer) => {
      answers.set(key, answer);
      return view();
    },
    keep: async (_id, key) => {
      const { detail } = (await tape()).records[key];
      await later(null, 700);
      kept.set(key, detail.id);
      return { record_id: detail.id, problem: "", case: await view() };
    },
    startLive: absent,
    frame: absent,
    famous: absent,
    disclosure: absent,
    links: () => "",
    enough: view,
    search: () => {
      started = now();
      return view();
    },

    list: async () => {
      if (!kept.size) return []; // the front page asks at once, and has nothing to load yet
      const ids = [...kept.values()].reverse();
      return Promise.all(ids.map(async (id): Promise<Row> => (await find(id)).detail));
    },
    record: async (id) => (await find(id)).detail,
    file: (id, name) => `${folder}/${id}/${name === "sheet" ? "sheet.html" : name.split("/").pop()}`,
    verify: async (id) => later((await find(id)).verified, 350),
    lock: absent,
    refresh: async (id) => (await find(id)).detail,
    remove: absent,
    putOnRecord: absent,
    letter: async (id, kind, name, contact) => {
      const { letters } = await find(id);
      const typed = { "{{name}}": name.trim(), "{{contact}}": contact.trim() };
      let body = letters[kind].body;
      for (const slot of ["{{name}}", "{{contact}}"] as const) body = body.replace(slot, () => typed[slot] || EMPTY[slot]);
      return { ...letters[kind], body };
    },
    settings: async () => ({
      preferences: { timestamp_new: false, signer_name: "" },
      signer: { configured: false, problem: "" },
      library: { path: "", bytes: 0, counts: { finding: kept.size, image: 0 } },
    }),
    saveSettings: absent,
    createKey: absent,
    saveSearchKey: absent,
    quit: absent,
  };
}
