import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { getBounds } from "@gltf-transform/core";
import { readGlb } from "../scripts/lib/gltf.ts";
import { loadSourced } from "../scripts/lib/sourced.ts";

const root = join(import.meta.dirname, "..");
type Placement = { id: string; anchor?: string; position: [number, number, number]; yaw: number; repeat?: { count: number; step: [number, number, number] } };
const placements = JSON.parse(readFileSync(join(root, "tools/preview/placements.json"), "utf8")) as { props: Placement[] };
type Footprint = { x: number; z: number; length: number; width: number; rotation_deg: number };
type Area = { name: string; x0: number; x1: number; z0: number; z1: number };
type Side = "west" | "east";
const shell = loadSourced(join(root, "params/shell.yaml")).plain as {
  facilities: (Footprint & { id: string; kind: string; level: string })[]; street_stairs: Footprint[]; tactile: { gap: number; depth: number };
  concourse: { public: Area[] }; entrances: { passage: Area[] }[];
  gate_line: { lanes: Record<Side, number>; wide: Side; lane_pitch: number; cabinet_reach: [number, number]; wide_length: number; office_width: number; office_outside: number; office_inside: number };
  paid_area: { side_fence_z: number; side_exit: { x0: number; x1: number; depth: number } }; railings: { rail_width: number };
  columns: { thickness: number; across: number; pairs_between_gates: number; platform_margin: number }; platform: { length: number };
};
// Where a passage opens in a long wall of the hall.
const wall = shell.concourse.public.find((a) => a.name === "hall")!.z1;
const mouths = shell.entrances.flatMap((e) => e.passage).filter((a) => a.z0 === wall || a.z1 === -wall).map((a) => ({ ...a, z: a.z0 === wall ? wall : -wall }));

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

// Every gate cabinet and wide gate, flaps and leaves closed, stands in the group of params/shell.yaml gate_line that it belongs to (so clear of
// the ticket office and of the fences, shell.py gate_groups) and no two of them overlap.
test("both groups of gates of a line, flaps and leaves closed, fit beside the ticket office, clear of each other", async () => {
  const ext = { "ticket-gate": await closedZ("ticket-gate"), "ticket-gate-wide": await closedZ("ticket-gate-wide") };
  const q = shell.gate_line, half = q.office_width / 2;
  const long = (side: Side): number => q.lanes[side] * q.lane_pitch + q.cabinet_reach[0] + q.cabinet_reach[1] + (q.wide === side ? q.wide_length : 0);
  for (const gate of ["GATE-1", "GATE-2"]) {
    const g = shell.facilities.find((f) => f.id === gate)!;
    const parts = placements.props.filter((p) => p.anchor === gate && p.id in ext).flatMap((p) => Array.from({ length: p.repeat?.count ?? 1 }, (_, i) => {
      const [a, b] = ext[p.id as keyof typeof ext], [lo, hi] = Math.abs(p.yaw) === 180 ? [-b, -a] : [a, b];
      const z = p.position[2] + (p.repeat?.step[2] ?? 0) * i;
      assert.equal(p.position[0], g.x, `${gate}: ${p.id} beside its line`);
      return { id: p.id, span: [z + lo, z + hi] as [number, number] };
    }));
    for (const [side, z0, z1] of [["west", -half - long("west"), -half], ["east", half, half + long("east")]] as [Side, number, number][]) {
      const here = parts.filter((p) => Math.sign(p.span[0]) === (side === "west" ? -1 : 1)).sort((a, b) => a.span[0] - b.span[0]);
      assert.equal(here.filter((p) => p.id === "ticket-gate").length, q.lanes[side] + 1, `${gate} ${side}: a cabinet on both sides of every lane`);
      assert.equal(here.filter((p) => p.id === "ticket-gate-wide").length, q.wide === side ? 1 : 0, `${gate} ${side}: wide gate`);
      assert.ok(here[0]!.span[0] >= z0 - 1e-6 && here.at(-1)!.span[1] <= z1 + 1e-6, `${gate} ${side}: closed z ${here[0]!.span[0]}..${here.at(-1)!.span[1]} outside ${z0}..${z1}`);
      for (let i = 1; i < here.length; i++) assert.ok(here[i]!.span[0] >= here[i - 1]!.span[1] - 1e-6, `${gate} ${side}: closed parts overlap at z ${here[i]!.span[0]}`);
    }
  }
});

// Turned by 90 degrees one walks -Z: the lanes of a prop lie along X, its length along Z. Measured at the hoods; the bodies under them are 2 cm
// narrower on each side, so the fence ends at the face of a body, under its hood.
test("the side exit: three gates and a wide one stand in the paid area and close the opening in the fence without a slit", async () => {
  const { side_fence_z: fence, side_exit: exit } = shell.paid_area;
  const cabinets = [];
  for (const p of placements.props.filter((q) => /^ticket-gate/.test(q.id) && !q.anchor)) {
    assert.equal(p.yaw, 90, `${p.id}: walks into the passage`);
    const doc = await readGlb(join(root, `dist/props/${p.id}.lod0.glb`));
    const { min, max } = getBounds(doc.getRoot().listNodes().find((n) => n.getName() === `${p.id}-body`)!);
    for (let i = 0; i < (p.repeat?.count ?? 1); i++) {
      const [x, z] = [p.position[0] + (p.repeat?.step[0] ?? 0) * i, p.position[2]];
      cabinets.push({ id: p.id, x0: x + min[2], x1: x + max[2], z0: z - max[0], z1: z - min[0] });
    }
  }
  assert.deepEqual(cabinets.map((c) => c.id), ["ticket-gate", "ticket-gate", "ticket-gate", "ticket-gate-wide"]);
  for (const c of cabinets) assert.ok(c.z0 >= fence - shell.railings.rail_width / 2 - 1e-6 && c.z1 <= fence + exit.depth + 1e-6, `${c.id}: z ${c.z0}..${c.z1}`);
  for (let i = 1; i < cabinets.length; i++) assert.ok(Math.abs(cabinets[i]!.x0 - cabinets[i - 1]!.x1 - 0.6) < 0.01, `lane ${i}: from x ${cabinets[i - 1]!.x1} to ${cabinets[i]!.x0}`);
  for (const [name, inside] of [["south", exit.x0 - cabinets[0]!.x0], ["north", cabinets.at(-1)!.x1 - exit.x1]] as const) assert.ok(inside > 0.01 && inside < 0.03, `${name}: the fence ends ${inside} m inside the outer cabinet`);
});

// Props standing on a floor stay off every stair, escalator and lift footprint and its approach up to the end of the
// tactile strips, and out of the openings that lead to the entrances.
test("placed props stand clear of every stair, escalator and lift, their approaches, the columns, the ticket offices and the way to the entrances", async () => {
  assert.equal(mouths.length, 4, "A, B, D/E and F");
  const reach = shell.tactile.gap + shell.tactile.depth;
  const units = [...shell.facilities.filter((f) => ["stair", "escalator", "lift"].includes(f.kind)), ...shell.street_stairs.map((s) => ({ ...s, id: "Entrance C stair", kind: "stair", level: "concourse" }))];
  const [g1, g2] = shell.facilities.filter((f) => f.kind === "gate").map((f) => f.x) as [number, number];
  const pitch = (g2 - g1) / (shell.columns.pairs_between_gates + 1), r = shell.columns.thickness / 2, office = shell.gate_line;
  const pairs = Array.from({ length: 41 }, (_, i) => g1 + (i - 20) * pitch).filter((x) => Math.abs(x) <= shell.platform.length / 2 - shell.columns.platform_margin);
  const solids = [
    ...pairs.flatMap((x) => [-1, 1].map((side) => ({ name: `column at ${x}`, x0: x - r, x1: x + r, z0: (side * shell.columns.across) / 2 - r, z1: (side * shell.columns.across) / 2 + r }))),
    ...[[g1 - office.office_outside, g1 + office.office_inside], [g2 - office.office_inside, g2 + office.office_outside]].map(([x0, x1]) => ({ name: "ticket office", x0: x0!, x1: x1!, z0: -office.office_width / 2, z1: office.office_width / 2 })),
  ];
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
      for (const s of solids.filter((v) => py >= 8 || v.name !== "ticket office")) assert.ok(x1 <= s.x0 || x0 >= s.x1 || z1 <= s.z0 || z0 >= s.z1, `${p.id} at (${px}, ${pz}) stands in the ${s.name}`);
      for (const m of py >= 8 ? mouths : []) assert.ok(x1 <= m.x0 || x0 >= m.x1 || z1 <= m.z - 1.5 || z0 >= m.z + 1.5, `${p.id} at (${px}, ${pz}) stands in the opening to ${m.name}`);
    }
  }
});
