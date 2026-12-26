import assert from "node:assert/strict";
import { join, resolve } from "node:path";
import { test } from "node:test";
import { Document } from "@gltf-transform/core";
import { JOINTS, type Joints, bodyParts, writeBodyParts } from "../scripts/body-parts.ts";
import { readGlb } from "../scripts/lib/gltf.ts";

const root = resolve(import.meta.dirname, "..");
const [TRUNK, THIGH, SHIN, UPPER, FORE, RIGHT] = [0, 1, 2, 3, 4, 4];

// A body of open boxes: a trunk, two legs, two arms that hang beside it, a backpack; the hands are as near to the hips as the arms to the shirt.
const TOY: Joints = { neck: 140, shoulder: 130, elbow: 105, hip: 85, knee: 45, pit: [1.2, 0.2], pack: true };
function toy(): { pos: number[]; index: number[] } {
  const [pos, index]: number[][] = [[], []];
  const tube = (x0: number, x1: number, z0: number, z1: number, ...heights: number[]): void => {
    const first = pos.length / 3;
    for (const y of heights) pos.push(x0, y, z0, x1, y, z0, x1, y, z1, x0, y, z1);
    for (let ring = 0; ring < heights.length - 1; ring++) for (let k = 0; k < 4; k++) {
      const [a, b] = [first + ring * 4 + k, first + ring * 4 + ((k + 1) % 4)];
      index.push(a, b, a + 4, b, b + 4, a + 4);
    }
  };
  tube(-0.2, 0.2, -0.1, 0.1, 0.8, 1.0, 1.35);
  tube(-0.15, 0.15, -0.3, -0.13, 0.75, 1.3);
  for (const side of [-1, 1]) {
    tube(side * 0.05, side * 0.18, -0.08, 0.08, 0, 0.4, 0.84);
    tube(side * 0.21, side * 0.3, -0.05, 0.05, 0.7, 1.0, 1.1, 1.33);
  }
  return { pos, index };
}
const at = (pos: number[], parts: Uint8Array, x: number, y: number, z?: number): number[] =>
  [...new Set(Array.from(parts).filter((_, i) => Math.abs(pos[3 * i]! - x) < 1e-6 && Math.abs(pos[3 * i + 1]! - y) < 1e-6 && (z === undefined || Math.abs(pos[3 * i + 2]! - z) < 1e-6)))];

test("a hand that hangs beside the hip belongs to its arm, the shirt and the backpack to the trunk, each side to itself", () => {
  const { pos, index } = toy();
  const parts = bodyParts(TOY, pos, index);
  assert.deepEqual(at(pos, parts, 0.21, 0.7), [FORE]);
  assert.deepEqual(at(pos, parts, 0.21, 1.1), [UPPER]);
  assert.deepEqual(at(pos, parts, -0.3, 0.7), [FORE + RIGHT]);
  assert.deepEqual(at(pos, parts, -0.3, 1.33), [UPPER + RIGHT]);
  assert.deepEqual(at(pos, parts, 0.2, 1.0), [TRUNK]);
  assert.deepEqual(at(pos, parts, 0.15, 0.75, -0.3), [TRUNK]);
  assert.deepEqual(at(pos, parts, 0.18, 0.84), [THIGH]);
  assert.deepEqual(at(pos, parts, 0.18, 0.4), [SHIN]);
  assert.deepEqual(at(pos, parts, -0.05, 0), [SHIN + RIGHT]);
});

test("the attribute has the part, its two joints and the hip, in whole centimetres", () => {
  const doc = new Document();
  doc.createBuffer();
  const { pos, index } = toy();
  const prim = doc.createPrimitive().setAttribute("POSITION", doc.createAccessor().setType("VEC3").setArray(new Float32Array(pos))).setIndices(doc.createAccessor().setArray(new Uint16Array(index)));
  doc.createScene().addChild(doc.createNode().setMesh(doc.createMesh().addPrimitive(prim)));
  writeBodyParts(doc, TOY);
  const part = prim.getAttribute("_PART")!;
  assert.ok(part.getArray() instanceof Uint8Array);
  assert.equal(part.getType(), "VEC4");
  const rows = new Set(Array.from({ length: part.getCount() }, (_, i) => part.getElement(i, []).join()));
  assert.deepEqual([...rows].sort(), ["0,0,140,85", "1,85,45,85", "2,85,45,85", "3,130,105,85", "4,130,105,85", "5,85,45,85", "6,85,45,85", "7,130,105,85", "8,130,105,85"]);
});

/** Under this height every corner belongs to a leg; what lies behind the back is a backpack; between the last two an arm hangs, before it straps and shirt. */
const LEGS = 0.55;
const BACK = -0.12;
const ARM_Z = [-0.09, 0.118] as const;

/** What may share a triangle in LOD 0 and 1: neighbours in a body, both legs of a skirt or at the crotch, and a long triangle from the crotch or a hem to a shin. */
const JOINED = new Set(["0-1", "0-2", "0-5", "0-6", "1-2", "5-6", "1-5", "1-6", "2-5", "2-6", "0-3", "3-4", "0-7", "7-8"]);

for (const [id, joints] of Object.entries(JOINTS)) {
  for (const lod of [0, 1, 2]) {
    test(`${id} LOD ${lod}: every corner knows its part: legs to the ground, a backpack on the trunk${lod < 2 ? ", no hand on a hip" : ""}`, async () => {
      const doc = await readGlb(join(root, "dist/props", `${id}.lod${lod}.glb`));
      const seen = new Set<number>();
      const wrong: string[] = [];
      for (const node of doc.getRoot().listNodes()) {
        const m = node.getWorldMatrix();
        for (const prim of node.getMesh()?.listPrimitives() ?? []) {
          const [part, position, index] = [prim.getAttribute("_PART"), prim.getAttribute("POSITION")!, prim.getIndices()!];
          assert.ok(part, "has _PART");
          assert.equal(part.getArray()!.BYTES_PER_ELEMENT * part.getElementSize(), 4, "four bytes a corner");
          for (let i = 0; i < part.getCount(); i++) {
            const [p, , , hip] = part.getElement(i, [0, 0, 0, 0]) as [number, number, number, number];
            const at = [...position.getElement(i, []), 1];
            const [side, high, front] = [0, 1, 2].map((r) => at.reduce((sum, v, c) => sum + m[4 * c + r]! * v, 0)) as [number, number, number];
            seen.add(p);
            assert.equal(hip, joints.hip);
            if (p > 0 && p <= 4 ? side < 0 : p > 4 && side > 0) wrong.push(`${p} at ${side.toFixed(2)} ${high.toFixed(2)}: wrong side`);
            if ([1, 2, 5, 6].includes(p) && high * 100 > joints.hip) wrong.push(`${p} at ${side.toFixed(2)} ${high.toFixed(2)}: over the hip`);
            if (p === 0 && high < LEGS) wrong.push(`trunk at ${side.toFixed(3)} ${high.toFixed(2)}: a leg`);
            if (joints.pack && p !== 0 && front < BACK && high > LEGS) wrong.push(`${p} at ${side.toFixed(2)} ${high.toFixed(2)} ${front.toFixed(2)}: the backpack`);
            if (joints.pack && p % 4 === 3 && (front < ARM_Z[0] || front > ARM_Z[1])) wrong.push(`${p} at ${side.toFixed(2)} ${high.toFixed(2)} ${front.toFixed(3)}: a strap or the pack`);
          }
          if (lod === 2) continue;
          for (let t = 0; t < index.getCount(); t += 3) {
            const three = [...new Set([0, 1, 2].map((k) => part.getElement(index.getScalar(t + k), [])[0]!))].sort();
            three.forEach((a, i) => three.slice(i + 1).forEach((b) => JOINED.has(`${a}-${b}`) || wrong.push(`${a}-${b} share a triangle`)));
          }
        }
      }
      assert.deepEqual([...seen].sort(), [0, 1, 2, 3, 4, 5, 6, 7, 8]);
      // Where a wide sleeve touches the shirt, a few triangles reach from the elbow to it.
      const sleeves = wrong.filter((what) => /^0-[48] /.test(what));
      assert.deepEqual(wrong.filter((what) => !sleeves.includes(what)), []);
      assert.ok(sleeves.length <= 5, `${sleeves.length} triangles from a forearm to the trunk`);
    });
  }
}
