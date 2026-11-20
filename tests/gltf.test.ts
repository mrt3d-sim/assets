import { test } from "node:test";
import assert from "node:assert/strict";
import { Document } from "@gltf-transform/core";
import { EXTMeshGPUInstancing } from "@gltf-transform/extensions";
import { countTriangles, nodeNames } from "../scripts/lib/gltf.ts";

function triMesh(doc: Document, tris: number, indexed: boolean) {
  const buf = doc.getRoot().listBuffers()[0] ?? doc.createBuffer();
  const pos = doc.createAccessor().setType("VEC3").setArray(new Float32Array(tris * 9)).setBuffer(buf);
  const prim = doc.createPrimitive().setAttribute("POSITION", pos);
  if (indexed) {
    const idx = new Uint16Array(tris * 3).map((_, i) => i);
    prim.setIndices(doc.createAccessor().setType("SCALAR").setArray(idx).setBuffer(buf));
  }
  return doc.createMesh().addPrimitive(prim);
}

test("countTriangles counts indexed and non-indexed primitives per node", () => {
  const doc = new Document();
  const scene = doc.createScene();
  const shared = triMesh(doc, 12, true);
  scene.addChild(doc.createNode("a").setMesh(shared));
  scene.addChild(doc.createNode("b").setMesh(shared));
  scene.addChild(doc.createNode("c").setMesh(triMesh(doc, 2, false)));
  scene.addChild(doc.createNode("empty"));
  assert.equal(countTriangles(doc), 12 + 12 + 2);
  assert.deepEqual(nodeNames(doc), ["a", "b", "c", "empty"]);
});

test("countTriangles multiplies by EXT_mesh_gpu_instancing count", () => {
  const doc = new Document();
  const ext = doc.createExtension(EXTMeshGPUInstancing);
  const buf = doc.createBuffer();
  const node = doc.createNode("inst").setMesh(triMesh(doc, 12, true));
  const t = doc.createAccessor().setType("VEC3").setArray(new Float32Array(5 * 3)).setBuffer(buf);
  node.setExtension("EXT_mesh_gpu_instancing", ext.createInstancedMesh().setAttribute("TRANSLATION", t));
  doc.createScene().addChild(node);
  assert.equal(countTriangles(doc), 60);
});
