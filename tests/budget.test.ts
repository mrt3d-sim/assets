import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync, truncateSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { checkBudget, loadBudget, readSignPx } from "../scripts/budget.ts";
import { type Manifest, buildManifest, writeManifest } from "../scripts/manifest.ts";
import { fixtureDist } from "./fixture.ts";

const root = join(import.meta.dirname, "..");
const budget = loadBudget();

test("fixture manifest is within budget", async () => {
  const dir = await fixtureDist();
  try {
    const m = await buildManifest(dir);
    assert.deepEqual(checkBudget(m, budget, await readSignPx(dir, m)), []);
  } finally {
    rmSync(dir, { recursive: true });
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
  const m = { assets: [], splash: { bytes: 1 } } as unknown as Manifest;
  assert.deepEqual(checkBudget(m, budget, [{ id: "SIGN-x", pxPerMetre: 200 }]), ["sign SIGN-x: 200 px/m < 256"]);
});

test("splash over 300,000 bytes is a breach", () => {
  const m = { assets: [], splash: { bytes: 300_000 + 1 } } as unknown as Manifest;
  assert.equal(checkBudget(m, budget).length, 1);
});

test("41 MB asset breaches payload and CLI exits 1", async () => {
  const dir = await fixtureDist();
  try {
    const m = await buildManifest(dir);
    const others = m.assets.slice(1).flatMap((a) => a.lods).reduce((s, l) => s + l.bytes, 0) + m.splash.bytes;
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
