import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { copyFileSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { getBounds } from "@gltf-transform/core";
import { parse, stringify } from "yaml";
import { countTriangles, nodeNames, readGlb } from "../scripts/lib/gltf.ts";
import { SCRIPTED_VALIDATORS, loadScriptedProps, scriptedPropIds } from "../scripts/lib/scripted.ts";
import { loadSourced } from "../scripts/lib/sourced.ts";
import { run } from "./run.ts";

const root = join(import.meta.dirname, "..");
const blender = process.env.BLENDER ?? "blender";
const hasBlender = spawnSync(blender, ["--version"], { stdio: "ignore" }).status === 0;
const budget = loadSourced(join(root, "config/budget.yaml")).plain as { props: Record<string, { faces: number; size: [number, number, number] }>; scripted_size_tolerance_m: number };

function tempBase(edit: (doc: { props: Record<string, Record<string, unknown>> }) => void): string {
  const base = mkdtempSync(join(tmpdir(), "scripted-"));
  mkdirSync(join(base, "params"));
  mkdirSync(join(base, "config"));
  mkdirSync(join(base, "props"));
  copyFileSync(join(root, "config/budget.yaml"), join(base, "config/budget.yaml"));
  const doc = parse(readFileSync(join(root, "params/props.yaml"), "utf8")) as { props: Record<string, Record<string, unknown>> };
  edit(doc);
  writeFileSync(join(base, "params/props.yaml"), stringify(doc));
  return base;
}

test("params/props.yaml: sign-frame is the only scripted prop, sourced, valid, no Tripo3D config", () => {
  assert.deepEqual(scriptedPropIds(root), ["sign-frame"]);
  assert.deepEqual(Object.keys(SCRIPTED_VALIDATORS), ["sign-frame"]);
  const p = loadScriptedProps(root).props["sign-frame"];
  assert.equal(p?.material, "mat.sign-panel");
  assert.equal(p?.rod_length, 0.1);
});

test("scripted builders in props.py match the TS validators", () => {
  const py = readFileSync(join(root, "scripts/blender/props.py"), "utf8");
  const block = py.slice(py.indexOf("BUILDERS:"), py.indexOf("}", py.indexOf("BUILDERS:")));
  const ids = [...block.matchAll(/"([a-z0-9-]+)":/g)].map((m) => m[1]);
  assert.deepEqual(ids, Object.keys(SCRIPTED_VALIDATORS));
});

test("scripted params fail loudly: provenance, geometry, unknown prop, conflicting Tripo3D YAML", () => {
  const cases: [(d: { props: Record<string, Record<string, unknown>> }) => void, RegExp][] = [
    [(d) => delete (d.props["sign-frame"]?.rod_length as Record<string, unknown>).assumption, /sign-frame\.rod_length: missing source or assumption/],
    [(d) => ((d.props["sign-frame"]?.rod_length as Record<string, unknown>).value = 0.6), /rod_length 0\.6 must be > 0 and < budget height 0\.6/],
    [(d) => ((d.props["sign-frame"]?.rod_diameter as Record<string, unknown>).value = 0.05), /rod_diameter 0\.05 must fit on the flat panel top/],
    [(d) => ((d.props["sign-frame"]?.bevel_width as Record<string, unknown>).value = 0.03), /bevel_width 0\.03 must leave a flat face/],
    [(d) => ((d.props["sign-frame"]?.rod_segments as Record<string, unknown>).value = 2.5), /rod_segments must be an integer >= 3/],
    [(d) => (d.props.escalator = {}), /escalator: no scripted builder/],
    [(d) => (d.props.chair = {}), /chair: no size in config\/budget\.yaml/],
  ];
  for (const [edit, msg] of cases) {
    const base = tempBase(edit);
    try {
      assert.throws(() => loadScriptedProps(base), msg, String(msg));
    } finally {
      rmSync(base, { recursive: true });
    }
  }
  const base = tempBase(() => {});
  try {
    assert.deepEqual(scriptedPropIds(base), ["sign-frame"]);
    writeFileSync(join(base, "props/sign-frame.yaml"), "id: sign-frame\n");
    assert.throws(() => loadScriptedProps(base), /scripted prop must not have a Tripo3D config props\/sign-frame\.yaml/);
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

test("scripted sign-frame: exact budget size, placement convention, within face budget, deterministic", { skip: !hasBlender, timeout: 600_000 }, async () => {
  const dirs = [mkdtempSync(join(tmpdir(), "sp-a-")), mkdtempSync(join(tmpdir(), "sp-b-"))];
  try {
    for (const d of dirs) await run("make", ["scripted-props", `SCRIPTED_DIR=${d}`, `BLENDER=${blender}`], root, 600_000);
    const [a, b] = dirs as [string, string];
    const doc = await readGlb(join(a, "sign-frame.glb"));
    assert.ok(nodeNames(doc).includes("sign-frame"));
    assert.ok(nodeNames(doc).includes("sign-frame-panel") && nodeNames(doc).includes("sign-frame-rods"));
    const scene = doc.getRoot().listScenes()[0];
    assert.ok(scene);
    const { min, max } = getBounds(scene);
    const size = budget.props["sign-frame"]?.size ?? [0, 0, 0];
    const tol = 1e-4;
    for (let i = 0; i < 3; i++) assert.ok(Math.abs(max[i]! - min[i]! - size[i]!) <= tol, `axis ${i}: ${max[i]! - min[i]!} vs ${size[i]}`);
    assert.ok(Math.abs(min[1]) <= tol, "base on y = 0");
    assert.ok(Math.abs(min[0] + max[0]) <= tol && Math.abs(min[2] + max[2]) <= tol, "centred on X/Z");
    const tris = countTriangles(doc);
    assert.ok(tris > 0 && tris <= (budget.props["sign-frame"]?.faces ?? 0), `${tris} triangles`);
    const mats = doc.getRoot().listMaterials();
    assert.deepEqual(mats.map((m) => m.getName()), ["mat.sign-panel"]);
    assert.equal(mats[0]?.getMetallicFactor(), 0);
    assert.ok(Math.abs((mats[0]?.getRoughnessFactor() ?? 0) - 0.4) < 1e-6);
    assert.ok(readFileSync(join(a, "sign-frame.glb")).equals(readFileSync(join(b, "sign-frame.glb"))), "rebuild is byte-identical");
  } finally {
    for (const d of dirs) rmSync(d, { recursive: true, force: true });
  }
});
