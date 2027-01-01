// Reads a FaceProof proof file (.zip) in the browser. Only what a proof contains is supported:
// one record.json with either the original image (a photo's proof) or the saved page (a finding's), stored or
// deflated. Sizes are capped while unpacking, so a crafted archive cannot exhaust memory.

export interface ProofFiles {
  record: Uint8Array<ArrayBuffer>;
  image: { name: string; data: Uint8Array<ArrayBuffer> } | null;
  pageCopy: { name: string; data: Uint8Array<ArrayBuffer> } | null;
}

const MAX_RECORD = 5 * 1024 * 1024;
const MAX_IMAGE = 200 * 1024 * 1024;
const MAX_ENTRIES = 64;
const PAGE = "page.warc.gz";
const IMAGE = /\.(jpe?g|png|webp|gif|bmp|tiff?|avif|heic|img)$/i;

export const isZip = (bytes: Uint8Array) => bytes[0] === 0x50 && bytes[1] === 0x4b && bytes[2] === 3 && bytes[3] === 4;

async function inflate(data: Uint8Array<ArrayBuffer>, limit: number): Promise<Uint8Array<ArrayBuffer>> {
  const reader = new Blob([data]).stream().pipeThrough(new DecompressionStream("deflate-raw")).getReader();
  const chunks: Uint8Array[] = [];
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.length;
    if (size > limit) {
      await reader.cancel();
      throw new Error("A file inside this ZIP is too large.");
    }
    chunks.push(value);
  }
  const out = new Uint8Array(size);
  let at = 0;
  for (const c of chunks) {
    out.set(c, at);
    at += c.length;
  }
  return out;
}

export async function readProofZip(zip: Uint8Array<ArrayBuffer>): Promise<ProofFiles> {
  const broken = () => new Error("This ZIP is damaged or is not a FaceProof proof file.");
  const view = new DataView(zip.buffer, zip.byteOffset, zip.byteLength);
  // The end-of-directory block sits in the last 64 KB, after an optional comment.
  let end = -1;
  for (let i = zip.length - 22; i >= Math.max(0, zip.length - 22 - 0xffff); i--) {
    if (view.getUint32(i, true) === 0x06054b50) {
      end = i;
      break;
    }
  }
  if (end < 0) throw broken();
  const count = view.getUint16(end + 10, true);
  if (count > MAX_ENTRIES) throw broken();

  async function unpack(at: number, limit: number) {
    const method = view.getUint16(at + 10, true);
    const packed = view.getUint32(at + 20, true);
    const local = view.getUint32(at + 42, true);
    if (local + 30 > zip.length || view.getUint32(local, true) !== 0x04034b50) throw broken();
    const start = local + 30 + view.getUint16(local + 26, true) + view.getUint16(local + 28, true);
    if (start + packed > zip.length) throw broken();
    const data = zip.slice(start, start + packed);
    if (method === 0) {
      if (data.length > limit) throw new Error("A file inside this ZIP is too large.");
      return data;
    }
    if (method !== 8) throw broken();
    try {
      return await inflate(data, limit);
    } catch (e) {
      throw e instanceof TypeError ? broken() : e;
    }
  }

  let record: ProofFiles["record"] | null = null;
  let image: ProofFiles["image"] = null;
  let pageCopy: ProofFiles["pageCopy"] = null;
  let at = view.getUint32(end + 16, true);
  for (let i = 0; i < count; i++) {
    if (at + 46 > zip.length || view.getUint32(at, true) !== 0x02014b50) throw broken();
    const nameLength = view.getUint16(at + 28, true);
    const name = new TextDecoder().decode(zip.subarray(at + 46, at + 46 + nameLength));
    if (name === "record.json") record = await unpack(at, MAX_RECORD);
    else if (name === PAGE) pageCopy = { name, data: await unpack(at, MAX_IMAGE) };
    else if (!image && IMAGE.test(name)) image = { name: name.split(/[\\/]/).pop()!, data: await unpack(at, MAX_IMAGE) };
    at += 46 + nameLength + view.getUint16(at + 30, true) + view.getUint16(at + 32, true);
  }
  if (!record) throw new Error("There is no FaceProof record in this ZIP.");
  // Next to a saved page the picture is comparison.jpg, an illustration: it is nobody's original.
  return { record, image: pageCopy ? null : image, pageCopy };
}
