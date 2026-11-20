import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { getBounds } from "@gltf-transform/core";
import { countTriangles, nodeNames, readGlb } from "../scripts/lib/gltf.ts";
import { loadSourced } from "../scripts/lib/sourced.ts";

const root = join(import.meta.dirname, "..");
const blender = process.env.BLENDER ?? "blender";
const hasBlender = spawnSync(blender, ["--version"], { stdio: "ignore" }).status === 0;

// Scripted props (params/props.yaml, here sign-frame) have no placeholder.
const IDS = ["ratangga-head", "ratangga-middle", "escalator", "ticket-gate", "psd-panel", "bench"];

type Budget = { props: Record<string, { faces: number; size: [number, number, number] }> };
type Params = { psd: { height: number; door_pitch: number } };

const loaded = loadSourced(join(root, "config/budget.yaml"));
const budget = loaded.plain as Budget;
const params = loadSourced(join(root, "params/shell.yaml")).plain as Params;

function build(dir: string): void {
  execFileSync("make", ["placeholders", `PLACEHOLDER_DIR=${dir}`, `BLENDER=${blender}`], {
    cwd: root,
    stdio: "pipe",
    timeout: 600_000,
  });
}

test("budget.yaml props are sourced and complete", () => {
  assert.deepEqual(loaded.issues, []);
  assert.deepEqual(Object.keys(budget.props).sort(), [...IDS, "sign-frame"].sort());
  const psd = budget.props["psd-panel"];
  assert.ok(psd);
  assert.equal(psd.size[0], params.psd.door_pitch);
  assert.equal(psd.size[1], params.psd.height);
});

test("placeholder props build, fit budgets and are deterministic", { skip: !hasBlender, timeout: 900_000 }, async () => {
  const a = mkdtempSync(join(tmpdir(), "ph-a-"));
  const b = mkdtempSync(join(tmpdir(), "ph-b-"));
  build(a);
  build(b);

  for (const id of IDS) {
    const spec = budget.props[id];
    assert.ok(spec, id);
    const path = join(a, `${id}.glb`);
    assert.ok(existsSync(path), `missing ${path}`);
    assert.ok(!existsSync(join(a, "sign-frame.glb")), "scripted sign-frame has no placeholder");
    const doc = await readGlb(path);
    assert.ok(nodeNames(doc).includes(id), `${id}: no root node named ${id}`);

    const tris = countTriangles(doc);
    assert.ok(tris > 0 && tris <= spec.faces, `${id}: ${tris} triangles vs budget ${spec.faces}`);

    const scene = doc.getRoot().getDefaultScene() ?? doc.getRoot().listScenes()[0];
    assert.ok(scene, `${id}: no scene`);
    const { min, max } = getBounds(scene);
    assert.ok(Math.abs(min[1] ?? 1) <= 1e-4, `${id}: base min y ${min[1]} must be 0`);
    assert.ok(Math.abs((min[0] ?? 0) + (max[0] ?? 0)) <= 1e-4 && Math.abs((min[2] ?? 0) + (max[2] ?? 0)) <= 1e-4, `${id}: centred on X/Z`);
    assert.ok((max[0] ?? 0) - (min[0] ?? 0) >= (max[2] ?? 0) - (min[2] ?? 0), `${id}: long side along X`);
    for (let i = 0; i < 3; i++) {
      const extent = (max[i] ?? 0) - (min[i] ?? 0);
      const want = spec.size[i] ?? 0;
      assert.ok(Math.abs(extent - want) <= 0.1 * want, `${id}: axis ${i} extent ${extent} vs ${want}`);
    }

    assert.equal(countTriangles(await readGlb(join(b, `${id}.glb`))), tris, `${id}: rebuild differs`);
    const sa = statSync(path).size;
    const sb = statSync(join(b, `${id}.glb`)).size;
    assert.ok(Math.abs(sa - sb) / sa <= 0.01, `${id}: sizes differ ${sa} vs ${sb}`);
  }
});

test("placeholder materials follow the DESIGN table", { skip: !hasBlender, timeout: 600_000 }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "ph-m-"));
  build(dir);
  const mats = async (id: string) => (await readGlb(join(dir, `${id}.glb`))).getRoot().listMaterials();

  const psd = await mats("psd-panel");
  const glass = psd.find((m) => m.getName() === "mat.psd-glass");
  assert.ok(glass, "psd glass material");
  assert.equal(glass.getAlphaMode(), "BLEND");
  assert.ok(Math.abs(glass.getBaseColorFactor()[3] - 0.25) < 1e-6);
  assert.equal(glass.getMetallicFactor(), 0);
  assert.ok(Math.abs(glass.getRoughnessFactor() - 0.05) < 1e-6);
  assert.ok(psd.some((m) => m.getName() === "mat.stainless"));

  for (const id of ["ratangga-head", "ratangga-middle"]) {
    const train = (await mats(id)).find((m) => m.getName() === "mat.train-body");
    assert.ok(train, `${id}: mat.train-body`);
    assert.ok(Math.abs(train.getMetallicFactor() - 1) < 1e-6);
    assert.ok(Math.abs(train.getRoughnessFactor() - 0.3) < 1e-6);
  }
  assert.ok(readFileSync(join(dir, "bench.glb")).length > 0);
});
