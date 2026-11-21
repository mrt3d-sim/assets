import { existsSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { loadSourced } from "./sourced.ts";

// Scripted (Blender) props: params/props.yaml lists them; scripts/blender/props.py builds them exactly to
// their config/budget.yaml size (docs/decisions/0001-scripted-vs-tripo-props.md).
export const SCRIPTED_PARAMS = "params/props.yaml";
export const SCRIPTED_SCRIPT = "scripts/blender/props.py";
export const SHELL_PARAMS = "params/shell.yaml";

type Size = [number, number, number];
type Params = Record<string, unknown>;

interface Facility {
  id: string;
  kind: string;
  level: string;
  length: number;
  width: number;
}

// The parts of params/shell.yaml that scripted props share with the shell (asserted, so they cannot drift).
export interface ShellLinks {
  psd: { height: number; door_pitch: number };
  levels: { platform_ffl: number; concourse_ffl: number };
  facilities: Facility[];
}

const num = (p: Params, k: string): number => (typeof p[k] === "number" ? (p[k] as number) : Number.NaN);
const near = (a: number, b: number): boolean => Math.abs(a - b) <= 1e-9;

function common(p: Params, numbers: string[], integers: string[], materials: string[]): string[] {
  const e: string[] = [];
  for (const k of numbers) if (!Number.isFinite(num(p, k))) e.push(`${k} must be a number`);
  for (const k of integers) if (!(Number.isInteger(p[k]) && (p[k] as number) >= 1)) e.push(`${k} must be an integer >= 1`);
  for (const k of materials) if (typeof p[k] !== "string" || !(p[k] as string).startsWith("mat.")) e.push(`${k} must be a mat.* token`);
  const angle = num(p, "smooth_angle_deg");
  if (!(angle > 0 && angle < 90)) e.push("smooth_angle_deg must be in (0, 90)");
  return e;
}

function signFrame(p: Params, [sx, sy, sz]: Size): string[] {
  const e = common(p, ["rod_length", "rod_diameter", "rod_inset", "bevel_width"], ["bevel_segments"], ["material"]);
  const rodLength = num(p, "rod_length");
  const rodD = num(p, "rod_diameter");
  const inset = num(p, "rod_inset");
  const bevel = num(p, "bevel_width");
  if (!(rodLength > 0 && rodLength < sy)) e.push(`rod_length ${rodLength} must be > 0 and < budget height ${sy}`);
  if (!(bevel >= 0 && 2 * bevel < Math.min(sz, sy - rodLength))) e.push(`bevel_width ${bevel} must leave a flat face (2 x bevel < depth ${sz} and panel height)`);
  if (!(rodD > 0 && rodD <= sz - 2 * bevel)) e.push(`rod_diameter ${rodD} must fit on the flat panel top (depth ${sz} - 2 x bevel)`);
  if (!(inset >= rodD / 2 + bevel && inset < sx / 2)) e.push(`rod_inset ${inset} must keep the rods on the flat top, inside the panel`);
  if (!(Number.isInteger(p.rod_segments) && (p.rod_segments as number) >= 3)) e.push("rod_segments must be an integer >= 3");
  return e;
}

// One PSD door bay: width = shell psd.door_pitch, height = shell psd.height (the shell's header beam sits above).
function psdPanel(p: Params, [sx, sy, sz]: Size, shell: ShellLinks): string[] {
  const keys = ["post_width", "sill_height", "header_height", "header_strip_height", "header_strip_depth", "door_opening", "jamb_width", "leaf_stile", "leaf_depth", "leaf_offset", "glass_thickness"];
  const e = common(p, keys, [], ["material_frame", "material_glass", "material_header_strip"]);
  if (!near(sx, shell.psd.door_pitch)) e.push(`budget width ${sx} must equal params/shell.yaml psd.door_pitch ${shell.psd.door_pitch}`);
  if (!near(sy, shell.psd.height)) e.push(`budget height ${sy} must equal params/shell.yaml psd.height ${shell.psd.height}`);
  if (keys.some((k) => !(num(p, k) > 0))) e.push(`${keys.join(", ")} must be > 0`);
  const leafH = sy - num(p, "sill_height") - num(p, "header_height");
  const fixedW = sx / 2 - num(p, "post_width") - num(p, "door_opening") / 2 - num(p, "jamb_width");
  if (!(fixedW > 0)) e.push(`door_opening + 2 x (jamb_width + post_width) must be < budget width ${sx} (fixed glass width ${fixedW})`);
  if (!(leafH > 2 * num(p, "leaf_stile"))) e.push(`leaf height ${leafH} (budget height - sill - header) must exceed 2 x leaf_stile`);
  if (!(num(p, "door_opening") / 2 > 2 * num(p, "leaf_stile"))) e.push("each door leaf (door_opening / 2) must be wider than 2 x leaf_stile");
  if (!(num(p, "header_strip_height") < num(p, "header_height"))) e.push("header_strip_height must be < header_height");
  if (!(num(p, "header_strip_depth") < sz)) e.push(`header_strip_depth must be < depth ${sz}`);
  if (!(num(p, "leaf_offset") + num(p, "leaf_depth") / 2 <= sz / 2)) e.push(`leaf_offset + leaf_depth / 2 must stay inside half the depth ${sz / 2}`);
  if (!(num(p, "glass_thickness") < num(p, "leaf_depth"))) e.push("glass_thickness must be < leaf_depth");
  // Sliding leaves (I-3): the leaf band must clear the fixed glass in Z, the jambs end behind it, and a fully
  // open leaf (moved by door_opening / 2) must stay inside the posts.
  const leafBack = num(p, "leaf_offset") - num(p, "leaf_depth") / 2;
  if (!(leafBack > -num(p, "leaf_offset") + num(p, "glass_thickness") / 2)) e.push("leaf band (leaf_offset - leaf_depth / 2) must clear the fixed glass plane");
  if (!(leafBack > -sz / 2)) e.push("jambs need depth behind the leaf band (leaf_offset - leaf_depth / 2 > -depth / 2)");
  if (!(num(p, "door_opening") <= sx / 2 - num(p, "post_width"))) e.push(`an open leaf (door_opening ${num(p, "door_opening")}) must stay inside the posts (${sx / 2 - num(p, "post_width")})`);
  return e;
}

// One flap-gate cabinet; long side along the passage. It must fit the shell's gate-line footprint depth
// (GATE-n width, measured along the passage).
function ticketGate(p: Params, [sx, sy, sz]: Size, shell: ShellLinks): string[] {
  const keys = ["top_thickness", "top_overhang", "flap_length", "flap_height", "flap_thickness", "pad_size", "pad_inset", "pad_thickness", "bevel_width"];
  const e = common(p, keys, ["bevel_segments"], ["material_body", "material_top", "material_flap", "material_pad"]);
  const gates = shell.facilities.filter((f) => f.kind === "gate");
  if (gates.length === 0) e.push("params/shell.yaml has no gate facility to fit");
  for (const g of gates) if (!(sx <= g.width)) e.push(`budget length ${sx} must fit ${g.id} width ${g.width} (gate line depth along the passage)`);
  if (keys.some((k) => !(num(p, k) > 0))) e.push(`${keys.join(", ")} must be > 0`);
  const bodyTop = sy - num(p, "pad_thickness") - num(p, "top_thickness");
  const bodyDepth = sz - num(p, "top_overhang");
  const bevel = num(p, "bevel_width");
  if (!(num(p, "flap_thickness") <= num(p, "top_overhang"))) e.push("flap_thickness must fit under top_overhang");
  if (!(num(p, "flap_length") < sx - 2 * bevel)) e.push(`flap_length must be < budget length ${sx} minus the bevels`);
  if (!(num(p, "flap_height") < bodyTop)) e.push(`flap_height must be < body height ${bodyTop}`);
  if (!(2 * bevel < Math.min(bodyDepth, bodyTop))) e.push(`bevel_width ${bevel} must leave flat body faces`);
  if (!(num(p, "pad_inset") + num(p, "pad_size") < sx / 2)) e.push("reader pad (pad_inset + pad_size) must stay in the entry half of the top");
  if (!(num(p, "pad_size") < sz)) e.push(`pad_size must be < depth ${sz}`);
  return e;
}

// Platform-level escalator (ESC-P*): rise = the shell's platform-to-concourse height, the same formula as
// scripts/blender/shell.py stair_rise("platform"). The 12 x 1.6 m footprint is shared by every ESC facility,
// but the concourse-level ESC-C* climb concourse_height + slab (5.5 m) and need their own variant (README).
// The overall budget height is rise + balustrade_height.
function escalator(p: Params, [sx, sy, sz]: Size, shell: ShellLinks): string[] {
  const keys = ["balustrade_height", "incline_deg", "max_incline_deg", "standard_incline_deg", "max_rise_above_standard", "min_landing", "truss_depth", "deck_height", "skirt_width", "step_depth", "plate_thickness", "glass_thickness", "handrail_height", "handrail_width"];
  const e = common(p, keys, [], ["material_truss", "material_steps", "material_glass", "material_handrail"]);
  if (keys.some((k) => !(num(p, k) > 0))) e.push(`${keys.join(", ")} must be > 0`);
  const rise = sy - num(p, "balustrade_height");
  const shellRise = shell.levels.concourse_ffl - shell.levels.platform_ffl;
  if (!near(rise, shellRise)) e.push(`rise ${+rise.toFixed(6)} (budget height ${sy} - balustrade_height ${num(p, "balustrade_height")}) must equal params/shell.yaml concourse_ffl - platform_ffl ${shellRise} (ESC-P rise)`);
  const escs = shell.facilities.filter((f) => f.kind === "escalator");
  if (!escs.some((f) => f.level === "platform")) e.push("params/shell.yaml has no platform-level escalator (ESC-P) to fit");
  for (const f of escs) {
    if (!near(sx, f.length)) e.push(`budget length ${sx} must equal ${f.id} length ${f.length} (shared ESC footprint)`);
    if (!near(sz, f.width)) e.push(`budget depth ${sz} must equal ${f.id} width ${f.width} (shared ESC footprint)`);
  }
  const angle = num(p, "incline_deg");
  if (!(angle > 0 && angle <= num(p, "max_incline_deg"))) e.push(`incline_deg must be in (0, max_incline_deg ${num(p, "max_incline_deg")}]`);
  if (angle > num(p, "standard_incline_deg") && !(rise <= num(p, "max_rise_above_standard"))) e.push(`incline_deg ${angle} > ${num(p, "standard_incline_deg")} needs rise <= max_rise_above_standard ${num(p, "max_rise_above_standard")} (rise ${rise})`);
  const slope = Math.tan((angle * Math.PI) / 180);
  const run = rise / slope;
  const landing = (sx - run) / 2;
  if (!(landing >= num(p, "min_landing"))) e.push(`landing length ${landing} must be >= min_landing ${num(p, "min_landing")}`);
  const steps = Math.max(1, Math.round(run / num(p, "step_depth")));
  const riser = rise / steps;
  if (!(num(p, "truss_depth") / slope < run)) e.push("truss_depth must leave an inclined truss underside");
  if (!(num(p, "truss_depth") > riser)) e.push(`truss_depth must exceed one step riser ${riser}`);
  if (!(num(p, "truss_depth") < rise)) e.push(`truss_depth must be < rise ${rise}`);
  if (!(num(p, "handrail_height") < num(p, "balustrade_height") - num(p, "deck_height"))) e.push("handrail_height must be < balustrade_height - deck_height (room for the glass)");
  if (!(2 * num(p, "skirt_width") < sz)) e.push(`2 x skirt_width must be < depth ${sz}`);
  if (!(num(p, "glass_thickness") < num(p, "skirt_width") && num(p, "handrail_width") <= num(p, "skirt_width"))) e.push("glass_thickness and handrail_width must fit on the skirt (skirt_width)");
  if (!(num(p, "step_depth") < run)) e.push("step_depth must be < the inclined run");
  if (!(num(p, "plate_thickness") < Math.min(num(p, "deck_height"), riser))) e.push("plate_thickness must be < deck_height and < one step riser");
  return e;
}

// One validator per builder in scripts/blender/props.py BUILDERS (kept in step by tests/scripted.test.ts).
export const SCRIPTED_VALIDATORS: Record<string, (p: Params, size: Size, shell: ShellLinks) => string[]> = {
  "sign-frame": signFrame,
  "psd-panel": psdPanel,
  "ticket-gate": ticketGate,
  escalator,
};

export interface ScriptedProps {
  props: Record<string, Params>;
}

function loadShellLinks(base: string, issues: string[]): ShellLinks {
  const path = join(base, SHELL_PARAMS);
  if (!existsSync(path)) {
    issues.push(`${SHELL_PARAMS} is missing (scripted props share its PSD and facility values)`);
    return { psd: { height: Number.NaN, door_pitch: Number.NaN }, levels: { platform_ffl: Number.NaN, concourse_ffl: Number.NaN }, facilities: [] };
  }
  return loadSourced(path).plain as ShellLinks;
}

export function loadScriptedProps(base: string): ScriptedProps {
  const { plain, issues } = loadSourced(join(base, SCRIPTED_PARAMS));
  const budget = loadSourced(join(base, "config/budget.yaml")).plain as { props: Record<string, { size?: Size }> };
  const props = (plain as Partial<ScriptedProps> | null)?.props;
  if (typeof props !== "object" || props === null) issues.push("props must be a map");
  const shell = loadShellLinks(base, issues);
  for (const [id, p] of Object.entries(props ?? {})) {
    const size = budget.props[id]?.size;
    const validate = SCRIPTED_VALIDATORS[id];
    if (typeof p.front !== "string" || p.front.trim().length === 0) issues.push(`${id}: front missing: describe the side that faces +Z (README "Prop placement convention")`);
    if (!size) issues.push(`${id}: no size in config/budget.yaml`);
    else if (!validate) issues.push(`${id}: no scripted builder (scripts/blender/props.py)`);
    else issues.push(...validate(p, size, shell).map((i) => `${id}: ${i}`));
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
