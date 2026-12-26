import { createHash } from "node:crypto";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import type { Document, Texture } from "@gltf-transform/core";
import type { EmissiveStrength } from "@gltf-transform/extensions";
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

/** A fingerprint of every part that has a place in a lightmap, and of the lamps: the shape, and the material, because the light takes its colour. */
function litParts(doc: Document): Map<string, string> {
  const parts = new Map<string, string>();
  for (const node of doc.getRoot().listNodes()) {
    for (const prim of node.getMesh()?.listPrimitives() ?? []) {
      const mat = prim.getMaterial();
      if (!prim.getAttribute("TEXCOORD_1") && mat?.getName() !== "mat.led-strip") continue;
      const hash = createHash("sha256").update(node.getWorldMatrix().join());
      for (const accessor of [...prim.listAttributes(), prim.getIndices()]) hash.update(accessor?.getArray() ?? "");
      const strength = mat?.getExtension<EmissiveStrength>("KHR_materials_emissive_strength")?.getEmissiveStrength();
      hash.update(JSON.stringify([mat?.getBaseColorFactor(), mat?.getMetallicFactor(), mat?.getRoughnessFactor(), mat?.getEmissiveFactor(), strength]));
      hash.update(mat?.getBaseColorTexture()?.getImage() ?? "");
      parts.set(`${node.getName()} (${mat?.getName()})`, hash.digest("hex"));
    }
  }
  return parts;
}

/**
 * Gives a shell without light (`make dry-run`) that of the last bake: its extras, and its maps as PNG in `dir`, where attachLightmaps finds them. It fits only while
 * nothing with a place in a lightmap and no lamp has changed, not by a bit. Glass and rails may.
 */
export function keepLight(lastBake: Document, fresh: Document, dir: string): void {
  const [was, is] = [litParts(lastBake), litParts(fresh)];
  const changed = [...new Set([...was.keys(), ...is.keys()])].filter((part) => was.get(part) !== is.get(part));
  if (changed.length > 0) throw new Error(`only a new bake (make shell) fits: other than in the last one are ${changed.join(", ")}`);
  const baked = new Map(lastBake.getRoot().listMaterials().map((m) => [m.getName(), m]));
  for (const mat of fresh.getRoot().listMaterials()) {
    const last = baked.get(mat.getName());
    const image = last?.getOcclusionTexture()?.getImage();
    if (!last || !image) continue;
    mat.setExtras(last.getExtras());
    writeFileSync(join(dir, `${(last.getExtras() as LightMapExtras).lightMap}.png`), image);
  }
}

if (import.meta.main) {
  const [glb, dir, lastBake] = process.argv.slice(2);
  if (!glb || !dir) {
    console.error("usage: node scripts/lightmap.ts <shell.glb> <png-dir> [<shell.glb of the last bake, whose light to keep>]");
    process.exit(2);
  }
  try {
    const io = await createIO();
    const doc = await io.read(glb);
    if (lastBake) keepLight(await io.read(lastBake), doc, dir);
    const names = attachLightmaps(doc, dir);
    if (names.length === 0) throw new Error(`${glb}: no material carries extras.lightMap`);
    await io.write(glb, doc);
    console.log(`lightmap: attached ${names.join(", ")} to ${glb}`);
  } catch (err) {
    console.error(err instanceof Error ? err.message : err);
    process.exit(1);
  }
}
