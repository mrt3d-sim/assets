import { cpSync, mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Document } from "@gltf-transform/core";
import { EXTMeshGPUInstancing, EXTMeshoptCompression, KHRTextureBasisu } from "@gltf-transform/extensions";
import { createIO } from "../scripts/lib/gltf.ts";
import { loadSourced } from "../scripts/lib/sourced.ts";

const root = join(import.meta.dirname, "..");
const PROPS = Object.keys((loadSourced(join(root, "config/budget.yaml")).plain as { props: object }).props);

async function glb(nodes: string[], extras: Record<string, unknown> = {}): Promise<Uint8Array> {
  const doc = new Document();
  doc.createExtension(EXTMeshoptCompression).setRequired(true).setEncoderOptions({ method: EXTMeshoptCompression.EncoderMethod.QUANTIZE });
  doc.createExtension(KHRTextureBasisu).setRequired(true);
  doc.createExtension(EXTMeshGPUInstancing);
  const scene = doc.createScene();
  const buffer = doc.createBuffer();
  const pos = doc.createAccessor().setType("VEC3").setArray(new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0])).setBuffer(buffer);
  const prim = doc.createPrimitive().setAttribute("POSITION", pos);
  const mesh = doc.createMesh("m").addPrimitive(prim);
  for (const n of nodes) scene.addChild(doc.createNode(n).setMesh(mesh).setExtras(extras));
  return (await createIO()).writeBinary(doc);
}

export async function fixtureDist(): Promise<string> {
  const dir = mkdtempSync(join(tmpdir(), "manifest-"));
  mkdirSync(join(dir, "props"));
  writeFileSync(join(dir, "shell.glb"), await glb(["ESC-C1", "GATE-1", "SHELL-floor", "SHELL-baffle-0001"]));
  writeFileSync(join(dir, "signage.glb"), await glb(["SIGN-a"], { pxPerMetre: 300 }));
  for (const id of PROPS) for (let l = 0; l < 3; l++) writeFileSync(join(dir, `props/${id}.lod${l}.glb`), await glb(["p"]));
  cpSync(join(root, "dist/splash.lottie"), join(dir, "splash.lottie"));
  return dir;
}

