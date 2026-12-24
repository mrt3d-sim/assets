import { test } from "node:test";
import assert from "node:assert/strict";
import { join } from "node:path";
import type { Document, Node } from "@gltf-transform/core";
import { readGlb } from "../scripts/lib/gltf.ts";
import { loadSourced } from "../scripts/lib/sourced.ts";
import { loadSigns } from "../scripts/signage/render.ts";

type V3 = [number, number, number];
type Range = [from: number, to: number];
const root = join(import.meta.dirname, "..");

interface Face {
  node: string;
  corners: [V3, V3, V3];
}

/** Every triangle in metres of the station. The optimizer may put the mesh of a node into an unnamed child. */
function facesOf(doc: Document): Face[] {
  return doc.getRoot().listNodes().flatMap((node: Node) => {
    const m = node.getWorldMatrix();
    return (node.getMesh()?.listPrimitives() ?? []).flatMap((prim) => {
      const [position, index] = [prim.getAttribute("POSITION")!, prim.getIndices()!];
      const at = (i: number): V3 => {
        const [x, y, z] = position.getElement(i, [] as number[]) as V3;
        return [0, 1, 2].map((r) => m[r]! * x + m[4 + r]! * y + m[8 + r]! * z + m[12 + r]!) as V3;
      };
      return Array.from({ length: index.getCount() / 3 }, (_, t) => {
        const c = [0, 1, 2].map((k) => index.getScalar(t * 3 + k));
        return { node: node.getName() || node.getParentNode()!.getName(), corners: c.map(at) as Face["corners"] };
      });
    });
  });
}

/** Twice the area as a vector that points out of the triangle's front. */
const cross = ([a, b, c]: Face["corners"]): V3 => {
  const [u, v] = [b.map((e, i) => e - a[i]!), c.map((e, i) => e - a[i]!)];
  return [u[1]! * v[2]! - u[2]! * v[1]!, u[2]! * v[0]! - u[0]! * v[2]!, u[0]! * v[1]! - u[1]! * v[0]!];
};

/** What is left of a polygon on one side of a line. */
const clip = (polygon: number[][], axis: number, at: number, side: number): number[][] => polygon.flatMap((p, i) => {
  const q = polygon[(i + 1) % polygon.length]!;
  const [dp, dq] = [(p[axis]! - at) * side, (q[axis]! - at) * side];
  const kept = dp >= 0 ? [p] : [];
  return dp * dq < 0 ? [...kept, p.map((v, k) => v + (dp / (dp - dq)) * (q[k]! - v))] : kept;
});

/** Square metres in the plane `at` of an axis, of the faces that look along `sign`, within a window of the two other axes in their order. */
function area(faces: Face[], nodes: RegExp, axis: number, at: number, sign: number, window: [Range, Range]): number {
  const others = [0, 1, 2].filter((k) => k !== axis);
  return faces.reduce((sum, { node, corners }) => {
    if (!nodes.test(node) || corners.some((c) => Math.abs(c[axis]! - at) > 0.01) || Math.sign(cross(corners)[axis]!) !== sign) return sum;
    let polygon = corners.map((c) => others.map((k) => c[k]!));
    window.forEach(([from, to], k) => { polygon = clip(clip(polygon, k, from, 1), k, to, -1); });
    return sum + Math.abs(polygon.reduce((s, p, i) => { const q = polygon[(i + 1) % polygon.length]!; return s + p[0]! * q[1]! - q[0]! * p[1]!; }, 0)) / 2;
  }, 0);
}

const shell = await readGlb(join(root, "dist/shell.glb"));
const faces = facesOf(shell);

type Area = { x0: number; x1: number; z0: number; z1: number };
type Placed = { id: string; x: number; z: number; rotation_deg: number; length: number; width: number };
const plan = loadSourced(join(root, "params/shell.yaml")).plain as {
  levels: { platform_ffl: number; concourse_ffl: number; concourse_height: number; street_datum: number };
  entrance: { plinth_thickness: number };
  facilities: (Placed & { kind: string; level: string })[];
  street_stairs: Omit<Placed, "id">[];
  entrances: { id: string; x: number; z: number; style?: string; passage: Area[]; plinth?: Area[]; canopies: Area[] }[];
};
const { concourse_ffl: floor, street_datum: street } = plan.levels;

// The plan names its sources (params/shell.yaml). These tests are red from a change of the plan until the station is baked again.
test("committed shell: every anchor stands where the plan has it", () => {
  const at = new Map(shell.getRoot().listNodes().map((n) => [n.getName(), n.getTranslation()]));
  const want = [
    ...plan.facilities.map((f) => ({ id: f.id, spot: [f.x, f.level === "platform" ? plan.levels.platform_ffl : floor, f.z] })),
    ...plan.entrances.map((e) => ({ id: e.id, spot: [e.x, street, e.z] })),
  ];
  const off = want.filter(({ id, spot }) => spot.some((v, i) => Math.abs(at.get(id)![i]! - v) >= 0.005));
  assert.deepEqual(off.map(({ id, spot }) => `${id} is at ${at.get(id)!.map((v) => v.toFixed(2)).join(", ")}, not ${spot.join(", ")}`), []);
});

test("committed shell: every stair to the street stands where the plan has it, its top step at the head", () => {
  const steps = faces.filter((f) => f.node === "SHELL-stairs").flatMap((f) => f.corners);
  for (const f of [...plan.facilities.filter((s) => s.kind === "stair" && s.level === "concourse"), ...plan.street_stairs.map((s) => ({ ...s, id: "the stair of C" }))]) {
    const turn = (f.rotation_deg * Math.PI) / 180, up = [Math.round(Math.cos(turn)), -Math.round(Math.sin(turn))] as const;
    const [hx, hz] = up[0] === 0 ? [f.width / 2, f.length / 2] : [f.length / 2, f.width / 2];
    const inside = steps.filter(([x, y, z]) => y > floor - 0.1 && Math.abs(x - f.x) < hx + 0.02 && Math.abs(z - f.z) < hz + 0.02);
    const span = [0, 1, 2].flatMap((k) => [inside.reduce((a, c) => Math.min(a, c[k]!), Infinity), inside.reduce((a, c) => Math.max(a, c[k]!), -Infinity)]);
    [f.x - hx, f.x + hx, floor, street, f.z - hz, f.z + hz].forEach((v, i) => assert.ok(Math.abs(span[i]! - v) < 0.02, `${f.id}: ${span.map((w) => w.toFixed(2)).join(", ")}`));
    for (const [x, , z] of inside.filter((c) => c[1] > street - 0.05)) assert.ok((x - f.x) * up[0] + (z - f.z) * up[1] > f.length / 2 - 0.4, `${f.id}: a top step at (${x.toFixed(2)}, ${z.toFixed(2)})`);
  }
});

test("committed shell: the shaft of C is closed on its sides, open to its link and through box roof, road and slab", () => {
  const c = plan.entrances.find((e) => e.id === "ENT-C")!;
  const [run, slab] = [c.passage[1]!, c.plinth![0]!];
  const [length, across, ceiling] = [run.x1 - run.x0, run.z1 - run.z0, floor + plan.levels.concourse_height];
  const [x, z]: Range[] = [[run.x0, run.x1], [run.z0, run.z1]];
  // The finished file rounds positions to 6 mm, so nothing may lie in the opening one centimetre from its edge.
  const [openX, openZ]: Range[] = [[run.x0 + 0.01, run.x1 - 0.01], [run.z0 + 0.01, run.z1 - 0.01]];
  const lining = /^SHELL-(passage|wells|plinths|concourse-ceiling)/, thick = plan.entrance.plinth_thickness;
  // node, axis, plane, side it looks to, window, square metres
  const parts: Record<string, [RegExp, number, number, number, [Range, Range], number]> = {
    "west wall": [lining, 2, run.z0, 1, [x, [floor, street]], length * (street - floor)],
    "east wall": [lining, 2, run.z1, -1, [x, [floor, street]], length * (street - floor)],
    "over the foot": [lining, 0, run.x1, -1, [[ceiling, street], z], across * (street - ceiling)],
    "the way in from the link": [/^SHELL-(passage|concourse)/, 0, run.x1, 1, [[floor, ceiling], openZ], 0],
    "box roof": [/^SHELL-/, 1, ceiling, -1, [openX, openZ], 0],
    "road": [/^SHELL-/, 1, 17.4, 1, [openX, openZ], 0],
    "slab, top": [/^SHELL-plinths$/, 1, street, 1, [[slab.x0, slab.x1], [slab.z0, slab.z1]], (slab.x1 - slab.x0) * (slab.z1 - slab.z0) - length * across],
    "slab, west side": [/^SHELL-plinths$/, 2, slab.z0, -1, [[slab.x0, slab.x1], [street - thick, street]], (slab.x1 - slab.x0) * thick],
    "slab, east side": [/^SHELL-plinths$/, 2, slab.z1, 1, [[slab.x0, slab.x1], [street - thick, street]], (slab.x1 - slab.x0) * thick],
  };
  const got = Object.entries(parts).map(([what, [nodes, axis, at, sign, window, want]]) => ({ what, want, m2: area(faces, nodes, axis, at, sign, window) }));
  for (const { what, want, m2 } of got) assert.ok(Math.abs(m2 - want) < 0.02 + want * 0.0015, `${what}: ${m2.toFixed(3)} m2, not ${want.toFixed(3)}`);
});

test("committed shell: nothing of the concourse or the street is left in the south", () => {
  const left = new Set(faces.filter((f) => !/^SHELL-(road|platform|trackbed|rails)/.test(f.node) && f.corners.some((c) => c[0] < -190 && c[1] > 5.5)).map((f) => f.node));
  assert.deepEqual([...left], []);
});

test("committed shell: roofs and slabs of the entrances are nodes of their own, so the viewer can hide them", () => {
  for (const name of ["SHELL-canopies", "SHELL-plinths"]) {
    const node = shell.getRoot().listNodes().find((n) => n.getName() === name);
    assert.equal(node?.getParentNode()?.getName(), "SHELL-street", name);
  }
  const roofs = faces.filter((f) => f.node === "SHELL-canopies").flatMap((f) => f.corners.map((c) => c[0]));
  const planned = plan.entrances.filter((e) => !e.style).flatMap((e) => e.canopies.flatMap((c) => [c.x0, c.x1]));
  assert.deepEqual([Math.min(...roofs), Math.max(...roofs)].map((x) => x.toFixed(1)), [Math.min(...planned), Math.max(...planned)].map((x) => x.toFixed(1)), "from the southernmost roof to the northernmost");
});

test("committed signs hang where params/signage.yaml has them", async () => {
  const nodes = (await readGlb(join(root, "dist/signage.glb"))).getRoot().listNodes();
  for (const s of loadSigns(join(root, "params/signage.yaml"))) {
    const at = nodes.find((n) => n.getName() === s.id)!.getWorldTranslation();
    s.position.forEach((v, i) => assert.ok(Math.abs(at[i]! - v) < 0.005, `${s.id} hangs at ${at.join(", ")}, not ${s.position.join(", ")}`));
  }
});
