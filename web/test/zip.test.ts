// The proof ZIP reader, against archives written the way Python's zipfile writes them.
import { test } from "node:test";
import assert from "node:assert/strict";
import { deflateRawSync } from "node:zlib";
import { isZip, readProofZip } from "../src/proof-zip.ts";

type Entry = { name: string; data: Uint8Array; store?: boolean };
const text = (s: string) => new TextEncoder().encode(s);

function zip(entries: Entry[], comment = ""): Uint8Array<ArrayBuffer> {
  const parts: Buffer[] = [];
  const directory: Buffer[] = [];
  let offset = 0;
  for (const { name, data, store } of entries) {
    const packed = store ? Buffer.from(data) : deflateRawSync(data);
    const local = Buffer.alloc(30);
    local.writeUInt32LE(0x04034b50, 0);
    local.writeUInt16LE(store ? 0 : 8, 8);
    local.writeUInt32LE(packed.length, 18);
    local.writeUInt32LE(data.length, 22);
    local.writeUInt16LE(Buffer.byteLength(name), 26);
    const central = Buffer.alloc(46);
    central.writeUInt32LE(0x02014b50, 0);
    central.writeUInt16LE(store ? 0 : 8, 10);
    central.writeUInt32LE(packed.length, 20);
    central.writeUInt32LE(data.length, 24);
    central.writeUInt16LE(Buffer.byteLength(name), 28);
    central.writeUInt32LE(offset, 42);
    parts.push(local, Buffer.from(name), packed);
    directory.push(central, Buffer.from(name));
    offset += 30 + Buffer.byteLength(name) + packed.length;
  }
  const size = directory.reduce((n, b) => n + b.length, 0);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0);
  end.writeUInt16LE(entries.length, 8);
  end.writeUInt16LE(entries.length, 10);
  end.writeUInt32LE(size, 12);
  end.writeUInt32LE(offset, 16);
  end.writeUInt16LE(Buffer.byteLength(comment), 20);
  return new Uint8Array(Buffer.concat([...parts, ...directory, end, Buffer.from(comment)]));
}

const record = { name: "record.json", data: text('{"payload":{}}') };
const photo = { name: "Hafen Süd.jpg", data: Uint8Array.from({ length: 70_000 }, (_, i) => (i * 31) % 251) };

test("the record and the original come out unchanged", async () => {
  for (const store of [false, true]) {
    const bytes = zip([{ ...photo, store }, { ...record, store }, { name: "certificate.html", data: text("<p>") }], "made by a test");
    assert.ok(isZip(bytes));
    const proof = await readProofZip(bytes);
    assert.deepEqual(proof.record, record.data);
    assert.equal(proof.image?.name, "Hafen Süd.jpg");
    assert.deepEqual(proof.image?.data, photo.data);
  }
});

test("a proof without its original still opens; a ZIP without a record does not", async () => {
  assert.equal((await readProofZip(zip([record]))).image, null);
  await assert.rejects(readProofZip(zip([photo])), /no FaceProof record/);
});

test("a finding brings its saved page, and its comparison picture is not taken for an original", async () => {
  const page = { name: "page.warc.gz", data: text("WARC"), store: true };
  const comparison = { ...photo, name: "comparison.jpg" };
  for (const order of [[record, page, comparison], [comparison, record, page]]) {
    const proof = await readProofZip(zip(order));
    assert.equal(proof.image, null);
    assert.deepEqual(proof.pageCopy, { name: page.name, data: page.data });
  }
  assert.equal((await readProofZip(zip([record, photo]))).pageCopy, null);
});

test("a nested record.json is not mistaken for the proof's own", async () => {
  await assert.rejects(readProofZip(zip([{ ...record, name: "other/record.json" }])), /no FaceProof record/);
});

test("damaged and hostile archives are refused", async () => {
  const good = zip([photo, record]);
  await assert.rejects(readProofZip(good.slice(0, good.length - 30)), /damaged/);
  const scrambled = good.slice();
  scrambled.fill(0xff, 60, 400); // inside the first file's compressed data
  await assert.rejects(readProofZip(scrambled), /damaged/);
  const bomb = zip([{ name: "record.json", data: new Uint8Array(6 * 1024 * 1024) }]); // tiny packed, 6 MB unpacked
  assert.ok(bomb.length < 20_000);
  await assert.rejects(readProofZip(bomb), /too large/);
});
