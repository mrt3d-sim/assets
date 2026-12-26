import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { type Document, getBounds, type Material, type Node } from "@gltf-transform/core";
import { PNG } from "pngjs";
import { countTriangles, nodeNames, readGlb } from "../scripts/lib/gltf.ts";
import type { EmissiveStrength, Transform } from "@gltf-transform/extensions";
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
  "SHELL-concourse-columns",
  "SHELL-platform-columns",
  "SHELL-trackbed-1",
  "SHELL-trackbed-2",
  "SHELL-psd-rail-1",
  "SHELL-psd-rail-2",
  "SHELL-stairs",
  "SHELL-baffles",
  "SHELL-rails",
  "SHELL-glass",
  "SHELL-steel",
  ...[1, 2, 3, 4].flatMap((n) => [`SHELL-staff-door-${n}`, `SHELL-staff-door-${n}-leaf`]),
  "SHELL-kiosks",
  "SHELL-passage-floor",
  "SHELL-passage-walls",
  "SHELL-passage-ceiling",
  "SHELL-wells",
  "SHELL-street",
  "SHELL-plinths",
  "SHELL-canopies",
  "SHELL-floor-bands",
  "SHELL-entrance-A",
  "SHELL-entrance-B",
  "SHELL-pavement",
  "SHELL-road",
];

type Rect = { name: string; x0: number; x1: number; z0: number; z1: number };
type Placed = { x: number; z: number; rotation_deg: number };
type Params = {
  box: { length: number; width: number; centre_x: number; concourse_x0: number };
  levels: { platform_ffl: number; concourse_ffl: number; concourse_height: number; roof_height: number; platform_height: number; trackway_height: number; slab: number; street_datum: number };
  platform: { length: number; edge_offset: number; ceiling: { baffle_depth: number; baffle_reach: number } };
  concourse: { public: Rect[]; ceiling: { hall_height: number; vault_width: number; vault_side: number; vault_crown: number; beam_width: number; office_margin: number } };
  columns: { thickness: number; across: number; pairs_between_gates: number; pairs_beyond_gates: number; platform_margin: number; sides: number };
  gate_line: { lanes: { west: number; east: number }; wide: string; lane_pitch: number; cabinet_reach: [number, number]; wide_length: number; office_width: number; office_outside: number; office_inside: number };
  psd: { height: number; door_pitch: number; door_count_per_side: number };
  track: { bed_depth: number; centre_offset: number; gauge: number; rail_head_width: number; slab_width: number };
  railings: { height: number; setback: number; rail_width: number };
  finishes: { wall_thickness: number };
  stair: { riser_max: number; tread: number; flight_risers_max: number; landing_depth: number; headroom_min: number; handrail_height: number; handrail_size: number; handrail_extension: number };
  tactile: { depth: number; gap: number; height: number };
  tiles: { concourse: number };
  floor_texture: { tiles_per_side: number; size_px: number };
  staff_door: { width: number; height: number; leaf_thickness: number; swing_angle_deg: number };
  staff_doors: Placed[];
  ticket_office: { width: number };
  ticket_offices: Placed[];
  amenities: (Placed & { kind: string; width: number; depth: number; doors: number[] })[];
  retail_units: (Placed & { id: string; width: number; depth: number })[];
  info_points: Placed[];
  kiosks: (Placed & { type: string })[];
  kiosk: { wall_gap: number; types: Record<string, { width: number; height: number; depth: number }> };
  info_counter: { width: number; height: number; depth: number };
  paid_area: { side_fence_z: number; side_exit: { x0: number; x1: number; depth: number } };
  facilities: { id: string; kind: string; level: string; x: number; z: number; length: number; width: number; rotation_deg: number; steps?: number; middle_rail?: boolean; doors?: string }[];
  entrances: { id: string; x: number; z: number; rotation_deg: number; style?: string; passage: Rect[]; wells: Rect[]; canopies?: Rect[]; plinth?: Rect[] }[];
  entrance: { canopy_height: number; plinth_thickness: number };
  entrance_style: { threshold_rise: number; portal: { height: number; frame: number } };
  floor_bands: { items: { level: string; kind: string; x0: number; x1: number; z0: number; z1: number }[] };
  street: { paving: { size_px: number; tiles_per_side: number; tile: number }; hedges: Rect[]; tactile: Rect[] };
  street_stairs: { entrance: string; x: number; z: number; length: number; width: number; rotation_deg: number; enclosed?: boolean }[];
  lighting: { led: { min_length: number } };
  lightmap: { exposure: number };
};
const params = loadSourced(join(root, "params/shell.yaml")).plain as Params;
const budget = loadSourced(join(root, "config/budget.yaml")).plain as { shell_triangles: number; shell_first_frame_bytes: number; props: Record<string, { size: number[] }> };
const props = loadSourced(join(root, "params/props.yaml")).plain as { props: Record<string, Record<string, unknown>> };

// The shell that `make shell` left behind; SHELL_GLB=<path> names another one (its lightmap PNGs beside it).
// Never built here: the bake takes half an hour or more. Two full builds: `make reproducible`.
const SHELL = process.env.SHELL_GLB ?? join(root, "work/raw/shell.glb");
const noShell = !process.env.SHELL_GLB && !existsSync(SHELL) && "no built shell: run `make shell` first";
// The bake names its lightmap in every material it lights, so a file named by SHELL_GLB without any such name is a dry run.
const isDry = process.env.SHELL_GLB !== undefined && !(await readGlb(SHELL)).getRoot().listMaterials().some((m) => m.getExtras().lightMap);
const noLight = noShell || (isDry && "a dry run (`make dry-run`) has no light");

test("a test cannot start a bake: make refuses before Blender", async () => {
  const work = mkdtempSync(join(tmpdir(), "no-bake-"));
  for (const target of ["shell", "optimize"]) {
    await assert.rejects(run("make", [target, `WORK=${work}`, `DIST=${work}/dist`, "BLENDER=false"], root, 60_000), /a test must never start a bake/, target);
  }
});

/** The openings over the three platform groups, as wide as their units: they end at the heads and start at the last tread with headroom under the blades. `foot`: the unit that begins farthest from the head. */
const OPENINGS = params.facilities.filter((f) => f.kind === "stair" && f.level === "platform").map((f) => {
  const { riser_max, tread, headroom_min } = params.stair, up = f.rotation_deg === 0 ? 1 : -1;
  const headOf = (u: { x: number; length: number }): number => u.x + (up * u.length) / 2;
  const riser = 8 / (f.steps ?? Math.ceil(8 / riser_max - 1e-9));
  const covered = Math.floor((params.levels.platform_height - params.platform.ceiling.baffle_depth - headroom_min) / riser + 1e-9) - 1;
  const units = params.facilities.filter((u) => u.level === "platform" && (u.kind === "stair" || u.kind === "escalator") && Math.abs(headOf(u) - headOf(f)) < 1e-6);
  const [x0, x1] = [headOf(f), headOf(f) - up * (f.length - covered * tread)].sort((a, b) => a - b) as [number, number];
  const foot = headOf(f) - up * Math.max(...units.map((u) => u.length));
  return { x0, x1, z0: Math.min(...units.map((u) => u.z - u.width / 2)), z1: Math.max(...units.map((u) => u.z + u.width / 2)), up, head: headOf(f), foot };
});

test("headless Blender builds the station shell", { skip: noShell }, async () => {
  const doc = await readGlb(SHELL);
  const names = new Set(nodeNames(doc));
  for (const n of SHELL_NODES) assert.ok(names.has(n), `missing node ${n}`);
  // Exactly the 20 facility anchors of the registry (contract 0.2.0), each with its kind and level; street lifts name their prop.
  const anchors = doc.getRoot().listNodes().filter((n) => n.getExtras().facilityKind !== undefined && n.getExtras().facilityKind !== "entrance");
  const psd = ["PSD-1", "PSD-2"].map((id) => ({ id, kind: "psd", level: "platform" }));
  const expected = [...params.facilities, ...psd].map((f) => [f.id, { facilityKind: f.kind, level: f.level, ...(f.kind === "lift" && f.level === "concourse" ? { propKind: "lift-street" } : {}) }]);
  assert.equal(anchors.length, 20);
  assert.deepEqual(Object.fromEntries(anchors.map((n) => [n.getName(), n.getExtras()])), Object.fromEntries(expected));
  for (const n of names) assert.ok(!n.startsWith("LIFT-STREET-"), `${n} still present`);
  // Street entrance anchors ENT-A..F at their params position on the street datum; the v1 anchors are gone.
  assert.deepEqual(params.entrances.map((e) => e.id), ["ENT-A", "ENT-B", "ENT-C", "ENT-D", "ENT-E", "ENT-F"]);
  for (const e of params.entrances) {
    assert.deepEqual(node(doc, e.id).getTranslation().map((v) => +v.toFixed(4)), [e.x, 18, e.z], e.id);
  }
  for (const gone of ["ENT-1", "ENT-2"]) assert.ok(!names.has(gone), `${gone} still present`);
  // Facility anchors at their params position on their level's floor (platform 0, concourse 8).
  for (const f of params.facilities) {
    const y = f.level === "platform" ? params.levels.platform_ffl : params.levels.concourse_ffl;
    assert.deepEqual(node(doc, f.id).getTranslation().map((v) => +v.toFixed(4)), [f.x, y, f.z], f.id);
  }

  // 400 x 20 m box centred on x -56.8: outer faces x -256.8..143.2, z -10..10; the concourse level ends at concourse_x0.
  for (const [name, south] of [["SHELL-concourse-walls", params.box.concourse_x0], ["SHELL-platform-walls", -256.8]] as const) {
    const b = nodeBounds(doc, name);
    assert.deepEqual([b.min[0], b.max[0], b.min[2], b.max[2]].map((v) => +v!.toFixed(2)), [south, 143.2, -10, 10], name);
  }
  assert.equal(+nodeBounds(doc, "SHELL-concourse-floor").max[1]!.toFixed(4), 8, "concourse floor top");
  assert.equal(+nodeBounds(doc, "SHELL-concourse-ceiling").min[1]!.toFixed(4), 11.1, "underside of the hall's ceiling, the lowest of the concourse");
  assert.equal(+nodeBounds(doc, "SHELL-platform-ceiling").min[1]!.toFixed(4), 2.7, "underside of the panel over the screen doors, the lowest of the platform's ceiling");

  const tris = countTriangles(doc);
  assert.ok(tris > 0, "no triangles");
  assert.ok(tris <= budget.shell_triangles, `${tris} triangles > ${budget.shell_triangles}`);
});

// Nearest wall face hit by a horizontal ray from (x, y, z) along +Z (dir 1) or -Z (dir -1), over the mesh triangles.
function rayZ(doc: Document, name: string, x: number, y: number, z: number, dir: 1 | -1): number {
  const hits: number[] = [];
  for (const prim of node(doc, name).getMesh()!.listPrimitives()) {
    const pos = prim.getAttribute("POSITION")!;
    const idx = prim.getIndices()!;
    const v = (i: number) => pos.getElement(idx.getScalar(i), [0, 0, 0]);
    for (let i = 0; i < idx.getCount(); i += 3) {
      const [a, b, c] = [v(i), v(i + 1), v(i + 2)] as [number, number, number][];
      const d = (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1]);
      if (Math.abs(d) < 1e-12) continue;
      const u = ((x - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (y - a[1])) / d;
      const w = ((b[0] - a[0]) * (y - a[1]) - (x - a[0]) * (b[1] - a[1])) / d;
      if (u < 0 || w < 0 || u + w > 1) continue;
      const hz = a[2] + u * (b[2] - a[2]) + w * (c[2] - a[2]);
      if ((hz - z) * dir > 0) hits.push(hz);
    }
  }
  return dir > 0 ? Math.min(...hits) : Math.max(...hits);
}

test("concourse walls close the public rects: the corridor's back wall at z -2.5, the box wall at z -9.7", { skip: noShell }, async () => {
  const doc = await readGlb(SHELL);
  assert.equal(+rayZ(doc, "SHELL-concourse-walls", -100, 10, -6, 1).toFixed(4), -2.5);
  assert.equal(+rayZ(doc, "SHELL-concourse-walls", -100, 10, -6, -1).toFixed(4), -9.7);
  assert.equal(+rayZ(doc, "SHELL-concourse-walls", 20, 10, 0, 1).toFixed(4), 9.7, "hall spans the box width (x 20, clear of the rooms)");
});

// shell.py wall_footprints for the committed rects: plan rects (x0, x1, z0, z1) of every boundary wall. Two walls
// sharing a volume leave coplanar faces with different lightmap texels (z-fighting).
test("boundary walls: no two wall boxes overlap, inside corners included", { skip: !hasBlender, timeout: 300_000 }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "shell-walls-"));
  const json = join(dir, "p.json");
  writeFileSync(json, JSON.stringify(params));
  const expr = [
    "import sys, json",
    "sys.path.insert(0, 'scripts/blender')",
    "import shell",
    `p = json.load(open(${JSON.stringify(json)}))`,
    "hz = shell.inner_z(p)",
    "print('WALLS ' + json.dumps(shell.wall_footprints(shell.open_rects(p), [('z', -hz), ('z', hz)], p['finishes']['wall_thickness'])))",
  ].join("\n");
  const out = await run(blender, ["-b", "--factory-startup", "--python-expr", expr], root, 240_000);
  const walls = JSON.parse(out.split("\n").find((l) => l.startsWith("WALLS "))!.slice(6)) as [number, number, number, number][];
  assert.ok(walls.length >= 7, `${walls.length} walls`);
  const over = (a0: number, a1: number, b0: number, b1: number) => Math.min(a1, b1) - Math.max(a0, b0);
  for (let i = 0; i < walls.length; i++) {
    for (let j = i + 1; j < walls.length; j++) {
      const [a, b] = [walls[i]!, walls[j]!];
      assert.ok(!(over(a[0], a[1], b[0], b[1]) > 1e-6 && over(a[2], a[3], b[2], b[3]) > 1e-6), `walls ${a} and ${b} overlap`);
    }
  }
  // The inside corner (-49.7, -2.5) stays closed: the corridor back wall meets the side walls. It is open over the
  // Entrance C link (x -131.2..-117.92) and the stub beside it, and meets the link's north wall.
  const back = walls.filter((w) => Math.abs(w[2] + 2.5) < 1e-6 && Math.abs(w[3] + 2.2) < 1e-6);
  assert.deepEqual(back.map((w) => w.map((v) => +v.toFixed(4))), [[-117.62, -50, -2.5, -2.2]]);
});

// A broken params/concourse.public fails the shell build before the bake (shell.py open_rects).
test("open_rects: overlapping or disconnected public rects fail the build", { skip: !hasBlender, timeout: 300_000 }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "shell-rects-"));
  const cases: [Rect, RegExp][] = [
    [{ name: "overlap", x0: -80, x1: -45, z0: -9.7, z1: -2.5 }, /open rects .* overlap/],
    [{ name: "island", x0: 100, x1: 110, z0: -5, z1: 5 }, /open rects are not connected/],
  ];
  for (const [rect, msg] of cases) {
    const bad = structuredClone(params);
    bad.concourse.public.push(rect);
    const json = join(dir, `${rect.name}.json`);
    writeFileSync(json, JSON.stringify(bad));
    const expr = ["import sys, json", "sys.path.insert(0, 'scripts/blender')", "import shell", `shell.open_rects(json.load(open(${JSON.stringify(json)})))`].join("\n");
    await assert.rejects(run(blender, ["-b", "--factory-startup", "--python-exit-code", "1", "--python-expr", expr], root, 240_000), msg);
  }
});

// shell.py check_entrances: street circulation inside exactly one well of its entrance, wells inside their passages.
test("entrances: every street circulation footprint in one well of its entrance, every well inside its passage", { skip: !hasBlender, timeout: 300_000 }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "shell-entrances-"));
  const check = async (name: string, p: Params): Promise<string> => {
    const json = join(dir, `${name}.json`);
    writeFileSync(json, JSON.stringify(p));
    const expr = ["import sys, json", "sys.path.insert(0, 'scripts/blender')", "import shell", `p = json.load(open(${JSON.stringify(json)}))`, "shell.open_rects(p)", "shell.check_entrances(p)", "shell.railings(p)", "print('ENTRANCES OK')"].join("\n");
    return run(blender, ["-b", "--factory-startup", "--python-exit-code", "1", "--python-expr", expr], root, 240_000);
  };
  assert.match(await check("committed", params), /ENTRANCES OK/);
  const cases: [string, (p: Params) => void, RegExp][] = [
    ["stair-out", (p) => (p.street_stairs[0]!.z += 2), /street stair C: footprint .* must lie inside exactly one well of ENT-C \(inside 0\)/],
    ["esc-out", (p) => (p.facilities.find((f) => f.id === "ESC-C3")!.x -= 1), /ESC-C3: footprint .* must lie inside exactly one well/],
    ["wrong-entrance", (p) => (p.street_stairs[0]!.entrance = "B"), /street stair B: footprint .* must lie inside exactly one well of ENT-B/],
    ["short-passage", (p) => (p.entrances.find((e) => e.id === "ENT-F")!.passage[1]!.x1 = 60), /ENT-F: well .* is not inside its passage rects/],
    ["narrow-slab", (p) => (p.entrances.find((e) => e.id === "ENT-C")!.plinth![0]!.z1 = 1.8), /ENT-C: railed well or canopy .* is not on its street slab/],
    ["lift-in-well", (p) => Object.assign(p.facilities.find((f) => f.id === "LFT-2")!, { x: -15, z: 22.3 }), /LFT-2: footprint .* must lie inside the passage rects, clear of the wells/],
    ["post-on-railing", (p) => (p.entrances.find((e) => e.id === "ENT-F")!.canopies![0]!.z1 = 21.75), /ENT-F: canopy post .* stands in a well or its railing/],
  ];
  for (const [name, edit, msg] of cases) {
    const bad = structuredClone(params);
    edit(bad);
    await assert.rejects(check(name, bad), msg, name);
  }
});

test("passages: walls outside every open rect, box wall open at each passage mouth, street and canopies up to 21 m", { skip: noShell }, async () => {
  const doc = await readGlb(SHELL);
  const passages = params.entrances.flatMap((e) => e.passage);
  const open = [...params.concourse.public, ...passages];
  for (const prim of node(doc, "SHELL-passage-walls").getMesh()!.listPrimitives()) {
    const pos = prim.getAttribute("POSITION")!;
    for (let i = 0; i < pos.getCount(); i++) {
      const [x, , z] = pos.getElement(i, [0, 0, 0]) as [number, number, number];
      const r = open.find((q) => q.x0 + 1e-4 < x && x < q.x1 - 1e-4 && q.z0 + 1e-4 < z && z < q.z1 - 1e-4);
      assert.equal(r, undefined, `passage wall vertex (${x}, ${z}) inside ${r?.name}`);
    }
  }
  // A drop, B neck (-Z); D/E connector, F drop (+Z): no box wall across the mouth at mid-height.
  const hz = params.box.width / 2 - params.finishes.wall_thickness;
  const mouths = passages.flatMap((r): [number, 1 | -1][] => [...(r.z0 <= hz && r.z1 > hz ? [[(r.x0 + r.x1) / 2, 1] as [number, 1]] : []), ...(r.z1 >= -hz && r.z0 < -hz ? [[(r.x0 + r.x1) / 2, -1] as [number, -1]] : [])]);
  assert.equal(mouths.length, 4);
  for (const [x, side] of mouths) {
    const hit = rayZ(doc, "SHELL-concourse-walls", x, 10, side * (hz - 1), side);
    assert.ok(!(Math.abs(hit) <= params.box.width / 2 + 1e-4), `box wall closed at the passage mouth x ${x} (hit z ${hit})`);
  }
  const lv = params.levels;
  assert.equal(+nodeBounds(doc, "SHELL-street").max[1]!.toFixed(4), lv.street_datum + params.entrance_style.portal.height + params.entrance_style.portal.frame, "portal frame top (the highest street part)");
  assert.equal(+nodeBounds(doc, "SHELL-entrance-A").max[1]!.toFixed(4), lv.street_datum + params.entrance.canopy_height, "canopy roof top");
  assert.equal(+nodeBounds(doc, "SHELL-passage-floor").max[1]!.toFixed(4), lv.concourse_ffl);
  assert.equal(+nodeBounds(doc, "SHELL-passage-ceiling").min[1]!.toFixed(4), lv.concourse_ffl + lv.concourse_height);
  assert.deepEqual([nodeBounds(doc, "SHELL-wells").min[1]!, nodeBounds(doc, "SHELL-wells").max[1]!].map((v) => +v.toFixed(4)), [lv.concourse_ffl + lv.roof_height, lv.street_datum - params.entrance.plinth_thickness], "well walls from the top of the passage ceilings up to the plinth underside");

  // ESC-C: upper landing (local +X end, budget height - balustrade_height above the anchor) on the street datum,
  // inside a well.
  const rise = budget.props["escalator-concourse"]!.size[1]! - (props.props.escalator!.balustrade_height as number);
  const wells = params.entrances.flatMap((e) => e.wells);
  const DIR: Record<number, [number, number]> = { 0: [1, 0], 180: [-1, 0], [-90]: [0, 1], 90: [0, -1] };
  for (const f of params.facilities.filter((x) => /^ESC-C/.test(x.id))) {
    assert.equal(node(doc, f.id).getTranslation()[1] + rise, lv.street_datum, `${f.id}: upper landing y`);
    const [dx, dz] = DIR[f.rotation_deg]!;
    const [ux, uz] = [f.x + (dx * f.length) / 2, f.z + (dz * f.length) / 2];
    assert.ok(wells.some((w) => w.x0 - 1e-6 <= ux && ux <= w.x1 + 1e-6 && w.z0 - 1e-6 <= uz && uz <= w.z1 + 1e-6), `${f.id}: upper end (${ux}, ${uz}) in a well`);
  }
});

test("baffles: blades of one mesh across the middle of the platform's ceiling, none over an opening", { skip: noShell }, async () => {
  const doc = await readGlb(SHELL);
  const children = node(doc, "SHELL-baffles").listChildren();
  assert.equal(new Set(children.map((c) => c.getMesh())).size, 1);
  assert.deepEqual(children.map((c) => c.getName()), children.map((_, i) => `SHELL-baffle-${String(i).padStart(4, "0")}`));
  const { baffle_depth, baffle_reach } = params.platform.ceiling, y = params.levels.platform_height;
  const b = nodeBounds(doc, "SHELL-baffle-0000");
  assert.deepEqual([b.min[1], b.max[1], b.min[2], b.max[2]].map((v) => +v!.toFixed(4)), [y - baffle_depth, y, -baffle_reach, baffle_reach].map((v) => +v.toFixed(4)));
  const xs = children.map((c) => c.getWorldTranslation()[0]);
  for (const o of OPENINGS) assert.ok(xs.every((x) => x < o.x0 || x > o.x1), `a blade over the opening ${o.x0}..${o.x1}`);
  assert.ok(Math.min(...xs) < -62 && Math.max(...xs) > 62, "from end wall to end wall");
});

function nodeBounds(doc: Document, name: string): { min: number[]; max: number[] } {
  const n = doc.getRoot().listNodes().find((x) => x.getName() === name);
  assert.ok(n, `missing node ${name}`);
  return getBounds(n);
}

test("rails: top at -bed_depth on both tracks, nothing above the car floor line", { skip: noShell }, async () => {
  const doc = await readGlb(SHELL);
  const { track, levels } = params;
  const railTop = levels.platform_ffl - track.bed_depth;
  const rails = nodeBounds(doc, "SHELL-rails");
  assert.equal(+rails.max[1]!.toFixed(4), railTop);
  const outer = track.centre_offset + (track.gauge + 2 * track.rail_head_width) / 2;
  assert.equal(+rails.max[2]!.toFixed(4), +outer.toFixed(4));
  assert.equal(+rails.min[2]!.toFixed(4), +(-outer).toFixed(4));
  for (const name of ["SHELL-trackbed-1", "SHELL-trackbed-2"]) assert.ok(nodeBounds(doc, name).max[1]! < railTop, `${name} above rail top`);
});

// The stairs have no lightmap, so the side of one is a flat grey surface: a way must end at a wall in front of it.
test("Entrance F: the way in ends at a wall, not at the side of its stair", { skip: noShell }, async () => {
  const doc = await readGlb(SHELL);
  const [drop, foot] = ["F-drop", "F-foot"].map((name) => params.entrances.flatMap((e) => e.passage).find((q) => q.name === name)!);
  for (const x of [drop!.x0 + 0.3, (drop!.x0 + drop!.x1) / 2, drop!.x1 - 0.3]) {
    assert.equal(rayZ(doc, "SHELL-passage-walls", x, 9.5, (drop!.z0 + drop!.z1) / 2, 1).toFixed(3), foot!.z1.toFixed(3), `no wall at the end of the drop at x ${x}`);
  }
  const stair = params.facilities.find((f) => f.id === "STR-C4")!;
  assert.ok(drop!.x1 <= stair.x - stair.length / 2, "the drop ends before the foot of the stair");
});

// shell.py passage_strip: passages carry an LED row on each rect's centreline along its walking direction (along Z
// where the rect reaches a long box wall, else its longer side; else they bake dark), cut over the wells and street lifts.
// Where a well lies on the centreline and leaves 1 m or more beside it, the row hangs there, uncut.
// At B only beside the escalator in the south: the other way round neither finger has a metre to spare.
const BESIDE_WELL: Record<string, number> = { "D-strip": 23.43, ...(params.facilities.find((f) => f.id === "ESC-C2")!.x < 30 && { "B-escalator": 26.5 }) };
test("led strips: one row per passage rect with room for one, clear of the wells and street lifts, on the free side of a well", { skip: !hasBlender, timeout: 300_000 }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "shell-led-"));
  const json = join(dir, "p.json");
  writeFileSync(json, JSON.stringify(params));
  const expr = [
    "import sys, json",
    "sys.path.insert(0, 'scripts/blender')",
    "import shell",
    `p = json.load(open(${JSON.stringify(json)}))`,
    "holes = shell.wells(p) + shell.street_lift_footprints(p)",
    "print('LED ' + json.dumps({'holes': holes, 'rows': [[r, shell.passage_strip(p, r, 11.2, holes).verts] for r in shell.passage_rects(p)]}))",
  ].join("\n");
  const out = await run(blender, ["-b", "--factory-startup", "--python-exit-code", "1", "--python-expr", expr], root, 240_000);
  const s = JSON.parse(out.split("\n").find((l) => l.startsWith("LED "))!.slice(4)) as { holes: number[][]; rows: [number[], [number, number, number][]][] };
  assert.equal(s.rows.length, params.entrances.flatMap((e) => e.passage).length);
  for (const [r, verts] of s.rows) {
    const hz = params.box.width / 2 - params.finishes.wall_thickness;
    const atWall = [-hz, hz].some((w) => r[2]! - 1e-6 <= w && w <= r[3]! + 1e-6);
    const alongX = r[1]! - r[0]! >= r[3]! - r[2]! && !atWall;
    const { name } = params.entrances.flatMap((e) => e.passage).find((q) => q.x0 === r[0] && q.x1 === r[1] && q.z0 === r[2] && q.z1 === r[3])!;
    const line = BESIDE_WELL[name] ?? (alongX ? (r[2]! + r[3]!) / 2 : (r[0]! + r[1]!) / 2);
    // Behind the head of a stair or a lift shaft a few decimetres are left of the passage: no lamp for those.
    const [from, to, low, high] = alongX ? [0, 1, 2, 3] : [2, 3, 0, 1];
    let [end, longest] = [r[from]!, 0];
    for (const h of [...s.holes.filter((q) => q[low]! < line && line < q[high]!).sort((a, b) => a[from]! - b[from]!), r.map((_, i) => r[i === from ? to : i]!)]) {
      longest = Math.max(longest, Math.min(h[from]!, r[to]!) - end);
      end = Math.max(end, h[to]!);
    }
    assert.equal(verts.length > 0, longest >= params.lighting.led.min_length, `${name}: ${verts.length} corners of an LED row, ${longest.toFixed(2)} m free`);
    if (name in BESIDE_WELL) assert.equal(verts.length, 8, `${name}: one row from end to end`);
    for (const [x, y, z] of verts) {
      assert.ok(Math.abs((alongX ? z : x) - line) <= 0.05 + 1e-6, `passage ${r}: vertex (${x}, ${z}) off the line ${line}`);
      assert.ok(y <= 11.2 + 1e-6 && r[0]! - 1e-6 <= x && x <= r[1]! + 1e-6 && r[2]! - 1e-6 <= z && z <= r[3]! + 1e-6, `passage ${r}: vertex outside`);
      for (const h of s.holes) assert.ok(!(h[0]! + 1e-6 < x && x < h[1]! - 1e-6 && h[2]! + 1e-6 < z && z < h[3]! - 1e-6), `passage ${r}: vertex (${x}, ${z}) over ${h}`);
    }
  }
});

// shell.py led_strips: no concourse-level strip box crosses the wall of a room (ticket office, amenity, retail unit), which
// reaches the ceiling, one lamp hangs in each room with a window and one before each door of the others, and none is a stub;
// the C link and B neck rows run along Z through their mouths.
test("led strips: one lamp in every room with a window and before every door of the others, the rows clear of all rooms, passage rows at the box wall along Z", { skip: !hasBlender, timeout: 300_000 }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "shell-led-rooms-"));
  const json = join(dir, "p.json");
  writeFileSync(json, JSON.stringify(params));
  const expr = [
    "import sys, json",
    "sys.path.insert(0, 'scripts/blender')",
    "import shell",
    `p = json.load(open(${JSON.stringify(json)}))`,
    "m = shell.led_strips(p)",
    "faces = [[m.verts[i] for i in f] for f in m.faces]",
    "rects = [[min(v[0] for v in f), max(v[0] for v in f), min(v[2] for v in f), max(v[2] for v in f)] for f in faces if min(v[1] for v in f) > p['levels']['concourse_ffl']]",
    "print('LEDROOMS ' + json.dumps({'strips': rects, 'rooms': [[n, r] for n, r in shell.item_rects(p) if ' room at ' in n]}))",
  ].join("\n");
  const out = await run(blender, ["-b", "--factory-startup", "--python-exit-code", "1", "--python-expr", expr], root, 240_000);
  const s = JSON.parse(out.split("\n").find((l) => l.startsWith("LEDROOMS "))!.slice(9)) as { strips: number[][]; rooms: [string, number[]][] };
  assert.equal(s.rooms.length, params.ticket_offices.length + 2 + params.amenities.length + params.retail_units.length, "two of them the offices in the gate lines");
  const over = (a0: number, a1: number, b0: number, b1: number) => Math.min(a1, b1) - Math.max(a0, b0);
  for (const [name, r] of s.rooms) {
    const lamps = s.strips.filter((b) => over(b[0]!, b[1]!, r[0]!, r[1]!) > 1e-6 && over(b[2]!, b[3]!, r[2]!, r[3]!) > 1e-6);
    // The top and the underside of one box; its sides have no area in plan.
    assert.equal(lamps.length, name.startsWith("doors") ? 0 : 2, `LED strips over ${name} ${r}`);
    for (const b of lamps) assert.ok(r[0]! < b[0]! - 0.4 && b[1]! + 0.4 < r[1]! && r[2]! < b[2]! - 0.4 && b[3]! + 0.4 < r[3]!, `LED strip ${b} crosses ${name} ${r}`);
  }
  for (const a of params.amenities) for (const door of a.doors) {
    const x = a.x - door, front = a.z - a.depth;
    assert.ok(s.strips.some((b) => b[0]! < x - 1 && x + 1 < b[1]! && b[1]! - b[0]! < 3 && front - 2 < b[2]! && b[3]! < front - 0.5), `no lamp before the door at x ${x} of the ${a.kind}`);
  }
  // The rows stop at the rooms, so every niche beside one, wide enough to stand in, has its own.
  const [office, half] = [params.ticket_offices[1]!, params.ticket_office.width / 2], [shopS, shopN] = params.retail_units;
  for (const [x, z] of [[hall.x0 + 1, (shopS!.z + shopS!.width / 2 + hall.z1) / 2], [hall.x1 - 1, (hall.z0 + office.z - half) / 2], [hall.x1 - 1, (office.z + half + shopN!.z - shopN!.width / 2) / 2]] as const) {
    assert.ok(s.strips.some((b) => b[0]! < x && x < b[1]! && b[2]! < z && z < b[3]!), `no lamp in the niche at (${x}, ${z.toFixed(2)})`);
  }
  const along = s.strips.filter((b) => b[3]! - b[2]! > 1e-6 && b[1]! - b[0]! > b[3]! - b[2]!);
  assert.deepEqual(along.filter((b) => b[1]! - b[0]! < params.lighting.led.min_length - 1e-6), [], "stubs of a row");
  for (const name of ["C-link", "B-neck"]) {
    const r = params.entrances.flatMap((e) => e.passage).find((q) => q.name === name)!;
    const inside = s.strips.filter((b) => r.x0 <= b[0]! && b[1]! <= r.x1 && r.z0 <= b[2]! && b[3]! <= r.z1);
    assert.ok(inside.length > 0 && inside.every((b) => b[1]! - b[0]! < b[3]! - b[2]! || b[3]! - b[2]! < 1e-6), `${name}: row not along Z`);
  }
});

// shell.py scissors crossing: two crossover legs at 1:frog_ratio crossing z 0 at x_centre, their rail heads below the
// main rail top (no coplanar faces), and one full-width slab under the crossing instead of two strips.
test("scissors: legs cross at x_centre, rail tops below the main rails, slab boxes do not overlap", { skip: !hasBlender, timeout: 300_000 }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "shell-scissors-"));
  const json = join(dir, "p.json");
  writeFileSync(json, JSON.stringify(params));
  const expr = [
    "import sys, json",
    "sys.path.insert(0, 'scripts/blender')",
    "import shell",
    `p = json.load(open(${JSON.stringify(json)}))`,
    "print('SCISSORS ' + json.dumps({'legs': shell.scissors_legs(p), 'rails': shell.rails(p).verts, 'legRails': shell.scissors_rails(p).verts,",
    "  'slabs': shell.slab_track_rects(p, -1) + shell.slab_track_rects(p, 1), 'machines': shell.point_machines(p).verts}))",
  ].join("\n");
  const out = await run(blender, ["-b", "--factory-startup", "--python-exit-code", "1", "--python-expr", expr], root, 240_000);
  const s = JSON.parse(out.split("\n").find((l) => l.startsWith("SCISSORS "))!.slice(9)) as {
    legs: [[number, number], [number, number]][];
    rails: [number, number, number][];
    legRails: [number, number, number][];
    slabs: [number, number, number, number][];
    machines: [number, number, number][];
  };
  const { track, levels } = params;
  const railTop = levels.platform_ffl - track.bed_depth;
  for (const side of [-1, 1]) {
    const xs = s.rails.filter(([, , z]) => Math.sign(z) === side).map(([x]) => x);
    assert.deepEqual([Math.min(...xs), Math.max(...xs)].map((v) => +v.toFixed(4)), [-256.5, 142.9], `track ${side} rails span`);
  }
  assert.equal(s.legs.length, 2);
  for (const [[ax, az], [bx, bz]] of s.legs) {
    assert.deepEqual([ax, bx].map((v) => +v.toFixed(4)), [-180.8, -75.2]);
    assert.deepEqual([Math.abs(az), Math.abs(bz)], [track.centre_offset, track.centre_offset]);
    assert.ok(Math.sign(az) !== Math.sign(bz), "leg crosses between the tracks");
    assert.ok(Math.abs(ax + ((bx - ax) * -az) / (bz - az) - -128) < 0.05, "leg crosses z 0 at x -128");
  }
  assert.ok(s.legRails.length > 0);
  for (const [x, y] of s.legRails) {
    assert.ok(-180.9 < x && x < -75.1, `leg rail vertex x ${x} outside the crossing`);
    assert.ok(y < railTop - 1e-4, `leg rail vertex at y ${y}: not below the main rail top ${railTop}`);
  }
  assert.equal(s.machines.length, 4 * 8, "four point machines");
  const over = (a0: number, a1: number, b0: number, b1: number) => Math.min(a1, b1) - Math.max(a0, b0);
  for (let i = 0; i < s.slabs.length; i++) {
    for (let j = i + 1; j < s.slabs.length; j++) {
      const [a, b] = [s.slabs[i]!, s.slabs[j]!];
      assert.ok(!(over(a[0], a[1], b[0], b[1]) > 1e-6 && over(a[2], a[3], b[2], b[3]) > 1e-6), `slab boxes ${a} and ${b} overlap`);
    }
  }
  const half = +(track.centre_offset + track.slab_width / 2).toFixed(4);
  const under = s.slabs.filter((r) => r[0] <= -180.8 + 1e-6 && r[1] >= -75.2 - 1e-6).map((r) => [r[2], r[3]].map((v) => +v.toFixed(4)));
  assert.deepEqual(under.sort((a, b) => a[0]! - b[0]!), [[-half, 0], [0, half]], "one full-width slab under the crossing");
});

test("railings, rooms and staff doors: one glass and one steel mesh, door leaf nodes closed at their hinges", { skip: noShell }, async () => {
  const doc = await readGlb(SHELL);
  const { levels, staff_door: d } = params;
  for (const name of ["SHELL-glass", "SHELL-steel"]) {
    const prims = node(doc, name).getMesh()?.listPrimitives() ?? [];
    assert.equal(prims.length, 1, `${name}: one primitive (merged by material)`);
  }
  const glass = nodeBounds(doc, "SHELL-glass");
  const riser = Math.max(...params.facilities.filter((f) => /^STR-P/.test(f.id)).map((f) => 8 / (f.steps ?? 48)));
  assert.equal(+glass.min[1]!.toFixed(4), +(levels.platform_ffl - riser).toFixed(4), "stair glass set one riser into the platform floor");
  const voids = params.facilities.filter((f) => /^(ESC|STR)-P/.test(f.id));
  assert.ok(glass.min[0]! < Math.min(...voids.map((f) => f.x)) && glass.max[0]! > Math.max(...voids.map((f) => f.x)));

  // Doors in the corridor's end wall, in the hall's north wall and in the corridor's east wall (prayer room, health post), hinges at
  // their right jambs seen from the room behind. Leaves closed: in the wall plane behind the face, door width along the wall.
  assert.deepEqual(params.staff_doors.map((s) => [s.x, s.z, s.rotation_deg]), [[-140.32, -6.1, 90], [52, 6.6, -90], [-73, -2.5, 180], [-78, -2.5, 180]]);
  const hinges = [[-140.32, -6.6], [52, 7.1], [-73.5, -2.5], [-78.5, -2.5]];
  params.staff_doors.forEach((s, i) => {
    const door = node(doc, `SHELL-staff-door-${i + 1}`);
    assert.deepEqual(door.getTranslation().map((v) => +v.toFixed(4)), [hinges[i]![0]!, levels.concourse_ffl, hinges[i]![1]!]);
    assert.deepEqual(door.getRotation(), [0, 0, 0, 1]);
    assert.deepEqual(door.getExtras(), { hingeAxis: "y", swingAngleDeg: d.swing_angle_deg, restState: "closed" });
    const leaf = nodeBounds(doc, `SHELL-staff-door-${i + 1}-leaf`);
    const { at } = frame(s);
    const [a, b] = [at(-d.width / 2, 0, -d.leaf_thickness), at(d.width / 2, 0, 0)];
    const want = [0, 2].flatMap((k) => [Math.min(a[k]!, b[k]!), Math.max(a[k]!, b[k]!)]);
    assert.deepEqual([leaf.min[0], leaf.max[0], leaf.min[2], leaf.max[2]].map((v) => +v!.toFixed(4)), want.map((v) => +v.toFixed(4)), `door ${i + 1}: leaf in the wall`);
    assert.equal(+(leaf.max[1]! - leaf.min[1]!).toFixed(4), d.height);
  });

  // Paid-area fence: glass and rail along the side fence from GATE-1 to GATE-2 but for the side exit, none inside the gates.
  const vertsOf = (name: string) => {
    const pos = node(doc, name).getMesh()!.listPrimitives()[0]!.getAttribute("POSITION")!;
    return Array.from({ length: pos.getCount() }, (_, i) => pos.getElement(i, [0, 0, 0]) as [number, number, number]);
  };
  const verts = vertsOf("SHELL-glass");
  const gates = params.facilities.filter((f) => f.id.startsWith("GATE-"));
  const { side_fence_z: fz, side_exit: exit } = params.paid_area, half = params.railings.rail_width / 2;
  // On the -Z face of the glass and of the rail (the pieces in the gate lines start at the +Z face).
  const endsAt = (all: [number, number, number][], z: number) => [...new Set(all.filter((v) => Math.abs(v[2] - z) < 1e-3).map(([x]) => +x.toFixed(4)))].sort((a, b) => a - b);
  assert.deepEqual(endsAt(verts, fz - 0.006), [gates[0]!.x, exit.x0, exit.x1, gates[1]!.x]);
  assert.deepEqual(endsAt(vertsOf("SHELL-steel"), fz - half), [gates[0]!.x - half, exit.x0, exit.x1, gates[1]!.x + half].map((v) => +v.toFixed(4)));
  for (const g of gates) for (const [, z0, z1] of gateGroups(g)) {
    const inside = verts.find(([x, , z]) => Math.abs(x - g.x) < g.width / 2 - 1e-4 && z > z0 + 1e-4 && z < z1 - 1e-4);
    assert.equal(inside, undefined, `${g.id}: fence glass between its gates`);
  }
});

/** [name, z0, z1] of the two groups of gates of one line: from the ticket office outwards. */
function gateGroups(g: { id: string }): [string, number, number][] {
  const q = params.gate_line, half = q.office_width / 2;
  const wide = (side: "west" | "east") => q.lanes[side] * q.lane_pitch + q.cabinet_reach[0] + q.cabinet_reach[1] + (q.wide === side ? q.wide_length : 0);
  return [[`${g.id} west`, -half - wide("west"), -half], [`${g.id} east`, half, half + wide("east")]];
}

test("gate lines: a ticket office in the middle and a group of gates on both sides, between the side fence and the wall", () => {
  const gates = params.facilities.filter((f) => f.kind === "gate");
  assert.equal(gates.length, 2);
  assert.equal(+(gates[1]!.x - gates[0]!.x).toFixed(4), 62, "gate line to gate line: 51 to 62 m on the map");
  for (const g of gates) {
    const [[, w0, w1], [, e0, e1]] = gateGroups(g) as [[string, number, number], [string, number, number]];
    assert.deepEqual([w1, e0], [-2.7, 2.7], g.id);
    assert.ok(params.paid_area.side_fence_z <= w0 && e1 <= params.box.width / 2 - params.finishes.wall_thickness);
  }
});

test("rooms: two ticket offices at the walls on the unpaid side, toilets and nursing in the paid area", () => {
  const [g1, g2] = params.facilities.filter((f) => f.id.startsWith("GATE-")).map((g) => g.x).sort((a, b) => a - b) as [number, number];
  assert.equal(params.ticket_offices.length, 2);
  for (const o of params.ticket_offices) assert.ok(o.x < g1 || o.x > g2, `ticket office x ${o.x} in the paid area`);
  for (const kind of ["toilets", "nursing"]) {
    const a = params.amenities.find((r) => r.kind === kind)!;
    assert.ok(g1 < a.x - a.width / 2 && a.x + a.width / 2 < g2 && a.z - a.depth > params.paid_area.side_fence_z, `${kind} not in the paid area`);
  }
  assert.deepEqual(params.amenities.map((a) => a.kind).sort(), ["nursing", "toilets"]);
  assert.equal(params.kiosks.length, 7);
  assert.equal(params.info_points.length, 2);
});

test("kiosks and info counters: 7 + 2 boxes in SHELL-kiosks, back wall_gap off the wall", { skip: noShell }, async () => {
  const doc = await readGlb(SHELL);
  const prims = node(doc, "SHELL-kiosks").getMesh()!.listPrimitives();
  assert.deepEqual(prims.map((q) => q.getMaterial()?.getName()).sort(), ["mat.sign-panel", "mat.wall-panel"]);
  const body = prims.find((q) => q.getMaterial()?.getName() === "mat.wall-panel")!.getAttribute("POSITION")!;
  const verts = Array.from({ length: body.getCount() }, (_, i) => body.getElement(i, [0, 0, 0]).map((v) => +v.toFixed(4)));
  const gap = params.kiosk.wall_gap;
  const items = [
    ...params.kiosks.map((k) => ({ ...k, ...params.kiosk.types[k.type]! })),
    ...params.info_points.map((i) => ({ ...i, ...params.info_counter })),
  ];
  assert.equal(items.length, 9);
  for (const k of items) {
    const dir = k.rotation_deg === 180 ? -1 : 1;
    // Front top corners of each box.
    for (const sx of [-1, 1]) {
      const c = [k.x + (sx * k.width) / 2, params.levels.concourse_ffl + k.height, k.z + dir * (gap + k.depth)].map((v) => +v.toFixed(4));
      assert.ok(verts.some((v) => v[0] === c[0] && v[1] === c[1] && v[2] === c[2]), `no kiosk corner at ${c}`);
    }
  }
});

// shell.py check_rooms: a room, kiosk, counter, door swing or fence on a void, a passage mouth, a gate or another room;
// a staff door outside the public boundary walls.
test("rooms: overlapping a void, a passage mouth, a gate or another room fails the build", { skip: !hasBlender, timeout: 300_000 }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "shell-rooms-"));
  const check = async (name: string, p: Params): Promise<string> => {
    const json = join(dir, `${name}.json`);
    writeFileSync(json, JSON.stringify(p));
    const expr = ["import sys, json", "sys.path.insert(0, 'scripts/blender')", "import shell", `p = json.load(open(${JSON.stringify(json)}))`, "shell.check_rooms(p)", "print('ROOMS OK')"].join("\n");
    return run(blender, ["-b", "--factory-startup", "--python-exit-code", "1", "--python-expr", expr], root, 240_000);
  };
  assert.match(await check("committed", params), /ROOMS OK/);
  const cases: [string, (p: Params) => void, RegExp][] = [
    ["toilets-on-void", (p) => (p.amenities.find((a) => a.kind === "toilets")!.z = 4.5), /RuntimeError: doors room at \(3, 4.5\): .* overlaps void/],
    ["retail-on-mouth", (p) => Object.assign(p.retail_units[0]!, { x: 37, z: -9.7, rotation_deg: 0 }), /RuntimeError: shopfront room at \(37, -9.7\): .* overlaps passage mouth/],
    ["counter-on-gate", (p) => Object.assign(p.info_points[0]!, { x: -34.8, z: 4.5 }), /RuntimeError: info counter at \(-34.8, 4.5\): .* overlaps gates of GATE-1/],
    ["counter-in-column", (p) => Object.assign(p.info_points[0]!, { x: gateX[0]! + PITCH, z: 3.3 }), /RuntimeError: info counter at \(-2.*, 3.3\): .* overlaps column at/],
    ["counter-in-side-exit", (p) => Object.assign(p.info_points[0]!, { x: -3, z: -6 }), /RuntimeError: info counter at \(-3, -6\): .* overlaps gates of the side exit/],
    ["kiosk-on-kiosk", (p) => (p.kiosks[1]!.x = -125.5), /RuntimeError: vending kiosk at \(-126, -9.7\): .* overlaps vending kiosk at \(-125.5, -9.7\)/],
    ["office-off-public", (p) => (p.ticket_offices[0]!.z = 8), /RuntimeError: window room at \(-49.7, 8\): .* must lie inside the public concourse rects/],
    ["office-door-at-gates", (p) => (p.gate_line.office_outside = 2.4), /RuntimeError: ticket office door at .* overlaps gates of GATE-1/],
    ["door-off-wall", (p) => (p.staff_doors[0]!.x = -150), /RuntimeError: staff door opening .* must lie inside exactly one public boundary wall/],
    // The answers of the owner change numbers of the gate line: too many lanes must say so.
    ["too-many-lanes", (p) => (p.gate_line.lanes.east = 9), /RuntimeError: GATE-1: the gates and the ticket office take z .* is free between the side fence and the wall/],
    ["short-footprint", (p) => (p.facilities.find((f) => f.id === "GATE-2")!.length = 8), /RuntimeError: GATE-2: its footprint .* must hold its gates/],
  ];
  for (const [name, edit, msg] of cases) {
    const bad = structuredClone(params);
    edit(bad);
    await assert.rejects(check(name, bad), msg, name);
  }
});

// World P1 (decision 108): floor bands under SHELL-tactile, styled entrances, pavement and road under SHELL-street.
test("world P1: floor bands, styled entrances A / B, pavement with paving texture, road", { skip: noShell }, async () => {
  const doc = await readGlb(SHELL);
  const bands = node(doc, "SHELL-floor-bands");
  assert.equal(bands.getParentNode()?.getName(), "SHELL-tactile", "bands ghost with the tactile strips in the cutaway");
  assert.deepEqual(bands.getMesh()!.listPrimitives().map((p) => p.getMaterial()?.getName()), ["mat.floor-band", "mat.tactile-guide"]);
  const b = nodeBounds(doc, "SHELL-floor-bands");
  assert.deepEqual([+b.min[1]!.toFixed(4), +b.max[1]!.toFixed(4)], [0, 8.008], "bands on the platform (0) and concourse (8) floors");
  for (const level of ["concourse", "platform"]) for (const kind of ["band", "guide"]) assert.ok(params.floor_bands.items.some((i) => i.level === level && i.kind === kind), `${kind} on the ${level}`);
  for (const name of ["SHELL-entrance-A", "SHELL-entrance-B", "SHELL-pavement", "SHELL-road"]) assert.equal(node(doc, name).getParentNode()?.getName(), "SHELL-street", `${name}: hidden with SHELL-street`);
  assert.deepEqual(["A", "B"].map((l) => node(doc, `SHELL-entrance-${l}`).getExtras().entranceStyle), ["canopy", "portal"]);
  assert.deepEqual(params.entrances.filter((e) => e.style).map((e) => [e.id, e.style]), [["ENT-A", "canopy"], ["ENT-B", "portal"]]);
  const mats = (name: string) => node(doc, name).getMesh()!.listPrimitives().map((p) => p.getMaterial()!.getName());
  for (const m of ["mat.canopy-white", "mat.glass-green", "mat.psd-glass", "mat.stair-stone", "mat.queue-line", "mat.stainless", "mat.led-strip"]) assert.ok(mats("SHELL-entrance-A").includes(m), `A: ${m}`);
  for (const m of ["mat.portal-cladding", "mat.led-strip", "mat.stair-stone", "mat.queue-line"]) assert.ok(mats("SHELL-entrance-B").includes(m), `B: ${m}`);
  const paving = node(doc, "SHELL-pavement").getMesh()!.listPrimitives()[0]!.getMaterial()!;
  assert.equal(paving.getName(), "mat.paving");
  assert.equal(paving.getBaseColorTexture()?.getSize()?.[0], params.street.paving.size_px, "paving texture");
  assert.equal(paving.getBaseColorTextureInfo()?.getTexCoord(), 0, "paving on the metre box projection");
  const top = Math.max(...doc.getRoot().listNodes().find((n) => n.getName() === "SHELL-pavement")!.getMesh()!.listPrimitives()[0]!.getAttribute("POSITION")!.getArray()!.filter((_, i) => i % 3 === 1));
  assert.equal(+top.toFixed(4), params.levels.street_datum - params.entrance_style.threshold_rise, "pavement threshold_rise below the street datum");
  assert.deepEqual(mats("SHELL-road"), ["mat.asphalt", "mat.road-marking"]);
});

test("floor bands and street: an item off its floor or on an obstacle fails the build", { skip: !hasBlender, timeout: 300_000 }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "shell-world-"));
  const check = async (name: string, p: Params): Promise<string> => {
    const json = join(dir, `${name}.json`);
    writeFileSync(json, JSON.stringify(p));
    const expr = ["import sys, json", "sys.path.insert(0, 'scripts/blender')", "import shell", `p = json.load(open(${JSON.stringify(json)}))`, "shell.check_floor_bands(p)", "shell.check_street(p)", "print('WORLD OK')"].join("\n");
    return run(blender, ["-b", "--factory-startup", "--python-exit-code", "1", "--python-expr", expr], root, 240_000);
  };
  assert.match(await check("committed", params), /WORLD OK/);
  const item = (p: Params, i: number) => p.floor_bands.items[i]!;
  const cases: [string, (p: Params) => void, RegExp][] = [
    ["band-under-stair-wall", (p) => Object.assign(item(p, p.floor_bands.items.findIndex((i) => i.level === "platform")), { x0: -30, x1: -29, z0: 1.82, z1: 1.9 }), /floor band .* overlaps wall round the stairs/],
    ["guide-on-room", (p) => Object.assign(item(p, 1), { x0: -37.4, x1: -37.1 }), /floor guide .* overlaps office room/],
    ["guide-on-column", (p) => Object.assign(item(p, 4), { x0: gateX[0]! + PITCH - 0.1, x1: gateX[0]! + PITCH + 0.1, z0: 2.2, z1: 2.8 }), /floor guide .* overlaps .*column/],
    ["band-off-floor", (p) => Object.assign(item(p, 5), { z0: -9.7, z1: 0 }), /floor band .* is not on the concourse floor/],
    ["hedge-on-plinth", (p) => Object.assign(p.street.hedges[2]!, { z0: -25, z1: -24 }), /street hedges .* must lie on a pavement rect, clear of the plinths and steps/],
  ];
  for (const [name, edit, msg] of cases) {
    const bad = structuredClone(params);
    edit(bad);
    await assert.rejects(check(name, bad), msg, name);
  }
});

// Footprint half extents along X / Z after rotation_deg (multiples of 90).
const half = (f: { length: number; width: number; rotation_deg: number }): [number, number] => (f.rotation_deg % 180 === 0 ? [f.length / 2, f.width / 2] : [f.width / 2, f.length / 2]);

const hall = params.concourse.public.find((r) => r.name === "hall")!;
const gateX = params.facilities.filter((f) => f.kind === "gate").map((f) => f.x);
const { pairs_between_gates: PAIRS, pairs_beyond_gates: BEYOND } = params.columns;
const PITCH = (gateX[1]! - gateX[0]!) / (PAIRS + 1);

test("columns: pairs at one pitch between the gate lines, one more pair beyond each, the platform's right under them", { skip: noShell }, async () => {
  const doc = await readGlb(SHELL);
  const { thickness, across, platform_margin } = params.columns, { levels } = params;
  const at = (name: string): Map<string, number[]> => {
    const found = new Map<string, number[]>();
    for (const [a, b, c] of triangles(doc, [name])) for (const v of [a, b, c]) {
      const x = gateX[0]! + Math.round((v[0] - gateX[0]!) / PITCH) * PITCH, z = (Math.sign(v[2]) * across) / 2;
      assert.ok(Math.hypot(v[0] - x, v[2] - z) < thickness / 2 + 1e-3, `${name}: a corner at (${v[0]}, ${v[2]}) belongs to no column`);
      const key = `${x.toFixed(2)} ${z}`;
      found.set(key, [Math.min(found.get(key)?.[0] ?? Infinity, v[1]), Math.max(found.get(key)?.[1] ?? -Infinity, v[1])]);
    }
    return found;
  };
  const upper = at("SHELL-concourse-columns"), lower = at("SHELL-platform-columns");
  const xs = (m: Map<string, number[]>) => [...new Set([...m.keys()].map((k) => +k.split(" ")[0]!))].sort((a, b) => a - b);
  const inHall = Array.from({ length: PAIRS + 2 * BEYOND + 2 }, (_, i) => i - BEYOND).filter((k) => k !== 0 && k !== PAIRS + 1);
  assert.deepEqual(xs(upper), inHall.map((k) => +(gateX[0]! + k * PITCH).toFixed(2)), "none in a gate line: the ticket office stands there");
  assert.equal(upper.size, 2 * inHall.length);
  assert.equal(lower.size, 2 * xs(lower).length);
  xs(lower).slice(1).forEach((x, i) => assert.ok(Math.abs(x - xs(lower)[i]! - PITCH) < 0.02, `one pitch along the platform, at x ${x}`));
  assert.ok(xs(upper).every((x) => xs(lower).includes(x)), "every column of the hall stands on one of the platform");
  assert.ok(Math.max(...xs(lower)) + PITCH > params.platform.length / 2 - platform_margin, "to the ends of the platform");
  for (const [m, floor, ceiling] of [[upper, levels.concourse_ffl, levels.concourse_ffl + params.concourse.ceiling.hall_height], [lower, 0, levels.platform_height]] as const) {
    for (const [key, [y0, y1]] of m) assert.ok(Math.abs(y0! - floor + 0.01) < 1e-3 && Math.abs(y1! - ceiling - 0.01) < 1e-3, `${key}: y ${y0}..${y1}, not 1 cm into floor and ceiling`);
  }
});

test("ceilings: 3.2 m in the corridor, 3.1 m in the hall, a vault of 4.4 m between two pairs of columns, 3.4 m on the platform, 5 m over the tracks", { skip: noShell }, async () => {
  const doc = await readGlb(SHELL);
  const concourse = triangles(doc, ["SHELL-concourse-ceiling"]), platform = triangles(doc, ["SHELL-platform-ceiling"]);
  const over = (tris: [Vec, Vec, Vec][], x: number, y: number, z: number) => +castRay(tris, [x, y + 0.5, z], [0, 1, 0]).toFixed(3) + 0.5;
  assert.equal(over(concourse, -90, 8, -6), 3.2, "corridor");
  assert.equal(over(concourse, 30, 8, -7), 3.1, "hall, beside the vaults");
  assert.equal(over(concourse, gateX[0]! + PITCH, 8, 0), 3.1, "beam over a pair of columns");
  assert.equal(over(concourse, -34.8, 8, 0), 3.1, "over the ticket office");
  const q = params.concourse.ceiling;
  // One vault in every bay, those beside the ticket offices too.
  for (const x of Array.from({ length: PAIRS + 1 + 2 * BEYOND }, (_, i) => gateX[0]! + (i - BEYOND + 0.5) * PITCH)) {
    assert.ok(Math.abs(over(concourse, x, 8, 0.01) - q.vault_crown) < 0.02, `crown of the vault at x ${x}: ${over(concourse, x, 8, 0.01)}`);
    assert.ok(Math.abs(over(concourse, x, 8, q.vault_width / 2 - 0.01) - q.hall_height - q.vault_side) < 0.03, `springing at x ${x}`);
    assert.equal(over(concourse, x, 8, q.vault_width / 2 + 0.05), 3.1, `flat beside the vault at x ${x}`);
  }
  assert.equal(over(platform, -58, 0, 0), 3.4, "platform");
  assert.equal(over(platform, 40, 0, 4.9), 2.7 , "header panel over the screen doors");
  assert.ok(Math.abs(over(platform, 40, 0, 7) - 4.95) < 1e-3, "tracks");
  // The end walls close the platform from floor to ceiling, and nothing shows past them.
  const walls = triangles(doc, ["SHELL-platform-walls"]);
  for (const side of [-1, 1]) for (const z of [-4, 0.5, 4]) for (const y of [0.1, 1.6, 3.3]) {
    assert.equal(castRay(walls, [side * 58, y, z], [side, 0, 0]).toFixed(2), "4.20", `end wall at x ${side * 62.2}, z ${z}, y ${y}`);
  }
});

test("ticket office in each gate line: it stands free, windows to the unpaid hall and to both groups of gates, a door in one side before the gates", { skip: noShell }, async () => {
  const doc = await readGlb(SHELL);
  const walls = triangles(doc, ["SHELL-concourse-walls"]), glass = triangles(doc, ["SHELL-glass"]), steel = triangles(doc, ["SHELL-steel"]);
  gateX.forEach((x, i) => {
    const out = i === 0 ? -1 : 1, mid = x + out;
    // From outside at eye height: glass before any wall in front and at both sides.
    for (const [o, d] of [[[x + out * 5, 9.6, 0], [-out, 0, 0]], [[mid, 9.6, -5], [0, 0, 1]], [[mid, 9.6, 5], [0, 0, -1]]] as [Vec, Vec][]) {
      assert.ok(castRay(glass, o, d) < castRay(walls, o, d), `GATE-${i + 1}: no window seen from ${o}`);
    }
    // The door: outside the gates, in the side towards +Z at GATE-1 and towards -Z at GATE-2. Right behind the back the opening of the stairs begins.
    const door: [Vec, Vec] = [[x + out * 2.25, 9, -5 * out], [0, 0, out]];
    assert.ok(castRay(steel, ...door) < castRay(walls, ...door), `GATE-${i + 1}: no door in the side`);
    assert.ok(castRay(walls, [x - out * 3, 9, 0], [out, 0, 0]) < castRay(steel, [x - out * 3, 9, 0], [out, 0, 0]), `GATE-${i + 1}: a door at the back`);
    assert.equal(castRay(walls, [x - out * 3, 9, 1.5], [out, 0, 0]).toFixed(2), "2.00", "its back 1 m into the paid area");
    assert.equal(castRay(walls, [mid, 8.5, 5], [0, 0, -1]).toFixed(2), "2.30", "its side at z 2.7");
  });
});

// What only the owner can see on site is a number of params/shell.yaml: the shell follows it without new code, or says why not.
test("switches: more steps, other lanes and columns pass every check of the plan, or the message names the number", { skip: !hasBlender, timeout: 300_000 }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "shell-switch-"));
  const at = (p: Params, id: string) => p.facilities.find((f) => f.id === id)!;
  const pairs = (p: Params, between: number, beyond: number) => Object.assign(p.columns, { pairs_between_gates: between, pairs_beyond_gates: beyond });
  /** The middle group on the platform with its floor band and guides, STR-P2 to x. */
  const middleTo = (p: Params, x: number) => {
    const dx = x - at(p, "STR-P2").x;
    for (const f of [at(p, "ESC-P2"), at(p, "STR-P2")]) f.x += dx;
    for (const b of p.floor_bands.items.filter((i) => i.level === "platform" && i.x0 > -20 && i.x1 < 0)) { b.x0 += dx; b.x1 += dx; }
  };
  // Every case sets all that it needs: params/shell.yaml may hold any answer of the owner.
  const cases: [string, (p: Params) => void][] = [
    ["as the parameters say", () => {}],
    // The stair grows to the south, so the lift and the middle group go 0.6 m south with its head.
    ["50 steps", (p) => {
      Object.assign(at(p, "STR-P3"), { steps: 50, length: 17.7, x: 27.5 - 17.7 / 2 });
      at(p, "LFT-1").x = 6.3;
      middleTo(p, -5.75);
      pairs(p, 5, 1);
    }],
    ["one lane and the wide gate in the west", (p) => { p.gate_line.lanes = { west: 1, east: 4 }; p.gate_line.wide = "west"; }],
    ["six pairs", (p) => { pairs(p, 6, 1); middleTo(p, -5.15); }],
    // At 12.4 m the pair beyond GATE-1 would stand in the window of the ticket office at the wall; the build says so.
    ["four pairs", (p) => { pairs(p, 4, 0); }],
    ["five lanes in the west", (p) => { p.gate_line.lanes.west = 5; p.paid_area.side_fence_z = -7.2; }],
    ["wide gates on both sides", (p) => { p.gate_line.wide = "both"; }],
    ["four pairs and one beyond", (p) => { pairs(p, 4, 1); }],
    ["both ways up of B in one well", (p) => { at(p, "ESC-C2").x = at(p, "STR-C2").x; }],
  ];
  const expr = [
    "import sys, json",
    "sys.path.insert(0, 'scripts/blender')",
    "import shell",
    "def look(p):",
    "    try:",
    "        shell.check_plan(p)",
    "    except RuntimeError as e:",
    "        return {'stops': str(e)}",
    "    f = next(f for f in p['facilities'] if f['id'] == 'STR-P3')",
    "    return {'steps': len(shell.stair_treads(p, f)), 'groups': [r[2:] for g in shell.gate_line(p) for r in shell.gate_groups(p, g)], 'columns': len(shell.columns(p, 'concourse')), 'vaults': len(shell.vault_bays(p))}",
    `print('SWITCH ' + json.dumps([look(json.load(open(f))) for f in ${JSON.stringify(cases.map(([name, edit]) => {
      const q = structuredClone(params);
      edit(q);
      const file = join(dir, `${name}.json`);
      writeFileSync(file, JSON.stringify(q));
      return file;
    }))}]))`,
  ].join("\n");
  const out = await run(blender, ["-b", "--factory-startup", "--python-exit-code", "1", "--python-expr", expr], root, 240_000);
  const seen = JSON.parse(out.split("\n").find((l) => l.startsWith("SWITCH "))!.slice(7)) as { stops?: string; steps: number; groups: number[][]; columns: number; vaults: number }[];
  assert.deepEqual(seen.map((s) => s.stops !== undefined), cases.map((_, i) => i >= cases.length - 4), seen.map((s, i) => `${cases[i]![0]}: ${s.stops ?? "stands"}`).join("\n"));
  const [base, steps, lanes, six, four, five, wide, beyond, well] = seen;
  assert.deepEqual([base!.columns, base!.vaults], [2 * (PAIRS + 2 * BEYOND), PAIRS + 1 + 2 * BEYOND]);
  assert.equal(steps!.steps, 50);
  assert.deepEqual(lanes!.groups.slice(0, 2).map((g) => g.map((v) => +v.toFixed(2))), [[-6.6, -2.7], [2.7, 7.16]]);
  assert.deepEqual([six!.columns, six!.vaults, four!.columns, four!.vaults], [16, 9, 8, 5]);
  assert.match(five!.stops!, /gate_line\.lanes.*paid_area\.side_fence_z/);
  assert.match(wide!.stops!, /gate_line\.wide must be west, east or none/);
  assert.match(beyond!.stops!, /columns\.pairs_beyond_gates/);
  assert.match(well!.stops!, /ENT-B: no stair or escalator comes up through its well/);
});

const STAIRS = [...params.facilities.filter((f) => f.kind === "stair"), ...params.street_stairs.map((s) => ({ ...s, id: `street ${s.entrance}`, kind: "stair", level: "concourse" }))];
type Vec = [number, number, number];

// World triangles of the named shell nodes (the shell's mesh nodes are unrotated at the origin).
function triangles(doc: Document, names: string[]): [Vec, Vec, Vec][] {
  return names.flatMap((name) => node(doc, name).getMesh()!.listPrimitives().flatMap((prim) => {
    const pos = prim.getAttribute("POSITION")!, idx = prim.getIndices()!;
    const v = (i: number) => pos.getElement(idx.getScalar(i), [0, 0, 0]) as Vec;
    return Array.from({ length: idx.getCount() / 3 }, (_, i): [Vec, Vec, Vec] => [v(3 * i), v(3 * i + 1), v(3 * i + 2)]);
  }));
}

const sub = (a: Vec, b: Vec): Vec => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const cross = (a: Vec, b: Vec): Vec => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const dot = (a: Vec, b: Vec): number => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];

// Distance along unit direction d from o to the nearest triangle (Moeller-Trumbore, both sides), Infinity when none.
function castRay(tris: [Vec, Vec, Vec][], o: Vec, d: Vec): number {
  let best = Infinity;
  for (const [a, b, c] of tris) {
    const e1 = sub(b, a), e2 = sub(c, a), q = cross(d, e2), det = dot(e1, q);
    if (Math.abs(det) < 1e-12) continue;
    const s = sub(o, a), u = dot(s, q) / det;
    if (u < -1e-9 || u > 1 + 1e-9) continue;
    const r = cross(s, e1), w = dot(d, r) / det;
    if (w < -1e-9 || u + w > 1 + 1e-9) continue;
    const t = dot(e2, r) / det;
    if (t > 1e-6 && t < best) best = t;
  }
  return best;
}

// A footprint's local frame (x up the stair, z across) to the world, as shell.py `transformed`.
function frame(f: { x: number; z: number; rotation_deg: number }): { at: (x: number, y: number, z: number) => Vec; dir: (x: number, z: number) => Vec } {
  const a = (f.rotation_deg * Math.PI) / 180, c = Math.round(Math.cos(a)), s = Math.round(Math.sin(a));
  return { at: (x, y, z) => [f.x + x * c + z * s, y, f.z - x * s + z * c], dir: (x, z) => [x * c + z * s, 0, -x * s + z * c] };
}

// [local x of the nosing, top y, tread depth to the next riser] of every tread, from the nosing strips in the GLB.
function builtTreads(doc: Document, f: (typeof STAIRS)[number]): [number, number, number][] {
  const prim = node(doc, "SHELL-stairs").getMesh()!.listPrimitives()[1]!.getAttribute("POSITION")!;
  const { dir } = frame(f);
  const up = dir(1, 0), [hx, hz] = half(f);
  const fronts = new Map<number, number>();
  for (let i = 0; i < prim.getCount(); i++) {
    const [x, y, z] = prim.getElement(i, [0, 0, 0]) as Vec;
    if (Math.abs(x - f.x) > hx + 1e-4 || Math.abs(z - f.z) > hz + 1e-4) continue;
    const key = +y.toFixed(4), along = (x - f.x) * up[0] + (z - f.z) * up[2];
    fronts.set(key, Math.min(fronts.get(key) ?? Infinity, along));
  }
  const sorted = [...fronts].sort((a, b) => a[0] - b[0]);
  return sorted.map(([y, x], i) => [x, y, (sorted[i + 1]?.[1] ?? f.length / 2) - x]);
}

// Owner decisions 117 / 119: equal risers that add up to the rise, flights within the limit, landings deep enough.
test("stairs: equal risers add up to the rise, no flight above the maximum, landings deep enough", { skip: noShell }, async () => {
  const doc = await readGlb(SHELL);
  const q = params.stair;
  assert.ok(q.landing_depth >= 1.2 && q.flight_risers_max <= 18 && q.headroom_min >= 2.1);
  for (const f of STAIRS) {
    const ffl = f.level === "platform" ? 0 : 8, rise = f.level === "platform" ? 8 : 10;
    const treads = builtTreads(doc, f);
    const riser = rise / treads.length;
    assert.ok(riser >= 0.15 && riser <= ("steps" in f ? 0.18 : q.riser_max), `${f.id}: riser ${riser}`);
    if ("steps" in f && f.steps) assert.equal(treads.length, f.steps, f.id);
    treads.forEach(([, y], i) => assert.ok(Math.abs(y - ffl - (i + 1) * riser) < 2e-4, `${f.id}: riser ${i + 1} top y ${y}`));
    assert.ok(Math.abs(treads[0]![0] + f.length / 2) < 1e-3, `${f.id}: first riser at the foot`);
    const flights = [0];
    treads.forEach(([, y, depth], i) => {
      flights[flights.length - 1]!++;
      if (i === treads.length - 1) return;
      if (depth > q.tread + 1e-3) {
        assert.ok(depth >= q.landing_depth - 1e-3, `${f.id}: landing at y ${y} only ${depth} m deep`);
        flights.push(0);
      } else assert.ok(Math.abs(depth - q.tread) < 1e-3, `${f.id}: tread at y ${y} ${depth} m deep`);
    });
    assert.ok(Math.max(...flights) <= q.flight_risers_max, `${f.id}: flights ${flights}`);
    assert.equal(flights.length, rise / 2, `${f.id}: flights of 2 m`);
  }
});

const SOLIDS = ["SHELL-glass", "SHELL-platform-walls", "SHELL-concourse-floor", "SHELL-platform-ceiling", "SHELL-concourse-ceiling", "SHELL-passage-ceiling", "SHELL-passage-walls", "SHELL-wells", "SHELL-plinths", "SHELL-canopies", "SHELL-road", "SHELL-pavement"];

test("stairs: both sides closed by glass or wall over the whole run, a handrail on both sides, headroom above every tread", { skip: noShell }, async () => {
  const doc = await readGlb(SHELL);
  const q = params.stair;
  for (const f of STAIRS) {
    const { at, dir } = frame(f), [hx, hz] = half(f);
    const near = ([a, b, c]: [Vec, Vec, Vec]) => Math.max(a[0], b[0], c[0]) > f.x - hx - 1 && Math.min(a[0], b[0], c[0]) < f.x + hx + 1 && Math.max(a[2], b[2], c[2]) > f.z - hz - 1 && Math.min(a[2], b[2], c[2]) < f.z + hz + 1;
    const solids = triangles(doc, SOLIDS).filter(near), steel = triangles(doc, ["SHELL-steel"]).filter(near);
    const overhead = triangles(doc, [...SOLIDS.filter((n) => n !== "SHELL-glass"), "SHELL-led-strips"]).filter(near);
    const treads = builtTreads(doc, f);
    const ffl = f.level === "platform" ? 0 : 8;
    const spots: [number, number][] = treads.flatMap(([x, y, depth]): [number, number][] => [[x + 0.01, y], [x + depth / 2, y], [x + depth - 0.01, y]]);
    for (const [x, y] of spots) {
      for (const side of [-1, 1]) {
        for (const h of [0.02, 0.45, 0.8]) {
          const d = castRay(solids, at(x, y + h, 0), dir(0, side));
          assert.ok(d <= f.width / 2 + params.railings.setback + 0.02, `${f.id}: open side ${side} at local x ${x.toFixed(2)}, ${h} m above y ${y.toFixed(2)} (${d.toFixed(2)} m)`);
        }
      }
      for (const z of [-f.width / 2 + 0.2, 0, f.width / 2 - 0.2]) {
        const up = castRay(overhead, at(x, y + 0.01, z), [0, 1, 0]);
        assert.ok(up >= q.headroom_min, `${f.id}: headroom ${up.toFixed(2)} m at local x ${x.toFixed(2)}, y ${y.toFixed(2)}`);
      }
    }
    // Handrail height over the line through the nosings (level over landings and at both ends).
    const rails: [number, number][] = [
      [-f.length / 2 - q.handrail_extension + 0.02, treads[0]![1]],
      ...treads.flatMap(([x, y, depth], i): [number, number][] => [[x, y], ...(depth > q.tread + 1e-3 && i < treads.length - 1 ? [[x + depth - q.tread, y] as [number, number]] : [])]),
      [f.length / 2 - 0.02, treads.at(-1)![1]],
    ];
    for (const [x, y] of rails) {
      for (const side of [-1, 1]) {
        const rail = y + q.handrail_height - q.handrail_size / 2;
        const d = 0.1 + castRay(steel, at(x, rail, side * 0.1), dir(0, side));
        assert.ok(d < f.width / 2 - 0.08 && d > f.width / 2 - 0.25, `${f.id}: no handrail on side ${side} at local x ${x.toFixed(2)}, y ${y.toFixed(2)} (${d})`);
        assert.equal(castRay(steel, at(x, rail, side * 0.1), dir(0, -side)) < 0.1, "middle_rail" in f && f.middle_rail === true, `${f.id}: handrail in the middle at local x ${x.toFixed(2)}`);
      }
    }
    assert.ok(castRay(steel, at(-f.length / 2 - q.handrail_extension - 0.02, ffl + 1, -f.width / 2), dir(0, 1)) > f.width, `${f.id}: handrail reaches past its extension`);
  }
});

// The owner, 26 December 2026: a wall between the stairs and the columns, so that nobody climbs over the railing and jumps down.
test("platform stairs: a wall from the floor to the ceiling closes every group but its front, without a gap to the columns or to the opening above", { skip: noShell }, async () => {
  const doc = await readGlb(SHELL);
  const walls = triangles(doc, ["SHELL-platform-walls"]), ceiling = triangles(doc, ["SHELL-platform-ceiling"]), glass = triangles(doc, ["SHELL-glass"]), lamps = triangles(doc, ["SHELL-led-strips"]);
  const columns = triangles(doc, ["SHELL-platform-columns"]).flat(), handrails = triangles(doc, ["SHELL-steel"]).flat(), top = params.levels.platform_height;
  const face = (params.columns.across - params.columns.thickness) / 2, edge = 0.01;
  for (const o of OPENINGS) {
    const [x0, x1] = [Math.min(o.foot, o.head), Math.max(o.foot, o.head)], heights = [edge, 1.2, top - edge];
    for (const side of [-1, 1]) {
      for (let x = x0 + edge; x < x1; x += 0.5) for (const y of heights) assert.equal(castRay(walls, [x, y, side * 4], [0, 0, -side]).toFixed(3), (4 - face).toFixed(3), `no wall at x ${x.toFixed(2)}, y ${y}, side ${side}`);
      for (let x = o.x0 + edge; x < o.x1; x += 0.5) {
        const inside = side < 0 ? o.z0 : o.z1;
        for (const [tris, y] of [[walls, top - edge], [ceiling, top + edge]] as const) assert.equal((castRay(tris, [x, y, 0], [0, 0, side]) * side).toFixed(3), inside.toFixed(3), `the wall and the side of the opening are one face at x ${x.toFixed(2)}, y ${y}`);
      }
      const beside = columns.filter((v) => v[0] > x0 - 0.6 && v[0] < x1 + 0.6 && Math.sign(v[2]) === side);
      assert.ok(beside.length > 0 && Math.abs(Math.min(...beside.map((v) => Math.abs(v[2]))) - face) < 1e-3, `side ${side}: the wall touches the columns`);
      // A round column touches the wall in one line only: a wall that ends short of it leaves a slit to look through.
      for (const [x] of beside.filter((v) => Math.abs(v[2]) - face < 1e-3)) for (const by of [-0.02, 0.02])
        assert.equal(castRay(walls, [x + by, 1.2, side * 4], [0, 0, -side]).toFixed(3), (4 - face).toFixed(3), `side ${side}: a slit beside the column at x ${x.toFixed(2)}`);
      const rail = handrails.filter((v) => v[1] < 1 && v[0] > x0 - 1 && v[0] < x1 + 1 && Math.abs(v[2]) < face && Math.sign(v[2]) === side).map((v) => o.up * v[0]);
      const end = o.up * Math.min(...rail) + o.up * edge;
      assert.equal(castRay(walls, [end, 1.2, side * 4], [0, 0, -side]).toFixed(3), (4 - face).toFixed(3), `side ${side}: the handrail shows beside the wall at x ${end.toFixed(2)}`);
    }
    for (const y of heights) for (let z = o.z0 + edge; z < o.z1; z += 0.2) {
      assert.ok(castRay(walls, [o.head + o.up, y, z], [-o.up, 0, 0]) < 1, `open under the head at x ${o.head}, y ${y}, z ${z.toFixed(2)}`);
      assert.ok(castRay(walls, [o.foot - o.up, y, z], [o.up, 0, 0]) > Math.abs(o.head - o.foot), `the front is closed at x ${o.foot}, y ${y}, z ${z.toFixed(2)}`);
    }
    // Between the walls the lower steps would be dark.
    const begin = o.up > 0 ? o.x0 : o.x1;
    assert.ok(castRay(lamps, [begin + o.up, top + 0.15, 0], [-o.up, 0, 0]) < 1, `no lamp on the edge of the ceiling at x ${begin}`);
    assert.ok([0.1, 0.2, 0.3].some((d) => castRay(lamps, [begin - o.up * d, 1.5, 0], [0, 1, 0]) < top - 1.5), `no lamp over the first steps before x ${begin}`);
  }
  // No glass before a wall, only the handrail; beside the escalator the glass stays.
  for (const f of STAIRS.filter((u) => u.level === "platform")) for (const [x, y] of builtTreads(doc, f)) {
    if (y > top) continue;
    const { at, dir } = frame(f);
    for (const side of [-1, 1]) assert.equal(castRay(glass, at(x + 0.1, y + 0.5, 0), dir(0, side)) < f.width / 2, f.width === 2 && side === -1, `${f.id}: glass on side ${side} at y ${y}`);
  }
});

// The floor openings at the top: concourse-floor voids of ESC-P / STR-P, entrance wells in the street plinths.
test("openings: railed on every edge except where a stair or escalator lands", { skip: noShell }, async () => {
  const doc = await readGlb(SHELL);
  const glass = triangles(doc, ["SHELL-glass"]);
  const units = [...STAIRS, ...params.facilities.filter((f) => f.kind === "escalator")];
  const openings = [...OPENINGS.map((o) => ({ ...o, y: 8 })), ...params.entrances.flatMap((e) => e.wells).map((w) => ({ ...w, y: 18 }))];
  assert.equal(openings.length, 3 + 7);
  // Head end of each unit: centre of its upper edge, half its width along that edge.
  const heads = units.map((f) => ({ y: f.level === "platform" ? 8 : 18, p: frame(f).at(f.length / 2, 0, 0), w: f.width / 2 }));
  for (const o of openings) {
    const edges: [Vec, Vec, number][] = [[[o.x0, 0, o.z0], [0, 0, -1], o.x1 - o.x0], [[o.x0, 0, o.z1], [0, 0, 1], o.x1 - o.x0], [[o.x0, 0, o.z0], [-1, 0, 0], o.z1 - o.z0], [[o.x1, 0, o.z0], [1, 0, 0], o.z1 - o.z0]];
    let landings = 0;
    for (const [from, out, len] of edges) {
      for (let s = 0.01; s < len; s += 0.04) {
        const p: Vec = [from[0] + (out[2] !== 0 ? s : 0), o.y + 0.5, from[2] + (out[0] !== 0 ? s : 0)];
        const landing = heads.some((h) => h.y === o.y && Math.abs(h.p[0] - p[0]) <= (out[2] !== 0 ? h.w : 1e-3) + 1e-6 && Math.abs(h.p[2] - p[2]) <= (out[0] !== 0 ? h.w : 1e-3) + 1e-6);
        if (landing) landings++;
        else assert.ok(castRay(glass, [p[0] - out[0] * 1e-3, p[1], p[2] - out[2] * 1e-3], out) <= params.railings.setback + 0.02, `opening ${JSON.stringify(o)}: no railing at (${p[0].toFixed(2)}, ${p[2].toFixed(2)})`);
      }
    }
    assert.ok(landings > 0, `opening ${JSON.stringify(o)}: no landing`);
  }
});

// Plan rect of each stair with its foot handrail extension and both tactile strips.
test("stairs: footprints and approaches clear of facilities, walls, rooms, kiosks and fences; groups centred", { skip: !hasBlender, timeout: 300_000 }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "shell-stairs-"));
  const json = join(dir, "p.json");
  writeFileSync(json, JSON.stringify(params));
  const expr = [
    "import sys, json",
    "sys.path.insert(0, 'scripts/blender')",
    "import shell",
    `p = json.load(open(${JSON.stringify(json)}))`,
    "a, b = shell.public_and_passage_walls(p)",
    "print('STAIRS ' + json.dumps({'concourse': a + b + [[x0, x1, *zs] for side, zs in zip((-1, 1), shell.box_shell(p)) for x0, x1 in shell.subtract(shell.outer_x(p, 'concourse'), [(m0, m1) for sd, m0, m1 in shell.passage_mouths(p) if sd == side])] + [r for _, r in shell.item_rects(p)], 'platform': [r for o, i in shell.stair_walls(p) for r in ([*o[:3], i[2]], [*o[:2], i[3], o[3]], [o[0], i[0], *i[2:]], [i[1], o[1], *i[2:]])]}))",
  ].join("\n");
  const out = await run(blender, ["-b", "--factory-startup", "--python-exit-code", "1", "--python-expr", expr], root, 240_000);
  const obstacles = JSON.parse(out.split("\n").find((l) => l.startsWith("STAIRS "))!.slice(7)) as Record<string, [number, number, number, number][]>;
  const reach = params.tactile.gap + params.tactile.depth;
  const hit = (a: number[], b: number[]) => Math.min(a[1]!, b[1]!) - Math.max(a[0]!, b[0]!) > 1e-6 && Math.min(a[3]!, b[3]!) - Math.max(a[2]!, b[2]!) > 1e-6;
  assert.equal(obstacles.platform!.length, 12, "two sides, an end and an open front round each group of the platform");
  // The floor before the foot and behind the head; the head comes up on another floor than the walls and rooms round the foot.
  const rectOf = (f: { x: number; z: number; length: number; width: number; rotation_deg: number }, foot = 0, head = foot) => {
    const [a, b] = [frame(f).at(-f.length / 2 - foot, 0, -f.width / 2), frame(f).at(f.length / 2 + head, 0, f.width / 2)];
    return [Math.min(a[0], b[0]), Math.max(a[0], b[0]), Math.min(a[2], b[2]), Math.max(a[2], b[2])];
  };
  for (const f of STAIRS) {
    for (const o of obstacles[f.level]!) assert.ok(!hit(rectOf(f, reach, 0), o), `${f.id} reaches into ${o}`);
    for (const g of params.facilities.filter((x) => x.id !== f.id)) {
      if (g.level === f.level) assert.ok(!hit(rectOf(f, reach), rectOf(g)), `${f.id} reaches into ${g.id}`);
    }
  }
  // Platform groups: equal strips to both platform edges, wider than the 1.8 m of layout v2 phase 1.
  for (const ids of [["ESC-P1", "STR-P1"], ["ESC-P2", "STR-P2"], ["STR-P3"]]) {
    const rects = ids.map((id) => rectOf(params.facilities.find((f) => f.id === id)!));
    const strips = [5 + Math.min(...rects.map((r) => r[2]!)), 5 - Math.max(...rects.map((r) => r[3]!))];
    assert.ok(Math.abs(strips[0]! - strips[1]!) < 1e-6 && strips[0]! >= 1.8, `${ids}: strips ${strips}`);
  }
});

// stair() turns the stepped block by rotation_deg (0 rises +X, 180 -X, -90 +Z, 90 -Z): inside each footprint the
// top step reaches ffl + rise at the footprint's high end.
test("stairs rise towards their rotation: 8 m on the platform, 10 m to the street", { skip: noShell }, async () => {
  const doc = await readGlb(SHELL);
  const pos = node(doc, "SHELL-stairs").getMesh()!.listPrimitives()[0]!.getAttribute("POSITION")!;
  const verts = Array.from({ length: pos.getCount() }, (_, i) => pos.getElement(i, [0, 0, 0]) as [number, number, number]);
  assert.equal(STAIRS.length, 8);
  const DIR: Record<number, [number, number]> = { 0: [1, 0], 180: [-1, 0], [-90]: [0, 1], 90: [0, -1] };
  for (const f of STAIRS) {
    const [hx, hz] = half(f);
    const inside = verts.filter(([x, , z]) => Math.abs(x - f.x) <= hx + 1e-4 && Math.abs(z - f.z) <= hz + 1e-4);
    const ffl = f.level === "platform" ? params.levels.platform_ffl : params.levels.concourse_ffl;
    const rise = f.level === "platform" ? 8 : 10;
    const top = Math.max(...inside.map(([, y]) => y));
    assert.equal(+top.toFixed(4), ffl + rise, `${f.id}: top`);
    const [dx, dz] = DIR[f.rotation_deg]!;
    for (const [x, y, z] of inside.filter(([, y]) => y > top - 1e-4)) assert.ok((x - f.x) * dx + (z - f.z) * dz >= f.length / 2 - params.stair.tread - 1e-3, `${f.id}: top step at (${x}, ${y}, ${z}) not at the high end`);
  }
});

// Owner review 2026-12-15: granite floor texture, stone stairs with a dark nosing, tactile strips, Entrance C shaft.
test("finishes: granite floor on TEXCOORD_0, stair nosing on every tread, tactile strips at both ends of each stair and escalator", { skip: noShell }, async () => {
  const doc = await readGlb(SHELL);
  for (const name of ["SHELL-concourse-floor", "SHELL-passage-floor"]) {
    const mat = node(doc, name).getMesh()!.listPrimitives()[0]!.getMaterial()!;
    const info = mat.getBaseColorTextureInfo();
    assert.equal(mat.getBaseColorTexture()?.getSize()?.[0], params.floor_texture.size_px, `${name}: granite texture`);
    assert.equal(info?.getTexCoord(), 0, `${name}: texture on the metre box projection`);
    const scale = info?.getExtension<Transform>("KHR_texture_transform")?.getScale();
    const period = params.floor_texture.tiles_per_side * params.tiles.concourse;
    assert.deepEqual(scale?.map((v) => +v.toFixed(5)), [+(1 / period).toFixed(5), +(1 / period).toFixed(5)], `${name}: repeats every ${period} m`);
  }

  const prims = node(doc, "SHELL-stairs").getMesh()!.listPrimitives();
  assert.deepEqual(prims.map((p) => p.getMaterial()?.getName()), ["mat.stair-stone", "mat.stair-nosing"]);
  const circulation = [
    ...params.facilities.filter((f) => f.kind === "stair" || f.kind === "escalator"),
    ...params.street_stairs.map((s) => ({ ...s, id: `street ${s.entrance}`, kind: "stair", level: "concourse" })),
  ];
  const treads = STAIRS.reduce((n, f) => n + (("steps" in f && f.steps) || Math.ceil((f.level === "platform" ? 8 : 10) / params.stair.riser_max - 1e-9)), 0);
  assert.equal(prims[1]!.getIndices()!.getCount() / 3, treads * 2, "one nosing quad per tread");

  const pos = node(doc, "SHELL-tactile").getMesh()!.listPrimitives()[0]!.getAttribute("POSITION")!;
  // Flat-shaded export splits each box corner into one vertex per face: count distinct corners.
  const corners = new Set(Array.from({ length: pos.getCount() }, (_, i) => pos.getElement(i, [0, 0, 0]).map((v) => v.toFixed(4)).join(",")));
  const verts = [...corners].map((k) => k.split(",").map(Number) as [number, number, number]);
  const DIR: Record<number, [number, number]> = { 0: [1, 0], 180: [-1, 0], [-90]: [0, 1], 90: [0, -1] };
  const t = params.tactile;
  const want = new Set<string>();
  for (const f of circulation) {
    const [dx, dz] = DIR[f.rotation_deg]!;
    const ffl = f.level === "platform" ? params.levels.platform_ffl : params.levels.concourse_ffl;
    const rise = f.level === "platform" ? 8 : 10;
    for (const [along, y] of [[-(f.length / 2 + t.gap + t.depth / 2), ffl], [f.length / 2 + t.gap + t.depth / 2, ffl + rise]] as const) {
      const cx = f.x + dx * along, cz = f.z + dz * along;
      const [hx, hz] = dx === 0 ? [f.width / 2, t.depth / 2] : [t.depth / 2, f.width / 2];
      for (const sx of [-hx, hx]) for (const sy of [0, t.height]) for (const sz of [-hz, hz]) {
        assert.ok(verts.some((v) => Math.hypot(v[0] - cx - sx, v[1] - y - sy, v[2] - cz - sz) < 2e-4), `${f.id}: no strip ${along < 0 ? "below" : "above"} at (${cx}, ${y}, ${cz})`);
        want.add([cx + sx, y + sy, cz + sz].map((v) => v.toFixed(3)).join());
      }
    }
  }
  // A stair and the escalator beside it share the corners between them.
  assert.equal(new Set(verts.map((v) => v.map((c) => c.toFixed(3)).join())).size, want.size, "two strips per stair and escalator");

  const c = params.street_stairs.find((s) => s.entrance === "C")!;
  assert.ok(c.enclosed, "Entrance C stair is enclosed");
  for (const side of [-1, 1] as const) assert.equal(rayZ(doc, "SHELL-passage-walls", c.x, 10, c.z, side).toFixed(4), (c.z + (side * c.width) / 2).toFixed(4), `Entrance C: a wall beside the stair, side ${side}`);
  // Seen from the stair: the box roof, the road and its lines are cut over the whole opening.
  const lid = triangles(doc, ["SHELL-concourse-ceiling", "SHELL-road", "SHELL-plinths"]);
  const well = params.entrances.find((e) => e.id === "ENT-C")!.wells[0]!;
  for (let x = well.x0 + 0.05; x < well.x1; x += 1) for (let z = well.z0 + 0.05; z < well.z1; z += 0.05) assert.equal(castRay(lid, [x, 12, z], [0, 1, 0]), Infinity, `Entrance C is closed over (${x.toFixed(2)}, ${z.toFixed(2)})`);
});

const LIGHTMAPPED: Record<string, "platform" | "concourse"> = {
  "SHELL-trackbed-1": "platform",
  "SHELL-trackbed-2": "platform",
  "SHELL-platform-floor": "platform",
  "SHELL-platform-walls": "platform",
  "SHELL-platform-ceiling": "platform",
  "SHELL-platform-columns": "platform",
  "SHELL-concourse-columns": "concourse",
  "SHELL-concourse-floor": "concourse",
  "SHELL-concourse-walls": "concourse",
  "SHELL-concourse-ceiling": "concourse",
  "SHELL-passage-floor": "concourse",
  "SHELL-passage-walls": "concourse",
  "SHELL-passage-ceiling": "concourse",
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
// whose 3x3 mean is within 3 of the 9x9 mean (flat, no edges). Beside a thin lamp the two means are often alike too, and the few hundred
// texels there outweighed all grain, so a texel counts with 10 at most. Concourse and platform now 0.55 / 0.47, before 25 December 2026
// 1.13 / 1.37, without the denoiser 4.9 / 6.0.
const GRAIN_MAX = 0.7;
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
      sq += Math.min(Math.abs(g(x, y) - m3), 10) ** 2;
      n++;
    }
  }
  assert.ok(n > 10_000, `${pngPath}: too few flat lit texels (${n})`);
  return Math.sqrt(sq / n);
}

// Lightmap texels of the wall faces (|normal y| < 0.5, UV area > 0) of the named nodes: texel centre inside a triangle. With `steepest` 1 those of every face.
function wallTexels(doc: Document, names: string[], w: number, h: number, steepest = 0.5): Uint8Array {
  const mask = new Uint8Array(w * h);
  for (const name of names) {
    for (const prim of node(doc, name).getMesh()!.listPrimitives()) {
      const uv = prim.getAttribute("TEXCOORD_1")!;
      const nor = prim.getAttribute("NORMAL")!;
      const idx = prim.getIndices()!;
      for (let i = 0; i < idx.getCount(); i += 3) {
        const ids = [0, 1, 2].map((k) => idx.getScalar(i + k));
        if (Math.abs(nor.getElement(ids[0]!, [0, 0, 0])[1]!) > steepest + 1e-3) continue;
        const [a, b, c] = ids.map((j) => { const [u, v] = uv.getElement(j, [0, 0]); return [u! * w, v! * h] as const; }) as [readonly [number, number], readonly [number, number], readonly [number, number]];
        const area = (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1]);
        if (Math.abs(area) < 1) continue;
        const edge = (p: readonly [number, number], q: readonly [number, number], x: number, y: number): number => ((q[0] - p[0]) * (y - p[1]) - (x - p[0]) * (q[1] - p[1])) * Math.sign(area);
        for (let y = Math.max(0, Math.floor(Math.min(a[1], b[1], c[1]))); y <= Math.min(h - 1, Math.max(a[1], b[1], c[1])); y++) {
          for (let x = Math.max(0, Math.floor(Math.min(a[0], b[0], c[0]))); x <= Math.min(w - 1, Math.max(a[0], b[0], c[0])); x++) {
            if (edge(a, b, x + 0.5, y + 0.5) >= 0 && edge(b, c, x + 0.5, y + 0.5) >= 0 && edge(c, a, x + 0.5, y + 0.5) >= 0) mask[y * w + x] = 1;
          }
        }
      }
    }
  }
  return mask;
}

// Grain (texel minus its 3x3 mean) and mottle (5x5 mean minus 13x13 mean: the cloudy patches OIDN leaves) RMS (8-bit)
// over lit wall texels whose neighbourhood lies on wall texels. The layout v2 bake (5.1 px/m, 128 spp) measured
// passage walls grain 3.18 / mottle 3.26, concourse walls 3.24 / 4.64.
function wallNoise(png: PNG, mask: Uint8Array): { grain: number; mottle: number } {
  const { width: w, height: h } = png;
  const g = (x: number, y: number): number => png.data[(y * w + x) * 4] ?? 0;
  const on = (x: number, y: number, r: number): boolean => {
    for (let dy = -r; dy <= r; dy++) for (let dx = -r; dx <= r; dx++) {
      const X = x + dx, Y = y + dy;
      if (X < 0 || Y < 0 || X >= w || Y >= h || !mask[Y * w + X]) return false;
    }
    return true;
  };
  const mean = (x: number, y: number, r: number): number => {
    let s = 0;
    for (let dy = -r; dy <= r; dy++) for (let dx = -r; dx <= r; dx++) s += g(x + dx, y + dy);
    return s / (2 * r + 1) ** 2;
  };
  let gs = 0, gn = 0, ms = 0, mn = 0;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      if (!mask[y * w + x] || g(x, y) <= 8 || !on(x, y, 1)) continue;
      gs += (g(x, y) - mean(x, y, 1)) ** 2;
      gn++;
      if (!on(x, y, 6)) continue;
      ms += (mean(x, y, 2) - mean(x, y, 6)) ** 2;
      mn++;
    }
  }
  assert.ok(mn > 10_000, `too few interior wall texels (${mn})`);
  return { grain: Math.sqrt(gs / gn), mottle: Math.sqrt(ms / mn) };
}

// Owner review 2026-12-15 (cloudy walls): the texel density the atlas gives every visible lightmapped face.
function lightmapPxPerMetre(doc: Document, name: string, size: number): number[] {
  const out: number[] = [];
  const hidden: [number, number][] = [];
  for (const prim of node(doc, name).getMesh()!.listPrimitives()) {
    const pos = prim.getAttribute("POSITION")!;
    const uv = prim.getAttribute("TEXCOORD_1")!;
    const idx = prim.getIndices()!;
    for (let i = 0; i < idx.getCount(); i += 3) {
      const ids = [0, 1, 2].map((k) => idx.getScalar(i + k));
      const [a, b, c] = ids.map((j) => pos.getElement(j, [0, 0, 0])) as [number[], number[], number[]];
      const [ta, tb, tc] = ids.map((j) => uv.getElement(j, [0, 0])) as [number[], number[], number[]];
      const u = [0, 1, 2].map((k) => b[k]! - a[k]!), v = [0, 1, 2].map((k) => c[k]! - a[k]!);
      const world = Math.hypot(u[1]! * v[2]! - u[2]! * v[1]!, u[2]! * v[0]! - u[0]! * v[2]!, u[0]! * v[1]! - u[1]! * v[0]!) / 2;
      const px = (Math.abs((tb[0]! - ta[0]!) * (tc[1]! - ta[1]!) - (tc[0]! - ta[0]!) * (tb[1]! - ta[1]!)) / 2) * size * size;
      if (world < 1e-4) continue; // zero-area slivers from the island cuts
      const us = [ta[0]!, tb[0]!, tc[0]!], vs = [ta[1]!, tb[1]!, tc[1]!];
      if (Math.max(...us) - Math.min(...us) <= COLLAPSED_UV && Math.max(...vs) - Math.min(...vs) <= COLLAPSED_UV) {
        hidden.push(...us.map((u, k) => [u, vs[k]!] as [number, number]));
        continue;
      }
      out.push(Math.sqrt(px / world));
    }
  }
  // Hidden faces share one collapsed square (scripts/blender/bake.py, moved by the repack); a squashed visible face elsewhere fails here.
  for (const k of [0, 1]) {
    const c = hidden.map((h) => h[k]);
    assert.ok(c.length === 0 || Math.max(...c) - Math.min(...c) <= COLLAPSED_UV, `${name}: tiny lightmap faces outside the one collapsed square`);
  }
  return out;
}

const COLLAPSED_UV = 5e-4; // ~1 px at 2048: the 1e-4 collapse square after the pack's rescale

const MIN_PX_PER_M = 7;
// The light of 26 December 2026 measures passage walls 1.04 / 3.74, concourse walls 1.59 / 4.07. When the texels inside another part that have light on
// all sides count as wall, the concourse walls have 1.83 / 4.40; with the row that lies in the ceiling but for a strip their grain is 2.02. Mottle also
// counts real light falloff: almost half of it is that of the lamps in the rooms at both ends of the hall. The stained first try of the second bake
// fails both bounds (2.36 / 3.09 and 4.74 / 4.68), the layout v2 bake that on grain on both, and the density bound above is the guard on the cause.
const WALL_GRAIN_MAX = 1.7;
const WALL_MOTTLE_MAX = 4.3;

test("lightmap: >= 7 px/m on every visible face", { skip: noShell }, async () => {
  const doc = await readGlb(SHELL);
  for (const [name, level] of Object.entries(LIGHTMAPPED)) {
    const d = lightmapPxPerMetre(doc, name, 2048);
    assert.ok(d.length > 0, `${name}: no visible lightmapped faces`);
    const min = Math.min(...d);
    assert.ok(min >= MIN_PX_PER_M, `${name} (${level}): ${min.toFixed(2)} px/m < ${MIN_PX_PER_M}`);
  }
});

test("lightmap: no two parts share a texel, so none shows the light of another", { skip: noShell }, async () => {
  const doc = await readGlb(SHELL);
  for (const level of ["platform", "concourse"]) {
    const taken = new Uint8Array(2048 * 2048);
    for (const name of Object.keys(LIGHTMAPPED).filter((n) => LIGHTMAPPED[n] === level)) {
      const own = wallTexels(doc, [name], 2048, 2048, 1);
      assert.equal(own.reduce((n, v, i) => n + (v & taken[i]!), 0), 0, `${name} lies on another part in lightmap-${level}`);
      own.forEach((v, i) => { taken[i]! |= v; });
    }
  }
});

test("lightmap: passage and concourse walls without grain or mottle", { skip: noLight }, async () => {
  const doc = await readGlb(SHELL);
  const png = PNG.sync.read(readFileSync(join(SHELL, "..", "lightmap-concourse.png")));
  for (const name of ["SHELL-passage-walls", "SHELL-concourse-walls"]) {
    const { grain, mottle } = wallNoise(png, wallTexels(doc, [name], png.width, png.height));
    assert.ok(grain <= WALL_GRAIN_MAX, `${name}: grain RMS ${grain.toFixed(2)} > ${WALL_GRAIN_MAX}`);
    assert.ok(mottle <= WALL_MOTTLE_MAX, `${name}: mottle RMS ${mottle.toFixed(2)} > ${WALL_MOTTLE_MAX}`);
  }
});

function lightmapTextures(doc: Document): string[] {
  return doc
    .getRoot()
    .listTextures()
    .map((t) => t.getName())
    .filter((n) => n.startsWith("lightmap-"))
    .sort();
}

test("shell bakes one lightmap per level, wired as occlusion on TEXCOORD_1", { skip: noLight }, async () => {
  const out = SHELL;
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
});

test("baffles have no place in a lightmap, the LED strips glow cool white", { skip: noShell }, async () => {
  const doc = await readGlb(SHELL);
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

test("committed dist/shell.glb: what the viewer's first frame waits for stays small", { skip: !existsSync(join(root, "dist/shell.glb")) }, async () => {
  const path = join(root, "dist/shell.glb");
  const lightmaps = (await readGlb(path)).getRoot().listTextures().filter((t) => t.getName().startsWith("lightmap-"));
  const bytes = lightmaps.reduce((rest, t) => rest - t.getImage()!.byteLength, statSync(path).size);
  assert.ok(bytes <= budget.shell_first_frame_bytes, `${bytes} bytes without the lightmaps > ${budget.shell_first_frame_bytes}`);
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
