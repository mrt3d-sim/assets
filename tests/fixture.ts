import { cpSync, existsSync, mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { PNG } from "pngjs";
import { Document } from "@gltf-transform/core";
import { EXTMeshGPUInstancing, EXTMeshoptCompression, KHRTextureBasisu } from "@gltf-transform/extensions";
import { characterFile } from "../scripts/lib/character.ts";
import { createIO } from "../scripts/lib/gltf.ts";
import { COMPOSITES } from "../scripts/lib/scripted.ts";
import { loadSourced } from "../scripts/lib/sourced.ts";

const root = join(import.meta.dirname, "..");
const BUDGET = loadSourced(join(root, "config/budget.yaml")).plain as { props: Record<string, { size: number[] }>; parts: Record<string, { size: number[] }>; character_bytes: Record<string, number[]> };
const SIZES = BUDGET.props;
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

// Composite prop (ratangga-head): root `id` with `<id>-body` (budget length minus the nose module) and `<id>-nose`
// (with the extras scripts/compose.ts writes for the scripted nose), each one budget-high triangle pair.
// The body keeps the car's -X end and cross-section; `nose` = [length, height, width] of the nose module.
export async function compositeGlb(id: string, size: number[], nose: number[], extras: Record<string, unknown> = SCRIPTED_NOSE): Promise<Uint8Array> {
  const doc = new Document();
  doc.createExtension(EXTMeshoptCompression).setRequired(true).setEncoderOptions({ method: EXTMeshoptCompression.EncoderMethod.QUANTIZE });
  const buffer = doc.createBuffer();
  const [x, y, z] = size as [number, number, number];
  const [nl, ny, nz] = nose as [number, number, number];
  const part = (name: string, x0: number, x1: number, y = size[1]!, z = size[2]!) => {
    const tri = [x0, 0, -z / 2, x1, 0, z / 2, x0, y, 0, x1, y, 0, x0, 0, z / 2, x1, y, -z / 2];
    const pos = doc.createAccessor().setType("VEC3").setArray(new Float32Array(tri)).setBuffer(buffer);
    return doc.createNode(name).setMesh(doc.createMesh(name).addPrimitive(doc.createPrimitive().setAttribute("POSITION", pos)));
  };
  const joint = -x / 2 + (x - nl);
  const root = doc.createNode(id).addChild(part(`${id}-body`, -x / 2, joint, y, z)).addChild(part(`${id}-nose`, joint, joint + nl, ny, nz).setExtras(extras));
  doc.createScene().addChild(root);
  return (await createIO()).writeBinary(doc);
}

export const SCRIPTED_NOSE = { noseSource: "scripted", uniformScale: 1, residualMm: { width: 0, height: 0, crown: 0, roof: 0 } };

export async function propGlb(size: number[], rootExtras?: Record<string, unknown>): Promise<Uint8Array> {
  return glb(["p"], {}, 0, size, rootExtras);
}

/** One file of the character: every net is one triangle on a skeleton of two bones. */
export async function characterGlb(nets: { name: string; size: number; tops?: string[] }[]): Promise<Uint8Array> {
  const doc = new Document();
  const buffer = doc.createBuffer();
  const bones = ["root", "pelvis"].map((name) => doc.createNode(name));
  const skin = doc.createSkin();
  for (const bone of bones) skin.addJoint(bone);
  const scene = doc.createScene().addChild(bones[0]!.addChild(bones[1]!));
  const corners = doc.createAccessor().setType("VEC3").setArray(new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0])).setBuffer(buffer);
  for (const { name, ...notes } of nets) {
    const mesh = doc.createMesh(name).addPrimitive(doc.createPrimitive().setAttribute("POSITION", corners));
    scene.addChild(doc.createNode(name).setMesh(mesh).setSkin(skin).setExtras(notes));
  }
  return (await createIO()).writeBinary(doc);
}

/** The nets of a file of the character in the fixture: as in the real ones the first holds him and the T-shirt, each further one a top, the last none. */
function characterNets(id: string, level: number): { name: string; size: number; tops?: string[] }[] {
  const top = id.replace(/^oc-01-?/, "") || "tshirt";
  if (top === "clips") return [];
  return [0, 1, 2].slice(level).flatMap((size) => [...(top === "tshirt" ? [{ name: `head-${size}`, size }] : []), { name: `${top}-${size}`, size, tops: [top] }]);
}

export async function fixtureDist(signTexWidth = 600): Promise<string> {
  const dir = mkdtempSync(join(tmpdir(), "manifest-"));
  mkdirSync(join(dir, "props"));
  mkdirSync(join(dir, "characters"));
  for (const [id, limits] of Object.entries(BUDGET.character_bytes))
    for (const level of limits.keys()) writeFileSync(join(dir, characterFile(id, level)), await characterGlb(characterNets(id, level)));
  writeFileSync(join(dir, "shell.glb"), await glb(["ENT-A", "ESC-C1", "GATE-1", "LFT-3", "SHELL-floor", "SHELL-baffle-0001"]));
  writeFileSync(join(dir, "signage.glb"), await glb(["SIGN-a"], { pxPerMetre: 300, widthM: SIGN_WIDTH_M }, signTexWidth));
  for (const id of PROPS) {
    const nose = COMPOSITES[id]?.nose;
    for (let l = 0; l < 3; l++) {
      const size = SIZES[id]?.size ?? [1, 1, 1];
      writeFileSync(join(dir, `props/${id}.lod${l}.glb`), nose ? await compositeGlb(id, size, BUDGET.parts[nose]?.size ?? [1, 1, 1]) : await propGlb(size));
    }
  }
  const none = { mode: "none", error: null, target: null, reached: null };
  const log = Object.fromEntries(["shell.glb", "signage.glb", ...PROPS.flatMap((id) => [0, 1, 2].map((l) => `props/${id}.lod${l}.glb`))].map((p) => [p, none]));
  writeFileSync(join(dir, "simplify.json"), `${JSON.stringify(log, null, 2)}\n`);
  // Tripo3D props (committed raw/props/<id>.glb) carry a uniform scale; the fixture boxes are budget-sized.
  const tripo = PROPS.filter((id) => existsSync(join(root, "raw/props", `${id}.glb`)));
  writeFileSync(join(dir, "scale.json"), `${JSON.stringify(Object.fromEntries(tripo.map((id) => [id, 1])), null, 2)}\n`);
  for (const f of ["splash-light.lottie", "splash-dark.lottie"]) cpSync(join(root, "dist", f), join(dir, f));
  return dir;
}


export async function emptyGlb(): Promise<Uint8Array> {
  return glb(["other"]);
}
