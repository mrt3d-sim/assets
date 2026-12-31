// What the files of the character say of themselves (src/characters/oc-01/README.md): every net has a size, 0 the finest,
// and the tops it is worn with, unless it is worn with all of them.
import type { Document } from "@gltf-transform/core";
import { nodeTriangles } from "./gltf.ts";

export const CHARACTER_LICENSE = "characters/LICENSE";

/** File of one character id for a computer (level 0) or a phone (level 1). */
export const characterFile = (id: string, level: number): string => `characters/${id}${level === 0 ? "" : ".phone"}.glb`;

interface Net {
  size: number;
  tops?: string[];
  triangles: number;
}

function netsOf(doc: Document): Net[] {
  return doc
    .getRoot()
    .listNodes()
    .filter((node) => node.getMesh())
    .map((node) => {
      const { size, tops } = node.getExtras() as { size?: unknown; tops?: string[] };
      if (typeof size !== "number") throw new Error(`${node.getName()}: extras do not say its size`);
      return { size, ...(tops ? { tops } : {}), triangles: nodeTriangles(node) };
    });
}

/** Triangles of the finest size in a file; the coarser ones in it are never drawn at the same time. */
export function finestTriangles(doc: Document): number {
  const nets = netsOf(doc);
  const finest = Math.min(...nets.map((n) => n.size));
  return nets.filter((n) => n.size === finest).reduce((sum, n) => sum + n.triangles, 0);
}

export interface Outfit {
  top: string;
  size: number;
  triangles: number;
}

/** Every outfit at every size that the files of one kind of device hold together. */
export function outfits(docs: Document[]): Outfit[] {
  const nets = docs.flatMap(netsOf);
  const sizes = [...new Set(nets.map((n) => n.size))].sort();
  return [...new Set(nets.flatMap((n) => n.tops ?? []))].flatMap((top) =>
    sizes.map((size) => ({ top, size, triangles: nets.filter((n) => n.size === size && (n.tops?.includes(top) ?? true)).reduce((sum, n) => sum + n.triangles, 0) })),
  );
}
