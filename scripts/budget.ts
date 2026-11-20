import { join } from "node:path";
import { readGlb } from "./lib/gltf.ts";
import { loadSourced } from "./lib/sourced.ts";
import { type Manifest, listPaths, readManifest, validateManifest } from "./manifest.ts";

export interface Budget {
  payload_bytes: number;
  sign_px_per_m: number;
  splash_bytes: number;
  props: Record<string, { faces: number }>;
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
  for (const key of ["payload_bytes", "splash_bytes", "sign_px_per_m"]) {
    if (typeof b[key] !== "number" || !Number.isFinite(b[key])) throw new Error(`config/budget.yaml: ${key} must be a number`);
  }
  if (typeof b.props !== "object" || b.props === null) throw new Error("config/budget.yaml: props must be a map");
  return plain as Budget;
}

export function checkBudget(manifest: Manifest, budget: Budget, signs: SignPx[] = []): string[] {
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
  if (manifest.splash.bytes > budget.splash_bytes) breaches.push(`splash ${manifest.splash.bytes} bytes > ${budget.splash_bytes}`);
  return breaches;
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
    const breaches = checkBudget(m, budget, await readSignPx(dist, m));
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
