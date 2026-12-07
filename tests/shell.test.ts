import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { type Document, getBounds, type Material, type Node } from "@gltf-transform/core";
import { PNG } from "pngjs";
import { parse } from "yaml";
import { countTriangles, nodeNames, readGlb } from "../scripts/lib/gltf.ts";
import type { EmissiveStrength } from "@gltf-transform/extensions";
import { KTX2_MODEL, KTX2_TRANSFER, ktx2Info } from "../scripts/optimize.ts";
import { loadSourced } from "../scripts/lib/sourced.ts";
import { run } from "./run.ts";

const root = join(import.meta.dirname, "..");
const blender = process.env.BLENDER ?? "blender";
const hasBlender = spawnSync(blender, ["--version"], { stdio: "ignore" }).status === 0;

const SHELL_NODES = [
  "SHELL-concourse-floor",
  "SHELL-concourse-ceiling",
  "SHELL-concourse-walls",
  "SHELL-platform-floor",
  "SHELL-platform-ceiling",
  "SHELL-platform-walls",
  "SHELL-trackbed-1",
  "SHELL-trackbed-2",
  "SHELL-psd-rail-1",
  "SHELL-psd-rail-2",
  "SHELL-stairs",
  "SHELL-baffles",
  "SHELL-rails",
  "SHELL-glass",
  "SHELL-steel",
  "SHELL-staff-door",
  "SHELL-staff-door-leaf",
  "SHELL-mirrors",
];

type Params = {
  box: { length: number; width: number };
  levels: { platform_ffl: number; concourse_ffl: number; concourse_height: number; slab: number };
  track: { bed_depth: number; centre_offset: number; gauge: number; rail_head_width: number };
  railings: { height: number };
  finishes: { wall_thickness: number };
  partition: { thickness: number; mirror_thickness: number; end_clearance: number; mirror_bottom: number; mirror_top: number };
  staff_door: { x: number; wall_side: number; width: number; height: number; swing_angle_deg: number };
  facilities: { id: string; level: string; x: number; z: number; length: number; width: number; rotation_deg: number }[];
  entrances: { id: string; escalators: string[] }[];
  lightmap: { exposure: number };
};
const params = loadSourced(join(root, "params/shell.yaml")).plain as Params;
const budget = parse(readFileSync(join(root, "config/budget.yaml"), "utf8")) as { shell_triangles: number };

const BUILD_TIMEOUT_MS = 1_800_000;

// One Blender build (with the ~8 min lightmap bake) shared by every test in this file. A failed build
// rejects here, so each test fails with the build output. Determinism of two full builds is covered
// by tests/reproducible.test.ts.
let shared: Promise<string> | null = null;
function sharedShell(): Promise<string> {
  shared ??= (async () => {
    const out = join(mkdtempSync(join(tmpdir(), "shell-")), "a.glb");
    await run("make", ["shell", `SHELL_OUT=${out}`, `BLENDER=${blender}`], root, BUILD_TIMEOUT_MS);
    if (!existsSync(out)) throw new Error(`make shell exited 0 but wrote no ${out}`);
    return out;
  })();
  return shared;
}

test("headless Blender builds the station shell", { skip: !hasBlender, timeout: BUILD_TIMEOUT_MS + 60_000 }, async () => {
  const doc = await readGlb(await sharedShell());
  const names = new Set(nodeNames(doc));
  for (const n of SHELL_NODES) assert.ok(names.has(n), `missing node ${n}`);
  for (const id of [...params.facilities.map((f) => f.id), "PSD-1", "PSD-2"]) {
    assert.ok(names.has(id), `missing facility empty ${id}`);
  }
  // Street entrance anchors: centre of their ESC-C pair at street level (concourse_ffl + concourse_height + slab).
  const street = params.levels.concourse_ffl + params.levels.concourse_height + params.levels.slab;
  for (const e of params.entrances) {
    const node = doc.getRoot().listNodes().find((n) => n.getName() === e.id);
    assert.ok(node, `missing entrance anchor ${e.id}`);
    const pair = e.escalators.map((id) => params.facilities.find((f) => f.id === id)!);
    const want = [pair[0]!.x, street, (pair[0]!.z + pair[1]!.z) / 2];
    assert.deepEqual(node.getTranslation().map((v) => +v.toFixed(4)), want, e.id);
  }

  const scene = doc.getRoot().getDefaultScene() ?? doc.getRoot().listScenes()[0];
  assert.ok(scene, "no scene");
  const { min, max } = getBounds(scene);
  assert.ok(Math.abs(max[0] - min[0] - params.box.length) <= 0.01, `X extent ${max[0] - min[0]}`);
  assert.ok(Math.abs(max[2] - min[2] - params.box.width) <= 0.01, `Z extent ${max[2] - min[2]}`);

  const tris = countTriangles(doc);
  assert.ok(tris > 0, "no triangles");
  assert.ok(tris <= budget.shell_triangles, `${tris} triangles > ${budget.shell_triangles}`);
});

test("baffles share one mesh across nodes", { skip: !hasBlender, timeout: BUILD_TIMEOUT_MS + 60_000 }, async () => {
  const doc = await readGlb(await sharedShell());
  const parent = doc.getRoot().listNodes().find((n) => n.getName() === "SHELL-baffles");
  assert.ok(parent);
  const meshes = new Set(parent.listChildren().map((c) => c.getMesh()));
  assert.ok(parent.listChildren().length > 1);
  assert.equal(meshes.size, 1);
});

function nodeBounds(doc: Document, name: string): { min: number[]; max: number[] } {
  const n = doc.getRoot().listNodes().find((x) => x.getName() === name);
  assert.ok(n, `missing node ${name}`);
  return getBounds(n);
}

test("rails: top at -bed_depth on both tracks, nothing above the car floor line", { skip: !hasBlender, timeout: BUILD_TIMEOUT_MS + 60_000 }, async () => {
  const doc = await readGlb(await sharedShell());
  const { track, levels } = params;
  const railTop = levels.platform_ffl - track.bed_depth;
  const rails = nodeBounds(doc, "SHELL-rails");
  assert.equal(+rails.max[1]!.toFixed(4), railTop);
  const outer = track.centre_offset + (track.gauge + 2 * track.rail_head_width) / 2;
  assert.equal(+rails.max[2]!.toFixed(4), +outer.toFixed(4));
  assert.equal(+rails.min[2]!.toFixed(4), +(-outer).toFixed(4));
  for (const name of ["SHELL-trackbed-1", "SHELL-trackbed-2"]) assert.ok(nodeBounds(doc, name).max[1]! < railTop, `${name} above rail top`);
});

test("railings, ticket office and staff door: one glass and one steel mesh, door leaf node at its hinge", { skip: !hasBlender, timeout: BUILD_TIMEOUT_MS + 60_000 }, async () => {
  const doc = await readGlb(await sharedShell());
  const { levels, staff_door: d } = params;
  for (const name of ["SHELL-glass", "SHELL-steel"]) {
    const prims = node(doc, name).getMesh()?.listPrimitives() ?? [];
    assert.equal(prims.length, 1, `${name}: one primitive (merged by material)`);
  }
  const glass = nodeBounds(doc, "SHELL-glass");
  assert.equal(+glass.min[1]!.toFixed(4), levels.concourse_ffl, "railing glass stands on the concourse floor");
  const voids = params.facilities.filter((f) => /^(ESC|STR)-P/.test(f.id));
  assert.ok(glass.min[0]! < Math.min(...voids.map((f) => f.x)) && glass.max[0]! > Math.max(...voids.map((f) => f.x)));

  const door = node(doc, "SHELL-staff-door");
  const hz = params.box.width / 2 - params.finishes.wall_thickness;
  assert.deepEqual(door.getTranslation().map((v) => +v.toFixed(4)), [d.x - d.width / 2, levels.concourse_ffl, d.wall_side * hz].map((v) => +v.toFixed(4)));
  assert.deepEqual(door.getExtras(), { hingeAxis: "y", swingAngleDeg: d.wall_side * d.swing_angle_deg, restState: "closed" });
  const leaf = nodeBounds(doc, "SHELL-staff-door-leaf");
  assert.deepEqual([leaf.max[0]! - leaf.min[0]!, leaf.max[1]! - leaf.min[1]!].map((v) => +v.toFixed(4)), [d.width, d.height]);
});

test("partition mirrors: both faces of the centreline wall, clear of every platform facility", { skip: !hasBlender, timeout: BUILD_TIMEOUT_MS + 60_000 }, async () => {
  const doc = await readGlb(await sharedShell());
  const q = params.partition;
  const m = nodeBounds(doc, "SHELL-mirrors");
  const face = q.thickness / 2 + q.mirror_thickness;
  assert.deepEqual([m.min[2], m.max[2]].map((v) => +v!.toFixed(4)), [-face, face], "mirrors on both faces");
  assert.deepEqual([m.min[1], m.max[1]].map((v) => +v!.toFixed(4)), [q.mirror_bottom, q.mirror_top]);
  const prim = node(doc, "SHELL-mirrors").getMesh()!.listPrimitives()[0]!;
  const pos = prim.getAttribute("POSITION")!;
  const v = [0, 0, 0];
  for (let i = 0; i < pos.getCount(); i++) {
    pos.getElement(i, v);
    for (const f of params.facilities.filter((x) => x.level === "platform")) {
      const [hx, hz] = f.rotation_deg % 180 === 0 ? [f.length / 2, f.width / 2] : [f.width / 2, f.length / 2];
      const inX = Math.abs(v[0]! - f.x) < hx + q.end_clearance - 1e-6;
      const inZ = Math.abs(v[2]! - f.z) < hz;
      assert.ok(!(inX && inZ), `mirror vertex x ${v[0]} within end_clearance of ${f.id}`);
    }
  }
});

const LIGHTMAPPED: Record<string, "platform" | "concourse"> = {
  "SHELL-trackbed-1": "platform",
  "SHELL-trackbed-2": "platform",
  "SHELL-platform-floor": "platform",
  "SHELL-platform-walls": "platform",
  "SHELL-platform-ceiling": "platform",
  "SHELL-concourse-floor": "concourse",
  "SHELL-concourse-walls": "concourse",
  "SHELL-concourse-ceiling": "concourse",
};

function node(doc: Document, name: string): Node {
  const n = doc.getRoot().listNodes().find((x) => x.getName() === name);
  assert.ok(n, `missing node ${name}`);
  return n;
}

function lightmappedMaterials(doc: Document): Map<Material, string> {
  const owner = new Map<Material, string>();
  for (const [name, level] of Object.entries(LIGHTMAPPED)) {
    const prims = node(doc, name).getMesh()?.listPrimitives() ?? [];
    assert.ok(prims.length > 0, `${name}: no primitives`);
    for (const prim of prims) {
      assert.ok(prim.getAttribute("TEXCOORD_1"), `${name}: no TEXCOORD_1`);
      const mat = prim.getMaterial();
      assert.ok(mat, `${name}: no material`);
      const prev = owner.get(mat);
      assert.ok(prev === undefined || prev === level, `${mat.getName()} shared by ${prev} and ${level}`);
      owner.set(mat, level);
      const tex = mat.getOcclusionTexture();
      assert.ok(tex, `${mat.getName()}: no occlusionTexture`);
      assert.equal(mat.getOcclusionTextureInfo()?.getTexCoord(), 1, `${mat.getName()}: occlusion texCoord`);
      assert.equal(tex.getName(), `lightmap-${level}`, `${mat.getName()}: lightmap image`);
      const extras = mat.getExtras() as { lightMap?: string; lightMapTexCoord?: number; lightMapExposure?: number; materialToken?: string };
      assert.equal(extras.lightMap, `lightmap-${level}`, `${mat.getName()}: extras.lightMap`);
      assert.equal(extras.lightMapTexCoord, 1, `${mat.getName()}: extras.lightMapTexCoord`);
      assert.equal(extras.lightMapExposure, params.lightmap.exposure, `${mat.getName()}: extras.lightMapExposure`);
      assert.equal(mat.getName(), `${extras.materialToken}@${level}`, `${mat.getName()}: extras.materialToken`);
    }
  }
  return owner;
}

// Bake grain: RMS (8-bit) of texel minus its 3x3 mean over lit texels whose 5x5 neighbourhood is lit and
// whose 3x3 mean is within 3 of the 9x9 mean (flat, no edges). 64 spp undenoised measured 16.9 / 7.2.
const GRAIN_MAX = 3;
function grainRms(pngPath: string): number {
  const png = PNG.sync.read(readFileSync(pngPath));
  const { width: w, height: h } = png;
  const g = (x: number, y: number): number => png.data[(Math.min(h - 1, Math.max(0, y)) * w + Math.min(w - 1, Math.max(0, x))) * 4] ?? 0;
  const mean = (x: number, y: number, r: number, f: (v: number) => number = (v) => v): number => {
    let sum = 0;
    for (let dy = -r; dy <= r; dy++) for (let dx = -r; dx <= r; dx++) sum += f(g(x + dx, y + dy));
    return sum / (2 * r + 1) ** 2;
  };
  let sq = 0;
  let n = 0;
  for (let y = 0; y < h; y += 2) {
    for (let x = 0; x < w; x += 2) {
      if (mean(x, y, 2, (v) => (v > 8 ? 1 : 0)) < 1) continue;
      const m3 = mean(x, y, 1);
      if (Math.abs(m3 - mean(x, y, 4)) >= 3) continue;
      sq += (g(x, y) - m3) ** 2;
      n++;
    }
  }
  assert.ok(n > 10_000, `${pngPath}: too few flat lit texels (${n})`);
  return Math.sqrt(sq / n);
}

function lightmapTextures(doc: Document): string[] {
  return doc
    .getRoot()
    .listTextures()
    .map((t) => t.getName())
    .filter((n) => n.startsWith("lightmap-"))
    .sort();
}

test("shell bakes one lightmap per level, wired as occlusion on TEXCOORD_1", { skip: !hasBlender, timeout: BUILD_TIMEOUT_MS + 60_000 }, async () => {
  const out = await sharedShell();
  const doc = await readGlb(out);
  lightmappedMaterials(doc);
  assert.deepEqual(lightmapTextures(doc), ["lightmap-concourse", "lightmap-platform"]);
  for (const t of doc.getRoot().listTextures().filter((x) => x.getName().startsWith("lightmap-"))) {
    assert.equal(t.getMimeType(), "image/png");
    assert.deepEqual(t.getSize(), [2048, 2048], t.getName());
  }
  for (const level of ["platform", "concourse"]) {
    const png = join(out, "..", `lightmap-${level}.png`);
    assert.ok(existsSync(png), `lightmap-${level}.png`);
    const grain = grainRms(png);
    assert.ok(grain <= GRAIN_MAX, `lightmap-${level}: grain RMS ${grain.toFixed(2)} > ${GRAIN_MAX}`);
  }

  const baffle = node(doc, "SHELL-baffle-0000").getMesh()?.listPrimitives()[0];
  assert.equal(baffle?.getAttribute("TEXCOORD_1") ?? null, null, "baffles carry no lightmap UVs");

  const led = node(doc, "SHELL-led-strips").getMesh()?.listPrimitives()[0]?.getMaterial();
  assert.equal(led?.getName(), "mat.led-strip");
  const [r, g, b] = led?.getEmissiveFactor() ?? [0, 0, 0];
  assert.ok(r === 1 && g <= r && b < g && g > 0.98 && b > 0.95, `6500 K cool white (#FFFEFA), got ${[r, g, b].join(",")}`);
  const strength = led?.getExtension<EmissiveStrength>("KHR_materials_emissive_strength");
  assert.equal(strength?.getEmissiveStrength(), 2);
});

test("committed dist/shell.glb carries KTX2 UASTC linear lightmaps on TEXCOORD_1", { skip: !existsSync(join(root, "dist/shell.glb")) }, async () => {
  const doc = await readGlb(join(root, "dist/shell.glb"));
  lightmappedMaterials(doc);
  assert.deepEqual(lightmapTextures(doc), ["lightmap-concourse", "lightmap-platform"]);
  for (const t of doc.getRoot().listTextures().filter((x) => x.getName().startsWith("lightmap-"))) {
    assert.equal(t.getMimeType(), "image/ktx2");
    const info = ktx2Info(t.getImage() as Uint8Array);
    assert.equal(info.colorModel, KTX2_MODEL.UASTC, t.getName());
    assert.equal(info.transfer, KTX2_TRANSFER.LINEAR, t.getName());
    assert.ok(info.width <= 2048 && info.height <= 2048, `${info.width}x${info.height}`);
  }
});

// The queue line is cells of the platform floor's top surface (scripts/blender/common.py slab inlays), so the
// lightmap unwrap keeps it inside the floor top's UV island and it gets the floor's irradiance. A separate decal
// mesh got its own sub-texel island and baked dark brown next to the PSD.
test("committed dist/shell.glb: queue line lies inside the platform floor's lightmap patch", { skip: !existsSync(join(root, "dist/shell.glb")) }, async () => {
  const floor = node(await readGlb(join(root, "dist/shell.glb")), "SHELL-platform-floor").getMesh()?.listPrimitives() ?? [];
  const topUv = (material: string): { min: number[]; max: number[] } => {
    const prim = floor.find((p) => p.getMaterial()?.getName().startsWith(material));
    const uv = prim?.getAttribute("TEXCOORD_1");
    const nor = prim?.getAttribute("NORMAL");
    assert.ok(uv && nor, `${material}: TEXCOORD_1 and NORMAL`);
    const min = [Infinity, Infinity];
    const max = [-Infinity, -Infinity];
    for (let i = 0; i < uv.getCount(); i++) {
      if (nor.getElement(i, [0, 0, 0])[1]! < 0.9) continue;
      const [u, v] = uv.getElement(i, [0, 0]) as [number, number];
      [min[0], min[1], max[0], max[1]] = [Math.min(min[0]!, u), Math.min(min[1]!, v), Math.max(max[0]!, u), Math.max(max[1]!, v)];
    }
    return { min, max };
  };
  const line = topUv("mat.queue-line");
  const top = topUv("mat.floor-platform");
  for (const i of [0, 1]) assert.ok(line.min[i]! >= top.min[i]! - 1e-4 && line.max[i]! <= top.max[i]! + 1e-4, `axis ${i}: queue line [${line.min[i]}, ${line.max[i]}] outside floor top [${top.min[i]}, ${top.max[i]}]`);
});
