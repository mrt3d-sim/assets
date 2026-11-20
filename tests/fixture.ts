import { cpSync, existsSync, mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { PNG } from "pngjs";
import { Document } from "@gltf-transform/core";
import { EXTMeshGPUInstancing, EXTMeshoptCompression, KHRTextureBasisu } from "@gltf-transform/extensions";
import { createIO } from "../scripts/lib/gltf.ts";
import { loadSourced } from "../scripts/lib/sourced.ts";

const root = join(import.meta.dirname, "..");
const SIZES = (loadSourced(join(root, "config/budget.yaml")).plain as { props: Record<string, { size: number[] }> }).props;
const PROPS = Object.keys(SIZES);

export const SIGN_WIDTH_M = 2;

async function glb(nodes: string[], extras: Record<string, unknown> = {}, texWidth = 0, size?: number[], rootExtras?: Record<string, unknown>): Promise<Uint8Array> {
  const doc = new Document();
  doc.createExtension(EXTMeshoptCompression).setRequired(true).setEncoderOptions({ method: EXTMeshoptCompression.EncoderMethod.QUANTIZE });
  doc.createExtension(KHRTextureBasisu).setRequired(true);
  doc.createExtension(EXTMeshGPUInstancing);
  const scene = doc.createScene();
  const buffer = doc.createBuffer();
  // Props: one triangle whose bounds are the budget size, base on y = 0, centred on X/Z.
  const [x, y, z] = size ?? [];
  const tri = size ? [-x! / 2, 0, -z! / 2, x! / 2, 0, z! / 2, 0, y!, 0] : [0, 0, 0, 1, 0, 0, 0, 1, 0];
  const pos = doc.createAccessor().setType("VEC3").setArray(new Float32Array(tri)).setBuffer(buffer);
  if (rootExtras) doc.getRoot().setExtras(rootExtras);
  const prim = doc.createPrimitive().setAttribute("POSITION", pos);
  if (texWidth > 0) {
    const tex = doc.createTexture("t").setMimeType("image/png").setImage(png(texWidth, 4));
    prim.setMaterial(doc.createMaterial("mat").setBaseColorTexture(tex));
  }
  const mesh = doc.createMesh("m").addPrimitive(prim);
  for (const n of nodes) scene.addChild(doc.createNode(n).setMesh(mesh).setExtras(extras));
  return (await createIO()).writeBinary(doc);
}

function png(w: number, h: number): Uint8Array {
  const out = new PNG({ width: w, height: h });
  out.data.fill(255);
  return new Uint8Array(PNG.sync.write(out));
}

export async function propGlb(size: number[], rootExtras?: Record<string, unknown>): Promise<Uint8Array> {
  return glb(["p"], {}, 0, size, rootExtras);
}

export async function fixtureDist(signTexWidth = 600): Promise<string> {
  const dir = mkdtempSync(join(tmpdir(), "manifest-"));
  mkdirSync(join(dir, "props"));
  writeFileSync(join(dir, "shell.glb"), await glb(["ESC-C1", "GATE-1", "SHELL-floor", "SHELL-baffle-0001"]));
  writeFileSync(join(dir, "signage.glb"), await glb(["SIGN-a"], { pxPerMetre: 300, widthM: SIGN_WIDTH_M }, signTexWidth));
  for (const id of PROPS) for (let l = 0; l < 3; l++) writeFileSync(join(dir, `props/${id}.lod${l}.glb`), await propGlb(SIZES[id]?.size ?? [1, 1, 1]));
  const none = { mode: "none", error: null, target: null, reached: null };
  const log = Object.fromEntries(["shell.glb", "signage.glb", ...PROPS.flatMap((id) => [0, 1, 2].map((l) => `props/${id}.lod${l}.glb`))].map((p) => [p, none]));
  writeFileSync(join(dir, "simplify.json"), `${JSON.stringify(log, null, 2)}\n`);
  // Tripo3D props (committed raw/props/<id>.glb) carry a uniform scale; the fixture boxes are budget-sized.
  const tripo = PROPS.filter((id) => existsSync(join(root, "raw/props", `${id}.glb`)));
  writeFileSync(join(dir, "scale.json"), `${JSON.stringify(Object.fromEntries(tripo.map((id) => [id, 1])), null, 2)}\n`);
  cpSync(join(root, "dist/splash.lottie"), join(dir, "splash.lottie"));
  return dir;
}


export async function emptyGlb(): Promise<Uint8Array> {
  return glb(["other"]);
}
