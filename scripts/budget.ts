import { join } from "node:path";
import { getBounds } from "@gltf-transform/core";
import { AXES, uniformFit } from "./lib/fit.ts";
import { readGlb } from "./lib/gltf.ts";
import { scriptedPropIds } from "./lib/scripted.ts";
import { loadSourced } from "./lib/sourced.ts";
import { type Manifest, type Provenance, listPaths, readManifest, validateManifest } from "./manifest.ts";
import { loadPropConfig } from "./tripo/estimate.ts";

export interface Budget {
  payload_bytes: number;
  sign_px_per_m: number;
  splash_bytes: number;
  size_tolerance: number;
  scripted_size_tolerance_m: number;
  scripted_lod_tolerance_m: number;
  scale_tolerance: number;
  floor_tolerance_m: number;
  lod1_warn_ratio: number;
  props: Record<string, { faces: number; size?: [number, number, number] }>;
}

export interface PropBounds {
  id: string;
  generator: Provenance["generator"];
  min: [number, number, number];
  max: [number, number, number];
  // Scripted props only: LOD1+ bounds, size-checked within scripted_lod_tolerance_m.
  lods?: { level: number; min: [number, number, number]; max: [number, number, number] }[];
}

export interface SignPx {
  id: string;
  pxPerMetre: number;
}

const root = join(import.meta.dirname, "..");

export function loadBudget(base: string = root): Budget {
  const { plain, issues } = loadSourced(join(base, "config/budget.yaml"));
  if (issues.length > 0) throw new Error(`config/budget.yaml: ${issues.join("; ")}`);
  const b = plain as Record<string, unknown>;
  for (const key of ["payload_bytes", "splash_bytes", "sign_px_per_m", "size_tolerance", "scale_tolerance", "scripted_size_tolerance_m", "scripted_lod_tolerance_m", "floor_tolerance_m", "lod1_warn_ratio"]) {
    if (typeof b[key] !== "number" || !Number.isFinite(b[key])) throw new Error(`config/budget.yaml: ${key} must be a number`);
  }
  if (typeof b.props !== "object" || b.props === null) throw new Error("config/budget.yaml: props must be a map");
  return plain as Budget;
}

// Same threshold as scripts/optimize.ts assertLodsDecrease: smaller props may repeat LODs.
const STRICT_LOD_MIN = 500;

// Size check by generator (README "Prop placement convention"). Tripo3D: scripts/optimize.ts scaled the
// longest side onto the budget's (within scale_tolerance, relative: simplification and quantization after the
// scale move a 20 m model by more than 1 mm); the other two sides must be within
// size_tolerance after that one uniform scale. Scripted props: every axis exact within
// scripted_size_tolerance_m. Placeholders: each axis within size_tolerance.
function checkSize(b: PropBounds, size: [number, number, number], budget: Budget): string[] {
  const extent = [0, 1, 2].map((i) => b.max[i]! - b.min[i]!);
  const tol = budget.size_tolerance;
  if (b.generator === "tripo3d") {
    const fit = uniformFit(b.id, extent, size, tol);
    const out = [...fit.issues];
    const [have, want] = [Math.max(...extent), Math.max(...size)];
    if (Math.abs(have - want) > budget.scale_tolerance * want) {
      out.push(`prop ${b.id}: longest side ${have.toFixed(4)} m is not scaled to the budget's ${want} m (±${budget.scale_tolerance * 100}%); run make optimize`);
    }
    return out;
  }
  const out: string[] = [];
  if (b.generator === "blender-script") {
    const tol = budget.scripted_size_tolerance_m;
    for (let i = 0; i < 3; i++) {
      if (Math.abs(extent[i]! - size[i]!) > tol) out.push(`prop ${b.id}: ${AXES[i]} extent ${extent[i]!.toFixed(4)} m vs budget ${size[i]} m (scripted, ±${tol} m)`);
    }
    const lodTol = budget.scripted_lod_tolerance_m;
    for (const l of b.lods ?? []) {
      for (let i = 0; i < 3; i++) {
        const e = l.max[i]! - l.min[i]!;
        if (Math.abs(e - size[i]!) > lodTol) out.push(`prop ${b.id} LOD${l.level}: ${AXES[i]} extent ${e.toFixed(4)} m vs budget ${size[i]} m (scripted LOD, ±${lodTol} m)`);
      }
    }
    return out;
  }
  for (let i = 0; i < 3; i++) {
    const want = size[i]!;
    if (Math.abs(extent[i]! - want) > tol * want) out.push(`prop ${b.id}: ${AXES[i]} extent ${extent[i]!.toFixed(3)} m vs budget ${want} m (±${Math.round(tol * 100)}%)`);
  }
  return out;
}

// Prop placement convention (README): LOD0 size per checkSize, the base sits on y = 0 and the box is
// centred on X/Z (both within floor_tolerance_m).
function checkBounds(b: PropBounds, budget: Budget): string[] {
  const size = budget.props[b.id]?.size;
  if (!size) return [`prop ${b.id}: no size in config/budget.yaml`];
  const out = checkSize(b, size, budget);
  const floor = budget.floor_tolerance_m;
  if (Math.abs(b.min[1]) > floor) out.push(`prop ${b.id}: min y ${b.min[1].toFixed(3)} m, base must be on the floor (y = 0 ±${floor} m)`);
  const cx = (b.min[0] + b.max[0]) / 2;
  const cz = (b.min[2] + b.max[2]) / 2;
  if (Math.abs(cx) > floor || Math.abs(cz) > floor) out.push(`prop ${b.id}: not centred on X/Z (centre ${cx.toFixed(3)}, ${cz.toFixed(3)} m)`);
  return out;
}

export function checkBudget(manifest: Manifest, budget: Budget, signs: SignPx[] = [], bounds: PropBounds[] = []): string[] {
  const breaches: string[] = [];
  const payload = listPaths(manifest).reduce((s, p) => s + p.bytes, 0);
  if (payload > budget.payload_bytes) breaches.push(`payload ${payload} > ${budget.payload_bytes}`);
  for (const a of manifest.assets) {
    if (a.kind !== "prop") continue;
    const faces = budget.props[a.id]?.faces;
    const tris = a.lods.find((l) => l.level === 0)?.triangles ?? 0;
    if (faces === undefined) breaches.push(`prop ${a.id}: no face budget`);
    else if (tris > faces) breaches.push(`prop ${a.id}: ${tris} triangles > ${faces}`);
  }
  for (const s of signs) {
    if (s.pxPerMetre < budget.sign_px_per_m) breaches.push(`sign ${s.id}: ${s.pxPerMetre} px/m < ${budget.sign_px_per_m}`);
  }
  for (const b of bounds) breaches.push(...checkBounds(b, budget));
  if (manifest.splash.bytes > budget.splash_bytes) breaches.push(`splash ${manifest.splash.bytes} bytes > ${budget.splash_bytes}`);
  return breaches;
}

// LOD1 never uses Permissive and may stay close to LOD0 (owner ruling 2026-11-21); flag it without failing.
export function lodWarnings(manifest: Manifest, budget: Budget): string[] {
  const out: string[] = [];
  for (const a of manifest.assets) {
    if (a.kind !== "prop") continue;
    const l0 = a.lods.find((l) => l.level === 0)?.triangles ?? 0;
    const l1 = a.lods.find((l) => l.level === 1)?.triangles;
    if (l0 > STRICT_LOD_MIN && l1 !== undefined && l1 > budget.lod1_warn_ratio * l0) {
      out.push(`prop ${a.id}: LOD1 ${l1} triangles > ${budget.lod1_warn_ratio} x LOD0 ${l0} (LOD1 saves little; standard simplification stalled)`);
    }
  }
  return out;
}

async function glbBounds(distDir: string, path: string): Promise<{ min: [number, number, number]; max: [number, number, number] }> {
  const doc = await readGlb(join(distDir, path));
  const scene = doc.getRoot().getDefaultScene() ?? doc.getRoot().listScenes()[0];
  if (!scene) throw new Error(`${path}: no scene`);
  const { min, max } = getBounds(scene);
  return { min: [min[0], min[1], min[2]], max: [max[0], max[1], max[2]] };
}

export async function readPropBounds(distDir: string, manifest: Manifest): Promise<PropBounds[]> {
  const out: PropBounds[] = [];
  for (const a of manifest.assets) {
    if (a.kind !== "prop") continue;
    const path = a.lods.find((l) => l.level === 0)?.path;
    if (!path) throw new Error(`prop ${a.id}: no LOD0 in the manifest`);
    const { min, max } = await glbBounds(distDir, path);
    const row: PropBounds = { id: a.id, generator: a.provenance.generator, min, max };
    if (a.provenance.generator === "blender-script") {
      row.lods = [];
      for (const l of a.lods.filter((x) => x.level > 0)) row.lods.push({ level: l.level, ...(await glbBounds(distDir, l.path)) });
    }
    out.push(row);
  }
  return out;
}

// Every Tripo3D prop YAML must be valid, including its orientation (README "Prop placement convention").
// Scripted props (params/props.yaml) have no YAML; their params are validated instead.
export function checkPropConfigs(base: string, ids: string[]): string[] {
  const issues: string[] = [];
  let scripted: string[] = [];
  try {
    scripted = scriptedPropIds(base);
  } catch (err) {
    issues.push(err instanceof Error ? err.message : String(err));
  }
  for (const id of ids) {
    if (scripted.includes(id)) continue;
    try {
      loadPropConfig(base, id);
    } catch (err) {
      issues.push(err instanceof Error ? err.message : String(err));
    }
  }
  return issues;
}

// px/m comes from the shipped baseColor texture header (KTX2 or PNG), not from self-reported extras.
export async function readSignPx(distDir: string, manifest: Manifest): Promise<SignPx[]> {
  const path = manifest.assets.find((a) => a.kind === "signage")?.lods[0]?.path;
  if (!path) return [];
  const doc = await readGlb(join(distDir, path));
  const out: SignPx[] = [];
  for (const node of doc.getRoot().listNodes()) {
    if (!node.getName().startsWith("SIGN-")) continue;
    const widthM = (node.getExtras() as { widthM?: unknown }).widthM;
    const texture = node.getMesh()?.listPrimitives()[0]?.getMaterial()?.getBaseColorTexture();
    const width = texture?.getSize()?.[0];
    if (typeof widthM !== "number" || !(widthM > 0) || !width) {
      throw new Error(`${path}: ${node.getName()} has no widthM extra or baseColor texture`);
    }
    out.push({ id: node.getName(), pxPerMetre: width / widthM });
  }
  if (out.length === 0) throw new Error(`${path}: no SIGN-* nodes found`);
  return out;
}

function printTable(m: Manifest): void {
  const rows = m.assets.map((a) => [a.id, a.kind, a.lods.map((l) => l.triangles).join("/"), String(a.lods.reduce((s, l) => s + l.bytes, 0))]);
  rows.push(["splash", "splash", "-", String(m.splash.bytes)]);
  const head = ["asset", "kind", "tris (per LOD)", "bytes"];
  const w = head.map((h, i) => Math.max(h.length, ...rows.map((r) => (r[i] as string).length)));
  const line = (r: string[]) => r.map((c, i) => (i === 3 ? c.padStart(w[i] as number) : c.padEnd(w[i] as number))).join("  ");
  console.log(line(head));
  for (const r of rows) console.log(line(r));
}

if (import.meta.main) {
  const dist = process.argv[2] ?? "dist";
  try {
    const manifest = readManifest(dist);
    const issues = validateManifest(manifest);
    if (issues.length > 0) throw new Error(`manifest invalid: ${issues.join("; ")}`);
    const m = manifest as Manifest;
    const budget = loadBudget();
    printTable(m);
    const payload = listPaths(m).reduce((s, p) => s + p.bytes, 0);
    console.log(`payload ${payload} / ${budget.payload_bytes} bytes`);
    for (const w of lodWarnings(m, budget)) console.log(`WARNING: ${w}`);
    const breaches = [
      ...checkPropConfigs(root, Object.keys(budget.props)),
      ...checkBudget(m, budget, await readSignPx(dist, m), await readPropBounds(dist, m)),
    ];
    if (breaches.length > 0) {
      for (const b of breaches) console.error(`BREACH: ${b}`);
      process.exit(1);
    }
    console.log("OK: within budget");
  } catch (err) {
    console.error(err instanceof Error ? err.message : err);
    process.exit(1);
  }
}
