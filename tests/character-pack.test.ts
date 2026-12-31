import assert from "node:assert/strict";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { MeshoptDecoder } from "meshoptimizer";
import sharp from "sharp";
import { pack, readGlb, writeGlb, type RawGltf } from "../src/characters/oc-01/pack.ts";

const turn = (degrees: number): number[] => [0, Math.sin((degrees * Math.PI) / 360), 0, Math.cos((degrees * Math.PI) / 360)];

/** A square of two triangles, the way of its corners in one shape, three turns of a bone and its three places. */
function raw(): { json: RawGltf; bin: Buffer; views: Record<string, number> } {
  const parts: Buffer[] = [];
  const bufferViews: RawGltf["bufferViews"] = [];
  const views: Record<string, number> = {};
  const add = (name: string, values: Int16Array | Int8Array | Uint16Array | Float32Array, stride: number, mode: "ATTRIBUTES" | "TRIANGLES", filter?: "OCTAHEDRAL" | "QUATERNION" | "EXPONENTIAL"): void => {
    const bytes = Buffer.from(values.buffer, values.byteOffset, values.byteLength);
    views[name] = bufferViews.length;
    bufferViews.push({ buffer: 0, byteOffset: parts.reduce((sum, p) => sum + p.length, 0), byteLength: bytes.length, ...(mode === "ATTRIBUTES" ? { byteStride: stride } : {}), extras: { count: bytes.length / stride, stride, mode, ...(filter ? { filter } : {}) } });
    parts.push(Buffer.concat([bytes, Buffer.alloc((4 - (bytes.length % 4)) % 4)]));
  };
  add("place", Int16Array.from([0, 0, 0, 0, 900, 0, 0, 0, 900, 900, 0, 0, 0, 900, 0, 0]), 8, "ATTRIBUTES");
  add("normal", Int8Array.from([0, 0, 127, 0, 90, 0, 90, 0, 0, 127, 0, 0, -90, 0, 90, 0]), 4, "ATTRIBUTES", "OCTAHEDRAL");
  add("way", Int8Array.from([1, 2, 3, 0, 4, 5, 6, 0, 7, 8, 9, 0, -10, -11, -12, 0]), 4, "ATTRIBUTES");
  add("triangles", Uint16Array.from([0, 1, 2, 0, 2, 3]), 2, "TRIANGLES");
  add("turns", Int16Array.from([turn(0), turn(35), turn(-120)].flat().map((v) => Math.round(v * 32767))), 8, "ATTRIBUTES", "QUATERNION");
  add("places", Float32Array.from([0, 0.93, 0, 0.012, 0.95, -0.003, 1.35, 0.9, 0]), 12, "ATTRIBUTES", "EXPONENTIAL");
  const json: RawGltf = {
    accessors: [
      { bufferView: views.place, count: 4 },
      { bufferView: views.normal, count: 4 },
      { bufferView: views.way, count: 4 },
      { bufferView: views.triangles, count: 6 },
      { count: 4 },
    ],
    bufferViews,
    buffers: [{ byteLength: 0 }],
    meshes: [{ primitives: [{ attributes: { POSITION: 0, NORMAL: 1 }, indices: 3, targets: [{ POSITION: 2, NORMAL: 4 }] }] }],
  };
  return { json, bin: Buffer.concat(parts), views };
}

async function unpacked(glb: Buffer, view: number): Promise<Buffer> {
  await MeshoptDecoder.ready;
  const { json, bin } = readGlb(glb);
  const e = json.bufferViews[view]!.extensions!.EXT_meshopt_compression as { byteOffset: number; byteLength: number; byteStride: number; count: number; mode: string; filter?: string };
  const out = new Uint8Array(e.count * e.byteStride);
  MeshoptDecoder.decodeGltfBuffer(out, e.count, e.byteStride, bin.subarray(e.byteOffset, e.byteOffset + e.byteLength), e.mode, e.filter);
  return Buffer.from(out);
}
const near = (a: ArrayLike<number>, b: ArrayLike<number>, by: number): void => {
  assert.equal(a.length, b.length);
  for (let i = 0; i < a.length; i++) assert.ok(Math.abs(a[i]! - b[i]!) <= by, `${i}: ${a[i]} instead of ${b[i]}`);
};

test("the turns and places of the bones come back as they were", async () => {
  const { json, bin, views } = raw();
  const { glb } = await pack(writeGlb(json, bin));
  const turns = new Int16Array(Uint8Array.from(await unpacked(glb, views.turns!)).buffer);
  const wanted = [turn(0), turn(35), turn(-120)];
  for (const [i, want] of wanted.entries()) {
    const got = Array.from(turns.subarray(i * 4, i * 4 + 4), (v) => v / 32767);
    assert.ok(Math.abs(got.reduce((sum, v, k) => sum + v * want[k]!, 0)) > 0.99999, `turn ${i}: ${got.join(" ")}`);
  }
  near(new Float32Array(Uint8Array.from(await unpacked(glb, views.places!)).buffer), [0, 0.93, 0, 0.012, 0.95, -0.003, 1.35, 0.9, 0], 0.001);
});

test("corners keep their normal and their way when they change places", async () => {
  const { json, bin, views } = raw();
  const before = new Map([0, 1, 2, 3].map((i) => [[bin.readInt16LE(i * 8), bin.readInt16LE(i * 8 + 2)].join(), i]));
  const { glb } = await pack(writeGlb(json, bin));
  const [place, normal, way, triangles] = await Promise.all(["place", "normal", "way", "triangles"].map((name) => unpacked(glb, views[name]!)));
  const was = [0, 1, 2, 3].map((i) => before.get([place!.readInt16LE(i * 8), place!.readInt16LE(i * 8 + 2)].join())!);
  assert.deepEqual([...was].sort(), [0, 1, 2, 3]);
  const at = (view: number, i: number): number[] => [0, 1, 2].map((k) => bin.readInt8((json.bufferViews[view]!.byteOffset ?? 0) + i * 4 + k));
  for (const [now, i] of was.entries()) {
    near([0, 1, 2].map((k) => normal!.readInt8(now * 4 + k)), at(views.normal!, i), 2);
    assert.deepEqual([0, 1, 2].map((k) => way!.readInt8(now * 4 + k)), at(views.way!, i));
  }
  const corners = Array.from({ length: 6 }, (_, k) => was[triangles!.readUInt16LE(k * 2)]!);
  assert.deepEqual(new Set([corners.slice(0, 3).sort().join(), corners.slice(3).sort().join()]), new Set(["0,1,2", "0,2,3"]));
});

test("a shape without normals keeps its row of zeros", async () => {
  const { json, bin } = raw();
  const { json: out } = readGlb((await pack(writeGlb(json, bin))).glb);
  assert.equal(out.accessors[4]!.bufferView, undefined);
});

test("a relief that asks for the fine form gets it, any other picture the small one", async () => {
  process.env.PACK_CACHE = mkdtempSync(join(tmpdir(), "oc-01-test-"));
  const { json, bin } = raw();
  const png = await sharp(Buffer.from(Uint8Array.from({ length: 64 * 32 * 3 }, (_, i) => (i % 3 === 2 ? 255 : 128 + ((i >> 5) % 9)))), { raw: { width: 64, height: 32, channels: 3 } }).png().toBuffer();
  const bufferView = json.bufferViews.length;
  json.bufferViews.push(...[0, 1].map(() => ({ buffer: 0, byteOffset: bin.length, byteLength: png.length })));
  json.images = [false, true].map((fine, i) => ({ bufferView: bufferView + i, mimeType: "image/png", extras: { kind: "relief", quality: fine ? 2 : 160, fine } }));
  json.textures = [{ source: 0 }, { source: 1 }];
  const { json: out, bin: packed } = readGlb((await pack(writeGlb(json, Buffer.concat([bin, png])))).glb);
  const heads = [0, 1].map((i) => packed.subarray(out.bufferViews[bufferView + i]!.byteOffset));
  assert.deepEqual(heads.map((head) => [20, 24, 40, 44].map((at) => head.readUInt32LE(at))), [
    [64, 32, 7, 1],
    [64, 32, 7, 2],
  ]);
  assert.deepEqual(out.textures, [0, 1].map((source) => ({ extensions: { KHR_texture_basisu: { source } } })));
  assert.deepEqual(out.images, [0, 1].map((i) => ({ bufferView: bufferView + i, mimeType: "image/ktx2" })));
});
