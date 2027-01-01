// The website's playback, on the recording that is published with it.
import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { recordedBackend, type Recording } from "../src/site/recorded.ts";

const folder = new URL("../site/public/example/", import.meta.url);
const recording: Recording = JSON.parse(readFileSync(new URL("recording.json", folder), "utf8"));
const player = () => {
  const clock = { now: 0 };
  return { clock, api: recordedBackend(async () => structuredClone(recording), "example", () => clock.now) };
};

test("the pages come in one after the other, like a search", async () => {
  const { api, clock } = player();
  const { id } = await api.openExample();
  assert.equal((await api.read(id)).search, null);
  assert.equal((await api.search(id)).search?.state, "sending");
  let seen = 0;
  for (; clock.now < 10_000; clock.now += 200) {
    const view = await api.read(id);
    assert.ok(view.exhibits.length >= seen);
    seen = view.exhibits.length;
  }
  const end = await api.read(id);
  assert.equal(end.search?.state, "done");
  assert.deepEqual(end.exhibits.map((e) => e.outcome).sort(), ["different_face", "no_face", "same_face", "same_face", "same_face", "same_face"]);
});

test("what is kept is in the locker, with its files and a letter", async () => {
  const { api, clock } = player();
  const { id } = await api.openExample();
  await api.search(id);
  clock.now = 10_000;
  assert.deepEqual(await api.list(), []);
  const match = (await api.read(id)).exhibits.find((e) => e.outcome === "same_face")!;
  await assert.rejects(api.record(recording.records[match.key].detail.id));
  await api.answer(id, match.key, "me");
  const { record_id, case: after } = await api.keep(id, match.key, { timestamp: false, archive: false });
  assert.equal(after.exhibits.find((e) => e.key === match.key)?.record_id, record_id);
  assert.equal((await api.list())[0].id, record_id);
  for (const name of ["proof.zip", "sheet", "evidence/comparison.jpg", "evidence/page.warc.gz"])
    assert.ok(existsSync(new URL(api.file(record_id, name).replace("example/", ""), folder)), name);
  assert.ok((await api.letter(record_id, "face", "", "")).body.endsWith("[your name]\n[how to reach you]"));
  assert.ok((await api.letter(record_id, "photo", "Ada $& L", "a@example.org")).body.endsWith("Ada $& L\na@example.org"));
  assert.equal((await api.verify(record_id)).checks.page_copy.status, "pass");
});

test("nothing that needs the program pretends to work", async () => {
  const { api } = player();
  await assert.rejects(api.open(new File([], "me.jpg")), /recording/);
  await assert.rejects(api.lock("x"), /recording/);
});

test("the recording holds no trace of the computer it was made on", () => {
  const text = JSON.stringify(recording);
  assert.doesNotMatch(text, /[A-Z]:\\\\|\/home\/|\/Users\/|AppData|localhost|127\.0\.0\.1/);
});
