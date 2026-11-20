import assert from "node:assert/strict";
import { existsSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { Document } from "@gltf-transform/core";
import { PNG } from "pngjs";
import { readGlb } from "../scripts/lib/gltf.ts";
import { attachLightmaps, type LightMapExtras } from "../scripts/lightmap.ts";

const DIST_SHELL = join(import.meta.dirname, "..", "dist/shell.glb");

function doc(withUv1: boolean): Document {
  const d = new Document();
  const buffer = d.createBuffer();
  const acc = (type: "VEC2" | "VEC3", a: number[]) => d.createAccessor().setType(type).setArray(new Float32Array(a)).setBuffer(buffer);
  const prim = d.createPrimitive().setAttribute("POSITION", acc("VEC3", [0, 0, 0, 1, 0, 0, 0, 1, 0]));
  prim.setAttribute("TEXCOORD_0", acc("VEC2", [0, 0, 1, 0, 0, 1]));
  if (withUv1) prim.setAttribute("TEXCOORD_1", acc("VEC2", [0, 0, 1, 0, 0, 1]));
  prim.setMaterial(d.createMaterial("mat.floor@platform").setExtras({ lightMap: "lightmap-platform", lightMapTexCoord: 1, lightMapExposure: 16 }));
  d.createScene().addChild(d.createNode("SHELL-floor").setMesh(d.createMesh("m").addPrimitive(prim)));
  return d;
}

function pngDir(): string {
  const dir = mkdtempSync(join(tmpdir(), "lightmap-"));
  const png = new PNG({ width: 4, height: 4 });
  png.data.fill(200);
  writeFileSync(join(dir, "lightmap-platform.png"), PNG.sync.write(png));
  return dir;
}

test("attachLightmaps wires extras.lightMap PNG as occlusionTexture on TEXCOORD_1", () => {
  const d = doc(true);
  assert.deepEqual(attachLightmaps(d, pngDir()), ["lightmap-platform"]);
  const mat = d.getRoot().listMaterials()[0];
  assert.equal(mat?.getOcclusionTexture()?.getName(), "lightmap-platform");
  assert.equal(mat?.getOcclusionTexture()?.getMimeType(), "image/png");
  assert.equal(mat?.getOcclusionTextureInfo()?.getTexCoord(), 1);
});

test("attachLightmaps fails on a lightmapped primitive without TEXCOORD_1 or a missing PNG", () => {
  assert.throws(() => attachLightmaps(doc(false), pngDir()), /TEXCOORD_1/);
  assert.throws(() => attachLightmaps(doc(true), mkdtempSync(join(tmpdir(), "lightmap-"))), /missing baked lightmap/);
});

test("committed dist/shell.glb: every lightmapped material keeps materialToken and lightMapExposure", { skip: !existsSync(DIST_SHELL) }, async () => {
  const doc = await readGlb(DIST_SHELL);
  const lit = doc.getRoot().listMaterials().filter((m) => m.getOcclusionTexture() && m.getOcclusionTextureInfo()?.getTexCoord() === 1);
  assert.ok(lit.length > 0, "no lightmapped materials");
  for (const mat of lit) {
    const extras = mat.getExtras() as LightMapExtras & { materialToken?: string };
    assert.ok(typeof extras.materialToken === "string" && extras.materialToken.startsWith("mat."), `${mat.getName()}: materialToken`);
    assert.ok((extras.lightMapExposure ?? 0) > 0, `${mat.getName()}: lightMapExposure`);
  }
});
