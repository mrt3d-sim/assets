// Which part of the body every corner of a crowd figure belongs to, so that the viewer can bend the figures in its vertex shader: people who walk,
// run and ride in the street need no skeleton. Written by scripts/optimize.ts on the fitted LOD0; the simplifier keeps some of its corners and
// moves none, so every LOD has it.
import type { Document } from "@gltf-transform/core";

/** Heights over the soles in centimetres, looked up on the fitted figures (2026-12-26). */
export interface Joints {
  neck: number;
  shoulder: number;
  elbow: number;
  hip: number;
  knee: number;
  /** In metres. The arms hang free below the first number; above it they lie outside of the second, |x|. */
  pit: readonly [number, number];
  /** Wears a backpack: what lies behind the back belongs to the trunk. */
  pack?: true;
}
export const JOINTS: Record<string, Joints> = {
  "crowd-casual": { neck: 136, shoulder: 128, elbow: 103, hip: 80, knee: 45, pit: [1.1, 0.213], pack: true },
  "crowd-elder": { neck: 127, shoulder: 117, elbow: 93, hip: 78, knee: 44, pit: [1.12, 0.16] },
  "crowd-hijab": { neck: 131, shoulder: 119, elbow: 97, hip: 80, knee: 45, pit: [1.04, 0.147] },
  "crowd-office": { neck: 142, shoulder: 133, elbow: 107, hip: 88, knee: 44, pit: [1.19, 0.185] },
  "crowd-student": { neck: 131, shoulder: 122, elbow: 100, hip: 78, knee: 42, pit: [1.02, 0.1905], pack: true },
  "crowd-woman-casual": { neck: 130, shoulder: 123, elbow: 98, hip: 83, knee: 38, pit: [1.17, 0.125] },
};

/** Behind this z lies a backpack; over the shoulder joint an arm ends after so many metres. */
const BACK = -0.12;
const OVER_SHOULDER = 0.06;
/** Of a hanging arm: nothing of it is nearer to the middle, and something of it is farther out. Shoes and trouser legs lie below KNEES. */
const ARM = { inside: 0.1, outside: 0.21 } as const;
const KNEES = 0.55;

/** 0 trunk, head and backpack; 1 thigh, 2 shin, 3 upper arm, 4 forearm on the left (+x); 5 to 8 the same on the right. Of a figure in metres: front +Z, soles at y = 0. */
export function bodyParts(joints: Joints, pos: ArrayLike<number>, index: ArrayLike<number>): Uint8Array {
  const n = pos.length / 3;
  const [hip, knee, shoulder, elbow] = [joints.hip, joints.knee, joints.shoulder, joints.elbow].map((cm) => cm / 100) as [number, number, number, number];
  const y = (i: number): number => pos[3 * i + 1]!;
  const wide = (i: number): number => Math.abs(pos[3 * i]!);
  const low = (i: number): boolean => y(i) < joints.pit[0];

  // The pieces that hang together below the pit. Corners at one place are one: a seam of the texture is no gap.
  const seen = new Map<string, number>();
  const parent = Uint32Array.from({ length: n }, (_, i) => {
    const key = [0, 1, 2].map((k) => Math.round(pos[3 * i + k]! * 1e4)).join();
    if (!seen.has(key)) seen.set(key, i);
    return seen.get(key)!;
  });
  const piece = (i: number): number => {
    while (parent[i] !== i) i = parent[i] = parent[parent[i]!]!;
    return i;
  };
  for (let t = 0; t < index.length; t++) {
    const [a, b] = [index[t]!, index[t % 3 === 2 ? t - 2 : t + 1]!];
    if (low(a) && low(b)) parent[piece(a)] = piece(b);
  }
  const [inside, outside] = [new Float32Array(n).fill(Infinity), new Float32Array(n)];
  for (let i = 0; i < n; i++) {
    if (!low(i)) continue;
    const k = piece(i);
    inside[k] = Math.min(inside[k]!, y(i) < KNEES ? 0 : wide(i));
    outside[k] = Math.max(outside[k]!, wide(i));
  }

  return Uint8Array.from({ length: n }, (_, i) => {
    const right = pos[3 * i]! < 0 ? 4 : 0;
    const pack = joints.pack === true && pos[3 * i + 2]! < BACK && y(i) > KNEES;
    const arm = low(i) ? inside[piece(i)]! > ARM.inside && outside[piece(i)]! > ARM.outside : !pack && y(i) < shoulder + OVER_SHOULDER && wide(i) > joints.pit[1];
    if (arm) return (y(i) > elbow ? 3 : 4) + right;
    // The seam between the legs stays where it is, but trouser legs under a dress go to their middle.
    return y(i) < hip && (wide(i) > 0.012 || y(i) < KNEES) && !pack ? (y(i) > knee ? 1 : 2) + right : 0;
  });
}

/** `_PART`, four bytes a corner, as a vertex attribute is aligned to four anyway: the part, then in centimetres the joint it hangs on, its second joint (of the trunk: the neck) and the hip. */
export function writeBodyParts(doc: Document, joints: Joints): void {
  const { neck, shoulder, elbow, hip, knee } = joints;
  for (const node of doc.getRoot().listNodes()) {
    const m = node.getWorldMatrix();
    for (const prim of node.getMesh()?.listPrimitives() ?? []) {
      const [position, index] = [prim.getAttribute("POSITION")!, prim.getIndices()!];
      const pos = Array.from({ length: position.getCount() }, (_, i) => {
        const [x, y, z] = position.getElement(i, [0, 0, 0]) as [number, number, number];
        return [0, 1, 2].map((r) => m[r]! * x + m[4 + r]! * y + m[8 + r]! * z + m[12 + r]!);
      }).flat();
      const parts = bodyParts(joints, pos, index.getArray()!);
      const rows = Array.from(parts, (part) => (part === 0 ? [0, 0, neck, hip] : (part - 1) % 4 < 2 ? [part, hip, knee, hip] : [part, shoulder, elbow, hip]));
      prim.setAttribute("_PART", doc.createAccessor("part").setType("VEC4").setArray(Uint8Array.from(rows.flat())).setBuffer(position.getBuffer()));
    }
  }
}
