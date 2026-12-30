import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { loadSourced } from "./sourced.ts";

// Scripted (Blender) props: params/props.yaml lists them; scripts/blender/props.py builds them exactly to
// their config/budget.yaml size (docs/decisions/0001-scripted-vs-tripo-props.md).
export const SCRIPTED_PARAMS = "params/props.yaml";
export const SCRIPTED_SCRIPT = "scripts/blender/props.py";
export const SHELL_PARAMS = "params/shell.yaml";

type Size = [number, number, number];
type Size4 = [number, number, number, number];
type Params = Record<string, unknown>;

interface Facility {
  id: string;
  kind: string;
  level: string;
  x: number;
  z: number;
  length: number;
  width: number;
  rotation_deg: number;
  /** Lifts only: door side(s) of the shaft. */
  doors?: "front" | "both";
}

// The parts of params/shell.yaml that scripted props share with the shell (asserted, so they cannot drift).
export interface ShellLinks {
  psd: { height: number; door_pitch: number; door_count_per_side: number };
  levels: { platform_ffl: number; concourse_ffl: number; slab: number; street_datum: number };
  track: { train_cars: number; gauge: number; bed_depth: number };
  concourse: { ceiling: { hall_height: number } };
  lighting: { led: { depth: number } };
  facilities: Facility[];
}

interface Part {
  faces: number;
  size: Size;
}

// What a validator may read besides its own params: every scripted prop's params (shared values such as the
// psd-panel door opening) and config/budget.yaml parts (composite props).
export interface Context {
  props: Record<string, Params>;
  parts: Record<string, Part>;
  sizes: Record<string, Size | undefined>;
}

// Composite props: Blender builds the parts (scripts/blender/props.py COMPOSITES), scripts/compose.ts joins the
// body with the nose into one root `<id>` with sub-nodes `<id>-body` / `<id>-nose`.
export const COMPOSITES: Record<string, { body: string; nose: string }> = {
  "ratangga-head": { body: "ratangga-head-body", nose: "ratangga-head-nose" },
};
export const COMPOSE_SCRIPT = "scripts/compose.ts";

// A set has several models, each on an origin of its own, and is modelled anew for each level: scripts/blender/<id>.py makes <id>.lod0.glb to
// <id>.lod2.glb from params/<id>.yaml.
export const SETS = ["vehicles"];

// Ratangga cars get params/props.yaml `ratangga` (shared cross-section, doors, livery) merged under their entry.
export const CAR_PROPS = ["ratangga-middle", "ratangga-head"];
const ESCALATOR_COLOURS = ["plate", "rail", "tread", "riser", "line", "brush", "inlet", "lamp", "glow"];
const LIVERY = ["stripe", "window_band", "glass", "door", "skirt", "cab_upper", "cab_lower", "headlight", "taillight"];

const num = (p: Params, k: string): number => (typeof p[k] === "number" ? (p[k] as number) : Number.NaN);
const near = (a: number, b: number): boolean => Math.abs(a - b) <= 1e-9;
const isHex = (v: unknown): boolean => typeof v === "string" && /^#[0-9A-Fa-f]{6}$/.test(v);
const isFinish = (v: unknown): boolean => Array.isArray(v) && v.length === 2 && v.every((n) => typeof n === "number" && n >= 0 && n <= 1);

function basics(p: Params, numbers: string[], integers: string[], materials: string[]): string[] {
  const e: string[] = [];
  for (const k of numbers) if (!Number.isFinite(num(p, k))) e.push(`${k} must be a number`);
  for (const k of integers) if (!(Number.isInteger(p[k]) && (p[k] as number) >= 1)) e.push(`${k} must be an integer >= 1`);
  for (const k of materials) if (typeof p[k] !== "string" || !(p[k] as string).startsWith("mat.")) e.push(`${k} must be a mat.* token`);
  return e;
}

function common(p: Params, numbers: string[], integers: string[], materials: string[]): string[] {
  const e = basics(p, numbers, integers, materials);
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
  const keys = ["post_width", "sill_height", "sill_roughness", "sill_tone", "header_height", "header_strip_height", "header_strip_depth", "door_opening", "jamb_width", "leaf_stile", "leaf_depth", "leaf_offset", "glass_thickness", "kick_plate", "edge", "seal", "printed", "leaf_rubber", "steel_tone", "header_tone", "printed_tone"];
  const e = basics(p, keys, [], ["material_frame", "material_glass", "material_header", "material_header_strip"]);
  if (!near(sx, shell.psd.door_pitch)) e.push(`budget width ${sx} must equal params/shell.yaml psd.door_pitch ${shell.psd.door_pitch}`);
  if (!near(sy, shell.psd.height)) e.push(`budget height ${sy} must equal params/shell.yaml psd.height ${shell.psd.height}`);
  if (keys.some((k) => !(num(p, k) > 0))) e.push(`${keys.join(", ")} must be > 0`);
  if (["sill_roughness", "sill_tone", "steel_tone", "header_tone", "printed_tone"].some((k) => num(p, k) > 1)) e.push("sill_roughness, sill_tone, steel_tone, header_tone and printed_tone must be at most 1");
  const leafH = sy - num(p, "sill_height") - num(p, "header_height");
  const fixedW = sx / 2 - num(p, "post_width") - num(p, "door_opening") / 2 - num(p, "jamb_width");
  if (!(fixedW > 0)) e.push(`door_opening + 2 x (jamb_width + post_width) must be < budget width ${sx} (fixed glass width ${fixedW})`);
  const border = num(p, "leaf_stile") + num(p, "printed");
  if (!(leafH > num(p, "kick_plate") + num(p, "printed") + border)) e.push(`leaf height ${+leafH.toFixed(6)} (budget height - sill - header) must leave glass over the kick_plate`);
  if (!(Math.min(num(p, "door_opening") / 2 - num(p, "leaf_rubber"), fixedW) > 2 * border)) e.push("a door leaf (door_opening / 2) and the fixed glass must be wider than 2 x (leaf_stile + printed)");
  if (!(num(p, "seal") < num(p, "printed"))) e.push("seal must be < printed (the black edge of the glass, rubber and all)");
  if (!(2 * num(p, "edge") < Math.min(num(p, "leaf_depth"), num(p, "jamb_width")))) e.push(`edge ${num(p, "edge")} must leave flat faces on leaves and jambs`);
  // The look of the glass is a share of that of its material, so it can only be darker and clearer.
  const [look, frosted] = [(p.glass_look ?? {}) as Params, (p.frosted ?? []) as number[]];
  if (!(/^#[0-9A-F]{6}$/.test(String(look.colour)) && num(look, "opacity") > 0 && num(look, "opacity") < 0.25)) e.push("glass_look needs a colour (#RRGGBB) and an opacity under that of mat.psd-glass (0.25)");
  if (!(num(p, "sill_height") + num(p, "kick_plate") < frosted[0]! && frosted[0]! < frosted[1]! && frosted[1]! < num(p, "sill_height") + leafH - border)) e.push("frosted must be a stripe across the glass: [lower, upper edge]");
  const sign = (p.sign ?? {}) as Params;
  if (!(num(sign, "from") > 0 && 2 * num(p, "leaf_stile") + num(sign, "from") + num(sign, "width") < num(p, "door_opening") / 2 && num(p, "kick_plate") < num(sign, "middle") - num(sign, "height") && num(sign, "middle") + num(sign, "height") < leafH)) e.push("sign must lie on the glass of a door leaf");
  e.push(...lampErrors((p.lamp ?? {}) as Params));
  const display = (p.display ?? {}) as Params;
  if (!(num(display, "width") > 0 && num(display, "width") < num(p, "door_opening") && num(display, "height") > 0 && num(display, "height") < num(p, "header_strip_height") && /^#[0-9A-F]{6}$/.test(String(display.colour)))) e.push("display needs a colour #RRGGBB and must lie in the strip over the doorway");
  const joints = p.header_joints;
  if (!(Array.isArray(joints) && joints.every((x) => typeof x === "number" && Math.abs(x) < sx / 2 - num(p, "post_width")))) e.push("header_joints must be places between the posts");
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
  const keys = ["flap_reach", "lane_pitch", "flap_height", "flap_top", "flap_thickness", "flap_edge", "seam"];
  const e = basics(p, keys, [], ["material_body", "material_top", "material_flap", "material_pad"]);
  const gates = shell.facilities.filter((f) => f.kind === "gate");
  if (gates.length === 0) e.push("params/shell.yaml has no gate facility to fit");
  for (const g of gates) if (!(sx <= g.width)) e.push(`budget length ${sx} must fit ${g.id} width ${g.width} (gate line depth along the passage)`);
  if (keys.some((k) => !(num(p, k) > 0))) e.push(`${keys.join(", ")} must be > 0`);
  const [hood, body, plate, cassette, lamp] = ["hood", "body", "console", "cassette", "lamp"].map((k) => (p[k] ?? {}) as Params) as [Params, Params, Params, Params, Params];
  const bodyDepth = +(sz - 2 * num(body, "side")).toFixed(6);
  if (!(num(p, "flap_reach") <= bodyDepth)) e.push(`flap_reach must retract into the body depth ${bodyDepth}`);
  if (!(2 * num(p, "flap_reach") < num(p, "lane_pitch") - sz)) e.push(`two closed flaps (2 x flap_reach) must leave a gap in the ${+(num(p, "lane_pitch") - sz).toFixed(4)} m lane (lane_pitch - depth)`);
  const heights = { "body.plinth": num(body, "plinth"), "cassette.bottom": num(cassette, "bottom"), "foot of the flap": num(p, "flap_top") - num(p, "flap_height"), flap_top: num(p, "flap_top"), "hood.bottom": num(hood, "bottom"), "hood.front": num(hood, "front"), "budget height": sy };
  e.push(...ordered(heights, Object.keys(heights)));
  if (!(num(p, "flap_thickness") < num(cassette, "width") && num(cassette, "width") < sx - 2 * (num(body, "end") + num(body, "corner")))) e.push("flap_thickness < cassette.width < the flat part of the body");
  if (!(num(cassette, "frame") + 0.01 < Math.min(heights["foot of the flap"] - num(cassette, "bottom"), num(hood, "bottom") - num(p, "flap_top"), (num(cassette, "width") - num(p, "flap_thickness")) / 2))) e.push("cassette.frame must leave room for the slot, 10 mm larger than the flap on every side");
  // What the round corners of the crest and of the nose leave of the slope (scripts/blender/fittings.py gate_cabinet).
  const tilt = Math.atan2(sy - num(hood, "front"), num(hood, "slope"));
  const [, , , crest, nose] = (hood.corners ?? []) as number[];
  const slope = Math.hypot(num(hood, "slope"), sy - num(hood, "front")) - crest! * Math.tan(tilt / 2) - nose! * Math.tan((Math.PI / 2 - tilt) / 2);
  const [field, reader, screen] = [plate.field, plate.reader, plate.screen].map((v) => (v ?? []) as number[]) as [number[], number[], number[]];
  const rows = [num(plate, "margin"), field[0], reader[0], reader[1], field[1], screen[0], screen[1], slope - num(plate, "margin")];
  if (!rows.every((v, i) => i === 0 || v! > rows[i - 1]!)) e.push(`console: the reader on its field and the screen above it must lie on the ${slope.toFixed(3)} m of the slope`);
  if (!(reader[2]! < field[2]! && field[2]! < sz - 2 * num(plate, "cheek"))) e.push("console: reader < field < the width between the cheeks");
  e.push(...lampErrors(lamp));
  return e;
}

const lampErrors = (lamp: Params): string[] => (isHex(lamp.colour) && num(lamp, "strength") > 0 ? [] : ["lamp needs a colour #RRGGBB and a strength > 0"]);

// Two ticket-gate cabinets across a wide lane, glass swing leaves; the cabinets share every ticket-gate value.
function ticketGateWide(p: Params, size: Size, shell: ShellLinks, ctx: Context): string[] {
  const [sx, sy, sz] = size;
  const depth = num(p, "cabinet_depth");
  const e = ticketGate(p, [sx, sy, depth], shell);
  const keys = ["cabinet_depth", "wide_lane", "leaf_gap", "leaf_thickness", "leaf_bottom", "leaf_top", "leaf_open_angle_deg"];
  for (const k of keys) if (!(num(p, k) > 0)) e.push(`${k} must be > 0`);
  if (typeof p.material_leaf !== "string" || !p.material_leaf.startsWith("mat.")) e.push("material_leaf must be a mat.* token");
  const cabinet = ctx.sizes["ticket-gate"]?.[2];
  if (cabinet !== undefined && !near(depth, cabinet)) e.push(`cabinet_depth ${depth} must equal the ticket-gate budget depth ${cabinet}`);
  if (!near(sz, 2 * depth + num(p, "wide_lane"))) e.push(`budget depth ${sz} must equal 2 x cabinet_depth + wide_lane (${2 * depth + num(p, "wide_lane")})`);
  if (!(num(p, "leaf_gap") < num(p, "wide_lane"))) e.push("leaf_gap must be < wide_lane");
  const [side, hood] = [num((p.body ?? {}) as Params, "side"), num((p.hood ?? {}) as Params, "bottom")];
  if (!(num(p, "leaf_bottom") < num(p, "leaf_top") && num(p, "leaf_top") < hood)) e.push(`leaf_bottom < leaf_top < hood.bottom ${hood}, or an open leaf reaches into the hood`);
  const reach = (sz - 2 * (depth - side) - num(p, "leaf_gap")) / 2;
  if (!(reach < sx / 2)) e.push(`an open leaf (reach ${+reach.toFixed(4)}) must lie along the cabinet half length ${sx / 2}`);
  return e;
}

// Escalator at `level`: rise = the shell's rise there, the same formula as scripts/blender/shell.py stair_rise
// (platform: concourse_ffl - platform_ffl, ESC-P; concourse: street_datum - concourse_ffl, ESC-C to the street). The
// footprint is shared by every ESC facility at that level. The overall budget height is rise + balustrade_height.
function escalator(p: Params, [sx, sy, sz]: Size, shell: ShellLinks): string[] {
  if (p.level !== "platform" && p.level !== "concourse") return [`level must be platform or concourse, got ${JSON.stringify(p.level)}`];
  const level = p.level;
  const keys = ["balustrade_height", "incline_deg", "max_incline_deg", "standard_incline_deg", "max_rise_above_standard", "min_landing", "bend_radius", "truss_depth", "deck_height", "skirt_width", "step_depth", "tread_height", "line_back", "line_side", "rib_pitch", "comb_setback", "comb_depth", "comb_tip", "comb_glow", "plate_thickness", "lamp_width", "lamp_height", "lamp_depth", "lamp_emission", "rail_start", "rail_height", "rail_depth", "brush_height", "brush_thickness", "brush_reach", "glass_thickness", "handrail_height", "handrail_width", "inlet_length", "inlet_width", "inlet_height", "handrail_texture_repeat"];
  const e = common(p, [...keys, "rib_groove", "handrail_texture_contrast", "handrail_texture_grain"], ["bend_segments", "riser_segments", "rib_texture_px", "handrail_segments", "handrail_arc_segments", "inlet_segments", "handrail_texture_px", "handrail_texture_ribs", "handrail_texture_seed"], ["material_truss", "material_glass", "material_handrail"]);
  if (!(num(p, "handrail_segments") >= 3)) e.push("handrail_segments must be >= 3");
  if (num(p, "handrail_arc_segments") % 2 !== 0) e.push("handrail_arc_segments must be even (the glass edge meets the arc vertices)");
  if (!(num(p, "inlet_segments") >= 16 && num(p, "inlet_segments") % 4 === 0)) e.push("inlet_segments must be a multiple of 4 and >= 16");
  for (const k of ["handrail_texture_contrast", "handrail_texture_grain"]) if (!(num(p, k) >= 0 && num(p, k) < 0.5)) e.push(`${k} must be in [0, 0.5)`);
  if (keys.some((k) => !(num(p, k) > 0))) e.push(`${keys.join(", ")} must be > 0`);
  if (!isFinish(p.finish)) e.push("finish must be [metallic, roughness] in 0..1");
  for (const k of ESCALATOR_COLOURS) if (!isHex((p.colours as Params | undefined)?.[k])) e.push(`colours.${k} must be an sRGB hex colour #RRGGBB`);
  if (num(p, "rib_texture_px") % 8 !== 0) e.push("rib_texture_px must be a multiple of 8 (the groove is the quarter in the middle)");
  if (!(num(p, "rib_groove") > 0 && num(p, "rib_groove") < 1)) e.push("rib_groove must be in (0, 1)");
  const rise = sy - num(p, "balustrade_height");
  const [shellRise, formula, tag] = level === "platform" ? [shell.levels.concourse_ffl - shell.levels.platform_ffl, "concourse_ffl - platform_ffl", "ESC-P"] : [shell.levels.street_datum - shell.levels.concourse_ffl, "street_datum - concourse_ffl", "ESC-C"];
  if (!near(rise, shellRise)) e.push(`rise ${+rise.toFixed(6)} (budget height ${sy} - balustrade_height ${num(p, "balustrade_height")}) must equal params/shell.yaml ${formula} ${+shellRise.toFixed(6)} (${tag} rise)`);
  const escs = shell.facilities.filter((f) => f.kind === "escalator" && f.level === level);
  if (escs.length === 0) e.push(`params/shell.yaml has no ${level}-level escalator (${tag}) to fit`);
  for (const f of escs) {
    if (!near(sx, f.length)) e.push(`budget length ${sx} must equal ${f.id} length ${f.length} (shared ESC footprint)`);
    if (!near(sz, f.width)) e.push(`budget depth ${sz} must equal ${f.id} width ${f.width} (shared ESC footprint)`);
  }
  const angle = num(p, "incline_deg");
  if (!(angle > 0 && angle <= num(p, "max_incline_deg"))) e.push(`incline_deg must be in (0, max_incline_deg ${num(p, "max_incline_deg")}]`);
  if (angle > num(p, "standard_incline_deg") && !(rise <= num(p, "max_rise_above_standard"))) e.push(`incline_deg ${angle} > ${num(p, "standard_incline_deg")} needs rise <= max_rise_above_standard ${num(p, "max_rise_above_standard")} (rise ${rise})`);
  const incline = (angle * Math.PI) / 180;
  const slope = Math.tan(incline);
  const run = rise / slope;
  const landing = (sx - run) / 2;
  if (!(landing >= num(p, "min_landing"))) e.push(`landing length ${landing} must be >= min_landing ${num(p, "min_landing")}`);
  // Newel end length on the landing: loop radius + half the rail (scripts/blender/props.py handrail_loop).
  const newel = (num(p, "balustrade_height") + num(p, "handrail_height") / 2 - num(p, "deck_height") / 2) / 2;
  if (!(newel <= landing)) e.push(`handrail newel (${newel} m long) must fit on the ${landing} m landing`);
  const depth = num(p, "step_depth");
  const [setback, plate, deck] = [num(p, "comb_setback"), num(p, "plate_thickness"), num(p, "deck_height")];
  const flat = landing - num(p, "bend_radius") * Math.tan(incline / 2) - setback;
  if (!(flat >= 2 * depth)) e.push(`comb_setback ${setback} and bend_radius ${num(p, "bend_radius")} must leave two level steps (${+flat.toFixed(4)} m for ${2 * depth})`);
  // The path of the steps ends at most half a pitch behind the comb line (scripts/blender/props.py), and a whole step must be hidden there.
  if (!(setback >= 1.5 * depth)) e.push(`comb_setback ${setback} must be >= 1.5 x step_depth, or one sees steps appear`);
  if (!(num(p, "comb_depth") < setback)) e.push("comb_depth must be < comb_setback (the landing plate behind the comb)");
  if (!(num(p, "comb_glow") < sz / 2 - num(p, "skirt_width"))) e.push("comb_glow must be < half the width between the skirts");
  if (!(num(p, "tread_height") + num(p, "comb_tip") < plate)) e.push(`plate_thickness ${plate} must be > tread_height + comb_tip (the comb slopes down to the steps)`);
  if (!(plate + num(p, "lamp_height") <= deck)) e.push(`lamp_height ${num(p, "lamp_height")} must fit the skirt over the landing plate`);
  if (!(num(p, "tread_height") + num(p, "brush_height") + num(p, "rail_height") <= deck)) e.push("brush_height + rail_height must fit the skirt over the steps (deck_height)");
  if (!(num(p, "line_back") < depth && 2 * num(p, "line_side") < sz - 2 * num(p, "skirt_width"))) e.push("line_back and line_side must leave a tread between the yellow lines");
  // The riser goes on under the tread before it (props.py `turns`): that end is the lowest point of a step under the floor line.
  const turn = (incline * num(p, "riser_segments")) / (num(p, "riser_segments") - 1);
  const lowest = depth * (Math.sin(turn) + (1 - Math.cos(turn)) * slope);
  if (!(num(p, "truss_depth") / slope < run)) e.push("truss_depth must leave an inclined truss underside");
  if (!(num(p, "truss_depth") > lowest)) e.push(`truss_depth must be > ${+lowest.toFixed(4)}, or the steps show below (riser_segments >= 2)`);
  if (!(num(p, "truss_depth") < rise)) e.push(`truss_depth must be < rise ${rise}`);
  if (!(num(p, "handrail_height") < num(p, "balustrade_height") - num(p, "deck_height"))) e.push("handrail_height must be < balustrade_height - deck_height (room for the glass)");
  if (!(2 * num(p, "skirt_width") < sz)) e.push(`2 x skirt_width must be < depth ${sz}`);
  if (!(num(p, "glass_thickness") < num(p, "skirt_width") && num(p, "handrail_width") <= num(p, "skirt_width") && num(p, "inlet_width") <= num(p, "skirt_width"))) e.push("glass_thickness, handrail_width and inlet_width must fit on the skirt (skirt_width)");
  return e;
}

// Lift at `level`: platform = LFT-1 (shaft = its footprint, the void through the B2 ceiling / B1 floor; upper landing
// = the concourse floor; the shaft top stays below the hall's ceiling and LED strips); concourse = every street
// lift facility (LFT-2 / LFT-3, concourse floor to the street datum). Upper landing = size y - shaft_head.
function lift(p: Params, [sx, sy, sz]: Size, shell: ShellLinks): string[] {
  if (p.level !== "platform" && p.level !== "concourse") return [`level must be platform or concourse, got ${JSON.stringify(p.level)}`];
  const keys = ["shaft_head", "post_width", "roof_thickness", "door_width", "door_height", "door_depth", "car_clearance", "car_height", "car_door_depth", "edge", "car_window"];
  const e = basics(p, keys, [], ["material_frame", "material_glass", "material_car"]);
  if (keys.some((k) => !(num(p, k) > 0))) e.push(`${keys.join(", ")} must be > 0`);
  const platform = p.level === "platform";
  const shafts = shell.facilities.filter((x) => x.kind === "lift" && x.level === p.level);
  if (shafts.length === 0) e.push(`params/shell.yaml has no ${p.level}-level lift to fit`);
  for (const f of shafts) {
    if (!near(sx, f.length)) e.push(`budget length ${sx} must equal ${f.id} length ${f.length} (shell void)`);
    if (!near(sz, f.width)) e.push(`budget depth ${sz} must equal ${f.id} width ${f.width} (shell void)`);
  }
  const upper = sy - num(p, "shaft_head");
  const [shellUpper, formula] = platform ? [shell.levels.concourse_ffl - shell.levels.platform_ffl, "concourse_ffl - platform_ffl"] : [shell.levels.street_datum - shell.levels.concourse_ffl, "street_datum - concourse_ffl"];
  if (!near(upper, shellUpper)) e.push(`upper landing ${+upper.toFixed(6)} (budget height ${sy} - shaft_head ${num(p, "shaft_head")}) must equal params/shell.yaml ${formula} ${shellUpper}`);
  const ceiling = shell.levels.concourse_ffl + shell.concourse.ceiling.hall_height - shell.lighting.led.depth;
  if (platform && !(sy < ceiling)) e.push(`shaft top ${sy} must stay below the hall's ceiling and LED strips (${+ceiling.toFixed(6)})`);
  for (const f of shafts) if (f.doors !== undefined && f.doors !== "front" && f.doors !== "both") e.push(`${f.id} doors must be front or both, got ${JSON.stringify(f.doors)}`);
  const carFront = Math.min(sx, sz) - 2 * (num(p, "post_width") + num(p, "car_clearance"));
  if (!(num(p, "door_width") < carFront)) e.push(`door_width ${num(p, "door_width")} must fit the car front (${+carFront.toFixed(6)})`);
  if (!(num(p, "car_height") < num(p, "shaft_head"))) e.push(`car_height ${num(p, "car_height")} must be < shaft_head ${num(p, "shaft_head")}`);
  if (!(num(p, "door_height") < num(p, "car_height"))) e.push("door_height must be < car_height");
  if (!(num(p, "door_depth") < num(p, "post_width"))) e.push("door_depth < post_width (door leaves sit in the front post band)");
  const [bars, portal, rail, hoist] = [p.transom, p.portal, p.guide_rail, p.hoist].map((v) => (v ?? {}) as Params) as [Params, Params, Params, Params];
  if (!(num(p, "roof_thickness") < num(p, "shaft_head") - num(p, "door_height") - num(portal, "head"))) e.push("roof_thickness must leave glass above the portal of the upper landing doors");
  if (!near(sx, sz)) e.push(`the shaft must be square (${sx} x ${sz}): its sides are one drawing turned round`);
  if (!(num(p, "door_width") / 2 + num(portal, "jamb") < sx / 2 - num(p, "post_width"))) e.push(`portal.jamb ${num(portal, "jamb")}: the portal must fit between the posts`);
  if (!(num(portal, "back") >= 0 && num(p, "door_depth") + num(portal, "back") < num(p, "post_width"))) e.push("portal.back: the doors must stand behind the front of their portal");
  const [display, panel, window] = [portal.display, portal.panel, p.door_window].map((v) => (v ?? []) as number[]) as [number[], number[], number[]];
  if (!(display[0]! < num(p, "door_width") && display[1]! < num(portal, "head") && panel[0]! < num(portal, "jamb") && 0 < panel[1]! && panel[1]! < panel[2]! && panel[2]! < num(p, "door_height"))) e.push("portal: the display must fit its head and the panel its upright");
  if (!(0 < window[0]! && window[0]! < window[1]! && window[1]! < num(p, "door_width") / 2 && 0 < window[2]! && window[2]! < window[3]! && window[3]! < num(p, "door_height"))) e.push("door_window must lie in a door leaf (door_width / 2 x door_height)");
  const heights = { "transom.plinth": num(bars, "plinth"), "transom.low": num(bars, "low"), "portal head": num(p, "door_height") + num(portal, "head"), "transom.band": upper - num(bars, "band") };
  e.push(...ordered(heights, Object.keys(heights)));
  if (!(num(bars, "depth") < num(p, "post_width") && num(bars, "height") < num(bars, "pitch"))) e.push("transom: depth < post_width and height < pitch");
  if (!(num(p, "car_window") < num(p, "door_height") && num(rail, "height") < num(p, "car_clearance"))) e.push("car_window must be < door_height and guide_rail.height < car_clearance");
  if (!(num(hoist, "from") > num(rail, "flange") / 2 && num(hoist, "from") + num(hoist, "width") < sx / 2 - num(p, "post_width") && num(hoist, "thickness") < num(p, "car_clearance"))) e.push("hoist: the counterweight must hang between guide rail and post, beside the car");
  if (!(num(p, "roof_thickness") + num(hoist, "below_cap") + num(hoist, "wheel") + num(hoist, "height") + num(hoist, "over_floor") < num(p, "shaft_head"))) e.push("hoist: the counterweight must hang under its wheel, over the upper floor");
  e.push(...lampErrors((p.lamp ?? {}) as Params));
  return e;
}

const ordered = (p: Params, keys: string[]): string[] => {
  const e: string[] = [];
  for (let i = 1; i < keys.length; i++) {
    const [a, b] = [keys[i - 1] as string, keys[i] as string];
    if (!(num(p, a) <= num(p, b))) e.push(`${a} ${num(p, a)} must be <= ${b} ${num(p, b)}`);
  }
  return e;
};

// Platform bench: one flat slab on four legs, each on a foot plate. The budget size is the box over the plates.
function platformBench(p: Params, [, sy, sz]: Size): string[] {
  const keys = ["slab_thickness", "leg_width", "leg_inset", "plate_width", "plate_thickness", "bevel_width"];
  const e = common(p, keys, [], ["material_steel", "material_plate"]);
  if (keys.some((k) => !(num(p, k) > 0))) e.push(`${keys.join(", ")} must be > 0`);
  if (!(num(p, "plate_width") >= num(p, "leg_width") + 2 * num(p, "leg_inset"))) e.push(`plate_width ${num(p, "plate_width")} must reach the edge of the slab (leg_width + 2 x leg_inset)`);
  if (!(2 * num(p, "plate_width") < sz)) e.push(`two foot plates (2 x plate_width) must fit in the budget depth ${sz}`);
  if (!(num(p, "slab_thickness") + num(p, "plate_thickness") < sy)) e.push(`slab_thickness + plate_thickness must leave room for the legs under ${sy}`);
  if (!(2 * num(p, "bevel_width") < Math.min(num(p, "slab_thickness"), num(p, "leg_width"), num(p, "plate_thickness")))) e.push(`bevel_width ${num(p, "bevel_width")} must leave flat faces on the slab, the legs and the plates`);
  return e;
}

// Ticket machine: between two cheeks from the floor up the kick plates, the door with its tray, the ledge, the console that leans back and the head.
const MACHINE_LIGHTS = ["lamp", "letters", "ground", "bar", "wait", "stop", "change", "go", "ready", "off"];
const MACHINE_MODULES = ["help", "notes", "card", "tickets"];

function ticketMachine(p: Params, [sx, sy, sz]: Size): string[] {
  const keys = ["edge", "gap", "cap"];
  const e = basics(p, keys, [], ["material_frame", "material_side", "material_panel", "material_gap", "material_pad", "material_key"]);
  if (keys.some((k) => !(num(p, k) > 0))) e.push(`${keys.join(", ")} must be > 0`);
  const lights = (p.lights ?? {}) as Params;
  if (!isFinish(p.glass_finish)) e.push("glass_finish must be [metallic, roughness] in 0..1");
  if (!isHex(p.glass_colour) || MACHINE_LIGHTS.some((k) => !isHex(lights[k]))) e.push(`glass_colour and lights (${MACHINE_LIGHTS.join(", ")}) must be "#RRGGBB"`);
  const [cheek, doors, tray, ledge, desk, screen, modules, head] = ["cheek", "doors", "tray", "ledge", "console", "screen", "modules", "head"].map((k) => (p[k] ?? {}) as Params) as [Params, Params, Params, Params, Params, Params, Params, Params];
  const list = (q: Params, k: string, n: number): number[] => (Array.isArray(q[k]) && q[k].length === n ? (q[k] as number[]) : new Array<number>(n).fill(Number.NaN));
  const [plates, nose, waist, foot, brow, front] = [list(doors, "heights", 4), list(ledge, "nose", 2), list(cheek, "waist", 2), list(desk, "foot", 2), list(desk, "head", 2), list(head, "front", 2)] as [number[], number[], number[], number[], number[], number[]];
  const rows = [num(cheek, "foot"), ...plates, num(ledge, "bottom"), ...nose, num(ledge, "top"), num(cheek, "bend"), waist[1]!, brow[1]!, front[1]!, num(cheek, "brow"), sy - num(p, "cap"), sy];
  if (!(rows[0]! > 0 && rows.every((y, i) => i === 0 || rows[i - 1]! < y))) e.push(`heights must rise from the foot of the cheeks over doors, ledge, bend and waist of the cheeks, console and head to the cap: ${rows.join(" < ")}`);
  if (!(foot[1]! > nose[1]! && foot[1]! < num(ledge, "top"))) e.push("console.foot must lie behind the ledge, between its nose and its top");
  const inwards = [sz / 2, num(cheek, "front"), num(doors, "front"), foot[0]!, waist[0]!, brow[0]!];
  if (!(inwards.every((z, i) => i === 0 || inwards[i - 1]! > z) && front[0]! + num(head, "lean") < sz / 2)) e.push(`depths must fall from half the budget depth over cheeks, doors, foot of the console and waist to its head: ${inwards.join(" > ")}; the head stays inside`);
  const half = sx / 2 - num(cheek, "thickness");
  if (!(2 * num(p, "edge") < num(cheek, "thickness"))) e.push(`edge ${num(p, "edge")} must leave a flat edge on the cheeks`);
  // Where the parts lie on the console, [left, right, lower, upper].
  const areas: Record<string, number[]> = { screen: list(screen, "area", 4), ...Object.fromEntries(MACHINE_MODULES.map((k) => [k, list(modules, k, 4)])) };
  if (Object.keys(modules).sort().join() !== [...MACHINE_MODULES].sort().join()) e.push(`modules must be ${MACHINE_MODULES.join(", ")}`);
  const long = Math.hypot(brow[0]! - foot[0]!, brow[1]! - foot[1]!);
  for (const [name, [u0, u1, v0, v1]] of Object.entries(areas) as [string, Size4][]) {
    if (!(-half < u0 && u0 < u1 && u1 < half && 0 < v0 && v0 < v1 && v1 < long)) e.push(`${name} must lie on the console (${half.toFixed(3)} m to each side, ${long.toFixed(3)} m up)`);
    for (const [other, [a0, a1, b0, b1]] of Object.entries(areas) as [string, Size4][]) if (name < other && u0 < a1 && a0 < u1 && v0 < b1 && b0 < v1) e.push(`${name} and ${other} overlap on the console`);
  }
  const [u0, u1, v0, v1] = areas.screen as Size4;
  if (!(num(screen, "border") > 0.022 && 2 * num(screen, "border") < Math.min(u1 - u0, v1 - v0))) e.push("screen.border must cover the 22 mm bezel and leave a picture");
  const [t0, t1, b0, b1] = list(tray, "area", 4) as Size4;
  const frame = num(tray, "frame");
  if (!(-half < t0 - frame && t1 + frame < half - num(p, "gap") && plates[2]! < b0 - frame && b1 + frame < plates[3]! - num(p, "gap"))) e.push("tray.area with its frame must lie in the door");
  if (!(num(tray, "flap") > 0 && num(tray, "flap") + 0.01 < b1 - b0 && num(tray, "lean_deg") > 0 && num(tray, "flap") * Math.sin((num(tray, "lean_deg") * Math.PI) / 180) < num(tray, "depth"))) e.push("tray.flap must hang inside the tray and leave a gap under it");
  const [l0, l1, m0, m1] = list(head, "lamp", 4) as Size4;
  if (!(-half < l0 && l0 < l1 && l1 < half && 0 < m0 && m0 < m1 && m1 < Math.hypot(front[0]! - brow[0]!, front[1]! - brow[1]!))) e.push("head.lamp must lie on the underside of the head");
  if (!(num(head, "letter") > 0 && num(head, "letter") + 2 * num(head, "frame") < sy - num(p, "cap") - front[1]!)) e.push("head.letter must fit into the sign");
  return e;
}

// Shared Ratangga car (both cars): cross-section, doors aligned to the PSD bays, livery. A car of length L has
// doors_per_side doors at pitch L / doors_per_side, centred at -L/2 + pitch (i + 0.5): the pitch must equal the
// shell's PSD door pitch and the train (track.train_cars cars) must have exactly psd.door_count_per_side doors,
// so with the cars coupled end to end every car door centre is a PSD bay centre (README "Ratangga cars").
function car(p: Params, [sx, sy, sz]: Size, shell: ShellLinks, ctx: Context): string[] {
  const keys = ["body_bottom", "floor_height", "eave_height", "roof_crown", "edge_radius", "seam_width", "set_in", "seal_width", "gutter", "sill_seam", "door_width", "door_height", "door_seam", "door_leaf_inset", "door_leaf_depth", "door_seal", "door_frame", "door_corner", "vestibule_inset", "stripe_bottom", "stripe_top", "window_bottom", "window_top", "window_inset", "window_margin", "window_post", "window_longest", "window_corner", "gangway_depth", "gangway_width", "gangway_height", "gangway_fold", "gangway_corner", "headlight_emission"];
  const e = basics(p, keys, ["doors_per_side"], ["material_body"]);
  if (keys.some((k) => !(num(p, k) > 0))) e.push(`${keys.join(", ")} must be > 0`);
  const livery = (p.livery ?? {}) as Record<string, unknown>;
  const finish = (p.finish ?? {}) as Record<string, unknown>;
  for (const k of LIVERY) {
    if (!isHex(livery[k])) e.push(`livery.${k} must be an sRGB hex colour #RRGGBB`);
    if (!isFinish(finish[k])) e.push(`finish.${k} must be [metallic, roughness] in 0..1`);
  }
  for (const k of [...Object.keys(livery), ...Object.keys(finish)]) if (!LIVERY.includes(k)) e.push(`livery/finish ${k} is not a livery colour (${LIVERY.join(", ")})`);
  const doorTop = num(p, "floor_height") + num(p, "door_height");
  e.push(...ordered(p, ["body_bottom", "floor_height", "stripe_bottom", "stripe_top", "window_bottom", "window_top"]));
  if (!(num(p, "stripe_bottom") < num(p, "stripe_top") && num(p, "window_bottom") < num(p, "window_top"))) e.push("stripe and window band must have height");
  if (!(num(p, "window_top") <= doorTop && doorTop <= num(p, "eave_height"))) e.push(`door top ${doorTop} (floor_height + door_height) must be between window_top and eave_height`);
  if (!(num(p, "eave_height") < num(p, "roof_crown") && num(p, "roof_crown") < sy)) e.push(`eave_height < roof_crown < budget height ${sy} (the roof units fill the rest)`);
  if (!(2 * num(p, "window_inset") < num(p, "window_top") - num(p, "window_bottom"))) e.push("2 x window_inset must be < the window band height");
  // Nothing may stand out of the 3.0 m: the screen doors are 13 cm away. The wheels stand on the rail, the roof units reach the full height.
  const [bogie, units] = [(p.bogie ?? {}) as Params, (p.roof_units ?? {}) as Params];
  const across = [num(bogie, "frame_out") + 0.1, num(units, "width") / 2, ...((p.under_boxes ?? []) as number[][]).flatMap((b) => [Math.abs(b[3]!), Math.abs(b[4]!)]), ...[p.under_tanks, p.under_pipes].flatMap((round) => (round ?? []) as number[][]).map((t) => Math.abs(t[3]!) + t[4]!)];
  if (!across.every((z) => z < sz / 2)) e.push(`bogies, boxes, tanks, pipes and roof units must stay inside half the width ${sz / 2}`);
  if (!(num(p, "under_middle") > 0 && num(p, "under_middle") < num(p, "body_bottom"))) e.push("under_middle must lie between the rail and the floor");
  if (!near(num(units, "top"), sy)) e.push(`roof_units.top must equal the budget height ${sy}`);
  if (!(2 * num(bogie, "wheel_radius") < num(p, "body_bottom") + 0.1)) e.push("bogie.wheel_radius: the wheels must fit under the floor");
  if (!near(num(bogie, "gauge"), shell.track.gauge)) e.push(`bogie.gauge ${num(bogie, "gauge")} must equal params/shell.yaml track.gauge ${shell.track.gauge}`);
  // Vertical datum (review I-3): the shell's platform floor is floor_height above the rail top, so a car stopped
  // with its floor at platform level stands on the rails.
  if (!near(num(p, "floor_height"), shell.track.bed_depth)) e.push(`floor_height ${num(p, "floor_height")} must equal params/shell.yaml track.bed_depth ${shell.track.bed_depth} (platform floor to rail top)`);
  const n = num(p, "doors_per_side");
  const pitch = sx / n;
  const width = num(p, "door_width");
  if (!near(pitch, shell.psd.door_pitch)) e.push(`door pitch ${+pitch.toFixed(6)} (budget length ${sx} / doors_per_side ${n}) must equal params/shell.yaml psd.door_pitch ${shell.psd.door_pitch}`);
  if (!near(n * shell.track.train_cars, shell.psd.door_count_per_side)) e.push(`doors_per_side ${n} x track.train_cars ${shell.track.train_cars} must equal params/shell.yaml psd.door_count_per_side ${shell.psd.door_count_per_side} (one PSD bay per car door)`);
  const opening = num(ctx.props["psd-panel"] ?? {}, "door_opening");
  if (!(width < opening)) e.push(`door_width ${width} must be < psd-panel door_opening ${opening} (stopping tolerance)`);
  if (!(width > 4 * num(p, "door_seam"))) e.push("door_width must exceed 4 x door_seam");
  if (!(num(p, "door_leaf_inset") + num(p, "door_leaf_depth") < num(p, "vestibule_inset"))) e.push("door_leaf_inset + door_leaf_depth must be < vestibule_inset (leaves slide in front of the vestibule)");
  const endPier = pitch / 2 - width / 2;
  if (!(num(p, "gangway_depth") < endPier)) e.push(`gangway_depth must be < the end pier ${endPier} (car end to first door edge)`);
  const [side, wall] = (p.gangway_wall ?? []) as [number, number];
  if (!(num(p, "gangway_width") + 2 * side < sz - 2 * num(p, "edge_radius") && num(p, "floor_height") - wall > num(p, "body_bottom") && num(p, "floor_height") + num(p, "gangway_height") + wall < num(p, "roof_crown"))) e.push("gangway: the bellows must fit the cross-section");
  const sign = (p.side_sign ?? {}) as Params;
  const [beside, above] = [num(sign, "width") / 2 + num(sign, "frame"), num(sign, "height") / 2 + num(sign, "frame")];
  if (!(num(sign, "width") > 0 && num(sign, "height") > 0 && Math.abs(num(sign, "at")) + beside < endPier && num(sign, "middle") - above > num(p, "window_top") && num(sign, "middle") + above < num(p, "eave_height") - num(p, "gutter"))) e.push("side_sign must lie on the wall between the middle doors, over the windows and under the roof");
  // Interior (decision 135): the display housing fits between the door head and the cove, under the flat ceiling.
  const q = (p.interior ?? {}) as Params;
  const housingTop = doorTop + num(q, "display_gap") + num(q, "display_height") + 2 * num(q, "display_border");
  if (!(housingTop < num(q, "cove_bottom_y") && num(q, "cove_bottom_y") < num(q, "ceiling_y") && num(q, "ceiling_y") < sy)) e.push(`interior: door head + display housing ${+housingTop.toFixed(4)} < cove_bottom_y < ceiling_y < car height ${sy}`);
  // End screens: under the grab rail, clear of the door pole, glass inside the frame.
  if (!(num(q, "screen_top") < num(q, "rail_height") - num(q, "rail_radius"))) e.push("interior: screen_top must be < rail_height - rail_radius (under the grab rail)");
  if (!(num(q, "screen_depth") < num(q, "seat_door_gap") - num(q, "pole_from_door") - num(q, "pole_radius"))) e.push("interior: screen_depth must be < seat_door_gap - pole_from_door - pole_radius (clear of the door pole)");
  if (!(num(q, "screen_bottom") + 2 * num(q, "screen_frame") < num(q, "screen_top") && num(q, "screen_glass") < num(q, "screen_depth"))) e.push("interior: screen_bottom + 2 x screen_frame < screen_top and screen_glass < screen_depth");
  if (!(num(q, "screen_glass_alpha") > 0 && num(q, "screen_glass_alpha") < 1)) e.push("interior: screen_glass_alpha must be in (0, 1)");
  return e;
}

function ratanggaMiddle(p: Params, size: Size, shell: ShellLinks, ctx: Context): string[] {
  return car(p, size, shell, ctx);
}

// Head car: the shared car checks plus the nose. The nose module (config/budget.yaml parts.<id>-nose) shares
// the car's cross-section and must leave the last door on the body; what is drawn on the scripted nose must lie in its place.
function ratanggaHead(p: Params, size: Size, shell: ShellLinks, ctx: Context): string[] {
  const [sx, sy, sz] = size;
  const e = car(p, size, shell, ctx);
  if (p.nose !== "tripo" && p.nose !== "scripted") e.push(`nose must be tripo or scripted, got ${JSON.stringify(p.nose)}`);
  const part = ctx.parts[COMPOSITES["ratangga-head"]!.nose];
  if (!part) return [...e, "config/budget.yaml parts.ratangga-head-nose is missing"];
  const [nx, ny, nz] = part.size;
  if (!(near(ny, sy) && near(nz, sz))) e.push(`nose module size y/z ${ny} x ${nz} must equal the car cross-section ${sy} x ${sz}`);
  if (!(nx > 0 && nx < sx)) e.push(`nose module length ${nx} must be in (0, ${sx})`);
  const pitch = sx / num(p, "doors_per_side");
  const lastDoorEdge = sx / 2 - pitch / 2 + num(p, "door_width") / 2;
  if (!(lastDoorEdge <= sx / 2 - nx)) e.push(`the last door (outer edge ${lastDoorEdge}) must be on the body, before the joint at ${sx / 2 - nx} (nose length ${nx})`);
  const [shape, screen, display, lamps, coupler] = ["nose_shape", "windscreen", "display", "lamps", "coupler"].map((k) => (p[k] ?? {}) as Params) as [Params, Params, Params, Params, Params];
  const heights = { stripe_top: num(p, "stripe_top"), "windscreen.bottom": num(screen, "bottom"), "windscreen.top": num(screen, "top"), "windscreen.door_top": num(screen, "door_top"), "display.bottom": num(display, "bottom"), "display.top": num(display, "top"), eave_height: num(p, "eave_height") };
  e.push(...ordered(heights, Object.keys(heights)));
  if (!(num(shape, "foot") > 0 && num(shape, "foot") < num(p, "body_bottom") && num(p, "body_bottom") < num(shape, "tip") && num(shape, "tip") < num(p, "eave_height"))) e.push("nose_shape: 0 < foot < body_bottom < tip < eave_height");
  const edge = (p.front_edge ?? []) as number[][];
  if (!(edge.length > 2 && edge.every(([x, y], i) => x! >= 0 && x! <= nx && (i === 0 || y! > edge[i - 1]![1]!)) && near(edge[0]![1]!, num(shape, "foot")) && near(edge.at(-1)![1]!, num(p, "eave_height")))) e.push(`front_edge must run upwards from nose_shape.foot to eave_height, within the nose length ${nx}`);
  // The window band ends on the cheek in a slanting edge, with a small window behind it whose upper front corner leans back towards the rear one.
  const [cab, inset] = [(p.cab_window ?? {}) as Params, num(p, "window_inset")];
  const slant = (y: number): number => num(cab, "front") - num(cab, "rake") * (y - num(p, "stripe_bottom"));
  const [corner, rear] = [slant(num(p, "window_top") - inset) - inset, num(cab, "rear") + num(cab, "corner")].map((x) => +x.toFixed(4)) as [number, number];
  if (!(corner >= rear)) e.push(`cab_window: its upper front corner ${corner} must be >= rear + corner ${rear}, or the window crosses itself`);
  if (!edge.every(([x, y]) => y! < num(p, "stripe_bottom") || y! > num(p, "window_top") || slant(y!) < x!)) e.push("cab_window: the slanting edge must stay behind front_edge, on the cheek");
  for (const [z, y, r, colour] of (lamps.lenses ?? []) as [number, number, number, string][]) {
    if (!(z - r > num(lamps, "inner") && z + r < num(lamps, "outer") && y - r > num(lamps, "bottom") && y + r < num(lamps, "top") && LIVERY.includes(colour))) e.push(`lamps: the lens at ${z} must lie in its housing and have a livery colour`);
  }
  const field = (display.sign ?? []) as number[];
  if (!(0 < field[0]! && field[0]! < num(display, "half_width") && num(display, "bottom") < field[1]! && field[1]! < field[2]! && field[2]! < num(display, "top"))) e.push("display.sign must lie in the display");
  if (!(num(lamps, "core") > 0 && num(lamps, "core") < 1)) e.push("lamps.core must be a part of the radius, more than 0 and less than 1");
  if (!(num(coupler, "face") + 0.08 < nx && num(coupler, "back") < num(coupler, "face") && num(coupler, "bottom") > num(shape, "foot") && num(coupler, "top") < num(p, "stripe_bottom"))) e.push(`coupler must lie in its pocket behind the tip (nose length ${nx}), between the foot and the stripe`);
  const guard = (p.rail_guard ?? {}) as Params;
  if (!(num(guard, "bottom") > 0 && num(guard, "bottom") < num(shape, "foot") && num(guard, "back") < num(guard, "front") && num(guard, "width") > 0)) e.push("rail_guard must hang under the apron, over the rails");
  const slab = num(p, "joint_slab_ratio") * nx;
  if (!(num(p, "joint_slab_ratio") > 0 && num((p.bogie ?? {}) as Params, "from_middle") + num((p.bogie ?? {}) as Params, "wheelbase") / 2 + num((p.bogie ?? {}) as Params, "wheel_radius") < sx / 2 - nx - slab)) e.push("joint_slab_ratio: the joint face must be clear of the wheels");
  if (!(num(p, "joint_slab_ratio") < 0.5)) e.push("joint_slab_ratio must be < 0.5");
  const probes = p.roof_probe_heights;
  if (!(Array.isArray(probes) && probes.length > 0 && probes.every((y) => typeof y === "number" && y >= num(p, "eave_height") && y < num(p, "roof_crown")))) e.push(`roof_probe_heights must be heights in [eave_height ${num(p, "eave_height")}, ${num(p, "roof_crown")}) (the roof curve)`);
  const r = (p.repaint ?? {}) as Params;
  const unit = (k: string) => num(r, k) >= 0 && num(r, k) <= 1;
  if (!(["dark_max", "bright_min", "neutral_saturation_max", "navy_lightness_max"].every(unit) && num(r, "dark_max") < num(r, "navy_lightness_max") && num(r, "navy_lightness_max") < num(r, "bright_min"))) e.push("repaint: dark_max < navy_lightness_max < bright_min, all in 0..1; neutral_saturation_max in 0..1");
  if (!(num(r, "blue_hue_min") >= 0 && num(r, "blue_hue_min") < num(r, "blue_hue_max") && num(r, "blue_hue_max") <= 360)) e.push("repaint: 0 <= blue_hue_min < blue_hue_max <= 360");
  return e;
}

// One validator per builder in scripts/blender/props.py BUILDERS and COMPOSITES (kept in step by
// tests/scripted.test.ts).
export const SCRIPTED_VALIDATORS: Record<string, (p: Params, size: Size, shell: ShellLinks, ctx: Context) => string[]> = {
  "sign-frame": signFrame,
  "psd-panel": psdPanel,
  "ticket-gate": ticketGate,
  "ticket-gate-wide": ticketGateWide,
  escalator,
  "escalator-concourse": escalator,
  lift,
  "lift-street": lift,
  "platform-bench": platformBench,
  tvm: ticketMachine,
  "ratangga-middle": ratanggaMiddle,
  "ratangga-head": ratanggaHead,
};

export interface ScriptedProps {
  ratangga?: Params;
  props: Record<string, Params>;
}

// A prop's own params over its base: the shared `ratangga` block for cars, the `variant_of` prop's params for a
// variant (what scripts/blender/props.py builds from; `variant_of` itself is dropped).
export function propParams(doc: ScriptedProps, id: string): Params {
  const { variant_of: base, ...own } = doc.props[id] ?? {};
  if (typeof base === "string") return { ...(doc.props[base] ?? {}), ...own };
  return CAR_PROPS.includes(id) ? { ...(doc.ratangga ?? {}), ...own } : own;
}

function loadShellLinks(base: string, issues: string[]): ShellLinks {
  const path = join(base, SHELL_PARAMS);
  if (!existsSync(path)) {
    issues.push(`${SHELL_PARAMS} is missing (scripted props share its PSD and facility values)`);
    return { psd: { height: Number.NaN, door_pitch: Number.NaN, door_count_per_side: Number.NaN }, levels: { platform_ffl: Number.NaN, concourse_ffl: Number.NaN, slab: Number.NaN, street_datum: Number.NaN }, track: { train_cars: Number.NaN, gauge: Number.NaN, bed_depth: Number.NaN }, concourse: { ceiling: { hall_height: Number.NaN } }, lighting: { led: { depth: Number.NaN } }, facilities: [] };
  }
  return loadSourced(path).plain as ShellLinks;
}

export function loadScriptedProps(base: string): ScriptedProps {
  const { plain, issues } = loadSourced(join(base, SCRIPTED_PARAMS));
  const budget = loadSourced(join(base, "config/budget.yaml")).plain as { props: Record<string, { size?: Size }>; parts?: Record<string, Part> };
  const doc = (plain ?? {}) as Partial<ScriptedProps>;
  const props = doc.props;
  if (typeof props !== "object" || props === null) issues.push("props must be a map");
  const shell = loadShellLinks(base, issues);
  const ctx: Context = { props: props ?? {}, parts: budget.parts ?? {}, sizes: Object.fromEntries(Object.entries(budget.props).map(([k, v]) => [k, v.size])) };
  for (const [id, p] of Object.entries(props ?? {})) {
    const size = budget.props[id]?.size;
    const validate = SCRIPTED_VALIDATORS[id];
    if (typeof p.front !== "string" || p.front.trim().length === 0) issues.push(`${id}: front missing: describe the side that faces +Z (README "Prop placement convention")`);
    const variantOf = p.variant_of;
    if (variantOf !== undefined && (typeof variantOf !== "string" || !props?.[variantOf] || props[variantOf]?.variant_of !== undefined || CAR_PROPS.includes(variantOf) || COMPOSITES[variantOf])) {
      issues.push(`${id}: variant_of ${JSON.stringify(variantOf)} must name a scripted prop that is not itself a variant`);
      continue;
    }
    if (CAR_PROPS.includes(id) && (typeof doc.ratangga !== "object" || doc.ratangga === null)) issues.push(`${id}: the shared ratangga block is missing`);
    if (!size) issues.push(`${id}: no size in config/budget.yaml`);
    else if (!validate) issues.push(`${id}: no scripted builder (scripts/blender/props.py)`);
    else issues.push(...validate(propParams(doc as ScriptedProps, id), size, shell, ctx).map((i) => `${id}: ${i}`));
    if (existsSync(join(base, "props", `${id}.yaml`))) issues.push(`${id}: scripted prop must not have a Tripo3D config props/${id}.yaml`);
  }
  if (issues.length > 0) throw new Error(`${SCRIPTED_PARAMS}: ${issues.join("; ")}`);
  // The door sides of a lift are said with its place, in params/shell.yaml.
  for (const [id, p] of Object.entries(props!)) {
    if (SCRIPTED_VALIDATORS[id] === lift) p.doors = shell.facilities.find((f) => f.kind === "lift" && f.level === propParams(doc as ScriptedProps, id).level)?.doors ?? "front";
  }
  return plain as ScriptedProps;
}

export function scriptedPropIds(base: string): string[] {
  if (!existsSync(join(base, SCRIPTED_PARAMS))) return [];
  return [...Object.keys(loadScriptedProps(base).props), ...SETS];
}

export type NoseSource = "tripo" | "scripted";

// Which nose a composite uses: the Tripo3D raw output when params ask for it and raw/props/<nose>.glb exists,
// else the scripted nose (so `make all` passes before the live run).
export function noseSource(base: string, id: string, exists: (p: string) => boolean = existsSync): NoseSource {
  const parts = COMPOSITES[id];
  if (!parts) throw new Error(`${id} is not a composite prop`);
  const wanted = loadScriptedProps(base).props[id]?.nose;
  const raw = join(base, "raw/props", `${parts.nose}.glb`);
  if (wanted !== "tripo" || !exists(raw)) return "scripted";
  // A Git LFS pointer (binary not pulled) also exists; fail clearly instead of in the glb reader (review M-5).
  if (exists === existsSync && readFileSync(raw).subarray(0, 4).toString("latin1") !== "glTF") throw new Error(`raw/props/${parts.nose}.glb is not a GLB (Git LFS pointer? run git lfs pull)`);
  return "tripo";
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
