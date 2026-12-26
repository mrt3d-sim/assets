// Deterministic texture edits for generated props (props/<id>.yaml texture_edits), applied by scripts/optimize.ts
// to the raw textures before KTX2 encoding. The raw GLB stays as generated; the manifest records `note`.
// And one edit of the shell's lightmap, lightHiddenFaces.
import type { Document, Texture, Transform, vec2, vec3 } from "@gltf-transform/core";
import sharp from "sharp";

export type Rect = [x: number, y: number, w: number, h: number];

// Paint out a mark: each texel line across the rect is linearly interpolated between the texels just
// outside it, along `axis` (v = image rows above and below, u = columns left and right).
export interface Fill {
  name: string;
  rect: Rect;
  axis: "u" | "v";
}

// Painted panels: inside the rects, metalness (B) at most metal_max and roughness (G) at least
// roughness_min, both 0..1 (glTF metallicRoughness texture).
export interface Panels {
  rects: Rect[];
  metal_max: number;
  roughness_min: number;
}

export interface TextureEdits {
  note: string;
  // Texel size of the raw textures the rects refer to.
  size: [number, number];
  fill?: Fill[];
  panels?: Panels;
}

const isInt = (v: unknown, min: number): boolean => Number.isInteger(v) && (v as number) >= min;

function rectIssues(r: unknown, [W, H]: [number, number], margin: { x: number; y: number }, label: string): string[] {
  if (!Array.isArray(r) || r.length !== 4 || !isInt(r[0], 0) || !isInt(r[1], 0) || !isInt(r[2], 1) || !isInt(r[3], 1)) return [`${label}: rect must be [x, y, w, h] integers, w and h >= 1`];
  const [x, y, w, h] = r as Rect;
  if (x < margin.x || y < margin.y || x + w > W - margin.x || y + h > H - margin.y) return [`${label}: rect ${JSON.stringify(r)} is outside the ${W}x${H} texture${margin.x || margin.y ? " (fill needs one texel line on each side)" : ""}`];
  return [];
}

export function validateTextureEdits(e: TextureEdits): string[] {
  const out: string[] = [];
  if (typeof e.note !== "string" || e.note.trim() === "") out.push("texture_edits.note must describe the edit (recorded in the manifest)");
  if (!Array.isArray(e.size) || e.size.length !== 2 || !e.size.every((v) => isInt(v, 1))) return [...out, "texture_edits.size must be [width, height] of the raw textures"];
  for (const f of e.fill ?? []) {
    if (typeof f.name !== "string" || f.name === "") out.push("texture_edits.fill: each entry needs a name");
    if (f.axis !== "u" && f.axis !== "v") out.push(`texture_edits.fill ${f.name}: axis must be u or v`);
    else out.push(...rectIssues(f.rect, e.size, { x: f.axis === "u" ? 1 : 0, y: f.axis === "v" ? 1 : 0 }, `texture_edits.fill ${f.name}`));
  }
  const p = e.panels;
  if (p) {
    for (const k of ["metal_max", "roughness_min"] as const) if (typeof p[k] !== "number" || p[k] < 0 || p[k] > 1) out.push(`texture_edits.panels.${k} must be 0..1`);
    if (!Array.isArray(p.rects) || p.rects.length === 0) out.push("texture_edits.panels.rects must list at least one rect");
    else p.rects.forEach((r, i) => out.push(...rectIssues(r, e.size, { x: 0, y: 0 }, `texture_edits.panels.rects[${i}]`)));
  }
  return out;
}

export function fillRect(d: Uint8Array, W: number, _H: number, f: Fill): void {
  const [x0, y0, w, h] = f.rect;
  const at = (x: number, y: number): number => (y * W + x) * 4;
  const [lines, span] = f.axis === "v" ? [w, h] : [h, w];
  for (let i = 0; i < lines; i++) {
    const a = f.axis === "v" ? at(x0 + i, y0 - 1) : at(x0 - 1, y0 + i);
    const b = f.axis === "v" ? at(x0 + i, y0 + h) : at(x0 + w, y0 + i);
    for (let j = 0; j < span; j++) {
      const t = (j + 1) / (span + 1);
      const p = f.axis === "v" ? at(x0 + i, y0 + j) : at(x0 + j, y0 + i);
      for (let c = 0; c < 4; c++) d[p + c] = Math.round((d[a + c] as number) * (1 - t) + (d[b + c] as number) * t);
    }
  }
}

export function clampPanels(d: Uint8Array, W: number, _H: number, p: Panels): void {
  const metal = Math.round(p.metal_max * 255);
  const rough = Math.round(p.roughness_min * 255);
  for (const [x0, y0, w, h] of p.rects) {
    for (let y = y0; y < y0 + h; y++) {
      for (let x = x0; x < x0 + w; x++) {
        const i = (y * W + x) * 4;
        d[i + 1] = Math.max(d[i + 1] as number, rough);
        d[i + 2] = Math.min(d[i + 2] as number, metal);
      }
    }
  }
}

function slots(doc: Document, t: Texture): string[] {
  return doc
    .getGraph()
    .listParentEdges(t)
    .filter((e) => e.getParent() !== doc.getRoot())
    .map((e) => e.getName());
}

// Fills apply to every map (a mark can be in colour, normal and roughness alike); panels only to the
// metallicRoughness map. Edited images are written as PNG (lossless) for the KTX2 stage.
export function applyTextureEdits(e: TextureEdits): Transform {
  return async (doc: Document): Promise<void> => {
    const [W, H] = e.size;
    for (const t of doc.getRoot().listTextures()) {
      const img = t.getImage();
      if (!img) throw new Error(`texture_edits: texture ${t.getName()} has no image`);
      const { data, info } = await sharp(img).ensureAlpha().raw().toBuffer({ resolveWithObject: true });
      if (info.width !== W || info.height !== H) throw new Error(`texture_edits: texture ${t.getName()} is ${info.width}x${info.height}, edits are for ${W}x${H}`);
      const d = new Uint8Array(data);
      for (const f of e.fill ?? []) fillRect(d, W, H, f);
      if (e.panels && slots(doc, t).includes("metallicRoughnessTexture")) clampPanels(d, W, H, e.panels);
      t.setImage(new Uint8Array(await sharp(d, { raw: { width: W, height: H, channels: 4 } }).png().toBuffer())).setMimeType("image/png");
    }
  };
}

// bake.py shrinks the faces that nobody should see to one square of a quarter texel. All of them are baked into it and the last one decides its
// light: that of the world if it looks out of the model, black if it lies against something solid. The floor views do show some of those faces: the
// outer edge of the slab, the outer sides of the track beds. These are the lights of the last bake in which each square was not black, for each
// unit of its exposure (12.8): of the concourse 26 December 2026, of the platform the 25th.
const HIDDEN_LIGHT = { "lightmap-concourse": [147 / 12.8, 150 / 12.8, 153 / 12.8], "lightmap-platform": [47 / 12.8, 48 / 12.8, 48 / 12.8] };
const HIDDEN_MARGIN = 4; // a card reads one texel beside the square, and that texel's block of 4 x 4 reaches at most 3 further

export function lightHiddenFaces(lightmap: keyof typeof HIDDEN_LIGHT): Transform {
  return async (doc: Document): Promise<void> => {
    const tex = doc.getRoot().listTextures().find((t) => t.getName() === lightmap);
    const img = tex?.getImage();
    if (!tex || !img) return;
    const { data, info } = await sharp(img).ensureAlpha().raw().toBuffer({ resolveWithObject: true });
    const d = new Uint8Array(data);
    const us: number[] = [];
    const vs: number[] = [];
    const exposure = Number(doc.getRoot().listMaterials().find((m) => m.getOcclusionTexture() === tex)?.getExtras().lightMapExposure);
    const light = [...HIDDEN_LIGHT[lightmap].map((v) => Math.round(v * exposure)), 255];
    for (const prim of doc.getRoot().listMeshes().flatMap((m) => m.listPrimitives())) {
      if (prim.getMaterial()?.getOcclusionTexture() !== tex) continue;
      const [pos, uv, idx] = [prim.getAttribute("POSITION")!, prim.getAttribute("TEXCOORD_1")!, prim.getIndices()!];
      for (let i = 0; i < idx.getCount(); i += 3) {
        const ids = [0, 1, 2].map((k) => idx.getScalar(i + k));
        const [a, b, c] = ids.map((j) => pos.getElement(j, [0, 0, 0])) as [vec3, vec3, vec3];
        const [ta, tb, tc] = ids.map((j) => uv.getElement(j, [0, 0])).map(([u, v]) => [u! * info.width, v! * info.height]) as [vec2, vec2, vec2];
        const [p, q] = [b.map((x, k) => x - a[k]!), c.map((x, k) => x - a[k]!)] as [vec3, vec3];
        const metres = Math.hypot(p[1] * q[2] - p[2] * q[1], p[2] * q[0] - p[0] * q[2], p[0] * q[1] - p[1] * q[0]) / 2;
        const texels = Math.abs((tb[0] - ta[0]) * (tc[1] - ta[1]) - (tc[0] - ta[0]) * (tb[1] - ta[1])) / 2;
        if (metres < 0.01 || texels > metres / 2) continue; // a face that is seen has 49 texels a square metre or more
        us.push(ta[0], tb[0], tc[0]);
        vs.push(ta[1], tb[1], tc[1]);
      }
    }
    if (us.length === 0) return;
    const [x0, x1, y0, y1] = [Math.min(...us), Math.max(...us), Math.min(...vs), Math.max(...vs)];
    if (x1 - x0 > 1 || y1 - y0 > 1) throw new Error(`${lightmap}: hidden faces in more than one place`);
    for (let y = Math.max(0, Math.floor(y0) - HIDDEN_MARGIN); y <= Math.min(info.height - 1, Math.floor(y1) + HIDDEN_MARGIN); y++) {
      for (let x = Math.max(0, Math.floor(x0) - HIDDEN_MARGIN); x <= Math.min(info.width - 1, Math.floor(x1) + HIDDEN_MARGIN); x++) d.set(light, (y * info.width + x) * 4);
    }
    tex.setImage(new Uint8Array(await sharp(d, { raw: { width: info.width, height: info.height, channels: 4 } }).png().toBuffer())).setMimeType("image/png");
  };
}
