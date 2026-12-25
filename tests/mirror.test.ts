import { test } from "node:test";
import assert from "node:assert/strict";
import { join } from "node:path";
import { readGlb } from "../scripts/lib/gltf.ts";

type V3 = [number, number, number];
const near = (got: number[], want: number[], what: string) => want.forEach((v, i) => assert.ok(Math.abs(got[i]! - v) < 1e-5, `${what}: ${got.join(", ")} is not ${want.join(", ")}`));

// +Z is east, +X north. Sources of the sides: platform/docs/research/station-mirror.md; the tracks: params/shell.yaml `track`.
test("committed shell: every entrance, track, stair and escalator is on its own side", async () => {
  const nodes = (await readGlb(join(import.meta.dirname, "../dist/shell.glb"))).getRoot().listNodes();
  const at = new Map(nodes.map((n) => [n.getName(), n.getTranslation()]));
  const side = (name: string) => Math.sign(at.get(name)![2]);
  assert.deepEqual(["ENT-A", "ENT-B", "PSD-1", "ESC-P1", "ESC-P2"].map(side), [-1, -1, -1, -1, -1], "west");
  assert.deepEqual(["ENT-C", "ENT-D", "ENT-E", "ENT-F", "PSD-2", "STR-P1", "STR-P2"].map(side), [1, 1, 1, 1, 1, 1, 1], "east");
  assert.ok(at.get("ENT-A")![0] < at.get("ENT-B")![0], "+X is north");
  // The steps themselves: on the platform there are only those of STR-P1..P3, and STR-P3 stands in the middle.
  const stairs = nodes.find((n) => n.getName() === "SHELL-stairs")!;
  const m = stairs.getWorldMatrix();
  const steps: number[] = [];
  for (const prim of stairs.getMesh()!.listPrimitives()) {
    const p = prim.getAttribute("POSITION")!;
    for (let i = 0; i < p.getCount(); i++) {
      const [x, y, z] = p.getElement(i, [] as number[]) as V3;
      if (m[5] * y + m[13] < 4.9 && m[0] * x + m[12] < 10) steps.push(m[10] * z + m[14]);
    }
  }
  near([steps.reduce((a, b) => Math.min(a, b)), steps.reduce((a, b) => Math.max(a, b))].map((v) => Math.round(v * 100) / 100), [-0.2, 1.8], "steps of STR-P1 and STR-P2");
});
