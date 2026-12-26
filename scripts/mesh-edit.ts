// Deterministic geometry edits for generated props (props/<id>.yaml mesh_edits), applied by scripts/optimize.ts after
// the orientation and uniform fit (metres, front +Z, base y = 0, centred on X) and before the face-budget fit.
// The raw GLB stays as generated; the manifest records `note`.
import type { Accessor, Document, Node, Primitive } from "@gltf-transform/core";
import { clearNodeTransform, compactPrimitive, dequantizePrimitive } from "@gltf-transform/functions";

// Thicken single-sided sheets near the sides: every triangle whose three vertices lie at |x| >= min_abs_x is
// closed into a slab `depth` deep towards x = 0 (a mirrored back face plus side walls along the sheet's open
// edges), so it shows from both sides under back-face culling. Outer extent unchanged.
export interface ThickenX {
  min_abs_x: number;
  depth: number;
}

export interface MeshEdits {
  note: string;
  thicken_x?: ThickenX;
  // Height in metres: every triangle that reaches above it goes, and the openings this leaves are closed.
  cut_above?: number;
}

export function validateMeshEdits(e: MeshEdits): string[] {
  const out: string[] = [];
  if (typeof e.note !== "string" || e.note.trim() === "") out.push("mesh_edits.note must describe the edit (recorded in the manifest)");
  if (e.cut_above !== undefined && !(typeof e.cut_above === "number" && e.cut_above > 0)) out.push("mesh_edits.cut_above must be a number > 0");
  const t = e.thicken_x;
  if (t === undefined) return e.cut_above === undefined ? [...out, "mesh_edits needs an edit (thicken_x, cut_above)"] : out;
  for (const k of ["min_abs_x", "depth"] as const) if (typeof t[k] !== "number" || !(t[k] > 0)) out.push(`mesh_edits.thicken_x.${k} must be a number > 0`);
  if (t.depth >= t.min_abs_x) out.push("mesh_edits.thicken_x.depth must be < min_abs_x (the slab may not cross x = 0)");
  return out;
}

type V3 = [number, number, number];
const sub = (a: V3, b: V3): V3 => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const cross = (a: V3, b: V3): V3 => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const dot = (a: V3, b: V3): number => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const unit = (a: V3): V3 => {
  const l = Math.hypot(...a) || 1;
  return [a[0] / l, a[1] / l, a[2] / l];
};

const positionKey = (p: V3): string => p.map((c) => c.toFixed(6)).join(",");

// Bakes every node transform into the geometry (top-down), so positions are in the fitted metre frame.
function bakeTransforms(doc: Document): void {
  // clearNodeTransform of gltf-transform 4.5.1 writes normals of 8 bits back as zero, so they are floats before it; meshopt packs them again.
  doc.getRoot().listMeshes().flatMap((m) => m.listPrimitives()).forEach((p) => dequantizePrimitive(p, { pattern: /^NORMAL$/ }));
  const clear = (n: Node): void => {
    clearNodeTransform(n);
    n.listChildren().forEach(clear);
  };
  doc.getRoot().listScenes().forEach((s) => s.listChildren().forEach(clear));
}

// Appends vertices that copy `src` vertices' attributes, with POSITION and NORMAL overridden per new vertex.
function appendVertices(prim: Primitive, src: number[], pos: V3[], nrm: V3[]): void {
  const base = (prim.getAttribute("POSITION") as Accessor).getCount();
  for (const semantic of prim.listSemantics()) {
    const acc = prim.getAttribute(semantic) as Accessor;
    const size = acc.getElementSize();
    const old = acc.getArray();
    if (!old) throw new Error(`mesh_edits: ${semantic} has no data`);
    const next = new (old.constructor as new (n: number) => NonNullable<typeof old>)((base + src.length) * size);
    next.set(old);
    src.forEach((s, i) => {
      const el = semantic === "POSITION" ? pos[i] : semantic === "NORMAL" ? nrm[i] : acc.getElement(s, []);
      next.set(el as number[], (base + i) * size);
    });
    acc.setArray(next);
  }
}

// Returns the number of triangles added over the whole document.
export function thickenX(doc: Document, t: ThickenX): number {
  bakeTransforms(doc);
  let added = 0;
  for (const mesh of doc.getRoot().listMeshes()) {
    for (const prim of mesh.listPrimitives()) {
      const posAcc = prim.getAttribute("POSITION");
      const idxAcc = prim.getIndices();
      if (prim.getMode() !== 4 || !posAcc || !idxAcc) continue;
      const P = (v: number): V3 => posAcc.getElement(v, [0, 0, 0]) as V3;
      const idx = Array.from(idxAcc.getArray() as ArrayLike<number>);
      const tris: [number, number, number][] = [];
      for (let i = 0; i < idx.length; i += 3) {
        const tri = [idx[i], idx[i + 1], idx[i + 2]] as [number, number, number];
        if (tri.every((v) => Math.abs(P(v)[0]) >= t.min_abs_x)) tris.push(tri);
      }
      if (tris.length === 0) continue;
      // Open edges by position (UV seams split vertices that share a position).
      const key = (v: number): string => positionKey(P(v));
      const count = new Map<string, number>();
      const ek = (a: number, b: number): string => [key(a), key(b)].sort().join("|");
      for (const [a, b, c] of tris) for (const [u, w] of [[a, b], [b, c], [c, a]]) count.set(ek(u, w), (count.get(ek(u, w)) ?? 0) + 1);

      const src: number[] = [];
      const pos: V3[] = [];
      const nrm: V3[] = [];
      const first = posAcc.getCount();
      const push = (s: number, p: V3, n: V3): number => (src.push(s), pos.push(p), nrm.push(n), first + src.length - 1);
      const inward = (p: V3): V3 => [p[0] - Math.sign(p[0]) * t.depth, p[1], p[2]];
      const out: number[] = [];
      const back = new Map<number, number>();
      for (const [a, b, c] of tris) {
        const n = unit(cross(sub(P(b), P(a)), sub(P(c), P(a))));
        const inner = (v: number): number => {
          if (!back.has(v)) back.set(v, push(v, inward(P(v)), [-n[0], -n[1], -n[2]]));
          return back.get(v) as number;
        };
        out.push(inner(a), inner(c), inner(b));
        for (const [u, w] of [[a, b], [b, c], [c, a]] as [number, number][]) {
          if (count.get(ek(u, w)) !== 1) continue;
          // The wall reuses the sheet's and the back face's vertices: no new seams, so LOD simplification keeps the slab whole.
          const wall = unit(cross(sub(P(w), P(u)), n));
          const [u0, w0, u1, w1] = [u, w, inner(u), inner(w)];
          const flip = dot(cross(sub(inward(P(u)), P(u)), sub(inward(P(w)), P(u))), wall) < 0;
          out.push(...(flip ? [u0, w1, u1, u0, w0, w1] : [u0, u1, w1, u0, w1, w0]));
        }
      }
      appendVertices(prim, src, pos, nrm);
      const all = [...idx, ...out];
      const total = (posAcc as Accessor).getCount();
      idxAcc.setArray(total > 65535 ? Uint32Array.from(all) : Uint16Array.from(all));
      added += out.length / 3;
    }
  }
  return added;
}

// Returns the number of triangles dropped over the whole document.
export function cutAbove(doc: Document, height: number): number {
  bakeTransforms(doc);
  let dropped = 0;
  for (const prim of doc.getRoot().listMeshes().flatMap((m) => m.listPrimitives())) {
    const posAcc = prim.getAttribute("POSITION");
    const idxAcc = prim.getIndices();
    if (prim.getMode() !== 4 || !posAcc || !idxAcc) continue;
    const P = (v: number): V3 => posAcc.getElement(v, [0, 0, 0]) as V3;
    const key = (v: number): string => positionKey(P(v));
    const idx = Array.from(idxAcc.getArray() as ArrayLike<number>);
    const kept: number[] = [];
    const gone = new Set<string>();
    for (let i = 0; i < idx.length; i += 3) {
      const [a, b, c] = idx.slice(i, i + 3) as [number, number, number];
      if ([a, b, c].every((v) => P(v)[1] <= height)) kept.push(a, b, c);
      else [[a, b], [b, c], [c, a]].forEach(([u, w]) => gone.add(`${key(u!)}>${key(w!)}`));
    }
    if (kept.length === idx.length) continue;
    dropped += (idx.length - kept.length) / 3;
    // The edges that lost their neighbour, in the direction that neighbour had them: position -> the vertex that follows.
    const next = new Map<string, number>();
    for (let i = 0; i < kept.length; i++) {
      const [u, w] = [kept[i]!, kept[i % 3 === 2 ? i - 2 : i + 1]!];
      if (gone.has(`${key(w)}>${key(u)}`)) next.set(key(w), u);
    }
    for (const start of next.keys()) {
      const loop: number[] = [];
      for (let at = start; next.has(at); at = key(loop.at(-1)!)) {
        loop.push(next.get(at)!);
        next.delete(at);
      }
      if (key(loop.at(-1)!) !== start) throw new Error(`mesh_edits.cut_above: the opening at ${start} is not a closed loop`);
      // A face of its own, flat and with one point of the texture: between the two sides of a sheet the texture would smear.
      const normal = unit(loop.reduce<V3>((sum, v, i) => sub(sum, cross(P(v), P(loop.at(i - 1)!))), [0, 0, 0]));
      const first = posAcc.getCount();
      appendVertices(prim, loop.map(() => loop[0]!), loop.map(P), loop.map(() => normal));
      // The shortest diagonal first closes a slit from its ends, triangle by triangle.
      const rim = loop.map((_, i) => first + i);
      while (rim.length > 2) {
        const at = (i: number): number => rim[(i + rim.length) % rim.length]!;
        const gaps = rim.map((_, i) => Math.hypot(...sub(P(at(i - 1)), P(at(i + 1)))));
        const i = gaps.indexOf(Math.min(...gaps));
        kept.push(at(i - 1), at(i), at(i + 1));
        rim.splice(i, 1);
      }
    }
    idxAcc.setArray(posAcc.getCount() > 65535 ? Uint32Array.from(kept) : Uint16Array.from(kept));
    compactPrimitive(prim);
  }
  return dropped;
}
