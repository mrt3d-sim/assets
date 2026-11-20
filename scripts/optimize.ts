import { existsSync, mkdirSync, writeFileSync } from "node:fs";
import { basename, dirname, join } from "node:path";
import { type Document, Logger, type Node, type Texture, type Transform } from "@gltf-transform/core";
import { KHRTextureBasisu } from "@gltf-transform/extensions";
import { dedup, instance, meshopt, prune, simplify, weld } from "@gltf-transform/functions";
import { encodeToKTX2 } from "ktx2-encoder";
import { MeshoptEncoder, MeshoptSimplifier } from "meshoptimizer";
import { PNG } from "pngjs";
import { countTriangles, createIO } from "./lib/gltf.ts";
import { loadSourced } from "./lib/sourced.ts";

export type AssetClass = "shell" | "signage" | "prop";
type TextureMode = "uastc" | "etc1s";

interface ClassConfig {
  dedup: boolean;
  weld: boolean;
  instance: { min: number } | false;
  simplify: { ratios: number[]; error: number; lodErrors?: number[]; budgetErrors?: number[] };
  compress: "meshopt";
  meshoptLevel: "medium" | "high";
  textures: { format: "ktx2"; mode: TextureMode; maxSize: number | "keep" };
}

export interface OptimizeConfig {
  normalMode: TextureMode;
  classes: Record<AssetClass, ClassConfig>;
}

export interface OutputRow {
  path: string;
  triangles: number;
  bytes: number;
}

const root = join(import.meta.dirname, "..");
const COLOUR_SLOTS = new Set(["baseColorTexture", "emissiveTexture", "specularColorTexture", "sheenColorTexture"]);
const NORMAL_SLOTS = new Set(["normalTexture", "clearcoatNormalTexture"]);

export function loadOptimizeConfig(path: string): OptimizeConfig {
  const { plain, issues } = loadSourced(path);
  if (issues.length > 0) throw new Error(`${path}: ${issues.join("; ")}`);
  return plain as OptimizeConfig;
}

function faceBudget(id: string): number {
  const budget = loadSourced(join(root, "config/budget.yaml")).plain as { props: Record<string, { faces: number }> };
  const faces = budget.props[id]?.faces;
  if (!faces) throw new Error(`no face budget for prop "${id}" in config/budget.yaml`);
  return faces;
}

export function propSource(base: string, id: string, exists: (p: string) => boolean = existsSync): string {
  const tripo = join(base, "raw/props", `${id}.glb`);
  return exists(tripo) ? tripo : join(base, "work/raw/placeholders", `${id}.glb`);
}

function textureSlots(doc: Document, texture: Texture): string[] {
  const rootProp = doc.getRoot();
  return doc
    .getGraph()
    .listParentEdges(texture)
    .filter((e) => e.getParent() !== rootProp)
    .map((e) => e.getName());
}

async function decodePng(buf: Uint8Array): Promise<{ width: number; height: number; data: Uint8Array }> {
  const png = PNG.sync.read(Buffer.from(buf));
  return { width: png.width, height: png.height, data: new Uint8Array(png.data) };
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

function ktx2(cfg: ClassConfig["textures"], normalMode: TextureMode): Transform {
  return async (doc: Document): Promise<void> => {
    let encoded = 0;
    for (const texture of doc.getRoot().listTextures()) {
      if (texture.getMimeType() === "image/ktx2") continue;
      const label = texture.getName() || texture.getURI() || "texture";
      if (texture.getMimeType() !== "image/png") {
        throw new Error(`ktx2(${label}): unsupported source ${texture.getMimeType()} (only PNG is decoded)`);
      }
      const image = texture.getImage();
      if (!image) throw new Error(`ktx2(${label}): no image data`);
      const decoded = await decodePng(image);
      if (cfg.maxSize !== "keep" && Math.max(decoded.width, decoded.height) > cfg.maxSize) {
        throw new Error(`ktx2(${label}): ${decoded.width}x${decoded.height} exceeds maxSize ${cfg.maxSize}`);
      }
      const slots = textureSlots(doc, texture);
      const isNormal = slots.some((s) => NORMAL_SLOTS.has(s));
      const isColour = !isNormal && slots.some((s) => COLOUR_SLOTS.has(s));
      const mode = isNormal ? normalMode : cfg.mode;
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
      texture.setImage(out).setMimeType("image/ktx2");
      if (texture.getURI()) texture.setURI(texture.getURI().replace(/\.(png|jpe?g|webp)$/i, ".ktx2"));
      encoded++;
    }
    if (encoded > 0) doc.createExtension(KHRTextureBasisu).setRequired(true);
  };
}

interface Group {
  parent: Node | null;
  name: string;
  extras: Record<string, unknown>;
}

function instancePreservingNames(min: number): Transform {
  return async (doc: Document): Promise<void> => {
    const groups = new Map<unknown, Group>();
    const users = new Map<unknown, Node[]>();
    for (const node of doc.getRoot().listNodes()) {
      const mesh = node.getMesh();
      if (mesh) users.set(mesh, [...(users.get(mesh) ?? []), node]);
    }
    for (const [mesh, nodes] of users) {
      if (nodes.length < min) continue;
      const parents = new Set(nodes.map((n) => n.getParentNode()));
      const parent = parents.size === 1 ? (nodes[0]?.getParentNode() ?? null) : null;
      const meshName = (nodes[0]?.getMesh()?.getName() ?? "mesh") || "mesh";
      groups.set(mesh, {
        parent,
        name: parent?.getName() || `${meshName}-instances`,
        extras: { ...(parent?.getExtras() ?? {}) },
      });
    }
    await doc.transform(instance({ min }));
    for (const node of doc.getRoot().listNodes()) {
      const mesh = node.getMesh();
      if (!mesh || !node.getExtension("EXT_mesh_gpu_instancing") || node.getName()) continue;
      const group = groups.get(mesh);
      if (!group) continue;
      const replacesParent = group.parent === null || group.parent.isDisposed();
      node.setName(replacesParent ? group.name : `${mesh.getName()}-instances`);
      if (replacesParent) node.setExtras(group.extras);
    }
  };
}

async function simplifyTo(doc: Document, target: number, errors: number[]): Promise<number> {
  for (const error of errors) {
    const tris = countTriangles(doc);
    if (tris <= target) return tris;
    await doc.transform(simplify({ simplifier: MeshoptSimplifier, ratio: target / tris, error }));
  }
  return countTriangles(doc);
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
  await Promise.all([MeshoptSimplifier.ready, MeshoptEncoder.ready]);

  const io = await createIO();
  const doc = await io.read(input);
  doc.setLogger(new Logger(Logger.Verbosity.WARN));

  if (c.dedup) await doc.transform(dedup({ keepUniqueNames: true }));
  if (c.weld) await doc.transform(weld());
  if (c.instance) await doc.transform(instancePreservingNames(c.instance.min));

  if (cls === "prop") {
    const faces = faceBudget(basename(input, ".glb"));
    const tris = await simplifyTo(doc, faces, c.simplify.budgetErrors ?? [c.simplify.error]);
    if (tris > faces) throw new Error(`${input}: cannot simplify to face budget, ${tris} > ${faces}`);
  }
  if (ratio < 1) {
    const errors = [c.simplify.error, ...(c.simplify.lodErrors ?? []).filter((e) => e > c.simplify.error)];
    await simplifyTo(doc, Math.floor(ratio * countTriangles(doc)), errors);
  }

  await doc.transform(prune({ keepLeaves: true, keepExtras: true, keepSolidTextures: true }));
  await doc.transform(ktx2(c.textures, config.normalMode));
  await doc.transform(meshopt({ encoder: MeshoptEncoder, level: c.meshoptLevel }));

  const triangles = countTriangles(doc);
  const bytes = await io.writeBinary(doc);
  mkdirSync(dirname(out), { recursive: true });
  writeFileSync(out, bytes);
  return { triangles, bytes: bytes.byteLength };
}

export async function buildAll(base: string, dist: string): Promise<OutputRow[]> {
  const config = loadOptimizeConfig(join(base, "config/optimize.yaml"));
  const budget = loadSourced(join(base, "config/budget.yaml")).plain as { props: Record<string, unknown> };
  const jobs: { input: string; path: string; cls: AssetClass; lod: number }[] = [
    { input: join(base, "work/raw/shell.glb"), path: "shell.glb", cls: "shell", lod: 0 },
    { input: join(base, "work/raw/signage.glb"), path: "signage.glb", cls: "signage", lod: 0 },
  ];
  for (const id of Object.keys(budget.props)) {
    config.classes.prop.simplify.ratios.forEach((_, lod) => {
      jobs.push({ input: propSource(base, id), path: `props/${id}.lod${lod}.glb`, cls: "prop", lod });
    });
  }
  const rows: OutputRow[] = [];
  for (const job of jobs) {
    if (!existsSync(job.input)) throw new Error(`missing raw input ${job.input}`);
    const r = await optimizeAsset(job.input, join(dist, job.path), job.cls, job.lod);
    rows.push({ path: job.path, ...r });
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
