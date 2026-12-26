import { test } from "node:test";
import assert from "node:assert/strict";
import { join } from "node:path";
import { loadSourced } from "../scripts/lib/sourced.ts";

// The floor plan of params/shell.yaml as rectangles, without Blender: can people get to every way up, and from there to the street?
type Area = { name: string; x0: number; x1: number; z0: number; z1: number };
type Placed = { x: number; z: number; rotation_deg: number };
type Unit = Placed & { id: string; kind: string; level: string; length: number; width: number; doors?: string };
type Size = { width: number; depth: number };
const params = loadSourced(join(import.meta.dirname, "../params/shell.yaml")).plain as {
  box: { width: number };
  platform: { length: number; width: number };
  railings: { setback: number; rail_width: number }; stair: { handrail_extension: number };
  concourse: { public: Area[] };
  ticket_office: Size; ticket_offices: Placed[];
  amenities: (Placed & Size)[]; retail_units: (Placed & Size)[];
  info_counter: Size; info_points: Placed[];
  kiosk: { wall_gap: number; types: Record<string, Size> }; kiosks: (Placed & { type: string })[];
  paid_area: { side_fence_z: number };
  gate_line: { office_width: number; office_outside: number; office_inside: number };
  columns: { thickness: number; across: number; pairs_between_gates: number; pairs_beyond_gates: number; platform_margin: number };
  psd: { door_pitch: number; door_count_per_side: number };
  finishes: { wall_thickness: number; psd_rail_width: number };
  facilities: Unit[];
  street_stairs: (Omit<Unit, "id"> & { entrance: string })[];
  entrance_style: { portal: { wall: number } };
  entrances: (Placed & { id: string; style?: string; passage: Area[]; wells: Area[]; canopies?: Area[]; plinth?: Area[] })[];
};

/** x0, x1, z0, z1 */
type Rect = [number, number, number, number];
type Spot = [x: number, z: number];
const rectOf = (a: Area): Rect => [a.x0, a.x1, a.z0, a.z1];
const shared = (a: Rect, b: Rect): number => Math.max(0, Math.min(a[1], b[1]) - Math.max(a[0], b[0])) * Math.max(0, Math.min(a[3], b[3]) - Math.max(a[2], b[2]));
const on = (r: Rect, rects: Rect[]): number => rects.reduce((sum, q) => sum + shared(r, q), 0);
const size = (r: Rect): number => (r[1] - r[0]) * (r[3] - r[2]);
/** Whether all of `r` is floor and nothing stands on it. The rects of a floor never overlap (shell.py open_rects). */
const free = (r: Rect, floor: Rect[], solids: Rect[]): boolean => on(r, floor) > size(r) - 1e-6 && on(r, solids) < 1e-6;

/** A rect in the frame of a placed thing (x along it, z to its front; for a stair: x up) on the plan. */
function turned(p: Placed, x0: number, x1: number, z0: number, z1: number): Rect {
  const a = (p.rotation_deg * Math.PI) / 180, [c, s] = [Math.round(Math.cos(a)), Math.round(Math.sin(a))];
  const [xs, zs] = [[x0 * c + z0 * s, x1 * c + z1 * s], [-x0 * s + z0 * c, -x1 * s + z1 * c]];
  return [p.x + Math.min(...xs), p.x + Math.max(...xs), p.z + Math.min(...zs), p.z + Math.max(...zs)];
}
const footprint = (f: Unit): Rect => turned(f, -f.length / 2, f.length / 2, -f.width / 2, f.width / 2);
const middle = ([x0, x1, z0, z1]: Rect): Spot => [(x0 + x1) / 2, (z0 + z1) / 2];

const units: Unit[] = [...params.facilities, ...params.street_stairs.map((s) => ({ ...s, id: `stair of ${s.entrance}`, kind: "stair", level: "concourse" }))];
const climbs = units.filter((u) => u.kind === "stair" || u.kind === "escalator");
const streetLifts = units.filter((u) => u.kind === "lift" && u.level === "concourse");
const passages = params.entrances.flatMap((e) => e.passage.map(rectOf));

const concourse = [...params.concourse.public.map(rectOf), ...passages];
const gates = units.filter((u) => u.kind === "gate").sort((a, b) => a.x - b.x) as [Unit, Unit];
/** The columns: pairs at the pitch that the gate lines give, in the hall none in a gate line itself. */
function columns(level: "concourse" | "platform"): Rect[] {
  const q = params.columns, n = q.pairs_between_gates + 1, pitch = (gates[1].x - gates[0].x) / n, r = q.thickness / 2;
  const stands = (k: number): boolean => level === "concourse" ? k >= -q.pairs_beyond_gates && k <= n + q.pairs_beyond_gates && k !== 0 && k !== n : Math.abs(gates[0].x + k * pitch) <= params.platform.length / 2 - q.platform_margin;
  return Array.from({ length: 41 }, (_, i) => i - 20).filter(stands).flatMap((k) => [-1, 1].map((side): Rect => {
    const [x, z] = [gates[0].x + k * pitch, (side * q.across) / 2];
    return [x - r, x + r, z - r, z + r];
  }));
}
/** The walls round the stairs of the platform: along both sides, up to the columns, and across the end under the head. Only the front is open; there they end with the escalator or the handrails, or past the line where a column touches them. */
const stairWalls: Rect[] = [["ESC-P1", "STR-P1"], ["ESC-P2", "STR-P2"], ["STR-P3"]].flatMap((ids) => {
  const group = units.filter((u) => ids.includes(u.id)), rects = group.map(footprint), face = (params.columns.across - params.columns.thickness) / 2;
  const [x0, x1, z0, z1] = [0, 1, 2, 3].map((k) => Math[k % 2 ? "max" : "min"](...rects.map((r) => r[k]!))) as Rect, t = face - z1, up = group[0]!.rotation_deg === 0 ? 1 : -1;
  const foot = Math.min(...group.map((u) => up * u.x - u.length / 2 - (u.kind === "stair" ? params.stair.handrail_extension : 0)));
  const front = Math.min(foot, ...columns("platform").map(([a, b]) => (up * (a + b) - t) / 2).filter((x) => x < foot && foot < x + params.columns.thickness / 2));
  const [long, back]: [[number, number], Rect] = up === 1 ? [[front, x1], [x1, x1 + t, -face, face]] : [[x0, -front], [x0 - t, x0, -face, face]];
  return [[...long, -face, z0], [...long, z1, face], back] as Rect[];
});
const platformFloor: Rect = [-params.platform.length / 2, params.platform.length / 2, -params.platform.width / 2, params.platform.width / 2];
const room = (p: Placed, { width, depth }: Size, gap = 0): Rect => turned(p, -width / 2, width / 2, gap, gap + depth);
const onConcourse: Rect[] = [
  ...params.ticket_offices.map((p) => room(p, params.ticket_office)),
  ...[...params.amenities, ...params.retail_units].map((p) => room(p, p)),
  ...params.info_points.map((p) => room(p, params.info_counter, params.kiosk.wall_gap)),
  ...params.kiosks.map((p) => room(p, params.kiosk.types[p.type]!, params.kiosk.wall_gap)),
  ...gates.map(footprint),
  // The ticket office in each gate line, longer than the gates beside it.
  ...gates.map((g, i): Rect => {
    const { office_width: w, office_outside: out, office_inside: back } = params.gate_line;
    return i === 0 ? [g.x - out, g.x + back, -w / 2, w / 2] : [g.x - back, g.x + out, -w / 2, w / 2];
  }),
  ...columns("concourse"),
];

/** The street slab of an entrance and what stands on it. Stairs and lifts come up through it. */
function slabOf(e: (typeof params.entrances)[number]): { floor: Rect[]; solids: Rect[] } {
  const wall = params.box.width / 2 - params.finishes.wall_thickness;
  const outside = e.passage.map(rectOf).flatMap(([x0, x1, z0, z1]): Rect[] => [[x0, x1, Math.max(z0, wall), z1], [x0, x1, z0, Math.min(z1, -wall)]]).filter((r) => r[3] > r[2]);
  const w = params.entrance_style.portal.wall;
  // The portal: a wall on both sides and one at the back.
  const walls = e.style !== "portal" ? [] : e.canopies!.map(rectOf).flatMap(([x0, x1, z0, z1]): Rect[] => [[x0, x0 + w, z0, z1], [x1 - w, x1, z0, z1], [x0 + w, x1 - w, z0, z0 + w]]);
  return { floor: e.plinth?.map(rectOf) ?? outside, solids: [...e.wells.map(rectOf), ...streetLifts.map(footprint), ...walls] };
}

test("passages of different entrances never overlap", () => {
  for (const a of params.entrances) for (const b of params.entrances.filter((e) => e.id > a.id)) for (const p of a.passage) for (const q of b.passage) assert.equal(shared(rectOf(p), rectOf(q)), 0, `${p.name} and ${q.name}`);
});

/** Free floor that a stair or escalator needs before its foot and behind its head. */
const LANDING = 2.5;

test("every stair and escalator has 2.5 m of free floor before its foot and behind its head", () => {
  for (const f of climbs) {
    const others = units.filter((u) => u.id !== f.id && u.level === f.level).map(footprint);
    const foot = turned(f, -f.length / 2 - LANDING, -f.length / 2, -f.width / 2, f.width / 2);
    const head = turned(f, f.length / 2, f.length / 2 + LANDING, -f.width / 2, f.width / 2);
    if (f.level === "platform") {
      assert.ok(free(foot, [platformFloor], [...others, ...columns("platform"), ...stairWalls]), `${f.id}: foot`);
      assert.ok(free(head, concourse, [...onConcourse, ...others]), `${f.id}: head`);
      continue;
    }
    assert.ok(free(foot, concourse, [...onConcourse, ...others]), `${f.id}: foot`);
    const slabs = params.entrances.map(slabOf);
    assert.ok(slabs.some(({ floor, solids }) => free(head, floor, solids)), `${f.id}: head`);
  }
});

test("the platform lift has 2.3 m of free floor before every door between the stair walls, and 2.5 m on the concourse", () => {
  const lift = units.find((u) => u.id === "LFT-1")!;
  const others = units.filter((u) => u.level === "platform" && u.id !== lift.id).map(footprint);
  for (const side of lift.doors === "both" ? [1, -1] : [1]) {
    const before = (m: number): Rect => turned(lift, -lift.length / 2, lift.length / 2, ...([side * (lift.width / 2), side * (lift.width / 2 + m)].sort((a, b) => a - b) as [number, number]));
    assert.ok(free(before(2.3), [platformFloor], [...others, ...columns("platform"), ...stairWalls]), `platform, side ${side}`);
    assert.ok(free(before(2.5), concourse, [...onConcourse, ...others]), `concourse, side ${side}`);
  }
});

/** What a wheelchair or a pram needs across. */
const WIDE = 0.9;
const STEP = 0.2;

/** Whether someone that wide gets from one spot to another over a floor. */
function walk(from: Spot, floor: Rect[], solids: Rect[]): (to: Spot) => boolean {
  const at = (i: number, j: number): Spot => [from[0] + i * STEP, from[1] + j * STEP];
  const fits = ([x, z]: Spot): boolean => free([x - WIDE / 2, x + WIDE / 2, z - WIDE / 2, z + WIDE / 2], floor, solids);
  assert.ok(fits(from), `nobody can stand at ${from}`);
  const seen = new Set(["0 0"]);
  const todo: [number, number][] = [[0, 0]];
  for (const [i, j] of todo) {
    for (const [a, b] of [[i + 1, j], [i - 1, j], [i, j + 1], [i, j - 1]] as const) {
      if (seen.has(`${a} ${b}`) || !fits(at(a, b))) continue;
      seen.add(`${a} ${b}`);
      todo.push([a, b]);
    }
  }
  return (to) => todo.some(([i, j]) => Math.hypot(at(i, j)[0] - to[0], at(i, j)[1] - to[1]) < STEP);
}
/** Where one stands who is about to step on: a chair's length before the foot, the head or the lift door. */
const beforeFoot = (f: Unit): Spot => middle(turned(f, -f.length / 2 - 1.2, -f.length / 2, -f.width / 2, f.width / 2));
const behindHead = (f: Unit): Spot => middle(turned(f, f.length / 2, f.length / 2 + 1.2, -f.width / 2, f.width / 2));
const atDoor = (f: Unit): Spot => middle(turned(f, -f.length / 2, f.length / 2, f.width / 2, f.width / 2 + 1.2));

test("a wheelchair gets from the unpaid hall to every way up, without a gate, a wall or another stair in its way", () => {
  const paid: Rect = [gates[0].x, gates[1].x, params.paid_area.side_fence_z, params.box.width / 2];
  const ways = [...climbs.filter((f) => f.level === "concourse"), ...streetLifts];
  const reaches = walk([-42, 0], concourse, [...onConcourse, paid, ...ways.map(footprint)]);
  for (const f of ways) assert.ok(reaches(f.kind === "lift" ? atDoor(f) : beforeFoot(f)), `no way to ${f.id}`);
});

test("a wheelchair gets along both sides of the platform, past the stairs and the columns, and to the lift and the feet of all stairs", () => {
  const { width } = params.platform, rail = params.finishes.psd_rail_width, wall = params.finishes.wall_thickness;
  const inner = params.platform.length / 2 - wall;
  const floor: Rect[] = [[-inner, inner, -width / 2 + rail, width / 2 - rail]];
  const on = units.filter((u) => u.level === "platform");
  const reaches = walk([-inner + 1, 3.9], floor, [...on.map(footprint), ...columns("platform"), ...stairWalls]);
  for (const x of [-inner + 1, inner - 1]) for (const z of [-3.9, 3.9]) assert.ok(reaches([x, z]), `no way along the platform to ${x}, ${z}`);
  for (const f of on.filter((u) => climbs.includes(u))) assert.ok(reaches(beforeFoot(f)), `no way to ${f.id}`);
  const lift = on.find((u) => u.kind === "lift")!;
  assert.ok(reaches(atDoor(lift)) && reaches(atDoor({ ...lift, rotation_deg: lift.rotation_deg + 180 })), "no way to the lift");
});

test("on the street slab one gets from every head to the way out at its anchor, clear of the wells", () => {
  const rail = params.railings.setback + params.railings.rail_width / 2;
  for (const e of params.entrances) {
    const { floor, solids } = slabOf(e);
    const wells = e.wells.map(rectOf);
    const railed = wells.map(([x0, x1, z0, z1]): Rect => [x0 - rail, x1 + rail, z0 - rail, z1 + rail]);
    const reaches = walk(middle(turned(e, 0.5, 1.5, 0, 0)), floor, [...solids, ...railed]);
    for (const f of climbs.filter((u) => u.level === "concourse" && on(footprint(u), wells) > 1)) assert.ok(reaches(behindHead(f)), `${e.id}: no way from ${f.id}`);
    // The lift between D and E stands alone: its door leads straight to the pavement.
    if (e.style === "portal") for (const f of streetLifts.filter((u) => on(footprint(u), floor) > 1)) assert.ok(reaches(atDoor(f)), `${e.id}: no way from ${f.id}`);
  }
});
