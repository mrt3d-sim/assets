import { existsSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { Ajv2020 } from "ajv/dist/2020.js";
import { unzipSync } from "fflate";
import { parse } from "yaml";
import { CHARACTER_LICENSE, characterFile, finestTriangles } from "./lib/character.ts";
import { countTriangles, readGlb } from "./lib/gltf.ts";
import { CAR_PROPS, COMPOSE_SCRIPT, COMPOSITES, SCRIPTED_PARAMS, SCRIPTED_SCRIPT, SETS, noseSource, scriptedPropIds } from "./lib/scripted.ts";
import { loadSourced } from "./lib/sourced.ts";
import type { SimplifierRecord } from "./optimize.ts";
import { splashFile, splashProvenance } from "./splash/build.ts";
import type { LedgerFile } from "./tripo/runner.ts";
import { STUDIO_URL, loadPropSource } from "./tripo/studio.ts";

export const DISCLAIMER = "Concept/demo — not an official MRT Jakarta product; data simulated.";

export interface Attribution {
  url: string;
  page?: string;
  license: string;
  author?: string;
  modification?: string;
}

export interface Tripo {
  taskIds: string[];
  attribution: Attribution[];
  model: string;
  textureModel: string;
  configHash: string;
  creditsUsed: number;
  // Studio channel only (ADR 0001 amendment): Studio outputs ship under CC BY 4.0 (platform decision 82).
  channel?: "studio";
  license?: string;
}

export interface Provenance {
  generator: "blender-script" | "tripo3d" | "placeholder" | "signage-script" | "composite" | "character-script";
  script: string;
  references: string[];
  params?: string;
  tripo?: Tripo;
  // Deterministic edits to a generated prop (props/<id>.yaml texture_edits.note).
  modifications?: string[];
  // Composite props only (scripts/compose.ts): one entry per part, keyed body / nose.
  parts?: Record<string, PartProvenance>;
  // The character only: the licence file beside it (it is not under those of this repository) and what its sources ask to be said.
  license?: string;
  credits?: string[];
}

// A part of a composite prop: its own generator and provenance, the node it sits under in the prop glb and,
// for the nose, the fit compose.ts recorded in that node's extras (uniform scale, joint residuals in mm).
export interface PartProvenance {
  generator: "blender-script" | "tripo3d";
  script: string;
  references: string[];
  params?: string;
  tripo?: Tripo;
  node: string;
  uniformScale?: number;
  residualMm?: { width: number; height: number; crown: number; roof: number };
}

export interface Lod {
  /** 0 the finest. Of the character: 0 the file for a computer, 1 the one for a phone. */
  level: number;
  path: string;
  bytes: number;
  /** Of a file of the character, which holds several sizes: those of the finest. */
  triangles: number;
  simplifier: SimplifierRecord;
}

export interface Asset {
  id: string;
  kind: "shell" | "signage" | "prop" | "character";
  lods: Lod[];
  nodes?: string[];
  // Tripo3D props only: the uniform scale scripts/optimize.ts applied (longest side onto the budget's).
  uniformScale?: number;
  provenance: Provenance;
}

export interface Manifest {
  schemaVersion: 1;
  generatedBy: { blender: string; node: string; gltfTransform: string };
  disclaimer: string;
  payloadBytes: number;
  assets: Asset[];
  splash: {
    /** Light-ground variant; `dark` is the same animation for dark grounds (DESIGN Splash colours). */
    path: string;
    bytes: number;
    dark: { path: string; bytes: number };
    markers: { name: string; start: number; end: number }[];
    reducedMotionFrame: 72;
    provenance: {
      generator: "splash-script";
      script: string;
      references: string[];
      logo: { mark: "original project mark"; script: string; sha256: string };
    };
  };
  requiredExtensions: string[];
}

const root = join(import.meta.dirname, "..");
const LOD_COUNT = 3;
const FACILITY = /^(ESC|STR|LFT|GATE|PSD|ENT)-/;

export function validateManifest(m: unknown): string[] {
  const schema = JSON.parse(readFileSync(join(root, "schema/manifest.schema.json"), "utf8")) as object;
  const validate = new Ajv2020({ strict: true, strictRequired: false, allErrors: true }).compile(schema);
  if (validate(m)) return [];
  return (validate.errors ?? []).map((e) => `${e.instancePath || "/"} ${e.message ?? "invalid"}`);
}

function urlsIn(path: string): string[] {
  const text = readFileSync(path, "utf8");
  const found = [...text.matchAll(/(?:source:|^\s*-)\s*(https:\/\/\S+)/gm)].map((m) => m[1] as string);
  return [...new Set(found)].sort();
}

function sourcesIn(node: unknown): string[] {
  if (typeof node !== "object" || node === null) return [];
  const source = (node as { source?: unknown }).source;
  const own = typeof source === "string" && source.startsWith("https://") ? [source] : [];
  return [...own, ...Object.values(node).flatMap(sourcesIn)];
}

// `source` URLs of one scripted prop's own entries in params/props.yaml (not the whole file); Ratangga cars also
// get the shared `ratangga` block's (cross-section, doors, livery).
function scriptedSources(base: string, id: string): string[] {
  const doc = parse(readFileSync(join(base, SCRIPTED_PARAMS), "utf8")) as { ratangga?: unknown; props?: Record<string, Record<string, unknown>> };
  const own = doc.props?.[id] ?? {};
  const variantOf = typeof own.variant_of === "string" ? (doc.props?.[own.variant_of] ?? {}) : {};
  const found = [...sourcesIn(own), ...sourcesIn(variantOf), ...(CAR_PROPS.includes(id) ? sourcesIn(doc.ratangga ?? {}) : [])];
  return [...new Set(found)].sort();
}

// Ledger shape: scripts/tripo/runner.ts LedgerFile. taskIds lists every attempt for the prop (failed
// unknown and rejected included, for audit); creditsUsed sums charged tasks (success and rejected; failures are free).
export function readTripoLedger(base: string, id: string): Omit<Tripo, "attribution"> {
  const path = join(base, "raw/props/ledger.json");
  if (!existsSync(path)) throw new Error(`raw/props/${id}.glb exists but ${path} is missing`);
  const ledger = JSON.parse(readFileSync(path, "utf8")) as LedgerFile;
  const mine = ledger.tasks.filter((t) => t.prop === id);
  const done = mine.filter((t) => t.status === "success");
  const last = done[done.length - 1];
  if (!last) throw new Error(`raw/props/${id}.glb exists but ledger.json has no successful task for "${id}"`);
  return {
    taskIds: mine.flatMap((t) => (t.taskId ? [t.taskId] : [])),
    model: last.model,
    textureModel: last.textureModel,
    configHash: last.configHash,
    creditsUsed: mine.filter((t) => t.status === "success" || t.status === "rejected").reduce((s, t) => s + t.credits, 0),
  };
}

// A Tripo3D prop or part: config props/<id>.yaml, ledger tasks of `id`.
function tripoProvenance(base: string, id: string): Provenance & { generator: "tripo3d" } {
  // ASSET-10: reference photos (CC BY / CC BY-SA need attribution) come from the prop's config.
  const cfg = loadPropSource(base, id);
    const attribution = cfg.references.map(
      (r): Attribution => ({
        url: r.original_url ?? r.url,
        ...(r.page ? { page: r.page } : {}),
        license: r.license,
        ...(r.author ? { author: r.author } : {}),
        ...(r.modification ? { modification: r.modification } : {}),
      }),
    );
  const pages = attribution.map((a) => a.page ?? a.url).filter((u) => u.startsWith("https://"));
  return {
    generator: "tripo3d",
    script: cfg.channel === "studio" ? "scripts/tripo/studio.ts" : "scripts/tripo/runner.ts",
    references: [...new Set([cfg.channel === "studio" ? STUDIO_URL : "https://developers.tripo3d.ai", ...pages])],
    params: `props/${id}.yaml`,
    tripo: { ...readTripoLedger(base, id), attribution, ...(cfg.channel === "studio" ? { channel: "studio" as const, license: "CC BY 4.0" } : {}) },
    ...(cfg.textureEdits || cfg.meshEdits ? { modifications: [cfg.textureEdits?.note, cfg.meshEdits?.note].filter((n): n is string => n !== undefined) } : {}),
  };
}

// Composite (README "Ratangga cars"): body from the Blender script; nose from Tripo3D when compose.ts used the raw
// output (noseSource), else the scripted nose. The nose's fit is added by buildManifest from the glb.
function compositeProvenance(base: string, id: string, parts: { body: string; nose: string }): Provenance {
  const scripted = { generator: "blender-script" as const, script: SCRIPTED_SCRIPT, references: scriptedSources(base, id), params: SCRIPTED_PARAMS };
  const nose: PartProvenance = noseSource(base, id) === "tripo" ? { ...tripoProvenance(base, parts.nose), node: parts.nose } : { ...scripted, node: parts.nose };
  const body: PartProvenance = { ...scripted, node: parts.body };
  return {
    generator: "composite",
    script: COMPOSE_SCRIPT,
    references: [...new Set([...body.references, ...nose.references])].sort(),
    params: SCRIPTED_PARAMS,
    parts: { body, nose },
  };
}

// Scripted props (params/props.yaml) take precedence: they never carry a tripo block, even when Tripo3D
// credits were spent on the same id before (ledger).
export function propProvenance(base: string, id: string): Provenance {
  const parts = COMPOSITES[id];
  if (parts && scriptedPropIds(base).includes(id)) return compositeProvenance(base, id, parts);
  if (SETS.includes(id)) {
    const params = `params/${id}.yaml`;
    return { generator: "blender-script", script: `scripts/blender/${id}.py`, references: [...new Set(sourcesIn(parse(readFileSync(join(base, params), "utf8"))))].sort(), params };
  }
  if (scriptedPropIds(base).includes(id)) {
    return { generator: "blender-script", script: SCRIPTED_SCRIPT, references: scriptedSources(base, id), params: SCRIPTED_PARAMS };
  }
  if (existsSync(join(base, "raw/props", `${id}.glb`))) return tripoProvenance(base, id);
  return { generator: "placeholder", script: "scripts/blender/placeholders.py", references: [] };
}

interface NoseExtras {
  noseSource?: unknown;
  uniformScale?: unknown;
  residualMm?: { width: number; height: number; crown: number; roof: number };
}

// The nose fit scripts/compose.ts stored on the `<id>-nose` node of LOD0; it must match the nose the provenance
// names (a dist built with the other nose is stale).
async function addNoseFit(distDir: string, path: string, id: string, p: Provenance): Promise<void> {
  const nose = p.parts?.nose;
  if (!nose) return;
  const node = (await readGlb(join(distDir, path))).getRoot().listNodes().find((n) => n.getName() === nose.node);
  if (!node) throw new Error(`${path}: composite ${id} has no node ${nose.node}; run make all`);
  const x = node.getExtras() as NoseExtras;
  const want = nose.generator === "tripo3d" ? "tripo" : "scripted";
  if (x.noseSource !== want) throw new Error(`${path}: built with the ${String(x.noseSource)} nose, but the ${want} nose is selected (params/props.yaml nose, raw/props/${nose.node}.glb); run make all`);
  if (typeof x.uniformScale !== "number" || !x.residualMm) throw new Error(`${path}: ${nose.node} has no fit extras (uniformScale, residualMm); run make all`);
  nose.uniformScale = x.uniformScale;
  nose.residualMm = x.residualMm;
}

function toolchain(base: string): Manifest["generatedBy"] {
  const tc = loadSourced(join(base, "config/toolchain.yaml")).plain as { blender: string };
  const pkg = JSON.parse(readFileSync(join(root, "node_modules/@gltf-transform/core/package.json"), "utf8")) as { version: string };
  return { blender: tc.blender, node: process.versions.node, gltfTransform: pkg.version };
}

interface Probed {
  lod: Lod;
  nodes: string[];
  extensions: string[];
}

// dist/simplify.json is written by scripts/optimize.ts buildAll: one SimplifierRecord per output path.
function readSimplifyLog(distDir: string): Record<string, SimplifierRecord> {
  const path = join(distDir, "simplify.json");
  if (!existsSync(path)) throw new Error(`${path} is missing; run make optimize`);
  return JSON.parse(readFileSync(path, "utf8")) as Record<string, SimplifierRecord>;
}

// dist/scale.json is written by scripts/optimize.ts buildAll: the uniform scale per Tripo3D prop id.
function readScaleLog(distDir: string, props: string[]): Record<string, number> {
  const path = join(distDir, "scale.json");
  if (!existsSync(path)) throw new Error(`${path} is missing; run make optimize`);
  const log = JSON.parse(readFileSync(path, "utf8")) as Record<string, unknown>;
  for (const [id, v] of Object.entries(log)) {
    if (!props.includes(id)) throw new Error(`scale.json: ${id} is not a prop in config/budget.yaml`);
    if (typeof v !== "number" || !(v > 0) || !Number.isFinite(v)) throw new Error(`scale.json: ${id} must be a number > 0`);
  }
  return log as Record<string, number>;
}

async function probe(distDir: string, level: number, path: string, log: Record<string, SimplifierRecord>): Promise<Probed> {
  const simplifier = log[path];
  if (!simplifier) throw new Error(`simplify.json has no record for ${path}; run make optimize`);
  const file = join(distDir, path);
  const doc = await readGlb(file);
  const r = doc.getRoot();
  return {
    lod: { level, path, bytes: statSync(file).size, triangles: countTriangles(doc), simplifier },
    nodes: r.listNodes().map((n) => n.getName()),
    extensions: [...r.listExtensionsUsed(), ...r.listExtensionsRequired()].map((e) => e.extensionName),
  };
}

function readSplash(distDir: string): Manifest["splash"] {
  const path = splashFile("light");
  const bytes = readFileSync(join(distDir, path));
  const dark = splashFile("dark");
  const json = JSON.parse(Buffer.from(unzipSync(new Uint8Array(bytes))["a/splash.json"] as Uint8Array).toString("utf8")) as {
    markers: { cm: string; tm: number; dr: number }[];
  };
  const prov = splashProvenance() as unknown as Manifest["splash"]["provenance"];
  return {
    path,
    bytes: bytes.byteLength,
    dark: { path: dark, bytes: statSync(join(distDir, dark)).size },
    markers: json.markers.map((m) => ({ name: m.cm, start: m.tm, end: m.tm + m.dr })),
    reducedMotionFrame: 72,
    provenance: { ...prov, script: "scripts/splash/build.ts" },
  };
}

// The finished files are inputs (raw/characters/): their originals are not in the repository.
const CHARACTER: Provenance = {
  generator: "character-script",
  script: "src/characters/oc-01/pack.ts",
  references: ["https://github.com/Mesh2Motion/mesh2motion-app", STUDIO_URL],
  license: CHARACTER_LICENSE,
  credits: [
    "Original character oc-01 by didapatria, parts generated with Tripo3D.",
    "Names and axes of the bones: Mesh2Motion (CC0).",
    "The data used in this project was obtained from mocap.cs.cmu.edu. The database was created with funding from NSF EIA-0196217.",
  ],
};

async function characterAsset(distDir: string, id: string, files: number): Promise<{ asset: Asset; extensions: string[] }> {
  const extensions = new Set<string>();
  const lods: Lod[] = [];
  for (let level = 0; level < files; level++) {
    const path = characterFile(id, level);
    if (!existsSync(join(distDir, path))) throw new Error(`${path} is missing; run make characters`);
    const doc = await readGlb(join(distDir, path));
    for (const e of doc.getRoot().listExtensionsRequired()) extensions.add(e.extensionName);
    lods.push({ level, path, bytes: statSync(join(distDir, path)).size, triangles: finestTriangles(doc), simplifier: { mode: "none", error: null, target: null, reached: null } });
  }
  return { asset: { id, kind: "character", lods, provenance: CHARACTER }, extensions: [...extensions] };
}

export async function buildManifest(distDir: string, base: string = root): Promise<Manifest> {
  const budget = loadSourced(join(base, "config/budget.yaml")).plain as { props: Record<string, unknown>; character_bytes: Record<string, number[]> };
  const extensions = new Set<string>();
  const collect = (p: Probed): Lod => {
    for (const e of p.extensions) extensions.add(e);
    return p.lod;
  };

  const log = readSimplifyLog(distDir);
  const scales = readScaleLog(distDir, Object.keys(budget.props));
  const shell = await probe(distDir, 0, "shell.glb", log);
  const sign = await probe(distDir, 0, "signage.glb", log);
  const shellNodes = shell.nodes.filter((n) => (FACILITY.test(n) || n.startsWith("SHELL-")) && !/^SHELL-baffle-\d+$/.test(n) && !n.endsWith("-instances"));
  const shellUrls = urlsIn(join(base, "params/shell.yaml"));
  const signUrls = urlsIn(join(base, "params/signage.yaml"));
  if (signUrls.length === 0) throw new Error("params/signage.yaml has no source URLs for signage provenance");

  const assets: Asset[] = [
    {
      id: "shell",
      kind: "shell",
      lods: [collect(shell)],
      nodes: [...new Set(shellNodes)].sort(),
      provenance: { generator: "blender-script", script: "scripts/blender/shell.py", references: shellUrls, params: "params/shell.yaml" },
    },
    {
      id: "signage",
      kind: "signage",
      lods: [collect(sign)],
      nodes: [...new Set(sign.nodes.filter((n) => n.startsWith("SIGN-")))].sort(),
      provenance: {
        generator: "signage-script",
        script: "scripts/signage/build.ts",
        references: signUrls,
        params: "params/signage.yaml",
      },
    },
  ];
  for (const id of Object.keys(budget.props).sort()) {
    const lods: Lod[] = [];
    for (let level = 0; level < LOD_COUNT; level++) lods.push(collect(await probe(distDir, level, `props/${id}.lod${level}.glb`, log)));
    const provenance = propProvenance(base, id);
    await addNoseFit(distDir, `props/${id}.lod0.glb`, id, provenance);
    const scale = scales[id];
    if (provenance.generator === "tripo3d" && scale === undefined) throw new Error(`scale.json has no uniform scale for Tripo3D prop ${id}; run make optimize`);
    if (provenance.generator !== "tripo3d" && scale !== undefined) throw new Error(`scale.json scales ${id}, which is not a Tripo3D prop; run make optimize`);
    assets.push({ id, kind: "prop", lods, ...(scale === undefined ? {} : { uniformScale: scale }), provenance });
  }

  for (const [id, limits] of Object.entries(budget.character_bytes)) {
    const { asset, extensions: used } = await characterAsset(distDir, id, limits.length);
    for (const e of used) extensions.add(e);
    assets.push(asset);
  }

  const splash = readSplash(distDir);
  const payloadBytes = assets.reduce((s, a) => s + a.lods.reduce((t, l) => t + l.bytes, 0), 0) + splash.bytes + splash.dark.bytes;
  return {
    schemaVersion: 1,
    generatedBy: toolchain(base),
    disclaimer: DISCLAIMER,
    payloadBytes,
    assets,
    splash,
    requiredExtensions: [...extensions].sort(),
  };
}

export async function writeManifest(distDir: string, base: string = root): Promise<Manifest> {
  const manifest = await buildManifest(distDir, base);
  const issues = validateManifest(manifest);
  if (issues.length > 0) throw new Error(`manifest invalid: ${issues.join("; ")}`);
  writeFileSync(join(distDir, "manifest.json"), `${JSON.stringify(manifest, null, 2)}\n`);
  return manifest;
}

export function listPaths(m: Manifest): { path: string; bytes: number }[] {
  return [...m.assets.flatMap((a) => a.lods.map((l) => ({ path: l.path, bytes: l.bytes }))), { path: m.splash.path, bytes: m.splash.bytes }, m.splash.dark];
}

export function checkFiles(distDir: string, m: Manifest): string[] {
  const issues: string[] = [];
  for (const { path, bytes } of listPaths(m)) {
    const file = join(distDir, path);
    if (!existsSync(file)) issues.push(`missing file ${path}`);
    else if (statSync(file).size !== bytes) issues.push(`${path}: manifest says ${bytes} bytes, file is ${statSync(file).size}`);
  }
  const sum = listPaths(m).reduce((s, p) => s + p.bytes, 0);
  if (sum !== m.payloadBytes) issues.push(`payloadBytes ${m.payloadBytes} != sum of listed files ${sum}`);
  return issues;
}

export function readManifest(distDir: string): unknown {
  return JSON.parse(readFileSync(join(distDir, "manifest.json"), "utf8"));
}

if (import.meta.main) {
  const [cmd, dist = "dist"] = process.argv.slice(2);
  try {
    if (cmd === "write") {
      const m = await writeManifest(dist);
      console.log(`OK: ${join(dist, "manifest.json")} payload ${m.payloadBytes} bytes`);
    } else if (cmd === "validate") {
      const m = readManifest(dist);
      const issues = [...validateManifest(m), ...(validateManifest(m).length === 0 ? checkFiles(dist, m as Manifest) : [])];
      if (issues.length > 0) {
        for (const i of issues) console.error(i);
        process.exit(1);
      }
      console.log("OK: manifest valid, paths exist, bytes match");
    } else {
      console.error("usage: node scripts/manifest.ts write|validate [dist]");
      process.exit(2);
    }
  } catch (err) {
    console.error(err instanceof Error ? err.message : err);
    process.exit(1);
  }
}
