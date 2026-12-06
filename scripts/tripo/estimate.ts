import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { parse } from "yaml";
import { loadSourced } from "../lib/sourced.ts";
import type { GenType } from "./client.ts";

// Props and parts with a Tripo3D config props/<id>.yaml (a part, e.g. ratangga-head-nose, has its face budget
// in config/budget.yaml parts). Scripted props (params/props.yaml, e.g. sign-frame, psd-panel, ticket-gate,
// escalator, ratangga-middle and the composite ratangga-head) are not listed; their past ledger tasks still count toward the cap (runner spentCredits).
export const PROP_IDS = ["ratangga-head-nose", "bench"] as const;
export const MODEL = "v3.1-20260211";
export const TEXTURE_MODEL = "v3.5-20260815";
export const CAP_CREDITS = 1800;

export type { GenType };
export type TextureQuality = "standard" | "detailed" | "extreme";
export type Role = "front" | "left" | "back" | "right";

export interface Reference {
  url: string;
  page?: string;
  license: string;
  author?: string;
  role: Role;
  // Local derivative of a Wikimedia file (e.g. a crop): the original's upload URL and what was changed.
  original_url?: string;
  modification?: string;
}

// Crop of the reference photo in source pixels (scripts/tripo/crop-reference.ts). `original`: the untouched
// Wikimedia file to crop from, default raw/reference/<id>-original.jpg (another config's original may be shared).
export interface Crop {
  original?: string;
  left: number;
  top: number;
  width: number;
  height: number;
  quality: number;
  source_sha256: string;
  sha256: string;
}

export const RAW_FRONTS = ["+x", "-x", "+z", "-z"] as const;
export type RawFront = (typeof RAW_FRONTS)[number];

// Post-processing only (scripts/optimize.ts orients raw Tripo3D output); never sent to Tripo3D and
// excluded from configHash. README "Prop placement convention".
export interface Orientation {
  front: string;
  rawFront: RawFront;
  longAxis?: "x" | "z";
  assumption?: string;
}

export interface PropConfig {
  id: string;
  type: GenType;
  prompt?: string;
  references: Reference[];
  model: string;
  texture_version: string;
  texture?: boolean;
  texture_quality: TextureQuality;
  geometry_quality: "standard" | "detailed";
  smart_low_poly: boolean;
  quad?: boolean;
  face_limit: number;
  pbr: boolean;
  auto_size: boolean;
  max_attempts: number;
  crop?: Crop;
  orientation: Orientation;
}

const LICENSES = /^(CC0( 1\.0)?|CC BY(-SA)? [1-4]\.0|Public domain)$/;
const WIKIMEDIA_FILE = /^https:\/\/upload\.wikimedia\.org\/\S+$/;
const ROLES: Role[] = ["front", "left", "back", "right"];
// Owner record credit table (developers.tripo3d.ai, read 2026-11-20): none/standard/detailed/extreme.
const BASE: Record<GenType, [number, number, number, number]> = {
  text_to_model: [10, 20, 30, 40],
  image_to_model: [20, 30, 40, 50],
  multiview_to_model: [20, 30, 40, 50],
};
const TIER: Record<TextureQuality, number> = { standard: 1, detailed: 2, extreme: 3 };

export function estimateCredits(cfg: PropConfig): number {
  const tier = cfg.texture === false ? 0 : TIER[cfg.texture_quality];
  return BASE[cfg.type][tier] + (cfg.smart_low_poly ? 10 : 0) + (cfg.geometry_quality === "detailed" ? 20 : 0) + (cfg.quad ? 5 : 0);
}

export function canonical(v: unknown): unknown {
  if (Array.isArray(v)) return v.map(canonical);
  if (v && typeof v === "object") {
    return Object.fromEntries(
      Object.keys(v)
        .sort()
        .filter((k) => (v as Record<string, unknown>)[k] !== undefined)
        .map((k) => [k, canonical((v as Record<string, unknown>)[k])]),
    );
  }
  return v;
}

export function configHash(cfg: PropConfig): string {
  const { orientation: _orientation, ...request } = cfg;
  return createHash("sha256").update(JSON.stringify(canonical(request))).digest("hex");
}

// Props are decimated to their budget by `make optimize`, so face_limit only has to fit the budget. A composite part
// (the nose) is fitted and budget-checked as generated, so there face_limit counts quads: up to 2 triangles each.
// Tripo3D face_limit counts faces (quads), each up to two triangles (observed: face_limit 16000 returned 29,998
// triangles). Budgets in config/budget.yaml are triangle budgets.
export const TRIANGLES_PER_FACE = 2;

export function faceBudget(base: string, id: string): { budget: number; trisPerFace: number } {
  const b = loadSourced(join(base, "config/budget.yaml")).plain as { props: Record<string, { faces: number }>; parts?: Record<string, { faces: number }> };
  const faces = b.props[id]?.faces ?? b.parts?.[id]?.faces;
  if (!faces) throw new Error(`no face budget for prop or part "${id}" in config/budget.yaml`);
  return { budget: faces, trisPerFace: b.props[id] ? 1 : TRIANGLES_PER_FACE };
}

export function cropOriginal(cfg: PropConfig): string {
  return cfg.crop?.original ?? `raw/reference/${cfg.id}-original.jpg`;
}

export function validatePropConfig(cfg: PropConfig, id: string, budget: number, trisPerFace = 1): string[] {
  const e: string[] = [];
  if (cfg.id !== id) e.push(`id "${cfg.id}" does not match file name "${id}"`);
  if (!(cfg.type in BASE)) e.push(`type "${cfg.type}" invalid`);
  if (cfg.model !== MODEL) e.push(`model must be pinned to ${MODEL}`);
  if (cfg.texture_version !== TEXTURE_MODEL) e.push(`texture_version must be pinned to ${TEXTURE_MODEL}`);
  if (!(cfg.texture_quality in TIER)) e.push(`texture_quality "${cfg.texture_quality}" invalid`);
  if (cfg.geometry_quality !== "standard" && cfg.geometry_quality !== "detailed") e.push("geometry_quality invalid");
  if (cfg.smart_low_poly !== true || cfg.pbr !== true || cfg.auto_size !== true) e.push("smart_low_poly, pbr and auto_size must be true");
  if (!Number.isInteger(cfg.face_limit) || cfg.face_limit < 500 || cfg.face_limit > 20000) e.push("face_limit must be an integer in 500..20000 (smart_low_poly range)");
  if (cfg.face_limit * trisPerFace > budget) e.push(`face_limit ${cfg.face_limit} x ${trisPerFace} triangles per face > triangle budget ${budget} (face_limit must be <= ${Math.floor(budget / trisPerFace)})`);
  if (!Number.isInteger(cfg.max_attempts) || cfg.max_attempts < 1 || cfg.max_attempts > 3) e.push("max_attempts must be 1..3");
  if (cfg.prompt !== undefined && (typeof cfg.prompt !== "string" || cfg.prompt.length === 0 || cfg.prompt.length > 1024)) e.push("prompt must be 1..1024 chars");
  if (cfg.type === "text_to_model" && !cfg.prompt) e.push("text_to_model needs a prompt");
  const refs = cfg.references ?? [];
  if (!Array.isArray(refs)) e.push("references must be a list");
  if (cfg.type === "image_to_model" && refs.length !== 1) e.push("image_to_model needs exactly one reference");
  if (cfg.type === "multiview_to_model" && (refs.length < 2 || !refs.some((r) => r.role === "front"))) e.push("multiview_to_model needs 2..4 references including front");
  if (new Set(refs.map((r) => r.role)).size !== refs.length) e.push("reference roles must be distinct");
  for (const r of refs) {
    if (!ROLES.includes(r.role)) e.push(`reference role "${r.role}" invalid`);
    if (!LICENSES.test(r.license ?? "")) e.push(`reference license "${r.license}" not CC BY / CC BY-SA / CC0 / public domain`);
    const local = /^raw\/reference\/[\w.-]+$/.test(r.url);
    const wikimedia = !local || r.original_url !== undefined;
    if (!local && !WIKIMEDIA_FILE.test(r.url)) e.push(`reference url must be upload.wikimedia.org or raw/reference/: ${r.url}`);
    if (r.original_url !== undefined && (!local || !WIKIMEDIA_FILE.test(r.original_url))) e.push(`original_url must be an upload.wikimedia.org file behind a raw/reference/ url: ${r.original_url}`);
    if (wikimedia && !/^https:\/\/commons\.wikimedia\.org\/wiki\/File:\S+$/.test(r.page ?? "")) e.push(`Wikimedia reference needs its file page: ${r.url}`);
    if (r.modification !== undefined && (typeof r.modification !== "string" || r.modification.length === 0)) e.push("reference modification must be a non-empty string");
  }
  if (cfg.crop !== undefined) e.push(...validateCrop(cfg));
  e.push(...validateOrientation(cfg.orientation));
  return e;
}

const ORIENTATION_KEYS = new Set(["front", "rawFront", "longAxis", "assumption"]);

export function validateOrientation(o: unknown): string[] {
  if (typeof o !== "object" || o === null || Array.isArray(o)) return [`orientation missing: needs front (description) and rawFront (one of ${RAW_FRONTS.join(", ")})`];
  const r = o as Record<string, unknown>;
  const e: string[] = [];
  if (typeof r.front !== "string" || r.front.trim().length === 0) e.push("orientation.front must be a non-empty description (e.g. \"seat side\")");
  if (!RAW_FRONTS.includes(r.rawFront as RawFront)) e.push(`orientation.rawFront must be one of ${RAW_FRONTS.join(", ")}, got ${JSON.stringify(r.rawFront)}`);
  if (r.longAxis !== undefined && r.longAxis !== "x" && r.longAxis !== "z") e.push(`orientation.longAxis must be x or z, got ${JSON.stringify(r.longAxis)}`);
  if (r.assumption !== undefined && (typeof r.assumption !== "string" || r.assumption.length === 0)) e.push("orientation.assumption must be a non-empty string");
  for (const k of Object.keys(r)) if (!ORIENTATION_KEYS.has(k)) e.push(`orientation.${k} is not allowed`);
  return e;
}

function validateCrop(cfg: PropConfig): string[] {
  const c = cfg.crop as Crop;
  const e: string[] = [];
  const r = cfg.references[0];
  if (cfg.references.length !== 1 || !r?.original_url) e.push("crop needs exactly one reference with original_url");
  for (const k of ["left", "top"] as const) if (!Number.isInteger(c[k]) || c[k] < 0) e.push(`crop.${k} must be an integer >= 0`);
  for (const k of ["width", "height"] as const) if (!Number.isInteger(c[k]) || c[k] < 1) e.push(`crop.${k} must be an integer >= 1`);
  if (!Number.isInteger(c.quality) || c.quality < 1 || c.quality > 100) e.push("crop.quality must be 1..100");
  if (c.original !== undefined && !(typeof c.original === "string" && /^raw\/reference\/[\w.-]+-original\.jpg$/.test(c.original))) e.push(`crop.original must be a raw/reference/<name>-original.jpg file, got ${JSON.stringify(c.original)}`);
  if (r?.url === cropOriginal(cfg)) e.push(`reference url must not be the untouched original ${cropOriginal(cfg)} (the crop would overwrite it)`);
  for (const k of ["source_sha256", "sha256"] as const) if (typeof c[k] !== "string" || !/^([0-9a-f]{64})?$/.test(c[k])) e.push(`crop.${k} must be a sha256 hex or empty`);
  return e;
}

// A props/<id>.yaml with `channel: studio` is a Tripo Studio MCP config (scripts/tripo/studio.ts), not an API one.
export function isStudioConfig(base: string, id: string): boolean {
  return (parse(readFileSync(join(base, "props", `${id}.yaml`), "utf8")) as { channel?: unknown }).channel === "studio";
}

export function loadPropConfig(base: string, id: string): PropConfig {
  if (!/^[a-z0-9-]+$/.test(id)) throw new Error(`invalid prop id "${id}"`);
  const path = join(base, "props", `${id}.yaml`);
  const cfg = parse(readFileSync(path, "utf8")) as PropConfig & { channel?: unknown };
  if (cfg.channel === "studio") throw new Error(`props/${id}.yaml is a Tripo Studio config (channel: studio); load it with scripts/tripo/studio.ts`);
  cfg.references ??= [];
  const { budget, trisPerFace } = faceBudget(base, id);
  const issues = validatePropConfig(cfg, id, budget, trisPerFace);
  if (issues.length > 0) throw new Error(`props/${id}.yaml: ${issues.join("; ")}`);
  return cfg;
}

export interface EstimateRow {
  id: string;
  type: GenType;
  texture: string;
  perAttempt: number;
  maxAttempts: number;
  worst: number;
}

export function estimateAll(base: string): { rows: EstimateRow[]; expected: number; worst: number } {
  const rows = PROP_IDS.map((id) => {
    const c = loadPropConfig(base, id);
    const perAttempt = estimateCredits(c);
    return { id, type: c.type, texture: c.texture === false ? "none" : c.texture_quality, perAttempt, maxAttempts: c.max_attempts, worst: perAttempt * c.max_attempts };
  });
  return { rows, expected: rows.reduce((s, r) => s + r.perAttempt, 0), worst: rows.reduce((s, r) => s + r.worst, 0) };
}

export function formatEstimate(est: ReturnType<typeof estimateAll>, cap: number = CAP_CREDITS): string {
  const head = ["prop", "type", "texture", "est/attempt", "max attempts", "worst case"];
  const body = est.rows.map((r) => [r.id, r.type, r.texture, String(r.perAttempt), String(r.maxAttempts), String(r.worst)]);
  const widths = head.map((h, i) => Math.max(h.length, ...body.map((b) => (b[i] as string).length)));
  const line = (cells: string[]): string => cells.map((c, i) => c.padEnd(widths[i] as number)).join("  ").trimEnd();
  return [
    line(head),
    line(widths.map((w) => "-".repeat(w))),
    ...body.map(line),
    "",
    `expected (1 attempt each): ${est.expected} credits`,
    `worst case: ${est.worst} credits (cap ${cap})`,
  ].join("\n");
}
