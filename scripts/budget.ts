import { existsSync } from "node:fs";
import { join } from "node:path";
import { getBounds } from "@gltf-transform/core";
import { AXES, uniformFit } from "./lib/fit.ts";
import { type Document, type Node } from "@gltf-transform/core";
import { type Outfit, characterFile, outfits } from "./lib/character.ts";
import { countTriangles, readGlb } from "./lib/gltf.ts";
import { COMPOSITES, SETS, scriptedPropIds } from "./lib/scripted.ts";
import { loadSourced } from "./lib/sourced.ts";
import { type Manifest, type Provenance, listPaths, readManifest, validateManifest } from "./manifest.ts";
import { loadPropSource } from "./tripo/studio.ts";

export interface Budget {
  payload_bytes: number;
  sign_px_per_m: number;
  splash_bytes: number;
  size_tolerance: number;
  scripted_size_tolerance_m: number;
  scripted_lod_tolerance_m: number;
  scale_tolerance: number;
  floor_tolerance_m: number;
  nose_fit_tolerance_m: number;
  lod1_warn_ratio: number;
  props: Record<string, { faces: number; size?: [number, number, number] }>;
  parts?: Record<string, { faces: number; size: [number, number, number] }>;
  character_bytes: Record<string, number[]>;
  character_triangles: number[];
  character_bones: number;
}

type Box = { min: [number, number, number]; max: [number, number, number] };

export interface PropBounds {
  id: string;
  generator: Provenance["generator"];
  min: [number, number, number];
  max: [number, number, number];
  // Scripted and composite props: LOD1+ bounds, size-checked within scripted_lod_tolerance_m (composite: its
  // own rule).
  lods?: { level: number; min: [number, number, number]; max: [number, number, number]; body?: Box }[];
  // Composite props: LOD0 bounds of the body and nose sub-nodes, and the nose's triangles.
  parts?: { body: Box; nose: Box & { triangles: number } };
}

/** What the files of the character hold together, for a computer (level 0) and for a phone (level 1). */
export interface CharacterLoad {
  level: number;
  outfits: Outfit[];
  bones: number;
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
  for (const key of ["payload_bytes", "splash_bytes", "sign_px_per_m", "size_tolerance", "scale_tolerance", "scripted_size_tolerance_m", "scripted_lod_tolerance_m", "floor_tolerance_m", "nose_fit_tolerance_m", "lod1_warn_ratio", "character_bones"]) {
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
// Composite (README "Ratangga cars"): length within scale_tolerance (relative; the nose's length follows from its
// uniform scale), height and width within nose_fit_tolerance_m; the body sub-node exact (scripted_size_tolerance_m)
// at the budget size minus the nose module length; the nose within its part face budget. LOD1/LOD2: the overall
// rule.
function checkComposite(b: PropBounds, size: [number, number, number], budget: Budget): string[] {
  const out: string[] = [];
  const box = (label: string, x: Box): void => {
    const e = [0, 1, 2].map((i) => x.max[i]! - x.min[i]!);
    if (Math.abs(e[0]! - size[0]) > budget.scale_tolerance * size[0]) out.push(`prop ${b.id}${label}: X extent ${e[0]!.toFixed(4)} m vs budget ${size[0]} m (composite, ±${budget.scale_tolerance * 100}%)`);
    for (const i of [1, 2]) {
      if (Math.abs(e[i]! - size[i]!) > budget.nose_fit_tolerance_m) out.push(`prop ${b.id}${label}: ${AXES[i]} extent ${e[i]!.toFixed(4)} m vs budget ${size[i]} m (composite, ±${budget.nose_fit_tolerance_m} m)`);
    }
  };
  box("", b);
  for (const l of b.lods ?? []) box(` LOD${l.level}`, l);
  const noseId = COMPOSITES[b.id]?.nose;
  const part = noseId ? budget.parts?.[noseId] : undefined;
  if (!part || !b.parts) return [...out, `prop ${b.id}: composite needs config/budget.yaml parts.${noseId} and body/nose nodes in LOD0`];
  const want = [size[0] - part.size[0], size[1], size[2]];
  const body = (label: string, x: Box, tol: number, kind: string): void => {
    for (let i = 0; i < 3; i++) {
      const e = x.max[i]! - x.min[i]!;
      if (Math.abs(e - want[i]!) > tol) out.push(`prop ${b.id}${label} body: ${AXES[i]} extent ${e.toFixed(4)} m vs ${+want[i]!.toFixed(6)} m (${kind}, ±${tol} m)`);
    }
  };
  body("", b.parts.body, budget.scripted_size_tolerance_m, "scripted");
  // The scripted body keeps its size on LOD1/LOD2 like a scripted prop (review M-4).
  for (const l of b.lods ?? []) if (l.body) body(` LOD${l.level}`, l.body, budget.scripted_lod_tolerance_m, "scripted LOD");
  if (b.parts.nose.triangles > part.faces) out.push(`prop ${b.id} nose: ${b.parts.nose.triangles} triangles > ${part.faces} (parts.${noseId})`);
  return out;
}

function checkSize(b: PropBounds, size: [number, number, number], budget: Budget): string[] {
  if (b.generator === "composite") return checkComposite(b, size, budget);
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
  // A composite keeps its body fixed (doors on the PSD bays), so a nose a little long or wide shifts the centre.
  const [tx, tz] = b.generator === "composite" ? [(budget.scale_tolerance * size[0]) / 2, budget.nose_fit_tolerance_m / 2] : [floor, floor];
  // Each model of a set stands on its own origin; the box they share is centred on none.
  if (!SETS.includes(b.id) && (Math.abs(cx) > tx || Math.abs(cz) > tz)) out.push(`prop ${b.id}: not centred on X/Z (centre ${cx.toFixed(3)}, ${cz.toFixed(3)} m)`);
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
  for (const s of [manifest.splash, manifest.splash.dark]) {
    if (s.bytes > budget.splash_bytes) breaches.push(`splash ${s.path} ${s.bytes} bytes > ${budget.splash_bytes}`);
  }
  return breaches;
}

export function checkCharacter(manifest: Manifest, loads: CharacterLoad[], budget: Budget): string[] {
  const out: string[] = [];
  for (const a of manifest.assets.filter((x) => x.kind === "character")) {
    for (const l of a.lods) {
      const most = budget.character_bytes[a.id]?.[l.level];
      if (most === undefined) out.push(`character ${l.path}: no byte budget`);
      else if (l.bytes > most) out.push(`character ${l.path}: ${l.bytes} bytes > ${most}`);
    }
  }
  for (const { level, outfits: worn, bones } of loads) {
    const device = level === 0 ? "computer" : "phone";
    if (bones > budget.character_bones) out.push(`character on a ${device}: ${bones} bones > ${budget.character_bones}`);
    for (const o of worn) {
      const most = budget.character_triangles[o.size];
      if (most === undefined || o.triangles > most) out.push(`character with ${o.top} on a ${device}, size ${o.size}: ${o.triangles} triangles > ${most ?? 0}`);
    }
  }
  return out;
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

async function glbBounds(distDir: string, path: string): Promise<Box> {
  return docBounds(await readGlb(join(distDir, path)), path);
}

function docBounds(doc: Document, path: string): Box {
  const scene = doc.getRoot().getDefaultScene() ?? doc.getRoot().listScenes()[0];
  if (!scene) throw new Error(`${path}: no scene`);
  const { min, max } = getBounds(scene);
  return { min: [min[0], min[1], min[2]], max: [max[0], max[1], max[2]] };
}

function nodeBox(doc: Document, name: string, path: string): { node: Node; box: Box } {
  const node = doc.getRoot().listNodes().find((n) => n.getName() === name);
  if (!node) throw new Error(`${path}: no node ${name}`);
  const { min, max } = getBounds(node);
  return { node, box: { min: [min[0], min[1], min[2]], max: [max[0], max[1], max[2]] } };
}

function subtreeTriangles(doc: Document, node: Node): number {
  const inside = new Set<Node>();
  node.traverse((n) => inside.add(n));
  const keep = doc.getRoot().listNodes().filter((n) => !inside.has(n) && n.getMesh());
  const meshes = keep.map((n) => [n, n.getMesh()] as const);
  for (const [n] of meshes) n.setMesh(null);
  const tris = countTriangles(doc);
  for (const [n, m] of meshes) n.setMesh(m);
  return tris;
}

export async function readPropBounds(distDir: string, manifest: Manifest): Promise<PropBounds[]> {
  const out: PropBounds[] = [];
  for (const a of manifest.assets) {
    if (a.kind !== "prop") continue;
    const path = a.lods.find((l) => l.level === 0)?.path;
    if (!path) throw new Error(`prop ${a.id}: no LOD0 in the manifest`);
    const doc = await readGlb(join(distDir, path));
    const { min, max } = docBounds(doc, path);
    const row: PropBounds = { id: a.id, generator: a.provenance.generator, min, max };
    const parts = a.provenance.parts;
    if (parts?.body && parts.nose) {
      const nose = nodeBox(doc, parts.nose.node, path);
      row.parts = { body: nodeBox(doc, parts.body.node, path).box, nose: { ...nose.box, triangles: subtreeTriangles(doc, nose.node) } };
    }
    if (a.provenance.generator === "blender-script" || a.provenance.generator === "composite") {
      row.lods = [];
      for (const l of a.lods.filter((x) => x.level > 0)) {
        const lod = await readGlb(join(distDir, l.path));
        row.lods.push({ level: l.level, ...docBounds(lod, l.path), ...(parts?.body ? { body: nodeBox(lod, parts.body.node, l.path).box } : {}) });
      }
    }
    out.push(row);
  }
  return out;
}

export async function readCharacter(distDir: string, budget: Budget): Promise<CharacterLoad[]> {
  const loads: CharacterLoad[] = [];
  for (const level of [0, 1]) {
    const ids = Object.entries(budget.character_bytes).filter(([, limits]) => limits.length > level);
    const docs = await Promise.all(ids.map(([id]) => readGlb(join(distDir, characterFile(id, level)))));
    const skins = docs.flatMap((d) => d.getRoot().listSkins());
    loads.push({ level, outfits: outfits(docs), bones: Math.max(0, ...skins.map((s) => s.listJoints().length)) });
  }
  return loads;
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
    const nose = COMPOSITES[id]?.nose;
    if (nose && existsSync(join(base, "props", `${nose}.yaml`))) {
      try {
        loadPropSource(base, nose);
      } catch (err) {
        issues.push(err instanceof Error ? err.message : String(err));
      }
    }
    if (scripted.includes(id)) continue;
    try {
      loadPropSource(base, id);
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
  rows.push(["splash", "splash", "-", String(m.splash.bytes)], ["splash-dark", "splash", "-", String(m.splash.dark.bytes)]);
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
      ...checkCharacter(m, await readCharacter(dist, budget), budget),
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
