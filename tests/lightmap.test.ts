import assert from "node:assert/strict";
import { existsSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { Document } from "@gltf-transform/core";
import { PNG } from "pngjs";
import { readGlb } from "../scripts/lib/gltf.ts";
import { attachLightmaps, keepLight, type LightMapExtras } from "../scripts/lightmap.ts";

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

/** `doc` as a dry run leaves it: no light. With a fence and a lamp, which have no place in a lightmap. */
function dry(fenceTo: number, lampTo = 1): Document {
  const d = doc(true);
  d.getRoot().listMaterials()[0]!.setExtras({ materialToken: "mat.floor" });
  for (const [name, material, x] of [["SHELL-glass", "mat.psd-glass", fenceTo], ["SHELL-led-strips", "mat.led-strip", lampTo]] as const) {
    const at = d.createAccessor().setType("VEC3").setArray(new Float32Array([0, 0, 0, x, 0, 0, 0, 1, 0])).setBuffer(d.getRoot().listBuffers()[0]!);
    d.getRoot().listScenes()[0]!.addChild(d.createNode(name).setMesh(d.createMesh(name).addPrimitive(d.createPrimitive().setAttribute("POSITION", at).setMaterial(d.createMaterial(material)))));
  }
  return d;
}

test("keepLight gives a shell with another fence the maps of the last bake, and asks for a bake when a lit mesh or a lamp has changed", () => {
  const last = dry(1);
  last.getRoot().listMaterials()[0]!.setExtras(doc(true).getRoot().listMaterials()[0]!.getExtras());
  attachLightmaps(last, pngDir());
  const [fresh, dir] = [dry(0.5), mkdtempSync(join(tmpdir(), "keep-light-"))];
  keepLight(last, fresh, dir);
  assert.deepEqual(attachLightmaps(fresh, dir), ["lightmap-platform"]);
  const [was, is] = [last, fresh].map((d) => d.getRoot().listMaterials()[0]!);
  assert.deepEqual(is!.getOcclusionTexture()!.getImage(), was!.getOcclusionTexture()!.getImage());
  assert.deepEqual(is!.getExtras(), was!.getExtras());

  const longer = dry(1);
  longer.getRoot().listMeshes()[0]!.listPrimitives()[0]!.getAttribute("TEXCOORD_1")!.setElement(1, [0.5, 0]);
  assert.throws(() => keepLight(last, longer, dir), /make shell.*SHELL-floor/);
  assert.throws(() => keepLight(last, dry(1, 2), dir), /make shell.*SHELL-led-strips/);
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
