import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { Document, NodeIO } from "@gltf-transform/core";
import { loadSigns, renderSign, type Sign } from "./render.ts";

const root = join(import.meta.dirname, "..", "..");

function quat(rotationDeg: number): [number, number, number, number] {
  const h = (rotationDeg * Math.PI) / 360;
  return [0, Math.sin(h), 0, Math.cos(h)];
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

  for (const sign of signs) {
    const r = renderSign(sign);
    writeFileSync(join(pngDir, `${sign.id}.png`), r.png);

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

    const texture = doc.createTexture(`tex.sign-${sign.id}`).setImage(r.png).setMimeType("image/png");
    const material = doc
      .createMaterial(`mat.sign-${sign.id}`)
      .setBaseColorTexture(texture)
      .setMetallicFactor(0)
      .setRoughnessFactor(0.4);
    const prim = doc
      .createPrimitive()
      .setAttribute("POSITION", position)
      .setAttribute("NORMAL", normal)
      .setAttribute("TEXCOORD_0", uv)
      .setIndices(indices)
      .setMaterial(material);
    const mesh = doc.createMesh(sign.id).addPrimitive(prim);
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
