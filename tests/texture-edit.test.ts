import assert from "node:assert/strict";
import { test } from "node:test";
import { Document } from "@gltf-transform/core";
import sharp from "sharp";
import { type TextureEdits, applyTextureEdits, clampPanels, fillRect, lightHiddenFaces, validateTextureEdits } from "../scripts/texture-edit.ts";
import { bakedShell } from "./baked-shell.ts";

const W = 6;
const H = 6;

function image(f: (x: number, y: number) => [number, number, number]): Uint8Array {
  const d = new Uint8Array(W * H * 4);
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) d.set([...f(x, y), 255], (y * W + x) * 4);
  return d;
}

const px = (d: Uint8Array, x: number, y: number): number[] => [...d.subarray((y * W + x) * 4, (y * W + x) * 4 + 4)];

test("fill along v interpolates each column between the rows just outside the rect", () => {
  // Rows 0 and 5 are 0 and 250; a mark (99) in rows 1..4 of columns 2..3.
  const d = image((x, y) => (y === 0 ? [0, 0, 0] : y === 5 ? [250, 250, 250] : x >= 2 && x <= 3 ? [99, 99, 99] : [7, 7, 7]));
  fillRect(d, W, H, { name: "m", rect: [2, 1, 2, 4], axis: "v" });
  assert.deepEqual([1, 2, 3, 4].map((y) => px(d, 2, y)[0]), [50, 100, 150, 200]);
  assert.deepEqual(px(d, 3, 4), [200, 200, 200, 255]);
  assert.deepEqual(px(d, 1, 2), [7, 7, 7, 255], "outside the rect untouched");
});

test("fill along u interpolates each row between the columns just outside the rect", () => {
  const d = image((x) => (x === 0 ? [0, 10, 20] : x === 5 ? [40, 50, 60] : [99, 99, 99]));
  fillRect(d, W, H, { name: "m", rect: [1, 0, 4, 6], axis: "u" });
  assert.deepEqual(px(d, 1, 3), [8, 18, 28, 255]);
  assert.deepEqual(px(d, 4, 0), [32, 42, 52, 255]);
});

test("panels clamp metalness (B) down and roughness (G) up inside the rects only", () => {
  const d = image(() => [255, 20, 250]);
  clampPanels(d, W, H, { rects: [[0, 0, 2, 2]], metal_max: 0.1, roughness_min: 0.5 });
  assert.deepEqual(px(d, 1, 1), [255, 128, 26, 255]);
  assert.deepEqual(px(d, 2, 2), [255, 20, 250, 255]);
});

test("validation refuses rects outside the image, bad axes and out-of-range factors", () => {
  const ok: TextureEdits = { note: "texture edited", size: [W, H], fill: [{ name: "a", rect: [1, 1, 2, 2], axis: "v" }], panels: { rects: [[0, 0, 4, 4]], metal_max: 0.1, roughness_min: 0.5 } };
  assert.deepEqual(validateTextureEdits(ok), []);
  const bad: [Partial<TextureEdits>, RegExp][] = [
    [{ note: "" }, /note/],
    [{ fill: [{ name: "a", rect: [1, 0, 2, 2], axis: "v" }] }, /outside/],
    [{ fill: [{ name: "a", rect: [0, 1, 2, 2], axis: "u" }] }, /outside/],
    [{ fill: [{ name: "a", rect: [1, 1, 2, 5], axis: "v" }] }, /outside/],
    [{ panels: { rects: [[0, 0, 7, 4]], metal_max: 0.1, roughness_min: 0.5 } }, /outside/],
    [{ fill: [{ name: "a", rect: [1, 1, 2, 2], axis: "w" as "u" }] }, /axis/],
    [{ panels: { rects: [[0, 0, 4, 4]], metal_max: 2, roughness_min: 0.5 } }, /metal_max/],
    [{ panels: { rects: [[0, 0, -1, 4]], metal_max: 0.1, roughness_min: 0.5 } }, /rect/],
  ];
  for (const [over, re] of bad) assert.match(validateTextureEdits({ ...ok, ...over }).join("; "), re, JSON.stringify(over));
});

async function png(d: Uint8Array): Promise<Uint8Array> {
  return new Uint8Array(await sharp(d, { raw: { width: W, height: H, channels: 4 } }).png().toBuffer());
}

test("applyTextureEdits fills every map, clamps only the metallicRoughness map, and is deterministic", async () => {
  const build = async (): Promise<Document> => {
    const doc = new Document();
    const mk = async (name: string) => doc.createTexture(name).setMimeType("image/png").setImage(await png(image((_x, y) => (y === 0 ? [0, 0, 0] : y === 5 ? [250, 250, 250] : [99, 99, 99]))));
    doc.createMaterial("m").setBaseColorTexture(await mk("color")).setMetallicRoughnessTexture(await mk("orm")).setNormalTexture(await mk("normal"));
    return doc;
  };
  const edits: TextureEdits = { note: "texture edited", size: [W, H], fill: [{ name: "a", rect: [0, 1, 6, 4], axis: "v" }], panels: { rects: [[0, 0, 6, 6]], metal_max: 0.1, roughness_min: 0.5 } };
  const decode = async (doc: Document, name: string) =>
    new Uint8Array((await sharp(doc.getRoot().listTextures().find((t) => t.getName() === name)!.getImage()!).ensureAlpha().raw().toBuffer()));
  const a = await build();
  await a.transform(applyTextureEdits(edits));
  const color = await decode(a, "color");
  assert.equal(px(color, 0, 1)[0], 50);
  assert.equal(px(await decode(a, "normal"), 0, 2)[0], 100);
  const orm = await decode(a, "orm");
  assert.deepEqual(px(orm, 0, 0).slice(1, 3), [128, 0]);
  assert.deepEqual(px(orm, 0, 5).slice(1, 3), [250, 26]);
  const b = await build();
  await b.transform(applyTextureEdits(edits));
  for (const n of ["color", "orm", "normal"]) {
    const t = (d: Document) => d.getRoot().listTextures().find((x) => x.getName() === n)!.getImage()!;
    assert.deepEqual(t(a), t(b), `${n} byte-identical`);
  }
});

test("applyTextureEdits refuses a texture of another size than the edits were made for", async () => {
  const doc = new Document();
  doc.createMaterial("m").setBaseColorTexture(doc.createTexture("c").setMimeType("image/png").setImage(await png(image(() => [1, 1, 1]))));
  await assert.rejects(doc.transform(applyTextureEdits({ note: "n", size: [4096, 4096] })), /6x6.*4096x4096/);
});

for (const [level, hidden] of [["lightmap-concourse", [147, 150, 153]], ["lightmap-platform", [47, 48, 48]]] as const) {
  test(`${level}: the hidden faces get light where the last one baked left their square black, and nothing else changes`, async () => {
    const doc = await bakedShell(level);
    doc.getRoot().listMaterials()[0]!.setExtras({ lightMapExposure: 12.8 });
    await doc.transform(lightHiddenFaces(level));
    const { data, info } = await sharp(doc.getRoot().listTextures()[0]!.getImage()!).ensureAlpha().raw().toBuffer({ resolveWithObject: true });
    for (let y = 0; y < info.height; y++) {
      for (let x = 0; x < info.width; x++) {
        const square = x >= 16 && x <= 24 && y >= 8 && y <= 16;
        const light = square ? hidden : x < 8 && y < 8 ? [50, 50, 50] : [0, 0, 0];
        assert.deepEqual([...data.subarray((y * info.width + x) * 4, (y * info.width + x) * 4 + 3)], light, `texel ${x},${y}`);
      }
    }
  });
}

test("lightHiddenFaces leaves the other level alone and refuses hidden faces in two places", async () => {
  const other = await bakedShell("lightmap-platform");
  const before = other.getRoot().listTextures()[0]!.getImage()!;
  await other.transform(lightHiddenFaces("lightmap-concourse"));
  assert.deepEqual(other.getRoot().listTextures()[0]!.getImage(), before);
  const two = await bakedShell("lightmap-concourse", [[20.6, 12.6], [28.6, 4.6]]);
  await assert.rejects(two.transform(lightHiddenFaces("lightmap-concourse")), /lightmap-concourse: hidden faces in more than one place/);
});
