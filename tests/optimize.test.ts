import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Document as GltfDocument, type Document, type Texture } from "@gltf-transform/core";
import { countTriangles, createIO, nodeNames, readGlb } from "../scripts/lib/gltf.ts";
import { loadSourced } from "../scripts/lib/sourced.ts";
import { buildAll, loadOptimizeConfig, optimizeAsset, propSource } from "../scripts/optimize.ts";
import { buildSignage } from "../scripts/signage/build.ts";
import { loadSigns } from "../scripts/signage/render.ts";

const root = join(import.meta.dirname, "..");
const blender = process.env.BLENDER ?? "blender";
const hasBlender = spawnSync(blender, ["--version"], { stdio: "ignore" }).status === 0;

type Budget = { props: Record<string, { faces: number }> };
const budget = loadSourced(join(root, "config/budget.yaml")).plain as Budget;
const PROP_IDS = Object.keys(budget.props);

const RAW_SHELL = join(root, "work/raw/shell.glb");
const RAW_SIGNAGE = join(root, "work/raw/signage.glb");
const RAW_SENTINEL = join(root, "work/raw/placeholders/sign-frame.glb");

function ensureRaw(): boolean {
  if (hasBlender) {
    execFileSync("make", ["work/raw/shell.glb", "work/raw/signage.glb", "work/raw/placeholders/sign-frame.glb", `BLENDER=${blender}`], {
      cwd: root,
      stdio: "pipe",
      timeout: 900_000,
    });
  }
  return existsSync(RAW_SHELL) && existsSync(RAW_SIGNAGE) && existsSync(RAW_SENTINEL);
}

const rawReady = ensureRaw();

function usedExtensions(doc: Document): string[] {
  return doc.getRoot().listExtensionsUsed().map((e) => e.extensionName);
}

function assertKtx2(doc: Document, label: string): void {
  const textures: Texture[] = doc.getRoot().listTextures();
  for (const t of textures) assert.equal(t.getMimeType(), "image/ktx2", `${label}: texture ${t.getName()}`);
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
  assert.deepEqual(cfg.classes.shell.instance, { min: 2 });
  assert.deepEqual(cfg.classes.prop.instance, { min: 2 });
  assert.equal(cfg.classes.signage.textures.mode, "uastc");
  assert.equal(cfg.classes.signage.textures.maxSize, "keep");
  assert.equal(cfg.classes.shell.textures.maxSize, 2048);
  assert.equal(cfg.classes.prop.textures.maxSize, 2048);
  assert.equal(cfg.classes.prop.textures.mode, "etc1s");
  assert.equal(cfg.normalMode, "uastc");
});

test("prop source prefers raw/props over placeholders", () => {
  assert.match(propSource(root, "bench"), /work\/raw\/placeholders\/bench\.glb$/);
  assert.match(propSource(root, "bench", () => true), /raw\/props\/bench\.glb$/);
  assert.doesNotMatch(propSource(root, "bench", () => true), /work\//);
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
  assert.equal(ra.bytes, readFileSync(a).length);

  const doc = await readGlb(a);
  assert.ok(usedExtensions(doc).includes("EXT_meshopt_compression"));
  assert.equal(doc.getRoot().listTextures().length, signs.length);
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
  assert.equal(ra.triangles, signs.length * 2);
});

test("shell: instanced baffles, meshopt, triangle count and node names preserved", { skip: !rawReady, timeout: 600_000 }, async () => {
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
  for (const id of ["ESC-C1", "ESC-P4", "STR-C2", "STR-P5", "LFT-1", "GATE-1", "PSD-1", "PSD-2"]) assert.ok(names.has(id), id);

  const byName = (d: Document, n: string) => d.getRoot().listNodes().find((x) => x.getName() === n);
  const lift = byName(doc, "LFT-1");
  assert.deepEqual(lift?.getExtras(), byName(raw, "LFT-1")?.getExtras());
  const baffles = byName(doc, "SHELL-baffles");
  assert.ok(baffles, "SHELL-baffles node");
  assert.ok(baffles.getExtension("EXT_mesh_gpu_instancing"), "SHELL-baffles carries the instanced batch");
  assert.equal((baffles.getExtras() as { materialToken?: string }).materialToken, "mat.ceiling-baffle");
});

test("props: three LODs, non-increasing (strict above 500), LOD0 within face budget, deterministic", { skip: !rawReady, timeout: 600_000 }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "opt-props-"));
  for (const id of PROP_IDS) {
    const src = propSource(root, id);
    const tris: number[] = [];
    for (const lod of [0, 1, 2]) {
      const out = join(dir, `${id}.lod${lod}.glb`);
      const r = await optimizeAsset(src, out, "prop", lod);
      const doc = await readGlb(out);
      assert.ok(usedExtensions(doc).includes("EXT_meshopt_compression"), `${id} lod${lod}`);
      assertKtx2(doc, `${id} lod${lod}`);
      assert.ok(nodeNames(doc).includes(id), `${id} lod${lod}: root node name`);
      assert.equal(r.triangles, countTriangles(doc));
      tris.push(r.triangles);
    }
    const [l0, l1, l2] = tris as [number, number, number];
    const faces = budget.props[id]?.faces ?? 0;
    assert.ok(l0 > 0 && l0 <= faces, `${id}: lod0 ${l0} vs budget ${faces}`);
    if (l0 > 500) assert.ok(l0 > l1 && l1 > l2, `${id}: ${tris.join(" > ")}`);
    else assert.ok(l0 >= l1 && l1 >= l2, `${id}: ${tris.join(" >= ")}`);
  }
  const first = PROP_IDS[0] as string;
  const again = join(dir, "again.glb");
  await optimizeAsset(propSource(root, first), again, "prop", 1);
  assert.ok(readFileSync(again).equals(readFileSync(join(dir, `${first}.lod1.glb`))), "prop output differs between runs");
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
