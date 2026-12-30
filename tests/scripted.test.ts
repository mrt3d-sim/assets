import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { type Accessor, type Document, type Material, type Primitive, getBounds } from "@gltf-transform/core";
import sharp from "sharp";
import { parse, stringify } from "yaml";
import { countTriangles, nodeNames, readGlb } from "../scripts/lib/gltf.ts";
import { SCRIPTED_VALIDATORS, SETS, loadScriptedProps, propParams, scriptedPropIds } from "../scripts/lib/scripted.ts";
import { loadSourced } from "../scripts/lib/sourced.ts";
import { run } from "./run.ts";

const root = join(import.meta.dirname, "..");
const blender = process.env.BLENDER ?? "blender";
const hasBlender = spawnSync(blender, ["--version"], { stdio: "ignore" }).status === 0;
const budget = loadSourced(join(root, "config/budget.yaml")).plain as { props: Record<string, { faces: number; size: [number, number, number] }>; scripted_size_tolerance_m: number };
const shell = loadSourced(join(root, "params/shell.yaml")).plain as {
  psd: { height: number; door_pitch: number; door_count_per_side: number };
  track: { train_cars: number; gauge: number; bed_depth: number };
  levels: { platform_ffl: number; concourse_ffl: number; slab: number; street_datum: number };
  concourse: { ceiling: { hall_height: number } };
  lighting: { led: { depth: number } };
  facilities: { id: string; kind: string; level: string; x: number; z: number; length: number; width: number; rotation_deg: number; doors?: string }[];
};

// Blender draws all three levels of these (scripts/blender/props.py OWN_LEVELS).
const OWN_LEVELS = ["psd-panel", "ticket-gate", "ticket-gate-wide", "lift", "lift-street", "tvm", "ratangga-middle", "ratangga-head"];
const IDS = ["sign-frame", "psd-panel", "ticket-gate", "ticket-gate-wide", "escalator", "escalator-concourse", "lift", "lift-street", "platform-bench", "tvm", "ratangga-middle", "ratangga-head"];

type Doc = { ratangga?: Record<string, unknown>; props: Record<string, Record<string, unknown>> };
type ShellDoc = Record<string, Record<string, unknown>>;

function tempBase(edit: (doc: Doc) => void, editShell: (doc: ShellDoc) => void = () => {}, editBudget: (doc: ShellDoc) => void = () => {}): string {
  const base = mkdtempSync(join(tmpdir(), "scripted-"));
  mkdirSync(join(base, "params"));
  mkdirSync(join(base, "config"));
  mkdirSync(join(base, "props"));
  const budgetDoc = parse(readFileSync(join(root, "config/budget.yaml"), "utf8")) as ShellDoc;
  editBudget(budgetDoc);
  writeFileSync(join(base, "config/budget.yaml"), stringify(budgetDoc));
  const doc = parse(readFileSync(join(root, "params/props.yaml"), "utf8")) as Doc;
  edit(doc);
  writeFileSync(join(base, "params/props.yaml"), stringify(doc));
  const shellDoc = parse(readFileSync(join(root, "params/shell.yaml"), "utf8")) as ShellDoc;
  editShell(shellDoc);
  writeFileSync(join(base, "params/shell.yaml"), stringify(shellDoc));
  return base;
}

const set = (id: string, key: string, value: unknown) => (d: Doc) => {
  (d.props[id]?.[key] as Record<string, unknown>).value = value;
};
const setCar = (path: string, value: unknown) => (d: Doc) => {
  const keys = path.split(".");
  let node = d.ratangga as Record<string, unknown>;
  for (const k of keys) node = node[k] as Record<string, unknown>;
  node.value = value;
};
// Some values of a group that stands in one `value`, of the shared car or of one prop.
const setIn = (key: string, values: Record<string, unknown>, id?: string) => (d: Doc) => {
  Object.assign(((id ? d.props[id] : d.ratangga)?.[key] as { value: Record<string, unknown> }).value, values);
};

test("params/props.yaml: scripted props, sourced, valid, each declares its front, no Tripo3D config", () => {
  assert.deepEqual(scriptedPropIds(root), [...IDS, ...SETS]);
  assert.deepEqual(Object.keys(SCRIPTED_VALIDATORS), IDS);
  const props = loadScriptedProps(root).props;
  assert.equal(props["sign-frame"]?.material, "mat.sign-panel");
  assert.equal(props["sign-frame"]?.rod_length, 0.1);
  assert.equal(props["psd-panel"]?.material_glass, "mat.psd-glass");
  for (const id of IDS) assert.ok(typeof props[id]?.front === "string" && (props[id]?.front as string).length > 0, id);
});

test("psd-panel shares the shell's PSD door pitch and height", () => {
  const size = budget.props["psd-panel"]?.size ?? [0, 0, 0];
  assert.equal(size[0], shell.psd.door_pitch);
  assert.equal(size[1], shell.psd.height);
});

test("escalator shares the shell's ESC-P footprint and platform-to-concourse rise (8 m); overall height = rise + balustrade", () => {
  const size = budget.props.escalator?.size ?? [0, 0, 0];
  const p = loadScriptedProps(root).props.escalator as Record<string, number>;
  const rise = shell.levels.concourse_ffl - shell.levels.platform_ffl;
  assert.equal(rise, 8);
  assert.deepEqual(size, [17.5, 9, 1.6]);
  assert.equal(size[1], rise + p.balustrade_height!);
  for (const f of shell.facilities.filter((x) => x.kind === "escalator" && x.level === "platform")) assert.deepEqual([size[0], size[2]], [f.length, f.width], f.id);
  assert.equal(p.incline_deg, 30);
  const landing = (size[0] - rise / Math.tan((p.incline_deg! * Math.PI) / 180)) / 2;
  assert.ok(Math.abs(landing - 1.822) < 1e-3, `landing ${landing}`);
});

test("escalator-concourse: ESC-C variant of the escalator, rise = street_datum - concourse_ffl (10 m) at 30 deg in the 21 m footprint", () => {
  const size = budget.props["escalator-concourse"]?.size ?? [0, 0, 0];
  const doc = loadScriptedProps(root);
  const p = propParams(doc, "escalator-concourse") as Record<string, number>;
  const rise = shell.levels.street_datum - shell.levels.concourse_ffl;
  assert.equal(rise, 10);
  assert.deepEqual(size, [21, 11, 1.6]);
  assert.equal(size[1], rise + p.balustrade_height!);
  for (const f of shell.facilities.filter((x) => x.kind === "escalator" && x.level === "concourse")) assert.deepEqual([size[0], size[2]], [f.length, f.width], f.id);
  assert.equal(p.incline_deg, 30);
  const landing = (size[0] - rise / Math.tan((p.incline_deg! * Math.PI) / 180)) / 2;
  assert.ok(Math.abs(landing - 1.84) < 1e-3, `landing ${landing}`);
  const base = propParams(doc, "escalator");
  for (const [k, v] of Object.entries(base)) if (!["front", "level"].includes(k)) assert.deepEqual(p[k], v, `same style as the ESC-P prop: ${k}`);
});

test("lift: shaft = LFT-1 footprint, upper landing = concourse floor, top below the ceiling of the hall and its LED strips, doors as at LFT-1", () => {
  const [sx, sy, sz] = budget.props.lift?.size ?? [0, 0, 0];
  const p = loadScriptedProps(root).props.lift as Record<string, number>;
  const lft = shell.facilities.find((f) => f.id === "LFT-1")!;
  assert.deepEqual([sx, sy, sz], [lft.length, 11, lft.width]);
  assert.equal(sy - p.shaft_head!, shell.levels.concourse_ffl - shell.levels.platform_ffl);
  assert.ok(sy < shell.levels.concourse_ffl + shell.concourse.ceiling.hall_height - shell.lighting.led.depth);
  assert.equal((p as Record<string, unknown>).doors, lft.doors ?? "front");
  assert.equal(loadScriptedProps(root).props["lift-street"]!.doors, "front", "a street lift says nothing of its doors: one side");
});

test("lift-street: street lift variant of the lift, shaft = the LFT-2 / LFT-3 footprints, upper landing = street datum (10 m)", () => {
  const [sx, sy, sz] = budget.props["lift-street"]?.size ?? [0, 0, 0];
  const doc = loadScriptedProps(root);
  const p = propParams(doc, "lift-street") as Record<string, number>;
  assert.equal(doc.props["lift-street"]?.variant_of, "lift");
  assert.deepEqual([sx, sy, sz], [2, 13, 2]);
  assert.equal(sy - p.shaft_head!, shell.levels.street_datum - shell.levels.concourse_ffl);
  const lifts = shell.facilities.filter((f) => f.kind === "lift" && f.level === "concourse");
  assert.deepEqual(lifts.map((f) => f.id), ["LFT-2", "LFT-3"]);
  for (const f of lifts) assert.deepEqual([sx, sz], [f.length, f.width], f.id);
});

test("scripted builders in props.py (BUILDERS, COMPOSITES) match the TS validators", () => {
  const py = readFileSync(join(root, "scripts/blender/props.py"), "utf8");
  const ids = ["BUILDERS:", "COMPOSITES:"].flatMap((name) => {
    const block = py.slice(py.indexOf(name), py.indexOf("}", py.indexOf(name)));
    return [...block.matchAll(/"([a-z0-9-]+)":/g)].map((m) => m[1]);
  });
  assert.deepEqual(ids, Object.keys(SCRIPTED_VALIDATORS));
});

test("ratangga cars: door pitch = shell PSD pitch, one PSD bay per car door, door narrower than the PSD opening", () => {
  const size = budget.props["ratangga-middle"]?.size ?? [0, 0, 0];
  const props = loadScriptedProps(root);
  const car = props.ratangga as Record<string, number>;
  assert.equal(size[0] / car.doors_per_side!, shell.psd.door_pitch);
  assert.equal(car.doors_per_side! * shell.track.train_cars, shell.psd.door_count_per_side);
  const opening = (props.props["psd-panel"] as Record<string, number>).door_opening!;
  assert.equal((opening - car.door_width!) / 2, 0.35, "stopping tolerance each way");
  assert.deepEqual(budget.props["ratangga-head"]?.size, size, "both cars share the size and cross-section");
  assert.equal(car.floor_height, shell.track.bed_depth, "car floor height = platform floor to rail top (review I-3)");
});

test("scripted params fail loudly: provenance, geometry, front, shell drift, unknown prop, conflicting Tripo3D YAML", () => {
  const cases: [(d: Doc) => void, RegExp, ((d: ShellDoc) => void)?, ((d: ShellDoc) => void)?][] = [
    [(d) => delete (d.props["sign-frame"]?.rod_length as Record<string, unknown>).assumption, /sign-frame\.rod_length: missing source or assumption/],
    [set("sign-frame", "rod_length", 0.6), /rod_length 0\.6 must be > 0 and < budget height 0\.6/],
    [set("sign-frame", "rod_diameter", 0.05), /rod_diameter 0\.05 must fit on the flat panel top/],
    [set("sign-frame", "bevel_width", 0.03), /bevel_width 0\.03 must leave a flat face/],
    [set("sign-frame", "rod_segments", 2.5), /rod_segments must be an integer >= 3/],
    [(d) => delete d.props["sign-frame"]?.front, /sign-frame: front missing/],
    [(d) => delete d.props["psd-panel"]?.front, /psd-panel: front missing/],
    [set("psd-panel", "door_opening", 4.8), /psd-panel: door_opening \+ 2 x \(jamb_width \+ post_width\) must be < budget width 5/],
    [set("psd-panel", "header_strip_height", 0.5), /psd-panel: header_strip_height must be < header_height/],
    [set("psd-panel", "sill_tone", 1.2), /psd-panel: sill_roughness, sill_tone, steel_tone, header_tone and printed_tone must be at most 1/],
    [set("psd-panel", "leaf_offset", 0.09), /psd-panel: leaf_offset \+ leaf_depth \/ 2 must stay inside/],
    [set("psd-panel", "leaf_offset", 0.015), /psd-panel: leaf band \(leaf_offset - leaf_depth \/ 2\) must clear the fixed glass plane/],
    [set("psd-panel", "door_opening", 2.45), /psd-panel: an open leaf \(door_opening 2\.45\) must stay inside the posts/],
    [set("psd-panel", "material_glass", "glass"), /psd-panel: material_glass must be a mat\.\* token/],
    [set("psd-panel", "kick_plate", 2), /psd-panel: leaf height 2\.07 \(budget height - sill - header\) must leave glass over the kick_plate/],
    [set("psd-panel", "seal", 0.03), /psd-panel: seal must be < printed/],
    [set("psd-panel", "edge", 0.02), /psd-panel: edge 0\.02 must leave flat faces on leaves and jambs/],
    [set("psd-panel", "header_joints", [2.45]), /psd-panel: header_joints must be places between the posts/],
    [setIn("sign", { from: 0.9 }, "psd-panel"), /psd-panel: sign must lie on the glass of a door leaf/],
    [setIn("glass_look", { opacity: 0.3 }, "psd-panel"), /psd-panel: glass_look needs a colour \(#RRGGBB\) and an opacity under/],
    [set("psd-panel", "frosted", [1.5, 1.4]), /psd-panel: frosted must be a stripe across the glass/],
    [setIn("lamp", { colour: "green" }, "psd-panel"), /psd-panel: lamp needs a colour #RRGGBB/],
    [setIn("display", { height: 0.12 }, "psd-panel"), /psd-panel: display needs a colour #RRGGBB and must lie in the strip/],
    [() => {}, /psd-panel: budget width 5 must equal params\/shell\.yaml psd\.door_pitch 4\.5/, (s) => ((s.psd?.door_pitch as Record<string, unknown>).value = 4.5)],
    [() => {}, /psd-panel: budget height 2\.4 must equal params\/shell\.yaml psd\.height 2\.6/, (s) => ((s.psd?.height as Record<string, unknown>).value = 2.6)],
    [(d) => delete d.props["ticket-gate"]?.front, /ticket-gate: front missing/],
    [set("ticket-gate", "flap_reach", 0.27), /ticket-gate: flap_reach must retract into the body depth 0\.26/],
    [set("ticket-gate", "lane_pitch", 0.8), /ticket-gate: two closed flaps \(2 x flap_reach\) must leave a gap in the 0\.5 m lane/],
    [set("ticket-gate-wide", "wide_lane", 1.0), /ticket-gate-wide: budget depth 1\.5 must equal 2 x cabinet_depth \+ wide_lane \(1\.6\)/],
    [set("ticket-gate-wide", "cabinet_depth", 0.25), /ticket-gate-wide: cabinet_depth 0\.25 must equal the ticket-gate budget depth 0\.3/],
    [setIn("console", { screen: [0.225, 0.46] }, "ticket-gate"), /ticket-gate: console: the reader on its field and the screen above it must lie on the 0\.4\d\d m of the slope/],
    [setIn("hood", { bottom: 0.69 }, "ticket-gate"), /ticket-gate: flap_top 0\.7 must be <= hood\.bottom 0\.69/],
    [setIn("cassette", { frame: 0.025 }, "ticket-gate"), /ticket-gate: cassette\.frame must leave room for the slot/],
    [setIn("lamp", { colour: "green" }, "ticket-gate"), /ticket-gate: lamp needs a colour #RRGGBB/],
    [set("ticket-gate-wide", "leaf_top", 0.74), /ticket-gate-wide: leaf_bottom < leaf_top < hood\.bottom 0\.73, or an open leaf reaches into the hood/],
    [() => {}, /ticket-gate: budget length 1\.6 must fit GATE-1 width 1\.2/, (s) => ((s.facilities as unknown as Record<string, unknown>[]).find((f) => f.id === "GATE-1")!.width = 1.2)],
    [(d) => delete d.props.escalator?.front, /escalator: front missing/],
    [set("escalator", "balustrade_height", 0.9), /escalator: rise 8\.1 \(budget height 9 - balustrade_height 0\.9\) must equal params\/shell\.yaml concourse_ffl - platform_ffl 8/],
    [set("escalator", "incline_deg", 35), /escalator: incline_deg 35 > 30 needs rise <= max_rise_above_standard 6 \(rise 8\)/],
    [set("escalator", "max_incline_deg", 28), /escalator: incline_deg must be in \(0, max_incline_deg 28\]/],
    [set("escalator", "handrail_height", 1.0), /escalator: handrail_height must be < balustrade_height - deck_height/],
    [set("escalator", "bend_radius", 1.4), /escalator: comb_setback 0\.66 and bend_radius 1\.4 must leave two level steps \(0\.7867 m for 0\.8\)/],
    [set("escalator", "comb_setback", 0.55), /escalator: comb_setback 0\.55 must be >= 1\.5 x step_depth, or one sees steps appear/],
    [set("escalator", "comb_depth", 0.7), /escalator: comb_depth must be < comb_setback/],
    [set("escalator", "comb_glow", 0.65), /escalator: comb_glow must be < half the width between the skirts/],
    [set("escalator", "tread_height", 0.02), /escalator: plate_thickness 0\.02 must be > tread_height \+ comb_tip/],
    [set("escalator", "lamp_height", 0.09), /escalator: lamp_height 0\.09 must fit the skirt over the landing plate/],
    [set("escalator", "brush_height", 0.07), /escalator: brush_height \+ rail_height must fit the skirt over the steps/],
    [set("escalator", "line_side", 0.7), /escalator: line_back and line_side must leave a tread between the yellow lines/],
    [set("escalator", "truss_depth", 0.25), /escalator: truss_depth must be > 0\.2792, or the steps show below/],
    [set("escalator", "rib_texture_px", 12), /escalator: rib_texture_px must be a multiple of 8/],
    [set("escalator", "rib_groove", 1), /escalator: rib_groove must be in \(0, 1\)/],
    [set("escalator", "inlet_width", 0.16), /escalator: glass_thickness, handrail_width and inlet_width must fit on the skirt/],
    [set("escalator", "inlet_segments", 12), /escalator: inlet_segments must be a multiple of 4 and >= 16/],
    [set("escalator", "inlet_segments", 18), /escalator: inlet_segments must be a multiple of 4 and >= 16/],
    [set("escalator", "finish", [0.6]), /escalator: finish must be \[metallic, roughness\] in 0\.\.1/],
    [(d) => ((d.props.escalator!.colours as Record<string, Record<string, unknown>>).glow!.value = "amber"), /escalator: colours\.glow must be an sRGB hex colour/],
    [() => {}, /escalator: budget length 17\.5 must equal ESC-P1 length 17 \(shared ESC footprint\)/, (s) => ((s.facilities as unknown as Record<string, unknown>[]).find((f) => f.id === "ESC-P1")!.length = 17)],
    // A 16.5 m ESC-P footprint (budget and every ESC-P) leaves (16.5 - 8 / tan 30) / 2 = 1.322 m landings at the 8 m rise.
    [() => {}, /escalator: landing length 1\.32\d* must be >= min_landing 1\.5/, (s) => {
      for (const f of s.facilities as unknown as Record<string, unknown>[]) if (/^ESC-P/.test(f.id as string)) f.length = 16.5;
    }, (b) => ((b.props as Record<string, Record<string, Record<string, unknown>>>).escalator!.size!.value = [16.5, 9, 1.6])],
    [() => {}, /escalator: params\/shell\.yaml has no platform-level escalator/, (s) => {
      for (const f of s.facilities as unknown as Record<string, unknown>[]) if (f.kind === "escalator") f.level = "concourse";
    }],
    [() => {}, /escalator-concourse: budget depth 1\.6 must equal ESC-C1 width 1\.8/, (s) => ((s.facilities as unknown as Record<string, unknown>[]).find((f) => f.id === "ESC-C1")!.width = 1.8)],
    [(d) => ((d.props["escalator-concourse"] as Record<string, unknown>).level = "street"), /escalator-concourse: level must be platform or concourse/],
    [(d) => ((d.props["escalator-concourse"] as Record<string, unknown>).variant_of = "travelator"), /escalator-concourse: variant_of "travelator" must name a scripted prop that is not itself a variant/],
    [() => {}, /escalator-concourse: rise 10 \(budget height 11 - balustrade_height 1\) must equal params\/shell\.yaml street_datum - concourse_ffl 11 \(ESC-C rise\)/, (s) => ((s.levels?.street_datum as Record<string, unknown>).value = 19)],
    [() => {}, /escalator-concourse: params\/shell\.yaml has no concourse-level escalator/, (s) => {
      for (const f of s.facilities as unknown as Record<string, unknown>[]) if (f.kind === "escalator") f.level = "platform";
    }],
    [(d) => delete d.props.lift?.front, /lift: front missing/],
    [() => {}, /lift: budget length 2 must equal LFT-1 length 2\.2/, (s) => ((s.facilities as unknown as Record<string, unknown>[]).find((f) => f.id === "LFT-1")!.length = 2.2)],
    [set("lift", "shaft_head", 2.5), /lift: upper landing 8\.5 \(budget height 11 - shaft_head 2\.5\) must equal params\/shell\.yaml concourse_ffl - platform_ffl 8/],
    [() => {}, /lift: shaft top 11 must stay below the hall's ceiling and LED strips \(10\.97\)/, (s) => (((s.concourse as unknown as Record<string, Record<string, Record<string, unknown>>>).ceiling!.hall_height!).value = 3)],
    [() => {}, /lift: LFT-1 doors must be front or both, got "back"/, (s) => ((s.facilities as unknown as Record<string, unknown>[]).find((f) => f.id === "LFT-1")!.doors = "back")],
    [set("lift", "car_height", 3.0), /lift: car_height 3 must be < shaft_head 3/],
    [set("lift", "door_width", 1.85), /lift: door_width 1\.85 must fit the car front/],
    [set("lift", "door_width", 1.6), /lift: portal\.jamb 0\.12: the portal must fit between the posts/],
    [setIn("portal", { panel: [0.13, 0.95, 1.19] }, "lift"), /lift: portal: the display must fit its head and the panel its upright/],
    [set("lift", "door_window", [0.12, 0.5, 0.4, 1.75]), /lift: door_window must lie in a door leaf/],
    [setIn("transom", { low: 0.1 }, "lift"), /lift-street: transom\.plinth 0\.2 must be <= transom\.low 0\.1/],
    [setIn("lamp", { strength: 0 }, "lift"), /lift: lamp needs a colour #RRGGBB and a strength > 0/],
    [setIn("guide_rail", { height: 0.1 }, "lift"), /lift: car_window must be < door_height and guide_rail\.height < car_clearance/],
    [setIn("hoist", { width: 0.7 }, "lift"), /lift: hoist: the counterweight must hang between guide rail and post/],
    [setIn("hoist", { height: 2 }, "lift"), /lift: hoist: the counterweight must hang under its wheel/],
    [() => {}, /lift: the shaft must be square \(2 x 2\.2\)/, undefined, (b) => ((b.props as Record<string, Record<string, Record<string, unknown>>>).lift!.size!.value = [2, 11, 2.2])],
    [() => {}, /lift-street: budget length 2 must equal LFT-2 length 2\.4 \(shell void\)/, (s) => ((s.facilities as unknown as Record<string, unknown>[]).find((f) => f.id === "LFT-2")!.length = 2.4)],
    [set("lift", "shaft_head", 2.5), /lift-street: upper landing 10\.5 \(budget height 13 - shaft_head 2\.5\) must equal params\/shell\.yaml street_datum - concourse_ffl 10/],
    [(d) => ((d.props["lift-street"] as Record<string, unknown>).level = "street"), /lift-street: level must be platform or concourse/],
    [() => {}, /lift-street: params\/shell\.yaml has no concourse-level lift to fit/, (s) => (s.facilities = (s.facilities as unknown as Record<string, unknown>[]).filter((f) => !/^LFT-[23]$/.test(f.id as string)) as unknown as Record<string, unknown>)],
    [() => {}, /lift: params\/shell\.yaml has no platform-level lift to fit/, (s) => (s.facilities = (s.facilities as unknown as Record<string, unknown>[]).filter((f) => f.id !== "LFT-1") as unknown as Record<string, unknown>)],
    [set("platform-bench", "plate_width", 0.07), /platform-bench: plate_width 0\.07 must reach the edge of the slab/],
    [set("platform-bench", "plate_width", 0.24), /platform-bench: two foot plates \(2 x plate_width\) must fit in the budget depth 0\.47/],
    [set("platform-bench", "slab_thickness", 0.49), /platform-bench: slab_thickness \+ plate_thickness must leave room for the legs under 0\.5/],
    [set("platform-bench", "bevel_width", 0.008), /platform-bench: bevel_width 0\.008 must leave flat faces/],
    [setIn("ledge", { bottom: 0.86 }, "tvm"), /tvm: heights must rise from the foot of the cheeks/],
    [setIn("cheek", { front: 0.41 }, "tvm"), /tvm: depths must fall from half the budget depth/],
    [setIn("modules", { notes: [0.137, 0.337, 0.35, 0.498] }, "tvm"), /tvm: card and notes overlap on the console/],
    [setIn("modules", { help: [0.137, 0.38, 0.508, 0.593] }, "tvm"), /tvm: help must lie on the console/],
    [setIn("screen", { border: 0.02 }, "tvm"), /tvm: screen\.border must cover the 22 mm bezel/],
    [setIn("tray", { area: [-0.165, 0.165, 0.592, 0.86] }, "tvm"), /tvm: tray\.area with its frame must lie in the door/],
    [setIn("tray", { flap: 0.155 }, "tvm"), /tvm: tray\.flap must hang inside the tray/],
    [setIn("head", { letter: 0.2 }, "tvm"), /tvm: head\.letter must fit into the sign/],
    [setIn("lights", { ground: "white" }, "tvm"), /tvm: glass_colour and lights \(.*\) must be "#RRGGBB"/],
    [(d) => delete d.props["ratangga-middle"]?.front, /ratangga-middle: front missing/],
    [() => {}, /ratangga-middle: door pitch 5 \(budget length 20 \/ doors_per_side 4\) must equal params\/shell\.yaml psd\.door_pitch 4\.5/, (s) => ((s.psd?.door_pitch as Record<string, unknown>).value = 4.5)],
    [() => {}, /ratangga-head: doors_per_side 4 x track\.train_cars 6 must equal params\/shell\.yaml psd\.door_count_per_side 20/, (s) => ((s.psd?.door_count_per_side as Record<string, unknown>).value = 20)],
    [() => {}, /ratangga-middle: floor_height 1\.15 must equal params\/shell\.yaml track\.bed_depth 0\.4 \(platform floor to rail top\)/, (s) => ((s.track?.bed_depth as Record<string, unknown>).value = 0.4)],
    [setCar("floor_height", 1.1), /ratangga-head: floor_height 1\.1 must equal params\/shell\.yaml track\.bed_depth 1\.15/],
    [setCar("door_width", 2.1), /ratangga-middle: door_width 2\.1 must be < psd-panel door_opening 2/],
    [setCar("doors_per_side", 5), /door pitch 4 .* must equal params\/shell\.yaml psd\.door_pitch 5/],
    [setCar("window_top", 3.1), /door top 3 \(floor_height \+ door_height\) must be between window_top and eave_height/],
    [setCar("livery.stripe", "blue"), /ratangga-middle: livery\.stripe must be an sRGB hex colour/],
    [setCar("finish.glass", [0, 2]), /finish\.glass must be \[metallic, roughness\] in 0\.\.1/],
    [setCar("interior.screen_top", 1.9), /screen_top must be < rail_height - rail_radius/],
    [setCar("interior.screen_depth", 0.2), /screen_depth must be < seat_door_gap - pole_from_door - pole_radius/],
    [(d) => delete d.ratangga, /ratangga-middle: the shared ratangga block is missing/],
    [set("ratangga-head", "nose", "ai"), /ratangga-head: nose must be tripo or scripted, got "ai"/],
    [setIn("roof_units", { top: 3.75 }), /ratangga-middle: roof_units\.top must equal the budget height 3\.7/],
    [setIn("roof_units", { width: 3.1 }), /ratangga-middle: bogies, boxes, tanks, pipes and roof units must stay inside half the width 1\.5/],
    [setCar("under_middle", 0.8), /ratangga-middle: under_middle must lie between the rail and the floor/],
    [setIn("bogie", { gauge: 1.435 }), /ratangga-middle: bogie\.gauge 1\.435 must equal params\/shell\.yaml track\.gauge 1\.067/],
    [setIn("bogie", { wheel_radius: 0.5 }), /ratangga-middle: bogie\.wheel_radius: the wheels must fit under the floor/],
    [setIn("bogie", { from_middle: 7.1 }), /ratangga-head: joint_slab_ratio: the joint face must be clear of the wheels/],
    [set("ratangga-head", "front_edge", [[1.05, 0.3], [1.6, 0.8], [0, 3.2]]), /ratangga-head: front_edge must run upwards from nose_shape\.foot to eave_height, within the nose length 1\.5/],
    [setIn("cab_window", { rake: 0.36 }, "ratangga-head"), /ratangga-head: cab_window: its upper front corner 0\.5796 must be >= rear \+ corner 0\.72, or the window crosses itself/],
    [setIn("cab_window", { front: 1.6 }, "ratangga-head"), /ratangga-head: cab_window: the slanting edge must stay behind front_edge, on the cheek/],
    [setIn("lamps", { inner: 0.6 }, "ratangga-head"), /ratangga-head: lamps: the lens at 0\.655 must lie in its housing/],
    [setIn("lamps", { core: 1 }, "ratangga-head"), /ratangga-head: lamps\.core must be a part of the radius/],
    [setIn("coupler", { face: 1.45 }, "ratangga-head"), /ratangga-head: coupler must lie in its pocket behind the tip/],
    [setIn("rail_guard", { bottom: 0.3 }, "ratangga-head"), /ratangga-head: rail_guard must hang under the apron/],
    [set("ratangga-head", "roof_probe_heights", [3.0, 3.5]), /ratangga-head: roof_probe_heights must be heights in \[eave_height 3\.2, 3\.56\)/],
    [setIn("display", { top: 3.3 }, "ratangga-head"), /ratangga-head: display\.top 3\.3 must be <= eave_height 3\.2/],
    [setIn("display", { sign: [0.42, 3.0, 3.1] }, "ratangga-head"), /ratangga-head: display\.sign must lie in the display/],
    [setCar("gangway_wall", [0.7, 0.4]), /ratangga-middle: gangway: the bellows must fit the cross-section/],
    [setCar("gangway_wall", [0.95, 0.18]), /ratangga-middle: gangway: the bellows must fit the cross-section/],
    [setIn("side_sign", { middle: 2.8 }), /ratangga-middle: side_sign must lie on the wall/],
    [setIn("side_sign", { at: 1.5 }), /ratangga-middle: side_sign must lie on the wall/],
    [(d) => (d.props.travelator = { front: "x" }), /travelator: no size in config\/budget\.yaml/],
    [(d) => (d.props.chair = { front: "x" }), /chair: no size in config\/budget\.yaml/],
  ];
  for (const [edit, msg, editShell, editBudget] of cases) {
    const base = tempBase(edit, editShell, editBudget);
    try {
      assert.throws(() => loadScriptedProps(base), msg, String(msg));
    } finally {
      rmSync(base, { recursive: true });
    }
  }
  const base = tempBase(() => {});
  try {
    assert.deepEqual(scriptedPropIds(base), [...IDS, ...SETS]);
    writeFileSync(join(base, "props/sign-frame.yaml"), "id: sign-frame\n");
    assert.throws(() => loadScriptedProps(base), /scripted prop must not have a Tripo3D config props\/sign-frame\.yaml/);
    rmSync(join(base, "props/sign-frame.yaml"));
    rmSync(join(base, "params/shell.yaml"));
    assert.throws(() => loadScriptedProps(base), /params\/shell\.yaml is missing/);
  } finally {
    rmSync(base, { recursive: true });
  }
  const none = mkdtempSync(join(tmpdir(), "scripted-none-"));
  try {
    assert.deepEqual(scriptedPropIds(none), [], "no params/props.yaml: no scripted props");
  } finally {
    rmSync(none, { recursive: true });
  }
});

function materials(doc: Document): Map<string, Material> {
  return new Map(doc.getRoot().listMaterials().map((m) => [m.getName(), m]));
}

// Vertices of one named mesh node in the prop frame (nodes under the identity root carry no transform).
function nodeVerts(doc: Document, name: string): [number, number, number][] {
  const node = doc.getRoot().listNodes().find((n) => n.getName() === name);
  assert.ok(node, `node ${name}`);
  const m = node.getWorldMatrix();
  const out: [number, number, number][] = [];
  for (const prim of node.getMesh()?.listPrimitives() ?? []) {
    const pos = prim.getAttribute("POSITION");
    const v = [0, 0, 0];
    for (let i = 0; i < (pos?.getCount() ?? 0); i++) {
      pos?.getElement(i, v);
      const [x, y, z] = v as [number, number, number];
      out.push([m[0] * x + m[4] * y + m[8] * z + m[12], m[1] * x + m[5] * y + m[9] * z + m[13], m[2] * x + m[6] * y + m[10] * z + m[14]]);
    }
  }
  return out;
}

type Box = { min: number[]; max: number[] };

function boxOf(verts: [number, number, number][]): Box {
  return { min: [0, 1, 2].map((i) => Math.min(...verts.map((v) => v[i]!))), max: [0, 1, 2].map((i) => Math.max(...verts.map((v) => v[i]!))) };
}

const overlaps = (a: Box, b: Box, tol: number): boolean => [0, 1, 2].every((i) => a.min[i]! < b.max[i]! - tol && b.min[i]! < a.max[i]! - tol);

type Triangle = [number, number, number][];

// The triangles of a mesh node, in the prop frame.
function triangles(doc: Document, name: string): Triangle[] {
  const verts = nodeVerts(doc, name);
  let next = 0;
  return doc.getRoot().listNodes().find((n) => n.getName() === name)!.getMesh()!.listPrimitives().flatMap((prim) => {
    const [index, first] = [prim.getIndices()!, next];
    next += prim.getAttribute("POSITION")!.getCount();
    return Array.from({ length: index.getCount() / 3 }, (_, t) => [0, 1, 2].map((k) => verts[first + index.getScalar(3 * t + k)]!));
  });
}

// How high the highest triangle under `limit` lies over the place (x, z).
const highest = (tris: Triangle[], x: number, z: number, limit = Infinity): number => Math.max(...tris.map(([a, b, c]) => {
  const d = (b![2] - c![2]) * (a![0] - c![0]) + (c![0] - b![0]) * (a![2] - c![2]);
  const [u, v] = [((b![2] - c![2]) * (x - c![0]) + (c![0] - b![0]) * (z - c![2])) / d, ((c![2] - a![2]) * (x - c![0]) + (a![0] - c![0]) * (z - c![2])) / d];
  const y = u * a![1] + v * b![1] + (1 - u - v) * c![1];
  return u >= -1e-9 && v >= -1e-9 && u + v <= 1 + 1e-9 && y < limit ? y : -Infinity;
}));

// I-3: each leaf, swept along its slide path (extras slideDistance), meets no triangle of what stands still, and stays
// between the posts, the sill and the header.
function assertLeavesSlideClear(doc: Document, tol: number): void {
  const p = loadScriptedProps(root).props["psd-panel"] as Record<string, number>;
  const [sx, sy] = budget.props["psd-panel"]?.size ?? [0, 0, 0];
  const still = ["frame", "header-strip", "fixed-glass"].flatMap((name) => triangles(doc, `psd-panel-${name}`).map(boxOf));
  // One face over the whole depth of the jamb: along the platform one looks at it, and without it through the frame.
  for (const s of [-1, 1]) assert.ok(still.some((b) => [b.min, b.max].every(([x]) => Math.abs(x! - s * p.door_opening! / 2) < tol) && b.max[1]! - b.min[1]! > 2 && b.max[2]! - b.min[2]! > 0.1), "a solid jamb stands at the opening");
  for (const side of ["left", "right"]) {
    const node = doc.getRoot().listNodes().find((n) => n.getName() === `psd-panel-leaf-${side}`);
    const extras = node?.getExtras() as { slideAxis?: string; slideDistance?: number };
    assert.equal(extras.slideAxis, "x", side);
    assert.equal(Math.abs(extras.slideDistance ?? 0), p.door_opening! / 2, side);
    const leaf = boxOf([...nodeVerts(doc, `psd-panel-leaf-${side}-frame`), ...nodeVerts(doc, `psd-panel-leaf-${side}-glass`)]);
    const dx = extras.slideDistance ?? 0;
    const sweep: Box = { min: [Math.min(leaf.min[0]!, leaf.min[0]! + dx), leaf.min[1]!, leaf.min[2]!], max: [Math.max(leaf.max[0]!, leaf.max[0]! + dx), leaf.max[1]!, leaf.max[2]!] };
    for (const b of still) assert.ok(!overlaps(sweep, b, tol), `${side} leaf sweep hits ${JSON.stringify(b)}`);
    assert.ok(sweep.min[0]! >= -(sx / 2 - p.post_width!) - tol && sweep.max[0]! <= sx / 2 - p.post_width! + tol, `${side}: inside the posts`);
    assert.ok(sweep.min[1]! >= p.sill_height! - tol && sweep.max[1]! <= sy - p.header_height! + tol, `${side}: between sill and header`);
  }
}

// Steel that lies flat mirrors the light panels of the viewer's surroundings as a white strip. So the top of the sill is darker, and only its top: on its front
// the darker steel is a black band. Beside the doorway it is darker still, and the leaves and the panes have nothing light that lies at their foot (rubber may: it is black). `tol` in metres: the
// finished files are quantised.
function assertDoorFeet(doc: Document, tol: number): void {
  const p = loadScriptedProps(root).props["psd-panel"] as Record<string, number>;
  const [sx, , sz] = budget.props["psd-panel"]?.size ?? [0, 0, 0];
  const inner = sx / 2 - p.post_width!;
  const up = (prim: Primitive, i: number): boolean => prim.getAttribute("NORMAL")!.getElement(i, [0, 0, 0])[1]! > 0.99;
  const parts = (name: string): Primitive[] => doc.getRoot().listNodes().find((n) => n.getName() === name)!.getMesh()!.listPrimitives();

  const frame = parts("psd-panel-frame");
  const sill = frame.findIndex((prim) => prim.getMaterial()!.getName() === "mat.psd-sill");
  assert.ok(sill >= 0, "the lying face of the sill has a steel of its own, in the frame");
  const count = frame[sill]!.getAttribute("POSITION")!.getCount();
  const before = frame.slice(0, sill).reduce((sum, prim) => sum + prim.getAttribute("POSITION")!.getCount(), 0);
  const { min, max } = boxOf(nodeVerts(doc, "psd-panel-frame").slice(before, before + count));
  assert.ok(Array.from({ length: count }, (_, i) => up(frame[sill]!, i)).every(Boolean), "nothing that stands has the darker steel");
  for (const [is, wanted] of [[min, [-inner, p.sill_height!, -sz / 2]], [max, [inner, p.sill_height!, sz / 2]]] as const) is.forEach((v, i) => assert.ok(Math.abs(v - wanted[i]!) <= tol, `sill ${is} is not ${wanted}`));
  const tone = frame[sill]!.getAttribute("COLOR_0")!;
  const tones = nodeVerts(doc, "psd-panel-frame").slice(before, before + count).map(([x], i) => ({ beside: Math.abs(x) > p.door_opening! / 2 + tol, tone: tone.getElement(i, [])[0]! }));
  assert.ok(Math.max(...tones.map((c) => c.tone)) < 0.6, "matt steel lying flat is lighter than the posts beside it unless its colour is darker");
  const beside = tones.filter((c) => c.beside);
  assert.ok(beside.length >= 4 && Math.max(...beside.map((c) => c.tone)) < 0.3, "beside the doorway it is darker still");

  for (const name of ["fixed-glass", "leaf-left-glass", "leaf-right-glass", "leaf-left-frame", "leaf-right-frame"]) {
    const lies = parts(`psd-panel-${name}`).flatMap((prim) => {
      const [normal, colour] = [prim.getAttribute("NORMAL")!, prim.getAttribute("COLOR_0")];
      return Array.from({ length: normal.getCount() }, (_, i) => (colour && colour.getElement(i, [])[0]! < 0.1 ? 0 : normal.getElement(i, [0, 0, 0])[1]!));
    });
    const low = nodeVerts(doc, `psd-panel-${name}`).filter(([, y], i) => y < 1 && (name.endsWith("glass") ? Math.abs(lies[i]!) : lies[i]!) > 0.99);
    assert.equal(low.length, 0, `${name}: a lying face at the foot shows through the glass as a white line`);
  }
}

// The field over the doorway that the viewer writes on: the foremost of the header, upright for one on the platform.
function assertDoorSign(doc: Document, tol: number): void {
  const p = loadScriptedProps(root).props["psd-panel"] as unknown as { header_height: number; display: { width: number; height: number } };
  const [sx, sy, sz] = budget.props["psd-panel"]?.size ?? [0, 0, 0];
  const { width, height } = p.display;
  const node = doc.getRoot().listNodes().find((n) => n.getName() === "psd-panel-sign")!;
  const prim = node.getMesh()!.listPrimitives()[0]!;
  assert.deepEqual([prim.getMaterial()?.getName(), node.getExtras()], ["interior.display", { materialToken: "interior.display", display: "destination", aspect: width / height }]);
  const uv = prim.getAttribute("TEXCOORD_0")!;
  const corners = nodeVerts(doc, "psd-panel-sign");
  assert.equal(corners.length, 4);
  // The joints between two bays, at its ends, stand out farther.
  const front = boxOf(nodeVerts(doc, "psd-panel-header-strip").filter(([x, y]) => y > sy - p.header_height && Math.abs(x) < sx / 2 - 0.05)).max[2]!;
  corners.forEach(([x, y, z], i) => {
    const [u, v] = uv.getElement(i, [0, 0]) as [number, number];
    const want = [(u - 0.5) * width, sy - p.header_height / 2 + (0.5 - v) * height, sz / 2 - 0.001];
    assert.ok([x, y, z].every((c, k) => Math.abs(c - want[k]!) < tol), `psd-panel-sign: ${[x, y, z]} instead of ${want}: texcoord (0, 0) at the top left, seen from the platform`);
    assert.ok(z - front > 0.001, `psd-panel-sign: ${z - front} m before the strip`);
  });
}

// One line for everything: level, a bend, the incline, the same bend back, level. The steps move along it; skirts, glass, brushes and handrails stand
// over it, each at a height of its own. `tol` in metres: the finished files are quantised. LOD1 and LOD2 may leave out points of a bend, but nothing else.
function assertEscalator(doc: Document, id: string, tol: number, lod = 0): void {
  const p = propParams(loadScriptedProps(root), id) as Record<string, number>;
  const [sx, sy, sz] = budget.props[id]!.size;
  const [rise, inner, comb, depth, deck] = [sy - p.balustrade_height!, sz / 2 - p.skirt_width!, sx / 2 - p.comb_setback!, p.step_depth!, p.deck_height!];
  const near = (got: number, want: number, what: string, by = tol): void => assert.ok(Math.abs(got - want) <= by, `${id}: ${what} ${got}, not ${want}`);
  const prim = (part: string) => doc.getRoot().listNodes().find((n) => n.getName() === `${id}-${part}`)!.getMesh()!.listPrimitives()[0]!;
  const { path, stepPitch, ...more } = doc.getRoot().listNodes().find((n) => n.getName() === `${id}-steps`)!.getExtras() as { path: number[]; stepPitch: number };
  assert.deepEqual([stepPitch, more], [depth, {}], `${id}: extras of the steps`);
  const line = Array.from({ length: path.length / 2 }, (_, i) => [path[2 * i]!, path[2 * i + 1]! - p.tread_height!] as const);
  const n = p.bend_segments! + 1;
  const [start, lower, upper, end] = [line[0]!, line.slice(1, n + 1), line.slice(n + 1, 2 * n + 1), line.at(-1)!];
  assert.ok(line.length === 2 * n + 2 && p.incline_deg! / p.bend_segments! <= 5, `${id}: at most 5 degrees from one piece of a bend to the next`);
  for (const [bend, cx, cy] of [[lower, lower[0]![0], p.bend_radius!], [upper, upper.at(-1)![0], rise - p.bend_radius!]] as const) {
    for (const [x, y] of bend) near(Math.hypot(x - cx, y - cy), p.bend_radius!, "radius of a bend");
  }
  const [foot, head] = [lower.at(-1)!, upper[0]!];
  near((head[1] - foot[1]) / (head[0] - foot[0]), Math.tan((p.incline_deg! * Math.PI) / 180), "slope");
  for (const [q, y] of [[start, 0], [lower[0]!, 0], [upper.at(-1)!, rise], [end, rise]] as const) near(q[1], y, "level part of the line");
  const floorAt = (x: number): number => {
    const i = line.findIndex((q) => q[0] > x);
    if (i <= 0) return x < 0 ? 0 : rise;
    const [[x0, y0], [x1, y1]] = [line[i - 1]!, line[i]!];
    return y0 + ((y1 - y0) * (x - x0)) / (x1 - x0);
  };

  // Steps: level at both ends, out of sight where they appear and vanish, and never a gap between the riser and the tread below it.
  for (const flat of [lower[0]![0] + comb, comb - upper.at(-1)![0]]) assert.ok(flat >= 2 * depth - tol && flat <= 3 * depth, `${id}: two to three level steps, not ${flat / depth}`);
  assert.ok(start[0] >= -sx / 2 && start[0] + depth <= -comb && end[0] >= comb && end[0] + depth <= sx / 2, `${id}: a step appears and vanishes under a landing plate`);
  const step = nodeVerts(doc, `${id}-step`).map(([x, y, z]) => [x - end[0], y - end[1] - p.tread_height!, z] as const);
  const riser = step.filter(([x]) => x < depth / 2).sort((a, b) => b[1] - a[1]);
  const riserAt = (y: number): number => {
    const i = riser.findIndex((q) => q[1] <= y);
    assert.ok(i >= 0, `${id}: no riser ${-y} m under its tread`);
    const [a, b] = [riser[Math.max(i - 1, 0)]!, riser[i]!];
    return a[1] - b[1] < 1e-6 ? b[0] : b[0] + ((a[0] - b[0]) * (y - b[1])) / (a[1] - b[1]);
  };
  const lengths = line.slice(1).map((q, i) => Math.hypot(q[0] - line[i]![0], q[1] - line[i]![1]));
  const count = lengths.reduce((a, b) => a + b) / depth;
  near(count, Math.round(count), "steps on the line, not a whole number:", 0.003);
  const at = (s: number): [number, number] => {
    const i = lengths.findIndex((_, k) => k === lengths.length - 1 || lengths.slice(0, k + 1).reduce((a, b) => a + b) >= s);
    const f = (s - lengths.slice(0, i).reduce((a, b) => a + b, 0)) / lengths[i]!;
    return [0, 1].map((k) => line[i]![k]! + (line[i + 1]![k]! - line[i]![k]!) * f) as [number, number];
  };
  for (let s = 0; s < (Math.round(count) - 1) * depth; s += depth / 7) {
    const [below, above] = [at(s), at(s + depth)];
    const gap = above[0] + riserAt(below[1] - above[1]) - (below[0] + depth);
    assert.ok(Math.abs(gap) <= 2e-3 + tol, `${id}: ${gap} m between the tread at ${below} and the next riser`);
  }

  // Treads: a yellow line along the back edge and both sides, none in front; darker risers; ribs along the way of travel, one v for all, so that the mipmap follows them alone.
  const [normal, colour, uv] = ["NORMAL", "COLOR_0", "TEXCOORD_0"].map((a) => prim("step").getAttribute(a)!) as [Accessor, Accessor, Accessor];
  const rgb = step.map((_, i) => colour.getElement(i, []));
  const treads = step.map((v, i) => i).filter((i) => normal.getElement(i, [])[1]! > 0.99);
  const [yellow, grey] = [true, false].map((want) => treads.filter((i) => rgb[i]![0]! > 5 * rgb[i]![2]! === want)) as [number[], number[]];
  const area = (part: number[]): number[] => { const b = boxOf(part.map((i) => [...step[i]!])); return [b.min[0]!, b.max[0]!, b.max[2]!]; };
  area(grey).forEach((v, i) => near(v, [0, depth - p.line_back!, inner - p.line_side!][i]!, "tread between the yellow lines"));
  area(yellow).forEach((v, i) => near(v, [0, depth, inner][i]!, "tread with its yellow lines"));
  assert.ok(step.every((_, i) => treads.includes(i) || rgb[i]![0]! < rgb[grey[0]!]![0]!), `${id}: risers darker than the treads`);
  for (const [i, [, , z]] of step.entries()) {
    const [[u, v], [u0, v0]] = [uv.getElement(i, [0, 0]), uv.getElement(0, [0, 0])] as [number[], number[]];
    near(u! - u0!, (z - step[0]![2]) / p.rib_pitch!, "ribs", 0.2);
    assert.equal(v, v0, `${id}: one v on every step`);
  }

  // Skirts, brushes, glass and both runs of the handrail over every point of the bends.
  const [top, back] = [p.balustrade_height! - p.handrail_height! / 2, deck / 2];
  const [body, rails] = [nodeVerts(doc, `${id}-body`), nodeVerts(doc, `${id}-handrails`)];
  if (lod === 0) for (const [part, verts, heights] of [["body", body, [deck, p.tread_height! + p.brush_height!]], ["balustrades", nodeVerts(doc, `${id}-balustrades`), [deck, top]], ["handrails", rails, [top, back]]] as const) {
    for (const [x, y] of [...lower, ...upper]) for (const h of heights) assert.ok(verts.some((v) => Math.abs(v[0] - x) <= tol && Math.abs(v[1] - y - h) <= tol), `${id}-${part}: nothing ${h} m over the bend at x ${x}`);
  }
  const bodyColour = prim("body").getAttribute("COLOR_0")!;
  const black = body.map((_, i) => bodyColour.getElement(i, [])[0]! < 0.02);
  const brush = boxOf(body.filter(([x, , z], i) => black[i] && z > 0 && Math.abs(x) <= comb));
  [comb - p.rail_start!, inner - p.brush_reach!, inner].forEach((v, i) => near([brush.max[0]!, brush.min[2]!, brush.max[2]!][i]!, v, "brush"));
  near(brush.min[0]!, p.rail_start! - comb, "brush");

  // The comb: a plate over the floor that slopes down to just over the treads. Beside it, in both skirts, a lamp.
  const lamps = nodeVerts(doc, `${id}-lamps`);
  for (const [s, floor] of [[-1, 0], [1, rise]] as const) {
    const high = (x: number): number => Math.max(...body.filter((v) => Math.abs(v[0] - s * x) <= tol).map((v) => v[1])) - floor;
    near(high(comb), p.tread_height! + p.comb_tip!, "edge of the comb");
    assert.ok(high(comb) > p.tread_height!, `${id}: the comb lies over the treads`);
    near(high(comb + p.comb_depth!), p.plate_thickness!, "landing plate");
    for (const side of [-1, 1]) {
      const lamp = boxOf(lamps.filter(([x, , z]) => s * x > 0 && side * z > 0));
      [p.lamp_width!, p.lamp_height!, p.lamp_depth!].forEach((v, i) => near(lamp.max[i]! - lamp.min[i]!, v, "lamp", 2 * tol));
      assert.ok(Math.abs(s * lamp.min[0]! - comb) < 0.05 && lamp.min[1]! > floor + p.plate_thickness! - tol && lamp.max[1]! < floor + deck + tol, `${id}: a lamp in the skirt beside the comb`);
    }
  }

  // The handrail loop: its top on the budget height, the run back inside the side panel, round ends.
  const hh = p.handrail_height! / 2, cos = Math.cos((p.incline_deg! * Math.PI) / 180);
  near(Math.max(...rails.map(([, y]) => y)), sy, "top of the handrail");
  const run = rails.filter(([x]) => Math.abs(x) < sx / 2 - 1).map(([x, y]) => y - floorAt(x));
  assert.ok(run.every((h) => Math.abs(h - top) <= hh / cos + tol || (h >= -tol && h <= deck + tol)), `${id}: the handrail runs over the line or in the side panel`);
  // Between the points too: the highest face of a part over x, z, below `limit`.
  const faces = (part: string, verts: [number, number, number][]) => {
    const index = prim(part).getIndices()!;
    const corner = (i: number) => verts[index.getScalar(i)]!;
    return Array.from({ length: index.getCount() / 3 }, (_, t): Triangle => [corner(3 * t), corner(3 * t + 1), corner(3 * t + 2)]);
  };
  const [railFaces, bodyFaces] = [faces("handrails", rails), faces("body", body)];
  for (const z of [-1, 1].map((side) => side * (sz / 2 - p.skirt_width! / 2))) for (let x = 1 - sx / 2; x <= sx / 2 - 1; x += 0.05) {
    const out = highest(railFaces, x, z, floorAt(x) + top / 2) - highest(bodyFaces, x, z, Infinity);
    assert.ok(out < 0 && out > -deck, `${id} LOD${lod}: the way back of the handrail is ${(1000 * out).toFixed(1)} mm over the side panel at x ${x.toFixed(2)}`);
  }
  const xs = rails.map(([x]) => x);
  near(Math.min(...xs), -sx / 2, "lower end of the handrail"), near(Math.max(...xs), sx / 2, "upper end of the handrail");
  const [segments, radius] = [p.handrail_arc_segments!, (top - back) / 2];
  const cx = sx / 2 - radius - hh / Math.cos(Math.PI / (2 * segments));
  // It goes into the panel at so flat an angle that it would end in a point: a round black inlet hides it until it is 3 cm over the panel, and reaches past the place where its lower side leaves it. Looked at along the middle of the rail and 2 mm inside both its edges.
  const inlets = bodyFaces.filter((corners) => corners.every((v) => black[body.indexOf(v)] && Math.abs(v[0]) > comb));
  const normals = new Map<string, string>();
  for (const v of inlets.flat()) {
    const [at, normal] = [v, prim("body").getAttribute("NORMAL")!.getElement(body.indexOf(v), [])].map((n) => n.map((c) => c.toFixed(3)).join()) as [string, string];
    assert.equal(normals.get(at) ?? normal, normal, `${id} LOD${lod}: an edge shows on an inlet at ${at}`);
    normals.set(at, normal);
  }
  for (const [s, floor] of [[-1, 0], [1, rise]] as const) for (const side of [-1, 1]) for (const dz of [-0.038, 0, 0.038]) {
    const z = side * (sz / 2 - p.skirt_width! / 2) + dz;
    const over = (tris: typeof inlets, out: number, limit: number): number => highest(tris, s * (cx + out), z, floor + limit) - floor - deck;
    let below = 0;
    for (let out = 0; out < radius; out += 0.004) {
      const [rail, inlet] = [over(railFaces, out, (top + back) / 2), over(inlets, out, Infinity)];
      if (rail > 0 && rail < 0.03) assert.ok(inlet > rail, `${id} LOD${lod}: a point of the handrail shows ${out.toFixed(3)} m past the middle of its end, ${(1000 * rail).toFixed(0)} mm over the panel`);
      if (over(railFaces, out, deck) > -Infinity) below = out;
    }
    assert.ok(over(inlets, below, Infinity) > 0.01, `${id} LOD${lod}: the lower side of the handrail meets the panel ${below.toFixed(3)} m past the middle of its end, beside the inlet`);
  }
  const outline = rails.filter(([x, y, z]) => Math.abs(z - sz / 2 + p.skirt_width! / 2) <= tol && x > cx - 0.01 && Math.hypot(x - cx, y - rise - (top + back) / 2) > radius);
  if (lod === 0) assert.equal(new Set(outline.map(([, y]) => Math.round(y * 1000))).size, segments + 1, `${id}: ${segments} segments round the end`);
  // Scrolling handrail: own material and UVs (U = metres along the loop x uPerMetre), extras for the viewer.
  const node = doc.getRoot().listNodes().find((x) => x.getName() === `${id}-handrails`)!;
  assert.deepEqual(node.getExtras(), { materialToken: "mat.handrail-rubber", scrollAxis: "u", speedMatchesSteps: true, uPerMetre: 1 / p.handrail_texture_repeat! });
  assert.equal(node.getMesh()!.listPrimitives().length, 1, "handrail: one primitive");
  assert.ok(prim("handrails").getMaterial()?.getBaseColorTexture(), "handrail: rubber texture");
  const us = Array.from({ length: prim("handrails").getAttribute("TEXCOORD_0")!.getCount() }, (_, i) => prim("handrails").getAttribute("TEXCOORD_0")!.getElement(i, [])[0]!);
  assert.ok(Math.min(...us) >= -1e-6 && Math.max(...us) > (2 * (sx - 1)) / p.handrail_texture_repeat!, "U runs along the whole loop (top and return runs)");

  const mats = materials(doc);
  assert.deepEqual([...mats.keys()].sort(), ["mat.escalator", "mat.escalator-lamp", "mat.escalator-step", "mat.handrail-rubber", "mat.psd-glass"]);
  assert.ok(mats.get("mat.escalator-lamp")!.getEmissiveFactor()[0]! > 0, `${id}: the lamps are lit`);
  assert.equal(mats.get("mat.escalator-step")!.getDoubleSided(), false, `${id}: the underside of a tread is not drawn`);
}

// Lift: closed landing doors on the front (+Z), at the back too with `doors: both`, at both floors (LFT-1: platform and
// concourse; lift-street: concourse and street); the car is its own node that travels up by the rise (extras travelAxis / travelDistance).
function assertLift(doc: Document, id: string, tol: number): void {
  const { props } = loadScriptedProps(root), p = props.lift as Record<string, number>;
  const sides = props[id]!.doors === "both" ? [1, -1] : [1];
  const [, sy, sz] = budget.props[id]?.size ?? [0, 0, 0];
  const upper = id === "lift" ? shell.levels.concourse_ffl - shell.levels.platform_ffl : shell.levels.street_datum - shell.levels.concourse_ffl;
  const car = doc.getRoot().listNodes().find((n) => n.getName() === `${id}-car`);
  assert.deepEqual(car?.getExtras(), { travelAxis: "y", travelDistance: upper });
  const doors = nodeVerts(doc, `${id}-doors`);
  assert.ok(doors.every(([, , z]) => sides.some((s) => s * z >= sz / 2 - p.post_width! - tol)), `landing doors on ${sides.length} side(s)`);
  for (const s of sides) for (const y0 of [0, upper]) {
    const ys = doors.filter(([, y, z]) => s * z > 0 && Math.abs(y - y0) < upper / 2).map(([, y]) => y - y0);
    assert.ok(Math.abs(Math.min(...ys)) <= tol && Math.max(...ys) >= p.door_height! - tol, `landing door on side ${s} at y ${y0}`);
  }
  const cab = boxOf([...nodeVerts(doc, `${id}-car-body`), ...nodeVerts(doc, `${id}-car-door`)]);
  assert.ok(Math.abs(cab.min[1]!) <= tol && Math.abs(cab.max[1]! - p.car_height!) <= tol, "car at the platform landing");
  const carDoors = boxOf(nodeVerts(doc, `${id}-car-door`));
  assert.ok(carDoors.max[2]! > cab.max[2]! - tol && (sides.length === 2 ? carDoors.min[2]! < cab.min[2]! + tol : carDoors.min[2]! > 0), `car doors on ${sides.length} side(s)`);
  // No pane of glass behind a door.
  const middle = nodeVerts(doc, `${id}-glass`).filter(([x, y, z]) => Math.abs(x) < 0.01 && y > 0.5 && y < 1.5 && Math.abs(z) > sz / 2 - p.post_width!);
  assert.deepEqual(middle, []);
  assert.ok(Math.abs(boxOf(nodeVerts(doc, `${id}-frame`)).max[1]! - sy) <= tol, "shaft cap at the budget height");
}

// Platform bench: one flat slab with nothing over it, so no backrest and no separate seats; four steel legs under its corners, each in
// the middle of a dark plate. All of it in one primitive, because the viewer draws a small prop from its first mesh.
function assertBench(doc: Document): void {
  const p = loadScriptedProps(root).props["platform-bench"] as Record<string, number>;
  const [sx, sy, sz] = budget.props["platform-bench"]?.size ?? [0, 0, 0];
  const [slabY, foot, bevel] = [sy - p.slab_thickness!, p.plate_thickness!, p.bevel_width!];
  const prims = doc.getRoot().listMeshes().flatMap((m) => m.listPrimitives());
  assert.deepEqual(prims.map((prim) => prim.getMaterial()?.getName()), ["platform-bench"]);
  assert.deepEqual([prims[0]!.getMaterial()!.getMetallicFactor(), +prims[0]!.getMaterial()!.getRoughnessFactor().toFixed(4)], [1, 0.25], "the finish of mat.stainless");
  const [normal, colour] = [prims[0]!.getAttribute("NORMAL")!, prims[0]!.getAttribute("COLOR_0")!];
  const verts = nodeVerts(doc, "platform-bench-body").map((at, i) => ({ at, up: normal.getElement(i, [0, 0, 0])[1]! > 0.99, dark: colour.getElement(i, [0, 0, 0, 0])[0]! < 0.1 }));
  // To the millimetre: the finished files are quantised.
  const mm = (v: number): number => +v.toFixed(3) + 0;
  const box = (part: typeof verts): number[] => Object.values(boxOf(part.map((v) => v.at))).flat().map(mm);
  assert.deepEqual(box(verts.filter((v) => v.at[1] > slabY - 1e-3)), [-0.75, 0.44, -0.2, 0.75, 0.5, 0.2], "slab 1.5 x 0.4 m, 0.06 m thick, its top at 0.5 m");
  assert.equal(verts.filter((v) => v.up && v.at[1] > sy - 1e-3).length, 4, "one flat face on top, up to its bevel");
  for (const x of [-1, 1]) for (const z of [-1, 1]) {
    const [cx, cz] = [x * (sx - p.plate_width!) / 2, z * (sz - p.plate_width!) / 2];
    const near = (width: number, dark: boolean): typeof verts => verts.filter((v) => v.dark === dark && Math.max(Math.abs(v.at[0] - cx), Math.abs(v.at[2] - cz)) < width / 2 + 1e-3);
    const around = (width: number, y0: number, y1: number): number[] => [cx - width / 2, y0, cz - width / 2, cx + width / 2, y1, cz + width / 2].map(mm);
    assert.deepEqual(box(near(p.leg_width!, false)), around(p.leg_width!, foot, slabY + bevel), "a steel leg from its plate into the slab");
    assert.deepEqual(box(near(p.plate_width!, true)), around(p.plate_width!, 0, foot), "a dark plate round the foot of the leg");
  }
}

// Ticket machine: one draw for the viewer. Colour, finish and light of a face are a field of 4 x 4 px in small textures, and its UV is the middle of it.
async function assertMachine(doc: Document): Promise<void> {
  const prims = doc.getRoot().listMeshes().flatMap((m) => m.listPrimitives());
  assert.equal(prims.length, 1, "the viewer draws a small prop from the first primitive of its first mesh");
  const material = prims[0]!.getMaterial()!;
  assert.deepEqual([material.getAlphaMode(), material.getMetallicFactor(), material.getRoughnessFactor(), ...material.getEmissiveFactor()], ["OPAQUE", 1, 1, 1, 1, 1]);
  const textures = [material.getBaseColorTexture()!, material.getMetallicRoughnessTexture()!, material.getEmissiveTexture()!];
  const uv = prims[0]!.getAttribute("TEXCOORD_0")!;
  for (const texture of textures) {
    const [wide, high] = texture.getSize()!;
    assert.equal(high, 4, texture.getName());
    for (let i = 0; i < uv.getCount(); i++) assert.ok(Math.abs(((uv.getElement(i, [0, 0])[0]! * wide) % 4) - 2) < 0.1, `${texture.getName()}: a UV off the middle of its field`);
  }
  if (textures[2]!.getMimeType() === "image/png") assert.ok((await sharp(textures[2]!.getImage()!).stats()).channels[0]!.max > 240, "lamp, word and screen shine by themselves");
}

// Gate moving parts (decision 86): a flap at rest stands inside the cabinet behind the slot in its lane face, under the hood, closed = slid flap_reach into
// the lane; wide-gate leaves along the cabinet at rest, closed = swung 90 deg across the lane at the hinge on its lane face.
function assertGateMoves(doc: Document, id: string, tol: number): void {
  const p = propParams(loadScriptedProps(root), id) as Record<string, number> & { body: { side: number } };
  const half = budget.props[id]!.size[2] / 2;
  const byName = (n: string) => doc.getRoot().listNodes().find((x) => x.getName() === `${id}-${n}`)!;
  const near = (name: string, got: number[], want: number[], by = tol) => got.forEach((v, i) => assert.ok(Math.abs(v - want[i]!) <= by, `${id}-${name}: ${got}, not ${want}`));
  for (const [flap, sign] of [["flap-a", 1], ["flap-b", -1]] as const) {
    assert.deepEqual(byName(flap).getExtras(), { slideAxis: "z", slideDistance: sign * p.flap_reach!, restState: "open" }, `${id}-${flap} extras`);
    const [{ min, max }, face] = [getBounds(byName(flap)), sign * (half - p.body.side)];
    // On the finest level its rubber stands out 2 mm.
    near(flap, [min[0]!, max[0]!], [-p.flap_thickness! / 2, p.flap_thickness! / 2], tol + 0.002);
    near(flap, [min[1]!, max[1]!], [p.flap_top! - p.flap_height!, p.flap_top!]);
    near(flap, [min[2]!, max[2]!], [face, face - sign * p.flap_reach!].sort((a, b) => a - b));
  }
  if (id !== "ticket-gate-wide") return;
  const hinge = half - p.cabinet_depth! + p.body.side;
  for (const [leaf, sign] of [["leaf-a", -1], ["leaf-b", 1]] as const) {
    assert.deepEqual(byName(leaf).getExtras(), { hingeAxis: "y", swingAngleDeg: 90 * sign, restState: "open" }, `${id}-${leaf} extras`);
    const { min, max } = getBounds(byName(leaf));
    near(leaf, byName(leaf).getTranslation(), [0, 0, sign * hinge]);
    near(leaf, [min[0]!, max[0]!, min[1]!, max[1]!], [0, hinge - p.leaf_gap! / 2, p.leaf_bottom!, p.leaf_top!]);
  }
}

const CHILDREN: Record<string, string[]> = {
  "sign-frame": ["sign-frame-panel", "sign-frame-rods"],
  "ticket-gate": ["ticket-gate-body", "ticket-gate-top", "ticket-gate-reader-pad", "ticket-gate-flap-a", "ticket-gate-flap-a-panel", "ticket-gate-flap-b", "ticket-gate-flap-b-panel"],
  "ticket-gate-wide": ["ticket-gate-wide-body", "ticket-gate-wide-top", "ticket-gate-wide-reader-pad", "ticket-gate-wide-flap-a", "ticket-gate-wide-flap-a-panel", "ticket-gate-wide-flap-b", "ticket-gate-wide-flap-b-panel", "ticket-gate-wide-leaf-a", "ticket-gate-wide-leaf-a-glass", "ticket-gate-wide-leaf-b", "ticket-gate-wide-leaf-b-glass"],
  escalator: ["escalator-body", "escalator-steps", "escalator-step", "escalator-lamps", "escalator-balustrades", "escalator-handrails"],
  "escalator-concourse": ["escalator-concourse-body", "escalator-concourse-steps", "escalator-concourse-step", "escalator-concourse-lamps", "escalator-concourse-balustrades", "escalator-concourse-handrails"],
  lift: ["lift-frame", "lift-glass", "lift-doors", "lift-car", "lift-car-body", "lift-car-door"],
  "lift-street": ["lift-street-frame", "lift-street-glass", "lift-street-doors", "lift-street-car", "lift-street-car-body", "lift-street-car-door"],
  "platform-bench": ["platform-bench-body"],
  tvm: ["tvm-body"],
  "psd-panel": ["psd-panel-frame", "psd-panel-fixed-glass", "psd-panel-header-strip", "psd-panel-sign", "psd-panel-leaf-left", "psd-panel-leaf-right"],
  "ratangga-middle": ["ratangga-middle-shell", "ratangga-middle-sign", "ratangga-middle-skirt", "ratangga-middle-gangway", "ratangga-middle-vestibules", "ratangga-middle-interior", "ratangga-middle-interior-saloon", "ratangga-middle-interior-display-right", "ratangga-middle-interior-display-left"],
  "ratangga-head": ["ratangga-head-body", "ratangga-head-body-shell", "ratangga-head-body-sign", "ratangga-head-body-skirt", "ratangga-head-body-gangway", "ratangga-head-body-vestibules", "ratangga-head-body-interior", "ratangga-head-body-interior-saloon", "ratangga-head-body-interior-display-right", "ratangga-head-body-interior-display-left", "ratangga-head-nose", "ratangga-head-nose-shell", "ratangga-head-nose-skirt", "ratangga-head-nose-display"],
};

// The materials of the finest level, by the names that the viewer looks up; the ticket machine's are one palette (assertMachine).
const CAR = ["interior.display", "interior.floor", "interior.light", "interior.lining", "interior.screen_glass", "interior.seat", "interior.window", "livery.door-leaf", "livery.glass", "livery.skirt", "livery.stripe", "livery.window_band", "mat.stainless", "mat.train-body"];
const MATERIALS: Record<string, string[]> = {
  "sign-frame": ["mat.sign-panel"],
  "psd-panel": ["interior.display", "mat.gate-lamp", "mat.psd-glass", "mat.psd-sill", "mat.sign-panel", "mat.stainless", "mat.stair-stone"],
  "ticket-gate": ["mat.gate-lamp", "mat.psd-glass", "mat.queue-line", "mat.sign-panel", "mat.stainless"],
  "ticket-gate-wide": ["mat.gate-lamp", "mat.psd-glass", "mat.queue-line", "mat.sign-panel", "mat.stainless"],
  lift: ["mat.gate-lamp", "mat.psd-glass", "mat.stainless", "mat.wall-panel"],
  "lift-street": ["mat.gate-lamp", "mat.psd-glass", "mat.stainless", "mat.wall-panel"],
  "ratangga-middle": CAR,
  "ratangga-head": [...CAR, "livery.cab_lower", "livery.cab_upper", "livery.headlight", "livery.taillight"].sort(),
};

// Door leaves (livery.door faces of the shell) of one car side: each door spans door_width minus its two edge
// seams, centred on a PSD bay centre -L/2 + pitch (i + 0.5).
// Door leaves (scripts/blender/ratangga.py): `<car>-door-<right|left>-<n><a|b>` under `<car>-doors-<side>`,
// a pair per door on each side, extras slideAxis x / slideDistance -leaf (a) / +leaf (b), each one primitive
// (livery.door-leaf + COLOR_0); each pair's closed extent is centred on a PSD bay, its open sweep stays inside
// the bay pitch, and the shell's side wall has a hole where the leaves are.
function assertDoorsOnPsdBays(doc: Document, car: string, tol: number): void {
  const p = loadScriptedProps(root).ratangga as Record<string, number>;
  const [length, , width] = budget.props["ratangga-middle"]?.size ?? [0, 0, 0];
  const pitch = shell.psd.door_pitch;
  const leaf = p.door_width! / 2 - p.door_seam!;
  const doorTop = p.floor_height! + p.door_height!;
  const wall = nodeVerts(doc, `${car}-shell`).filter(([, , z]) => Math.abs(Math.abs(z) - width / 2) < tol);
  for (const [side, sign] of [["right", 1], ["left", -1]] as const) {
    const group = doc.getRoot().listNodes().find((n) => n.getName() === `${car}-doors-${side}`);
    assert.equal(group?.listChildren().length, 2 * p.doors_per_side!, `${car}-doors-${side}: two leaves per door`);
    assert.deepEqual(group?.getExtras(), { side, sideNormal: [0, 0, sign] }, `${car}-doors-${side}: extras`);
    for (let n = 1; n <= p.doors_per_side!; n++) {
      const centre = -length / 2 + pitch * (n - 0.5);
      const boxes: Box[] = (["a", "b"] as const).map((l, i): Box => {
        const name = `${car}-door-${side}-${n}${l}`;
        const node = doc.getRoot().listNodes().find((x) => x.getName() === name);
        // Not assert.equal: a failed one prints the whole document.
        assert.ok(node?.getParentNode() === group, `${name}: under ${car}-doors-${side}`);
        assert.deepEqual(node?.getExtras(), { slideAxis: "x", slideDistance: (i === 0 ? -1 : 1) * leaf, side }, `${name}: extras`);
        const prims = node?.listChildren()[0]?.getMesh()?.listPrimitives() ?? [];
        assert.equal(prims.length, 1, `${name}: one primitive (one draw call)`);
        assert.equal(prims[0]?.getMaterial()?.getName(), "livery.door-leaf", `${name}: material`);
        assert.ok(prims[0]?.getAttribute("COLOR_0"), `${name}: livery as COLOR_0`);
        return boxOf(nodeVerts(doc, `${name}-panel`));
      });
      const [a, b] = boxes as [Box, Box];
      assert.ok(Math.abs((a.min[0]! + b.max[0]!) / 2 - centre) < tol, `${car} ${side} ${n}: door centre on PSD bay ${centre}`);
      assert.ok(Math.abs(b.max[0]! - a.min[0]! - 2 * leaf) < tol && Math.abs(a.max[0]! - b.min[0]!) < tol, `${car} ${side} ${n}: two leaves meeting at the centre`);
      assert.ok(a.min[0]! - leaf > centre - pitch / 2 && b.max[0]! + leaf < centre + pitch / 2, `${car} ${side} ${n}: open leaves stay within the bay pitch`);
      const inside = (["a", "b"] as const).flatMap((l) => nodeVerts(doc, `${car}-door-${side}-${n}${l}-panel`)).filter(([, , z]) => Math.abs(sign * z - (width / 2 - p.door_leaf_inset! - p.door_leaf_depth!)) < tol);
      assert.ok(inside.some(([, y]) => Math.abs(y - p.window_bottom! - p.window_inset!) < tol), `${car} ${side} ${n}: leaf inside face split at the door window`);
      for (const bx of boxes) {
        assert.ok(sign * bx.min[2]! > 0 && sign * bx.max[2]! < width / 2, `${car} ${side} ${n}: leaf on the ${side} side, inside the wall`);
        assert.ok(Math.abs(bx.min[1]! - p.floor_height!) < tol && Math.abs(bx.max[1]! - doorTop) < tol, `${car} ${side} ${n}: floor to door top`);
      }
      const inHole = wall.filter(([x, y, z]) => sign * z > 0 && Math.abs(x - centre) < leaf - tol && y > p.floor_height! + tol && y < doorTop - tol);
      assert.deepEqual(inHole, [], `${car} ${side} ${n}: doorway is a hole in the side wall`);
    }
  }
}

// The head car's last leaf slides past the joint into the nose: open, all of it has to lie behind the skin, or a light strip of it stands on the cheek and the black band.
function assertLastLeafInNose(doc: Document): void {
  const joint = boxOf(nodeVerts(doc, "ratangga-head-body-shell")).max[0]!;
  for (const [side, sign] of [["right", 1], ["left", -1]] as const) {
    const name = `ratangga-head-body-door-${side}-4b`;
    const { slideDistance } = doc.getRoot().listNodes().find((n) => n.getName() === name)!.getExtras() as { slideDistance: number };
    // Turned so that the side of the car looks up.
    const up = (tri: Triangle): Triangle => tri.map(([x, y, z]) => [x, sign * z, y]);
    const leaf = boxOf(up(nodeVerts(doc, `${name}-panel`)));
    const skin = triangles(doc, "ratangga-head-nose-shell").map(up).filter((tri) => tri.some(([, out]) => out > 0));
    assert.ok(leaf.max[0]! + slideDistance > joint + 0.2, `${name}: slides into the nose`);
    // From its leading edge back, for there the nose is narrowest. A millimetre of room, or leaf and skin flicker from afar.
    for (let x = leaf.max[0]! + slideDistance - 0.001; x > joint; x -= 0.01) for (let y = leaf.min[2]! + 0.005; y < leaf.max[2]!; y += 0.02) {
      const cover = highest(skin, x, y) - leaf.max[1]!;
      assert.ok(cover > 0.001, `${name}: open, it lies ${(1000 * cover).toFixed(1)} mm behind the skin of the nose at x ${x.toFixed(2)}, y ${y.toFixed(2)}`);
    }
  }
}

// The field over the emergency door that the viewer writes on: one quad before the glass, upright for one who stands before the train.
function assertDestination(doc: Document): void {
  const name = "ratangga-head-nose-display";
  const node = doc.getRoot().listNodes().find((n) => n.getName() === name)!;
  const prim = node.getMesh()!.listPrimitives()[0]!;
  assert.equal(prim.getMaterial()?.getName(), "interior.display");
  const [half, foot, head] = (loadScriptedProps(root).props["ratangga-head"] as unknown as { display: { sign: [number, number, number] } }).display.sign;
  assert.deepEqual(node.getExtras(), { materialToken: "interior.display", display: "destination", aspect: (2 * half) / (head - foot) });
  const uv = prim.getAttribute("TEXCOORD_0")!;
  const corners = Object.fromEntries(nodeVerts(doc, name).map((at, i) => [String(uv.getElement(i, [0, 0])), at]));
  assert.deepEqual(Object.keys(corners).sort(), ["0,0", "0,1", "1,0", "1,1"]);
  const [first, last] = [corners["0,0"]!, corners["1,1"]!];
  assert.ok(first[1] > last[1] && first[2] > last[2], `${name}: texcoord (0, 0) at the top left, seen from ahead`);
  // Turned so that ahead looks up.
  const up = ([x, y, z]: [number, number, number]): [number, number, number] => [z, x, y];
  const glass = triangles(doc, "ratangga-head-nose-shell").map((tri): Triangle => tri.map(up));
  for (const [z, x, y] of Object.values(corners).map(up)) {
    const before = x - highest(glass, z, y);
    assert.ok(before > 0.001 && before < 0.01, `${name}: ${(1000 * before).toFixed(1)} mm before the glass`);
  }
}

// The same field over the windows on both sides of a car, upright for one who stands beside it, and nothing of the wall before it.
function assertSideSigns(doc: Document, car: string, tol: number): void {
  const name = `${car}-sign`;
  const p = loadScriptedProps(root).ratangga as unknown as { side_sign: Record<string, number>; set_in: number };
  const [, , width] = budget.props["ratangga-middle"]!.size;
  const { at, middle, width: wide, height } = p.side_sign as { at: number; middle: number; width: number; height: number };
  const node = doc.getRoot().listNodes().find((n) => n.getName() === name)!;
  const prim = node.getMesh()!.listPrimitives()[0]!;
  assert.equal(prim.getMaterial()?.getName(), "interior.display");
  assert.deepEqual(node.getExtras(), { materialToken: "interior.display", display: "destination", aspect: wide / height });
  const uv = prim.getAttribute("TEXCOORD_0")!;
  const corners = nodeVerts(doc, name).map((place, i) => ({ place, uv: uv.getElement(i, [0, 0]) as [number, number] }));
  assert.equal(corners.length, 8, `${name}: a field on each side`);
  for (const { place: [x, y, z], uv: [u, v] } of corners) {
    const side = Math.sign(z);
    const want = [at + side * (u - 0.5) * wide, middle + (0.5 - v) * height, side * (width / 2 - p.set_in)];
    assert.ok([x, y, z].every((c, k) => Math.abs(c - want[k]!) < tol), `${name}: ${[x, y, z]} instead of ${want}: texcoord (0, 0) at the top left, seen from beside the car`);
  }
  const wall = triangles(doc, `${car}-shell`).map((tri): Triangle => tri.map(([x, y, z]): [number, number, number] => [x, z, y]));
  assert.ok(highest(wall, at, middle) < width / 2 - 0.1, `${name}: the wall is open behind it`);
}

function assertWheelsOnRails(doc: Document, car: string, tol: number): void {
  const treads = ["shell", "skirt"].flatMap((part) => nodeVerts(doc, `${car}-${part}`)).filter(([, y]) => y < tol).map(([, , z]) => Math.abs(z));
  assert.ok(Math.abs(Math.min(...treads) - shell.track.gauge / 2) < tol, `${car}: the wheels touch the rail ${Math.min(...treads)} m from the middle`);
}

// What moves, by the extras that the viewer moves it by, from the place where it stands at rest. `tol` in metres: the finished files are quantised.
function assertMoves(doc: Document, id: string, tol: number): void {
  if (id === "psd-panel") {
    assertLeavesSlideClear(doc, tol);
    assertDoorSign(doc, tol);
  }
  if (id.startsWith("ticket-gate")) assertGateMoves(doc, id, tol);
  if (id.startsWith("lift")) assertLift(doc, id, tol);
  if (id.startsWith("ratangga")) {
    const car = id === "ratangga-head" ? "ratangga-head-body" : id;
    assertDoorsOnPsdBays(doc, car, tol);
    assertSideSigns(doc, car, tol);
    assertWheelsOnRails(doc, car, tol);
  }
  if (id === "ratangga-head") {
    assertLastLeafInNose(doc);
    assertDestination(doc);
  }
}

// Car interior (decision 135, scripts/blender/ratangga.py interior): `<car>-interior` with its viewer extras; one
// door indicator screen per door on each side, material interior.display, UV 0..1 per screen with texcoord (0, 0)
// at the top-left as seen from inside (right side faces -Z, so its left edge is at +X), centred over the door.
function assertInterior(doc: Document, car: string): void {
  const find = (n: string) => doc.getRoot().listNodes().find((x) => x.getName() === n);
  assert.deepEqual(find(`${car}-interior`)?.getExtras(), { showWhen: "doorsOpen or cameraNear", hideWhileShown: `${car}-vestibules` });
  const p = loadScriptedProps(root).ratangga as Record<string, number> & { interior: Record<string, number> };
  const [length, , width] = budget.props["ratangga-middle"]?.size ?? [0, 0, 0];
  const q = p.interior;
  const saloon = find(`${car}-interior-saloon`)!.getMesh()!.listPrimitives();
  const glass = saloon.find((x) => x.getMaterial()?.getName() === "interior.screen_glass");
  assert.equal(glass?.getMaterial()?.getAlphaMode(), "BLEND", "end screen glass blends");
  const gpos = glass!.getAttribute("POSITION")!;
  const gv = Array.from({ length: gpos.getCount() }, (_, i) => gpos.getElement(i, [0, 0, 0]));
  const face = width! / 2 - p.vestibule_inset! - q.lining_thickness!;
  const edges = Array.from({ length: p.doors_per_side! }, (_, n) => -length! / 2 + shell.psd.door_pitch * (n + 0.5)).flatMap((c) => [c - p.door_width! / 2, c + p.door_width! / 2]);
  // Head body: the last +X door edge has no bench beyond it (the nose joint), so one screen less per side.
  const expected = car === "ratangga-middle" ? edges.length : edges.length - 1;
  for (const sign of [1, -1]) {
    const mine = gv.filter(([, , z]) => sign * z > 0);
    assert.ok(mine.every(([, , z]) => sign * z <= face + 1e-4 && sign * z >= face - q.screen_width! - 1e-4), `${car} ${sign}: screens reach screen_width from the lining`);
    assert.ok(mine.every(([x]) => edges.some((e) => Math.abs(Math.abs(x - e) - q.seat_door_gap! + q.screen_depth! / 2) < q.screen_glass!)), `${car} ${sign}: each screen at a bench end beside a door`);
    const key = (x: number) => { const e = edges.reduce((m, v) => (Math.abs(x - v) < Math.abs(x - m) ? v : m)); return `${e}${Math.sign(x - e)}`; };
    assert.equal(new Set(mine.map(([x]) => key(x!))).size, expected, `${car} ${sign}: one screen per bench end at a door`);
  }
  for (const [side, sign] of [["right", 1], ["left", -1]] as const) {
    const screen = find(`${car}-interior-display-${side}`);
    assert.deepEqual(screen?.getExtras(), { materialToken: "interior.display", display: "door-indicator", side, doors: p.doors_per_side, aspect: p.interior.display_width! / p.interior.display_height! });
    const prim = screen!.getMesh()!.listPrimitives()[0]!;
    assert.equal(prim.getMaterial()?.getName(), "interior.display");
    assert.ok(prim.getMaterial()?.getEmissiveTexture(), "screen texture drives the emission too");
    const pos = prim.getAttribute("POSITION")!, uv = prim.getAttribute("TEXCOORD_0")!, normal = prim.getAttribute("NORMAL")!;
    assert.equal(pos.getCount(), 4 * p.doors_per_side!, `${side}: one quad per door`);
    for (let n = 0; n < p.doors_per_side!; n++) {
      const centre = -length! / 2 + shell.psd.door_pitch * (n + 0.5);
      const corners = Array.from({ length: pos.getCount() }, (_, i) => ({ p: pos.getElement(i, [0, 0, 0]), uv: uv.getElement(i, [0, 0]), n: normal.getElement(i, [0, 0, 0]) })).filter((c) => Math.abs(c.p[0]! - centre) < 1);
      assert.equal(corners.length, 4, `${side} ${n + 1}: quad over the door`);
      const tl = corners.find((c) => c.uv[0] === 0 && c.uv[1] === 0)!, br = corners.find((c) => c.uv[0] === 1 && c.uv[1] === 1)!;
      assert.ok(tl.p[1]! > br.p[1]! && sign * (tl.p[0]! - br.p[0]!) > 0, `${side} ${n + 1}: texcoord (0, 0) top-left as seen from inside`);
      assert.ok(Math.abs((tl.p[0]! + br.p[0]!) / 2 - centre) < 1e-4, `${side} ${n + 1}: centred on the door`);
      assert.ok(Math.abs(Math.abs(tl.p[0]! - br.p[0]!) / (tl.p[1]! - br.p[1]!) - p.interior.display_width! / p.interior.display_height!) < 1e-3, `${side} ${n + 1}: aspect`);
      assert.ok(corners.every((c) => Math.sign(c.n[2]!) === -sign), `${side} ${n + 1}: faces the car centreline`);
    }
  }
}

// The finest of `files` has the MATERIALS; a further level that Blender draws itself has its box, nodes, extras and materials, and fewer triangles than the one before it.
// Small things (lamps, rubber, clamps) are nodes that the finest level alone has; those of CHILDREN stay in every one. In a finished (quantised) file a node with a mesh has a place that says nothing.
async function assertLevels(dir: string, id: string, files: string[], tol: number): Promise<void> {
  const facts = async (file: string) => {
    const doc = await readGlb(join(dir, file));
    const { min, max } = getBounds(doc.getRoot().listScenes()[0]!);
    const nodes = Object.fromEntries(doc.getRoot().listNodes().map((n) => [n.getName(), { extras: n.getExtras(), at: n.getMesh() ? undefined : n.getTranslation(), parent: n.getParentNode()?.getName(), mats: n.getMesh()?.listPrimitives().map((x) => x.getMaterial()!.getName()).sort() }]));
    return { box: [...min, ...max], nodes, tris: countTriangles(doc) };
  };
  let finer = await facts(files[0]!);
  if (MATERIALS[id]) assert.deepEqual([...new Set(Object.values(finer.nodes).flatMap((n) => n.mats ?? []))].sort(), MATERIALS[id]);
  for (const file of files.slice(1)) {
    const level = await facts(file);
    assert.deepEqual(level.nodes, Object.fromEntries(Object.entries(finer.nodes).filter(([name]) => name in level.nodes)), `${file}: nodes, extras and materials of the finest level`);
    assert.ok(level.box.every((v, i) => Math.abs(v - finer.box[i]!) <= tol), `${file}: box ${level.box}, not ${finer.box}`);
    assert.deepEqual((CHILDREN[id] ?? []).filter((name) => !(name in level.nodes)), [], `${file}: nodes that the viewer looks for`);
    assert.ok(level.tris < finer.tris, `${file}: ${level.tris} triangles after ${finer.tris}`);
    finer = level;
  }
}

test("scripted props: exact budget size, placement convention, within face budget, deterministic", { skip: !hasBlender, timeout: 600_000 }, async () => {
  const dirs = [mkdtempSync(join(tmpdir(), "sp-a-")), mkdtempSync(join(tmpdir(), "sp-b-"))];
  try {
    // -o: without the vehicles, which take two minutes and have their own test.
    for (const d of dirs) await run("make", ["scripted-props", "-o", `${d}/vehicles.lod2.glb`, `SCRIPTED_DIR=${d}`, `BLENDER=${blender}`], root, 600_000);
    const [a, b] = dirs as [string, string];
    for (const id of IDS) {
      const doc = await readGlb(join(a, `${id}.glb`));
      const names = nodeNames(doc);
      for (const n of [id, ...(CHILDREN[id] ?? [])]) assert.ok(names.includes(n), `${id}: node ${n}`);
      const scene = doc.getRoot().listScenes()[0];
      assert.ok(scene);
      const { min, max } = getBounds(scene);
      const size = budget.props[id]?.size ?? [0, 0, 0];
      const tol = 1e-4;
      for (let i = 0; i < 3; i++) assert.ok(Math.abs(max[i]! - min[i]! - size[i]!) <= tol, `${id} axis ${i}: ${max[i]! - min[i]!} vs ${size[i]}`);
      assert.ok(Math.abs(min[1]) <= tol, `${id}: base on y = 0`);
      assert.ok(Math.abs(min[0] + max[0]) <= tol && Math.abs(min[2] + max[2]) <= tol, `${id}: centred on X/Z`);
      const tris = countTriangles(doc);
      // The escalators may use all of theirs: four round ends of a handrail. So may those whose levels Blender draws.
      const levels = [1, 2].map((lod) => `${id}.lod${lod}.glb`).filter((file) => existsSync(join(a, file)));
      assert.equal(levels.length, OWN_LEVELS.includes(id) ? 2 : 0, `${id}: levels of its own`);
      assert.ok(tris > 0 && tris <= (budget.props[id]?.faces ?? 0) / (id.startsWith("escalator") || levels.length > 0 ? 1 : 4), `${id}: ${tris} triangles, want well under the face budget`);
      await assertLevels(a, id, [`${id}.glb`, ...levels], tol);
      for (const file of [`${id}.glb`, ...levels]) {
        assert.ok(readFileSync(join(a, file)).equals(readFileSync(join(b, file))), `${file}: rebuild is byte-identical`);
        assertMoves(await readGlb(join(a, file)), id, tol);
      }
      for (const node of doc.getRoot().listNodes()) {
        const { materialToken, decalToken } = node.getExtras() as { materialToken?: string; decalToken?: string };
        const mats = node.getMesh()?.listPrimitives().map((x) => x.getMaterial()!.getName()) ?? [];
        if (materialToken !== undefined) assert.deepEqual([materialToken, decalToken], [mats[0], mats[1]], `${node.getName()}: the extras name the first two materials`);
      }
    }
    const sign = materials(await readGlb(join(a, "sign-frame.glb")));
    assert.equal(sign.get("mat.sign-panel")?.getMetallicFactor(), 0);
    assert.ok(Math.abs((sign.get("mat.sign-panel")?.getRoughnessFactor() ?? 0) - 0.4) < 1e-6);

    const psd = materials(await readGlb(join(a, "psd-panel.glb")));
    assertDoorFeet(await readGlb(join(a, "psd-panel.glb")), 1e-4);
    const glass = psd.get("mat.psd-glass");
    assert.equal(glass?.getAlphaMode(), "BLEND");
    assert.ok(Math.abs((glass?.getBaseColorFactor()[3] ?? 0) - 0.25) < 1e-6);
    assert.equal(glass?.getMetallicFactor(), 0);
    assert.ok(Math.abs((glass?.getRoughnessFactor() ?? 0) - 0.05) < 1e-6);
    const [steel, sill] = [psd.get("mat.stainless")!, psd.get("mat.psd-sill")!];
    assert.deepEqual([steel.getMetallicFactor(), sill.getMetallicFactor()], [1, 1]);
    assert.ok(sill.getRoughnessFactor() > 0.9, "a lying sill as smooth as the posts mirrors the light panels of the viewer's surroundings");

    const gate = materials(await readGlb(join(a, "ticket-gate.glb")));
    assert.ok(gate.get("mat.gate-lamp")!.getEmissiveFactor()[1]! > 0.1, "the arrow and what the screen shows are lit");
    assert.equal(gate.get("mat.psd-glass")?.getAlphaMode(), "BLEND");

    assertInterior(await readGlb(join(a, "ratangga-middle.glb")), "ratangga-middle");
    assertInterior(await readGlb(join(a, "ratangga-head.glb")), "ratangga-head-body");
    const head = await readGlb(join(a, "ratangga-head.glb"));
    const nose = head.getRoot().listNodes().find((n) => n.getName() === "ratangga-head-nose");
    assert.deepEqual(nose?.getExtras(), { noseSource: "scripted", uniformScale: 1, residualMm: { width: 0, height: 0, crown: 0, roof: 0 } });
    const bodyBox = getBounds(head.getRoot().listNodes().find((n) => n.getName() === "ratangga-head-body")!);
    assert.deepEqual([...bodyBox.min, ...bodyBox.max].map((v) => +v.toFixed(4)), [-10, 0, -1.5, 8.5, 3.7, 1.5], "head body: 20 m - 1.5 m nose");
    const car = materials(head);
    const leafMat = car.get("livery.door-leaf")!;
    assert.deepEqual([leafMat.getMetallicFactor(), +leafMat.getRoughnessFactor().toFixed(4), leafMat.getAlphaMode()], [1, 0.3, "OPAQUE"], "door leaf: door finish, opaque");
    const hex = (m: string) => car.get(m)!.getBaseColorFactor().slice(0, 3).map((c) => Math.round(255 * (c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055)));
    assert.deepEqual(hex("livery.stripe"), [0x15, 0x4d, 0x95], "one livery: stripe colour from params");
    assert.deepEqual(materials(await readGlb(join(a, "ratangga-middle.glb"))).get("livery.stripe")?.getBaseColorFactor(), car.get("livery.stripe")?.getBaseColorFactor(), "same livery on both cars");
    for (const id of ["escalator", "escalator-concourse"]) assertEscalator(await readGlb(join(a, `${id}.glb`)), id, 1e-4);
    assertBench(await readGlb(join(a, "platform-bench.glb")));
    await assertMachine(await readGlb(join(a, "tvm.glb")));
  } finally {
    for (const d of dirs) rmSync(d, { recursive: true, force: true });
  }
});

// CI has no Blender: there these files are all that shows another name, another material or another travel.
for (const id of OWN_LEVELS) {
  test(`the finished ${id}: names, extras, materials and moving parts in every LOD`, async () => {
    const [dir, files] = [join(root, "dist/props"), [0, 1, 2].map((lod) => `${id}.lod${lod}.glb`)];
    await assertLevels(dir, id, files, 1.5e-3);
    for (const file of files) assertMoves(await readGlb(join(dir, file)), id, 1.5e-3);
  });
}

test("no white strip and no dark band at the foot of the finished screen doors, in every LOD", async () => {
  for (const lod of [0, 1, 2]) assertDoorFeet(await readGlb(join(root, `dist/props/psd-panel.lod${lod}.glb`)), 1.5e-3);
});

test("the finished platform bench has the shape of the real one in every LOD", async () => {
  for (const lod of [0, 1, 2]) assertBench(await readGlb(join(root, `dist/props/platform-bench.lod${lod}.glb`)));
});

test("the finished ticket machine is one draw in every LOD", async () => {
  for (const lod of [0, 1, 2]) await assertMachine(await readGlb(join(root, `dist/props/tvm.lod${lod}.glb`)));
});

for (const id of ["escalator", "escalator-concourse"]) for (const lod of [0, 1, 2]) {
  test(`the finished ${id}, LOD${lod}: one line for steps, skirts, glass, brushes and handrails, no gap between the steps`, async () => {
    assertEscalator(await readGlb(join(root, `dist/props/${id}.lod${lod}.glb`)), id, 1.5e-3, lod);
  });
}

test("committed escalator LODs keep handrails and balustrades over both landings at full height (review I-4)", async () => {
  for (const id of ["escalator", "escalator-concourse"]) {
    const [sx, sy] = budget.props[id]?.size ?? [0, 0, 0];
    const tol = 0.005;
    for (const lod of [0, 1, 2]) {
      const doc = await readGlb(join(root, `dist/props/${id}.lod${lod}.glb`));
      const rail = boxOf(nodeVerts(doc, `${id}-handrails`));
      assert.ok(Math.abs(rail.min[0]! + sx / 2) <= tol && Math.abs(rail.max[0]! - sx / 2) <= tol, `${id} LOD${lod} handrails: x ${rail.min[0]}..${rail.max[0]}`);
      // The glass ends on the handrail loop's centre line, inside the newel curve.
      const glass = boxOf(nodeVerts(doc, `${id}-balustrades`));
      assert.ok(glass.min[0]! > -sx / 2 && glass.min[0]! < -sx / 2 + 0.1 && glass.max[0]! < sx / 2 && glass.max[0]! > sx / 2 - 0.1, `${id} LOD${lod} balustrades: x ${glass.min[0]}..${glass.max[0]}`);
      const top = boxOf(nodeVerts(doc, `${id}-handrails`)).max[1]!;
      assert.ok(Math.abs(top - sy) <= tol, `${id} LOD${lod} handrail top ${top}`);
    }
  }
});
