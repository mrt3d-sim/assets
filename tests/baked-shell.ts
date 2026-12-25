import { Document } from "@gltf-transform/core";
import sharp from "sharp";

const N = 32;

// A lightmap of 32 x 32 texels: one visible face with light 50 in its corner, and faces of 50 m2 shrunk to a quarter texel at `spots` (in texels),
// black, as when the last of them to be baked lies against something solid.
export async function bakedShell(lightmap: string, spots: [number, number][] = [[20.6, 12.6]]): Promise<Document> {
  const doc = new Document();
  const buffer = doc.createBuffer();
  const texels = new Uint8Array(N * N * 4);
  for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) texels.set(x < 8 && y < 8 ? [50, 50, 50, 255] : [0, 0, 0, 255], (y * N + x) * 4);
  const image = new Uint8Array(await sharp(texels, { raw: { width: N, height: N, channels: 4 } }).png().toBuffer());
  const material = doc.createMaterial("mat.floor").setOcclusionTexture(doc.createTexture(lightmap).setMimeType("image/png").setImage(image)).setExtras({ lightMapExposure: 16 });
  material.getOcclusionTextureInfo()?.setTexCoord(1);
  const mesh = doc.createMesh("SHELL-floor");
  const face = (metres: number, [u, v]: [number, number], size: number): void => {
    const accessor = (type: "VEC2" | "VEC3", a: number[]) => doc.createAccessor().setType(type).setArray(new Float32Array(a)).setBuffer(buffer);
    mesh.addPrimitive(
      doc
        .createPrimitive()
        .setAttribute("POSITION", accessor("VEC3", [0, 0, 0, metres, 0, 0, 0, 0, metres]))
        .setAttribute("TEXCOORD_1", accessor("VEC2", [u, v, u + size, v, u, v + size].map((t) => t / N)))
        .setIndices(doc.createAccessor().setType("SCALAR").setArray(new Uint16Array([0, 1, 2])).setBuffer(buffer))
        .setMaterial(material),
    );
  };
  face(1, [0, 0], 8);
  for (const spot of spots) face(10, spot, 0.28);
  doc.createScene().addChild(doc.createNode("SHELL-floor").setMesh(mesh));
  return doc;
}
