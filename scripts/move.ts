import { getBounds, type Document, type Node, type Primitive, type Transform } from "@gltf-transform/core";
import { cut, PLATFORM_LEVEL, trianglesOf, type Triple } from "./mirror.ts";

/** Quarter turns about +Y (x becomes z), then metres along x and z. */
interface Move {
  turns: 0 | 1 | 2;
  x: number;
  z: number;
}

/** Metres along x that go out, in the frame of dist/. What lies south of such a piece comes north by its length. */
const OUT = {
  // The corridor to Entrance A, on the side of the box and west of it.
  corridor: [[-191.65, -187.45], [-166.6, -103.6]],
  // The passage to Entrance D, east of the box.
  passageD: [[-84.5, -65.3]],
} as const;
/** Between the box with the west side and the passages of C, D, E and F: behind the box's east wall. */
const EAST = 10.05;
/** Below the concourse only the tracks reach so far south, and they stay. */
const CONCOURSE = 4;

/** Entrance C as it was traced: a channel east of the box, with the stair and its walls along its south side. */
const CHANNEL = { x: [-187.2, -173.1], z: 9.55 } as const;
const STAIR = { x: [-186.55, -184.05], z: [10.45, 32.15], side: -183.8, foot: 10.5, middle: -185.3 } as const;
/** Its new place: at the end of a flat way from the south wall of the link, the middle line in the dividing strip of the road, up to the south. */
const FOOT = { x: -131, z: 0.55 } as const;
/** x of that wall. */
const LINK = -123.8;
const TO_ROAD: Move = { turns: 1, x: FOOT.x + STAIR.foot, z: FOOT.z - STAIR.middle };
/** The slab around the stair was as wide as the channel (to x -173.52): its far side comes along to where the slab is cut. */
const SLAB_SIDE: Move = { ...TO_ROAD, z: TO_ROAD.z + STAIR.side + 173.52 };
/**
 * The flat way is a lit piece of the passage to D that goes out: its sides come together, and its dark end lies at the link. The box
 * was closed there, so its own floor and roof are black. Floor and roof move by whole tiles, so the pattern runs on.
 */
const WAY = {
  x: [-72.8, -65.6],
  by: LINK + 65.6,
  // From z, to z, and the metres across.
  tiles: [[19.75, 20.95, -20.4], [22.75, 23.95, -22.2]],
  walls: [[19.24, -19.89], [24.24, -22.49]],
  lamp: -21.19,
} as const;
/** A piece of the lost west wall, half a turn round, closes the box where the channel was. */
const PATCH = { x: [-166.5, -152.62], z: -9.6, to: { turns: 2, x: -276.72, z: 0 } as Move } as const;
/** The machines stood in the piece that goes out. They move along their wall. */
const MACHINES: Move = { turns: 0, x: 24, z: 0 };

/** x of an anchor of each entrance that moves, as traced. One at another place means that the file is moved already or baked anew. */
export const TRACED = { "ESC-C1": -221, "ENT-C": -180.16, "ESC-C3": -97 } as const;
const STAY: Move = { turns: 0, x: 0, z: 0 };

const within = (v: number, [from, to]: readonly [number, number]): boolean => v > from && v < to;

/** The move of a spot of the station; null where it goes out. */
function moveOf([x, y, z]: Triple): Move | null {
  if (y < CONCOURSE) return STAY;
  if (within(x, CHANNEL.x) && z > CHANNEL.z) return TO_ROAD;
  const out: readonly (readonly [number, number])[] = z > EAST ? OUT.passageD : OUT.corridor;
  if (out.some((piece) => within(x, piece))) return null;
  return { turns: 0, x: out.reduce((sum, [from, to]) => sum + (x <= from ? to - from : 0), 0), z: 0 };
}

/** Where a part of D's passage goes in the flat way to C; null for what the narrower way has no room for. */
function moveToWay(mesh: string, z: number): Move | null {
  const across = (by: number | undefined): Move | null => (by === undefined ? null : { turns: 0, x: WAY.by, z: by });
  switch (mesh) {
    case "SHELL-passage-floor":
    case "SHELL-passage-ceiling":
      return across(WAY.tiles.find(([from, to]) => within(z, [from, to]))?.[2]);
    case "SHELL-passage-walls":
      return across(WAY.walls.find(([at]) => Math.abs(z - at) < 0.01)?.[1]);
    case "SHELL-led-strips":
      return across(WAY.lamp);
    default:
      return null;
  }
}

function moveOfPart(mesh: string, material: string | undefined, middle: Triple): Move | null {
  const [x, y, z] = middle;
  // The edge of the box's floor and roof runs along the channel.
  const move = moveOf(/concourse-(floor|ceiling)/.test(mesh) ? [x, y, Math.min(z, CHANNEL.z)] : middle);
  if (move === null) {
    if (mesh === "SHELL-kiosks") return MACHINES;
    if (mesh === "SHELL-concourse-walls" && z < PATCH.z && within(x, PATCH.x)) return PATCH.to;
    if (z > EAST && within(x, WAY.x)) return moveToWay(mesh, z);
  }
  if (move !== TO_ROAD) return move;
  const lining = within(x, STAIR.x) && within(z, STAIR.z);
  switch (mesh) {
    case "SHELL-stairs":
    case "SHELL-steel":
    case "SHELL-glass":
    case "SHELL-tactile":
      return TO_ROAD;
    // Of the walls only the faces towards the stair: the others stand in the ground, and the ends would lie in the wall of the link.
    case "SHELL-passage-walls":
    case "SHELL-wells":
      return lining ? TO_ROAD : null;
    case "SHELL-passage-ceiling":
      return lining && within(y, [12.51, 15.49]) ? TO_ROAD : null;
    // The flat roof goes: the viewer builds a glass house there. With `?world=0` it does not, so C stands open there until the bake.
    case "SHELL-street":
      if (material !== "mat.track-slab") return null;
      return x < STAIR.side ? TO_ROAD : x > -173.6 ? SLAB_SIDE : null;
    default:
      return null;
  }
}

const turned = ([x, y, z]: number[], turns: number): Triple => (turns === 0 ? [x!, y!, z!] : turns === 1 ? [-z!, y!, x!] : [-x!, y!, -z!]);
const placed = (spot: number[], move: Move): Triple => {
  const [x, y, z] = turned(spot, move.turns);
  return [x + move.x, y, z + move.z];
};

/** Where a spot of the traced station, in the frame of dist/, stands now; null where it went out. */
export function movedTo(spot: Triple): Triple | null {
  const move = moveOf(spot);
  return move && placed(spot, move);
}

/** Puts every triangle where `where` says, or leaves it out. A corner between two that part becomes two corners. */
function place(prim: Primitive, where: (middle: Triple) => Move | null): void {
  const columns = prim.listSemantics().map((name) => ({ name, old: prim.getAttribute(name)!, all: [] as number[] }));
  const made = new Map<string, number>();
  const index = trianglesOf(prim).flatMap(({ corners, middle }) => {
    const move = where(middle);
    if (move === null) return [];
    return corners.map((corner) => {
      const key = [corner, move.turns, move.x, move.z].join(" ");
      const known = made.get(key);
      if (known !== undefined) return known;
      for (const { name, old, all } of columns) {
        const value = old.getElement(corner, [] as number[]);
        all.push(...(name === "POSITION" ? placed(value, move) : name === "NORMAL" ? turned(value, move.turns) : value));
      }
      made.set(key, made.size);
      return made.size - 1;
    });
  });
  for (const { name, old, all } of columns) prim.setAttribute(name, old.clone().setArray(new Float32Array(all)));
  prim.setIndices(prim.getIndices()!.clone().setArray(new Uint32Array(index)));
}

/** An opening for the stair of C or the way to it, in a part that is already in its place. */
function open(prim: Primitive, x: readonly [number, number], z: readonly [number, number]): void {
  for (const at of x) cut(prim, 0, at, () => true);
  for (const at of z) cut(prim, 2, at, () => true);
  // The walls of the stair stand in the rim of the opening and stay.
  const inside = (v: number, [from, to]: readonly [number, number]): boolean => within(v, [from + 0.005, to - 0.005]);
  place(prim, ([mx, , mz]) => (inside(mx, x) && inside(mz, z) ? null : STAY));
}
const around = (z: number): [number, number] => [FOOT.z - z, FOOT.z + z];
const OPENINGS: Record<string, [x: [number, number], z: [number, number]]> = {
  "SHELL-passage-walls": [[LINK - 0.31, LINK + 0.01], around(1.2)],
  "SHELL-concourse-floor": [[FOOT.x, LINK], around(1.2)],
  "SHELL-concourse-ceiling": [[FOOT.x - 21.6, LINK], around(1.2)],
  // The slab around the stair lies on the road and covers the rim.
  "SHELL-road": [[FOOT.x - 25.2, FOOT.x + 0.5], around(1.4)],
};

function nodeOf(doc: Document, name: string): Node {
  const node = doc.getRoot().listNodes().find((n) => n.getName() === name);
  if (!node) throw new Error(`move: the shell has no node ${name}`);
  return node;
}

function moveNode(node: Node): void {
  // Its place in the traced plan is the middle of the wide channel; now it is the top of the stair, seen by one who walks up.
  if (node.getName() === "ENT-C") {
    node.setTranslation([FOOT.x - 23, 18, FOOT.z]).setRotation([0, 1, 0, 0]);
    return;
  }
  const { min, max } = getBounds(node);
  // A blade of the ceiling has its height and its side in its mesh; an anchor is a point.
  const spot = node.getMesh() ? ([0, 1, 2].map((k) => (min[k]! + max[k]!) / 2) as Triple) : node.getTranslation();
  const move = moveOf(spot);
  if (move) node.setTranslation(placed(node.getTranslation(), move));
  else if (/^SHELL-baffle-/.test(node.getName())) node.dispose();
  else throw new Error(`move: ${node.getName()} stands in a piece that goes out`);
}

/** Flat roofs and floor slabs of the entrances get nodes of their own: the viewer hides them while its streets show, with glass houses and floors in their place. */
function splitStreet(doc: Document): void {
  const street = nodeOf(doc, "SHELL-street");
  const mesh = street.getMesh()!;
  for (const [name, material] of [["SHELL-canopies", "mat.stainless"], ["SHELL-plinths", "mat.track-slab"]] as const) {
    const part = mesh.listPrimitives().find((p) => p.getMaterial()?.getName() === material)!;
    mesh.removePrimitive(part);
    street.addChild(doc.createNode(name).setMesh(doc.createMesh(name).addPrimitive(part)).setExtras({ materialToken: material }));
  }
  if (mesh.listPrimitives().length > 0) throw new Error("move: SHELL-street holds a material that is neither roof nor slab");
  mesh.dispose();
  street.setExtras({});
}

/**
 * Puts Entrances A, C and D where the public map has them (docs/specification.md "Moved without a bake"). Two pieces of the corridor
 * and one of a passage go out, and the stair of C turns into the middle of the road, with a flat way to it. Every spot keeps its place
 * in the lightmap.
 */
export function moveEntrances(): Transform {
  return (doc: Document): void => {
    const nodes = doc.getRoot().listNodes();
    for (const [name, x] of Object.entries(TRACED)) {
      const at = nodeOf(doc, name).getTranslation()[0];
      if (Math.abs(at - x) > 0.01) throw new Error(`move: ${name} is at x ${at}, not ${x}, so this shell is moved already or baked from a new plan`);
    }
    for (const node of nodes) {
      const mesh = node.getMesh();
      if (node.getTranslation().some((v) => v !== 0)) moveNode(node);
      if (!mesh || node.getWorldTranslation().some((v) => v !== 0) || PLATFORM_LEVEL.test(mesh.getName())) continue;
      for (const prim of mesh.listPrimitives()) {
        const name = mesh.getName();
        if (name !== "SHELL-road") {
          const above = ([, y]: Triple): boolean => y > CONCOURSE;
          for (const at of OUT.corridor.flat()) cut(prim, 0, at, (m) => above(m) && m[2] < EAST);
          for (const at of [...OUT.passageD.flat(), ...WAY.x]) cut(prim, 0, at, (m) => above(m) && m[2] > EAST);
          for (const [from, to] of WAY.tiles) for (const at of [from, to]) cut(prim, 2, at, (m) => above(m) && m[2] > EAST && within(m[0], WAY.x));
          if (name === "SHELL-street") cut(prim, 0, STAIR.side, ([x, , z]) => within(x, CHANNEL.x) && z > CHANNEL.z);
          if (name === "SHELL-concourse-walls") for (const at of PATCH.x) cut(prim, 0, at, ([, , z]) => z < PATCH.z);
          place(prim, (middle) => moveOfPart(name, prim.getMaterial()?.getName(), middle));
        }
        const opening = OPENINGS[name];
        if (opening) open(prim, ...opening);
      }
    }
    splitStreet(doc);
  };
}
