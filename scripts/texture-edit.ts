// Deterministic texture edits for generated props (props/<id>.yaml texture_edits), applied by scripts/optimize.ts
// to the raw textures before KTX2 encoding. The raw GLB stays as generated; the manifest records `note`.
import type { Document, Texture, Transform } from "@gltf-transform/core";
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
