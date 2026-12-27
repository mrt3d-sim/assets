import assert from "node:assert/strict";
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { type Manifest, buildManifest, checkFiles, propProvenance, validateManifest, writeManifest } from "../scripts/manifest.ts";
import { loadSourced } from "../scripts/lib/sourced.ts";
import { compositeGlb, fixtureDist } from "./fixture.ts";

const root = join(import.meta.dirname, "..");
const PROPS = Object.keys((loadSourced(join(root, "config/budget.yaml")).plain as { props: object }).props);

test("fixture manifest validates, paths exist, bytes match", async () => {
  const dir = await fixtureDist();
  try {
    const m = await writeManifest(dir);
    assert.deepEqual(validateManifest(JSON.parse(readFileSync(join(dir, "manifest.json"), "utf8"))), []);
    assert.deepEqual(checkFiles(dir, m), []);
    assert.deepEqual(m.assets[0]?.nodes, ["ENT-A", "ESC-C1", "GATE-1", "LFT-3", "SHELL-floor"]);
    const signs = m.assets.find((a) => a.kind === "signage")?.nodes ?? [];
    assert.ok(signs.length > 0 && signs.every((n) => n.startsWith("SIGN-")));
    assert.deepEqual(signs, [...signs].sort());
    for (const e of ["EXT_meshopt_compression", "KHR_texture_basisu", "EXT_mesh_gpu_instancing"]) {
      assert.ok(m.requiredExtensions.includes(e), e);
    }
    assert.equal(statSync(join(dir, "shell.glb")).size, m.assets[0]?.lods[0]?.bytes);
    assert.equal(m.splash.reducedMotionFrame, 72);
    assert.deepEqual([m.splash.path, m.splash.dark.path], ["splash-light.lottie", "splash-dark.lottie"]);
    assert.deepEqual(m.splash.markers.map((x) => x.name), ["intro", "loop", "outro"]);
  } finally {
    rmSync(dir, { recursive: true });
  }
});

test("every LOD records its own simplifier step from simplify.json", async () => {
  const dir = await fixtureDist();
  try {
    const logPath = join(dir, "simplify.json");
    const log = JSON.parse(readFileSync(logPath, "utf8")) as Record<string, unknown>;
    log["props/bench.lod1.glb"] = { mode: "none", error: null, target: 999, reached: 1999 };
    log["props/bench.lod2.glb"] = { mode: "permissive", error: 0.01, target: 399, reached: 390 };
    writeFileSync(logPath, JSON.stringify(log));
    const m = await writeManifest(dir);
    const bench = m.assets.find((a) => a.id === "bench");
    assert.deepEqual(bench?.lods.map((l) => l.simplifier), [
      { mode: "none", error: null, target: null, reached: null },
      { mode: "none", error: null, target: 999, reached: 1999 },
      { mode: "permissive", error: 0.01, target: 399, reached: 390 },
    ]);
    const bad = JSON.parse(readFileSync(join(dir, "manifest.json"), "utf8")) as Manifest;
    const lod0 = bad.assets[0]?.lods[0] as { simplifier?: unknown };
    lod0.simplifier = { mode: "aggressive", error: 1, target: 1, reached: 1 };
    assert.ok(validateManifest(bad).length > 0, "unknown mode rejected");
    lod0.simplifier = { mode: "standard", error: 0.01 };
    assert.ok(validateManifest(bad).some((e) => /target|reached/.test(e)), "target and reached required");
    delete lod0.simplifier;
    assert.ok(validateManifest(bad).some((e) => /simplifier/.test(e)), "simplifier required");

    delete log["props/bench.lod2.glb"];
    writeFileSync(logPath, JSON.stringify(log));
    await assert.rejects(buildManifest(dir), /simplify\.json has no record for props\/bench\.lod2\.glb/);
    rmSync(logPath);
    await assert.rejects(buildManifest(dir), /simplify\.json.*make optimize/);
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
  const base = mkdtempSync(join(tmpdir(), "base-"));
  try {
    const p = propProvenance(base, "bench");
    assert.equal(p.generator, "placeholder");
    assert.equal(p.script, "scripts/blender/placeholders.py");
  } finally {
    rmSync(base, { recursive: true });
  }
});

test("scripted props: blender-script provenance with their own sources from params/props.yaml, no tripo block despite a ledger task", () => {
  const ledger = JSON.parse(readFileSync(join(root, "raw/props/ledger.json"), "utf8")) as { tasks: { prop: string; taskId: string }[] };
  assert.ok(ledger.tasks.some((t) => t.prop === "sign-frame" && t.taskId === "b530c350-67c2-4848-9cde-fb26186236d2"));
  const p = propProvenance(root, "sign-frame");
  assert.deepEqual(p, {
    generator: "blender-script",
    script: "scripts/blender/props.py",
    references: ["https://commons.wikimedia.org/wiki/File:Bundaran_HI_Bank_DKI_MRT_station_signage.jpg"],
    params: "params/props.yaml",
  });
  assert.deepEqual(propProvenance(root, "escalator").references, [
    "https://en.wikipedia.org/wiki/Escalator",
    "https://www.youtube.com/watch?v=iO763f796lU",
    "https://www.youtube.com/watch?v=mOhUauDHUfU",
  ]);
  assert.equal(propProvenance(root, "escalator").generator, "blender-script");
  assert.deepEqual(propProvenance(root, "psd-panel"), {
    generator: "blender-script",
    script: "scripts/blender/props.py",
    references: ["https://commons.wikimedia.org/wiki/File:Inside_Jakarta_MRT_Station_Bundaran_HI.jpg"],
    params: "params/props.yaml",
  });
});

test("raw prop without ledger entry is an error", () => {
  const base = mkdtempSync(join(tmpdir(), "base-"));
  try {
    tripoBase(base, "bench");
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
    assert.deepEqual(p.tripo, { taskIds: ["t0", "t1"], attribution: [], model: "m", textureModel: "tm", configHash: "h", creditsUsed: 30 });
    assert.deepEqual(p.references, ["https://developers.tripo3d.ai"]);
  } finally {
    rmSync(base, { recursive: true });
  }
});

function tripoBase(base: string, id: string): void {
  mkdirSync(join(base, "raw/props"), { recursive: true });
  mkdirSync(join(base, "props"));
  mkdirSync(join(base, "config"));
  copyFileSync(join(root, "config/budget.yaml"), join(base, "config/budget.yaml"));
  copyFileSync(join(root, `props/${id}.yaml`), join(base, `props/${id}.yaml`));
  writeFileSync(join(base, `raw/props/${id}.glb`), "x");
}

test("tripo prop with a CC BY reference carries page URL and attribution into the manifest", () => {
  const base = mkdtempSync(join(tmpdir(), "base-"));
  try {
    tripoBase(base, "ratangga-head-nose");
    const task = { taskId: "h1", prop: "ratangga-head-nose", type: "image_to_model", model: "v3.1-20260211", textureModel: "v3.5-20260815", configHash: "h", status: "success", estimate: 50, credits: 50 };
    writeFileSync(join(base, "raw/props/ledger.json"), JSON.stringify({ capCredits: 1800, tasks: [task] }));
    const p = propProvenance(base, "ratangga-head-nose");
    const page = "https://commons.wikimedia.org/wiki/File:Jakarta_MRT_front_of_the_train.jpg";
    assert.deepEqual(p.references, ["https://developers.tripo3d.ai", page]);
    assert.deepEqual(p.tripo?.attribution, [
      { url: "https://upload.wikimedia.org/wikipedia/commons/e/eb/Jakarta_MRT_front_of_the_train.jpg", page, license: "CC BY 4.0", author: "VulcanSphere", modification: "cropped" },
    ]);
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
  (m.assets[0] as Manifest["assets"][number]).provenance.references = ["https://example.org/x"];
  const bench = m.assets.find((a) => a.id === "bench") as Manifest["assets"][number];
  bench.provenance = { generator: "placeholder", script: "scripts/blender/placeholders.py", references: [] };
  delete bench.uniformScale;
  assert.deepEqual(validateManifest(m), []);
});

const RATANGGA_REFS = [
  "https://commons.wikimedia.org/wiki/File:Jakarta_MRT_TS11_leaving_Haji_Nawi_Station.jpg",
  "https://commons.wikimedia.org/wiki/File:Jakarta_MRT_train.jpg",
];

test("ratangga cars: middle blender-script; head composite with body and scripted nose parts and the nose fit from the glb", async () => {
  const middle = propProvenance(root, "ratangga-middle");
  assert.equal(middle.generator, "blender-script");
  assert.deepEqual(middle.references, RATANGGA_REFS, "shared ratangga block sources (one livery for both cars)");
  const dir = await fixtureDist();
  try {
    const m = await buildManifest(dir);
    const head = m.assets.find((a) => a.id === "ratangga-head") as Manifest["assets"][number];
    assert.equal(head.uniformScale, undefined);
    const scripted = { generator: "blender-script", script: "scripts/blender/props.py", references: RATANGGA_REFS, params: "params/props.yaml" };
    assert.deepEqual(head.provenance, {
      generator: "composite",
      script: "scripts/compose.ts",
      references: RATANGGA_REFS,
      params: "params/props.yaml",
      parts: {
        body: { ...scripted, node: "ratangga-head-body" },
        nose: { ...scripted, node: "ratangga-head-nose", uniformScale: 1, residualMm: { width: 0, height: 0, crown: 0, roof: 0 } },
      },
    });
    assert.deepEqual(validateManifest(m), []);
    head.provenance = { ...head.provenance, parts: undefined };
    head.provenance = JSON.parse(JSON.stringify(head.provenance)) as typeof head.provenance;
    assert.ok(validateManifest(m).some((e) => e.includes("parts")), "composite needs parts");
    (m.assets.find((a) => a.id === "sign-frame") as Manifest["assets"][number]).provenance.parts = {};
    assert.ok(validateManifest(m).length > 0, "parts only on composites");

    writeFileSync(join(dir, "props/ratangga-head.lod0.glb"), await compositeGlb("ratangga-head", [20, 3.7, 3], [1.5, 3.7, 3], { noseSource: "tripo", uniformScale: 0.9, residualMm: { width: 1, height: 2, crown: 3, roof: 4 } }));
    await assert.rejects(buildManifest(dir), /built with the tripo nose, but the scripted nose is selected/);
    writeFileSync(join(dir, "props/ratangga-head.lod0.glb"), await compositeGlb("ratangga-head", [20, 3.7, 3], [1.5, 3.7, 3], {}));
    await assert.rejects(buildManifest(dir), /built with the undefined nose/);
  } finally {
    rmSync(dir, { recursive: true });
  }
});

test("ratangga-head with a generated Tripo3D nose: nose part tripo3d with ledger tasks, model, configHash, credits, attribution", () => {
  const base = mkdtempSync(join(tmpdir(), "base-"));
  try {
    for (const d of ["raw/props", "props", "config", "params"]) mkdirSync(join(base, d), { recursive: true });
    for (const f of ["config/budget.yaml", "params/props.yaml", "params/shell.yaml", "props/ratangga-head-nose.yaml"]) copyFileSync(join(root, f), join(base, f));
    const propsYaml = join(base, "params/props.yaml");
    writeFileSync(propsYaml, readFileSync(propsYaml, "utf8").replace("      value: scripted\n      assumption: \"owner rejected", "      value: tripo\n      assumption: \"owner rejected"));
    writeFileSync(join(base, "raw/props/ratangga-head-nose.glb"), "glTF (magic only; provenance does not read the mesh)");
    const task = { taskId: "n1", prop: "ratangga-head-nose", type: "image_to_model", model: "v3.1-20260211", textureModel: "v3.5-20260815", configHash: "hn", status: "success", estimate: 50, credits: 50 };
    const old = { taskId: "59600f21", prop: "ratangga-head", type: "image_to_model", model: "v3.1-20260211", textureModel: "v3.5-20260815", configHash: "h0", status: "success", estimate: 50, credits: 50 };
    writeFileSync(join(base, "raw/props/ledger.json"), JSON.stringify({ capCredits: 1800, tasks: [old, task] }));
    const p = propProvenance(base, "ratangga-head");
    assert.equal(p.generator, "composite");
    assert.equal(p.parts?.body?.generator, "blender-script");
    const nose = p.parts?.nose;
    assert.equal(nose?.generator, "tripo3d");
    assert.equal(nose?.node, "ratangga-head-nose");
    assert.equal(nose?.params, "props/ratangga-head-nose.yaml");
    const page = "https://commons.wikimedia.org/wiki/File:Jakarta_MRT_front_of_the_train.jpg";
    assert.deepEqual(nose?.tripo, {
      taskIds: ["n1"],
      model: "v3.1-20260211",
      textureModel: "v3.5-20260815",
      configHash: "hn",
      creditsUsed: 50,
      attribution: [{ url: "https://upload.wikimedia.org/wikipedia/commons/e/eb/Jakarta_MRT_front_of_the_train.jpg", page, license: "CC BY 4.0", author: "VulcanSphere", modification: "cropped" }],
    });
    assert.deepEqual(p.references, [...new Set([...RATANGGA_REFS, "https://developers.tripo3d.ai", page])].sort());
    writeFileSync(join(base, "params/props.yaml"), readFileSync(join(base, "params/props.yaml"), "utf8").replace("      value: tripo\n", "      value: scripted\n"));
    assert.equal(propProvenance(base, "ratangga-head").parts?.nose?.generator, "blender-script", "nose: scripted forces the scripted nose");
  } finally {
    rmSync(base, { recursive: true });
  }
});

test("schema requires tripo block for tripo3d", async () => {
  const m = await good();
  const asset = m.assets[2] as Manifest["assets"][number];
  asset.provenance = { generator: "tripo3d", script: "s", references: ["https://developers.tripo3d.ai"] };
  assert.ok(validateManifest(m).length > 0);
  const tripo = { taskIds: ["t"], model: "m", textureModel: "tm", configHash: "h", creditsUsed: 1 };
  asset.provenance.tripo = tripo as Manifest["assets"][number]["provenance"]["tripo"];
  assert.ok(validateManifest(m).some((e) => e.includes("attribution")));
  asset.provenance.tripo = { ...tripo, attribution: [{ url: "https://upload.wikimedia.org/x.jpg", page: "https://commons.wikimedia.org/wiki/File:x.jpg", license: "CC BY 4.0", author: "A" }] };
  assert.deepEqual(validateManifest(m), []);
  asset.provenance.tripo = { ...tripo, attribution: [{ url: "https://upload.wikimedia.org/x.jpg", license: "CC BY 4.0", modification: "cropped" }] };
  assert.deepEqual(validateManifest(m), []);
  asset.provenance.tripo = { ...tripo, attribution: [{ url: "https://upload.wikimedia.org/x.jpg", license: "CC BY 4.0", modification: "" }] } as unknown as typeof asset.provenance.tripo;
  assert.ok(validateManifest(m).some((e) => e.includes("modification")));
});

const STUDIO_SCALES = Object.fromEntries(["tvm", "crowd-office", "crowd-hijab", "crowd-student", "crowd-elder", "waste-bin", "planter", "service-booth", "extinguisher-cabinet", "crowd-casual", "crowd-woman-casual", "crowd-wheelchair"].map((id) => [id, 1]));

test("uniformScale: from scale.json for Tripo3D props only; schema requires it there and forbids it elsewhere", async () => {
  const dir = await fixtureDist();
  try {
    writeFileSync(join(dir, "scale.json"), JSON.stringify({ bench: 0.998734, ...STUDIO_SCALES }));
    const m = await buildManifest(dir);
    const bench = m.assets.find((a) => a.id === "bench") as Manifest["assets"][number];
    assert.equal(bench.provenance.generator, "tripo3d");
    assert.equal(bench.uniformScale, 0.998734);
    assert.ok(m.assets.filter((a) => a.id !== "bench" && !(a.id in STUDIO_SCALES)).every((a) => a.uniformScale === undefined));
    assert.deepEqual(validateManifest(m), []);
    delete bench.uniformScale;
    assert.ok(validateManifest(m).some((e) => e.includes("uniformScale")), "required for tripo3d");
    bench.uniformScale = 0;
    assert.ok(validateManifest(m).length > 0, "must be > 0");
    bench.uniformScale = 1;
    (m.assets.find((a) => a.id === "ratangga-middle") as Manifest["assets"][number]).uniformScale = 1;
    assert.ok(validateManifest(m).length > 0, "placeholders are never scaled");

    writeFileSync(join(dir, "scale.json"), "{}");
    await assert.rejects(buildManifest(dir), /scale\.json has no uniform scale for Tripo3D prop bench/);
    writeFileSync(join(dir, "scale.json"), JSON.stringify({ bench: 1, ...STUDIO_SCALES, "ratangga-middle": 2 }));
    await assert.rejects(buildManifest(dir), /scale\.json scales ratangga-middle, which is not a Tripo3D prop/);
    writeFileSync(join(dir, "scale.json"), JSON.stringify({ bench: "1", ...STUDIO_SCALES }));
    await assert.rejects(buildManifest(dir), /scale\.json: bench must be a number > 0/);
    writeFileSync(join(dir, "scale.json"), JSON.stringify({ bench: 1, ...STUDIO_SCALES, chair: 1 }));
    await assert.rejects(buildManifest(dir), /scale\.json: chair is not a prop in config\/budget\.yaml/);
    rmSync(join(dir, "scale.json"));
    await assert.rejects(buildManifest(dir), /scale\.json is missing; run make optimize/);
  } finally {
    rmSync(dir, { recursive: true });
  }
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
