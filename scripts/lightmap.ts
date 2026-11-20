import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import type { Document, Texture } from "@gltf-transform/core";
import { createIO } from "./lib/gltf.ts";

// Embeds the lightmaps baked by scripts/blender/bake.py into the raw shell GLB. Every material with
// extras.lightMap (set by Blender) gets <dir>/<lightMap>.png as occlusionTexture on TEXCOORD_1;
// the viewer may read the same image as aoMap/lightMap via extras { lightMap, lightMapTexCoord }.
export interface LightMapExtras {
  lightMap?: string;
  lightMapTexCoord?: number;
}

export function attachLightmaps(doc: Document, dir: string): string[] {
  const textures = new Map<string, Texture>();
  const prims = doc.getRoot().listMeshes().flatMap((m) => m.listPrimitives());
  for (const mat of doc.getRoot().listMaterials()) {
    const { lightMap, lightMapTexCoord } = mat.getExtras() as LightMapExtras;
    if (!lightMap) continue;
    if (lightMapTexCoord !== 1) throw new Error(`${mat.getName()}: extras.lightMapTexCoord must be 1`);
    for (const prim of prims.filter((p) => p.getMaterial() === mat)) {
      if (!prim.getAttribute("TEXCOORD_1")) throw new Error(`${mat.getName()}: primitive without TEXCOORD_1`);
    }
    let tex = textures.get(lightMap);
    if (!tex) {
      const png = join(dir, `${lightMap}.png`);
      if (!existsSync(png)) throw new Error(`missing baked lightmap ${png}`);
      tex = doc.createTexture(lightMap).setMimeType("image/png").setImage(new Uint8Array(readFileSync(png)));
      textures.set(lightMap, tex);
    }
    mat.setOcclusionTexture(tex);
    mat.getOcclusionTextureInfo()?.setTexCoord(1);
  }
  return [...textures.keys()].sort();
}

if (import.meta.main) {
  const [glb, dir] = process.argv.slice(2);
  if (!glb || !dir) {
    console.error("usage: node scripts/lightmap.ts <shell.glb> <png-dir>");
    process.exit(2);
  }
  try {
    const io = await createIO();
    const doc = await io.read(glb);
    const names = attachLightmaps(doc, dir);
    if (names.length === 0) throw new Error(`${glb}: no material carries extras.lightMap`);
    await io.write(glb, doc);
    console.log(`lightmap: attached ${names.join(", ")} to ${glb}`);
  } catch (err) {
    console.error(err instanceof Error ? err.message : err);
    process.exit(1);
  }
}
