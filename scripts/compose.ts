// Composite props (README "Ratangga cars"): joins the Blender body part with a nose into one prop glb.
// Usage: node scripts/compose.ts <scripted-dir>   reads <dir>/parts/<part>.glb, writes <dir>/<id>.glb; the same for the levels
// that Blender draws itself (<part>.lod1.glb, <part>.lod2.glb)
//
// ratangga-head = scripted body (params/props.yaml, scripts/blender/ratangga.py) + nose. The nose is the Tripo3D
// raw output raw/props/ratangga-head-nose.glb when params ask for it (`nose: tripo`) and it exists, else the
// scripted nose part. Either nose is fitted the same way: rotated so its rawFront faces +Z (Tripo3D only), then ONE
// uniform scale (least squares on the rear-face width and height against the body's joint cross-section, never
// per axis) and a translation (rear face on the body's joint face). The
// residual steps at the joint (width, height, roof line, mm) and the composed length must stay within
// config/budget.yaml nose_fit_tolerance_m and scale_tolerance, else the build fails. A Tripo3D nose's base-colour
// textures are repainted onto the scripted livery (repaintTexels).
//
// tvm: the viewer draws a small prop from its first mesh with one material, so the plain materials of the ticket machine become one
// (gltf-transform `palette`: small textures of colour, finish and light, and a UV that points at a field of them).
import { existsSync, mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { type Document, Logger, type Node, type vec4 } from "@gltf-transform/core";
import { join as joinPrimitives, mergeDocuments, palette, unpartition } from "@gltf-transform/functions";
import sharp from "sharp";
import { countTriangles, createIO } from "./lib/gltf.ts";
import { COMPOSITES, type NoseSource, loadScriptedProps, noseSource, propParams } from "./lib/scripted.ts";
import { loadSourced } from "./lib/sourced.ts";
import { FRONT_TO_POS_Z } from "./optimize.ts";
import { type RawFront, loadPropConfig } from "./tripo/estimate.ts";

export type V3 = [number, number, number];
type RGB = [number, number, number];

const root = join(import.meta.dirname, "..");

function rotate(q: vec4, [x, y, z]: V3): V3 {
  const [qx, qy, qz, qw] = q;
  const tx = 2 * (qy * z - qz * y);
  const ty = 2 * (qz * x - qx * z);
  const tz = 2 * (qx * y - qy * x);
  return [x + qw * tx + (qy * tz - qz * ty), y + qw * ty + (qz * tx - qx * tz), z + qw * tz + (qx * ty - qy * tx)];
}

// Every mesh vertex in scene (world) coordinates, rotated so rawFront faces +Z when given.
export function worldVertices(doc: Document, rawFront: RawFront | null = null): V3[] {
  const out: V3[] = [];
  const q = rawFront ? FRONT_TO_POS_Z[rawFront] : null;
  for (const node of doc.getRoot().listNodes()) {
    const mesh = node.getMesh();
    if (!mesh) continue;
    const m = node.getWorldMatrix();
    for (const prim of mesh.listPrimitives()) {
      const pos = prim.getAttribute("POSITION");
      const v = [0, 0, 0];
      for (let i = 0; i < (pos?.getCount() ?? 0); i++) {
        pos?.getElement(i, v);
        const [x, y, z] = v as V3;
        const w: V3 = [m[0] * x + m[4] * y + m[8] * z + m[12], m[1] * x + m[5] * y + m[9] * z + m[13], m[2] * x + m[6] * y + m[10] * z + m[14]];
        out.push(q ? rotate(q, w) : w);
      }
    }
  }
  return out;
}

export interface Section {
  xEnd: number;
  width: number;
  height: number;
  yMin: number;
  yMax: number;
  zCentre: number;
}

// Loops, not Math.min(...arr): spreading a large vertex array overflows the call stack (review M-1).
function minOf(vs: number[]): number {
  let m = Number.POSITIVE_INFINITY;
  for (const v of vs) if (v < m) m = v;
  return m;
}

function maxOf(vs: number[]): number {
  let m = Number.NEGATIVE_INFINITY;
  for (const v of vs) if (v > m) m = v;
  return m;
}

function slabOf(verts: V3[], end: "min" | "max", slab: number): { xEnd: number; near: V3[] } {
  const xs = verts.map((v) => v[0]);
  const xEnd = end === "min" ? minOf(xs) : maxOf(xs);
  return { xEnd, near: verts.filter((v) => Math.abs(v[0] - xEnd) <= slab) };
}

// Cross-section at one X end: the bounding box (Y, Z) of the vertices within `slab` of that end.
export function jointSection(verts: V3[], end: "min" | "max", slab: number): Section {
  const { xEnd, near } = slabOf(verts, end, slab);
  const ys = near.map((v) => v[1]);
  const zs = near.map((v) => v[2]);
  const [yMin, yMax, zMin, zMax] = [minOf(ys), maxOf(ys), minOf(zs), maxOf(zs)];
  return { xEnd, width: zMax - zMin, height: yMax - yMin, yMin, yMax, zCentre: (zMin + zMax) / 2 };
}

type P2 = [number, number];

// Convex hull (Andrew's monotone chain) of the cross-section folded about its centre line: points (|z - zc|, y),
// plus the centre line itself. Its outer edge is the half-width profile of the joint face.
export function foldedHull(points: V3[], zCentre: number): P2[] {
  const pts: P2[] = points.map((v) => [Math.abs(v[2] - zCentre), v[1]]);
  const ys = pts.map((p) => p[1]);
  pts.push([0, minOf(ys)], [0, maxOf(ys)]);
  pts.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const cross = (o: P2, a: P2, b: P2): number => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const chain = (list: P2[]): P2[] => {
    const out: P2[] = [];
    for (const p of list) {
      while (out.length >= 2 && cross(out[out.length - 2]!, out[out.length - 1]!, p) <= 0) out.pop();
      out.push(p);
    }
    out.pop();
    return out;
  };
  return [...chain(pts), ...chain([...pts].reverse())];
}

// Half-width of a folded hull at height y (0 outside its height range).
export function halfWidthAt(hull: P2[], y: number): number {
  let best = 0;
  for (let i = 0; i < hull.length; i++) {
    const [a, b] = [hull[i]!, hull[(i + 1) % hull.length]!];
    const [lo, hi] = a[1] <= b[1] ? [a, b] : [b, a];
    if (y < lo[1] - 1e-9 || y > hi[1] + 1e-9) continue;
    const z = hi[1] - lo[1] < 1e-12 ? Math.max(a[0], b[0]) : lo[0] + ((y - lo[1]) / (hi[1] - lo[1])) * (hi[0] - lo[0]);
    if (z > best) best = z;
  }
  return best;
}

export interface FitOptions {
  id: string;
  carSize: V3;
  noseSize: V3;
  jointSlabRatio: number;
  tolerance: number;
  lengthTolerance: number;
  // Heights (car frame, m) where the roof curve's half-width is compared (params roof_probe_heights).
  roofProbes: number[];
}

export interface NoseFit {
  scale: number;
  translation: V3;
  residualMm: { width: number; height: number; crown: number; roof: number };
  roofProbesMm: { y: number; mm: number }[];
  length: number;
  issues: string[];
}

const mm = (m: number): number => Math.round(m * 10000) / 10 + 0;

// Uniform scale s minimising (s W_n - W_b)^2 + (s H_n - H_b)^2 over the rear-face width W and height H; the
// translation puts the nose's rear face on the body's joint face: same plane, same lower edge, same Z centre. Residuals (mm): width and height of the scaled rear face minus the
// body's; crown = the step in the roof line at the joint (nose rear-face top minus body joint top); roof = the
// worst half-width difference of the roof curve at the probe heights (eave, mid-roof, near the crown), both
// joint faces folded about their centre line (review I-1). `nose` vertices are already oriented (tip +X,
// right-hand side +Z).
export function fitNose(body: V3[], nose: V3[], o: FitOptions): NoseFit {
  const bodySlab = slabOf(body, "max", o.jointSlabRatio * o.noseSize[0]);
  const b = jointSection(body, "max", o.jointSlabRatio * o.noseSize[0]);
  const xs = nose.map((v) => v[0]);
  const [nx0, nx1] = [minOf(xs), maxOf(xs)];
  const noseSlab = slabOf(nose, "min", o.jointSlabRatio * (nx1 - nx0));
  const n = jointSection(nose, "min", o.jointSlabRatio * (nx1 - nx0));
  const s = (n.width * b.width + n.height * b.height) / (n.width ** 2 + n.height ** 2);
  const t: V3 = [b.xEnd - s * nx0, b.yMin - s * n.yMin, b.zCentre - s * n.zCentre];
  const bodyHull = foldedHull(bodySlab.near, b.zCentre);
  const placed = noseSlab.near.map((v): V3 => [s * v[0] + t[0], s * v[1] + t[1], s * v[2] + t[2]]);
  const noseHull = foldedHull(placed, b.zCentre);
  const roofProbesMm = o.roofProbes.map((y) => ({ y, mm: mm(halfWidthAt(noseHull, y) - halfWidthAt(bodyHull, y)) }));
  const roof = roofProbesMm.reduce((w, p) => (Math.abs(p.mm) > Math.abs(w) ? p.mm : w), 0);
  const residualMm = { width: mm(s * n.width - b.width), height: mm(s * n.height - b.height), crown: mm(s * n.yMax + t[1] - b.yMax), roof };
  const bodyX0 = minOf(body.map((v) => v[0]));
  const length = s * nx1 + t[0] - bodyX0;
  const issues: string[] = [];
  const tol = mm(o.tolerance);
  for (const [k, r] of Object.entries(residualMm)) if (Math.abs(r) > tol) issues.push(`nose ${k} residual ${r > 0 ? "+" : ""}${r.toFixed(1)} mm exceeds ±${tol} mm (nose_fit_tolerance_m)`);
  const want = o.carSize[0];
  if (Math.abs(length - want) > o.lengthTolerance * want) issues.push(`composed length ${length.toFixed(3)} m differs from ${want} m by more than ±${o.lengthTolerance * 100}% (scale_tolerance)`);
  return { scale: s, translation: t, residualMm, roofProbesMm, length, issues };
}

// Repaint thresholds (params/props.yaml ratangga-head.repaint) and target colours (sRGB 0..255).
export interface Repaint {
  dark_max: number;
  bright_min: number;
  neutral_saturation_max: number;
  blue_hue_min: number;
  blue_hue_max: number;
  navy_lightness_max: number;
  stripe: RGB;
  navy: RGB;
  body: RGB;
}

type Kind = "kept" | "neutral" | "stripe" | "navy";

function classify(r: number, g: number, b: number, rp: Repaint): { kind: Kind; l: number } {
  const [R, G, B] = [r / 255, g / 255, b / 255];
  const max = Math.max(R, G, B);
  const min = Math.min(R, G, B);
  const l = (max + min) / 2;
  if (l < rp.dark_max || l > rp.bright_min) return { kind: "kept", l };
  const d = max - min;
  const s = d === 0 ? 0 : d / (1 - Math.abs(2 * l - 1));
  if (s < rp.neutral_saturation_max) return { kind: "neutral", l };
  const h = d === 0 ? 0 : max === R ? 60 * (((G - B) / d + 6) % 6) : max === G ? 60 * ((B - R) / d + 2) : 60 * ((R - G) / d + 4);
  if (h < rp.blue_hue_min || h > rp.blue_hue_max) return { kind: "kept", l };
  return { kind: l <= rp.navy_lightness_max ? "navy" : "stripe", l };
}

// Palette mapping in place on RGBA texels (alpha untouched), two passes, deterministic:
// - dark (windscreen, black cab, shadows) and bright (headlights, highlights) texels and non-blue hues (the red
//   destination display) keep their colour, so glazing and lights stay readable;
// - low-saturation mid tones (silver flanks) are multiplied per channel so their mean becomes the body colour;
// - blue texels become the livery navy (dark) or stripe colour, scaled by their lightness over the class mean so
//   shading and texture detail survive.
export function repaintTexels(data: Uint8Array, rp: Repaint): Record<Kind, number> {
  const count = data.length / 4;
  const kinds = new Array<Kind>(count);
  const light = new Float64Array(count);
  const stats: Record<Kind, number> = { kept: 0, neutral: 0, stripe: 0, navy: 0 };
  const neutralSum = [0, 0, 0];
  const lightSum = { stripe: 0, navy: 0 };
  for (let i = 0; i < count; i++) {
    const [r, g, b] = [data[i * 4]!, data[i * 4 + 1]!, data[i * 4 + 2]!];
    const { kind, l } = classify(r, g, b, rp);
    kinds[i] = kind;
    light[i] = l;
    stats[kind]++;
    if (kind === "neutral") [r, g, b].forEach((c, k) => (neutralSum[k]! += c));
    if (kind === "stripe" || kind === "navy") lightSum[kind] += l;
  }
  const gain = rp.body.map((c, k) => (neutralSum[k]! > 0 ? (c * stats.neutral) / neutralSum[k]! : 1));
  const clamp = (v: number): number => Math.min(255, Math.max(0, Math.round(v)));
  for (let i = 0; i < count; i++) {
    const kind = kinds[i]!;
    if (kind === "kept") continue;
    for (let k = 0; k < 3; k++) {
      const c = data[i * 4 + k]!;
      if (kind === "neutral") data[i * 4 + k] = clamp(c * gain[k]!);
      else data[i * 4 + k] = clamp(rp[kind][k]! * (light[i]! / (lightSum[kind] / stats[kind])));
    }
  }
  return stats;
}

async function repaintDoc(doc: Document, rp: Repaint): Promise<Record<Kind, number>> {
  const total: Record<Kind, number> = { kept: 0, neutral: 0, stripe: 0, navy: 0 };
  const textures = new Set(doc.getRoot().listMaterials().flatMap((m) => (m.getBaseColorTexture() ? [m.getBaseColorTexture()!] : [])));
  for (const texture of textures) {
    const image = texture.getImage();
    if (!image) throw new Error(`repaint: texture ${texture.getName()} has no image`);
    const { data, info } = await sharp(image).ensureAlpha().raw().toBuffer({ resolveWithObject: true });
    const px = new Uint8Array(data);
    const stats = repaintTexels(px, rp);
    for (const k of Object.keys(total) as Kind[]) total[k] += stats[k];
    const png = await sharp(px, { raw: { width: info.width, height: info.height, channels: 4 } }).png({ compressionLevel: 9, adaptiveFiltering: false, palette: false }).toBuffer();
    texture.setImage(new Uint8Array(png)).setMimeType("image/png");
    if (texture.getURI()) texture.setURI(texture.getURI().replace(/\.(jpe?g|webp)$/i, ".png"));
  }
  return total;
}

export interface ComposeInput extends FitOptions {
  body: Document;
  nose: Document;
  source: NoseSource;
  rawFront: RawFront | null;
  noseFaces: number;
  repaint?: Repaint;
}

export interface Composed {
  doc: Document;
  fit: NoseFit;
  repaint: Record<Kind, number> | null;
}

// One root `<id>` with the body part's root `<id>-body` and the nose under `<id>-nose` (the scripted nose part's
// own root, or a new node wrapping the Tripo3D roots). The fit transform sits on the nose node (T * R * S, uniform
// S); node extras record the nose source, the uniform scale and the residuals.
export async function composeHead(input: ComposeInput): Promise<Composed> {
  const { id, body, nose } = input;
  const bodyId = `${id}-body`;
  const noseId = `${id}-nose`;
  const noseTris = countTriangles(nose);
  if (noseTris > input.noseFaces) throw new Error(`${id}: nose has ${noseTris} triangles > its triangle budget ${input.noseFaces} (config/budget.yaml parts.${noseId})`);
  const fit = fitNose(worldVertices(body), worldVertices(nose, input.rawFront), input);
  if (fit.issues.length > 0) throw new Error(`${id}: nose does not fit the body: ${fit.issues.join("; ")}`);
  const repaint = input.repaint ? await repaintDoc(nose, input.repaint) : null;

  const scene = body.getRoot().listScenes()[0];
  const bodyRoot = scene?.listChildren()[0];
  if (!scene || !bodyRoot || bodyRoot.getName() !== bodyId || scene.listChildren().length !== 1) throw new Error(`${id}: body part must have one scene root named ${bodyId}`);
  const map = mergeDocuments(body, nose);
  const noseScene = [...map.values()].find((p) => p.propertyType === "Scene") as ReturnType<Document["createScene"]> | undefined;
  if (!noseScene) throw new Error(`${id}: nose part has no scene`);
  const roots = noseScene.listChildren();
  let noseNode: Node;
  if (roots.length === 1 && roots[0]!.getName() === noseId && roots[0]!.getMesh() === null) {
    noseNode = roots[0]!;
    noseScene.removeChild(noseNode);
  } else {
    noseNode = body.createNode(noseId);
    for (const r of roots) {
      noseScene.removeChild(r);
      noseNode.addChild(r);
    }
  }
  const [t, ...rest] = [noseNode.getTranslation(), noseNode.getRotation(), noseNode.getScale()];
  if (!(t.every((v) => v === 0) && rest[0].every((v, i) => v === [0, 0, 0, 1][i]) && rest[1].every((v) => v === 1))) {
    throw new Error(`${id}: nose root ${noseId} must have an identity transform`);
  }
  noseNode
    .setTranslation(fit.translation)
    .setRotation(input.rawFront ? FRONT_TO_POS_Z[input.rawFront] : [0, 0, 0, 1])
    .setScale([fit.scale, fit.scale, fit.scale])
    .setExtras({ noseSource: input.source, uniformScale: +fit.scale.toFixed(6), residualMm: fit.residualMm });
  noseScene.dispose();

  const carRoot = body.createNode(id);
  scene.removeChild(bodyRoot);
  carRoot.addChild(bodyRoot);
  carRoot.addChild(noseNode);
  scene.addChild(carRoot);
  body.getRoot().setDefaultScene(scene);
  await body.transform(unpartition());
  return { doc: body, fit, repaint };
}

function hexRgb(hex: string): RGB {
  return [1, 3, 5].map((i) => Number.parseInt(hex.slice(i, i + 2), 16)) as RGB;
}

function linearToSrgb(c: number): number {
  return Math.round(255 * (c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055));
}

// The body colour the repaint targets is the body part's own `material_body` (DESIGN token) base colour.
function bodyColour(body: Document, token: string): RGB {
  const mat = body.getRoot().listMaterials().find((m) => m.getName() === token);
  if (!mat) throw new Error(`body part has no material ${token}`);
  return mat.getBaseColorFactor().slice(0, 3).map(linearToSrgb) as RGB;
}

export async function composeAll(base: string, dir: string): Promise<void> {
  const io = await createIO();
  const doc = loadScriptedProps(base);
  const budget = loadSourced(join(base, "config/budget.yaml")).plain as {
    props: Record<string, { size: V3 }>;
    parts: Record<string, { faces: number; size: V3 }>;
    nose_fit_tolerance_m: number;
    scale_tolerance: number;
  };
  for (const [id, parts] of Object.entries(COMPOSITES)) for (const level of ["", ".lod1", ".lod2"]) {
    const bodyPath = join(dir, "parts", `${parts.body}${level}.glb`);
    if (!doc.props[id] || (level && !existsSync(bodyPath))) continue;
    const p = propParams(doc, id);
    const source = noseSource(base, id);
    const body = await io.read(bodyPath);
    const nosePath = source === "tripo" ? join(base, "raw/props", `${parts.nose}.glb`) : join(dir, "parts", `${parts.nose}${level}.glb`);
    const nose = await io.read(nosePath);
    const livery = p.livery as Record<string, string>;
    const rp = p.repaint as Omit<Repaint, "stripe" | "navy" | "body">;
    const part = budget.parts[parts.nose];
    if (!part) throw new Error(`config/budget.yaml parts.${parts.nose} is missing`);
    const { doc: out, fit, repaint } = await composeHead({
      id,
      body,
      nose,
      source,
      rawFront: source === "tripo" ? loadPropConfig(base, parts.nose).orientation.rawFront : null,
      carSize: budget.props[id]!.size,
      noseSize: part.size,
      noseFaces: part.faces,
      jointSlabRatio: p.joint_slab_ratio as number,
      roofProbes: p.roof_probe_heights as number[],
      tolerance: budget.nose_fit_tolerance_m,
      lengthTolerance: budget.scale_tolerance,
      ...(source === "tripo" ? { repaint: { ...rp, stripe: hexRgb(livery.stripe!), navy: hexRgb(livery.cab_lower!), body: bodyColour(body, p.material_body as string) } } : {}),
    });
    const target = join(dir, `${id}${level}.glb`);
    mkdirSync(dirname(target), { recursive: true });
    writeFileSync(target, await io.writeBinary(out));
    const r = fit.residualMm;
    console.log(`${id}: ${source} nose ${nosePath}, uniform scale ${fit.scale.toFixed(6)}, residual width ${r.width} / height ${r.height} / crown ${r.crown} / roof ${r.roof} mm, length ${fit.length.toFixed(4)} m`);
    console.log(`${id}: roof curve half-width residual ${fit.roofProbesMm.map((q) => `${q.mm} mm at y ${q.y}`).join(", ")}`);
    if (repaint) console.log(`${id}: repaint texels kept ${repaint.kept}, neutral ${repaint.neutral}, stripe ${repaint.stripe}, navy ${repaint.navy}`);
    console.log(`compose: wrote ${target}`);
  }
  for (const level of ["", ".lod1", ".lod2"]) {
    const target = join(dir, `tvm${level}.glb`);
    if (!existsSync(target)) continue;
    const machine = await io.read(target);
    machine.setLogger(new Logger(Logger.Verbosity.WARN));
    await machine.transform(palette({ min: 2 }), joinPrimitives());
    // The materials that the extras name are gone.
    for (const node of machine.getRoot().listNodes()) node.setExtras({});
    writeFileSync(target, await io.writeBinary(machine));
    console.log(`compose: one material for ${target}`);
  }
}

if (import.meta.main) {
  const [dir] = process.argv.slice(2);
  if (!dir || !existsSync(join(dir, "parts"))) {
    console.error("usage: node scripts/compose.ts <scripted-dir>   (needs <dir>/parts from make scripted-props)");
    process.exit(2);
  }
  try {
    await composeAll(root, dir);
  } catch (err) {
    console.error(err instanceof Error ? err.message : err);
    process.exit(1);
  }
}
