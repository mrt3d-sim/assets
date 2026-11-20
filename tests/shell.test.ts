import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { getBounds } from "@gltf-transform/core";
import { parse } from "yaml";
import { countTriangles, nodeNames, readGlb } from "../scripts/lib/gltf.ts";
import { loadSourced } from "../scripts/lib/sourced.ts";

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
];

type Params = { box: { length: number; width: number }; facilities: { id: string }[] };
const params = loadSourced(join(root, "params/shell.yaml")).plain as Params;
const budget = parse(readFileSync(join(root, "config/budget.yaml"), "utf8")) as { shell_triangles: number };

function buildShell(out: string): void {
  execFileSync("make", ["shell", `SHELL_OUT=${out}`, `BLENDER=${blender}`], {
    cwd: root,
    stdio: "pipe",
    timeout: 600_000,
  });
}

test("headless Blender builds a deterministic station shell", { skip: !hasBlender, timeout: 900_000 }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "shell-"));
  const a = join(dir, "a.glb");
  const b = join(dir, "b.glb");
  buildShell(a);
  buildShell(b);

  const doc = await readGlb(a);
  const names = new Set(nodeNames(doc));
  for (const n of SHELL_NODES) assert.ok(names.has(n), `missing node ${n}`);
  for (const id of [...params.facilities.map((f) => f.id), "PSD-1", "PSD-2"]) {
    assert.ok(names.has(id), `missing facility empty ${id}`);
  }

  const scene = doc.getRoot().getDefaultScene() ?? doc.getRoot().listScenes()[0];
  assert.ok(scene, "no scene");
  const { min, max } = getBounds(scene);
  assert.ok(Math.abs(max[0] - min[0] - params.box.length) <= 0.01, `X extent ${max[0] - min[0]}`);
  assert.ok(Math.abs(max[2] - min[2] - params.box.width) <= 0.01, `Z extent ${max[2] - min[2]}`);

  const tris = countTriangles(doc);
  assert.ok(tris > 0, "no triangles");
  assert.ok(tris <= budget.shell_triangles, `${tris} triangles > ${budget.shell_triangles}`);

  const trisB = countTriangles(await readGlb(b));
  assert.equal(trisB, tris);
  const sa = statSync(a).size;
  const sb = statSync(b).size;
  assert.ok(Math.abs(sa - sb) / sa <= 0.01, `sizes differ: ${sa} vs ${sb}`);
});

test("baffles share one mesh across nodes", { skip: !hasBlender, timeout: 600_000 }, async () => {
  const out = join(mkdtempSync(join(tmpdir(), "shell-")), "s.glb");
  buildShell(out);
  const doc = await readGlb(out);
  const parent = doc.getRoot().listNodes().find((n) => n.getName() === "SHELL-baffles");
  assert.ok(parent);
  const meshes = new Set(parent.listChildren().map((c) => c.getMesh()));
  assert.ok(parent.listChildren().length > 1);
  assert.equal(meshes.size, 1);
});
