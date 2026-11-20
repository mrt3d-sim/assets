// Read-only Tripo3D response inspector: prints the JSON shape (key paths and value types) of
// GET /v3/tasks/{id} and GET /v3/account/balance. Values are hidden except credit/balance numbers and
// enum-like strings; URL query strings are redacted. Never creates a task.
// Usage: node --env-file-if-exists=.env scripts/tripo/inspect.ts <task-id>
import { createClient, makeRedactor } from "./client.ts";

const SHOWN_NUMBERS = /(^code$|credit|balance|frozen)/i;
const SHOWN_STRINGS = new Set(["status", "type", "model_version", "texture_version", "model", "message"]);
const SAFE_ENUM = /^[A-Za-z0-9_.-]{1,40}$/;

function describeString(key: string, v: string): string {
  if (/^https?:\/\//.test(v)) {
    const [head, query] = v.split("?");
    const scheme = v.startsWith("https") ? "https" : "http";
    const shown = (head as string).replace(/\/tcli_[A-Za-z0-9]+\//, "/tcli_[redacted]/");
    return `string (${scheme} URL ${shown}${query === undefined ? "" : "?[query redacted]"})`;
  }
  if (SHOWN_STRINGS.has(key) && SAFE_ENUM.test(v)) return `string = ${v}`;
  return "string";
}

export function describeShape(value: unknown, path = ""): string[] {
  const key = path.split(/[.[\]]/).filter(Boolean).at(-1) ?? "";
  if (value === null) return [`${path}: null`];
  if (Array.isArray(value)) {
    if (value.length === 0) return [`${path}: array (empty)`];
    return [`${path}: array (${value.length})`, ...describeShape(value[0], `${path}[0]`)];
  }
  if (typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>);
    if (entries.length === 0) return [`${path || "(root)"}: object (empty)`];
    return entries.flatMap(([k, v]) => describeShape(v, path ? `${path}.${k}` : k));
  }
  if (typeof value === "number") return [`${path}: number${SHOWN_NUMBERS.test(key) ? ` = ${value}` : ""}`];
  if (typeof value === "string") return [`${path}: ${describeString(key, value)}`];
  return [`${path}: ${typeof value}`];
}

async function main(argv: string[]): Promise<number> {
  const id = argv[0];
  if (!id || !/^[A-Za-z0-9-]+$/.test(id)) {
    console.error("usage: node --env-file-if-exists=.env scripts/tripo/inspect.ts <task-id>");
    return 2;
  }
  const apiKey = process.env.TRIPO_API_KEY ?? "";
  if (!apiKey) {
    console.error("TRIPO_API_KEY is not set");
    return 1;
  }
  const redact = makeRedactor(apiKey);
  const client = createClient({ apiKey, fetch: globalThis.fetch });
  try {
    for (const path of [`/tasks/${id}`, "/account/balance"]) {
      console.log(`GET /v3${path}`);
      for (const line of describeShape(await client.getEnvelope(path))) console.log(`  ${redact(line)}`);
    }
    return 0;
  } catch (err) {
    console.error(redact(err instanceof Error ? err.message : String(err)));
    return 1;
  }
}

if (import.meta.main) process.exit(await main(process.argv.slice(2)));
