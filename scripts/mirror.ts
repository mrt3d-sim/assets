import type { Document, Node, Primitive, Transform } from "@gltf-transform/core";
import { joinPrimitives } from "@gltf-transform/functions";

/** The platform level was traced on its right sides, so it stays: these parts of the shell and every anchor of that level. */
export const PLATFORM_LEVEL = /^SHELL-(platform|trackbed|psd-rail|rails|mirrors)/;

/** So do its stairs and escalators. All parts of such a pair, the opening above it and the floor under its yellow strips lie within these metres: x from its escalator's anchor, z from the middle line. */
const PAIR = { x: 11, y: 9.2, z: 2.35 };
export type Triple = [number, number, number];

function mirrorNode(node: Node): void {
  const extras = node.getExtras() as { level?: string; swingAngleDeg?: number };
  if (extras.level === "platform") return;
  const [x, y, z] = node.getTranslation();
  const [a, b, c, d] = node.getRotation();
  node.setTranslation([x, y, -z]);
  // An anchor's prop is placed, not mirrored. A lift has its door on +Z, so it needs half a turn more; the others look the same from both sides.
  node.setRotation(node.getName().startsWith("LFT-") ? [-c, d, -a, b] : [-a, -b, c, d]);
  if (extras.swingAngleDeg !== undefined) node.setExtras({ ...extras, swingAngleDeg: -extras.swingAngleDeg });
}

/** The triangles of a part, each as the numbers of its corners and the point in its middle. */
export function trianglesOf(prim: Primitive): { corners: Triple; middle: Triple }[] {
  const index = prim.getIndices()!;
  const position = prim.getAttribute("POSITION")!;
  return Array.from({ length: index.getCount() / 3 }, (_, t) => {
    const corners = [0, 1, 2].map((k) => index.getScalar(t * 3 + k)) as Triple;
    const [a, b, c] = corners.map((i) => position.getElement(i, [] as number[]));
    return { corners, middle: [0, 1, 2].map((k) => (a![k]! + b![k]! + c![k]!) / 3) as Triple };
  });
}

/** Cuts the triangles that cross the plane `at` of an axis (0 is x, 2 is z); one that only touches it stays whole. */
export function cut(prim: Primitive, axis: 0 | 2, at: number, concerns: (middle: Triple) => boolean): void {
  const columns = prim.listSemantics().map((name) => ({ name, size: prim.getAttribute(name)!.getElementSize(), all: [...prim.getAttribute(name)!.getArray()!] }));
  const position = columns.find((c) => c.name === "POSITION")!.all;
  const beyondBy = (corner: number): number => position[corner * 3 + axis]! - at;
  const between = (p: number, q: number): number => {
    const share = beyondBy(p) / (beyondBy(p) - beyondBy(q));
    for (const { all, size } of columns) for (let i = 0; i < size; i++) all.push(all[p * size + i]! + share * (all[q * size + i]! - all[p * size + i]!));
    return position.length / 3 - 1;
  };
  let cuts = 0;
  const index = trianglesOf(prim).flatMap(({ corners, middle }) => {
    const by = corners.map(beyondBy);
    if (Math.min(...by) > -1e-4 || Math.max(...by) < 1e-4 || !concerns(middle)) return corners;
    const alone = by.findIndex((b, i) => b > 0 !== by[(i + 1) % 3]! > 0 && b > 0 !== by[(i + 2) % 3]! > 0);
    const [p, q, r] = [corners[alone]!, corners[(alone + 1) % 3]!, corners[(alone + 2) % 3]!];
    const [pq, pr] = [between(p, q), between(p, r)];
    cuts++;
    return [p, pq, pr, pq, q, r, pq, r, pr];
  });
  if (cuts === 0) return;
  for (const { name, all } of columns) prim.setAttribute(name, prim.getAttribute(name)!.clone().setArray(new Float32Array(all)));
  prim.setIndices(prim.getIndices()!.clone().setArray(new Uint32Array(index)));
}

/** A triangle stays or turns by its middle. One that turns gets its own corners where it touches one that stays. */
function mirrorPrimitive(prim: Primitive, stays: (middle: Triple) => boolean): void {
  const index = prim.getIndices()!;
  const turning: number[] = [];
  const staying: number[] = [];
  for (const { corners, middle } of trianglesOf(prim)) {
    if (stays(middle)) staying.push(...corners);
    // A mirror turns every triangle inside out; the other order of its corners turns it back.
    else turning.push(...corners.reverse());
  }
  const parts = [turning, staying].filter((corners) => corners.length > 0).map((corners) => prim.clone().setIndices(index.clone().setArray(new Uint32Array(corners))));
  const whole = joinPrimitives(parts);
  const turned = new Set(whole.getIndices()!.getArray()!.slice(0, turning.length));
  for (const name of whole.listSemantics()) {
    const accessor = whole.getAttribute(name)!;
    if (name === "POSITION" || name === "NORMAL") {
      for (const c of turned) {
        const e = accessor.getElement(c, [] as number[]);
        accessor.setElement(c, [e[0]!, e[1]!, -e[2]!]);
      }
    }
    prim.setAttribute(name, accessor);
  }
  prim.setIndices(whole.getIndices());
  for (const p of [...parts, whole]) p.dispose();
}

/**
 * Turns the concourse and the street over, z to -z. params/shell.yaml holds the station plan as it was traced, with east and
 * west exchanged there (docs/specification.md "Traced and delivered"); the file that the viewer gets is right. Nothing is baked
 * again: a lightmap holds the brightness of each spot and no direction, and lamps, walls and floors of a level move together.
 */
export function mirrorEastWest(): Transform {
  return (doc: Document): void => {
    const nodes = doc.getRoot().listNodes();
    const pairs = nodes.filter((n) => n.getName().startsWith("ESC-P")).map((n) => n.getTranslation()[0]);
    for (const mesh of doc.getRoot().listMeshes()) {
      if (PLATFORM_LEVEL.test(mesh.getName())) continue;
      const [mx, my, mz] = nodes.find((n) => n.getMesh() === mesh)!.getWorldTranslation();
      const beside = ([, y, z]: Triple): boolean => my + y < PAIR.y && Math.abs(mz + z) < PAIR.z;
      const stays = (middle: Triple): boolean => beside(middle) && pairs.some((at) => Math.abs(mx + middle[0] - at) < PAIR.x);
      for (const prim of mesh.listPrimitives()) {
        if (!prim.getIndices() || prim.getAttribute("TANGENT")) throw new Error(`mirror: ${mesh.getName()} needs an index and no tangents`);
        // The floor north of a pair is one long piece: whole, it would turn over with the dark spots that the yellow strips left in its lightmap, while the strips stay.
        for (const at of pairs) cut(prim, 0, at + PAIR.x - mx, beside);
        mirrorPrimitive(prim, stays);
      }
    }
    nodes.forEach(mirrorNode);
  };
}
