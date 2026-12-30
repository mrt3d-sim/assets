// node pack.ts <in.raw.glb> <out.glb>: the last step of a character file. Pictures become KTX2, numbers become meshopt.
// The raw file says itself how: `extras` of an image hold its kind and quality, `extras` of a buffer view its rows and filter.
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { encodeToKTX2 } from "ktx2-encoder";
import { MeshoptEncoder } from "meshoptimizer";
import sharp from "sharp";

type Filter = "OCTAHEDRAL" | "QUATERNION" | "EXPONENTIAL";
type PictureKind = "colour" | "surface" | "relief";
interface Picture {
  kind: PictureKind;
  /** Up to 255 in the small form; in the fine form how much may be lost for the sake of size (0 to 10). */
  quality: number;
  /** The small form knows 32 steps for each direction of a relief, which shows as a mosaic on smooth leather. The fine form is three times as large. */
  fine?: boolean;
}
interface Rows {
  count: number;
  stride: number;
  mode: "ATTRIBUTES" | "TRIANGLES";
  filter?: Filter;
  /** How finely the filter rounds, when the usual is too coarse. */
  bits?: number;
}
interface BufferView {
  buffer: number;
  byteOffset?: number;
  byteLength: number;
  byteStride?: number;
  target?: number;
  extras?: Rows;
  extensions?: Record<string, unknown>;
}
interface Primitive {
  attributes: Record<string, number>;
  indices: number;
  targets?: Record<string, number>[];
}
export interface RawGltf {
  accessors: { bufferView?: number; byteOffset?: number; count: number }[];
  bufferViews: BufferView[];
  buffers: { byteLength: number; extensions?: Record<string, unknown> }[];
  images?: { bufferView: number; mimeType: string; extras?: Picture }[];
  meshes?: { primitives: Primitive[] }[];
  textures?: { source?: number; extensions?: Record<string, unknown> }[];
  extensionsUsed?: string[];
  extensionsRequired?: string[];
}

const MESHOPT = "EXT_meshopt_compression";
const BASIS = "KHR_texture_basisu";
const BITS: Record<Filter, number> = { OCTAHEDRAL: 8, QUATERNION: 14, EXPONENTIAL: 11 };

export function readGlb(bytes: Buffer): { json: RawGltf; bin: Buffer } {
  const length = bytes.readUInt32LE(12);
  return { json: JSON.parse(bytes.toString("utf8", 20, 20 + length)) as RawGltf, bin: bytes.subarray(28 + length) };
}

export function writeGlb(json: unknown, bin: Buffer): Buffer {
  const pad = (b: Buffer, fill: number): Buffer => Buffer.concat([b, Buffer.alloc((4 - (b.length % 4)) % 4, fill)]);
  const text = pad(Buffer.from(JSON.stringify(json)), 0x20);
  const body = pad(bin, 0);
  const head = Buffer.alloc(20);
  [0x46546c67, 2, 28 + text.length + body.length, text.length, 0x4e4f534a].forEach((v, i) => head.writeUInt32LE(v, i * 4));
  const next = Buffer.alloc(8);
  next.writeUInt32LE(body.length, 0);
  next.writeUInt32LE(0x004e4942, 4);
  return Buffer.concat([head, text, next, body]);
}

const slice = (bin: Buffer, v: BufferView): Buffer => bin.subarray(v.byteOffset ?? 0, (v.byteOffset ?? 0) + v.byteLength);
const aligned = (b: Uint8Array): ArrayBuffer => Uint8Array.from(b).buffer;

/** Corners in the order in which the triangles use them: neighbours in the file are neighbours on the skin, and pack well. */
function reorder(json: RawGltf, rows: Map<number, Buffer>): void {
  const put = (view: number, offset: number, bytes: Uint8Array): void => {
    const all = Buffer.from(rows.get(view)!);
    all.set(bytes, offset);
    rows.set(view, all);
  };
  for (const primitive of (json.meshes ?? []).flatMap((m) => m.primitives)) {
    const { bufferView: at, byteOffset: from = 0, count: corners } = json.accessors[primitive.indices]!;
    const { stride: width } = json.bufferViews[at!]!.extras!;
    const source = aligned(rows.get(at!)!.subarray(from, from + corners * width));
    const triangles = Uint32Array.from(width === 4 ? new Uint32Array(source) : new Uint16Array(source));
    const [remap, used] = MeshoptEncoder.reorderMesh(triangles, true, true);
    put(at!, from, new Uint8Array((width === 4 ? triangles : Uint16Array.from(triangles)).buffer));
    for (const id of [primitive.attributes, ...(primitive.targets ?? [])].flatMap((set) => Object.values(set))) {
      const { bufferView, byteOffset = 0, count } = json.accessors[id]!;
      if (bufferView === undefined) continue;
      const { stride } = json.bufferViews[bufferView]!.extras!;
      if (used !== count) throw new Error(`${count - used} corners belong to no triangle`);
      const old = rows.get(bufferView)!.subarray(byteOffset, byteOffset + count * stride);
      const sorted = Buffer.alloc(old.length);
      for (let i = 0; i < count; i++) old.copy(sorted, remap[i]! * stride, i * stride, (i + 1) * stride);
      put(bufferView, byteOffset, sorted);
    }
  }
}

/** Eases the numbers into a form that packs better, still in rows of the same size (the decoder turns them back). */
function filtered(bytes: Buffer, { count, stride, filter, bits }: Rows): Uint8Array {
  if (!filter) return bytes;
  const fine = bits ?? BITS[filter];
  switch (filter) {
    case "OCTAHEDRAL":
      return MeshoptEncoder.encodeFilterOct(Float32Array.from(new Int8Array(aligned(bytes)), (v) => v / 127), count, stride, fine);
    case "QUATERNION":
      return MeshoptEncoder.encodeFilterQuat(Float32Array.from(new Int16Array(aligned(bytes)), (v) => v / 32767), count, stride, fine);
    case "EXPONENTIAL":
      return MeshoptEncoder.encodeFilterExp(new Float32Array(aligned(bytes)), count, stride, fine);
  }
}

async function picture(png: Buffer, { kind, quality, fine = false }: Picture): Promise<Buffer> {
  const cache = join(process.env.PACK_CACHE ?? join(tmpdir(), "oc-01-ktx2"));
  const file = join(cache, `${createHash("sha256").update(png).update(`${kind} ${quality} ${fine ? "fine" : 1}`).digest("hex")}.ktx2`);
  if (existsSync(file)) return readFileSync(file);
  const { data, info } = await sharp(png).ensureAlpha().raw().toBuffer({ resolveWithObject: true });
  const log = console.log;
  console.log = () => {};
  const out = await encodeToKTX2(new Uint8Array(4), {
    isKTX2File: true,
    generateMipmap: true,
    ...(fine
      ? { isUASTC: true, uastcLDRQualityLevel: 2, needSupercompression: true, enableRDO: true, rdoQualityLevel: quality }
      : { isUASTC: false, qualityLevel: quality, compressionLevel: 2 }),
    isNormalMap: kind === "relief",
    isPerceptual: kind === "colour",
    isSetKTX2SRGBTransferFunc: kind === "colour",
    imageDecoder: async () => ({ width: info.width, height: info.height, data: new Uint8Array(data) }),
  }).finally(() => {
    console.log = log;
  });
  mkdirSync(cache, { recursive: true });
  writeFileSync(file, out);
  return Buffer.from(out);
}

export interface Packed {
  glb: Buffer;
  /** Bytes by what they are for. */
  share: Record<"pictures" | "nets" | "ways" | "clips", number>;
}

export async function pack(raw: Buffer): Promise<Packed> {
  await MeshoptEncoder.ready;
  const { json, bin } = readGlb(raw);
  const rows = new Map(json.bufferViews.map((v, i) => [i, slice(bin, v)] as const));
  reorder(json, rows);
  const share = { pictures: 0, nets: 0, ways: 0, clips: 0 };
  const primitives = (json.meshes ?? []).flatMap((m) => m.primitives);
  const viewsOf = (list: number[]): Set<number> => new Set(list.flatMap((a) => json.accessors[a]!.bufferView ?? []));
  const nets = viewsOf(primitives.flatMap((p) => [p.indices, ...Object.values(p.attributes)]));
  const ways = viewsOf(primitives.flatMap((p) => (p.targets ?? []).flatMap((t) => Object.values(t))));
  const parts: Buffer[] = [];
  let length = 0;
  let unpacked = 0;
  const add = (b: Uint8Array): number => {
    const at = length;
    const padded = Buffer.concat([b, Buffer.alloc((4 - (b.length % 4)) % 4)]);
    parts.push(padded);
    length += padded.length;
    return at;
  };
  const images = new Map((json.images ?? []).map((image) => [image.bufferView, image]));
  const views: BufferView[] = [];
  for (const [i, view] of json.bufferViews.entries()) {
    const image = images.get(i);
    if (image) {
      const ktx = await picture(rows.get(i)!, image.extras ?? { kind: "colour", quality: 128 });
      views.push({ buffer: 0, byteOffset: add(ktx), byteLength: ktx.length });
      image.mimeType = "image/ktx2";
      delete image.extras;
      share.pictures += ktx.length;
      continue;
    }
    if (!view.extras) throw new Error(`buffer view ${i} does not say how it is packed`);
    const { count, stride, mode, filter } = view.extras;
    const eased = filtered(rows.get(i)!, view.extras);
    const packed = MeshoptEncoder.encodeGltfBuffer(eased, count, stride, mode, 0);
    const { extras, ...rest } = view;
    const byteLength = count * stride;
    unpacked += (4 - (unpacked % 4)) % 4;
    views.push({ ...rest, buffer: 1, byteOffset: unpacked, byteLength, extensions: { [MESHOPT]: { buffer: 0, byteOffset: add(packed), byteLength: packed.length, byteStride: stride, count, mode, ...(filter ? { filter } : {}) } } });
    unpacked += byteLength;
    share[nets.has(i) ? "nets" : ways.has(i) ? "ways" : "clips"] += packed.length;
  }
  for (const texture of json.textures ?? []) {
    texture.extensions = { [BASIS]: { source: texture.source } };
    delete texture.source;
  }
  json.bufferViews = views;
  json.buffers = [{ byteLength: length }, { byteLength: unpacked, extensions: { [MESHOPT]: { fallback: true } } }];
  const names = [MESHOPT, ...(images.size > 0 ? [BASIS] : [])];
  json.extensionsUsed = [...new Set([...(json.extensionsUsed ?? []), ...names])];
  json.extensionsRequired = [...new Set([...(json.extensionsRequired ?? []), ...names])];
  return { glb: writeGlb(json, Buffer.concat(parts)), share };
}

if (import.meta.main) {
  const [source, target] = process.argv.slice(2);
  if (!source || !target) throw new Error("node pack.ts <in.raw.glb> <out.glb>");
  const { glb, share } = await pack(readFileSync(source));
  writeFileSync(target, glb);
  console.log(`${target}: ${(glb.length / 1000).toFixed(0)} KB`, Object.entries(share).map(([k, v]) => `${k} ${(v / 1000).toFixed(0)}`).join(", "));
}
