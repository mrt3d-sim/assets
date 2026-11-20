import { readFileSync, writeFileSync } from "node:fs";
import { parse } from "yaml";

export interface Loaded {
  plain: unknown;
  issues: string[];
}

function isMap(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function hasText(v: unknown): boolean {
  return typeof v === "string" && v.trim().length > 0;
}

function checkSourced(node: Record<string, unknown>, path: string, issues: string[]): void {
  const hasSource = "source" in node;
  const hasAssumption = "assumption" in node;
  if (hasSource && hasAssumption) {
    issues.push(`${path}: both source and assumption`);
  } else if (!hasText(node.source) && !hasText(node.assumption)) {
    issues.push(`${path}: missing source or assumption`);
  } else if (hasSource && !/^https:\/\/\S+$/.test(String(node.source))) {
    issues.push(`${path}: source must be an https URL`);
  }
  if (node.unit === "m" && typeof node.value === "number" && !(node.value > 0)) {
    issues.push(`${path}: must be > 0`);
  }
}

function walk(node: unknown, path: string, issues: string[]): unknown {
  if (Array.isArray(node)) {
    return node.map((item, i) => walk(item, path ? `${path}.${i}` : String(i), issues));
  }
  if (!isMap(node)) return node;
  if ("value" in node) {
    checkSourced(node, path, issues);
    return node.value;
  }
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(node)) {
    out[k] = walk(v, path ? `${path}.${k}` : k, issues);
  }
  return out;
}

export function loadSourced(path: string): Loaded {
  const issues: string[] = [];
  const plain = walk(parse(readFileSync(path, "utf8")), "", issues);
  return { plain, issues };
}

if (import.meta.main) {
  const [input, output] = process.argv.slice(2);
  if (!input || !output) {
    console.error("usage: node scripts/lib/sourced.ts <in.yaml> <out.json>");
    process.exit(2);
  }
  const { plain, issues } = loadSourced(input);
  if (issues.length > 0) {
    for (const i of issues) console.error(i);
    process.exit(1);
  }
  writeFileSync(output, `${JSON.stringify(plain, null, 2)}\n`);
}
