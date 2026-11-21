import type { Document, Node } from "@gltf-transform/core";

// The shared car cross-section as scripts/blender/ratangga.py builds it: flat wall to the eave (3.2 m), quarter
// ellipse to the 3.7 m crown in 8 segments; `roofScale` narrows the roof curve, `eave` moves its start.
export function ring(roofScale = 1, eave = 3.2, top = 3.7): [number, number][] {
  const half: [number, number][] = [[1.5, 0], [1.5, eave]];
  for (let k = 1; k <= 8; k++) {
    const t = (k * Math.PI) / 16;
    half.push([k === 8 ? 0 : 1.5 * roofScale * Math.cos(t), eave + (top - eave) * Math.sin(t)]);
  }
  return [...half, ...half.slice(0, -1).reverse().map(([z, y]): [number, number] => [-z, y])];
}

// Closed prism of `profile` ((z, y) ring) from x0 to x1 (caps fanned from the ring centroid).
export function prismNode(doc: Document, name: string, profile: [number, number][], x0: number, x1: number, tex?: Uint8Array): Node {
  const n = profile.length;
  const p: number[] = [];
  const uv: number[] = [];
  for (const x of [x0, x1]) for (const [z, y] of profile) {
    p.push(x, y, z);
    uv.push((z + 1.5) / 3, y / 3.7);
  }
  const cy = profile.reduce((s, [, y]) => s + y, 0) / n;
  p.push(x0, cy, 0, x1, cy, 0);
  uv.push(0.5, 0.5, 0.5, 0.5);
  const idx: number[] = [];
  for (let k = 0; k < n; k++) {
    const k1 = (k + 1) % n;
    idx.push(k, k1, n + k1, k, n + k1, n + k, 2 * n, k1, k, 2 * n + 1, n + k, n + k1);
  }
  const buffer = doc.getRoot().listBuffers()[0] ?? doc.createBuffer();
  const prim = doc
    .createPrimitive()
    .setAttribute("POSITION", doc.createAccessor().setType("VEC3").setArray(new Float32Array(p)).setBuffer(buffer))
    .setAttribute("TEXCOORD_0", doc.createAccessor().setType("VEC2").setArray(new Float32Array(uv)).setBuffer(buffer))
    .setIndices(doc.createAccessor().setType("SCALAR").setArray(new Uint16Array(idx)).setBuffer(buffer));
  const mat = doc.createMaterial(name === "ratangga-head-body-shell" ? "mat.train-body" : `${name}-mat`).setBaseColorFactor([0.552, 0.578, 0.617, 1]);
  if (tex) mat.setBaseColorTexture(doc.createTexture(`${name}-tex`).setMimeType("image/png").setImage(tex));
  prim.setMaterial(mat);
  return doc.createNode(name).setMesh(doc.createMesh(name).addPrimitive(prim));
}
