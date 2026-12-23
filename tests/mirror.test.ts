import { test } from "node:test";
import assert from "node:assert/strict";
import { join } from "node:path";
import { Document, type Mesh, type Node } from "@gltf-transform/core";
import { readGlb } from "../scripts/lib/gltf.ts";
import { mirrorEastWest } from "../scripts/mirror.ts";

type V3 = [number, number, number];
const near = (got: number[], want: number[], what: string) => want.forEach((v, i) => assert.ok(Math.abs(got[i]! - v) < 1e-5, `${what}: ${got.join(", ")} is not ${want.join(", ")}`));

// A direction of a node's own frame, in its parent's.
function turned(node: Node, [vx, vy, vz]: V3): V3 {
  const [x, y, z, w] = node.getRotation();
  const [tx, ty, tz] = [2 * (y * vz - z * vy), 2 * (z * vx - x * vz), 2 * (x * vy - y * vx)];
  return [vx + w * tx + y * tz - z * ty, vy + w * ty + z * tx - x * tz, vz + w * tz + x * ty - y * tx];
}

const about = (y: number): [number, number, number, number] => [0, Math.sin((y * Math.PI) / 360), 0, Math.cos((y * Math.PI) / 360)];

const ESCALATOR_X = -31;

/** A floor: two triangles beside the opening of a pair, and a strip in it that shares an edge with one of them. */
const FLOOR: V3[] = [[ESCALATOR_X, 8, 2.2], [ESCALATOR_X + 5, 8, 2.2], [ESCALATOR_X, 8, 6], [ESCALATOR_X, 8, 1], [ESCALATOR_X + 5, 8, 6]];

async function mirrored(edit?: (doc: Document) => void) {
  const doc = new Document();
  const buffer = doc.createBuffer();
  const vec = (a: number[], type: "VEC2" | "VEC3") => doc.createAccessor().setType(type).setArray(new Float32Array(a)).setBuffer(buffer);
  const prim = (corners: V3[], normal: V3, index: number[]) => doc.createPrimitive()
    .setAttribute("POSITION", vec(corners.flat(), "VEC3"))
    .setAttribute("NORMAL", vec(corners.flatMap(() => normal), "VEC3"))
    .setAttribute("TEXCOORD_1", vec(corners.flatMap((_, i) => [i, 0]), "VEC2"))
    .setIndices(doc.createAccessor().setType("SCALAR").setArray(new Uint16Array(index)).setBuffer(buffer));
  const ramp = prim([[0, 0, 1], [2, 0, 1], [0, 3, 5]], [0, -0.8, 0.6], [0, 1, 2]);
  const meshes = {
    wall: doc.createMesh("SHELL-concourse-walls").addPrimitive(ramp).addPrimitive(ramp.clone()), // the second one shares every accessor
    bed: doc.createMesh("SHELL-trackbed-1").addPrimitive(prim([[0, 0, -9], [2, 0, -9], [0, 0, -5]], [0, 1, 0], [0, 1, 2])),
    floor: doc.createMesh("SHELL-concourse-floor").addPrimitive(prim(FLOOR, [0, 1, 0], [0, 2, 1, 1, 2, 4, 0, 1, 3])),
    leaf: doc.createMesh("SHELL-staff-door-1-leaf").addPrimitive(prim([[0, 0, 0], [0, 0, 1], [0, 2, 0]], [1, 0, 0], [0, 1, 2])),
  };
  const scene = doc.createScene();
  const node = (name: string, at: V3 = [0, 0, 0], y = 0, extras = {}) => {
    const n = doc.createNode(name).setTranslation(at).setRotation(about(y)).setExtras(extras);
    scene.addChild(n);
    return n;
  };
  const platform = { level: "platform" };
  const nodes = {
    psd: node("PSD-2", [0, 0, 5], 0, platform), pair: node("ESC-P1", [ESCALATOR_X, 0, -1.4], 0, platform), side: node("LFT-1", [19, 0, 0], -90, platform),
    esc: node("ESC-C1", [-221, 8, 22], 180), stair: node("STR-C2", [33, 8, 30], -90), lift: node("LFT-2", [-59, 8, -22]),
    door: node("SHELL-staff-door-1", [-207, 8, 6.6], 0, { hingeAxis: "y", swingAngleDeg: -90 }).addChild(doc.createNode("SHELL-staff-door-1-leaf").setMesh(meshes.leaf)),
  };
  for (const mesh of [meshes.wall, meshes.bed, meshes.floor]) node(mesh.getName()).setMesh(mesh);
  edit?.(doc);
  await doc.transform(mirrorEastWest());
  return { meshes, nodes };
}

/** The triangles of a mesh's part, each as its corners, first the one with the lowest texture coordinate: [x, y, z, normal z, u]. */
function triangles(mesh: Mesh, part = 0): number[][][] {
  const prim = mesh.listPrimitives()[part]!;
  const index = [...prim.getIndices()!.getArray()!];
  const corner = (i: number) => [...prim.getAttribute("POSITION")!.getElement(i, [] as number[]), prim.getAttribute("NORMAL")!.getElement(i, [] as number[])[2]!, prim.getAttribute("TEXCOORD_1")!.getElement(i, [] as number[])[0]!].map((v) => +v.toFixed(3) + 0);
  return Array.from({ length: index.length / 3 }, (_, t) => {
    const c = index.slice(t * 3, t * 3 + 3).map(corner);
    const first = c.findIndex((e) => e[4] === Math.min(...c.map((o) => o[4]!)));
    return [...c.slice(first), ...c.slice(0, first)];
  });
}

test("mirror: turns corners and normals over once, keeps texture coordinates and the outside of every triangle", async () => {
  const { meshes } = await mirrored();
  const ramp = [[[0, 0, -1, -0.6, 0], [0, 3, -5, -0.6, 2], [2, 0, -1, -0.6, 1]]];
  assert.deepEqual([triangles(meshes.wall), triangles(meshes.wall, 1)], [ramp, ramp]);
  assert.deepEqual(triangles(meshes.leaf), [[[0, 0, 0, 0, 0], [0, 2, 0, 0, 2], [0, 0, -1, 0, 1]]], "a leaf turns about its hinge, not near a pair because its own x is 0");
});

test("mirror: the platform level stays, with its stairs and the openings above them", async () => {
  const { meshes, nodes: n } = await mirrored();
  assert.deepEqual(triangles(meshes.bed), [[[0, 0, -9, 0, 0], [2, 0, -9, 0, 1], [0, 0, -5, 0, 2]]]);
  near(n.psd.getTranslation(), [0, 0, 5], "PSD-2");
  near(n.pair.getTranslation(), [ESCALATOR_X, 0, -1.4], "ESC-P1");
  near(turned(n.side, [0, 0, 1]), [-1, 0, 0], "LFT-1 keeps its door to the south");
  const [a, b, c, d, e] = FLOOR as [V3, V3, V3, V3, V3];
  const over = ([x, y, z]: V3, u: number) => [x, y, -z, 0, u];
  assert.deepEqual(triangles(meshes.floor), [
    [over(a, 0), over(b, 1), over(c, 2)],
    [over(b, 1), over(e, 4), over(c, 2)],
    [[...a, 0, 0], [...b, 0, 1], [...d, 0, 3]],
  ], "the strip in the opening stays, and the floor it touched turned without it");
});

test("mirror: a floor piece that reaches past a pair is cut there, so the shade under the yellow strips stays with them", async () => {
  const [near, end, far] = [ESCALATOR_X + 9, ESCALATOR_X + 11, ESCALATOR_X + 13];
  for (const corners of [[0, 2, 1], [2, 1, 0], [1, 0, 2]]) {
    const { meshes } = await mirrored((doc) => {
      const floor = doc.getRoot().listMeshes().find((m) => m.getName() === "SHELL-concourse-floor")!.listPrimitives()[0]!;
      ([[near, 8, 0], [far, 8, 0], [near, 8, 2], [near, 8, 6], [far, 8, 6]] as V3[]).forEach((at, i) => floor.getAttribute("POSITION")!.setElement(i, at));
      floor.getIndices()!.setArray(new Uint16Array([...corners, 2, 3, 4]));
    });
    assert.deepEqual(triangles(meshes.floor), [
      [[end, 8, 0, 0, 0.5], [far, 8, 0, 0, 1], [end, 8, -1, 0, 1.5]],
      [[near, 8, -2, 0, 2], [far, 8, -6, 0, 4], [near, 8, -6, 0, 3]], // beside the pair, so whole
      [[near, 8, 0, 0, 0], [near, 8, 2, 0, 2], [end, 8, 0, 0, 0.5]],
      [[end, 8, 0, 0, 0.5], [near, 8, 2, 0, 2], [end, 8, 1, 0, 1.5]],
    ], `corners ${corners}`);
  }
});

test("mirror: anchors above the platform change sides, props keep the end they lead to", async () => {
  const { nodes: n } = await mirrored();
  near(n.esc.getTranslation(), [-221, 8, -22], "ESC-C1");
  near(turned(n.esc, [1, 0, 0]), [-1, 0, 0], "ESC-C1 still rises south");
  near(turned(n.stair, [1, 0, 0]), [0, 0, -1], "STR-C2 rose east on the plan, so it rises west");
  near(turned(n.lift, [0, 0, 1]), [0, 0, -1], "LFT-2 had its door to the east, so it has it to the west");
  assert.deepEqual(n.door.getExtras(), { hingeAxis: "y", swingAngleDeg: 90 });
});

test("mirror: stops at a mesh that it would leave inside out or badly lit", async () => {
  const wall = (doc: Document) => doc.getRoot().listMeshes()[0]!.listPrimitives()[0]!;
  await assert.rejects(mirrored((doc) => { wall(doc).setIndices(null); }), /SHELL-concourse-walls needs an index and no tangents/);
  await assert.rejects(mirrored((doc) => { wall(doc).setAttribute("TANGENT", wall(doc).getAttribute("POSITION")); }), /no tangents/);
});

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
  near([steps.reduce((a, b) => Math.min(a, b)), steps.reduce((a, b) => Math.max(a, b))].map((v) => Math.round(v * 100) / 100), [-0.2, 2.2], "steps of STR-P1 and STR-P2");
});
