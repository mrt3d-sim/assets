import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { Document, type Material, NodeIO } from "@gltf-transform/core";
import { loadSigns, renderBack, renderSign, type Sign } from "./render.ts";

const root = join(import.meta.dirname, "..", "..");

function quat(rotationDeg: number): [number, number, number, number] {
  const h = (rotationDeg * Math.PI) / 360;
  return [0, Math.sin(h), 0, Math.cos(h)];
}

// Matt on both sides: at 0.4, DESIGN's value for the other panels of mat.sign-panel, a hung sign mirrors a lamp and looks grey from the front.
const ROUGHNESS = 1;
// DESIGN 3D look: mat.sign-panel, the plain wayfinding sign backing.
const BACK = { name: "mat.sign-panel", colour: "#111721", metallic: 0, roughness: ROUGHNESS };

export function srgbToLinear(hex: string): [number, number, number] {
  const c = (i: number): number => {
    const v = parseInt(hex.slice(1 + 2 * i, 3 + 2 * i), 16) / 255;
    return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  };
  return [c(0), c(1), c(2)];
}

export async function buildSignage(signs: Sign[], glbPath: string, pngDir: string): Promise<void> {
  mkdirSync(dirname(glbPath), { recursive: true });
  mkdirSync(pngDir, { recursive: true });
  const doc = new Document();
  doc.getRoot().getAsset().generator = "mrt3d-sim assets signage";
  const buffer = doc.createBuffer("signage");
  const scene = doc.createScene("signage");
  const top = doc.createNode("SIGNAGE");
  scene.addChild(top);
  const backMaterial = doc
    .createMaterial(BACK.name)
    .setBaseColorFactor([...srgbToLinear(BACK.colour), 1])
    .setMetallicFactor(BACK.metallic)
    .setRoughnessFactor(BACK.roughness);
  const face = (name: string, png: Buffer): Material => {
    writeFileSync(join(pngDir, `${name}.png`), png);
    const texture = doc.createTexture(`tex.sign-${name}`).setImage(png).setMimeType("image/png");
    return doc.createMaterial(`mat.sign-${name}`).setBaseColorTexture(texture).setMetallicFactor(0).setRoughnessFactor(ROUGHNESS);
  };
  // Backs that look alike share one picture: the file comes before the first frame.
  const backs = new Map<string, Material>();

  for (const sign of signs) {
    const r = renderSign(sign);

    const w = sign.width_m / 2;
    const h = sign.height_m / 2;
    const position = doc
      .createAccessor(`${sign.id}-pos`, buffer)
      .setType("VEC3")
      .setArray(new Float32Array([-w, -h, 0, w, -h, 0, w, h, 0, -w, h, 0]));
    const normal = doc
      .createAccessor(`${sign.id}-nrm`, buffer)
      .setType("VEC3")
      .setArray(new Float32Array([0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1]));
    const uv = doc
      .createAccessor(`${sign.id}-uv`, buffer)
      .setType("VEC2")
      .setArray(new Float32Array([0, 1, 1, 1, 1, 0, 0, 0]));
    const indices = doc
      .createAccessor(`${sign.id}-idx`, buffer)
      .setType("SCALAR")
      .setArray(new Uint16Array([0, 1, 2, 0, 2, 3]));

    const material = face(sign.id, r.png);
    let behind = sign.both_sides ? material : backMaterial;
    if (sign.back) {
      const { svg, png } = renderBack(sign, sign.back);
      behind = backs.get(svg) ?? face(`${sign.id}-back`, png);
      backs.set(svg, behind);
    }
    const prim = doc
      .createPrimitive()
      .setAttribute("POSITION", position)
      .setAttribute("NORMAL", normal)
      .setAttribute("TEXCOORD_0", uv)
      .setIndices(indices)
      .setMaterial(material);
    // Single-sided front plus a reversed quad facing -Z, so the sign does not vanish from behind: the plain panel, or a face, its image the other way round.
    const back = doc
      .createPrimitive()
      .setAttribute("POSITION", position)
      .setAttribute("NORMAL", doc.createAccessor(`${sign.id}-nrm-back`, buffer).setType("VEC3").setArray(new Float32Array([0, 0, -1, 0, 0, -1, 0, 0, -1, 0, 0, -1])))
      .setIndices(doc.createAccessor(`${sign.id}-idx-back`, buffer).setType("SCALAR").setArray(new Uint16Array([0, 2, 1, 0, 3, 2])))
      .setMaterial(behind);
    if (behind !== backMaterial) back.setAttribute("TEXCOORD_0", doc.createAccessor(`${sign.id}-uv-back`, buffer).setType("VEC2").setArray(new Float32Array([1, 1, 0, 1, 0, 0, 1, 0])));
    const mesh = doc.createMesh(sign.id).addPrimitive(prim).addPrimitive(back);
    const node = doc
      .createNode(sign.id)
      .setMesh(mesh)
      .setTranslation(sign.position)
      .setRotation(quat(sign.rotation_deg))
      .setExtras({ pxPerMetre: r.pxPerMetre, widthM: sign.width_m, heightM: sign.height_m, kind: sign.kind });
    top.addChild(node);
  }

  writeFileSync(glbPath, await new NodeIO().writeBinary(doc));
}

if (import.meta.main) {
  const [params = join(root, "params/signage.yaml"), out = join(root, "work/raw/signage.glb"), pngDir = join(root, "work/raw/signage")] =
    process.argv.slice(2);
  await buildSignage(loadSigns(params), out, pngDir);
  console.log(`wrote ${out}`);
}
