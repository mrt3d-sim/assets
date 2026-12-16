import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, truncateSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { checkBudget, checkPropConfigs, loadBudget, lodWarnings, readPropBounds, readSignPx } from "../scripts/budget.ts";
import { type Manifest, buildManifest, writeManifest } from "../scripts/manifest.ts";
import { parse, stringify } from "yaml";
import { createIO } from "../scripts/lib/gltf.ts";
import { compositeGlb, fixtureDist, propGlb } from "./fixture.ts";

const root = join(import.meta.dirname, "..");
const budget = loadBudget();

test("fixture manifest is within budget", async () => {
  const dir = await fixtureDist();
  try {
    const m = await buildManifest(dir);
    assert.deepEqual(checkBudget(m, budget, await readSignPx(dir, m), await readPropBounds(dir, m)), []);
  } finally {
    rmSync(dir, { recursive: true });
  }
});

test("budget size tolerance and floor tolerance are sourced numbers; bench size is the overall box", () => {
  assert.equal(budget.size_tolerance, 0.25);
  assert.equal(budget.floor_tolerance_m, 0.001);
  assert.deepEqual(budget.props.bench?.size, [1.8, 0.85, 0.5]);
});

test("tripo prop LOD0: uniform-scale ratio check, scale applied, base on the floor, centred", async () => {
  const dir = await fixtureDist();
  try {
    const m = await buildManifest(dir);
    assert.equal(m.assets.find((a) => a.id === "bench")?.provenance.generator, "tripo3d");
    const bounds = async () => readPropBounds(dir, m);
    // Raw Tripo bench as committed before orientation: 0.61 x 0.85 x 1.80, centred on the origin.
    const doc = await createIO();
    const shifted = await doc.readBinary(await propGlb([0.61, 0.85, 1.8]));
    shifted.getRoot().listNodes()[0]?.setTranslation([0, -0.425, 0]);
    writeFileSync(join(dir, "props/bench.lod0.glb"), await doc.writeBinary(shifted));
    const breaches = checkBudget(m, budget, [], await bounds());
    assert.equal(breaches.length, 3, breaches.join("\n"));
    assert.match(breaches[0] ?? "", /^prop bench: longest side runs along Z/);
    assert.match(breaches[1] ?? "", /^prop bench: Z 1\.800 m after uniform scale 1\.0000 is 3\.600 x budget 0\.5 m/);
    assert.equal(breaches[2], "prop bench: min y -0.425 m, base must be on the floor (y = 0 ±0.001 m)");
    writeFileSync(join(dir, "props/bench.lod0.glb"), await propGlb([1.8, 0.85, 0.61]));
    assert.deepEqual(checkBudget(m, budget, [], await bounds()), [], "0.61 deep is within ±25% of 0.5 after uniform scale 1");
    writeFileSync(join(dir, "props/bench.lod0.glb"), await propGlb([1.8, 0.85, 0.7]));
    assert.deepEqual(checkBudget(m, budget, [], await bounds()), ["prop bench: Z 0.700 m after uniform scale 1.0000 is 1.400 x budget 0.5 m (±25%)"]);
    writeFileSync(join(dir, "props/bench.lod0.glb"), await propGlb([3.6, 1.7, 1.0]));
    assert.deepEqual(checkBudget(m, budget, [], await bounds()), ["prop bench: longest side 3.6000 m is not scaled to the budget's 1.8 m (±0.5%); run make optimize"]);
    const off = await doc.readBinary(await propGlb([1.8, 0.85, 0.5]));
    off.getRoot().listNodes()[0]?.setTranslation([0.1, 0, 0]);
    writeFileSync(join(dir, "props/bench.lod0.glb"), await doc.writeBinary(off));
    assert.deepEqual(checkBudget(m, budget, [], await bounds()), ["prop bench: not centred on X/Z (centre 0.100, 0.000 m)"]);
  } finally {
    rmSync(dir, { recursive: true });
  }
});

test("tripo longest side: relative scale_tolerance (0.5%), so a 20 m prop drifting ~5 mm passes and 2% fails", () => {
  assert.equal(budget.scale_tolerance, 0.005);
  const m = { assets: [], splash: { path: "splash-light.lottie", bytes: 1, dark: { path: "splash-dark.lottie", bytes: 1 } } } as unknown as Manifest;
  const at = (x: number) => [{ id: "ratangga-head", generator: "tripo3d" as const, min: [-x / 2, 0, -1.5] as [number, number, number], max: [x / 2, 3.7, 1.5] as [number, number, number] }];
  assert.deepEqual(checkBudget(m, budget, [], at(20.005)), [], "5 mm over 20 m (simplify + quantization) is not a breach");
  assert.deepEqual(checkBudget(m, budget, [], at(19.995)), []);
  assert.deepEqual(checkBudget(m, budget, [], at(20.4)), ["prop ratangga-head: longest side 20.4000 m is not scaled to the budget's 20 m (±0.5%); run make optimize"]);
});

test("every budget size has an unambiguous longest side (uniform fit picks the budget's longest axis)", () => {
  for (const [id, p] of Object.entries(budget.props)) {
    const s = [...(p.size ?? [])].sort((a, b) => b - a);
    assert.ok(s[0]! > (1 + budget.size_tolerance) * s[1]!, `${id}: ${p.size?.join(" x ")}`);
  }
});

test("CLI exits 1 on a wrong-proportion Tripo prop", async () => {
  const dir = await fixtureDist();
  try {
    writeFileSync(join(dir, "props/bench.lod0.glb"), await propGlb([1.8, 0.85, 0.7]));
    await writeManifest(dir);
    const r = spawnSync("node", [join(root, "scripts/budget.ts"), dir], { encoding: "utf8", cwd: root });
    assert.equal(r.status, 1);
    assert.match(r.stderr, /BREACH: prop bench: Z 0\.700 m after uniform scale 1\.0000 is 1\.400 x budget 0\.5 m/);
  } finally {
    rmSync(dir, { recursive: true });
  }
});

test("scripted prop LOD0 must match the budget size exactly (±1 mm per axis)", async () => {
  assert.equal(budget.scripted_size_tolerance_m, 0.001);
  const dir = await fixtureDist();
  try {
    const m = await buildManifest(dir);
    assert.equal(m.assets.find((a) => a.id === "sign-frame")?.provenance.generator, "blender-script");
    assert.deepEqual(checkBudget(m, budget, [], await readPropBounds(dir, m)), []);
    writeFileSync(join(dir, "props/sign-frame.lod0.glb"), await propGlb([2.0, 0.6009, 0.06]));
    assert.deepEqual(checkBudget(m, budget, [], await readPropBounds(dir, m)), [], "0.9 mm is within 1 mm");
    writeFileSync(join(dir, "props/sign-frame.lod0.glb"), await propGlb([2.0, 0.62, 0.06]));
    assert.deepEqual(checkBudget(m, budget, [], await readPropBounds(dir, m)), ["prop sign-frame: Y extent 0.6200 m vs budget 0.6 m (scripted, ±0.001 m)"]);
  } finally {
    rmSync(dir, { recursive: true });
  }
});

test("scripted prop LOD1/LOD2 must keep the budget size within scripted_lod_tolerance_m (review I-4)", async () => {
  assert.equal(budget.scripted_lod_tolerance_m, 0.005);
  const dir = await fixtureDist();
  try {
    const m = await buildManifest(dir);
    assert.deepEqual(checkBudget(m, budget, [], await readPropBounds(dir, m)), []);
    writeFileSync(join(dir, "props/escalator.lod1.glb"), await propGlb([17.5, 8.996, 1.6]));
    assert.deepEqual(checkBudget(m, budget, [], await readPropBounds(dir, m)), [], "4 mm is within 5 mm on LOD1");
    writeFileSync(join(dir, "props/escalator.lod2.glb"), await propGlb([17.5, 8.92, 1.6]));
    assert.deepEqual(checkBudget(m, budget, [], await readPropBounds(dir, m)), ["prop escalator LOD2: Y extent 8.9200 m vs budget 9 m (scripted LOD, ±0.005 m)"]);
    writeFileSync(join(dir, "props/bench.lod2.glb"), await propGlb([1.0, 0.85, 0.5]));
    assert.equal(checkBudget(m, budget, [], await readPropBounds(dir, m)).length, 1, "LOD1/LOD2 of non-scripted props are not size-checked");
  } finally {
    rmSync(dir, { recursive: true });
  }
});

test("placeholder prop LOD0 keeps the ±25% per-axis check (no scaling)", async () => {
  const dir = await fixtureDist();
  try {
    const m = await buildManifest(dir);
    const bench = m.assets.find((a) => a.id === "bench")!;
    bench.provenance = { generator: "placeholder", script: "scripts/blender/placeholders.py", references: [] };
    writeFileSync(join(dir, "props/bench.lod0.glb"), await propGlb([3.6, 1.7, 1.0]));
    assert.deepEqual(checkBudget(m, budget, [], await readPropBounds(dir, m)), [
      "prop bench: X extent 3.600 m vs budget 1.8 m (±25%)",
      "prop bench: Y extent 1.700 m vs budget 0.85 m (±25%)",
      "prop bench: Z extent 1.000 m vs budget 0.5 m (±25%)",
    ]);
  } finally {
    rmSync(dir, { recursive: true });
  }
});

test("composite ratangga-head: length ±scale_tolerance, cross-section ±nose_fit_tolerance_m, body exact, nose face budget", async () => {
  assert.equal(budget.nose_fit_tolerance_m, 0.05);
  assert.deepEqual(budget.parts?.["ratangga-head-nose"], { faces: 20000, size: [1.5, 3.7, 3.0] });
  const dir = await fixtureDist();
  try {
    const m = await buildManifest(dir);
    assert.equal(m.assets.find((a) => a.id === "ratangga-head")?.provenance.generator, "composite");
    const check = async () => checkBudget(m, budget, [], await readPropBounds(dir, m));
    assert.deepEqual(await check(), []);
    const lod0 = join(dir, "props/ratangga-head.lod0.glb");
    const car = async (len: number, nose: number[], level = 0) => writeFileSync(join(dir, `props/ratangga-head.lod${level}.glb`), await compositeGlb("ratangga-head", [len, 3.7, 3.0], nose));
    await car(20.08, [1.58, 3.74, 3.04]);
    assert.deepEqual(await check(), [], "nose 80 mm long and 40 mm over the cross-section: within tolerance, body still 18.5 m");
    await car(20.3, [1.8, 3.8, 3.0]);
    assert.deepEqual(await check(), [
      "prop ratangga-head: X extent 20.3000 m vs budget 20 m (composite, ±0.5%)",
      "prop ratangga-head: Y extent 3.8000 m vs budget 3.7 m (composite, ±0.05 m)",
    ]);
    await car(20.05, [1.5, 3.7, 3.0]);
    assert.deepEqual(await check(), ["prop ratangga-head body: X extent 18.5500 m vs 18.5 m (scripted, ±0.001 m)"]);
    await car(20, [1.5, 3.7, 3.0]);
    await car(19.8, [1.3, 3.7, 3.0], 2);
    assert.deepEqual(await check(), ["prop ratangga-head LOD2: X extent 19.8000 m vs budget 20 m (composite, ±0.5%)"]);
    await car(20, [1.5, 3.7, 3.0], 2);
    await writeFileSync(join(dir, "props/ratangga-head.lod1.glb"), await compositeGlb("ratangga-head", [19.99, 3.7, 3.0], [1.5, 3.7, 3.0]));
    assert.deepEqual(await check(), ["prop ratangga-head LOD1 body: X extent 18.4900 m vs 18.5 m (scripted LOD, ±0.005 m)"], "body on LOD1/LOD2 within scripted_lod_tolerance_m (review M-4)");
    await car(20, [1.5, 3.7, 3.0], 1);
    const tight = { ...budget, parts: { "ratangga-head-nose": { faces: 1, size: [1.5, 3.7, 3.0] as [number, number, number] } } };
    assert.deepEqual(checkBudget(m, tight, [], await readPropBounds(dir, m)), ["prop ratangga-head nose: 2 triangles > 1 (parts.ratangga-head-nose)"]);
  } finally {
    rmSync(dir, { recursive: true });
  }
});

test("prop configs without orientation are breaches naming the prop", () => {
  assert.deepEqual(checkPropConfigs(root, Object.keys(budget.props)), []);
  const base = mkdtempSync(join(tmpdir(), "budget-orient-"));
  try {
    mkdirSync(join(base, "props"));
    mkdirSync(join(base, "config"));
    writeFileSync(join(base, "config/budget.yaml"), readFileSync(join(root, "config/budget.yaml")));
    const cfg = parse(readFileSync(join(root, "props/bench.yaml"), "utf8")) as Record<string, unknown>;
    delete cfg.orientation;
    writeFileSync(join(base, "props/bench.yaml"), stringify(cfg));
    const issues = checkPropConfigs(base, ["bench"]);
    assert.equal(issues.length, 1);
    assert.match(issues[0] ?? "", /^props\/bench\.yaml: orientation missing/);
  } finally {
    rmSync(base, { recursive: true });
  }
});

test("prop over face budget names the prop", async () => {
  const dir = await fixtureDist();
  try {
    const m = await buildManifest(dir);
    const bench = m.assets.find((a) => a.id === "bench") as Manifest["assets"][number];
    (bench.lods[0] as { triangles: number }).triangles = 2001;
    assert.deepEqual(checkBudget(m, budget), ["prop bench: 2001 triangles > 2000"]);
  } finally {
    rmSync(dir, { recursive: true });
  }
});

test("sign at 200 px/m is a breach", () => {
  const m = { assets: [], splash: { path: "splash-light.lottie", bytes: 1, dark: { path: "splash-dark.lottie", bytes: 1 } } } as unknown as Manifest;
  assert.deepEqual(checkBudget(m, budget, [{ id: "SIGN-x", pxPerMetre: 200 }]), ["sign SIGN-x: 200 px/m < 256"]);
});

test("splash over 300,000 bytes is a breach", () => {
  const m = { assets: [], splash: { path: "splash-light.lottie", bytes: 300_000 + 1, dark: { path: "splash-dark.lottie", bytes: 300_000 + 1 } } } as unknown as Manifest;
  assert.deepEqual(checkBudget(m, budget), ["splash splash-light.lottie 300001 bytes > 300000", "splash splash-dark.lottie 300001 bytes > 300000"]);
});

test("41 MB asset breaches payload and CLI exits 1", async () => {
  const dir = await fixtureDist();
  try {
    const m = await buildManifest(dir);
    const others = m.assets.slice(1).flatMap((a) => a.lods).reduce((s, l) => s + l.bytes, 0) + m.splash.bytes + m.splash.dark.bytes;
    (m.assets[0] as Manifest["assets"][number]).lods[0]!.bytes = 41_000_000 - others;
    truncateSync(join(dir, "shell.glb"), 41_000_000 - others);
    m.payloadBytes = 41_000_000;
    const manifest = m;
    assert.ok(checkBudget(manifest, budget).includes("payload 41000000 > 40000000"));
    writeFileSync(join(dir, "manifest.json"), JSON.stringify(manifest));
    const r = spawnSync("node", [join(root, "scripts/budget.ts"), dir], { encoding: "utf8", cwd: root });
    assert.equal(r.status, 1);
    assert.match(r.stderr, /BREACH: payload 41000000 > 40000000/);
  } finally {
    rmSync(dir, { recursive: true });
  }
});

test("CLI fails loudly without a manifest", () => {
  const dir = mkdtempSync(join(tmpdir(), "nodir-"));
  try {
    const r = spawnSync("node", [join(root, "scripts/budget.ts"), dir], { encoding: "utf8", cwd: root });
    assert.equal(r.status, 1, "missing manifest fails loudly");
  } finally {
    rmSync(dir, { recursive: true });
  }
});

test("readSignPx measures the shipped texture width over widthM", async () => {
  const dir = await fixtureDist(600);
  try {
    const m = await buildManifest(dir);
    assert.deepEqual(await readSignPx(dir, m), [{ id: "SIGN-a", pxPerMetre: 300 }]);
  } finally {
    rmSync(dir, { recursive: true });
  }
});

test("texture narrower than declared is a breach, CLI exits 1", async () => {
  const dir = await fixtureDist(400);
  try {
    const m = await writeManifest(dir);
    assert.deepEqual(checkBudget(m, budget, await readSignPx(dir, m)), ["sign SIGN-a: 200 px/m < 256"]);
    const r = spawnSync("node", [join(root, "scripts/budget.ts"), dir], { encoding: "utf8", cwd: root });
    assert.equal(r.status, 1);
    assert.match(r.stderr, /BREACH: sign SIGN-a: 200 px\/m < 256/);
  } finally {
    rmSync(dir, { recursive: true });
  }
});

test("signage with no signs is an error, not a silent pass", async () => {
  const dir = await fixtureDist();
  try {
    const m = await buildManifest(dir);
    const sign = m.assets.find((a) => a.kind === "signage") as Manifest["assets"][number];
    writeFileSync(join(dir, (sign.lods[0] as { path: string }).path), await (await import("./fixture.ts")).emptyGlb());
    await assert.rejects(readSignPx(dir, m), /no SIGN-\* nodes/);
  } finally {
    rmSync(dir, { recursive: true });
  }
});

test("loadBudget fails loudly when a required number is missing", () => {
  const dir = mkdtempSync(join(tmpdir(), "budget-"));
  try {
    mkdirSync(join(dir, "config"));
    writeFileSync(join(dir, "config/budget.yaml"), "payload_bytes:\n  value: 1\n  assumption: x\nprops: {}\n");
    assert.throws(() => loadBudget(dir), /splash_bytes|sign_px_per_m/);
  } finally {
    rmSync(dir, { recursive: true });
  }
});

test("LOD1 above lod1_warn_ratio x LOD0 (LOD0 > 500) is a warning naming the prop, not a breach; CLI exits 0", async () => {
  assert.equal(budget.lod1_warn_ratio, 0.9);
  const dir = await fixtureDist();
  try {
    const m = await writeManifest(dir);
    assert.deepEqual(lodWarnings(m, budget), []);
    const bench = m.assets.find((a) => a.id === "bench") as Manifest["assets"][number];
    const set = (tris: number[]) => tris.forEach((t, i) => ((bench.lods[i] as { triangles: number }).triangles = t));
    set([1999, 1721, 390]);
    assert.deepEqual(lodWarnings(m, budget), [], "0.86 is below 0.9");
    set([1999, 1900, 390]);
    assert.deepEqual(lodWarnings(m, budget), ["prop bench: LOD1 1900 triangles > 0.9 x LOD0 1999 (LOD1 saves little; standard simplification stalled)"]);
    set([400, 400, 400]);
    assert.deepEqual(lodWarnings(m, budget), [], "LOD0 <= 500 never warns");
    set([1999, 1999, 390]);
    writeFileSync(join(dir, "manifest.json"), JSON.stringify(m));
    const r = spawnSync("node", [join(root, "scripts/budget.ts"), dir], { encoding: "utf8", cwd: root });
    assert.equal(r.status, 0, r.stderr);
    assert.match(r.stdout, /WARNING: prop bench: LOD1 1999 triangles > 0\.9 x LOD0 1999/);
    assert.match(r.stdout, /OK: within budget/);
  } finally {
    rmSync(dir, { recursive: true });
  }
});
