// The desk's geometry, its drawing data and its numbers in words.
import { test } from "node:test";
import assert from "node:assert/strict";
import { frame, hang, pinOf, printSize, spread, type Box } from "../src/desk/layout.ts";
import { ring } from "../src/desk/faceprint.ts";
import type { CaseView, Exhibit } from "../src/api.ts";
import { aimOf, byPlatform, nameOf, oneIn, pins, score } from "../src/words.ts";

const FIELD: Box = { x: 460, y: 44, w: 900, h: 700 };

test("prints stay in the field and never cover each other's faces", () => {
  for (const n of [1, 2, 3, 6, 7, 12, 25, 40]) {
    const { size, at } = spread(n, FIELD);
    const { w, h } = printSize(size);
    assert.equal(at.length, n);
    for (const p of at) {
      assert.ok(p.x >= FIELD.x - 1 && p.x + w <= FIELD.x + FIELD.w + 1, `${n}: x`);
      assert.ok(p.y >= FIELD.y - 1 && p.y + h <= FIELD.y + FIELD.h + 1, `${n}: y`);
    }
    for (let i = 0; i < n; i++)
      for (let j = i + 1; j < n; j++) {
        const over = Math.min(at[i].x, at[j].x) + w - Math.max(at[i].x, at[j].x);
        const under = Math.min(at[i].y, at[j].y) + h - Math.max(at[i].y, at[j].y);
        assert.ok(over < w * 0.25 || under < h * 0.25, `${n}: ${i} and ${j}`);
      }
  }
});

test("the pin turns with its print", () => {
  const { w, h } = printSize(200);
  assert.deepEqual(pinOf({ x: 10, y: 20 }, 200, 0), { x: 10 + w / 2, y: 20 });
  const right = pinOf({ x: 0, y: 0 }, 200, 90);
  assert.ok(Math.abs(right.x - (w / 2 + h / 2)) < 1e-9 && Math.abs(right.y - h / 2) < 1e-9);
});

test("a string runs from pin to pin and its tag hangs near the photograph", () => {
  const { cord, tag } = hang({ x: 0, y: 0 }, { x: 600, y: 0 });
  assert.match(cord, /^M0\.0 0\.0Q.* 600\.0 0\.0$/);
  assert.ok(tag.x > 450 && tag.x < 560 && tag.y > 0);
  assert.ok(Number.isFinite(hang({ x: 5, y: 5 }, { x: 5, y: 5 }).tag.x));
});

test("a face at the edge of a wide photograph is brought into view", () => {
  const window = { w: 200, h: 204 };
  for (const box of [[0.01, 0.4, 0.04, 0.1], [0.94, 0.1, 0.05, 0.12], [0.4, 0.3, 0.3, 0.5]]) {
    const v = frame(window, [3000, 1000], box);
    assert.ok(v.x <= 0 && v.y <= 0 && v.x + v.w >= 200 - 1e-6 && v.y + v.h >= 204 - 1e-6, "fills the window");
    const face = { x: v.x + box[0] * v.w, y: v.y + box[1] * v.h, w: box[2] * v.w, h: box[3] * v.h };
    assert.ok(face.x >= -1 && face.x + face.w <= 201 && face.y >= -1 && face.y + face.h <= 205, "face in view");
  }
  assert.deepEqual(frame(window, [200, 408]), { x: 0, y: -102, w: 200, h: 408 });
});

test("a ring closes on itself and carries its weights", () => {
  const flat = ring(new Array(16).fill(0), 50, 3);
  assert.ok(flat.every(([x, y]) => Math.abs(Math.hypot(x, y) - 50) < 1e-9));
  const wavy = ring([0.1, ...new Array(15).fill(0)], 50, 3);
  const radii = wavy.map(([x, y]) => Math.hypot(x, y));
  assert.ok(Math.max(...radii) > 53.8 && Math.min(...radii) < 46.2);
  assert.ok(Math.hypot(wavy[0][0] - wavy.at(-1)![0], wavy[0][1] - wavy.at(-1)![1]) < 1e-6);
});

test("numbers in words", () => {
  assert.deepEqual([score(0.939), score(-0.013), score(-0.001)], ["0.94", "\u22120.01", "0.00"]);
  assert.deepEqual([oneIn(0.00001), oneIn(0.0099), oneIn(0.142), oneIn(0.7)], ["less than 1 in 10,000", "about 1 in 100", "about 1 in 7", "better than even"]);
  assert.equal(oneIn(0.00074), "about 1 in 1,400");
});

const page = (key: string, platform: string, extra: Partial<Exhibit> = {}) =>
  ({ key, platform, origin: "web", outcome: "same_face", standing: "strong", score: 0.6, answer: "", ...extra }) as Exhibit;

test("different pictures are pinned up before one that is up already", () => {
  const found = [
    page("copy1", "X", { score: 0.99, picture: 1 }),
    page("copy2", "X", { score: 0.98, picture: 1 }),
    page("other", "X", { score: 0.5, picture: 2 }),
    page("maybe", "X", { score: 0.3, picture: 3, standing: "possible" }),
    page("no face to tell", "X", { score: 0, picture: 0, outcome: "same_photo" }),
    page("nor here", "X", { score: 0, picture: 0, outcome: "same_photo" }),
  ];
  const { best, different } = pins(found, 5);
  assert.deepEqual(best.map((e) => e.key), ["no face to tell", "nor here", "copy1", "other", "maybe"]);
  assert.equal(different, 5);
  assert.deepEqual(pins(found, 9).best.at(-1)?.key, "copy2");
});

test("links are grouped by platform, the surest first and the rest of the web last", () => {
  const groups = byPlatform([
    page("a", "Other websites"),
    page("b", "Other websites"),
    page("c", "Other websites"),
    page("d", "Reddit"),
    page("e", "Instagram", { score: 0.4 }),
    page("f", "Instagram", { score: 0.9 }),
    page("g", "Instagram", { outcome: "same_photo", score: 0 }),
    page("h", "Instagram", { standing: "possible", score: 0.27 }),
    page("i", "Facebook"),
    page("stranger", "Reddit", { outcome: "different_face" }),
    page("refused", "Reddit", { answer: "not_me" }),
    page("mine", "", { origin: "yours" }),
  ]);
  assert.deepEqual(groups.map(([name, found]) => [name, found.map((e) => e.key).join("")]), [
    ["Instagram", "gfeh"],
    ["Facebook", "i"],
    ["Reddit", "d"],
    ["Other websites", "abc"],
  ]);
});

test("the desk knows what it is about, before and after the search", () => {
  const view = (extra: object) => ({ example: false, search: null, person: null, live_ok: false, ...extra }) as unknown as CaseView;
  const person = { name: "Grace Hopper", description: "", article: "" };
  assert.deepEqual([view({}), view({ live_ok: true }), view({ person }), view({ person, search: { aim: "photo" } })].map((v) => [aimOf(v), nameOf(v)]), [
    ["photo", "On file"],
    ["me", "You"],
    ["famous", "Grace Hopper"],
    ["photo", "On file"],
  ]);
});
