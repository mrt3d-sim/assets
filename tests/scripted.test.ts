import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { copyFileSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { type Document, type Material, getBounds } from "@gltf-transform/core";
import { parse, stringify } from "yaml";
import { countTriangles, nodeNames, readGlb } from "../scripts/lib/gltf.ts";
import { SCRIPTED_VALIDATORS, loadScriptedProps, scriptedPropIds } from "../scripts/lib/scripted.ts";
import { loadSourced } from "../scripts/lib/sourced.ts";
import { run } from "./run.ts";

const root = join(import.meta.dirname, "..");
const blender = process.env.BLENDER ?? "blender";
const hasBlender = spawnSync(blender, ["--version"], { stdio: "ignore" }).status === 0;
const budget = loadSourced(join(root, "config/budget.yaml")).plain as { props: Record<string, { faces: number; size: [number, number, number] }>; scripted_size_tolerance_m: number };
const shell = loadSourced(join(root, "params/shell.yaml")).plain as {
  psd: { height: number; door_pitch: number };
  levels: { platform_ffl: number; concourse_ffl: number };
  facilities: { kind: string; length: number; width: number }[];
};

const IDS = ["sign-frame", "psd-panel", "ticket-gate", "escalator"];

type Doc = { props: Record<string, Record<string, unknown>> };
type ShellDoc = Record<string, Record<string, unknown>>;

function tempBase(edit: (doc: Doc) => void, editShell: (doc: ShellDoc) => void = () => {}): string {
  const base = mkdtempSync(join(tmpdir(), "scripted-"));
  mkdirSync(join(base, "params"));
  mkdirSync(join(base, "config"));
  mkdirSync(join(base, "props"));
  copyFileSync(join(root, "config/budget.yaml"), join(base, "config/budget.yaml"));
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

test("params/props.yaml: scripted props, sourced, valid, each declares its front, no Tripo3D config", () => {
  assert.deepEqual(scriptedPropIds(root), IDS);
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

test("escalator shares the shell's ESC footprint and platform-to-concourse rise; overall height = rise + balustrade", () => {
  const size = budget.props.escalator?.size ?? [0, 0, 0];
  const p = loadScriptedProps(root).props.escalator as Record<string, number>;
  const rise = shell.levels.concourse_ffl - shell.levels.platform_ffl;
  assert.equal(rise, 6);
  assert.equal(size[1], rise + p.balustrade_height!);
  for (const f of shell.facilities.filter((x) => x.kind === "escalator")) {
    assert.equal(size[0], f.length);
    assert.equal(size[2], f.width);
  }
  const landing = (size[0] - rise / Math.tan((p.incline_deg! * Math.PI) / 180)) / 2;
  assert.ok(Math.abs(landing - 1.716) < 1e-3, `landing ${landing}`);
});

test("scripted builders in props.py match the TS validators", () => {
  const py = readFileSync(join(root, "scripts/blender/props.py"), "utf8");
  const block = py.slice(py.indexOf("BUILDERS:"), py.indexOf("}", py.indexOf("BUILDERS:")));
  const ids = [...block.matchAll(/"([a-z0-9-]+)":/g)].map((m) => m[1]);
  assert.deepEqual(ids, Object.keys(SCRIPTED_VALIDATORS));
});

test("scripted params fail loudly: provenance, geometry, front, shell drift, unknown prop, conflicting Tripo3D YAML", () => {
  const cases: [(d: Doc) => void, RegExp, ((d: ShellDoc) => void)?][] = [
    [(d) => delete (d.props["sign-frame"]?.rod_length as Record<string, unknown>).assumption, /sign-frame\.rod_length: missing source or assumption/],
    [set("sign-frame", "rod_length", 0.6), /rod_length 0\.6 must be > 0 and < budget height 0\.6/],
    [set("sign-frame", "rod_diameter", 0.05), /rod_diameter 0\.05 must fit on the flat panel top/],
    [set("sign-frame", "bevel_width", 0.03), /bevel_width 0\.03 must leave a flat face/],
    [set("sign-frame", "rod_segments", 2.5), /rod_segments must be an integer >= 3/],
    [(d) => delete d.props["sign-frame"]?.front, /sign-frame: front missing/],
    [(d) => delete d.props["psd-panel"]?.front, /psd-panel: front missing/],
    [set("psd-panel", "door_opening", 4.8), /psd-panel: door_opening \+ 2 x \(jamb_width \+ post_width\) must be < budget width 5/],
    [set("psd-panel", "header_strip_height", 0.5), /psd-panel: header_strip_height must be < header_height/],
    [set("psd-panel", "leaf_offset", 0.09), /psd-panel: leaf_offset \+ leaf_depth \/ 2 must stay inside/],
    [set("psd-panel", "leaf_offset", 0.015), /psd-panel: leaf band \(leaf_offset - leaf_depth \/ 2\) must clear the fixed glass plane/],
    [set("psd-panel", "door_opening", 2.45), /psd-panel: an open leaf \(door_opening 2\.45\) must stay inside the posts/],
    [set("psd-panel", "material_glass", "glass"), /psd-panel: material_glass must be a mat\.\* token/],
    [() => {}, /psd-panel: budget width 5 must equal params\/shell\.yaml psd\.door_pitch 4\.5/, (s) => ((s.psd?.door_pitch as Record<string, unknown>).value = 4.5)],
    [() => {}, /psd-panel: budget height 2\.4 must equal params\/shell\.yaml psd\.height 2\.6/, (s) => ((s.psd?.height as Record<string, unknown>).value = 2.6)],
    [(d) => delete d.props["ticket-gate"]?.front, /ticket-gate: front missing/],
    [set("ticket-gate", "flap_thickness", 0.05), /ticket-gate: flap_thickness must fit under top_overhang/],
    [set("ticket-gate", "pad_inset", 0.7), /ticket-gate: reader pad \(pad_inset \+ pad_size\) must stay in the entry half/],
    [set("ticket-gate", "bevel_width", 0.2), /ticket-gate: bevel_width 0\.2 must leave flat body faces/],
    [() => {}, /ticket-gate: budget length 1\.6 must fit GATE-1 width 1\.2/, (s) => ((s.facilities as unknown as Record<string, unknown>[]).find((f) => f.id === "GATE-1")!.width = 1.2)],
    [(d) => delete d.props.escalator?.front, /escalator: front missing/],
    [set("escalator", "balustrade_height", 0.9), /escalator: rise 6\.1 \(budget height 7 - balustrade_height 0\.9\) must equal params\/shell\.yaml concourse_ffl - platform_ffl 6/],
    [set("escalator", "incline_deg", 30), /escalator: landing length 0\.80\d* must be >= min_landing 1\.5/],
    [set("escalator", "max_rise_above_standard", 5.5), /escalator: incline_deg 35 > 30 needs rise <= max_rise_above_standard 5\.5/],
    [set("escalator", "max_incline_deg", 32), /escalator: incline_deg must be in \(0, max_incline_deg 32\]/],
    [set("escalator", "handrail_height", 1.0), /escalator: handrail_height must be < balustrade_height - deck_height/],
    [() => {}, /escalator: budget length 12 must equal ESC-P1 length 13 \(shared ESC footprint\)/, (s) => ((s.facilities as unknown as Record<string, unknown>[]).find((f) => f.id === "ESC-P1")!.length = 13)],
    [() => {}, /escalator: params\/shell\.yaml has no platform-level escalator/, (s) => {
      for (const f of s.facilities as unknown as Record<string, unknown>[]) if (f.kind === "escalator") f.level = "concourse";
    }],
    [() => {}, /escalator: budget depth 1\.6 must equal ESC-C1 width 1\.8/, (s) => ((s.facilities as unknown as Record<string, unknown>[]).find((f) => f.id === "ESC-C1")!.width = 1.8)],
    [(d) => (d.props.travelator = { front: "x" }), /travelator: no size in config\/budget\.yaml/],
    [(d) => (d.props.chair = { front: "x" }), /chair: no size in config\/budget\.yaml/],
  ];
  for (const [edit, msg, editShell] of cases) {
    const base = tempBase(edit, editShell);
    try {
      assert.throws(() => loadScriptedProps(base), msg, String(msg));
    } finally {
      rmSync(base, { recursive: true });
    }
  }
  const base = tempBase(() => {});
  try {
    assert.deepEqual(scriptedPropIds(base), IDS);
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

const overlaps = (a: Box, b: Box, tol = 1e-4): boolean => [0, 1, 2].every((i) => a.min[i]! < b.max[i]! - tol && b.min[i]! < a.max[i]! - tol);

// I-3: each leaf, swept along its slide path (extras slideDistance), overlaps no jamb, fixed glass or frame
// part; the frame (posts, sill, header) is checked as the opening the sweep must stay inside.
function assertLeavesSlideClear(doc: Document): void {
  const p = loadScriptedProps(root).props["psd-panel"] as Record<string, number>;
  const [sx, sy] = budget.props["psd-panel"]?.size ?? [0, 0, 0];
  const jambs = nodeVerts(doc, "psd-panel-jambs");
  const halfJambs = [jambs.filter(([x]) => x < 0), jambs.filter(([x]) => x > 0)].map(boxOf);
  const fixed = nodeVerts(doc, "psd-panel-fixed-glass");
  const halfFixed = [fixed.filter(([x]) => x < 0), fixed.filter(([x]) => x > 0)].map(boxOf);
  for (const side of ["left", "right"]) {
    const node = doc.getRoot().listNodes().find((n) => n.getName() === `psd-panel-leaf-${side}`);
    const extras = node?.getExtras() as { slideAxis?: string; slideDistance?: number };
    assert.equal(extras.slideAxis, "x", side);
    assert.equal(Math.abs(extras.slideDistance ?? 0), p.door_opening! / 2, side);
    const leaf = boxOf([...nodeVerts(doc, `psd-panel-leaf-${side}-frame`), ...nodeVerts(doc, `psd-panel-leaf-${side}-glass`)]);
    const dx = extras.slideDistance ?? 0;
    const sweep: Box = { min: [Math.min(leaf.min[0]!, leaf.min[0]! + dx), leaf.min[1]!, leaf.min[2]!], max: [Math.max(leaf.max[0]!, leaf.max[0]! + dx), leaf.max[1]!, leaf.max[2]!] };
    for (const b of [...halfJambs, ...halfFixed]) assert.ok(!overlaps(sweep, b), `${side} leaf sweep hits ${JSON.stringify(b)}`);
    assert.ok(sweep.min[0]! >= -(sx / 2 - p.post_width!) - 1e-4 && sweep.max[0]! <= sx / 2 - p.post_width! + 1e-4, `${side}: inside the posts`);
    assert.ok(sweep.min[1]! >= p.sill_height! - 1e-4 && sweep.max[1]! <= sy - p.header_height! + 1e-4, `${side}: between sill and header`);
  }
}

// I-1: step nosings lie on the step line (no tread above it), the handrail is balustrade_height above it.
async function assertEscalatorGeometry(doc: Document): Promise<void> {
  const p = loadScriptedProps(root).props.escalator as Record<string, number>;
  const [sx, sy] = budget.props.escalator?.size ?? [0, 0, 0];
  const rise = sy - p.balustrade_height!;
  const slope = Math.tan((p.incline_deg! * Math.PI) / 180);
  const xa = -rise / slope / 2;
  const stepLine = (x: number): number => Math.min(Math.max((x - xa) * slope, 0), rise);
  const tol = 1e-4;
  const steps = nodeVerts(doc, "escalator-steps");
  const over = Math.max(...steps.map(([x, y]) => y - stepLine(x)));
  assert.ok(over <= tol, `step tops ${over} m above the nosing line`);
  const skirt = (x: number): number => stepLine(x) + p.deck_height!;
  assert.ok(steps.every(([x, y]) => y <= skirt(x) + tol), "no tread above the skirt deck");
  const rails = nodeVerts(doc, "escalator-handrails");
  const heights = rails.map(([x, y]) => y - stepLine(x));
  assert.ok(Math.abs(Math.max(...heights) - p.balustrade_height!) <= tol, `handrail top ${Math.max(...heights)} above the nosing line`);
  assert.ok(Math.min(...heights) >= p.balustrade_height! - p.handrail_height! - tol, "handrail follows the nosing line");
  const xs = rails.map(([x]) => x);
  assert.ok(Math.abs(Math.min(...xs) + sx / 2) <= tol && Math.abs(Math.max(...xs) - sx / 2) <= tol, "handrails run over both landings");
  const lower = nodeVerts(doc, "escalator-landings").filter(([x]) => x < 0);
  assert.ok(Math.max(...lower.map(([, y]) => y)) <= p.plate_thickness! + tol, "flat lower landing: no block at the comb");
}

const CHILDREN: Record<string, string[]> = {
  "sign-frame": ["sign-frame-panel", "sign-frame-rods"],
  "ticket-gate": ["ticket-gate-body", "ticket-gate-top", "ticket-gate-flap", "ticket-gate-reader-pad"],
  escalator: ["escalator-truss", "escalator-steps", "escalator-landings", "escalator-balustrades", "escalator-handrails"],
  "psd-panel": ["psd-panel-jambs", "psd-panel-frame", "psd-panel-fixed-glass", "psd-panel-header-strip", "psd-panel-leaf-left", "psd-panel-leaf-right"],
};

test("scripted props: exact budget size, placement convention, within face budget, deterministic", { skip: !hasBlender, timeout: 600_000 }, async () => {
  const dirs = [mkdtempSync(join(tmpdir(), "sp-a-")), mkdtempSync(join(tmpdir(), "sp-b-"))];
  try {
    for (const d of dirs) await run("make", ["scripted-props", `SCRIPTED_DIR=${d}`, `BLENDER=${blender}`], root, 600_000);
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
      assert.ok(tris > 0 && tris <= (budget.props[id]?.faces ?? 0) / 4, `${id}: ${tris} triangles, want well under the face budget`);
      assert.ok(readFileSync(join(a, `${id}.glb`)).equals(readFileSync(join(b, `${id}.glb`))), `${id}: rebuild is byte-identical`);
    }
    const sign = materials(await readGlb(join(a, "sign-frame.glb")));
    assert.deepEqual([...sign.keys()], ["mat.sign-panel"]);
    assert.equal(sign.get("mat.sign-panel")?.getMetallicFactor(), 0);
    assert.ok(Math.abs((sign.get("mat.sign-panel")?.getRoughnessFactor() ?? 0) - 0.4) < 1e-6);

    assertLeavesSlideClear(await readGlb(join(a, "psd-panel.glb")));
    const psd = materials(await readGlb(join(a, "psd-panel.glb")));
    assert.deepEqual([...psd.keys()].sort(), ["mat.psd-glass", "mat.sign-panel", "mat.stainless"]);
    const glass = psd.get("mat.psd-glass");
    assert.equal(glass?.getAlphaMode(), "BLEND");
    assert.ok(Math.abs((glass?.getBaseColorFactor()[3] ?? 0) - 0.25) < 1e-6);
    assert.equal(glass?.getMetallicFactor(), 0);
    assert.ok(Math.abs((glass?.getRoughnessFactor() ?? 0) - 0.05) < 1e-6);
    assert.equal(psd.get("mat.stainless")?.getMetallicFactor(), 1);

    const gate = materials(await readGlb(join(a, "ticket-gate.glb")));
    assert.deepEqual([...gate.keys()].sort(), ["mat.psd-glass", "mat.queue-line", "mat.sign-panel", "mat.stainless"]);
    assert.equal(gate.get("mat.psd-glass")?.getAlphaMode(), "BLEND");

    await assertEscalatorGeometry(await readGlb(join(a, "escalator.glb")));
    const esc = materials(await readGlb(join(a, "escalator.glb")));
    assert.deepEqual([...esc.keys()].sort(), ["mat.ceiling-baffle", "mat.psd-glass", "mat.sign-panel", "mat.stainless"]);
  } finally {
    for (const d of dirs) rmSync(d, { recursive: true, force: true });
  }
});

test("committed escalator LODs keep handrails and balustrades over both landings at full height (review I-4)", async () => {
  const [sx, sy] = budget.props.escalator?.size ?? [0, 0, 0];
  const tol = 0.005;
  for (const lod of [0, 1, 2]) {
    const doc = await readGlb(join(root, `dist/props/escalator.lod${lod}.glb`));
    for (const part of ["escalator-handrails", "escalator-balustrades"]) {
      const b = boxOf(nodeVerts(doc, part));
      assert.ok(Math.abs(b.min[0]! + sx / 2) <= tol && Math.abs(b.max[0]! - sx / 2) <= tol, `LOD${lod} ${part}: x ${b.min[0]}..${b.max[0]}`);
    }
    const top = boxOf(nodeVerts(doc, "escalator-handrails")).max[1]!;
    assert.ok(Math.abs(top - sy) <= tol, `LOD${lod} handrail top ${top}`);
  }
});
