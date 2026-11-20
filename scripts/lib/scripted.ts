import { existsSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { loadSourced } from "./sourced.ts";

// Scripted (Blender) props: params/props.yaml lists them; scripts/blender/props.py builds them exactly to
// their config/budget.yaml size (docs/decisions/0001-scripted-vs-tripo-props.md).
export const SCRIPTED_PARAMS = "params/props.yaml";
export const SCRIPTED_SCRIPT = "scripts/blender/props.py";

type Size = [number, number, number];
type Params = Record<string, unknown>;

const num = (p: Params, k: string): number => (typeof p[k] === "number" ? (p[k] as number) : Number.NaN);

function signFrame(p: Params, [sx, sy, sz]: Size): string[] {
  const e: string[] = [];
  const rodLength = num(p, "rod_length");
  const rodD = num(p, "rod_diameter");
  const inset = num(p, "rod_inset");
  const bevel = num(p, "bevel_width");
  for (const k of ["rod_length", "rod_diameter", "rod_inset", "bevel_width", "rod_segments", "bevel_segments", "smooth_angle_deg"]) {
    if (!Number.isFinite(num(p, k))) e.push(`${k} must be a number`);
  }
  if (typeof p.material !== "string" || !p.material.startsWith("mat.")) e.push("material must be a mat.* token");
  if (!(rodLength > 0 && rodLength < sy)) e.push(`rod_length ${rodLength} must be > 0 and < budget height ${sy}`);
  if (!(bevel >= 0 && 2 * bevel < Math.min(sz, sy - rodLength))) e.push(`bevel_width ${bevel} must leave a flat face (2 x bevel < depth ${sz} and panel height)`);
  if (!(rodD > 0 && rodD <= sz - 2 * bevel)) e.push(`rod_diameter ${rodD} must fit on the flat panel top (depth ${sz} - 2 x bevel)`);
  if (!(inset >= rodD / 2 + bevel && inset < sx / 2)) e.push(`rod_inset ${inset} must keep the rods on the flat top, inside the panel`);
  if (!(Number.isInteger(p.rod_segments) && (p.rod_segments as number) >= 3)) e.push("rod_segments must be an integer >= 3");
  if (!(Number.isInteger(p.bevel_segments) && (p.bevel_segments as number) >= 1)) e.push("bevel_segments must be an integer >= 1");
  const angle = num(p, "smooth_angle_deg");
  if (!(angle > 0 && angle < 90)) e.push("smooth_angle_deg must be in (0, 90)");
  return e;
}

// One validator per builder in scripts/blender/props.py BUILDERS (kept in step by tests/scripted.test.ts).
export const SCRIPTED_VALIDATORS: Record<string, (p: Params, size: Size) => string[]> = {
  "sign-frame": signFrame,
};

export interface ScriptedProps {
  props: Record<string, Params>;
}

export function loadScriptedProps(base: string): ScriptedProps {
  const { plain, issues } = loadSourced(join(base, SCRIPTED_PARAMS));
  const budget = loadSourced(join(base, "config/budget.yaml")).plain as { props: Record<string, { size?: Size }> };
  const props = (plain as Partial<ScriptedProps> | null)?.props;
  if (typeof props !== "object" || props === null) issues.push("props must be a map");
  for (const [id, p] of Object.entries(props ?? {})) {
    const size = budget.props[id]?.size;
    const validate = SCRIPTED_VALIDATORS[id];
    if (!size) issues.push(`${id}: no size in config/budget.yaml`);
    else if (!validate) issues.push(`${id}: no scripted builder (scripts/blender/props.py)`);
    else issues.push(...validate(p, size).map((i) => `${id}: ${i}`));
    if (existsSync(join(base, "props", `${id}.yaml`))) issues.push(`${id}: scripted prop must not have a Tripo3D config props/${id}.yaml`);
  }
  if (issues.length > 0) throw new Error(`${SCRIPTED_PARAMS}: ${issues.join("; ")}`);
  return plain as ScriptedProps;
}

export function scriptedPropIds(base: string): string[] {
  if (!existsSync(join(base, SCRIPTED_PARAMS))) return [];
  return Object.keys(loadScriptedProps(base).props);
}

if (import.meta.main) {
  const [output] = process.argv.slice(2);
  if (!output) {
    console.error("usage: node scripts/lib/scripted.ts <out.json>");
    process.exit(2);
  }
  try {
    writeFileSync(output, `${JSON.stringify(loadScriptedProps(join(import.meta.dirname, "../..")), null, 2)}\n`);
  } catch (err) {
    console.error(err instanceof Error ? err.message : err);
    process.exit(1);
  }
}
