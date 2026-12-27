import assert from "node:assert/strict";
import { test } from "node:test";
import { Document } from "@gltf-transform/core";
import { thickenX, validateMeshEdits } from "../scripts/mesh-edit.ts";

// A square sheet at x = 0.4 facing +X (2 triangles) and one body triangle near x = 0.
function doc(): Document {
  const d = new Document();
  d.createBuffer();
  const pos = [0.4, 0, 0, 0.4, 1, 0, 0.4, 1, -1, 0.4, 0, -1, 0, 0, 0, 0.1, 1, 0, 0, 1, 1];
  const prim = d
    .createPrimitive()
    .setAttribute("POSITION", d.createAccessor().setType("VEC3").setArray(new Float32Array(pos)))
    .setAttribute("NORMAL", d.createAccessor().setType("VEC3").setArray(new Float32Array(pos.map((_, i) => (i % 3 === 0 ? 1 : 0)))))
    .setIndices(d.createAccessor().setArray(new Uint16Array([0, 3, 2, 0, 2, 1, 4, 5, 6])));
  d.createMesh().addPrimitive(prim);
  return d;
}

test("thicken_x closes the side sheet into a slab towards x = 0 and leaves the body alone", () => {
  const d = doc();
  assert.equal(thickenX(d, { min_abs_x: 0.3, depth: 0.05 }), 2 + 4 * 2);
  const prim = d.getRoot().listMeshes()[0]!.listPrimitives()[0]!;
  const pos = prim.getAttribute("POSITION")!;
  const idx = Array.from(prim.getIndices()!.getArray()!);
  const P = (v: number): number[] => pos.getElement(v, [0, 0, 0]);
  const xs = Array.from({ length: pos.getCount() }, (_, v) => P(v)[0]!);
  assert.ok(Math.abs(Math.max(...xs) - 0.4) < 1e-6, "outer extent unchanged");
  assert.ok(xs.filter((x) => x > 0.2).every((x) => Math.abs(x - 0.4) < 1e-6 || Math.abs(x - 0.35) < 1e-6));
  // Closed: every position edge of the slab is shared by exactly two triangles, with opposite directions.
  const key = (v: number): string => P(v).map((c) => c.toFixed(5)).join(",");
  const edges = new Map<string, number>();
  for (let i = 0; i < idx.length; i += 3) {
    const t = idx.slice(i, i + 3);
    if (!t.every((v) => P(v)[0]! > 0.2)) continue;
    for (const [a, b] of [[t[0], t[1]], [t[1], t[2]], [t[2], t[0]]] as [number, number][]) edges.set(`${key(a)}>${key(b)}`, (edges.get(`${key(a)}>${key(b)}`) ?? 0) + 1);
  }
  for (const [e, n] of edges) {
    const [a, b] = e.split(">");
    assert.equal(n, 1, `edge ${e} used once per direction`);
    assert.equal(edges.get(`${b}>${a}`), 1, `edge ${e} has its opposite`);
  }
});

test("an edit keeps the normals of a raw model, which take 8 bits", () => {
  const d = doc();
  const mesh = d.getRoot().listMeshes()[0]!;
  const raw = mesh.listPrimitives()[0]!.getAttribute("NORMAL")!;
  raw.setArray(Int8Array.from(raw.getArray()!, (c) => c * 127)).setNormalized(true);
  const node = d.createNode().setTranslation([0, 1, 0]).setMesh(mesh);
  d.createScene().addChild(node);
  thickenX(d, { min_abs_x: 0.3, depth: 0.05 });
  const normal = node.getMesh()!.listPrimitives()[0]!.getAttribute("NORMAL")!;
  const lengths = Array.from({ length: normal.getCount() }, (_, v) => Math.hypot(...normal.getElement(v, [0, 0, 0])).toFixed(2));
  assert.deepEqual(new Set(lengths), new Set(["1.00"]));
});

test("validateMeshEdits needs a note and a slab that stays on its side", () => {
  assert.deepEqual(validateMeshEdits({ note: "n", thicken_x: { min_abs_x: 0.3, depth: 0.03 } }), []);
  assert.equal(validateMeshEdits({ note: "", thicken_x: { min_abs_x: 0.3, depth: 0.4 } }).length, 2);
  assert.equal(validateMeshEdits({ note: "n" }).length, 1, "a note alone edits nothing");
});
