// Cross-implementation tests: the browser verifier must agree with the Python reference.
// Run: node --test web/test/   (Node >= 24 strips the types natively)
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { canonicalize, fromBase64, fromHex, payloadHash, sha256Hex, verifyRecord, explorerFetcher } from "../src/verifier/core.ts";

const V = JSON.parse(readFileSync(new URL("./vectors.json", import.meta.url), "utf8"));
const image = fromBase64(V.image_b64);
const header = fromHex(V.header_hex);
const fetchHeader = async (h: number) => {
  assert.equal(h, V.header_height);
  return header;
};
const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x));

test("canonicalization matches the Python reference byte for byte", () => {
  for (const c of V.canonical) assert.equal(canonicalize(c.value), c.canonical);
});

test("floats and unsafe integers are refused, not mis-hashed", () => {
  assert.throws(() => canonicalize({ x: 1.5 }));
  assert.throws(() => canonicalize({ x: 2 ** 60 }));
  assert.throws(() => canonicalize({ x: "\ud800" }));
});

test("a signed, unanchored record: consistent and signed, but fails closed on time evidence", async () => {
  const r = await verifyRecord(V.records.signed_unanchored, { image });
  assert.equal(r.verdict, "not_anchored");
  assert.equal(r.checks.local_integrity.status, "pass");
  assert.equal(r.checks.signature.status, "pass");
  assert.equal(r.checks.image_binding.status, "pass");
});

test("a Bitcoin-attested record verifies, with the block time from the header", async () => {
  const r = await verifyRecord(V.records.signed_attested, { image, trustedKeys: [V.public_key], fetchHeader });
  assert.equal(r.verdict, "verified");
  assert.equal(r.facts.bitcoin_block, "800000");
  assert.equal(r.facts.block_time, "2023-11-14T22:13:20.000Z");
});

test("a pending timestamp is never a pass", async () => {
  const r = await verifyRecord(V.records.signed_pending, { image, fetchHeader });
  assert.equal(r.verdict, "not_anchored");
});

test("a wrong header fails; an unreachable explorer is inconclusive", async () => {
  const bad = Uint8Array.from(header);
  bad[40] ^= 0xff; // corrupt the Merkle root
  assert.equal((await verifyRecord(V.records.signed_attested, { image, fetchHeader: async () => bad })).verdict, "failed");
  const down = async () => {
    throw new Error("no block explorer answered");
  };
  assert.equal((await verifyRecord(V.records.signed_attested, { image, fetchHeader: down })).verdict, "inconclusive");
});

test("any payload edit is caught offline", async () => {
  const r = clone(V.records.signed_attested);
  r.payload.note = "edited";
  const out = await verifyRecord(r, { image, fetchHeader });
  assert.equal(out.verdict, "failed");
  assert.equal(out.checks.local_integrity.status, "fail");
});

test("a re-sealed edit keeps the old signature and is caught by it", async () => {
  const { payloadHash } = await import("../src/verifier/core.ts");
  const r = clone(V.records.signed_attested);
  r.payload.source_image.sha256 = "0".repeat(64);
  r.integrity.verification_hash = await payloadHash(r.payload);
  const out = await verifyRecord(r, { fetchHeader });
  assert.equal(out.verdict, "failed");
  assert.equal(out.checks.signature.status, "fail");
});

test("a different image is rejected", async () => {
  const other = Uint8Array.from(image);
  other[other.length - 20] ^= 1;
  const out = await verifyRecord(V.records.signed_attested, { image: other, fetchHeader });
  assert.equal(out.verdict, "failed");
  assert.equal(out.checks.image_binding.status, "fail");
});

test("a finding is bound to its saved page, and to no other", async () => {
  const page = new TextEncoder().encode("the page as the server sent it");
  const make = async (page_copy: object | undefined) => {
    const payload = { ...clone(V.records.signed_unanchored.payload), page_copy };
    if (!page_copy) delete payload.page_copy;
    return { schema: V.records.signed_unanchored.schema, payload, integrity: { ...V.records.signed_unanchored.integrity, verification_hash: await payloadHash(payload) } };
  };
  const finding = await make({ file_sha256: await sha256Hex(page) });
  assert.equal((await verifyRecord(finding, { pageCopy: page })).checks.page_copy.status, "pass");
  assert.equal((await verifyRecord(finding)).checks.page_copy.status, "skipped");
  const swapped = await verifyRecord(finding, { pageCopy: page.slice(1) });
  assert.equal(swapped.verdict, "failed");
  assert.equal(swapped.checks.page_copy.status, "fail");
  assert.equal((await verifyRecord(await make(undefined), { pageCopy: page })).verdict, "inconclusive");
  assert.equal("page_copy" in (await verifyRecord(await make(undefined))).checks, false);
});

test("pinning a different key fails; requiring an image without one is inconclusive", async () => {
  const pin = await verifyRecord(V.records.signed_attested, { image, trustedKeys: ["11".repeat(32)], fetchHeader });
  assert.equal(pin.verdict, "failed");
  const req = await verifyRecord(V.records.signed_attested, { requireImage: true, fetchHeader });
  assert.equal(req.verdict, "inconclusive");
});

test("an EVM-anchored record is reported as not checkable here, never as verified", async () => {
  const r = clone(V.records.signed_unanchored);
  r.anchor = { tx_hash: "0x" + "ab".repeat(32), mode: "single" };
  const out = await verifyRecord(r, {});
  assert.equal(out.verdict, "inconclusive");
});

test("garbage input fails without throwing", async () => {
  for (const x of [null, 1, "x", {}, { payload: {}, integrity: {} }]) {
    const out = await verifyRecord(x as never, {});
    assert.equal(out.verdict, "failed");
  }
});

test("explorer fetcher requires agreement between explorers", async () => {
  const mk = (hdr: string) => async (url: string | URL | Request) => {
    const u = String(url);
    return u.includes("/block-height/")
      ? new Response("a".repeat(64))
      : new Response(hdr);
  };
  const one = explorerFetcher(["https://a", "https://b"], mk(V.header_hex) as never);
  assert.equal((await one(800000)).length, 80);
  let n = 0;
  const split = (async (url: string) => {
    if (String(url).includes("/block-height/")) return new Response("a".repeat(64));
    return new Response(n++ === 0 ? V.header_hex : "00".repeat(80));
  }) as never;
  await assert.rejects(explorerFetcher(["https://a", "https://b"], split)(800000), /disagree/);
});

test("a silent block explorer is waited for once and doesn't block the answer", async () => {
  const asked: string[] = [];
  const doFetch = ((url: string) => {
    asked.push(url);
    if (url.startsWith("https://silent")) return new Promise(() => {});
    return Promise.resolve(new Response(url.includes("/block-height/") ? "a".repeat(64) : V.header_hex));
  }) as never;
  const get = explorerFetcher(["https://silent", "https://ok"], doFetch, { limit: 5000, grace: 30 });
  assert.equal((await get(800000)).length, 80);
  assert.equal((await get(800001)).length, 80);
  assert.equal(asked.filter((u) => u.startsWith("https://silent")).length, 1);
  const none = explorerFetcher(["https://silent"], doFetch, { limit: 30, grace: 30 });
  await assert.rejects(none(800000), /no block explorer answered/);
  await assert.rejects(none(800001), /no block explorer answered/);
});
