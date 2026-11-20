import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { type Manifest, buildManifest, checkFiles, propProvenance, validateManifest, writeManifest } from "../scripts/manifest.ts";
import { loadSourced } from "../scripts/lib/sourced.ts";
import { fixtureDist } from "./fixture.ts";

const root = join(import.meta.dirname, "..");
const PROPS = Object.keys((loadSourced(join(root, "config/budget.yaml")).plain as { props: object }).props);

test("fixture manifest validates, paths exist, bytes match", async () => {
  const dir = await fixtureDist();
  try {
    const m = await writeManifest(dir);
    assert.deepEqual(validateManifest(JSON.parse(readFileSync(join(dir, "manifest.json"), "utf8"))), []);
    assert.deepEqual(checkFiles(dir, m), []);
    assert.deepEqual(m.assets[0]?.nodes, ["ESC-C1", "GATE-1", "SHELL-floor"]);
    const signs = m.assets.find((a) => a.kind === "signage")?.nodes ?? [];
    assert.ok(signs.length > 0 && signs.every((n) => n.startsWith("SIGN-")));
    assert.deepEqual(signs, [...signs].sort());
    for (const e of ["EXT_meshopt_compression", "KHR_texture_basisu", "EXT_mesh_gpu_instancing"]) {
      assert.ok(m.requiredExtensions.includes(e), e);
    }
    assert.equal(statSync(join(dir, "shell.glb")).size, m.assets[0]?.lods[0]?.bytes);
    assert.equal(m.splash.reducedMotionFrame, 72);
    assert.deepEqual(m.splash.markers.map((x) => x.name), ["intro", "loop", "outro"]);
  } finally {
    rmSync(dir, { recursive: true });
  }
});

test("manifest is deterministic apart from generatedBy", async () => {
  const dir = await fixtureDist();
  try {
    const a = await buildManifest(dir);
    const b = await buildManifest(dir);
    assert.equal(JSON.stringify(a), JSON.stringify(b));
    assert.ok(!JSON.stringify(a).match(/\d{4}-\d{2}-\d{2}T/), "no timestamps");
  } finally {
    rmSync(dir, { recursive: true });
  }
});

test("missing raw prop gives placeholder provenance", () => {
  const p = propProvenance(root, "bench");
  assert.equal(p.generator, "placeholder");
  assert.equal(p.script, "scripts/blender/placeholders.py");
});

test("raw prop without ledger entry is an error", () => {
  const base = mkdtempSync(join(tmpdir(), "base-"));
  try {
    mkdirSync(join(base, "raw/props"), { recursive: true });
    writeFileSync(join(base, "raw/props/bench.glb"), "x");
    assert.throws(() => propProvenance(base, "bench"), /ledger/);
    writeFileSync(join(base, "raw/props/ledger.json"), JSON.stringify({ capCredits: 1800, tasks: [] }));
    assert.throws(() => propProvenance(base, "bench"), /no successful task/);
    writeFileSync(
      join(base, "raw/props/ledger.json"),
      JSON.stringify({
        capCredits: 1800,
        tasks: [
          { taskId: "t0", prop: "bench", type: "text_to_model", model: "m", textureModel: "tm", configHash: "h0", status: "failed", apiStatus: "failed", estimate: 30, credits: 0 },
          { taskId: "x1", prop: "escalator", type: "text_to_model", model: "m", textureModel: "tm", configHash: "e", status: "success", estimate: 30, credits: 30 },
          { taskId: "t1", prop: "bench", type: "text_to_model", model: "m", textureModel: "tm", configHash: "h", status: "success", estimate: 30, credits: 30 },
        ],
      }),
    );
    const p = propProvenance(base, "bench");
    assert.equal(p.generator, "tripo3d");
    assert.deepEqual(p.tripo, { taskIds: ["t0", "t1"], model: "m", textureModel: "tm", configHash: "h", creditsUsed: 30 });
  } finally {
    rmSync(base, { recursive: true });
  }
});

async function good(): Promise<Manifest> {
  const dir = await fixtureDist();
  try {
    return await buildManifest(dir);
  } finally {
    rmSync(dir, { recursive: true });
  }
}

test("schema rejects missing provenance", async () => {
  const m = await good();
  delete (m.assets[0] as Partial<Manifest["assets"][number]>).provenance;
  assert.ok(validateManifest(m).length > 0);
});

test("schema rejects empty references for non-placeholder, allows for placeholder", async () => {
  const m = await good();
  assert.deepEqual(validateManifest(m), []);
  (m.assets[0] as Manifest["assets"][number]).provenance.references = [];
  assert.ok(validateManifest(m).length > 0);
  const prop = m.assets.find((a) => a.kind === "prop") as Manifest["assets"][number];
  assert.equal(prop.provenance.generator, "placeholder");
  assert.equal(prop.provenance.references.length, 0);
});

test("schema requires tripo block for tripo3d", async () => {
  const m = await good();
  (m.assets[2] as Manifest["assets"][number]).provenance = { generator: "tripo3d", script: "s", references: ["https://developers.tripo3d.ai"] };
  assert.ok(validateManifest(m).length > 0);
});

test("checkFiles flags missing and wrong-size files", async () => {
  const dir = await fixtureDist();
  try {
    const m = await buildManifest(dir);
    writeFileSync(join(dir, "shell.glb"), "short");
    rmSync(join(dir, "signage.glb"));
    const issues = checkFiles(dir, m);
    assert.ok(issues.some((i) => i.includes("shell.glb")));
    assert.ok(issues.some((i) => i.includes("missing file signage.glb")));
  } finally {
    rmSync(dir, { recursive: true });
  }
});

test("current dist manifest validates when dist is built", { skip: !existsSync(join(root, "dist/manifest.json")) }, async () => {
  const m = JSON.parse(readFileSync(join(root, "dist/manifest.json"), "utf8")) as Manifest;
  assert.deepEqual(validateManifest(m), []);
  assert.deepEqual(checkFiles(join(root, "dist"), m), []);
});

test("generatedBy.gltfTransform is the resolved version", async () => {
  const dir = await fixtureDist();
  try {
    const m = await buildManifest(dir);
    assert.match(m.generatedBy.gltfTransform, /^\d+\.\d+\.\d+/);
  } finally {
    rmSync(dir, { recursive: true });
  }
});
