// Deterministic mesh edits for generated props (props/<id>.yaml mesh_edits), applied by scripts/optimize.ts after
// the orientation and uniform fit (metres, front +Z, base y = 0, centred on X): thicken_x before the face-budget fit,
// move_uv on what the simplifier has made of each LOD. The raw GLB stays as generated; the manifest records `note`.
import type { Accessor, Document, Node, Primitive } from "@gltf-transform/core";
import { clearNodeTransform, dequantizePrimitive } from "@gltf-transform/functions";

// Thicken single-sided sheets near the sides: every triangle whose three vertices lie at |x| >= min_abs_x is
// closed into a slab `depth` deep towards x = 0 (a mirrored back face plus side walls along the sheet's open
// edges), so it shows from both sides under back-face culling. Outer extent unchanged.
export interface ThickenX {
  min_abs_x: number;
  depth: number;
}

// Another place in the picture for corners of the simplified mesh; nothing moves on the prop. The simplifier also takes
// corners out of the edges of the pieces of the picture, and the straight line that is left may run over the piece next
// to it: then trousers show in a shirt. Places are texels of the raw picture, u right, v down.
export interface MoveUv {
  lods: number[];
  // Either the corner at this place,
  from?: [number, number];
  // or the triangles behind z = 0 that face -Z inside this rectangle ([x, y, x, y] in metres); they get corners of their own.
  back?: [number, number, number, number];
  to: [number, number];
}

export interface MeshEdits {
  note: string;
  thicken_x?: ThickenX;
  move_uv?: MoveUv[];
}

const isNumbers = (v: unknown, n: number): boolean => Array.isArray(v) && v.length === n && v.every(Number.isFinite);

export function validateMeshEdits(e: MeshEdits): string[] {
  const out: string[] = [];
  if (typeof e.note !== "string" || e.note.trim() === "") out.push("mesh_edits.note must describe the edit (recorded in the manifest)");
  const t = e.thicken_x;
  if (t === undefined && !e.move_uv?.length) out.push("mesh_edits needs an edit (thicken_x or move_uv)");
  if (t) {
    for (const k of ["min_abs_x", "depth"] as const) if (typeof t[k] !== "number" || !(t[k] > 0)) out.push(`mesh_edits.thicken_x.${k} must be a number > 0`);
    if (t.depth >= t.min_abs_x) out.push("mesh_edits.thicken_x.depth must be < min_abs_x (the slab may not cross x = 0)");
  }
  for (const [i, m] of (e.move_uv ?? []).entries()) {
    if (!Array.isArray(m.lods) || m.lods.length === 0 || m.lods.some((l) => ![0, 1, 2].includes(l))) out.push(`mesh_edits.move_uv[${i}].lods must list LODs (0, 1, 2)`);
    if (!isNumbers(m.to, 2)) out.push(`mesh_edits.move_uv[${i}].to must be [u, v]`);
    if (m.back === undefined ? !isNumbers(m.from, 2) : m.from !== undefined || !isNumbers(m.back, 4)) out.push(`mesh_edits.move_uv[${i}] needs either from [u, v] or back [x, y, x, y]`);
  }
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

// Appends vertices that copy `src` vertices, but for the attributes in `own`, which has a value per new vertex.
function appendVertices(prim: Primitive, src: number[], own: Record<string, number[][]>): void {
  const base = (prim.getAttribute("POSITION") as Accessor).getCount();
  for (const semantic of prim.listSemantics()) {
    const acc = prim.getAttribute(semantic) as Accessor;
    const size = acc.getElementSize();
    const old = acc.getArray();
    if (!old) throw new Error(`mesh_edits: ${semantic} has no data`);
    const next = new (old.constructor as new (n: number) => NonNullable<typeof old>)((base + src.length) * size);
    next.set(old);
    src.forEach((s, i) => next.set(old.subarray(s * size, (s + 1) * size), (base + i) * size));
    acc.setArray(next);
    own[semantic]?.forEach((value, i) => acc.setElement(base + i, value));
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
      const key = (v: number): string => P(v).map((c) => c.toFixed(6)).join(",");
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
      appendVertices(prim, src, { POSITION: pos, NORMAL: nrm });
      const all = [...idx, ...out];
      const total = (posAcc as Accessor).getCount();
      idxAcc.setArray(total > 65535 ? Uint32Array.from(all) : Uint16Array.from(all));
      added += out.length / 3;
    }
  }
  return added;
}

// Returns the number of corners that got another place.
export function moveUv(doc: Document, { from, back, to }: MoveUv): number {
  let moved = 0;
  for (const node of doc.getRoot().listNodes()) {
    const m = node.getWorldMatrix();
    for (const prim of node.getMesh()?.listPrimitives() ?? []) {
      const [posAcc, uvAcc, idxAcc] = [prim.getAttribute("POSITION")!, prim.getAttribute("TEXCOORD_0")!, prim.getIndices()!];
      const size = prim.getMaterial()!.getBaseColorTexture()!.getSize()!;
      const uv = to.map((c, k) => c / size[k]!);
      if (from) {
        for (let v = 0; v < uvAcc.getCount(); v++) {
          if (uvAcc.getElement(v, []).some((c, k) => Math.abs(c * size[k]! - from[k]!) > 0.5)) continue;
          uvAcc.setElement(v, uv);
          moved++;
        }
      }
      if (back) {
        const [x0, y0, x1, y1] = back;
        const P = (v: number): V3 => {
          const [x, y, z] = posAcc.getElement(v, [0, 0, 0]) as V3;
          return [0, 1, 2].map((r) => m[r]! * x + m[4 + r]! * y + m[8 + r]! * z + m[12 + r]!) as V3;
        };
        const idx = Array.from(idxAcc.getArray()!);
        const own = new Map<number, number>();
        for (let i = 0; i < idx.length; i += 3) {
          const tri = idx.slice(i, i + 3);
          const [a, b, c] = tri.map(P) as [V3, V3, V3];
          const n = cross(sub(b, a), sub(c, a));
          if (-n[2] < Math.max(Math.abs(n[0]), Math.abs(n[1])) || ![a, b, c].every(([x, y, z]) => z < 0 && x >= x0 && x <= x1 && y >= y0 && y <= y1)) continue;
          tri.forEach((v, k) => {
            if (!own.has(v)) own.set(v, posAcc.getCount() + own.size);
            idx[i + k] = own.get(v)!;
          });
        }
        appendVertices(prim, [...own.keys()], { TEXCOORD_0: [...own.keys()].map(() => uv) });
        idxAcc.setArray(posAcc.getCount() > 65535 ? Uint32Array.from(idx) : Uint16Array.from(idx));
        moved += own.size;
      }
    }
  }
  return moved;
}
