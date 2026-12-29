// Review I-2: the Tripo3D nose path end to end, without Blender or network. A synthetic textured raw nose
// (rawFront -x, twice the module size, off-centre) in a temp base's raw/props, a synthetic body part, then
// composeAll -> optimizeAsset (KTX2, meshopt) -> buildManifest + schema -> make-budget checks.
import assert from "node:assert/strict";
import { cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { Document, type Node } from "@gltf-transform/core";
import sharp from "sharp";
import { checkBudget, checkPropConfigs, loadBudget, readPropBounds, readSignPx } from "../scripts/budget.ts";
import { composeAll } from "../scripts/compose.ts";
import { createIO, readGlb } from "../scripts/lib/gltf.ts";
import { noseSource } from "../scripts/lib/scripted.ts";
import { type Manifest, validateManifest, writeManifest } from "../scripts/manifest.ts";
import { optimizeAsset } from "../scripts/optimize.ts";
import { fixtureDist } from "./fixture.ts";
import { prismNode, ring } from "./ratangga-fixture.ts";

const root = join(import.meta.dirname, "..");
const PAGE = "https://commons.wikimedia.org/wiki/File:Jakarta_MRT_front_of_the_train.jpg";

async function writeDoc(path: string, build: (doc: Document) => Node): Promise<void> {
  const doc = new Document();
  doc.createBuffer();
  doc.createScene().addChild(build(doc));
  mkdirSync(join(path, ".."), { recursive: true });
  writeFileSync(path, await (await createIO()).writeBinary(doc));
}

// Tripo-like raw nose: the car's cross-section as a 1.5 m module, mapped to the raw frame of rawFront -x (tip along
// raw +Z, right-hand side raw -X), scaled 2x and offset, on a tripo_node root, with a blue / silver base-colour map.
async function rawNose(path: string): Promise<void> {
  const tex = await sharp({ create: { width: 8, height: 8, channels: 4, background: { r: 60, g: 120, b: 200, alpha: 1 } } }).png().toBuffer();
  await writeDoc(path, (doc) => {
    const mesh = prismNode(doc, "tripo_mesh", ring(), -0.75, 0.75, new Uint8Array(tex));
    const pos = mesh.getMesh()!.listPrimitives()[0]!.getAttribute("POSITION")!;
    const v = [0, 0, 0];
    for (let i = 0; i < pos.getCount(); i++) {
      pos.getElement(i, v);
      pos.setElement(i, [-v[2]! * 2 + 0.3, v[1]! * 2 - 0.2, v[0]! * 2 + 5]);
    }
    return doc.createNode("tripo_node_synthetic").addChild(mesh);
  });
}

const STUDIO_PROPS = ["tvm", "crowd-office", "crowd-hijab", "crowd-student", "crowd-elder", "waste-bin", "planter", "service-booth", "extinguisher-cabinet", "crowd-casual", "crowd-woman-casual", "crowd-wheelchair"];

function base(): string {
  const b = mkdtempSync(join(tmpdir(), "tripo-nose-"));
  for (const d of ["config", "params", "props", "raw/props"]) mkdirSync(join(b, d), { recursive: true });
  for (const f of ["config/budget.yaml", "config/optimize.yaml", "config/toolchain.yaml", "params/props.yaml", "params/vehicles.yaml", "params/shell.yaml", "params/signage.yaml", "props/ratangga-head-nose.yaml", "props/bench.yaml", ...STUDIO_PROPS.map((id) => `props/${id}.yaml`)]) cpSync(join(root, f), join(b, f));
  const params = join(b, "params/props.yaml");
  writeFileSync(params, readFileSync(params, "utf8").replace("      value: scripted\n      assumption: \"owner rejected", "      value: tripo\n      assumption: \"owner rejected"));
  const cfg = join(b, "props/ratangga-head-nose.yaml");
  writeFileSync(cfg, readFileSync(cfg, "utf8").replace('rawFront: "-z"', 'rawFront: "-x"'));
  const task = { taskId: "nose-1", prop: "ratangga-head-nose", type: "image_to_model", model: "v3.1-20260211", textureModel: "v3.5-20260815", configHash: "0f2975b52cd3fbc1fc36e88e0c83b3f75a05411ffb8723f6e25b6d65d2c401c2", status: "success", estimate: 50, credits: 50, date: "2026-11-21" };
  writeFileSync(join(b, "raw/props/ledger.json"), JSON.stringify({ capCredits: 1800, tasks: [task] }));
  return b;
}

test("Tripo3D nose end to end: compose, repaint, optimize (KTX2), budget, schema-valid manifest with a tripo3d nose part", { timeout: 300_000 }, async () => {
  const b = base();
  const dir = mkdtempSync(join(tmpdir(), "tripo-scripted-"));
  const dist = await fixtureDist();
  try {
    assert.ok(!existsSync(join(root, "raw/props/ratangga-head-nose.glb")), "the repo has no raw nose (the test uses its own temp base)");
    await writeDoc(join(dir, "parts/ratangga-head-body.glb"), (doc) => doc.createNode("ratangga-head-body").addChild(prismNode(doc, "ratangga-head-body-shell", ring(), -10, 8.5)));
    await rawNose(join(b, "raw/props/ratangga-head-nose.glb"));
    assert.equal(noseSource(b, "ratangga-head"), "tripo");

    await composeAll(b, dir);
    const composed = await readGlb(join(dir, "ratangga-head.glb"));
    const nose = composed.getRoot().listNodes().find((n) => n.getName() === "ratangga-head-nose");
    const x = nose?.getExtras() as { noseSource: string; uniformScale: number; residualMm: Record<string, number> };
    assert.equal(x.noseSource, "tripo");
    assert.equal(x.uniformScale, 0.5);
    assert.deepEqual(x.residualMm, { width: 0, height: 0, crown: 0, roof: 0 });

    // optimize LOD0 as buildAll does for a scripted / composite id: no orientation, no refit, no Permissive. The
    // synthetic single-primitive prism is too crude for the LOD1/LOD2 ratio steps (its crown simplifies away), so the
    // LOD0 output stands in for them; the real body's LODs are covered by make all / make budget.
    const log = JSON.parse(readFileSync(join(dist, "simplify.json"), "utf8")) as Record<string, unknown>;
    const row = await optimizeAsset(join(dir, "ratangga-head.glb"), join(dist, "props/ratangga-head.lod0.glb"), "prop", 0, { scripted: true });
    for (const lod of [0, 1, 2]) {
      const path = `props/ratangga-head.lod${lod}.glb`;
      if (lod > 0) cpSync(join(dist, "props/ratangga-head.lod0.glb"), join(dist, path));
      log[path] = lod === 0 ? row.simplifier : { mode: "none", error: null, target: null, reached: null };
    }
    writeFileSync(join(dist, "simplify.json"), JSON.stringify(log));
    writeFileSync(join(dist, "scale.json"), "{}");
    const lod0 = await readGlb(join(dist, "props/ratangga-head.lod0.glb"));
    assert.deepEqual(lod0.getRoot().listTextures().map((t) => t.getMimeType()), ["image/ktx2"], "repainted nose map encoded as KTX2");

    const m = (await writeManifest(dist, b)) as Manifest;
    assert.deepEqual(validateManifest(JSON.parse(readFileSync(join(dist, "manifest.json"), "utf8"))), []);
    const head = m.assets.find((a) => a.id === "ratangga-head")!;
    assert.equal(head.provenance.generator, "composite");
    assert.equal(head.uniformScale, undefined);
    assert.equal(head.provenance.parts?.body?.generator, "blender-script");
    const part = head.provenance.parts?.nose;
    assert.equal(part?.generator, "tripo3d");
    assert.equal(part?.uniformScale, 0.5);
    assert.deepEqual(part?.tripo, {
      taskIds: ["nose-1"],
      model: "v3.1-20260211",
      textureModel: "v3.5-20260815",
      configHash: "0f2975b52cd3fbc1fc36e88e0c83b3f75a05411ffb8723f6e25b6d65d2c401c2",
      creditsUsed: 50,
      attribution: [{ url: "https://upload.wikimedia.org/wikipedia/commons/e/eb/Jakarta_MRT_front_of_the_train.jpg", page: PAGE, license: "CC BY 4.0", author: "VulcanSphere", modification: "cropped" }],
    });
    assert.ok(head.provenance.references.includes(PAGE) && head.provenance.references.includes("https://developers.tripo3d.ai"));

    const budget = loadBudget(b);
    assert.deepEqual(checkPropConfigs(b, Object.keys(budget.props)), []);
    assert.deepEqual(checkBudget(m, budget, await readSignPx(dist, m), await readPropBounds(dist, m)), []);
  } finally {
    for (const d of [b, dir, dist]) rmSync(d, { recursive: true, force: true });
  }
});

test("noseSource: an LFS pointer instead of the raw nose glb fails with a clear message (review M-5)", () => {
  const b = base();
  try {
    writeFileSync(join(b, "raw/props/ratangga-head-nose.glb"), "version https://git-lfs.github.com/spec/v1\n");
    assert.throws(() => noseSource(b, "ratangga-head"), /raw\/props\/ratangga-head-nose\.glb is not a GLB \(Git LFS pointer\? run git lfs pull\)/);
  } finally {
    rmSync(b, { recursive: true, force: true });
  }
});
