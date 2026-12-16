// Tripo Studio MCP intake (ADR 0001 amendment, 2026-12-06). Generation happens in a Claude Code session
// through the Studio MCP server; this script only prints the recorded request and records the result:
// it copies the exported triangle GLB to raw/props/<id>.glb and appends a ledger entry. Never part of `make all`.
// Usage: node scripts/tripo/studio.ts plan <id>
//        node scripts/tripo/studio.ts intake <id> --task <uuid> --glb <path> --credits <n> [--date YYYY-MM-DD]
import { createHash } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { Primitive } from "@gltf-transform/core";
import { parse } from "yaml";
import { readGlb } from "../lib/gltf.ts";
import { type Orientation, type PropConfig, canonical, faceBudget, isStudioConfig, loadPropConfig, validateOrientation } from "./estimate.ts";
import { type MeshEdits, validateMeshEdits } from "../mesh-edit.ts";
import { type TextureEdits, validateTextureEdits } from "../texture-edit.ts";
import { type LedgerTask, atomicWrite, fileLedger } from "./runner.ts";

// Decisions 84/85: Studio credit cap 1,795 in total (a session cap is set by the owner on top of it).
export const STUDIO_CAP_CREDITS = 1795;
export const STUDIO_URL = "https://studio.tripo3d.ai";
const TOOLS = ["tripo_text_to_model"] as const;
const FAMILIES = ["hd", "smart_mesh"];
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

export interface StudioConfig {
  id: string;
  channel: "studio";
  tool: (typeof TOOLS)[number];
  // Studio's model label (e.g. "H3.5 Preview"); the exact version is request.model_version.
  model: string;
  prompt: string;
  // MCP tool arguments except prompt_text and idempotency_key, sent as recorded.
  request: Record<string, unknown>;
  face_budget: number;
  credits_estimate: number;
  max_attempts: number;
  // Post-processing only (scripts/optimize.ts), set after the raw model is inspected; required for intake.
  orientation?: Orientation;
  // Post-processing only (scripts/texture-edit.ts, applied by optimize; not in the config hash).
  texture_edits?: TextureEdits;
  // Post-processing only (scripts/mesh-edit.ts, applied by optimize; not in the config hash).
  mesh_edits?: MeshEdits;
}

export function validateStudioConfig(cfg: StudioConfig, id: string): string[] {
  const e: string[] = [];
  if (cfg.id !== id) e.push(`id "${cfg.id}" does not match file name "${id}"`);
  if (cfg.channel !== "studio") e.push(`channel must be studio, got ${JSON.stringify(cfg.channel)}`);
  if (!TOOLS.includes(cfg.tool)) e.push(`tool must be one of ${TOOLS.join(", ")} (text prompts only, platform decision 82)`);
  if (typeof cfg.model !== "string" || cfg.model.trim() === "") e.push("model (Studio label) must be a non-empty string");
  if (typeof cfg.prompt !== "string" || [...cfg.prompt].length < 1 || [...cfg.prompt].length > 2000) e.push("prompt must be 1..2000 characters");
  const r = cfg.request;
  if (typeof r !== "object" || r === null || Array.isArray(r)) e.push("request must be a map of MCP arguments");
  else {
    for (const k of ["prompt_text", "idempotency_key"]) if (k in r) e.push(`request.${k} is set by the script, not the config`);
    if (!FAMILIES.includes(r.family as string)) e.push(`request.family must be one of ${FAMILIES.join(", ")}`);
    if (typeof r.model_version !== "string" || r.model_version === "") e.push("request.model_version must be pinned");
    if (typeof r.texture !== "boolean") e.push("request.texture must be true or false");
  }
  if (!Number.isInteger(cfg.face_budget) || cfg.face_budget < 1) e.push("face_budget must be a positive integer (triangles after make optimize)");
  if (!Number.isInteger(cfg.credits_estimate) || cfg.credits_estimate < 1) e.push("credits_estimate must be a positive integer");
  if (!Number.isInteger(cfg.max_attempts) || cfg.max_attempts < 1 || cfg.max_attempts > 2) e.push("max_attempts must be 1..2 (platform decision 84)");
  if (cfg.orientation !== undefined) e.push(...validateOrientation(cfg.orientation));
  if (cfg.texture_edits !== undefined) e.push(...validateTextureEdits(cfg.texture_edits));
  if (cfg.mesh_edits !== undefined) e.push(...validateMeshEdits(cfg.mesh_edits));
  return e;
}

export function loadStudioConfig(base: string, id: string): StudioConfig {
  if (!/^[a-z0-9-]+$/.test(id)) throw new Error(`invalid prop id "${id}"`);
  const cfg = parse(readFileSync(join(base, "props", `${id}.yaml`), "utf8")) as StudioConfig;
  const issues = validateStudioConfig(cfg, id);
  let budgeted: number | undefined;
  try {
    budgeted = faceBudget(base, id).budget;
  } catch {
    budgeted = undefined; // A/B candidates are not in config/budget.yaml until the owner picks one.
  }
  if (budgeted !== undefined && cfg.face_budget !== budgeted) issues.push(`face_budget ${cfg.face_budget} does not match config/budget.yaml faces ${budgeted}`);
  if (issues.length > 0) throw new Error(`props/${id}.yaml: ${issues.join("; ")}`);
  return cfg;
}

// What optimize, budget and manifest need from either channel's config.
export interface PropSource {
  channel: "api" | "studio";
  orientation: Orientation | undefined;
  references: PropConfig["references"];
  textureEdits?: TextureEdits;
  meshEdits?: MeshEdits;
}

export function loadPropSource(base: string, id: string): PropSource {
  if (isStudioConfig(base, id)) {
    const cfg = loadStudioConfig(base, id);
    return { channel: "studio", orientation: cfg.orientation, references: [], ...(cfg.texture_edits ? { textureEdits: cfg.texture_edits } : {}), ...(cfg.mesh_edits ? { meshEdits: cfg.mesh_edits } : {}) };
  }
  return { channel: "api", orientation: loadPropConfig(base, id).orientation, references: loadPropConfig(base, id).references };
}

export function studioHash(cfg: StudioConfig): string {
  const { tool, model, prompt, request } = cfg;
  return createHash("sha256").update(JSON.stringify(canonical({ tool, model, prompt, request }))).digest("hex");
}

export function studioRequest(cfg: StudioConfig, idempotencyKey: string): Record<string, unknown> {
  return { ...cfg.request, prompt_text: cfg.prompt, idempotency_key: idempotencyKey };
}

const charged = (t: LedgerTask): boolean => t.status === "success" || t.status === "rejected";

export function studioSpent(tasks: LedgerTask[]): number {
  return tasks.filter((t) => t.channel === "studio" && charged(t)).reduce((s, t) => s + t.credits, 0);
}

const attemptsOf = (tasks: LedgerTask[], id: string): number => tasks.filter((t) => t.channel === "studio" && t.prop === id).length;

export const idempotencyKey = (id: string, attempt: number): string => `${id}-${attempt}`;

async function triangleGlb(path: string): Promise<void> {
  const bytes = readFileSync(path);
  if (bytes.length < 12 || bytes.subarray(0, 4).toString("latin1") !== "glTF") throw new Error(`${path} is not a GLB (missing 'glTF' magic); export the model as glb`);
  const doc = await readGlb(path);
  const prims = doc.getRoot().listMeshes().flatMap((m) => m.listPrimitives());
  if (prims.length === 0) throw new Error(`${path} has no mesh`);
  if (prims.some((p) => p.getMode() !== Primitive.Mode.TRIANGLES)) throw new Error(`${path} is not a triangle mesh; export with triangle topology`);
}

export interface IntakeArgs {
  taskId: string;
  glb: string;
  credits: number;
  date: string;
}

// Records the ledger entry first (the credits are spent either way), then the raw model.
export async function intake(base: string, id: string, a: IntakeArgs): Promise<LedgerTask> {
  const cfg = loadStudioConfig(base, id);
  if (!cfg.orientation) throw new Error(`props/${id}.yaml needs orientation (front, rawFront) before intake; inspect the raw model first`);
  if (!UUID.test(a.taskId)) throw new Error(`task id must be a Studio task UUID, got ${a.taskId}`);
  if (!Number.isInteger(a.credits) || a.credits < 0) throw new Error(`credits must be an integer >= 0, got ${a.credits}`);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(a.date)) throw new Error(`date must be YYYY-MM-DD, got ${a.date}`);
  const ledger = fileLedger(join(base, "raw/props/ledger.json"));
  const tasks = ledger.data.tasks;
  if (tasks.some((t) => t.taskId === a.taskId)) throw new Error(`task ${a.taskId} is already in the ledger`);
  const attempt = attemptsOf(tasks, id) + 1;
  if (attempt > cfg.max_attempts) throw new Error(`max_attempts ${cfg.max_attempts} reached for ${id}`);
  const cap = Math.min(ledger.data.studioCapCredits ?? STUDIO_CAP_CREDITS, STUDIO_CAP_CREDITS);
  const spent = studioSpent(tasks);
  if (spent + a.credits > cap) throw new Error(`Studio cap: spent ${spent} + ${a.credits} > cap ${cap}`);
  await triangleGlb(a.glb);
  const entry: LedgerTask = {
    taskId: a.taskId,
    prop: id,
    channel: "studio",
    type: "text_to_model",
    model: cfg.model,
    textureModel: cfg.model,
    settings: cfg.request,
    idempotencyKey: idempotencyKey(id, attempt),
    configHash: studioHash(cfg),
    status: "success",
    estimate: cfg.credits_estimate,
    credits: a.credits,
    date: a.date,
  };
  tasks.push(entry);
  ledger.save();
  atomicWrite(join(base, "raw/props", `${id}.glb`), readFileSync(a.glb));
  return entry;
}

function flag(argv: string[], name: string): string | undefined {
  const i = argv.indexOf(name);
  return i >= 0 ? argv[i + 1] : undefined;
}

async function main(argv: string[]): Promise<number> {
  const root = join(import.meta.dirname, "../..");
  const [cmd, id] = argv;
  if (!id || (cmd !== "plan" && cmd !== "intake")) {
    console.error("usage: studio.ts plan <id> | intake <id> --task <uuid> --glb <path> --credits <n> [--date YYYY-MM-DD]");
    return 2;
  }
  try {
    if (cmd === "plan") {
      const cfg = loadStudioConfig(root, id);
      const tasks = fileLedger(join(root, "raw/props/ledger.json")).data.tasks;
      const attempt = attemptsOf(tasks, id) + 1;
      console.log(`prop ${id}: ${cfg.tool}, model ${cfg.model}, attempt ${attempt}/${cfg.max_attempts}, reference estimate ${cfg.credits_estimate} Studio credits`);
      console.log(`config sha256 ${studioHash(cfg)}`);
      console.log(JSON.stringify(studioRequest(cfg, idempotencyKey(id, attempt)), null, 2));
      console.log(`Studio spent so far (ledger): ${studioSpent(tasks)} of ${STUDIO_CAP_CREDITS}`);
      if (attempt > cfg.max_attempts) {
        console.error(`max_attempts ${cfg.max_attempts} reached`);
        return 1;
      }
      return 0;
    }
    const taskId = flag(argv, "--task");
    const glb = flag(argv, "--glb");
    const credits = Number(flag(argv, "--credits"));
    if (!taskId || !glb || !existsSync(glb)) throw new Error("intake needs --task <uuid>, --glb <existing path> and --credits <n>");
    const e = await intake(root, id, { taskId, glb, credits, date: flag(argv, "--date") ?? new Date().toISOString().slice(0, 10) });
    console.log(`wrote raw/props/${id}.glb; ledger: ${e.taskId} ${e.credits} credits, key ${e.idempotencyKey}`);
    return 0;
  } catch (err) {
    console.error(err instanceof Error ? err.message : String(err));
    return 1;
  }
}

if (import.meta.main) process.exit(await main(process.argv.slice(2)));
