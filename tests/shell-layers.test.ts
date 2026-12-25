import { test } from "node:test";
import assert from "node:assert/strict";
import { join } from "node:path";
import { type Node, type mat4 } from "@gltf-transform/core";
import { readGlb } from "../scripts/lib/gltf.ts";
import { loadOptimizeConfig } from "../scripts/optimize.ts";

// Heights (world Y, m) of the upward faces of one material of a named node; the optimizer may move the mesh to an
// unnamed child.
function tops(node: Node, material: string): number[] {
  const out = new Set<number>();
  for (const n of [node, ...node.listChildren().filter((c) => c.getName() === "")]) {
    const w: mat4 = n.getWorldMatrix();
    for (const p of n.getMesh()?.listPrimitives() ?? []) {
      if (p.getMaterial()?.getName() !== material) continue;
      const pos = p.getAttribute("POSITION")!, index = p.getIndices()!;
      for (let t = 0; t < index.getCount(); t += 3) {
        const [a, b, c] = [0, 1, 2].map((k) => {
          const v = pos.getElement(index.getScalar(t + k), [] as number[]);
          return [0, 1, 2].map((r) => w[r]! * v[0]! + w[4 + r]! * v[1]! + w[8 + r]! * v[2]! + w[12 + r]!);
        }) as [number[], number[], number[]];
        const flat = Math.abs(a[1]! - b[1]!) < 1e-5 && Math.abs(a[1]! - c[1]!) < 1e-5;
        const up = (b[2]! - a[2]!) * (c[0]! - a[0]!) - (b[0]! - a[0]!) * (c[2]! - a[2]!);
        if (flat && up > 1e-6) out.add(Math.round(a[1]! * 1e5) / 1e5);
      }
    }
  }
  return [...out];
}

// Each stack from the floor up (params/shell.yaml: band 4 mm, guide 8 mm, warning strip 10 mm, marking 5 mm proud).
// Position quantization must keep the order, or the layers z-fight or sink under the floor (config/optimize.yaml
// positionBits). 1 mm: a quarter of the smallest designed step.
const STACKS: { name: string; near: number; layers: [node: string, material: string][] }[] = [
  { name: "pavement", near: 17.55, layers: [["SHELL-pavement", "mat.paving"], ["SHELL-pavement", "mat.queue-line"]] },
  { name: "entrance A pavement", near: 17.55, layers: [["SHELL-pavement", "mat.paving"], ["SHELL-entrance-A", "mat.queue-line"]] },
  { name: "entrance B pavement", near: 17.55, layers: [["SHELL-pavement", "mat.paving"], ["SHELL-entrance-B", "mat.queue-line"]] },
  { name: "road", near: 17.4, layers: [["SHELL-road", "mat.asphalt"], ["SHELL-road", "mat.road-marking"]] },
  { name: "street plinths", near: 18, layers: [["SHELL-plinths", "mat.track-slab"], ["SHELL-tactile", "mat.queue-line"]] },
  ...["SHELL-concourse-floor", "SHELL-passage-floor"].map((floor) => ({
    name: floor, near: 8, layers: [[floor, "mat.floor-concourse@concourse"], ["SHELL-floor-bands", "mat.floor-band"], ["SHELL-floor-bands", "mat.tactile-guide"], ["SHELL-tactile", "mat.queue-line"]] as [string, string][],
  })),
  { name: "platform", near: 0, layers: [["SHELL-platform-floor", "mat.floor-platform@platform"], ["SHELL-floor-bands", "mat.floor-band"], ["SHELL-floor-bands", "mat.tactile-guide"], ["SHELL-tactile", "mat.queue-line"]] },
];

// Each on a grid of its own, a wall and the ceiling over it came out 2 to 5 mm apart, and the background shone through the slit.
test("committed shell: the parts that meet stand on one grid, so no slit opens between them", async () => {
  const { step, match } = loadOptimizeConfig(join(import.meta.dirname, "../config/optimize.yaml")).classes.shell.sharedGrid!;
  const nodes = (await readGlb(join(import.meta.dirname, "../dist/shell.glb"))).getRoot().listNodes().filter((n) => new RegExp(match).test(n.getName()));
  assert.equal(nodes.length, 13);
  for (const node of nodes) {
    const w = node.getWorldMatrix();
    let worst = 0;
    for (const p of node.getMesh()!.listPrimitives()) {
      const pos = p.getAttribute("POSITION")!;
      for (let i = 0; i < pos.getCount(); i++) {
        const v = pos.getElement(i, [] as number[]);
        for (const r of [0, 1, 2]) {
          const at = (w[r]! * v[0]! + w[4 + r]! * v[1]! + w[8 + r]! * v[2]! + w[12 + r]!) / step;
          worst = Math.max(worst, Math.abs(at - Math.round(at)));
        }
      }
    }
    assert.ok(worst < 0.02, `${node.getName()}: ${worst.toFixed(2)} of a step beside the grid`);
  }
});

test("committed shell: strips, bands and road markings stay proud of their floor and of each other", async () => {
  const nodes = (await readGlb(join(import.meta.dirname, "../dist/shell.glb"))).getRoot().listNodes();
  for (const s of STACKS) {
    let below: { label: string; top: number } | undefined;
    for (const [name, material] of s.layers) {
      const node = nodes.find((n) => n.getName() === name);
      assert.ok(node, name);
      const ys = tops(node, material).filter((y) => Math.abs(y - s.near) < 0.05);
      assert.ok(ys.length > 0, `${s.name}: no top face of ${name} ${material}`);
      if (below) assert.ok(Math.min(...ys) - below.top >= 0.001, `${s.name}: ${name} ${material} at ${Math.min(...ys)} is not proud of ${below.label} at ${below.top}`);
      below = { label: `${name} ${material}`, top: Math.max(...ys) };
    }
  }
});
