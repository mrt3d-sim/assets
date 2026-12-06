// Spend-capped Tripo3D runner (ASSET-03). One prop per invocation; dry run unless --live.
// Never part of `make all`: generation is not deterministic and costs credits.
import { existsSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { basename, join } from "node:path";
import { COMPOSITES, scriptedPropIds } from "../lib/scripted.ts";
import { type TripoClient, TripoError, createClient, makeRedactor } from "./client.ts";
import { CAP_CREDITS, type PropConfig, configHash, estimateAll, estimateCredits, formatEstimate, isStudioConfig, loadPropConfig } from "./estimate.ts";

// rejected: the API succeeded and credits were charged, but the owner rejected the output (reason says why).
export type LedgerStatus = "queued" | "running" | "success" | "failed" | "unknown" | "rejected";

export interface LedgerTask {
  taskId: string | null;
  prop: string;
  // Absent = API runner. studio = Tripo Studio MCP (scripts/tripo/studio.ts intake), a separate credit balance.
  channel?: "studio";
  type: PropConfig["type"];
  model: string;
  textureModel: string;
  configHash: string;
  status: LedgerStatus;
  apiStatus?: string;
  estimate: number;
  credits: number;
  date?: string;
  reason?: string;
  settings?: Record<string, unknown>;
  idempotencyKey?: string;
}

export interface LedgerFile {
  capCredits: number;
  studioCapCredits?: number;
  tasks: LedgerTask[];
}

export interface Ledger {
  data: LedgerFile;
  save(): void;
}

export interface RunResult {
  outcome: "dry-run" | "success" | "refused" | "stopped";
  reason?: string;
  taskIds: string[];
  credits: number;
}

export interface RunDeps {
  base: string;
  client: TripoClient;
  ledger: Ledger;
  now(): number;
  sleep(ms: number): Promise<void>;
  log(line: string): void;
  pollTimeoutMs?: number;
}

const POLL_MS = 2000;
const POLL_TIMEOUT_MS = 20 * 60 * 1000;
const MAX_POLL_ERRORS = 3;
const UNRESOLVED: LedgerStatus[] = ["queued", "running", "unknown"];
const FAILED_API = new Set(["failed", "cancelled", "banned", "expired", "unknown"]);
// Create errors with these HTTP statuses mean the request was rejected; anything else is an unknown outcome.
const KNOWN_REFUSAL = new Set([400, 401, 403, 404, 422]);
const root = join(import.meta.dirname, "../..");

export function atomicWrite(path: string, data: string | Uint8Array): void {
  const tmp = `${path}.tmp-${process.pid}`;
  try {
    writeFileSync(tmp, data);
    renameSync(tmp, path);
  } catch (err) {
    rmSync(tmp, { force: true });
    throw err;
  }
}

export function fileLedger(path: string): Ledger {
  const data = JSON.parse(readFileSync(path, "utf8")) as LedgerFile;
  data.tasks ??= [];
  const bad = data.tasks.find((t) => t.status === "rejected" && !t.reason?.trim());
  if (bad) throw new Error(`${path}: rejected task ${bad.taskId} needs a reason`);
  return { data, save: () => atomicWrite(path, `${JSON.stringify(data, null, 2)}\n`) };
}

// API credits that count toward the cap: consumed by successful tasks, plus every unresolved task
// (create outcome unknown, or still queued/running) at its estimate. Failed tasks are not charged; rejected ones were.
// Studio tasks use a separate balance (studio.ts studioSpent).
export function spentCredits(tasks: LedgerTask[]): number {
  return tasks.filter((t) => t.channel !== "studio").reduce((s, t) => s + (t.status === "success" || t.status === "rejected" ? t.credits : UNRESOLVED.includes(t.status) ? t.estimate : 0), 0);
}

function trailingFailures(tasks: LedgerTask[], hash: string): number {
  let n = 0;
  for (let i = tasks.length - 1; i >= 0 && tasks[i]?.status === "failed" && tasks[i]?.configHash === hash; i--) n++;
  return n;
}

interface Gate {
  cfg: PropConfig;
  hash: string;
  estimate: number;
  ledger: LedgerFile;
  glbExists: boolean;
  regenerate: boolean;
}

function localRefusal({ cfg, hash, estimate, ledger, glbExists, regenerate }: Gate): { outcome: "refused" | "stopped"; reason: string } | null {
  const mine = ledger.tasks.filter((t) => t.prop === cfg.id);
  const open = mine.find((t) => UNRESOLVED.includes(t.status));
  if (open) return { outcome: "refused", reason: `task ${open.taskId ?? "(no id, create outcome unknown)"} for ${cfg.id} is unresolved (${open.status}); ask the owner before any new create` };
  const won = mine.filter((t) => t.status === "success");
  if (won.length > 0 && !glbExists) return { outcome: "stopped", reason: `ledger has a successful task for ${cfg.id} but raw/props/${cfg.id}.glb is missing (download failed?); ask the owner, no new paid task` };
  if (won.length > 0 && !regenerate) return { outcome: "refused", reason: `${cfg.id} is already generated (task ${won[won.length - 1]?.taskId}); pass --regenerate to spend credits on a new one` };
  if (trailingFailures(mine, hash) >= 2) return { outcome: "stopped", reason: `two consecutive failures for ${cfg.id}; stop and ask the owner` };
  if (mine.length >= cfg.max_attempts) return { outcome: "refused", reason: `max_attempts ${cfg.max_attempts} reached for ${cfg.id} (${mine.length} ledger tasks)` };
  const cap = Math.min(ledger.capCredits ?? CAP_CREDITS, CAP_CREDITS);
  const spent = spentCredits(ledger.tasks);
  if (spent + estimate > cap) return { outcome: "refused", reason: `spend cap: spent ${spent} + estimate ${estimate} > cap ${cap}` };
  return null;
}

// Request body for POST /v3/generation/<type> (the type is the endpoint path, not a body field). Images
// are added by resolveImages: image-to-model `input`, multiview-to-model `inputs: [{front}, {left}, …]`.
export function planBody(cfg: PropConfig): Record<string, unknown> {
  const body: Record<string, unknown> = {
    model: cfg.model,
    texture_version: cfg.texture_version,
    texture: cfg.texture ?? true,
    pbr: cfg.pbr,
    texture_quality: cfg.texture_quality,
    geometry_quality: cfg.geometry_quality,
    smart_low_poly: cfg.smart_low_poly,
    face_limit: cfg.face_limit,
    auto_size: cfg.auto_size,
  };
  if (cfg.quad) body.quad = true;
  if (cfg.prompt) body.prompt = cfg.prompt;
  return body;
}

async function resolveImages(cfg: PropConfig, base: string, client: TripoClient | null): Promise<Record<string, unknown>> {
  const one = async (url: string): Promise<string> => {
    if (/^https:\/\//.test(url)) return url;
    if (!client) return `<file_token of ${url}>`;
    return client.upload(readFileSync(join(base, url)), basename(url));
  };
  if (cfg.type === "image_to_model") return { input: await one((cfg.references[0] as PropConfig["references"][number]).url) };
  if (cfg.type === "multiview_to_model") {
    const inputs: Record<string, string>[] = [];
    for (const role of ["front", "left", "back", "right"] as const) {
      const ref = cfg.references.find((x) => x.role === role);
      if (ref) inputs.push({ [role]: await one(ref.url) });
    }
    return { inputs };
  }
  return {};
}

function isKnownRefusal(err: unknown): err is TripoError {
  return err instanceof TripoError && err.httpStatus !== null && KNOWN_REFUSAL.has(err.httpStatus);
}

const message = (err: unknown): string => (err instanceof Error ? err.message : String(err));

type PollEnd = { kind: "success"; modelUrl?: string; credits: number | null } | { kind: "failed"; apiStatus: string } | { kind: "stopped"; reason: string };

function unresolved(task: LedgerTask, deps: RunDeps, why: string): PollEnd {
  task.apiStatus = task.status;
  task.status = "unknown";
  deps.ledger.save();
  return { kind: "stopped", reason: `${why}; recorded as unknown (counted at estimate), ask the owner (do not resubmit)` };
}

async function poll(task: LedgerTask, deps: RunDeps): Promise<PollEnd> {
  const deadline = deps.now() + (deps.pollTimeoutMs ?? POLL_TIMEOUT_MS);
  let errors = 0;
  for (;;) {
    await deps.sleep(POLL_MS);
    if (deps.now() > deadline) return unresolved(task, deps, `poll timed out for task ${task.taskId}`);
    let st;
    try {
      st = await deps.client.getTask(task.taskId as string);
      errors = 0;
    } catch (err) {
      deps.log(`poll error: ${message(err)}`);
      if (++errors >= MAX_POLL_ERRORS) return unresolved(task, deps, `polling task ${task.taskId} failed ${errors} times`);
      continue;
    }
    if (st.status === "success") return { kind: "success", modelUrl: st.modelUrl, credits: st.credits };
    if (FAILED_API.has(st.status)) return { kind: "failed", apiStatus: st.status };
    if ((st.status === "queued" || st.status === "running") && st.status !== task.status) {
      task.status = st.status;
      deps.ledger.save();
    }
    deps.log(`task ${task.taskId}: ${st.status}`);
  }
}

async function fetchGlb(id: string, url: string, deps: RunDeps): Promise<string> {
  const bytes = await deps.client.download(url);
  if (bytes.length < 12 || bytes.subarray(0, 4).toString("latin1") !== "glTF") throw new Error(`download for ${id} is not a GLB (missing 'glTF' magic)`);
  const out = join(deps.base, "raw/props", `${id}.glb`);
  atomicWrite(out, bytes);
  return out;
}

// Scripted props and ids without props/<id>.yaml are refused before anything else (no network call).
function notTripo(base: string, id: string): string | null {
  if (scriptedPropIds(base).includes(id)) {
    const nose = COMPOSITES[id]?.nose;
    return `${id} is a scripted Blender prop (params/props.yaml, scripts/blender/props.py), not generated with Tripo3D${nose ? `; only its part ${nose} has a Tripo3D config` : ""}`;
  }
  if (!/^[a-z0-9-]+$/.test(id) || !existsSync(join(base, "props", `${id}.yaml`))) return `${id} has no Tripo3D config props/${id}.yaml`;
  if (isStudioConfig(base, id)) return `${id} is a Tripo Studio config (channel: studio): generated through the Studio MCP, recorded with scripts/tripo/studio.ts intake`;
  return null;
}

export async function runProp(id: string, deps: RunDeps, opts: { live: boolean; regenerate?: boolean }): Promise<RunResult> {
  const skip = notTripo(deps.base, id);
  if (skip) {
    deps.log(`refused: ${skip}`);
    return { outcome: "refused", reason: skip, taskIds: [], credits: 0 };
  }
  const cfg = loadPropConfig(deps.base, id);
  const estimate = estimateCredits(cfg);
  const hash = configHash(cfg);
  const ledger = deps.ledger.data;
  const taskIds: string[] = [];
  let credits = 0;
  const done = (outcome: RunResult["outcome"], reason?: string): RunResult => {
    if (reason) deps.log(`${outcome}: ${reason}`);
    return { outcome, reason, taskIds, credits };
  };

  deps.log(`prop ${id}: ${cfg.type}, texture ${cfg.texture === false ? "none" : cfg.texture_quality}, estimate ${estimate} credits/attempt, max_attempts ${cfg.max_attempts}`);
  deps.log(`config sha256 ${hash}`);
  deps.log(`POST /v3/generation/${cfg.type.replaceAll("_", "-")} body ${JSON.stringify({ ...planBody(cfg), ...(await resolveImages(cfg, deps.base, null)) })}`);
  for (const r of cfg.references) deps.log(`reference ${r.role}: ${r.url} (${r.license})`);

  const gate = (): Gate => ({ cfg, hash, estimate, ledger, glbExists: existsSync(join(deps.base, "raw/props", `${id}.glb`)), regenerate: opts.regenerate === true });
  if (!opts.live) {
    const block = localRefusal(gate());
    deps.log(block ? `dry run: a live run would be ${block.outcome}: ${block.reason}` : `dry run: cap OK (spent ${spentCredits(ledger.tasks)}), balance checked only with --live`);
    return done("dry-run");
  }

  for (;;) {
    const block = localRefusal(gate());
    if (block) return done(block.outcome, block.reason);

    let bal;
    try {
      bal = await deps.client.balance();
    } catch (err) {
      return done("stopped", `balance check failed: ${message(err)}`);
    }
    const available = bal.balance - bal.frozen;
    if (available < estimate) return done("refused", `balance ${bal.balance} − frozen ${bal.frozen} = ${available} < estimate ${estimate}`);

    const body = { ...planBody(cfg), ...(await resolveImages(cfg, deps.base, deps.client)) };
    const entry: LedgerTask = {
      taskId: null,
      prop: id,
      type: cfg.type,
      model: cfg.model,
      textureModel: cfg.texture_version,
      configHash: hash,
      status: "queued",
      estimate,
      credits: 0,
      date: new Date(deps.now()).toISOString().slice(0, 10),
    };
    try {
      entry.taskId = await deps.client.createTask(cfg.type, body);
    } catch (err) {
      if (isKnownRefusal(err)) {
        if (err.code === 2010) return done("stopped", `insufficient credit (HTTP 403 code 2010); ask the owner`);
        return done("stopped", `create refused: ${err.message}`);
      }
      entry.status = "unknown";
      ledger.tasks.push(entry);
      deps.ledger.save();
      return done("stopped", `create outcome unknown (${message(err)}); recorded as unknown, not resubmitted; ask the owner`);
    }
    ledger.tasks.push(entry);
    deps.ledger.save();
    taskIds.push(entry.taskId);
    deps.log(`created task ${entry.taskId}`);

    const end = await poll(entry, deps);
    if (end.kind === "stopped") return done("stopped", end.reason);
    if (end.kind === "failed") {
      entry.status = "failed";
      entry.apiStatus = end.apiStatus;
      entry.credits = 0;
      deps.ledger.save();
      deps.log(`task ${entry.taskId} ended ${end.apiStatus} (0 credits)`);
      continue;
    }
    entry.status = "success";
    if (end.credits === null) deps.log(`task ${entry.taskId}: credits_consumed missing; recording the estimate ${estimate}`);
    entry.credits = end.credits ?? estimate;
    credits += entry.credits;
    deps.ledger.save();
    if (!end.modelUrl) return done("stopped", `task ${entry.taskId} succeeded without output.model_url; ask the owner`);
    try {
      const out = await fetchGlb(id, end.modelUrl, deps);
      deps.log(`wrote ${out} (${entry.credits} credits)`);
    } catch (err) {
      return done("stopped", `task ${entry.taskId} succeeded but the model could not be saved: ${message(err)}; ask the owner`);
    }
    return done("success");
  }
}

function usage(): never {
  console.error("usage: node scripts/tripo/runner.ts --estimate | --prop <id> [--live [--regenerate]]");
  process.exit(2);
}

async function main(argv: string[]): Promise<number> {
  if (argv.length === 1 && argv[0] === "--estimate") {
    const est = estimateAll(root);
    console.log(formatEstimate(est));
    const spent = spentCredits(fileLedger(join(root, "raw/props/ledger.json")).data.tasks);
    console.log(`spent so far (ledger, every task incl. scripted props): ${spent} credits; ${CAP_CREDITS - spent} left under the cap`);
    if (spent + est.worst > CAP_CREDITS) {
      console.error(`spent ${spent} + worst case ${est.worst} > cap ${CAP_CREDITS}: lower max_attempts or texture quality`);
      return 1;
    }
    return 0;
  }
  const live = argv.includes("--live");
  const regenerate = argv.includes("--regenerate");
  const rest = argv.filter((a) => a !== "--live" && a !== "--regenerate");
  if (rest.length !== 2 || rest[0] !== "--prop" || !rest[1]) usage();
  const id = rest[1];
  const skip = notTripo(root, id);
  if (skip) {
    console.log(`refused: ${skip}`);
    return 1;
  }
  const apiKey = live ? (process.env.TRIPO_API_KEY ?? "") : "";
  if (live && !apiKey) {
    console.error("TRIPO_API_KEY is not set (put it in .env; make props loads it)");
    return 1;
  }
  const redact = makeRedactor(apiKey);
  const offline = (async () => {
    throw new Error("dry run must not use the network");
  }) as typeof fetch;
  try {
    const client = createClient({ apiKey, fetch: live ? globalThis.fetch : offline });
    const ledger = fileLedger(join(root, "raw/props/ledger.json"));
    const r = await runProp(
      id,
      { base: root, client, ledger, now: Date.now, sleep: (ms) => new Promise((res) => setTimeout(res, ms)), log: (l) => console.log(redact(l)) },
      { live, regenerate },
    );
    console.log(live ? `result: ${r.outcome}` : "dry run: no request sent");
    return r.outcome === "success" || r.outcome === "dry-run" ? 0 : 1;
  } catch (err) {
    console.error(redact(message(err)));
    return 1;
  }
}

if (import.meta.main) process.exit(await main(process.argv.slice(2)));
