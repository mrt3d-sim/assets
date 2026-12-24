import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { getBounds } from "@gltf-transform/core";
import { readGlb } from "../scripts/lib/gltf.ts";
import { loadSourced } from "../scripts/lib/sourced.ts";
import { movedTo } from "../scripts/move.ts";

const root = join(import.meta.dirname, "..");
type Placement = { id: string; anchor?: string; position: [number, number, number]; yaw: number; repeat?: { count: number; step: [number, number, number] } };
const placements = JSON.parse(readFileSync(join(root, "tools/preview/placements.json"), "utf8")) as { props: Placement[] };
type Footprint = { x: number; z: number; length: number; width: number; rotation_deg: number };
type Area = { name: string; x0: number; x1: number; z0: number; z1: number };
const shell = loadSourced(join(root, "params/shell.yaml")).plain as {
  facilities: (Footprint & { id: string; kind: string; level: string })[]; street_stairs: Footprint[]; tactile: { gap: number; depth: number };
  concourse: { public: Area[] }; entrances: { passage: Area[] }[];
};
// Above the platform the plan is traced with east and west exchanged, and Entrances A, C and D in other places; props stand in the
// delivered frame (docs/specification.md "Traced and delivered", "Moved without a bake").
for (const f of [...shell.facilities.filter((f) => f.level !== "platform"), ...shell.street_stairs]) [f.x, , f.z] = movedTo([f.x, 8, -f.z])!;
for (const s of shell.street_stairs) s.rotation_deg -= 90; // the stair of C made a quarter turn
// Where a passage opens in a long wall of the hall. The channel of C is closed.
const wall = shell.concourse.public.find((a) => a.name === "hall")!.z1;
const mouths = shell.entrances.flatMap((e) => e.passage).filter((a) => a.z0 === wall || a.z1 === -wall).filter((a) => a.name !== "C-channel").map((a) => {
  const z = a.z0 === wall ? -wall : wall;
  return { ...a, z, x0: movedTo([a.x0, 8, z])![0], x1: movedTo([a.x1, 8, z])![0] };
});

// Z extent about the prop root with every moving part closed (extras restState "open": slide by slideDistance along
// slideAxis, or turn by swingAngleDeg about +Y), from the committed LOD0.
async function closedZ(id: string): Promise<[number, number]> {
  const doc = await readGlb(join(root, `dist/props/${id}.lod0.glb`));
  for (const n of doc.getRoot().listNodes()) {
    const e = n.getExtras() as { restState?: string; slideAxis?: string; slideDistance?: number; hingeAxis?: string; swingAngleDeg?: number };
    if (e.restState !== "open") continue;
    if (e.slideAxis) {
      const t = n.getTranslation();
      t["xyz".indexOf(e.slideAxis)]! += e.slideDistance!;
      n.setTranslation(t);
    }
    if (e.hingeAxis === "y") {
      const h = ((e.swingAngleDeg! * Math.PI) / 180) / 2;
      const [qx, qy, qz, qw] = n.getRotation();
      const [s, c] = [Math.sin(h), Math.cos(h)];
      n.setRotation([c * qx + s * qz, c * qy + s * qw, c * qz - s * qx, c * qw - s * qy]);
    }
  }
  const b = getBounds(doc.getRoot().listScenes()[0]!);
  return [b.min[2]!, b.max[2]!];
}

// Every gate cabinet and wide gate, flaps and leaves closed, lies inside its GATE footprint along Z (so clear of the
// gate-line fences, shell.py fence_runs) and no two of them overlap.
test("gate arrays with flaps and leaves closed fit their GATE footprint, clear of each other", async () => {
  const ext = { "ticket-gate": await closedZ("ticket-gate"), "ticket-gate-wide": await closedZ("ticket-gate-wide") };
  for (const gate of ["GATE-1", "GATE-2"]) {
    const g = shell.facilities.find((f) => f.id === gate)!;
    assert.equal(Math.abs(g.rotation_deg), 90);
    const [z0, z1] = [g.z - g.length / 2, g.z + g.length / 2];
    const spans: [number, number][] = [];
    for (const p of placements.props.filter((q) => q.anchor === gate && q.id in ext)) {
      const [a, b] = ext[p.id as keyof typeof ext];
      const [lo, hi] = Math.abs(p.yaw) === 180 ? [-b, -a] : [a, b];
      for (let i = 0; i < (p.repeat?.count ?? 1); i++) {
        const z = p.position[2] + (p.repeat?.step[2] ?? 0) * i;
        spans.push([z + lo, z + hi]);
      }
    }
    assert.equal(spans.length, 10, `${gate}: 9 cabinets + 1 wide gate`);
    spans.sort((a, b) => a[0] - b[0]);
    assert.ok(spans[0]![0] >= z0 - 1e-6 && spans.at(-1)![1] <= z1 + 1e-6, `${gate}: closed z ${spans[0]![0]}..${spans.at(-1)![1]} outside footprint ${z0}..${z1}`);
    for (let i = 1; i < spans.length; i++) assert.ok(spans[i]![0] >= spans[i - 1]![1] - 1e-6, `${gate}: closed parts overlap at z ${spans[i]![0]}`);
  }
});

// Props standing on a floor stay off every stair, escalator and lift footprint and its approach up to the end of the
// tactile strips, and out of the openings that lead to the entrances.
test("placed props stand clear of every stair, escalator and lift, their approaches and the way to the entrances", async () => {
  assert.equal(mouths.length, 4, "A, B, D/E and F");
  const reach = shell.tactile.gap + shell.tactile.depth;
  const units = [...shell.facilities.filter((f) => ["stair", "escalator", "lift"].includes(f.kind)), ...shell.street_stairs.map((s) => ({ ...s, id: "Entrance C stair", kind: "stair", level: "concourse" }))];
  for (const p of placements.props.filter((q) => q.position && !/^(ratangga|psd|ticket-gate|sign-frame)/.test(q.id))) {
    const b = getBounds((await readGlb(join(root, `dist/props/${p.id}.lod0.glb`))).getRoot().listScenes()[0]!);
    const a = (p.yaw * Math.PI) / 180, [c, s] = [Math.cos(a), Math.sin(a)];
    const corners = [b.min[0]!, b.max[0]!].flatMap((x) => [b.min[2]!, b.max[2]!].map((z) => [x * c + z * s, -x * s + z * c] as const));
    for (let i = 0; i < (p.repeat?.count ?? 1); i++) {
      const [px, py, pz] = p.position.map((v, k) => v + (p.repeat?.step[k] ?? 0) * i) as [number, number, number];
      const [x0, x1] = [Math.min(...corners.map((q) => q[0])) + px, Math.max(...corners.map((q) => q[0])) + px];
      const [z0, z1] = [Math.min(...corners.map((q) => q[1])) + pz, Math.max(...corners.map((q) => q[1])) + pz];
      for (const f of units.filter((u) => (u.level === "concourse") === py >= 8 || (u.level === "platform" && py >= 8))) {
        const r = f.kind === "lift" ? 0 : reach;
        const [hx, hz] = f.rotation_deg % 180 === 0 ? [f.length / 2 + r, f.width / 2] : [f.width / 2, f.length / 2 + r];
        assert.ok(x1 <= f.x - hx || x0 >= f.x + hx || z1 <= f.z - hz || z0 >= f.z + hz, `${p.id} at (${px}, ${pz}) stands in ${f.id}`);
      }
      for (const m of py >= 8 ? mouths : []) assert.ok(x1 <= m.x0 || x0 >= m.x1 || z1 <= m.z - 1.5 || z0 >= m.z + 1.5, `${p.id} at (${px}, ${pz}) stands in the opening to ${m.name}`);
    }
  }
});
