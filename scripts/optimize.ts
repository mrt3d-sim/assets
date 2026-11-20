import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { basename, dirname, join, resolve } from "node:path";
import { type Document, Logger, type Mesh, type Node, type Scene, type Texture, type Transform } from "@gltf-transform/core";
import { EXTMeshGPUInstancing, KHRTextureBasisu } from "@gltf-transform/extensions";
import { cloneDocument, dedup, meshopt, prune, simplify, weld } from "@gltf-transform/functions";
import { Ajv } from "ajv";
import { encodeToKTX2 } from "ktx2-encoder";
import { MeshoptEncoder, MeshoptSimplifier } from "meshoptimizer";
import sharp from "sharp";
import { countTriangles, createIO } from "./lib/gltf.ts";
import { loadSourced } from "./lib/sourced.ts";

export type AssetClass = "shell" | "signage" | "prop";
type TextureMode = "uastc" | "etc1s";
type MaxSize = number | "keep";

interface ClassConfig {
  dedup: boolean;
  weld: boolean;
  keepAttributes?: boolean;
  instance: { min: number; match: string } | false;
  simplify: { ratios: number[]; error: number; lodErrors?: number[]; budgetErrors?: number[]; permissiveFallback?: boolean };
  compress: "meshopt";
  meshoptLevel: "medium" | "high";
  textures: { format: "ktx2"; mode: TextureMode; maxSize: MaxSize };
}

export interface OptimizeConfig {
  normalMode: TextureMode;
  dataMode: TextureMode;
  classes: Record<AssetClass, ClassConfig>;
}

export interface OutputRow {
  path: string;
  triangles: number;
  bytes: number;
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
  return plain as OptimizeConfig;
}

function faceBudget(id: string): number {
  const budget = loadSourced(join(root, "config/budget.yaml")).plain as { props: Record<string, { faces: number }> };
  const faces = budget.props[id]?.faces;
  if (!faces) throw new Error(`no face budget for prop "${id}" in config/budget.yaml`);
  return faces;
}

const workDir = (): string => process.env.WORK || "work";

export function propSource(base: string, id: string, exists: (p: string) => boolean = existsSync): string {
  const tripo = join(base, "raw/props", `${id}.glb`);
  return exists(tripo) ? tripo : resolve(base, workDir(), "raw/placeholders", `${id}.glb`);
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

function ktx2(textures: ClassConfig["textures"], normalMode: TextureMode, dataMode: TextureMode): Transform {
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
      const src = await decodeRgba(image);
      const [w, h] = targetSize(src.width, src.height, textures.maxSize);
      if (w % 4 !== 0 || h % 4 !== 0) throw new Error(`ktx2(${label}): ${w}x${h} not a multiple of 4`);
      const decoded = { width: w, height: h, data: resizeRgba(src.data, src.width, src.height, w, h) };

      const slots = textureSlots(doc, texture);
      const isNormal = slots.some((s) => NORMAL_SLOTS.has(s));
      const isColour = slots.length > 0 && slots.every((s) => COLOUR_SLOTS.has(s));
      const mode = isNormal ? normalMode : isColour ? textures.mode : dataMode;
      const out = await quietly(() =>
        encodeToKTX2(image, {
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

interface Simplified {
  doc: Document;
  error: number | null;
  triangles: number;
}

// LOD triangle counts must strictly decrease above this LOD0 size; below it, LODs may repeat.
const STRICT_LOD_MIN = 500;

// gltf-transform passes only LockBorder to meshoptimizer; this wrapper adds Permissive, which lets
// collapses cross attribute seams (UV islands of textured AI meshes) that otherwise stall simplification.
const PermissiveSimplifier = {
  ready: MeshoptSimplifier.ready,
  simplify: (...args: Parameters<typeof MeshoptSimplifier.simplify>): ReturnType<typeof MeshoptSimplifier.simplify> => {
    const [indices, positions, stride, target, error, flags] = args;
    return MeshoptSimplifier.simplify(indices, positions, stride, target, error, [...(flags ?? []), "Permissive"]);
  },
};

// Every escalation step simplifies a fresh clone of `doc`, so errors never compound. With
// `permissive`, the error ladder is retried with PermissiveSimplifier only if plain simplify fails and
// the mesh is above STRICT_LOD_MIN (low-poly placeholders keep their shapes).
export async function simplifyTo(doc: Document, target: number, errors: number[], permissive = false): Promise<Simplified> {
  const start = countTriangles(doc);
  if (start <= target) return { doc, error: null, triangles: start };
  let last: Simplified | null = null;
  const tryPermissive = permissive && start > STRICT_LOD_MIN;
  for (const simplifier of tryPermissive ? [MeshoptSimplifier, PermissiveSimplifier] : [MeshoptSimplifier]) {
    for (const error of errors) {
      const candidate = cloneDocument(doc);
      candidate.setLogger(new Logger(Logger.Verbosity.WARN));
      await candidate.transform(simplify({ simplifier, ratio: target / start, error }));
      last = { doc: candidate, error, triangles: countTriangles(candidate) };
      if (last.triangles <= target) return last;
    }
  }
  return last ?? { doc, error: null, triangles: start };
}

// Props expose one scene root named after the prop id (placeholders already do); Tripo3D outputs
// have a `tripo_node_<task>` root, so they are wrapped in an identity node named `id`.
function wrapInRootNode(doc: Document, id: string): void {
  for (const scene of doc.getRoot().listScenes()) {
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

function assertNamesSurvive(before: string[], after: Document, match: RegExp | null, label: string): void {
  const have = new Set(after.getRoot().listNodes().map((n) => n.getName()));
  const lost = before.filter((n) => n && !(match?.test(n) ?? false) && !have.has(n));
  if (lost.length > 0) throw new Error(`${label}: optimization dropped named nodes: ${lost.slice(0, 10).join(", ")}`);
}

export async function optimizeAsset(
  input: string,
  out: string,
  cls: AssetClass,
  lod: number,
): Promise<{ triangles: number; bytes: number }> {
  const config = loadOptimizeConfig(join(root, "config/optimize.yaml"));
  const c = config.classes[cls];
  const ratio = c.simplify.ratios[lod];
  if (ratio === undefined) throw new Error(`${cls}: no simplify ratio for LOD ${lod}`);
  if (c.compress !== "meshopt") throw new Error(`${cls}: unsupported compress ${String(c.compress)}`);
  await Promise.all([MeshoptSimplifier.ready, MeshoptEncoder.ready]);

  const io = await createIO();
  let doc = await io.read(input);
  doc.setLogger(new Logger(Logger.Verbosity.WARN));
  const match = c.instance ? new RegExp(c.instance.match) : null;
  const names = doc.getRoot().listNodes().map((n) => n.getName());

  if (c.dedup) await doc.transform(dedup({ keepUniqueNames: true }));
  if (c.weld) await doc.transform(weld());
  if (c.instance && match) await doc.transform(instanceMatching(c.instance.min, match));

  if (cls === "prop") {
    const id = basename(input, ".glb");
    wrapInRootNode(doc, id);
    const faces = faceBudget(id);
    const fit = await simplifyTo(doc, faces, c.simplify.budgetErrors ?? [c.simplify.error], c.simplify.permissiveFallback);
    if (fit.triangles > faces) {
      throw new Error(`${input}: cannot reach face budget at error ${fit.error}: ${fit.triangles} > ${faces}`);
    }
    if (lod === 0) console.error(`${id} lod0: ${fit.triangles} <= ${faces} faces, budget error ${fit.error ?? "none (already within)"}`);
    doc = fit.doc;
  }
  if (ratio < 1) {
    const errors = [c.simplify.error, ...(c.simplify.lodErrors ?? []).filter((e) => e > c.simplify.error)];
    doc = (await simplifyTo(doc, Math.floor(ratio * countTriangles(doc)), errors, c.simplify.permissiveFallback)).doc;
  }

  await doc.transform(prune({ keepLeaves: true, keepExtras: true, keepSolidTextures: true, keepAttributes: c.keepAttributes ?? false }));
  await doc.transform(ktx2(c.textures, config.normalMode, config.dataMode));
  await doc.transform(meshopt({ encoder: MeshoptEncoder, level: c.meshoptLevel }));
  assertNamesSurvive(names, doc, match, input);

  const triangles = countTriangles(doc);
  const bytes = await io.writeBinary(doc);
  mkdirSync(dirname(out), { recursive: true });
  writeFileSync(out, bytes);
  return { triangles, bytes: bytes.byteLength };
}

export function assertLodsDecrease(id: string, tris: number[]): void {
  const strict = (tris[0] ?? 0) > STRICT_LOD_MIN;
  for (let i = 1; i < tris.length; i++) {
    const a = tris[i - 1] as number;
    const b = tris[i] as number;
    if (strict ? !(a > b) : !(a >= b)) {
      throw new Error(`${id}: LOD triangles must ${strict ? "strictly " : ""}decrease: ${tris.join(", ")}`);
    }
  }
}

export async function buildAll(base: string, dist: string): Promise<OutputRow[]> {
  const config = loadOptimizeConfig(join(base, "config/optimize.yaml"));
  const budget = loadSourced(join(base, "config/budget.yaml")).plain as { props: Record<string, unknown> };
  const rows: OutputRow[] = [];
  const run = async (input: string, path: string, cls: AssetClass, lod: number): Promise<OutputRow> => {
    if (!existsSync(input)) throw new Error(`missing raw input ${input}`);
    const row = { path, ...(await optimizeAsset(input, join(dist, path), cls, lod)) };
    rows.push(row);
    return row;
  };
  await run(resolve(base, workDir(), "raw/shell.glb"), "shell.glb", "shell", 0);
  await run(resolve(base, workDir(), "raw/signage.glb"), "signage.glb", "signage", 0);
  for (const id of Object.keys(budget.props)) {
    const tris: number[] = [];
    for (let lod = 0; lod < config.classes.prop.simplify.ratios.length; lod++) {
      tris.push((await run(propSource(base, id), `props/${id}.lod${lod}.glb`, "prop", lod)).triangles);
    }
    assertLodsDecrease(id, tris);
  }
  return rows;
}

function printTable(rows: OutputRow[]): void {
  const w = Math.max(...rows.map((r) => r.path.length), 4);
  console.log(`${"path".padEnd(w)}  ${"triangles".padStart(10)}  ${"bytes".padStart(10)}`);
  for (const r of rows) console.log(`${r.path.padEnd(w)}  ${String(r.triangles).padStart(10)}  ${String(r.bytes).padStart(10)}`);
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
