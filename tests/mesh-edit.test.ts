import assert from "node:assert/strict";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { test } from "node:test";
import { Document } from "@gltf-transform/core";
import { PNG } from "pngjs";
import sharp from "sharp";
import { readGlb } from "../scripts/lib/gltf.ts";
import { type MeshEdits, moveUv, thickenX, validateMeshEdits } from "../scripts/mesh-edit.ts";
import { ktx2Info, optimizeAsset } from "../scripts/optimize.ts";
import { loadPropSource } from "../scripts/tripo/studio.ts";

// A square sheet at x = 0.4 facing +X (2 triangles) and one body triangle near x = 0.
function doc(): Document {
  const d = new Document();
  d.createBuffer();
  const pos = [0.4, 0, 0, 0.4, 1, 0, 0.4, 1, -1, 0.4, 0, -1, 0, 0, 0, 0.1, 1, 0, 0, 1, 1];
  const prim = d
    .createPrimitive()
    .setAttribute("POSITION", d.createAccessor().setType("VEC3").setArray(new Float32Array(pos)))
    .setAttribute("NORMAL", d.createAccessor().setType("VEC3").setArray(new Float32Array(pos.map((_, i) => (i % 3 === 0 ? 1 : 0)))))
    .setAttribute("TEXCOORD_0", d.createAccessor().setType("VEC2").setArray(new Float32Array([0.25, 0.25, 0.25, 0.75, 0.75, 0.75, 0.75, 0.25, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5])))
    .setIndices(d.createAccessor().setArray(new Uint16Array([0, 3, 2, 0, 2, 1, 4, 5, 6])));
  d.createMesh().addPrimitive(prim);
  return d;
}

test("thicken_x closes the side sheet into a slab towards x = 0 and leaves the body alone", () => {
  const d = doc();
  assert.equal(thickenX(d, { min_abs_x: 0.3, depth: 0.05 }), 2 + 4 * 2);
  const prim = d.getRoot().listMeshes()[0]!.listPrimitives()[0]!;
  const pos = prim.getAttribute("POSITION")!;
  const idx = Array.from(prim.getIndices()!.getArray()!);
  const P = (v: number): number[] => pos.getElement(v, [0, 0, 0]);
  const xs = Array.from({ length: pos.getCount() }, (_, v) => P(v)[0]!);
  assert.ok(Math.abs(Math.max(...xs) - 0.4) < 1e-6, "outer extent unchanged");
  assert.ok(xs.filter((x) => x > 0.2).every((x) => Math.abs(x - 0.4) < 1e-6 || Math.abs(x - 0.35) < 1e-6));
  // The back face looks inwards and shows what the sheet shows there.
  const [normal, uv] = [prim.getAttribute("NORMAL")!, prim.getAttribute("TEXCOORD_0")!];
  const back = xs.flatMap((x, v) => (Math.abs(x - 0.35) < 1e-6 ? [v] : []));
  assert.equal(back.length, 4);
  for (const v of back) {
    assert.deepEqual(normal.getElement(v, []).map((c) => Math.round(c) || 0), [-1, 0, 0]);
    const sheet = [0, 1, 2, 3].find((s) => P(s)[1] === P(v)[1] && P(s)[2] === P(v)[2])!;
    assert.deepEqual(uv.getElement(v, []), uv.getElement(sheet, []));
  }
  // Closed: every position edge of the slab is shared by exactly two triangles, with opposite directions.
  const key = (v: number): string => P(v).map((c) => c.toFixed(5)).join(",");
  const edges = new Map<string, number>();
  for (let i = 0; i < idx.length; i += 3) {
    const t = idx.slice(i, i + 3);
    if (!t.every((v) => P(v)[0]! > 0.2)) continue;
    for (const [a, b] of [[t[0], t[1]], [t[1], t[2]], [t[2], t[0]]] as [number, number][]) edges.set(`${key(a)}>${key(b)}`, (edges.get(`${key(a)}>${key(b)}`) ?? 0) + 1);
  }
  for (const [e, n] of edges) {
    const [a, b] = e.split(">");
    assert.equal(n, 1, `edge ${e} used once per direction`);
    assert.equal(edges.get(`${b}>${a}`), 1, `edge ${e} has its opposite`);
  }
});

test("an edit keeps the normals of a raw model, which take 8 bits", () => {
  const d = doc();
  const mesh = d.getRoot().listMeshes()[0]!;
  const raw = mesh.listPrimitives()[0]!.getAttribute("NORMAL")!;
  raw.setArray(Int8Array.from(raw.getArray()!, (c) => c * 127)).setNormalized(true);
  const node = d.createNode().setTranslation([0, 1, 0]).setMesh(mesh);
  d.createScene().addChild(node);
  thickenX(d, { min_abs_x: 0.3, depth: 0.05 });
  const normal = node.getMesh()!.listPrimitives()[0]!.getAttribute("NORMAL")!;
  const lengths = Array.from({ length: normal.getCount() }, (_, v) => Math.hypot(...normal.getElement(v, [0, 0, 0])).toFixed(2));
  assert.deepEqual(new Set(lengths), new Set(["1.00"]));
});

test("validateMeshEdits needs a note and a slab that stays on its side", () => {
  assert.deepEqual(validateMeshEdits({ note: "n", thicken_x: { min_abs_x: 0.3, depth: 0.03 } }), []);
  assert.equal(validateMeshEdits({ note: "", thicken_x: { min_abs_x: 0.3, depth: 0.4 } }).length, 2);
  assert.equal(validateMeshEdits({ note: "n" }).length, 1, "a note alone edits nothing");
  assert.deepEqual(validateMeshEdits({ note: "n", move_uv: [{ lods: [0], from: [1, 2], to: [3, 4] }, { lods: [2], back: [0, 0, 1, 1], to: [3, 4] }] }), []);
  assert.equal(validateMeshEdits({ note: "n", move_uv: [{ lods: [], from: [1, 2], back: [0, 0, 1, 1], to: [3, Number.NaN] }, { lods: [0], to: [3, 4] }] }).length, 4);
});

interface Corner {
  at: [number, number, number];
  uv: number[];
  rest: number[];
}

// The corners of every triangle: the place in metres, the place in the picture, and the normal and the part of the body.
function triangles(doc: Document): Corner[][] {
  return doc.getRoot().listNodes().flatMap((node) => {
    const m = node.getWorldMatrix();
    return (node.getMesh()?.listPrimitives() ?? []).flatMap((prim) => {
      const read = (semantic: string, v: number): number[] => prim.getAttribute(semantic)?.getElement(v, []) ?? [];
      const corner = (v: number): Corner => {
        const place = [...read("POSITION", v), 1];
        const at = [0, 1, 2].map((r) => place.reduce((sum, c, k) => sum + m[4 * k + r]! * c, 0)) as Corner["at"];
        return { at, uv: read("TEXCOORD_0", v), rest: [...read("NORMAL", v), ...read("_PART", v)] };
      };
      const idx = [...prim.getIndices()!.getArray()!];
      return Array.from({ length: idx.length / 3 }, (_, t) => idx.slice(3 * t, 3 * t + 3).map(corner));
    });
  });
}

test("move_uv moves the back of a shirt in the picture, not the trousers and the sleeve that share its corners, nor the inside of its front", () => {
  const d = new Document();
  d.createBuffer();
  const accessor = (type: "VEC2" | "VEC3", values: number[]) => d.createAccessor().setType(type).setArray(new Float32Array(values));
  const picture = d.createTexture().setMimeType("image/png").setImage(new Uint8Array(PNG.sync.write(new PNG({ width: 128, height: 64 }))));
  const prim = d
    .createPrimitive()
    .setMaterial(d.createMaterial().setBaseColorTexture(picture))
    .setAttribute("POSITION", accessor("VEC3", [-0.1, 1, -1, 0.1, 1, -1, 0.1, 1.2, -1, -0.1, 1.2, -1, 0, 0.5, -1, 0.1, 1.1, -0.5, 0, 1, 1, 0, 1.2, 1, 0.1, 1.2, 1]))
    .setAttribute("TEXCOORD_0", accessor("VEC2", [0, 0, 0.25, 0, 0.25, 0.25, 0, 0.25, 0.5, 0.5, 0.75, 0.75, 0, 1, 1, 1, 1, 0]))
    .setIndices(d.createAccessor().setArray(new Uint16Array([0, 3, 2, 0, 2, 1, 0, 1, 4, 1, 2, 5, 6, 7, 8])));
  d.createScene().addChild(d.createNode().setMesh(d.createMesh().addPrimitive(prim)));
  const before = triangles(d);

  assert.equal(moveUv(d, { lods: [2], back: [-0.2, 0.9, 0.2, 1.3], to: [96, 16] }), 4);
  const own = before.map((tri, i) => (i < 2 ? tri.map((c) => ({ ...c, uv: [0.75, 0.25] })) : tri));
  assert.deepEqual(triangles(d), own);

  assert.equal(moveUv(d, { lods: [0], from: [64, 32], to: [32, 48] }), 1);
  assert.deepEqual(triangles(d), own.map((tri) => tri.map((c) => (c.uv[0] === 0.5 ? { ...c, uv: [0.25, 0.75] } : c))));
  assert.equal(moveUv(d, { lods: [0], from: [64, 32], to: [32, 48] }), 0, "nothing is there any more");
});

const root = resolve(import.meta.dirname, "..");
const ELDER = join(root, "raw/props/crowd-elder.glb");
const { orientation, meshEdits } = loadPropSource(root, "crowd-elder");

test("a corner that the simplifier no longer leaves there stops the build", async () => {
  const edits: MeshEdits = { note: "n", move_uv: [{ lods: [1], from: [1, 1], to: [2, 2] }] };
  await assert.rejects(optimizeAsset(ELDER, join(tmpdir(), "never.glb"), "prop", 1, { orientation, fit: true, meshEdits: edits }), /crowd-elder lod1: mesh_edits.move_uv found no corner/);
});

// Owner review 2026-12-29: a dark slit in the back of his shirt. How many triangles the edit touches in each size.
for (const [lod, touched] of [3, 2, 6].entries()) {
  test(`crowd-elder LOD ${lod}: the back of the shirt has no open edge and nothing darker than its cloth`, async () => {
    const doc = await readGlb(join(root, "dist/props", `crowd-elder.lod${lod}.glb`));
    const tris = triangles(doc);
    const edges = new Map<string, number>();
    for (const tri of tris) tri.forEach(({ at }, k) => {
      const edge = [at, tri[(k + 1) % 3]!.at].map(String).sort().join(" ");
      edges.set(edge, (edges.get(edge) ?? 0) + 1);
    });
    const open = [...edges].filter(([, n]) => n === 1).map(([edge]) => edge.split(" ").map((at) => Number(at.split(",")[1])));
    assert.deepEqual(open.filter((heights) => Math.min(...heights) < 1.3), [], "open edges below the neck");

    const { width } = ktx2Info(doc.getRoot().listMaterials()[0]!.getBaseColorTexture()!.getImage()!);
    const colour = (await readGlb(ELDER)).getRoot().listMaterials()[0]!.getBaseColorTexture()!.getImage()!;
    const picture = await sharp(colour).resize(width).greyscale().raw().toBuffer();
    let darkest = 255;
    for (const [a, b, c] of tris as [Corner, Corner, Corner][]) {
      if (![a, b, c].every(({ at: [x, , z] }) => Math.abs(x) < 0.2 && z < -0.05)) continue;
      for (let i = 0; i <= 16; i++) for (let j = 0; i + j <= 16; j++) {
        const mix = (of: (corner: Corner) => number): number => (i * of(a) + j * of(b) + (16 - i - j) * of(c)) / 16;
        const high = mix(({ at }) => at[1]);
        const [u, v] = [0, 1].map((k) => Math.floor(mix(({ uv }) => uv[k]!) * width)) as [number, number];
        if (high > 0.85 && high < 1.25) darkest = Math.min(darkest, picture[v * width + u]!);
      }
    }
    // The cloth goes down to 119 of 255 in a fold; the slit was at 74, the thin line over it in LOD 1 at 110.
    assert.ok(darkest > 115, `darkest place ${darkest} of 255`);
  });

  test(`crowd-elder LOD ${lod}: the edit changes the place in the picture of ${touched} triangles and nothing else about him`, { timeout: 120_000 }, async () => {
    const dir = mkdtempSync(join(tmpdir(), "elder-"));
    const build = async (edits?: MeshEdits): Promise<Document> => {
      await optimizeAsset(ELDER, join(dir, "out.glb"), "prop", lod, { orientation, fit: true, meshEdits: edits });
      return readGlb(join(dir, "out.glb"));
    };
    const [before, after] = [await build(), await build(meshEdits)];
    for (const list of ["listNodes", "listMaterials"] as const) {
      before.getRoot()[list]().forEach((was, i) => assert.ok(was.equals(after.getRoot()[list]()[i] as never, new Set(["mesh", "children"])), `${list} ${i}`));
    }
    // A triangle may start at another of its corners: the encoder of the indices turns it.
    const keys = (doc: Document, corner: (c: Corner) => unknown): string[] => triangles(doc).map((tri) => {
      const c = tri.map((one) => JSON.stringify(corner(one)));
      const first = c.indexOf([...c].sort()[0]!);
      return [...c.slice(first), ...c.slice(0, first)].join(" ");
    }).sort();
    const shape = ({ at, rest }: Corner): unknown => [at, rest];
    assert.deepEqual(keys(after, shape), keys(before, shape));
    const old = new Set(keys(before, (c) => c));
    assert.equal(keys(after, (c) => c).filter((key) => !old.has(key)).length, touched);
    assert.deepEqual(keys(after, (c) => c), keys(await readGlb(join(root, "dist/props", `crowd-elder.lod${lod}.glb`)), (c) => c), "the published file is another one: make optimize");
  });
}
