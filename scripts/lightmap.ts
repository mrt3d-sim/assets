import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import type { Document, Texture } from "@gltf-transform/core";
import { createIO } from "./lib/gltf.ts";

// Embeds the lightmaps baked by scripts/blender/bake.py into the raw shell GLB. Every material with
// extras.lightMap (set by Blender) gets <dir>/<lightMap>.png as occlusionTexture on TEXCOORD_1.
// The image is baked diffuse irradiance (no albedo), linear, scaled by extras.lightMapExposure and
// clamped to 1; it is stored in the occlusion slot only because glTF has no lightmap slot.
// Viewer (three.js): GLTFLoader maps occlusionTexture to aoMap, which is wrong for irradiance. On
// materials with extras.lightMap: material.lightMap = material.aoMap; lightMap.channel = 1; keep the
// texture linear (NoColorSpace, no sRGB conversion); material.aoMap = null (no double application);
// tune material.lightMapIntensity (the map is exposure-scaled, not physical); and reduce or skip the
// runtime hemisphere ambient on these meshes, which the lightmap already contains.
export interface LightMapExtras {
  lightMap?: string;
  lightMapTexCoord?: number;
  lightMapExposure?: number;
}

export function attachLightmaps(doc: Document, dir: string): string[] {
  const textures = new Map<string, Texture>();
  const prims = doc.getRoot().listMeshes().flatMap((m) => m.listPrimitives());
  for (const mat of doc.getRoot().listMaterials()) {
    const { lightMap, lightMapTexCoord, lightMapExposure } = mat.getExtras() as LightMapExtras;
    if (!lightMap) continue;
    if (lightMapTexCoord !== 1) throw new Error(`${mat.getName()}: extras.lightMapTexCoord must be 1`);
    if (!(lightMapExposure && lightMapExposure > 0)) throw new Error(`${mat.getName()}: extras.lightMapExposure must be > 0`);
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
