import { test } from "node:test";
import assert from "node:assert/strict";
import { join } from "node:path";
import { Document, type Node } from "@gltf-transform/core";
import { readGlb } from "../scripts/lib/gltf.ts";
import { loadSigns } from "../scripts/signage/render.ts";
import { moveEntrances } from "../scripts/move.ts";

type V3 = [number, number, number];
type Range = [from: number, to: number];
const root = join(import.meta.dirname, "..");

interface Face {
  node: string;
  corners: [V3, V3, V3];
  uv: number[][];
  normal: V3;
}

/** Every triangle in metres of the station. The optimizer may put the mesh of a node into an unnamed child. */
function facesOf(doc: Document): Face[] {
  return doc.getRoot().listNodes().flatMap((node: Node) => {
    const m = node.getWorldMatrix();
    return (node.getMesh()?.listPrimitives() ?? []).flatMap((prim) => {
      const [position, uv, normal, index] = [prim.getAttribute("POSITION")!, prim.getAttribute("TEXCOORD_1"), prim.getAttribute("NORMAL")!, prim.getIndices()!];
      const at = (i: number): V3 => {
        const [x, y, z] = position.getElement(i, [] as number[]) as V3;
        return [0, 1, 2].map((r) => m[r]! * x + m[4 + r]! * y + m[8 + r]! * z + m[12 + r]!) as V3;
      };
      return Array.from({ length: index.getCount() / 3 }, (_, t) => {
        const c = [0, 1, 2].map((k) => index.getScalar(t * 3 + k));
        return { node: node.getName() || node.getParentNode()!.getName(), corners: c.map(at) as Face["corners"], uv: uv ? c.map((i) => uv.getElement(i, [] as number[])) : [], normal: normal.getElement(c[0]!, [] as number[]) as V3 };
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

/** A wall on the west side of the corridor from x -200 to -100 whose second texture coordinate is its own x. */
async function movedWall(elsewhere: Record<string, number> = {}) {
  const doc = new Document();
  const buffer = doc.createBuffer();
  const scene = doc.createScene();
  const part = (mesh: string, material: string, corners: V3[]) => {
    const vec = (type: "VEC2" | "VEC3", a: number[]) => doc.createAccessor().setType(type).setArray(new Float32Array(a)).setBuffer(buffer);
    const prim = doc.createPrimitive().setMaterial(doc.createMaterial(material))
      .setAttribute("POSITION", vec("VEC3", corners.flat())).setAttribute("NORMAL", vec("VEC3", corners.flatMap(() => [0, 0, 1])))
      .setAttribute("TEXCOORD_1", vec("VEC2", corners.flatMap(([x, y]) => [x, y])))
      .setIndices(doc.createAccessor().setType("SCALAR").setArray(new Uint16Array([0, 1, 2, 2, 1, 3])).setBuffer(buffer));
    const node = doc.getRoot().listNodes().find((n) => n.getName() === mesh) ?? doc.createNode(mesh).setMesh(doc.createMesh(mesh));
    node.getMesh()!.addPrimitive(prim);
    scene.addChild(node);
  };
  const wall = (z: number): V3[] => [[-200, 8, z], [-100, 8, z], [-200, 12.5, z], [-100, 12.5, z]];
  part("SHELL-concourse-walls", "mat.wall-white", wall(-9.7));
  for (const material of ["mat.track-slab", "mat.stainless"]) part("SHELL-street", material, wall(-30));
  const anchors: Record<string, V3> = { "ESC-C1": [-221, 8, -21.06], "ENT-C": [-180.16, 18, 33.5], "ESC-C3": [-97, 8, 21.46] };
  for (const [name, [x, y, z]] of Object.entries(anchors)) scene.addChild(doc.createNode(name).setTranslation([elsewhere[name] ?? x, y, z]));
  await doc.transform(moveEntrances());
  return facesOf(doc).filter((f) => f.node === "SHELL-concourse-walls");
}

test("move: the wall closes up over what goes out, and every spot keeps its place in the lightmap", async () => {
  const faces = await movedWall();
  const [wall, patch] = [faces.filter((f) => f.corners[0][2] < 0), faces.filter((f) => f.corners[0][2] > 0)];
  for (const { corners, uv } of wall) {
    corners.forEach(([x, y], i) => {
      const [was, height] = uv[i] as [number, number];
      const by = was < -190 ? 67.2 : was < -160 ? 63 : 0;
      assert.ok(Math.abs(x - was - by) < 1e-3 && Math.abs(y - height) < 1e-3, `the spot of x ${was} is at x ${x}, not ${was + by}`);
    });
  }
  for (const f of faces) assert.ok(cross(f.corners)[2] * f.normal[2] > 0, "a triangle is inside out");
  const at = (list: Face[], sign: number, z: number, x: Range) => area(list, /./, 2, z, sign, [x, [8, 12.5]]);
  assert.ok(Math.abs(at(wall, 1, -9.7, [-200, -100]) - 32.8 * 4.5) < 0.01, "south end at -132.8, no gap and nothing double");
  assert.ok(Math.abs(at(patch, -1, 9.7, [-124.1, -110.22]) - 13.88 * 4.5) < 0.01, "a piece that went out looks west where the channel of C was");
});

test("move: refuses a shell in which only one entrance has moved already", async () => {
  for (const [name, x] of [["ESC-C1", -153.8], ["ENT-C", -146.8], ["ESC-C3", -77.8]] as const) {
    await assert.rejects(movedWall({ [name]: x }), new RegExp(`${name} is at x ${x}, .* moved already`));
  }
  await assert.rejects(new Document().transform(moveEntrances()), /the shell has no node ESC-C1/);
});

const shell = await readGlb(join(root, "dist/shell.glb"));
const faces = facesOf(shell);

// Source of the places: platform/docs/research/street-reality.md (OpenStreetMap); the others are where params/shell.yaml has them.
test("committed shell: A, C and D stand where the map has them, the rest stayed", () => {
  const at = new Map(shell.getRoot().listNodes().map((n) => [n.getName(), n.getTranslation()]));
  const want: Record<string, V3> = {
    "ENT-A": [-165.8, 18, -22.36], "ESC-C1": [-153.8, 8, -21.06], "STR-C1": [-153.5, 8, -23.26], "SHELL-staff-door-1": [-140.32, 8, -6.6],
    "ENT-C": [-154, 18, 0.55], "ENT-D": [-89.8, 18, 21.46], "ESC-C3": [-77.8, 8, 21.46],
    "ENT-B": [63.22, 18, -42], "ENT-E": [-27, 18, 22.2], "ENT-F": [85, 18, 20.35], "LFT-2": [-59.24, 8, 22.16], "LFT-3": [48.66, 8, -27.15], "GATE-1": [-44.3, 8, 1.05],
  };
  for (const [name, spot] of Object.entries(want)) spot.forEach((v, i) => assert.ok(Math.abs(at.get(name)![i]! - v) < 0.005, `${name} is at ${at.get(name)!.join(", ")}, not ${spot.join(", ")}`));
});

/** The span of the steps in a corner of the station: x, y, z. */
function steps(inside: (c: V3) => boolean): Range[] {
  const corners = faces.filter((f) => f.node === "SHELL-stairs").flatMap((f) => f.corners).filter(inside);
  return [0, 1, 2].map((k) => [corners.reduce((a, c) => Math.min(a, c[k]!), Infinity), corners.reduce((a, c) => Math.max(a, c[k]!), -Infinity)]);
}

test("committed shell: the steps of A and D went along, those of C rise south in the middle of the road", () => {
  const near = (got: Range[], want: Range[], what: string) => want.flat().forEach((v, i) => assert.ok(Math.abs(got.flat()[i]! - v) < 0.02, `${what}: ${got.join(" | ")} is not ${want.join(" | ")}`));
  near(steps(([x, , z]) => z < -15 && x < 0), [[-164.3, -142.7], [8, 18], [-24.46, -22.06]], "STR-C1");
  const inRoad = ([x, y, z]: V3) => x < -100 && y > 7.5 && Math.abs(z) < 5;
  near(steps(inRoad), [[-152.6, -131], [8, 18], [-0.65, 1.75]], "stair of C");
  assert.ok(steps((c) => inRoad(c) && c[1] > 17.9)[0]![1] < -151, "its top step is in the south");
});

test("committed shell: floors, roofs and walls are closed at every seam, once each", () => {
  const box = /^SHELL-concourse-/, passage = /^SHELL-passage-/, stair = /^SHELL-(passage|wells|plinths)/, slab = /^SHELL-plinths$/;
  const high: Range = [8, 12.5];
  // node, axis, plane, side it looks to, window, square metres
  const parts: Record<string, [RegExp, number, number, number, [Range, Range], number]> = {
    "corridor floor, south seam, with the way to C": [box, 1, 8, 1, [[-125.45, -123.45], [-9.7, 9.7]], 38.8 - 1.65 * 2.4],
    "corridor floor, north seam": [box, 1, 8, 1, [[-104.6, -102.6], [-9.7, 9.7]], 38.8],
    "corridor roof, south seam, with the way to C": [box, 1, 12.5, -1, [[-125.45, -123.45], [-9.7, 9.7]], 38.8 - 1.65 * 2.4],
    "corridor roof, north seam": [box, 1, 12.5, -1, [[-104.6, -102.6], [-9.7, 9.7]], 38.8],
    "corridor west wall, south seam": [box, 2, -9.7, 1, [[-125.45, -123.45], high], 9],
    "corridor west wall, north seam": [box, 2, -9.7, 1, [[-104.6, -102.6], high], 9],
    "corridor east wall, north seam": [box, 2, -2.5, -1, [[-104.6, -102.6], high], 9],
    "box wall where the channel of C was": [box, 2, 9.7, -1, [[-125, -109.3], high], 15.7 * 4.5],
    "south wall of the link with the opening of C": [passage, 0, -123.8, 1, [high, [-2.5, 9.7]], 9.8 * 4.5],
    "way to C, floor": [passage, 1, 8, 1, [[-131, -123.8], [-0.65, 1.75]], 7.2 * 2.4],
    "way to C, roof": [passage, 1, 12.5, -1, [[-131, -123.8], [-0.65, 1.75]], 7.2 * 2.4],
    "way to C, no second floor": [box, 1, 8, 1, [[-130.99, -123.81], [-0.64, 1.74]], 0],
    "way to C and its stair, no second roof": [box, 1, 12.5, -1, [[-152.59, -123.81], [-0.64, 1.74]], 0],
    "way to C, west wall": [passage, 2, -0.65, 1, [[-131, -123.8], high], 7.2 * 4.5],
    "way to C, east wall": [passage, 2, 1.75, -1, [[-131, -123.8], high], 7.2 * 4.5],
    "stair of C, west wall": [stair, 2, -0.65, 1, [[-152.6, -131], [8, 18]], 216],
    "stair of C, east wall": [stair, 2, 1.75, -1, [[-152.6, -131], [8, 18]], 216],
    "stair of C, over the foot": [stair, 0, -131, -1, [[12.5, 18], [-0.65, 1.75]], 13.2],
    "road, open over the stair of C": [/^SHELL-road$/, 1, 17.4, 1, [[-152.6, -131], [-0.65, 1.75]], 0],
    "slab of C, top": [slab, 1, 18, 1, [[-157.2, -129.2], [-2, 3]], 26.3 * 3 - 21.6 * 2.4],
    "slab of C, west side": [slab, 2, -0.95, -1, [[-157.2, -129.2], [17, 18]], 26.3 * 0.6],
    "slab of C, east side": [slab, 2, 2.05, 1, [[-157.2, -129.2], [17, 18]], 26.3 * 0.6],
    "passage of D, floor": [passage, 1, 8, 1, [[-66.3, -64.6], [19.24, 24.24]], 8.5],
    "passage of D, roof": [passage, 1, 12.5, -1, [[-66.3, -64.6], [19.24, 24.24]], 8.5],
    "passage of D, west wall": [passage, 2, 19.24, 1, [[-66.3, -64.6], high], 1.7 * 4.5],
    "passage of D, east wall": [passage, 2, 24.24, -1, [[-66.3, -64.6], high], 1.7 * 4.5],
  };
  const got = Object.entries(parts).map(([what, [nodes, axis, at, sign, window, want]]) => ({ what, want, m2: area(faces, nodes, axis, at, sign, window) }));
  // The finished file rounds positions to 6 mm (4 mm along the opening in the slab of C are 0.01 m2); a slit of 1 cm in a wall at a seam is 0.045 m2.
  for (const { what, want, m2 } of got) assert.ok(Math.abs(m2 - want) < 0.03 + want * 0.0015, `${what}: ${m2.toFixed(3)} m2, not ${want.toFixed(3)}`);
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
  assert.ok(roofs.length > 0 && Math.min(...roofs) > -92.5, "the roof over the old stair of C is gone, D's is the southernmost");
});

test("committed signs hang where params/signage.yaml has them", async () => {
  const nodes = (await readGlb(join(root, "dist/signage.glb"))).getRoot().listNodes();
  for (const s of loadSigns(join(root, "params/signage.yaml"))) {
    const at = nodes.find((n) => n.getName() === s.id)!.getWorldTranslation();
    s.position.forEach((v, i) => assert.ok(Math.abs(at[i]! - v) < 0.005, `${s.id} hangs at ${at.join(", ")}, not ${s.position.join(", ")}`));
  }
});
