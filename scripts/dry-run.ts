import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { type Document, MathUtils, type mat4, type Node, type vec3, type vec4 } from "@gltf-transform/core";
import type { InstancedMesh } from "@gltf-transform/extensions";
import { readGlb } from "./lib/gltf.ts";

type Triple = [number, number, number];
type Corners = [Triple, Triple, Triple];
type Level = "concourse" | "platform";
const ZONES = ["street", "corridor", "hall", "platform"] as const;
type Zone = (typeof ZONES)[number];

/** A triangle in metres of the station. `part` is the mesh and its material. */
interface Face {
  part: string;
  corners: Corners;
  uv1: string;
}

/** What scripts/blender/shell.py --dry-run writes beside the file. */
type Report = Record<Zone, { level: Level; faces: number; hiddenFaces: number; litM2: number; texels: number }>;

export interface Plan {
  box: { width: number };
  levels: { concourse_ffl: number; roof_height: number; slab: number };
  concourse: { public: { name: string; x0: number }[] };
  lightmap: { samples: Record<Level, number> };
}

/** The delivered file rounds a position to 6 mm (config/optimize.yaml positionBits), so a smaller move than this is not seen. */
const TOLERANCE = 0.01;
/** A face that is not the same is looked at in triangles with sides up to STEP long, and up to EDGE along the edge of the change. */
const STEP = 1;
const EDGE = 0.1;
/** Changes of a part that lie this far from each other along the station get a line each. */
const GAP = 5;
/** So far from an anchor, seen from above, something can belong to it: half of the longest stair with the rails and strips at its ends. */
const REACH = 13;

/**
 * Seconds for a million samples (texels x samples per texel), fastest and slowest: the "shell: baked ... in ... s" lines of the
 * nine bakes of 15 to 17 December 2026 (work/gate2 to gate5 and work/batch-2 on the owner's M1, 256 and 128 samples), and of the
 * second bake of 25 December, the fastest: 1,077 s for the concourse, 558 s for the platform.
 */
const SPEED: Record<Level, [number, number]> = { concourse: [2, 3.9], platform: [1.7, 3.8] };

const sub = (a: Triple, b: Triple): Triple => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const cross = (a: Triple, b: Triple): Triple => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const dot = (a: Triple, b: Triple): number => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const unit = (v: Triple): Triple => v.map((k) => k / Math.hypot(...v)) as Triple;
const middle = (a: Triple, b: Triple): Triple => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2, (a[2] + b[2]) / 2];
const centre = ([a, b, c]: Corners): Triple => [(a[0] + b[0] + c[0]) / 3, (a[1] + b[1] + c[1]) / 3, (a[2] + b[2] + c[2]) / 3];
const areaOf = (faces: Face[]): number => faces.reduce((sum, { corners: [a, b, c] }) => sum + Math.hypot(...cross(sub(b, a), sub(c, a))) / 2, 0);
const near = (a: Triple, b: Triple): boolean => Math.hypot(...sub(a, b)) <= TOLERANCE;
const place = (m: mat4, [x, y, z]: Triple): Triple => [0, 1, 2].map((r) => m[r]! * x + m[4 + r]! * y + m[8 + r]! * z + m[12 + r]!) as Triple;

function entry<K, V>(map: Map<K, V>, key: K, fresh: () => V): V {
  if (!map.has(key)) map.set(key, fresh());
  return map.get(key)!;
}

function copiesOf(node: Node): mat4[] {
  const batch = node.getExtension<InstancedMesh>("EXT_mesh_gpu_instancing");
  const [t, r, s] = ["TRANSLATION", "ROTATION", "SCALE"].map((name) => batch?.getAttribute(name));
  return Array.from({ length: (t ?? r ?? s)?.getCount() ?? 1 }, (_, i) =>
    MathUtils.compose((t?.getElement(i, []) ?? [0, 0, 0]) as vec3, (r?.getElement(i, []) ?? [0, 0, 0, 1]) as vec4, (s?.getElement(i, []) ?? [1, 1, 1]) as vec3, [] as unknown as mat4));
}

function facesOf(doc: Document): Face[] {
  return doc.getRoot().listNodes().flatMap((node) => {
    const mesh = node.getMesh();
    if (!mesh) return [];
    const world = node.getWorldMatrix();
    return copiesOf(node).flatMap((copy) => mesh.listPrimitives().flatMap((prim) => {
      const [position, uv, index] = [prim.getAttribute("POSITION")!, prim.getAttribute("TEXCOORD_1"), prim.getIndices()!];
      const corners = Array.from({ length: position.getCount() }, (_, i) => place(world, place(copy, position.getElement(i, []) as unknown as Triple)));
      return Array.from({ length: index.getCount() / 3 }, (_, t): Face => {
        const ids = [0, 1, 2].map((k) => index.getScalar(t * 3 + k));
        return { part: `${mesh.getName()} ${prim.getMaterial()?.getName()}`, corners: ids.map((i) => corners[i]!) as Corners, uv1: uv ? ids.map((i) => uv.getElement(i, [])).join() : "" };
      });
    }));
  });
}

/** A triangle as four planes: the one it lies in, and one through each side that looks away from it. */
interface Tile {
  corners: Corners;
  up: Triple;
  out: Triple[];
}

function tileOf(corners: Corners): Tile {
  const [a, b, c] = corners;
  const up = unit(cross(sub(b, a), sub(c, a)));
  return { corners, up, out: [sub(b, a), sub(c, b), sub(a, c)].map((side) => unit(cross(side, up))) };
}

const covers = ({ corners, up, out }: Tile, at: Triple): boolean =>
  Math.abs(dot(sub(at, corners[0]), up)) <= TOLERANCE && out.every((away, i) => dot(sub(at, corners[i]!), away) <= TOLERANCE);

interface Surface {
  /** Whether a spot lies on this part of the station. */
  holds: (part: string, at: Triple) => boolean;
  /** Whether the same triangle is there: a quick answer for nearly all of them. */
  has: (face: Face) => boolean;
}

function surfaceOf(faces: Face[]): Surface {
  const cells = new Map<string, Tile[]>();
  for (const { part, corners } of faces.filter((f) => areaOf([f]) > 1e-6)) {
    const tile = tileOf(corners);
    const low = [0, 1, 2].map((k) => Math.floor(Math.min(...corners.map((c) => c[k]!)) - TOLERANCE)) as Triple;
    const high = [0, 1, 2].map((k) => Math.floor(Math.max(...corners.map((c) => c[k]!)) + TOLERANCE)) as Triple;
    for (let x = low[0]; x <= high[0]; x++) for (let y = low[1]; y <= high[1]; y++) for (let z = low[2]; z <= high[2]; z++) entry(cells, `${part} ${x} ${y} ${z}`, () => []).push(tile);
  }
  const around = (part: string, at: Triple): Tile[] => cells.get(`${part} ${at.map(Math.floor).join(" ")}`) ?? [];
  return {
    holds: (part, at) => around(part, at).some((tile) => covers(tile, at)),
    has: ({ part, corners }) => around(part, centre(corners)).some((tile) => corners.every((c) => tile.corners.some((o) => near(c, o)))),
  };
}

/** The pieces of a triangle that do not lie on the other surface, halved until they are plain or as small as EDGE. */
function* off([a, b, c]: Corners, held: (at: Triple) => boolean): Generator<Corners> {
  const [ab, bc, ca] = [sub(b, a), sub(c, b), sub(a, c)].map((e) => Math.hypot(...e)) as Triple;
  const longest = Math.max(ab, bc, ca);
  if (longest <= STEP) {
    const on = [a, b, c, centre([a, b, c])].filter(held).length;
    if (on === 4) return;
    if (on === 0 || longest <= EDGE) {
      yield [a, b, c];
      return;
    }
  }
  if (longest !== ab) yield* off(longest === bc ? [b, c, a] : [c, a, b], held);
  else {
    const m = middle(a, b);
    yield* off([a, m, c], held);
    yield* off([m, b, c], held);
  }
}

/** The pieces of `faces` that lie on no face of the same part of the other file: other triangles for the same surface are no change. */
function missing(faces: Face[], other: Surface): Face[] {
  const out: Face[] = [];
  for (const f of faces) {
    if (other.has(f)) continue;
    for (const corners of off(f.corners, (at) => other.holds(f.part, at))) out.push({ ...f, corners });
  }
  return out;
}

interface Anchor {
  at: Triple;
  turn: number;
}

function anchorsOf(doc: Document): Map<string, Anchor> {
  const anchors = doc.getRoot().listNodes().filter((n) => n.getExtras().facilityKind !== undefined || n.getExtras().hingeAxis !== undefined);
  return new Map(anchors.map((n) => [n.getName(), { at: n.getTranslation() as Triple, turn: (2 * Math.atan2(n.getRotation()[1], n.getRotation()[3]) * 180) / Math.PI }]));
}

interface Move {
  name: string;
  from: Anchor;
  to: Anchor;
}

/** Where a spot comes to lie that goes along with an anchor. */
function carried(at: Triple, from: Anchor, to: Anchor): Triple {
  const [x, y, z] = sub(at, from.at);
  const angle = ((to.turn - from.turn) * Math.PI) / 180;
  const [s, c] = [Math.sin(angle), Math.cos(angle)];
  return [to.at[0] + c * x + s * z, to.at[1] + y, to.at[2] + c * z - s * x];
}

function zoneOf(name: string, [x, y, z]: Triple, plan: Plan): Zone {
  const floor = plan.levels.concourse_ffl;
  if (/^(SHELL-(platform|trackbed|psd-rail|rails|mirrors)|PSD-)/.test(name)) return "platform";
  if (/^(SHELL-(passage|wells|street|plinths|canopies|entrance|pavement|road)|ENT-)/.test(name)) return "street";
  if (Math.abs(z) > plan.box.width / 2 || y > floor + plan.levels.roof_height + TOLERANCE) return "street";
  if (y < floor - TOLERANCE && !name.startsWith("SHELL-concourse-")) return "platform";
  return x < plan.concourse.public.find((r) => r.name === "hall")!.x0 ? "corridor" : "hall";
}

interface Row {
  zone: Zone;
  what: string;
  how: string;
}

const metres = (v: number): string => (Math.round(v * 100) / 100 + 0).toFixed(2);
const spot = (at: Triple): string => `x ${metres(at[0])}  y ${metres(at[1])}  z ${metres(at[2])}`;

function extent(faces: Face[]): string {
  const all = faces.flatMap((f) => f.corners);
  return ["x", "y", "z"].map((axis, k) => `${axis} ${metres(all.reduce((v, c) => Math.min(v, c[k]!), Infinity))}..${metres(all.reduce((v, c) => Math.max(v, c[k]!), -Infinity))}`).join("  ");
}

/** Changed pieces in one stretch along the station belong together. */
function runsOf(pieces: Face[]): Face[][] {
  const runs: Face[][] = [];
  let reached = -Infinity;
  const ends = pieces.map((f) => ({ f, xs: f.corners.map((c) => c[0]).sort((a, b) => a - b) }));
  for (const { f, xs } of ends.sort((a, b) => a.xs[0]! - b.xs[0]!)) {
    if (xs[0]! > reached + GAP) runs.push([]);
    runs.at(-1)!.push(f);
    reached = Math.max(reached, xs[2]!);
  }
  return runs;
}

/** What moves from one delivered station to the next, and what is new or gone. */
export function compare(before: Document, after: Document, plan: Plan): Row[] {
  const rows: Row[] = [];
  const [was, is] = [anchorsOf(before), anchorsOf(after)];
  const moves: Move[] = [];
  for (const name of new Set([...was.keys(), ...is.keys()])) {
    const [from, to] = [was.get(name), is.get(name)];
    const zone = zoneOf(name, (to ?? from)!.at, plan);
    if (!from || !to) {
      rows.push({ zone, what: name, how: `${to ? "new" : "gone"}  ${spot((to ?? from)!.at)}` });
      continue;
    }
    const turn = ((to.turn - from.turn + 540) % 360) - 180;
    if (near(from.at, to.at) && Math.abs(turn) < 0.1) continue;
    moves.push({ name, from, to });
    rows.push({ zone, what: name, how: `${spot(from.at)}  ->  ${spot(to.at)}  (${metres(Math.hypot(...sub(to.at, from.at)))} m${Math.abs(turn) < 0.1 ? "" : `, turned by ${Math.round(turn)} degrees`})` });
  }

  const [old, fresh] = [facesOf(before), facesOf(after)];
  const [onOld, onNew] = [surfaceOf(old), surfaceOf(fresh)];
  const taken = new Map<string, Set<string>>();
  const left = new Map<string, Face[]>();
  const gone = new Set(missing(old, onNew));
  // A piece belongs to the nearest anchor whose way leads from it, or to it, to the same part of the other file.
  for (const f of [...gone, ...missing(fresh, onOld)]) {
    const at = centre(f.corners);
    const owner = moves
      .map(({ name, from, to }) => ({ name, here: gone.has(f) ? from : to, there: gone.has(f) ? to : from }))
      .map((m) => ({ ...m, far: Math.hypot(at[0] - m.here.at[0], at[2] - m.here.at[2]) }))
      .filter((m) => m.far <= REACH && (gone.has(f) ? onNew : onOld).holds(f.part, carried(at, m.here, m.there)))
      .sort((a, b) => a.far - b.far)[0];
    const [zone, mesh] = [zoneOf(f.part, at, plan), f.part.split(" ")[0]!];
    if (owner) entry(taken, `${zone} ${owner.name}`, () => new Set()).add(mesh);
    else entry(left, `${zone} ${mesh}`, () => []).push(f);
  }
  for (const [key, meshes] of taken) {
    const [zone, name] = key.split(" ") as [Zone, string];
    rows.push({ zone, what: name, how: `takes along ${[...meshes].sort().join(", ")}` });
  }
  for (const [key, pieces] of [...left].sort(([a], [b]) => a.localeCompare(b))) {
    const [zone, what] = key.split(" ") as [Zone, string];
    for (const run of runsOf(pieces)) {
      const m2 = [run.filter((f) => !gone.has(f)), run.filter((f) => gone.has(f))].map((side) => areaOf(side).toFixed(1));
      rows.push({ zone, what, how: `${m2[0]} m2 new, ${m2[1]} m2 gone  ${extent(run)}` });
    }
  }
  return rows;
}

/** Everything in a level that its light falls on or passes, with its place in the lightmap. The world parts come after the bake (shell.py add_world). */
function lightOf(faces: Face[], level: Level, plan: Plan): string {
  const { concourse_ffl: floor, slab } = plan.levels;
  const between = floor - slab;
  const inLevel = ({ corners }: Face): boolean => corners.some((c) => (level === "platform" ? c[1] < between - TOLERANCE : c[1] > between + TOLERANCE));
  return faces.filter((f) => !/^SHELL-(floor-bands|entrance|pavement|road)/.test(f.part) && inLevel(f)).map((f) => `${f.part} ${f.corners} ${f.uv1}`).sort().join("\n");
}

/** Whether the light of the last bake still fits a level: the same shapes at the same places in the lightmap. */
export const lightStays = (lastBake: Document, fresh: Document, level: Level, plan: Plan): boolean =>
  lightOf(facesOf(lastBake), level, plan) === lightOf(facesOf(fresh), level, plan);

/** Minutes of a bake, fastest and slowest. */
const minutes = (texels: number, level: Level, plan: Plan): [number, number] =>
  SPEED[level].map((s) => (texels * plan.lightmap.samples[level] * s) / 1e6 / 60) as [number, number];

const open = (path: string): Promise<Document> =>
  readGlb(path).catch((err: Error) => {
    throw new Error(`${path}: ${err.message}. In a worktree it may be a Git LFS pointer: name the real files with DIST= and LAST_BAKE=`);
  });

const range = ([from, to]: [number, number]): string => `${Math.round(from)} to ${Math.round(to)} min`;
const count = (v: number): string => Math.round(v).toLocaleString("en");

if (import.meta.main) {
  const [dir, delivered, lastBake] = process.argv.slice(2);
  if (!dir || !delivered || !lastBake) {
    console.error("usage: node scripts/dry-run.ts <dir of the dry run> <delivered shell.glb> <raw shell.glb of the last bake>");
    process.exit(2);
  }
  try {
    const read = (name: string): unknown => JSON.parse(readFileSync(join(dir, name), "utf8"));
    const [report, plan] = [read("shell.json") as Report, read("shell.params.json") as Plan];
    const fresh = await readGlb(join(dir, "shell.glb"));
    const last = existsSync(lastBake) ? await open(lastBake) : undefined;
    const stays = (level: Level): boolean => last !== undefined && lightStays(last, fresh, level, plan);
    const levels = (["concourse", "platform"] as const).map((level) => ({ level, stays: stays(level), texels: ZONES.reduce((sum, z) => sum + (report[z].level === level ? report[z].texels : 0), 0) }));
    const rows = compare(await open(delivered), fresh, plan);
    console.log(`\nDry run: ${join(dir, "shell.glb")} against ${delivered}. Metres in the frame of dist/: +x north, +y up, +z east.`);
    for (const zone of ZONES) {
      const { level, faces, hiddenFaces, litM2, texels } = report[zone];
      const share = texels / levels.find((l) => l.level === level)!.texels;
      const mine = rows.filter((r) => r.zone === zone);
      const width = Math.max(...mine.map((r) => r.what.length), 0);
      console.log(`\n${zone}`);
      console.log(mine.length === 0 ? "  nothing moves" : mine.map((r) => `  ${r.what.padEnd(width)}  ${r.how}`).join("\n"));
      console.log(`  ${count(faces)} faces (${count(hiddenFaces)} hidden), ${count(litM2)} m2 lit, ${count(texels)} texels = ${Math.round(share * 100)} % of the ${level} lightmap: ${range(minutes(texels, level, plan))} to bake`);
    }
    console.log();
    for (const { level, stays, texels } of levels) {
      const found = !last ? `no ${lastBake} to compare with` : stays ? "same shapes and layout as in the last bake (lamps and colours not compared)" : "other shapes or layout than in the last bake";
      console.log(`${level.padEnd(10)}  ${range(minutes(texels, level, plan))} to bake; ${found}`);
    }
    const both = levels.map(({ level, texels }) => minutes(texels, level, plan)).reduce((a, b) => [a[0] + b[0], a[1] + b[1]]);
    console.log(`make shell  ${range(both)}: it always bakes both levels`);
  } catch (err) {
    console.error(err instanceof Error ? err.message : err);
    process.exit(1);
  }
}
