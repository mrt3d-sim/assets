import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, relative } from "node:path";
import { Document as GltfDocument, type Document, getBounds, type Texture } from "@gltf-transform/core";
import { countTriangles, createIO, nodeNames, readGlb } from "../scripts/lib/gltf.ts";
import { scriptedPropIds } from "../scripts/lib/scripted.ts";
import { loadSourced } from "../scripts/lib/sourced.ts";
import { NodeBasisEncoder } from "ktx2-encoder";
import sharp from "sharp";
import {
  assertLodsDecrease,
  buildAll,
  centreOnFloor,
  KTX2_MODEL,
  KTX2_TRANSFER,
  ktx2Info,
  levelSource,
  lodRecord,
  loadOptimizeConfig,
  optimizeAsset,
  propSource,
  resizeRgba,
  simplifyRatio,
  simplifyTo,
  targetSize,
  textureDataMode,
  textureMaxSize,
} from "../scripts/optimize.ts";
import { buildSignage } from "../scripts/signage/build.ts";
import { run } from "./run.ts";
import { loadSigns, renderBack } from "../scripts/signage/render.ts";
import { lightHiddenFaces } from "../scripts/texture-edit.ts";
import { bakedShell } from "./baked-shell.ts";

const root = join(import.meta.dirname, "..");
const blender = process.env.BLENDER ?? "blender";
const hasBlender = spawnSync(blender, ["--version"], { stdio: "ignore" }).status === 0;

type Budget = { props: Record<string, { faces: number }> };
const budget = loadSourced(join(root, "config/budget.yaml")).plain as Budget;
const PROP_IDS = Object.keys(budget.props);
const SCRIPTED = scriptedPropIds(root);

const RAW_SHELL = join(root, "work/raw/shell.glb");
const RAW_SIGNAGE = join(root, "work/raw/signage.glb");
const RAW_SENTINEL = join(root, "work/raw/placeholders/bench.glb");
const RAW_SCRIPTED = join(root, "work/raw/scripted/sign-frame.glb");

async function ensureRaw(): Promise<boolean> {
  if (hasBlender) {
    await run("make", ["work/raw/signage.glb", "work/raw/placeholders/bench.glb", "work/raw/scripted/sign-frame.glb", "work/raw/scripted/vehicles.lod2.glb", `BLENDER=${blender}`], root, 1_200_000); // never the shell: it bakes for half an hour
  }
  return existsSync(RAW_SHELL) && existsSync(RAW_SIGNAGE) && existsSync(RAW_SENTINEL) && existsSync(RAW_SCRIPTED);
}

const rawReady = await ensureRaw();

function usedExtensions(doc: Document): string[] {
  return doc.getRoot().listExtensionsUsed().map((e) => e.extensionName);
}

function assertKtx2(doc: Document, label: string): void {
  const textures: Texture[] = doc.getRoot().listTextures();
  for (const t of textures) {
    assert.equal(t.getMimeType(), "image/ktx2", `${label}: texture ${t.getName()}`);
    const info = ktx2Info(t.getImage() as Uint8Array);
    assert.ok(info.width % 4 === 0 && info.height % 4 === 0, `${label}: ${info.width}x${info.height} not multiple of 4`);
  }
  if (textures.length > 0) assert.ok(usedExtensions(doc).includes("KHR_texture_basisu"), `${label}: KHR_texture_basisu`);
}

test("optimize config: per-class settings from the brief", () => {
  const cfg = loadOptimizeConfig(join(root, "config/optimize.yaml"));
  assert.deepEqual(cfg.classes.prop.simplify.ratios, [1.0, 0.5, 0.2]);
  assert.equal(cfg.classes.prop.simplify.error, 0.001);
  for (const cls of ["shell", "signage", "prop"] as const) {
    const c = cfg.classes[cls];
    assert.equal(c.compress, "meshopt", cls);
    assert.equal(c.weld, true, cls);
    assert.equal(c.dedup, true, cls);
    assert.equal(c.textures.format, "ktx2", cls);
  }
  assert.deepEqual(cfg.classes.shell.instance, { min: 2, match: "^SHELL-baffle-\\d+$" });
  assert.equal(cfg.classes.signage.instance, false);
  assert.equal(cfg.classes.prop.instance, false);
  assert.equal(cfg.dataMode, "etc1s");
  assert.deepEqual(
    (["shell", "signage", "prop"] as const).map((cls) => textureDataMode(cfg, cls, cls)),
    ["uastc", "etc1s", "etc1s"],
    "the shell's data maps are its lightmaps",
  );
  assert.deepEqual(PROP_IDS.filter((id) => textureDataMode(cfg, "prop", id) === "uastc").sort(), ["crowd-wheelchair", "service-booth", "waste-bin"]);
  for (const cls of ["shell", "signage", "prop"] as const) {
    const s = cfg.classes[cls].simplify;
    for (const e of [s.error, ...(s.lodErrors ?? []), ...(s.budgetErrors ?? [])]) assert.ok(e <= 0.05, `${cls}: error ${e}`);
  }
  assert.equal(Math.max(...(cfg.classes.prop.simplify.budgetErrors ?? [])), 0.05);
  assert.equal(cfg.classes.signage.textures.mode, "uastc");
  assert.equal(cfg.classes.signage.textures.maxSize, "keep");
  assert.equal(cfg.classes.shell.textures.maxSize, 2048);
  assert.deepEqual(cfg.classes.prop.textures.maxSize, [1024, 512, 256]);
  assert.deepEqual(cfg.propOverrides?.["ratangga-head"]?.textures?.maxSize, [2048, 512, 256]);
  assert.deepEqual(cfg.classes.prop.simplify.permissiveLods, [2]);
  assert.equal(cfg.classes.prop.textures.mode, "etc1s");
  assert.equal(cfg.normalMode, "uastc");
});

test("prop source: scripted props from work/raw/scripted, else raw/props over placeholders", () => {
  assert.equal(relative(root, propSource(root, "bench", () => false)), join("work", "raw", "placeholders", "bench.glb"));
  assert.equal(relative(root, propSource(root, "bench", () => true)), join("raw", "props", "bench.glb"));
  assert.equal(relative(root, propSource(root, "sign-frame", () => true)), join("work", "raw", "scripted", "sign-frame.glb"), "scripted wins over a stray raw glb");
  assert.equal(relative(root, propSource(root, "ratangga-head", () => true)), join("work", "raw", "scripted", "ratangga-head.glb"), "composite: composed by scripts/compose.ts");
  assert.equal(relative(root, propSource(root, "vehicles", () => true, SCRIPTED, 2)), join("work", "raw", "scripted", "vehicles.lod2.glb"), "a set has a file for each level");
  assert.deepEqual([0, 1, 2].map((lod) => levelSource("raw/lift.glb", lod, (p) => p !== "raw/lift.lod2.glb")), ["raw/lift.glb", "raw/lift.lod1.glb", "raw/lift.glb"], "a level that Blender drew wins over LOD0");
});

test("signage: KTX2 UASTC textures, meshopt, names and pxPerMetre extras survive, deterministic", async () => {
  const dir = mkdtempSync(join(tmpdir(), "opt-sign-"));
  const raw = join(dir, "raw.glb");
  const signs = loadSigns(join(root, "params/signage.yaml"));
  await buildSignage(signs, raw, join(dir, "png"));
  const a = join(dir, "a.glb");
  const b = join(dir, "b.glb");
  const ra = await optimizeAsset(raw, a, "signage", 0);
  await optimizeAsset(raw, b, "signage", 0);
  assert.ok(readFileSync(a).equals(readFileSync(b)), "signage output differs between runs");
  assert.ok(readFileSync(a).equals(readFileSync(join(root, "dist/signage.glb"))), "dist/signage.glb is old: make signage optimize manifest");
  assert.equal(ra.bytes, readFileSync(a).length);

  const doc = await readGlb(a);
  assert.ok(usedExtensions(doc).includes("EXT_meshopt_compression"));
  assert.equal(doc.getRoot().listTextures().length, signs.length + new Set(signs.flatMap((s) => (s.back ? [renderBack(s, s.back).svg] : []))).size);
  assertKtx2(doc, "signage");
  for (const t of doc.getRoot().listTextures()) {
    const img = t.getImage();
    assert.ok(img);
    assert.equal(Buffer.from(img.slice(1, 7)).toString("latin1"), "KTX 20");
  }
  const names = nodeNames(doc);
  assert.ok(names.includes("SIGNAGE"));
  for (const s of signs) {
    const node = doc.getRoot().listNodes().find((n) => n.getName() === s.id);
    assert.ok(node, s.id);
    const ex = node.getExtras() as { pxPerMetre?: number; widthM?: number; kind?: string };
    assert.ok((ex.pxPerMetre ?? 0) >= 256, `${s.id}: pxPerMetre extras lost`);
    assert.equal(ex.widthM, s.width_m);
    assert.equal(ex.kind, s.kind);
  }
  assert.equal(ra.triangles, countTriangles(doc));
  assert.equal(ra.triangles, signs.length * 4, "front + back quad per sign");
});

test("shell: instanced baffles, meshopt, every triangle and node name kept", { skip: !rawReady, timeout: 600_000 }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "opt-shell-"));
  const out = join(dir, "shell.glb");
  const raw = await readGlb(RAW_SHELL);
  const r = await optimizeAsset(RAW_SHELL, out, "shell", 0);
  const doc = await readGlb(out);
  const exts = usedExtensions(doc);
  assert.ok(exts.includes("EXT_mesh_gpu_instancing"), "EXT_mesh_gpu_instancing");
  assert.ok(exts.includes("EXT_meshopt_compression"), "EXT_meshopt_compression");
  assertKtx2(doc, "shell");
  assert.equal(countTriangles(doc), countTriangles(raw));
  assert.equal(r.triangles, countTriangles(raw));

  const names = new Set(nodeNames(doc));
  const expected = nodeNames(raw).filter((n) => !/^SHELL-baffle-\d+$/.test(n));
  for (const n of expected) assert.ok(names.has(n), `node ${n} lost`);
  for (const id of ["ESC-C1", "ESC-P2", "STR-C4", "STR-P3", "LFT-1", "LFT-3", "GATE-1", "PSD-1", "PSD-2"]) assert.ok(names.has(id), id);

  const byName = (d: Document, n: string) => d.getRoot().listNodes().find((x) => x.getName() === n);
  const lift = byName(doc, "LFT-1");
  assert.deepEqual(lift?.getExtras(), byName(raw, "LFT-1")?.getExtras());
  const baffles = byName(doc, "SHELL-baffles");
  assert.ok(baffles, "SHELL-baffles node");
  assert.equal((baffles.getExtras() as { materialToken?: string }).materialToken, "mat.ceiling-baffle");
  // One instanced batch: all blades share one mesh (scripts/blender/shell.py add_baffles).
  const batches = baffles.listChildren().filter((n) => n.getExtension("EXT_mesh_gpu_instancing"));
  assert.deepEqual(batches.map((n) => n.getName()), ["SHELL-baffle-instances"]);
});

test("props: three LODs, LOD1 <= LOD0, LOD2 < LOD1 above 500, LOD0 within face budget, deterministic", { skip: !rawReady, timeout: 600_000 }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "opt-props-"));
  for (const id of PROP_IDS) {
    const tris: number[] = [];
    for (const lod of [0, 1, 2]) {
      const out = join(dir, `${id}.lod${lod}.glb`);
      const drawn = levelSource(propSource(root, id, existsSync, SCRIPTED, lod), lod);
      const r = await optimizeAsset(drawn, out, "prop", lod, { scripted: SCRIPTED.includes(id) });
      const doc = await readGlb(out);
      if (/\.lod\d\.glb$/.test(drawn)) assert.equal(r.triangles, countTriangles(await readGlb(drawn)), `${id} lod${lod}: a level that Blender drew keeps every triangle`);
      assert.ok(usedExtensions(doc).includes("EXT_meshopt_compression"), `${id} lod${lod}`);
      assertKtx2(doc, `${id} lod${lod}`);
      assert.ok(nodeNames(doc).includes(id), `${id} lod${lod}: root node name`);
      assert.equal(r.triangles, countTriangles(doc));
      tris.push(r.triangles);
    }
    const [l0, l1, l2] = tris as [number, number, number];
    const faces = budget.props[id]?.faces ?? 0;
    assert.ok(l0 > 0 && l0 <= faces, `${id}: lod0 ${l0} vs budget ${faces}`);
    assert.doesNotThrow(() => assertLodsDecrease(id, tris, SCRIPTED.includes(id)), `${id}: ${tris.join(", ")}`);
  }
  // One whose LOD1 is simplified here, not drawn by Blender.
  const first = PROP_IDS.find((id) => levelSource(propSource(root, id), 1) === propSource(root, id)) as string;
  const again = join(dir, "again.glb");
  await optimizeAsset(propSource(root, first), again, "prop", 1, { scripted: SCRIPTED.includes(first) });
  assert.ok(readFileSync(again).equals(readFileSync(join(dir, `${first}.lod1.glb`))), "prop output differs between runs");
});

test("lodRecord: LOD0 records the budget fit, LOD1+ only their own step", async () => {
  const doc = new GltfDocument();
  const fit = { doc, error: 0.01, triangles: 1999, mode: "standard" as const, reached: true };
  const none = { doc, error: null, triangles: 1999, mode: "none" as const, reached: false };
  const perm = { doc, error: 0.002, triangles: 390, mode: "permissive" as const, reached: true };
  assert.deepEqual(lodRecord(0, { step: fit, target: 2000 }, null), { mode: "standard", error: 0.01, target: 2000, reached: 1999 });
  assert.deepEqual(lodRecord(1, { step: fit, target: 2000 }, { step: none, target: 999 }), { mode: "none", error: null, target: 999, reached: 1999 });
  assert.deepEqual(lodRecord(2, { step: fit, target: 2000 }, { step: perm, target: 399 }), { mode: "permissive", error: 0.002, target: 399, reached: 390 });
  assert.deepEqual(lodRecord(0, null, null), { mode: "none", error: null, target: null, reached: null });
});

test("buildAll writes every output into DIST", { skip: !rawReady, timeout: 600_000 }, async () => {
  const dist = mkdtempSync(join(tmpdir(), "opt-dist-"));
  const rows = await buildAll(root, dist);
  const expected = ["shell.glb", "signage.glb", ...PROP_IDS.flatMap((id) => [0, 1, 2].map((l) => `props/${id}.lod${l}.glb`))];
  assert.deepEqual(rows.map((r) => r.path).sort(), [...expected].sort());
  for (const p of expected) {
    const file = join(dist, p);
    assert.ok(existsSync(file), p);
    const row = rows.find((r) => r.path === p);
    assert.equal(row?.bytes, readFileSync(file).length, p);
    assert.ok(usedExtensions(await readGlb(file)).includes("EXT_meshopt_compression"), p);
  }
  const log = JSON.parse(readFileSync(join(dist, "simplify.json"), "utf8")) as Record<string, unknown>;
  assert.deepEqual(Object.keys(log).sort(), [...expected].sort(), "simplify.json has a record per output");
  assert.deepEqual(log["shell.glb"], { mode: "none", error: null, target: null, reached: null });
  for (const r of rows) assert.deepEqual(log[r.path], r.simplifier, r.path);
});

async function writeSphere(path: string, id: string, segments: number): Promise<number> {
  const doc = new GltfDocument();
  const buffer = doc.createBuffer();
  const pos: number[] = [];
  const idx: number[] = [];
  const rings = segments / 2;
  for (let r = 0; r <= rings; r++) {
    const phi = (Math.PI * r) / rings;
    for (let s = 0; s <= segments; s++) {
      const th = (2 * Math.PI * s) / segments;
      pos.push(Math.sin(phi) * Math.cos(th), Math.cos(phi), Math.sin(phi) * Math.sin(th));
    }
  }
  for (let r = 0; r < rings; r++) {
    for (let s = 0; s < segments; s++) {
      const a = r * (segments + 1) + s;
      const b = a + segments + 1;
      idx.push(a, b, a + 1, a + 1, b, b + 1);
    }
  }
  const prim = doc
    .createPrimitive()
    .setAttribute("POSITION", doc.createAccessor().setType("VEC3").setArray(new Float32Array(pos)).setBuffer(buffer))
    .setIndices(doc.createAccessor().setType("SCALAR").setArray(new Uint32Array(idx)).setBuffer(buffer));
  const node = doc.createNode(id).setMesh(doc.createMesh(id).addPrimitive(prim));
  doc.createScene().addChild(node);
  await (await createIO()).write(path, doc);
  return idx.length / 3;
}

test("dense prop: LOD0 clamped to face budget, LOD0 > LOD1 > LOD2", { timeout: 300_000 }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "opt-dense-"));
  const src = join(dir, "bench.glb");
  const raw = await writeSphere(src, "bench", 128);
  const faces = budget.props.bench?.faces ?? 0;
  assert.ok(raw > faces, `synthetic sphere ${raw} must exceed budget ${faces}`);
  const tris: number[] = [];
  for (const lod of [0, 1, 2]) tris.push((await optimizeAsset(src, join(dir, `bench.lod${lod}.glb`), "prop", lod)).triangles);
  const [l0, l1, l2] = tris as [number, number, number];
  assert.ok(l0 <= faces && l0 > 500, `lod0 ${l0}`);
  assert.ok(l0 > l1 && l1 > l2, tris.join(" > "));
});

// UV islands every `island` quads: vertices are split along island edges (same position, different
// UV), like a textured Tripo3D mesh. Plain meshopt simplify cannot collapse across these seams.
async function writeSeamedSphere(path: string, id: string, segments: number, island: number): Promise<number> {
  const doc = new GltfDocument();
  const buffer = doc.createBuffer();
  const pos: number[] = [];
  const uv: number[] = [];
  const idx: number[] = [];
  const rings = segments / 2;
  const at = (r: number, s: number): number[] => {
    const phi = (Math.PI * r) / rings;
    const th = (2 * Math.PI * s) / segments;
    return [Math.sin(phi) * Math.cos(th), Math.cos(phi), Math.sin(phi) * Math.sin(th)];
  };
  for (let r0 = 0; r0 < rings; r0 += island) {
    for (let s0 = 0; s0 < segments; s0 += island) {
      const base = pos.length / 3;
      const n = island + 1;
      const tile = (r0 / island) * (segments / island) + s0 / island;
      for (let r = 0; r <= island; r++) {
        for (let s = 0; s <= island; s++) {
          pos.push(...at(r0 + r, s0 + s));
          uv.push((tile % 16) / 16 + s / (16 * island + 16), Math.floor(tile / 16) / 16 + r / (16 * island + 16));
        }
      }
      for (let r = 0; r < island; r++) {
        for (let s = 0; s < island; s++) {
          const a = base + r * n + s;
          const b = a + n;
          idx.push(a, b, a + 1, a + 1, b, b + 1);
        }
      }
    }
  }
  const acc = (type: "VEC2" | "VEC3", a: number[]) => doc.createAccessor().setType(type).setArray(new Float32Array(a)).setBuffer(buffer);
  const prim = doc
    .createPrimitive()
    .setAttribute("POSITION", acc("VEC3", pos))
    .setAttribute("TEXCOORD_0", acc("VEC2", uv))
    .setIndices(doc.createAccessor().setType("SCALAR").setArray(new Uint32Array(idx)).setBuffer(buffer));
  prim.setMaterial(doc.createMaterial("m").setBaseColorTexture(doc.createTexture("t").setMimeType("image/png").setImage(await sharp({ create: { width: 8, height: 8, channels: 3, background: "#888" } }).png().toBuffer())));
  const node = doc.createNode(id).setMesh(doc.createMesh(id).addPrimitive(prim));
  doc.createScene().addChild(node);
  await (await createIO()).write(path, doc);
  return idx.length / 3;
}

test("seamed prop: plain simplify stalls on UV seams, Permissive reaches the target", { timeout: 300_000 }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "opt-seams-m1-"));
  const src = join(dir, "seams.glb");
  await writeSeamedSphere(src, "seams", 64, 1);
  const doc = await readGlb(src);
  const errors = [0.001, 0.005, 0.01, 0.02, 0.05];
  const plain = await simplifyTo(doc, 400, errors, false);
  assert.ok(plain.triangles > 400, `plain reached ${plain.triangles}`);
  assert.equal(plain.reached, false);
  const permissive = await simplifyTo(doc, 400, errors, true);
  assert.ok(permissive.triangles <= 400, `permissive reached ${permissive.triangles}`);
  assert.equal(permissive.mode, "permissive");
  assert.equal(permissive.reached, true);
});

test("seamed prop (UV islands): Permissive only on LOD2, LOD1 keeps its best standard result", { timeout: 300_000 }, async () => {
  const cfg = loadOptimizeConfig(join(root, "config/optimize.yaml"));
  assert.deepEqual(cfg.classes.prop.simplify.permissiveLods, [2]);
  assert.equal(cfg.classes.shell.simplify.permissiveLods, undefined);
  const dir = mkdtempSync(join(tmpdir(), "opt-seams-"));
  const src = join(dir, "bench.glb");
  // 2x2-quad UV islands: standard simplify reaches the 2,000 budget but stalls near 1,140, above the
  // LOD1 target (like the Tripo bench), so LOD1 keeps its best standard result and only LOD2 goes permissive.
  const raw = await writeSeamedSphere(src, "tripo_node_test", 64, 2);
  const faces = budget.props.bench?.faces ?? 0;
  assert.ok(raw > faces, `synthetic sphere ${raw} must exceed budget ${faces}`);
  const runs = [];
  for (const lod of [0, 1, 2]) runs.push(await optimizeAsset(src, join(dir, `bench.lod${lod}.glb`), "prop", lod));
  const [l0, l1, l2] = runs.map((r) => r.triangles) as [number, number, number];
  assert.ok(l0 <= faces && l0 > 500, `lod0 ${l0}`);
  assert.ok(l1 <= l0 && l1 > l2, `${l0} >= ${l1} > ${l2}`);
  assert.ok(l1 > Math.floor(0.5 * l0), `lod1 ${l1} must miss its target here, so the stall path is covered`);
  // Each LOD records its own step: LOD0 the budget fit, LOD1/LOD2 their ratio step from LOD0.
  assert.deepEqual(runs[0]?.simplifier, { mode: "standard", error: 0.005, target: faces, reached: l0 });
  assert.deepEqual(runs[1]?.simplifier, { mode: "standard", error: 0.02, target: Math.floor(0.5 * l0), reached: l1 });
  assert.deepEqual(runs[2]?.simplifier, { mode: "permissive", error: 0.02, target: Math.floor(0.2 * l0), reached: l2 });
  assert.doesNotThrow(() => assertLodsDecrease("bench", [l0, l1, l2]));
  for (const lod of [0, 1, 2]) {
    const extras = (await readGlb(join(dir, `bench.lod${lod}.glb`))).getRoot().getExtras() as { simplifier?: unknown };
    assert.equal(extras.simplifier, undefined, `lod${lod}: the record lives in simplify.json, not in the glb`);
  }
  const roots = (await readGlb(join(dir, "bench.lod0.glb"))).getRoot().listScenes()[0]?.listChildren() ?? [];
  assert.deepEqual(roots.map((n) => n.getName()), ["bench"], "Tripo output is wrapped in a root node named after the prop");
  assert.deepEqual(roots[0]?.listChildren().map((n) => n.getName()), ["tripo_node_test"]);
});

function quadDoc(name: string): { doc: GltfDocument; node: ReturnType<GltfDocument["createNode"]>; prim: ReturnType<GltfDocument["createPrimitive"]> } {
  const doc = new GltfDocument();
  const buffer = doc.createBuffer();
  const acc = (type: "VEC2" | "VEC3", a: number[]) => doc.createAccessor().setType(type).setArray(new Float32Array(a)).setBuffer(buffer);
  const prim = doc
    .createPrimitive()
    .setAttribute("POSITION", acc("VEC3", [0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0]))
    .setAttribute("TEXCOORD_0", acc("VEC2", [0, 1, 1, 1, 1, 0, 0, 0]))
    .setIndices(doc.createAccessor().setType("SCALAR").setArray(new Uint16Array([0, 1, 2, 0, 2, 3])).setBuffer(buffer));
  const node = doc.createNode(name).setMesh(doc.createMesh(name).addPrimitive(prim));
  doc.createScene().addChild(node);
  return { doc, node, prim };
}

async function noise(w: number, h: number, format: "jpeg" | "png" | "webp"): Promise<Uint8Array> {
  const raw = Buffer.alloc(w * h * 3);
  for (let i = 0; i < raw.length; i++) raw[i] = (i * 2654435761) >>> 24;
  const img = sharp(raw, { raw: { width: w, height: h, channels: 3 } });
  return new Uint8Array(await (format === "jpeg" ? img.jpeg() : format === "png" ? img.png() : img.webp()).toBuffer());
}

test("targetSize fits maxSize and snaps to multiples of 4; resize is deterministic", () => {
  assert.deepEqual(targetSize(4096, 4096, 2048), [2048, 2048]);
  assert.deepEqual(targetSize(616, 154, "keep"), [616, 156]);
  assert.deepEqual(targetSize(3000, 1001, 2048), [2048, 684]);
  assert.deepEqual(targetSize(2, 2, "keep"), [4, 4]);
  const src = new Uint8Array(10 * 6 * 4).map((_, i) => (i * 37) % 256);
  const a = resizeRgba(src, 10, 6, 4, 4);
  assert.equal(a.length, 4 * 4 * 4);
  assert.deepEqual(a, resizeRgba(src, 10, 6, 4, 4));
  const flat = new Uint8Array(8 * 8 * 4).fill(200);
  assert.ok(resizeRgba(flat, 8, 8, 4, 4).every((v) => v === 200), "flat colour preserved");
});

test("4096x4096 JPEG baseColor → ETC1S sRGB KTX2 at <= 1024 (prop LOD0), multiple of 4", { timeout: 300_000 }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "opt-jpeg-"));
  const { doc, prim } = quadDoc("bench");
  const tex = doc.createTexture("albedo").setMimeType("image/jpeg").setImage(await noise(4096, 4096, "jpeg"));
  prim.setMaterial(doc.createMaterial("m").setBaseColorTexture(tex));
  const src = join(dir, "bench.glb");
  await (await createIO()).write(src, doc);
  await optimizeAsset(src, join(dir, "out.glb"), "prop", 0);
  const out = await readGlb(join(dir, "out.glb"));
  assertKtx2(out, "jpeg");
  const info = ktx2Info(out.getRoot().listTextures()[0]?.getImage() as Uint8Array);
  assert.ok(info.width <= 1024 && info.height <= 1024, `${info.width}x${info.height}`);
  assert.equal(info.width % 4, 0);
  assert.equal(info.height % 4, 0);
  assert.equal(info.colorModel, KTX2_MODEL.ETC1S);
  assert.equal(info.transfer, KTX2_TRANSFER.SRGB);
});

test("metallicRoughness (WebP) → ETC1S, normal map → UASTC, both linear; odd sizes snapped", { timeout: 300_000 }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "opt-data-"));
  const { doc, prim } = quadDoc("bench");
  const orm = doc.createTexture("orm").setMimeType("image/webp").setImage(await noise(130, 66, "webp"));
  const nrm = doc.createTexture("nrm").setMimeType("image/png").setImage(await noise(63, 63, "png"));
  prim.setMaterial(doc.createMaterial("m").setMetallicRoughnessTexture(orm).setOcclusionTexture(orm).setNormalTexture(nrm));
  const src = join(dir, "bench.glb");
  await (await createIO()).write(src, doc);
  await optimizeAsset(src, join(dir, "out.glb"), "prop", 0);
  const out = await readGlb(join(dir, "out.glb"));
  assertKtx2(out, "data");
  const mat = out.getRoot().listMaterials()[0];
  for (const [t, model] of [[mat?.getMetallicRoughnessTexture(), KTX2_MODEL.ETC1S], [mat?.getNormalTexture(), KTX2_MODEL.UASTC]] as const) {
    const info = ktx2Info(t?.getImage() as Uint8Array);
    assert.equal(info.colorModel, model, t?.getName() ?? "");
    assert.equal(info.transfer, KTX2_TRANSFER.LINEAR, t?.getName() ?? "");
  }
  const ormInfo = ktx2Info(mat?.getMetallicRoughnessTexture()?.getImage() as Uint8Array);
  assert.deepEqual([ormInfo.width, ormInfo.height], [132, 68]);
});

test("instancing never swallows named nodes outside the match pattern", async () => {
  const dir = mkdtempSync(join(tmpdir(), "opt-inst-"));
  const { doc, node } = quadDoc("ESC-C1");
  const twin = doc.createNode("ESC-C2").setMesh(node.getMesh()).setTranslation([5, 0, 0]);
  doc.getRoot().listScenes()[0]?.addChild(twin);
  const group = doc.createNode("SHELL-baffles");
  doc.getRoot().listScenes()[0]?.addChild(group);
  const baffle = doc.createMesh("SHELL-baffle").addPrimitive(node.getMesh()?.listPrimitives()[0]?.clone() as ReturnType<GltfDocument["createPrimitive"]>);
  for (let i = 0; i < 3; i++) group.addChild(doc.createNode(`SHELL-baffle-000${i}`).setMesh(baffle).setTranslation([0, 3, i]));
  const src = join(dir, "shell.glb");
  await (await createIO()).write(src, doc);
  const r = await optimizeAsset(src, join(dir, "out.glb"), "shell", 0);
  const out = await readGlb(join(dir, "out.glb"));
  const names = nodeNames(out);
  assert.ok(names.includes("ESC-C1") && names.includes("ESC-C2"), names.join(","));
  for (const n of ["ESC-C1", "ESC-C2"]) {
    assert.equal(out.getRoot().listNodes().find((x) => x.getName() === n)?.getExtension("EXT_mesh_gpu_instancing"), null, n);
  }
  assert.ok(names.includes("SHELL-baffle-instances"));
  assert.equal(r.triangles, 5 * 2, "two anchors, three blades");
});

test("assertLodsDecrease: LOD1 <= LOD0, LOD2 < LOD1 strictly above 500 triangles", () => {
  assert.doesNotThrow(() => assertLodsDecrease("a", [12, 12, 12]));
  assert.doesNotThrow(() => assertLodsDecrease("a", [2000, 1000, 400]));
  assert.doesNotThrow(() => assertLodsDecrease("a", [1999, 1999, 390]));
  assert.doesNotThrow(() => assertLodsDecrease("a", [1999, 1752, 390]));
  assert.throws(() => assertLodsDecrease("a", [2000, 1997, 1997]), /strictly/);
  assert.throws(() => assertLodsDecrease("a", [2000, 2001, 400]));
  assert.throws(() => assertLodsDecrease("a", [12, 14, 12]));
  assert.doesNotThrow(() => assertLodsDecrease("escalator", [516, 464, 464], true), "scripted: no strict LOD2");
  assert.throws(() => assertLodsDecrease("escalator", [516, 464, 470], true), /not increase/);
});

test("textureMaxSize: per LOD for props, per-prop override, scalar for other classes", () => {
  const cfg = loadOptimizeConfig(join(root, "config/optimize.yaml"));
  assert.deepEqual([0, 1, 2].map((l) => textureMaxSize(cfg, "prop", "bench", l)), [1024, 512, 256]);
  assert.deepEqual([0, 1, 2].map((l) => textureMaxSize(cfg, "prop", "ratangga-head", l)), [2048, 512, 256]);
  assert.equal(textureMaxSize(cfg, "shell", "shell", 0), 2048);
  assert.equal(textureMaxSize(cfg, "signage", "signage", 0), "keep");
  assert.throws(() => textureMaxSize(cfg, "prop", "bench", 3), /LOD 3/);
  const sizes = (id: string, map: "colour" | "normal" | "data") => [0, 1, 2].map((l) => textureMaxSize(cfg, "prop", id, l, map));
  assert.deepEqual(sizes("service-booth", "data"), [512, 512, 256], "mapMaxSize caps, it never enlarges");
  assert.deepEqual(sizes("service-booth", "normal"), [1024, 512, 256]);
  assert.deepEqual(sizes("planter", "normal"), [512, 512, 256]);
  assert.deepEqual(sizes("planter", "colour"), [1024, 512, 256]);
  assert.equal(textureMaxSize(cfg, "shell", "shell", 0, "data"), 2048);
});

test("centreOnFloor: puts the base on y = 0 and centres X/Z in the root node's children", () => {
  const { doc, node } = quadDoc("off");
  const root = doc.createNode("root").addChild(node);
  const scene = doc.getRoot().listScenes()[0]!;
  scene.removeChild(node);
  scene.addChild(root);
  node.setTranslation([3, 2, -1]);
  const { min } = centreOnFloor(doc, "off");
  assert.deepEqual([...min], [3, 2, -1]);
  const b = getBounds(scene);
  assert.deepEqual([b.min[0], b.min[1], b.max[0], b.max[1], b.min[2], b.max[2]], [-0.5, 0, 0.5, 1, 0, 0]);
  assert.deepEqual(root.getTranslation(), [0, 0, 0], "root keeps an identity transform");
});

test("simplifyRatio: class ratios, per-prop override, validated to one ratio per LOD", () => {
  const cfg = loadOptimizeConfig(join(root, "config/optimize.yaml"));
  assert.deepEqual([0, 1, 2].map((l) => simplifyRatio(cfg, "prop", "bench", l)), [1.0, 0.5, 0.2]);
  const over = { ...cfg, propOverrides: { "fig-x": { simplify: { ratios: [1.0, 0.4, 0.133] } } } };
  assert.deepEqual([0, 1, 2].map((l) => simplifyRatio(over, "prop", "fig-x", l)), [1.0, 0.4, 0.133]);
  assert.equal(textureMaxSize(over, "prop", "fig-x", 1), 512, "a ratios-only override keeps the class texture sizes");
  assert.equal(simplifyRatio(over, "shell", "fig-x", 0), 1.0, "overrides apply to props only");
  assert.throws(() => simplifyRatio(cfg, "prop", "bench", 3), /LOD 3/);
  const dir = mkdtempSync(join(tmpdir(), "opt-ratios-"));
  const yaml = readFileSync(join(root, "config/optimize.yaml"), "utf8");
  const bad = join(dir, "bad.yaml");
  writeFileSync(bad, `${yaml}\n  fig-x:\n    simplify:\n      ratios: [1.0, 0.4]\n`);
  assert.throws(() => loadOptimizeConfig(bad), /propOverrides.fig-x.simplify.ratios needs one ratio per LOD/);
  const good = join(dir, "good.yaml");
  writeFileSync(good, `${yaml}\n  fig-x:\n    simplify:\n      ratios: [1.0, 0.4, 0.133]\n`);
  assert.deepEqual(loadOptimizeConfig(good).propOverrides?.["fig-x"]?.simplify?.ratios, [1.0, 0.4, 0.133]);
});

test("per-LOD texture size: 4096 baseColor → 1024 / 512 / 256 for LOD0/1/2; no simplifier record without removed triangles", { timeout: 300_000 }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "opt-lodtex-"));
  const { doc, prim } = quadDoc("bench");
  prim.setMaterial(doc.createMaterial("m").setBaseColorTexture(doc.createTexture("albedo").setMimeType("image/jpeg").setImage(await noise(4096, 2048, "jpeg"))));
  const src = join(dir, "bench.glb");
  await (await createIO()).write(src, doc);
  for (const [lod, w] of [[0, 1024], [1, 512], [2, 256]] as const) {
    const r = await optimizeAsset(src, join(dir, `out${lod}.glb`), "prop", lod);
    const out = await readGlb(join(dir, `out${lod}.glb`));
    const info = ktx2Info(out.getRoot().listTextures()[0]?.getImage() as Uint8Array);
    assert.deepEqual([info.width, info.height], [w, w / 2], `lod${lod}`);
    const target = lod === 0 ? (budget.props.bench?.faces ?? 0) : Math.floor([1, 0.5, 0.2][lod]! * 2);
    assert.deepEqual(r.simplifier, { mode: "none", error: null, target, reached: 2 }, `lod${lod}`);
    assert.deepEqual(out.getRoot().getExtras(), {}, `lod${lod}: no extras`);
  }
});

test("config validation: Permissive may not be enabled below LOD2", () => {
  const dir = mkdtempSync(join(tmpdir(), "opt-cfg-perm-"));
  const p = join(dir, "bad.yaml");
  writeFileSync(p, readFileSync(join(root, "config/optimize.yaml"), "utf8").replace("permissiveLods: [2]", "permissiveLods: [1, 2]"));
  assert.throws(() => loadOptimizeConfig(p), /must be >= 2/);
});

test("config validation: per-LOD maxSize must match the LOD count", () => {
  const dir = mkdtempSync(join(tmpdir(), "opt-cfg-lod-"));
  const p = join(dir, "bad.yaml");
  writeFileSync(p, readFileSync(join(root, "config/optimize.yaml"), "utf8").replace("maxSize: [1024, 512, 256]", "maxSize: [1024, 512]"));
  assert.throws(() => loadOptimizeConfig(p), /maxSize/);
});

test("config validation rejects unsupported compress/format and oversized errors", () => {
  const dir = mkdtempSync(join(tmpdir(), "opt-cfg-"));
  const text = readFileSync(join(root, "config/optimize.yaml"), "utf8");
  for (const [from, to] of [
    ["compress: meshopt", "compress: draco"],
    ["format: ktx2", "format: png"],
    ["budgetErrors: [0.001, 0.005, 0.01, 0.02, 0.05]", "budgetErrors: [0.001, 1.0]"],
  ] as const) {
    const p = join(dir, "bad.yaml");
    writeFileSync(p, text.replaceAll(from, to));
    assert.throws(() => loadOptimizeConfig(p), /must be|must match|must be equal/, to);
  }
});

test("shell lightmap stays on TEXCOORD_1 (occlusion texCoord 1) as UASTC linear", { timeout: 300_000 }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "opt-lightmap-"));
  const { doc, prim } = quadDoc("SHELL-floor");
  const uv1 = doc.createAccessor().setType("VEC2").setArray(new Float32Array([0, 0, 0.5, 0, 0.5, 0.5, 0, 0.5])).setBuffer(doc.getRoot().listBuffers()[0] ?? null);
  prim.setAttribute("TEXCOORD_1", uv1);
  const lm = doc.createTexture("lightmap-platform").setMimeType("image/png").setImage(await noise(64, 64, "png"));
  const mat = doc.createMaterial("mat.floor@platform").setOcclusionTexture(lm).setExtras({ lightMap: "lightmap-platform", lightMapTexCoord: 1, lightMapExposure: 16, materialToken: "mat.floor" });
  mat.getOcclusionTextureInfo()?.setTexCoord(1);
  prim.setMaterial(mat);
  const src = join(dir, "shell.glb");
  await (await createIO()).write(src, doc);
  await optimizeAsset(src, join(dir, "out.glb"), "shell", 0);
  const out = await readGlb(join(dir, "out.glb"));
  const p = out.getRoot().listMeshes()[0]?.listPrimitives()[0];
  assert.ok(p?.getAttribute("TEXCOORD_1"), "TEXCOORD_1 kept");
  const m = p?.getMaterial();
  assert.equal(m?.getOcclusionTextureInfo()?.getTexCoord(), 1);
  assert.deepEqual(m?.getExtras(), { lightMap: "lightmap-platform", lightMapTexCoord: 1, lightMapExposure: 16, materialToken: "mat.floor" });
  const info = ktx2Info(m?.getOcclusionTexture()?.getImage() as Uint8Array);
  assert.equal(info.colorModel, KTX2_MODEL.UASTC);
  assert.equal(info.transfer, KTX2_TRANSFER.LINEAR);
});

test("the shell keeps its metre coordinates only where a texture reads them", async () => {
  const dir = mkdtempSync(join(tmpdir(), "opt-metres-"));
  const { doc, node, prim } = quadDoc("SHELL-floor");
  const picture = doc.createTexture("floor").setMimeType("image/png").setImage(await noise(8, 8, "png"));
  node.getMesh()!.addPrimitive(prim.clone().setMaterial(doc.createMaterial("tiled").setBaseColorTexture(picture)));
  prim.setMaterial(doc.createMaterial("plain"));
  await (await createIO()).write(join(dir, "shell.glb"), doc);
  await optimizeAsset(join(dir, "shell.glb"), join(dir, "out.glb"), "shell", 0);
  const prims = (await readGlb(join(dir, "out.glb"))).getRoot().listMeshes()[0]!.listPrimitives();
  const used = Object.fromEntries(prims.map((p) => [p.getMaterial()!.getName(), p.getAttribute("TEXCOORD_0")!.getArray()!.some((v) => v !== 0)]));
  assert.deepEqual(used, { plain: false, tiled: true });
});

test("the shell's build lights the hidden faces of both levels", async () => {
  const dir = mkdtempSync(join(tmpdir(), "opt-hidden-"));
  const build = async (lightmap: Parameters<typeof lightHiddenFaces>[0], lit: boolean): Promise<Buffer> => {
    const doc = await bakedShell(lightmap);
    if (lit) await doc.transform(lightHiddenFaces(lightmap));
    await (await createIO()).write(join(dir, "shell.glb"), doc);
    await optimizeAsset(join(dir, "shell.glb"), join(dir, "out.glb"), "shell", 0);
    return readFileSync(join(dir, "out.glb"));
  };
  for (const level of ["lightmap-concourse", "lightmap-platform"] as const) assert.ok((await build(level, false)).equals(await build(level, true)), `${level}: as if the bake had lit them`);
});

interface Ktx2File {
  startTranscoding(): void;
  getImageTranscodedSizeInBytes(level: number, layer: number, face: number, format: number): number;
  transcodeImage(out: Uint8Array, level: number, layer: number, face: number, format: number, flags: number, channel0: number, channel1: number): void;
}

test("light map: beside a lamp no smaller size is darker than the light round it", async () => {
  const dir = mkdtempSync(join(tmpdir(), "opt-lamp-"));
  const { doc, prim } = quadDoc("SHELL-ceiling");
  const texels = new Uint8Array(64 * 64 * 4).map((_, i) => (i % 4 === 3 || [30, 31, 32].includes((i >> 2) % 64) ? 255 : 70));
  const image = new Uint8Array(await sharp(texels, { raw: { width: 64, height: 64, channels: 4 } }).png().toBuffer());
  prim.setMaterial(doc.createMaterial("m").setOcclusionTexture(doc.createTexture("lightmap-platform").setMimeType("image/png").setImage(image)));
  prim.setAttribute("TEXCOORD_1", prim.getAttribute("TEXCOORD_0"));
  await (await createIO()).write(join(dir, "shell.glb"), doc);
  await optimizeAsset(join(dir, "shell.glb"), join(dir, "out.glb"), "shell", 0);
  const basis = (await new NodeBasisEncoder().init()) as unknown as { KTX2File: new (file: Uint8Array) => Ktx2File };
  const file = new basis.KTX2File((await readGlb(join(dir, "out.glb"))).getRoot().listTextures()[0]!.getImage()!);
  file.startTranscoding();
  const rgba = 13;
  const darkest = [0, 1, 2, 3, 4].map((level) => {
    const out = new Uint8Array(file.getImageTranscodedSizeInBytes(level, 0, 0, rgba));
    file.transcodeImage(out, level, 0, 0, rgba, 0, -1, -1);
    return Math.min(...out);
  });
  assert.ok(Math.min(...darkest) >= 68, `light 70 round the lamp; the darkest texel of each size: ${darkest.join(" ")}`);
});
