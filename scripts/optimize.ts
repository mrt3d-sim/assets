import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { basename, dirname, join, resolve } from "node:path";
import { type Document, getBounds, type vec3, Logger, type Mesh, type Node, Primitive, type Scene, type Texture, type Transform, type mat4, type vec4 } from "@gltf-transform/core";
import { EXTMeshGPUInstancing, KHRTextureBasisu } from "@gltf-transform/extensions";
import { cloneDocument, dedup, listTextureInfoByMaterial, meshopt, prune, simplify, weld } from "@gltf-transform/functions";
import { Ajv } from "ajv";
import { encodeToKTX2, NodeBasisEncoder } from "ktx2-encoder";
import { MeshoptEncoder, MeshoptSimplifier } from "meshoptimizer";
import sharp from "sharp";
import { countTriangles, createIO } from "./lib/gltf.ts";
import { uniformFit } from "./lib/fit.ts";
import { SETS, scriptedPropIds } from "./lib/scripted.ts";
import { loadSourced } from "./lib/sourced.ts";
import type { Orientation, RawFront } from "./tripo/estimate.ts";
import { JOINTS, writeBodyParts } from "./body-parts.ts";
import { type MeshEdits, moveUv, thickenX } from "./mesh-edit.ts";
import { type TextureEdits, applyTextureEdits, lightHiddenFaces } from "./texture-edit.ts";
import { loadPropSource } from "./tripo/studio.ts";

export type AssetClass = "shell" | "signage" | "prop";
type TextureMode = "uastc" | "etc1s";
type MaxSize = number | "keep";
type MapKind = "colour" | "normal" | "data";
/** Caps for the maps that are not colour, at every LOD. */
type MapMaxSize = Partial<Record<Exclude<MapKind, "colour">, number>>;

interface SharedGrid {
  step: number;
  match: string;
}

interface ClassConfig {
  dedup: boolean;
  weld: boolean;
  keepAttributes?: boolean;
  instance: { min: number; match: string } | false;
  simplify: { ratios: number[]; error: number; lodErrors?: number[]; budgetErrors?: number[]; permissiveLods?: number[]; scriptedPermissiveLods?: number[] };
  compress: "meshopt";
  meshoptLevel: "medium" | "high";
  positionBits: number;
  sharedGrid?: SharedGrid;
  textures: { format: "ktx2"; mode: TextureMode; dataMode?: TextureMode; maxSize: MaxSize | number[] };
}

export interface OptimizeConfig {
  normalMode: TextureMode;
  dataMode: TextureMode;
  classes: Record<AssetClass, ClassConfig>;
  propOverrides?: Record<string, { textures?: { maxSize?: number[]; mapMaxSize?: MapMaxSize; dataMode?: TextureMode }; simplify?: { ratios: number[] }; sharedGrid?: SharedGrid }>;
}

export type SimplifierMode = "none" | "standard" | "permissive";

// The simplification step that belongs to one LOD: LOD0 the face-budget fit (from the raw mesh), LOD1+
// their ratio step (from LOD0). mode/error: simplifier and ladder error of the kept candidate ("none"/null
// when the step removed no triangle). target/reached: the step's triangle target and the triangles it
// produced (null when the asset class has no simplification step).
export interface SimplifierRecord {
  mode: SimplifierMode;
  error: number | null;
  target: number | null;
  reached: number | null;
}

export interface OutputRow {
  path: string;
  triangles: number;
  bytes: number;
  simplifier: SimplifierRecord;
  scale: number | null;
}

export interface Ktx2Info {
  width: number;
  height: number;
  colorModel: number;
  transfer: number;
  supercompression: number;
}

export const KTX2_MODEL = { ETC1S: 163, UASTC: 166 } as const;
export const KTX2_TRANSFER = { LINEAR: 1, SRGB: 2 } as const;

const root = join(import.meta.dirname, "..");
const COLOUR_SLOTS = new Set(["baseColorTexture", "emissiveTexture", "specularColorTexture", "sheenColorTexture"]);
const NORMAL_SLOTS = new Set(["normalTexture", "clearcoatNormalTexture"]);
const DECODABLE = new Set(["image/png", "image/jpeg", "image/webp"]);

export function loadOptimizeConfig(path: string): OptimizeConfig {
  const { plain, issues } = loadSourced(path);
  if (issues.length > 0) throw new Error(`${path}: ${issues.join("; ")}`);
  const schema = JSON.parse(readFileSync(join(root, "schema/optimize.schema.json"), "utf8")) as object;
  const validate = new Ajv({ strict: true, strictRequired: false }).compile(schema);
  if (!validate(plain)) throw new Error(`${path}: ${new Ajv().errorsText(validate.errors)}`);
  const config = plain as OptimizeConfig;
  for (const [cls, c] of Object.entries(config.classes)) {
    const lods = c.simplify.ratios.length;
    if (Array.isArray(c.textures.maxSize) && c.textures.maxSize.length !== lods) {
      throw new Error(`${path}: classes.${cls}.textures.maxSize needs one size per LOD (${lods})`);
    }
  }
  for (const [id, o] of Object.entries(config.propOverrides ?? {})) {
    const lods = config.classes.prop.simplify.ratios.length;
    if (o.textures?.maxSize && o.textures.maxSize.length !== lods) throw new Error(`${path}: propOverrides.${id}.textures.maxSize needs one size per LOD (${lods})`);
    if (o.simplify && o.simplify.ratios.length !== lods) throw new Error(`${path}: propOverrides.${id}.simplify.ratios needs one ratio per LOD (${lods})`);
  }
  return config;
}

export function textureMaxSize(config: OptimizeConfig, cls: AssetClass, id: string, lod: number, map: MapKind = "colour"): MaxSize {
  const size = lodMaxSize(config, cls, id, lod);
  const cap = cls === "prop" && map !== "colour" ? config.propOverrides?.[id]?.textures?.mapMaxSize?.[map] : undefined;
  return cap === undefined ? size : size === "keep" ? cap : Math.min(size, cap);
}

function lodMaxSize(config: OptimizeConfig, cls: AssetClass, id: string, lod: number): MaxSize {
  const sizes = (cls === "prop" ? config.propOverrides?.[id]?.textures?.maxSize : undefined) ?? config.classes[cls].textures.maxSize;
  if (!Array.isArray(sizes)) return sizes;
  const size = sizes[lod];
  if (size === undefined) throw new Error(`${cls} ${id}: no texture maxSize for LOD ${lod}`);
  return size;
}

/** Mode of the maps that are neither colour nor normal: the prop's own, else the class's, else the global one. */
export function textureDataMode(config: OptimizeConfig, cls: AssetClass, id: string): TextureMode {
  return (cls === "prop" ? config.propOverrides?.[id]?.textures?.dataMode : undefined) ?? config.classes[cls].textures.dataMode ?? config.dataMode;
}

export function simplifyRatio(config: OptimizeConfig, cls: AssetClass, id: string, lod: number): number {
  const ratios = (cls === "prop" ? config.propOverrides?.[id]?.simplify?.ratios : undefined) ?? config.classes[cls].simplify.ratios;
  const ratio = ratios[lod];
  if (ratio === undefined) throw new Error(`${cls} ${id}: no simplify ratio for LOD ${lod}`);
  return ratio;
}

function propBudget(id: string): { faces: number; size: [number, number, number] } {
  const budget = loadSourced(join(root, "config/budget.yaml")).plain as { props: Record<string, { faces: number; size: [number, number, number] }> };
  const prop = budget.props[id];
  if (!prop?.faces) throw new Error(`no face budget for prop "${id}" in config/budget.yaml`);
  return prop;
}

const workDir = (): string => process.env.WORK || "work";

// Scripted props come from scripts/blender/props.py, a set from its own script with one file for each level; Tripo3D props from raw/props when
// generated, else their placeholder.
export function propSource(base: string, id: string, exists: (p: string) => boolean = existsSync, scripted: string[] = scriptedPropIds(base), lod = 0): string {
  if (scripted.includes(id)) return resolve(base, workDir(), "raw/scripted", SETS.includes(id) ? `${id}.lod${lod}.glb` : `${id}.glb`);
  const tripo = join(base, "raw/props", `${id}.glb`);
  return exists(tripo) ? tripo : resolve(base, workDir(), "raw/placeholders", `${id}.glb`);
}

// The raw file of one LOD: its own when Blender drew that level (props.py OWN_LEVELS), else that of LOD0 to be simplified.
export function levelSource(src: string, lod: number, exists: (p: string) => boolean = existsSync): string {
  const own = src.replace(/\.glb$/, `.lod${lod}.glb`);
  return lod > 0 && exists(own) ? own : src;
}

export function ktx2Info(buf: Uint8Array): Ktx2Info {
  const dv = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
  if (Buffer.from(buf.subarray(1, 7)).toString("latin1") !== "KTX 20") throw new Error("not a KTX2 file");
  const dfd = dv.getUint32(48, true);
  return {
    width: dv.getUint32(20, true),
    height: dv.getUint32(24, true),
    supercompression: dv.getUint32(44, true),
    colorModel: dv.getUint8(dfd + 12),
    transfer: dv.getUint8(dfd + 14),
  };
}

function snap4(x: number): number {
  return Math.max(4, Math.round(x / 4) * 4);
}

export function targetSize(w: number, h: number, maxSize: MaxSize): [number, number] {
  const scale = maxSize === "keep" ? 1 : Math.min(1, maxSize / Math.max(w, h));
  const cap = (v: number) => (maxSize === "keep" ? v : Math.min(v, maxSize));
  return [cap(snap4(w * scale)), cap(snap4(h * scale))];
}

interface Taps {
  index: Int32Array;
  weight: Float64Array;
  offset: Int32Array;
}

// Tent filter whose radius widens with the downscale factor (area-averaging when shrinking).
function taps(src: number, dst: number): Taps {
  const scale = src / dst;
  const radius = Math.max(1, scale);
  const index: number[] = [];
  const weight: number[] = [];
  const offset = new Int32Array(dst + 1);
  for (let i = 0; i < dst; i++) {
    const centre = (i + 0.5) * scale;
    const lo = Math.floor(centre - radius);
    const hi = Math.ceil(centre + radius);
    const start = index.length;
    let sum = 0;
    for (let j = lo; j <= hi; j++) {
      const w = Math.max(0, 1 - Math.abs((j + 0.5 - centre) / radius));
      if (w === 0) continue;
      index.push(Math.min(src - 1, Math.max(0, j)));
      weight.push(w);
      sum += w;
    }
    for (let k = start; k < weight.length; k++) weight[k] = (weight[k] as number) / sum;
    offset[i + 1] = index.length;
  }
  return { index: Int32Array.from(index), weight: Float64Array.from(weight), offset };
}

export function resizeRgba(data: Uint8Array, sw: number, sh: number, dw: number, dh: number): Uint8Array {
  if (sw === dw && sh === dh) return data;
  const tx = taps(sw, dw);
  const ty = taps(sh, dh);
  const mid = new Float64Array(dw * sh * 4);
  for (let y = 0; y < sh; y++) {
    for (let x = 0; x < dw; x++) {
      for (let c = 0; c < 4; c++) {
        let acc = 0;
        for (let k = tx.offset[x] as number; k < (tx.offset[x + 1] as number); k++) {
          acc += (data[(y * sw + (tx.index[k] as number)) * 4 + c] as number) * (tx.weight[k] as number);
        }
        mid[(y * dw + x) * 4 + c] = acc;
      }
    }
  }
  const out = new Uint8Array(dw * dh * 4);
  for (let y = 0; y < dh; y++) {
    for (let x = 0; x < dw; x++) {
      for (let c = 0; c < 4; c++) {
        let acc = 0;
        for (let k = ty.offset[y] as number; k < (ty.offset[y + 1] as number); k++) {
          acc += (mid[((ty.index[k] as number) * dw + x) * 4 + c] as number) * (ty.weight[k] as number);
        }
        out[(y * dw + x) * 4 + c] = Math.min(255, Math.max(0, Math.round(acc)));
      }
    }
  }
  return out;
}

async function decodeRgba(buf: Uint8Array): Promise<{ width: number; height: number; data: Uint8Array }> {
  const { data, info } = await sharp(buf).ensureAlpha().raw().toBuffer({ resolveWithObject: true });
  return { width: info.width, height: info.height, data: new Uint8Array(data) };
}

function textureSlots(doc: Document, texture: Texture): string[] {
  const rootProp = doc.getRoot();
  return doc
    .getGraph()
    .listParentEdges(texture)
    .filter((e) => e.getParent() !== rootProp)
    .map((e) => e.getName());
}

// The Basis wasm prints per-slice progress to stdout even with debug off; keep it for failures only.
async function quietly<T>(fn: () => Promise<T>): Promise<T> {
  const write = process.stdout.write;
  const captured: string[] = [];
  process.stdout.write = ((chunk: string | Uint8Array) => {
    captured.push(String(chunk));
    return true;
  }) as typeof process.stdout.write;
  try {
    return await fn();
  } catch (err) {
    process.stderr.write(captured.join(""));
    throw err;
  } finally {
    process.stdout.write = write;
  }
}

// The encoder makes the smaller sizes of a texture with a filter that sharpens. In a light map that left the ceiling beside a lamp far too
// dark, brown spots some 25 m from the eye. ktx2-encoder has no option for the filter, so means are asked of its encoder itself.
// shortcut: it still takes the light for sRGB, so the edge of a lamp is a little too bright from afar (some 1,700 texels of the second
// size by more than 10 of 255); setMipSRGB(false) needs light in the gaps between the sheets first, or their black darkens the edges: with the next light.
class LightmapEncoder extends NodeBasisEncoder {
  override async init(): ReturnType<NodeBasisEncoder["init"]> {
    const { BasisEncoder, initializeBasis } = await super.init();
    const withMeans = function () {
      const encoder = new BasisEncoder() as InstanceType<typeof BasisEncoder> & { setMipFilter(name: string): void };
      encoder.setMipFilter("box");
      return encoder;
    };
    return { BasisEncoder: withMeans as unknown as typeof BasisEncoder, initializeBasis };
  }
}
const lightmapEncoder = new LightmapEncoder();

function ktx2(textures: ClassConfig["textures"], maxSize: (map: MapKind) => MaxSize, normalMode: TextureMode, dataMode: TextureMode): Transform {
  if (textures.format !== "ktx2") throw new Error(`unsupported texture format ${String(textures.format)}`);
  return async (doc: Document): Promise<void> => {
    let encoded = 0;
    for (const texture of doc.getRoot().listTextures()) {
      if (texture.getMimeType() === "image/ktx2") continue;
      const label = texture.getName() || texture.getURI() || "texture";
      if (!DECODABLE.has(texture.getMimeType())) {
        throw new Error(`ktx2(${label}): unsupported source ${texture.getMimeType()}`);
      }
      const image = texture.getImage();
      if (!image) throw new Error(`ktx2(${label}): no image data`);
      const slots = textureSlots(doc, texture);
      const isNormal = slots.some((s) => NORMAL_SLOTS.has(s));
      const isColour = slots.length > 0 && slots.every((s) => COLOUR_SLOTS.has(s));
      const src = await decodeRgba(image);
      const [w, h] = targetSize(src.width, src.height, maxSize(isNormal ? "normal" : isColour ? "colour" : "data"));
      if (w % 4 !== 0 || h % 4 !== 0) throw new Error(`ktx2(${label}): ${w}x${h} not a multiple of 4`);
      const decoded = { width: w, height: h, data: resizeRgba(src.data, src.width, src.height, w, h) };

      const mode = isNormal ? normalMode : isColour ? textures.mode : dataMode;
      const encode = label.startsWith("lightmap-") ? lightmapEncoder.encode.bind(lightmapEncoder) : encodeToKTX2;
      const out = await quietly(() =>
        encode(image, {
          isUASTC: mode === "uastc",
          isKTX2File: true,
          generateMipmap: true,
          needSupercompression: true,
          isNormalMap: isNormal,
          isPerceptual: isColour,
          isSetKTX2SRGBTransferFunc: isColour,
          enableDebug: false,
          imageDecoder: async () => decoded,
        }),
      );
      const info = ktx2Info(out);
      if (info.width !== w || info.height !== h || info.width % 4 !== 0 || info.height % 4 !== 0) {
        throw new Error(`ktx2(${label}): encoded ${info.width}x${info.height}, expected ${w}x${h} (multiple of 4)`);
      }
      texture.setImage(out).setMimeType("image/ktx2");
      if (texture.getURI()) texture.setURI(texture.getURI().replace(/\.(png|jpe?g|webp)$/i, ".ktx2"));
      encoded++;
    }
    if (encoded > 0) doc.createExtension(KHRTextureBasisu).setRequired(true);
  };
}

function container(doc: Document, node: Node): Node | Scene | null {
  return node.getParentNode() ?? doc.getRoot().listScenes().find((s) => s.listChildren().includes(node)) ?? null;
}

function isIdentity(values: number[][], identity: number[]): boolean {
  return values.every((v) => v.every((x, i) => Math.abs(x - (identity[i] as number)) < 1e-9));
}

// Only nodes whose names match `match` are batched; each batch becomes a new child node
// `<mesh>-instances` of their shared parent, with the nodes' local transforms as instances.
function instanceMatching(min: number, match: RegExp): Transform {
  return async (doc: Document): Promise<void> => {
    const groups = new Map<string, { mesh: Mesh; parent: Node | Scene; nodes: Node[] }>();
    const ids = new Map<unknown, number>();
    const idOf = (o: unknown) => ids.get(o) ?? (ids.set(o, ids.size), ids.size - 1);
    for (const node of doc.getRoot().listNodes()) {
      const mesh = node.getMesh();
      if (!mesh || !match.test(node.getName())) continue;
      if (node.listChildren().length || node.getSkin() || node.getCamera() || node.listExtensions().length) continue;
      const parent = container(doc, node);
      if (!parent) continue;
      const key = `${idOf(mesh)}:${idOf(parent)}`;
      const g = groups.get(key) ?? { mesh, parent, nodes: [] };
      g.nodes.push(node);
      groups.set(key, g);
    }
    const buffer = doc.getRoot().listBuffers()[0] ?? doc.createBuffer();
    let ext: EXTMeshGPUInstancing | null = null;
    for (const { mesh, parent, nodes } of groups.values()) {
      if (nodes.length < min) continue;
      const t = nodes.map((n) => n.getTranslation() as number[]);
      const r = nodes.map((n) => n.getRotation() as number[]);
      const s = nodes.map((n) => n.getScale() as number[]);
      ext ??= doc.createExtension(EXTMeshGPUInstancing);
      const batch = ext.createInstancedMesh();
      const attr = (type: "VEC3" | "VEC4", rows: number[][]) =>
        doc.createAccessor().setType(type).setArray(new Float32Array(rows.flat())).setBuffer(buffer);
      if (!isIdentity(t, [0, 0, 0])) batch.setAttribute("TRANSLATION", attr("VEC3", t));
      if (!isIdentity(r, [0, 0, 0, 1])) batch.setAttribute("ROTATION", attr("VEC4", r));
      if (!isIdentity(s, [1, 1, 1])) batch.setAttribute("SCALE", attr("VEC3", s));
      if (batch.listAttributes().length === 0) batch.setAttribute("TRANSLATION", attr("VEC3", t));
      const batchNode = doc
        .createNode(`${mesh.getName() || "mesh"}-instances`)
        .setMesh(mesh)
        .setExtension("EXT_mesh_gpu_instancing", batch);
      parent.addChild(batchNode);
      for (const n of nodes) n.dispose();
    }
  };
}

export interface Simplified {
  doc: Document;
  error: number | null;
  triangles: number;
  mode: SimplifierMode;
  reached: boolean;
}

// LOD2 must have strictly fewer triangles than LOD1 above this LOD0 size; below it, LODs may repeat.
const STRICT_LOD_MIN = 500;

// gltf-transform passes only LockBorder to meshoptimizer; this wrapper adds Permissive, which lets
// collapses cross attribute seams (UV islands of textured AI meshes) that otherwise stall simplification.
// Spread keeps simplifyPoints/compactMesh, which gltf-transform calls for POINTS primitives.
const PermissiveSimplifier: typeof MeshoptSimplifier = {
  ...MeshoptSimplifier,
  simplify: (...args: Parameters<typeof MeshoptSimplifier.simplify>): ReturnType<typeof MeshoptSimplifier.simplify> => {
    const [indices, positions, stride, target, error, flags] = args;
    return MeshoptSimplifier.simplify(indices, positions, stride, target, error, [...(flags ?? []), "Permissive"]);
  },
};

// Every escalation step simplifies a fresh clone of `doc`, so errors never compound. With
// `permissive`, the error ladder is retried with PermissiveSimplifier only if the standard ladder misses
// and the mesh is above STRICT_LOD_MIN (low-poly placeholders keep their shapes). On a miss the
// candidate with the fewest triangles is kept; on a tie a later standard step wins (unchanged output
// for placeholders) and a permissive step only wins when strictly better.
export async function simplifyTo(doc: Document, target: number, errors: number[], permissive = false): Promise<Simplified> {
  const start = countTriangles(doc);
  if (start <= target) return { doc, error: null, triangles: start, mode: "none", reached: true };
  let best: Simplified | null = null;
  const ladders: [SimplifierMode, typeof MeshoptSimplifier][] = [["standard", MeshoptSimplifier]];
  if (permissive && start > STRICT_LOD_MIN) ladders.push(["permissive", PermissiveSimplifier]);
  for (const [mode, simplifier] of ladders) {
    for (const error of errors) {
      const candidate = cloneDocument(doc);
      candidate.setLogger(new Logger(Logger.Verbosity.WARN));
      await candidate.transform(simplify({ simplifier, ratio: target / start, error }));
      const triangles = countTriangles(candidate);
      const removed = triangles < start;
      const c: Simplified = { doc: candidate, error: removed ? error : null, triangles, mode: removed ? mode : "none", reached: triangles <= target };
      if (c.reached) return c;
      if (!best || triangles < best.triangles || (triangles === best.triangles && mode === "standard")) best = c;
    }
  }
  return best ?? { doc, error: null, triangles: start, mode: "none", reached: false };
}

export interface Step {
  step: Simplified;
  target: number;
}

export function lodRecord(lod: number, fit: Step | null, ratioStep: Step | null): SimplifierRecord {
  const own = lod === 0 ? fit : ratioStep;
  if (!own) return { mode: "none", error: null, target: null, reached: null };
  return { mode: own.step.mode, error: own.step.error, target: own.target, reached: own.step.triangles };
}

// Props expose one scene root named after the prop id (placeholders already do); Tripo3D outputs
// have a `tripo_node_<task>` root, so they are wrapped in an identity node named `id`.
function wrapInRootNode(doc: Document, id: string): void {
  const scenes = doc.getRoot().listScenes();
  if (scenes.length !== 1) throw new Error(`${id}: props must have exactly one scene, found ${scenes.length}`);
  for (const scene of scenes) {
    const roots = scene.listChildren();
    if (roots.length === 1 && roots[0]?.getName() === id) continue;
    const wrapper = doc.createNode(id);
    for (const n of roots) {
      scene.removeChild(n);
      wrapper.addChild(n);
    }
    scene.addChild(wrapper);
  }
}

// Rotation about +Y that turns the raw front axis to glTF +Z.
export const FRONT_TO_POS_Z: Record<RawFront, vec4> = {
  "+z": [0, 0, 0, 1],
  "-z": [0, 1, 0, 0],
  "+x": [0, -Math.SQRT1_2, 0, Math.SQRT1_2],
  "-x": [0, Math.SQRT1_2, 0, Math.SQRT1_2],
};
const AXIS = { x: 0, z: 2 } as const;

// Column-major 4x4 product a * b (glTF matrix layout).
function mul(a: number[], b: number[]): mat4 {
  const out = new Array<number>(16).fill(0);
  for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) for (let k = 0; k < 4; k++) out[c * 4 + r]! += a[k * 4 + r]! * b[c * 4 + k]!;
  return out as mat4;
}

// Pushes `parent`'s local transform into its children (child' = parent * child) and resets the parent
// to identity. gltf-transform's clearNodeTransform scales the parent translation by a scaled child's
// scale (Tripo3D roots carry a uniform scale), so the product is formed here.
// Children must be uniformly scaled: a Y rotation over a non-uniform scale would need shear, which the
// TRS decomposition in setMatrix drops.
function pushTransformDown(parent: Node): void {
  if (parent.getMesh()) throw new Error(`${parent.getName()}: prop root must not carry a mesh to orient`);
  for (const child of parent.listChildren()) {
    const [sx, sy, sz] = child.getScale();
    if (Math.abs(sx - sy) > 1e-6 * Math.abs(sx) || Math.abs(sx - sz) > 1e-6 * Math.abs(sx)) {
      throw new Error(`${parent.getName()}: child ${child.getName()} has non-uniform scale ${[sx, sy, sz].join(", ")}; cannot orient without shear`);
    }
  }
  const m = parent.getMatrix();
  for (const child of parent.listChildren()) child.setMatrix(mul(m, child.getMatrix()));
  parent.setTranslation([0, 0, 0]).setRotation([0, 0, 0, 1]).setScale([1, 1, 1]);
}

export interface Oriented {
  size: [number, number, number];
  scale: number | null;
}

// Prop placement convention (README): front faces +Z, base on y = 0, centred on X/Z, longest
// horizontal side along longAxis (default X). With `fitSize` (Tripo3D props), one uniform scale maps the
// longest side onto the budget's longest side after the rotation and before the floor/centre offset
// (scripts/lib/fit.ts). The root node `id` keeps an identity transform; rotation, scale and offset are
// pushed into its children.
// Base on y = 0, box centred on X/Z, pushed into the root node's children (README placement convention).
export function centreOnFloor(doc: Document, id: string): { min: vec3; max: vec3 } {
  const scene = doc.getRoot().listScenes()[0];
  const rootNode = scene?.listChildren()[0];
  if (!scene || !rootNode) throw new Error(`${id}: no root node to centre`);
  const { min, max } = getBounds(scene);
  rootNode.setTranslation([-(min[0] + max[0]) / 2, -min[1], -(min[2] + max[2]) / 2]);
  pushTransformDown(rootNode);
  return { min, max };
}

export function orientProp(doc: Document, id: string, o: Orientation, fitSize?: readonly number[]): Oriented {
  const scene = doc.getRoot().listScenes()[0];
  const rootNode = scene?.listChildren()[0];
  if (!scene || !rootNode) throw new Error(`${id}: no root node to orient`);
  pushTransformDown(rootNode);
  rootNode.setRotation(FRONT_TO_POS_Z[o.rawFront]);
  pushTransformDown(rootNode);
  let scale: number | null = null;
  if (fitSize) {
    const { min, max } = getBounds(scene);
    scale = uniformFit(id, [max[0] - min[0], max[1] - min[1], max[2] - min[2]], fitSize, Number.POSITIVE_INFINITY).scale;
    rootNode.setScale([scale, scale, scale]);
    pushTransformDown(rootNode);
  }
  const { min, max } = centreOnFloor(doc, id);
  const size: [number, number, number] = [max[0] - min[0], max[1] - min[1], max[2] - min[2]];
  const long = o.longAxis ?? "x";
  const other = long === "x" ? "z" : "x";
  if (size[AXIS[other]] > size[AXIS[long]] + 1e-6) {
    throw new Error(
      `${id}: after orientation (rawFront ${o.rawFront} -> +Z) the longest horizontal side runs along ${other.toUpperCase()} ` +
        `(${size.map((v) => v.toFixed(3)).join(" x ")} m), not ${long.toUpperCase()}; check props/${id}.yaml orientation`,
    );
  }
  return { size, scale };
}

function assertNamesSurvive(before: string[], after: Document, match: RegExp | null, label: string): void {
  const have = new Set(after.getRoot().listNodes().map((n) => n.getName()));
  const lost = before.filter((n) => n && !(match?.test(n) ?? false) && !have.has(n));
  if (lost.length > 0) throw new Error(`${label}: optimization dropped named nodes: ${lost.slice(0, 10).join(", ")}`);
}

// gltf-transform lays the grid of a mesh over its bounds. Two points give every matching mesh the same bounds, and so one grid of `step` metres
// whose lines lie at multiples of it. Returns how to take the points out again.
function shareGrid(doc: Document, { step, match }: SharedGrid): () => void {
  const nodes = doc.getRoot().listNodes().filter((n) => n.getMesh() && new RegExp(match).test(n.getName()));
  const bounds = nodes.map((n) => getBounds(n));
  const half = step * 32767;
  const ends = [0, 1, 2].map((k) => {
    const [low, high] = [Math.min(...bounds.map((b) => b.min[k]!)), Math.max(...bounds.map((b) => b.max[k]!))];
    if (high - low > 2 * half - 2 * step) {
      throw new Error(`sharedGrid: the matching parts together span ${(high - low).toFixed(1)} m along ${"xyz"[k]}, but 16 bits of ${step} m reach ${(2 * half).toFixed(1)} m; raise sharedGrid.step in config/optimize.yaml (0.01 reaches 655 m)`);
    }
    const middle = Math.round((low + high) / 2 / step) * step;
    return [middle - half, middle + half] as const;
  });
  const frames = nodes.map((n) => {
    if (n.getWorldMatrix().some((v, i) => v !== (i % 5 === 0 ? 1 : 0))) throw new Error(`sharedGrid: ${n.getName()} is not in world coordinates`);
    const position = doc.createAccessor().setType("VEC3").setArray(new Float32Array([0, 1].flatMap((end) => ends.map((e) => e[end]!)))).setBuffer(doc.getRoot().listBuffers()[0]!);
    const frame = doc.createPrimitive().setMode(Primitive.Mode.POINTS).setAttribute("POSITION", position);
    n.getMesh()!.addPrimitive(frame);
    return frame;
  });
  return () => {
    for (const frame of frames) {
      // By then they may all share one list of points.
      frame.getAttribute("POSITION")?.dispose();
      frame.dispose();
    }
  };
}

// The metre box projection (TEXCOORD_0) is for tiled finishes. Every other lightmapped part has it too, where it splits vertices and costs bytes
// before the first frame. It becomes zero and not nothing: without a TEXCOORD_0 the lightmap's TEXCOORD_1 would have to be renumbered.
const zeroUnreadMetres: Transform = (doc) => {
  for (const prim of doc.getRoot().listMeshes().flatMap((m) => m.listPrimitives())) {
    const [uv, material] = [prim.getAttribute("TEXCOORD_0"), prim.getMaterial()];
    if (!uv || (material && listTextureInfoByMaterial(material).some((info) => info.getTexCoord() === 0))) continue;
    prim.setAttribute("TEXCOORD_0", uv.clone().setArray(new Float32Array(uv.getCount() * 2)));
  }
};

export async function optimizeAsset(
  input: string,
  out: string,
  cls: AssetClass,
  lod: number,
  opts: { orientation?: Orientation; fit?: boolean; scripted?: boolean; textureEdits?: TextureEdits; meshEdits?: MeshEdits } = {},
): Promise<Omit<OutputRow, "path">> {
  const config = loadOptimizeConfig(join(root, "config/optimize.yaml"));
  const c = config.classes[cls];
  if (c.compress !== "meshopt") throw new Error(`${cls}: unsupported compress ${String(c.compress)}`);
  await Promise.all([MeshoptSimplifier.ready, MeshoptEncoder.ready]);

  const io = await createIO();
  let doc = await io.read(input);
  doc.setLogger(new Logger(Logger.Verbosity.WARN));
  const match = c.instance ? new RegExp(c.instance.match) : null;
  const names = doc.getRoot().listNodes().map((n) => n.getName());
  if (opts.textureEdits) await doc.transform(applyTextureEdits(opts.textureEdits));
  if (cls === "shell") await doc.transform(lightHiddenFaces("lightmap-concourse"), lightHiddenFaces("lightmap-platform"), zeroUnreadMetres);

  if (c.dedup) await doc.transform(dedup({ keepUniqueNames: true }));
  if (c.weld) await doc.transform(weld());
  if (c.instance && match) await doc.transform(instanceMatching(c.instance.min, match));

  const id = cls === "prop" ? basename(input).replace(/(\.lod\d)?\.glb$/, "") : cls;
  const ratio = /\.lod\d\.glb$/.test(input) ? 1 : simplifyRatio(config, cls, id, lod);
  let fit: Step | null = null;
  let ratioStep: Step | null = null;
  let scale: number | null = null;
  const describe = (s: Simplified): string => `${s.mode}${s.error === null ? "" : ` error ${s.error}`}`;
  if (cls === "prop") {
    wrapInRootNode(doc, id);
    const { faces, size: budgetSize } = propBudget(id);
    if (opts.fit && !opts.orientation) throw new Error(`${id}: uniform fit needs an orientation`);
    if (opts.orientation) {
      const o = orientProp(doc, id, opts.orientation, opts.fit ? budgetSize : undefined);
      scale = o.scale;
      const scaled = scale === null ? "" : `, uniform scale ${scale.toFixed(6)}`;
      if (lod === 0) console.log(`${id} orientation: rawFront ${opts.orientation.rawFront} -> +Z${scaled}, ${o.size.map((v) => v.toFixed(3)).join(" x ")} m (X x Y x Z), base y = 0`);
    }
    if (opts.meshEdits?.thicken_x) {
      const added = thickenX(doc, opts.meshEdits.thicken_x);
      if (added === 0) throw new Error(`${id}: mesh_edits.thicken_x matched no triangles`);
      if (lod === 0) console.log(`${id} mesh edit: thicken_x added ${added} triangles`);
    }
    const before = countTriangles(doc);
    const fitted = await simplifyTo(doc, faces, c.simplify.budgetErrors ?? [c.simplify.error]);
    if (fitted.triangles > faces) {
      throw new Error(`${input}: cannot reach face budget at error ${fitted.error}: ${fitted.triangles} > ${faces}`);
    }
    if (lod === 0) console.log(`${id} lod0: ${before} -> ${fitted.triangles} <= ${faces} faces (budget), ${describe(fitted)}`);
    fit = { step: fitted, target: faces };
    doc = fitted.doc;
    // The budget fit can trim an extremity (crowd-student's backpack: 2 mm), so re-centre on the fitted LOD0; every LOD
    // runs the same fit first, so all LODs share this offset.
    if (opts.orientation) centreOnFloor(doc, id);
    const joints = JOINTS[id];
    if (joints) writeBodyParts(doc, joints);
  }
  if (ratio < 1) {
    const errors = [c.simplify.error, ...(c.simplify.lodErrors ?? []).filter((e) => e > c.simplify.error)];
    const before = countTriangles(doc);
    const target = Math.floor(ratio * before);
    const permissiveLods = (opts.scripted ? c.simplify.scriptedPermissiveLods : c.simplify.permissiveLods) ?? [];
    const step = await simplifyTo(doc, target, errors, permissiveLods.includes(lod));
    console.log(`${id} lod${lod}: ${before} -> ${step.triangles} (target ${target}${step.reached ? "" : ", not reached, fewest kept"}), ${describe(step)}`);
    ratioStep = { step, target };
    doc = step.doc;
  }
  const record = lodRecord(lod, fit, ratioStep);
  for (const move of opts.meshEdits?.move_uv ?? []) {
    if (move.lods.includes(lod) && moveUv(doc, move) === 0) throw new Error(`${id} lod${lod}: mesh_edits.move_uv found no corner for ${JSON.stringify(move)}`);
  }

  await doc.transform(prune({ keepLeaves: true, keepExtras: true, keepSolidTextures: true, keepAttributes: c.keepAttributes ?? false }));
  await doc.transform(ktx2(c.textures, (map) => textureMaxSize(config, cls, id, lod, map), config.normalMode, textureDataMode(config, cls, id)));
  const grid = (cls === "prop" ? config.propOverrides?.[id]?.sharedGrid : undefined) ?? c.sharedGrid;
  const takeOut = grid ? shareGrid(doc, grid) : undefined;
  await doc.transform(meshopt({ encoder: MeshoptEncoder, level: c.meshoptLevel, quantizePosition: grid ? 16 : c.positionBits }));
  takeOut?.();
  assertNamesSurvive(names, doc, match, input);

  const triangles = countTriangles(doc);
  const bytes = await io.writeBinary(doc);
  mkdirSync(dirname(out), { recursive: true });
  writeFileSync(out, bytes);
  return { triangles, bytes: bytes.byteLength, simplifier: record, scale };
}

// LOD1 may stay at LOD0 (it never uses Permissive and keeps its best standard result); from LOD2 on,
// triangles must strictly decrease above STRICT_LOD_MIN, and never increase below it. Scripted props never
// use Permissive (scriptedPermissiveLods), so like small props they only must not increase.
export function assertLodsDecrease(id: string, tris: number[], scripted = false): void {
  const strict = !scripted && (tris[0] ?? 0) > STRICT_LOD_MIN;
  for (let i = 1; i < tris.length; i++) {
    const a = tris[i - 1] as number;
    const b = tris[i] as number;
    const strictHere = strict && i >= 2;
    if (strictHere ? !(a > b) : !(a >= b)) {
      throw new Error(`${id}: LOD${i} triangles must ${strictHere ? "strictly decrease" : "not increase"}: ${tris.join(", ")}`);
    }
  }
}

export async function buildAll(base: string, dist: string): Promise<OutputRow[]> {
  const config = loadOptimizeConfig(join(base, "config/optimize.yaml"));
  const budget = loadSourced(join(base, "config/budget.yaml")).plain as { props: Record<string, unknown> };
  const unknown = Object.keys(config.propOverrides ?? {}).filter((id) => !(id in budget.props));
  if (unknown.length > 0) throw new Error(`config/optimize.yaml propOverrides for unknown props: ${unknown.join(", ")}`);
  const rows: OutputRow[] = [];
  const run = async (input: string, path: string, cls: AssetClass, lod: number, orientation?: Orientation, scripted = false, textureEdits?: TextureEdits, meshEdits?: MeshEdits): Promise<OutputRow> => {
    if (!existsSync(input)) throw new Error(`missing raw input ${input}`);
    const row = { path, ...(await optimizeAsset(input, join(dist, path), cls, lod, { orientation, fit: orientation !== undefined, scripted, textureEdits, meshEdits })) };
    rows.push(row);
    return row;
  };
  await run(resolve(base, workDir(), "raw/shell.glb"), "shell.glb", "shell", 0);
  await run(resolve(base, workDir(), "raw/signage.glb"), "signage.glb", "signage", 0);
  // Every Tripo3D prop YAML must declare its orientation, even while the prop is still a placeholder.
  // Scripted props have no YAML.
  const scripted = scriptedPropIds(base);
  const sources = new Map(Object.keys(budget.props).filter((id) => !scripted.includes(id)).map((id) => [id, loadPropSource(base, id)]));
  for (const id of Object.keys(budget.props)) {
    const tris: number[] = [];
    const src = propSource(base, id, existsSync, scripted);
    // Scripted props and placeholders are built in the convention already; raw Tripo3D output is oriented and
    // uniformly scaled to its budget's longest side here.
    const raw = src === join(base, "raw/props", `${id}.glb`);
    const orientation = raw ? sources.get(id)?.orientation : undefined;
    if (raw && !orientation) throw new Error(`props/${id}.yaml needs orientation (front, rawFront) to optimize raw/props/${id}.glb`);
    for (let lod = 0; lod < config.classes.prop.simplify.ratios.length; lod++) {
      tris.push((await run(levelSource(propSource(base, id, existsSync, scripted, lod), lod), `props/${id}.lod${lod}.glb`, "prop", lod, orientation, scripted.includes(id), raw ? sources.get(id)?.textureEdits : undefined, raw ? sources.get(id)?.meshEdits : undefined)).triangles);
    }
    assertLodsDecrease(id, tris, scripted.includes(id));
  }
  // Per-output simplifier record, read into manifest.json by scripts/manifest.ts (kept out of the glbs so
  // unsimplified outputs stay byte-identical).
  writeFileSync(join(dist, "simplify.json"), `${JSON.stringify(Object.fromEntries(rows.map((r) => [r.path, r.simplifier])), null, 2)}\n`);
  // Uniform scale applied per Tripo3D prop (same for every LOD), read into manifest.json `uniformScale`.
  const scales = rows.filter((r) => r.scale !== null && r.path.endsWith(".lod0.glb")).map((r) => [basename(r.path, ".lod0.glb"), r.scale]);
  for (const [id, s] of scales) {
    const lods = rows.filter((r) => r.path.startsWith(`props/${id}.lod`));
    if (lods.some((r) => r.scale !== s)) throw new Error(`${id}: uniform scale differs between LODs (${lods.map((r) => r.scale).join(", ")})`);
  }
  writeFileSync(join(dist, "scale.json"), `${JSON.stringify(Object.fromEntries(scales), null, 2)}\n`);
  return rows;
}

function printTable(rows: OutputRow[]): void {
  const w = Math.max(...rows.map((r) => r.path.length), 4);
  const simp = (r: OutputRow) => `${r.simplifier.mode}${r.simplifier.error === null ? "" : ` ${r.simplifier.error}`}`;
  console.log(`${"path".padEnd(w)}  ${"triangles".padStart(10)}  ${"bytes".padStart(10)}  simplifier`);
  for (const r of rows) console.log(`${r.path.padEnd(w)}  ${String(r.triangles).padStart(10)}  ${String(r.bytes).padStart(10)}  ${simp(r)}`);
  const total = rows.reduce((s, r) => s + r.bytes, 0);
  console.log(`${"total".padEnd(w)}  ${"".padStart(10)}  ${String(total).padStart(10)}`);
}

if (import.meta.main) {
  const dist = process.env.DIST || "dist";
  try {
    printTable(await buildAll(root, dist));
  } catch (err) {
    console.error(err instanceof Error ? err.message : err);
    process.exit(1);
  }
}
