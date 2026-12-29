import assert from "node:assert/strict";
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { Document, Primitive } from "@gltf-transform/core";
import { stringify } from "yaml";
import { createIO } from "../scripts/lib/gltf.ts";
import { propProvenance } from "../scripts/manifest.ts";
import { type LedgerTask, runProp, spentCredits } from "../scripts/tripo/runner.ts";
import { STUDIO_CAP_CREDITS, type StudioConfig, intake, loadPropSource, loadStudioConfig, studioHash, studioRequest, studioSpent } from "../scripts/tripo/studio.ts";

const root = join(import.meta.dirname, "..");
const TASK = "0b8f6c1e-1d2a-4c3b-9e8f-7a6b5c4d3e2f";

const CFG: StudioConfig = {
  id: "tvm-x",
  channel: "studio",
  tool: "tripo_text_to_model",
  model: "H3.5 Preview",
  prompt: "A generic ticket vending machine.  Two spaces kept, no logos.",
  request: { family: "hd", model_version: "v3.5-20261108", texture: true, texture_quality: "detailed", pbr: true, delight: true },
  face_budget: 6000,
  credits_estimate: 70,
  max_attempts: 1,
  orientation: { front: "screen side", rawFront: "+z" },
};

async function glb(mode: (typeof Primitive.Mode)[keyof typeof Primitive.Mode] = Primitive.Mode.TRIANGLES): Promise<Uint8Array> {
  const doc = new Document();
  const buf = doc.createBuffer();
  const pos = doc.createAccessor().setType("VEC3").setArray(new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0])).setBuffer(buf);
  const prim = doc.createPrimitive().setAttribute("POSITION", pos).setMode(mode);
  doc.createScene().addChild(doc.createNode("m").setMesh(doc.createMesh().addPrimitive(prim)));
  return (await createIO()).writeBinary(doc);
}

function base(cfg: Partial<StudioConfig> = {}, tasks: LedgerTask[] = []): string {
  const b = mkdtempSync(join(tmpdir(), "studio-"));
  mkdirSync(join(b, "props"));
  mkdirSync(join(b, "raw/props"), { recursive: true });
  mkdirSync(join(b, "config"));
  copyFileSync(join(root, "config/budget.yaml"), join(b, "config/budget.yaml"));
  const c = { ...CFG, ...cfg };
  writeFileSync(join(b, `props/${c.id}.yaml`), stringify(c));
  writeFileSync(join(b, "raw/props/ledger.json"), JSON.stringify({ capCredits: 1800, tasks }));
  return b;
}

function ledger(b: string): { tasks: LedgerTask[] } {
  return JSON.parse(readFileSync(join(b, "raw/props/ledger.json"), "utf8"));
}

const studioTask = (over: Partial<LedgerTask> = {}): LedgerTask => ({
  taskId: "s1",
  prop: "other",
  channel: "studio",
  type: "text_to_model",
  model: "H3.5 Preview",
  textureModel: "H3.5 Preview",
  configHash: "h",
  status: "success",
  estimate: 70,
  credits: 70,
  ...over,
});

test("committed studio configs of the TVM A/B (both out of use: the machine is scripted) load and validate", () => {
  for (const id of ["tvm-a", "tvm-b"]) {
    const cfg = loadStudioConfig(root, id);
    assert.equal(cfg.channel, "studio");
    assert.ok(cfg.max_attempts <= 2, "decision 84: max 2 attempts per prop");
    assert.doesNotMatch(cfg.prompt, /\b(MRT|Jakarta)\b/i, "generic prompt, no brand");
  }
  assert.equal(loadStudioConfig(root, "tvm-a").prompt, loadStudioConfig(root, "tvm-b").prompt, "A/B uses one prompt");
});

test("studio config validation refuses bad fields", () => {
  const bad: [Partial<StudioConfig> & Record<string, unknown>, RegExp][] = [
    [{ channel: "api" as "studio" }, /channel/],
    [{ request: { ...CFG.request, prompt_text: "x" } }, /prompt_text/],
    [{ request: { ...CFG.request, idempotency_key: "k" } }, /idempotency_key/],
    [{ request: { ...CFG.request, family: "x" } }, /family/],
    [{ max_attempts: 3 }, /max_attempts/],
    [{ prompt: "" }, /prompt/],
    [{ face_budget: 0 }, /face_budget/],
    [{ credits_estimate: -1 }, /credits_estimate/],
    [{ tool: "tripo_image_to_model" as "tripo_text_to_model" }, /tool/],
    [{ orientation: { front: "x", rawFront: "+y" as "+z" } }, /rawFront/],
  ];
  for (const [over, re] of bad) {
    const b = base(over);
    try {
      assert.throws(() => loadStudioConfig(b, CFG.id), re, JSON.stringify(over));
    } finally {
      rmSync(b, { recursive: true });
    }
  }
});

test("face_budget must equal config/budget.yaml when the prop is budgeted", () => {
  const b = base({ id: "bench" });
  try {
    assert.throws(() => loadStudioConfig(b, "bench"), /face_budget 6000 .* 2000/);
  } finally {
    rmSync(b, { recursive: true });
  }
});

test("request keeps the prompt verbatim and adds the idempotency key", () => {
  assert.deepEqual(studioRequest(CFG, "k1"), { ...CFG.request, prompt_text: CFG.prompt, idempotency_key: "k1" });
});

test("config hash covers tool, model, prompt and settings only", () => {
  const h = studioHash(CFG);
  assert.match(h, /^[0-9a-f]{64}$/);
  assert.equal(studioHash({ ...CFG, orientation: { front: "y", rawFront: "-x" }, face_budget: 1, max_attempts: 2, id: "z" }), h);
  assert.notEqual(studioHash({ ...CFG, prompt: `${CFG.prompt} ` }), h);
  assert.notEqual(studioHash({ ...CFG, request: { ...CFG.request, texture_quality: "standard" } }), h);
  assert.notEqual(studioHash({ ...CFG, model: "P2.0" }), h);
});

test("intake saves the triangle GLB and appends a studio ledger entry", async () => {
  const b = base({}, [studioTask()]);
  try {
    const src = join(b, "in.glb");
    const bytes = await glb();
    writeFileSync(src, bytes);
    const entry = await intake(b, CFG.id, { taskId: TASK, glb: src, credits: 70, date: "2026-12-06" });
    assert.deepEqual(readFileSync(join(b, "raw/props/tvm-x.glb")), Buffer.from(bytes));
    assert.deepEqual(entry, {
      taskId: TASK,
      prop: "tvm-x",
      channel: "studio",
      type: "text_to_model",
      model: "H3.5 Preview",
      textureModel: "H3.5 Preview",
      settings: CFG.request,
      idempotencyKey: "tvm-x-1",
      configHash: studioHash(CFG),
      status: "success",
      estimate: 70,
      credits: 70,
      date: "2026-12-06",
    });
    assert.deepEqual(ledger(b).tasks.at(-1), entry);
    assert.equal(studioSpent(ledger(b).tasks), 140);
  } finally {
    rmSync(b, { recursive: true });
  }
});

test("intake refuses non-triangle, non-GLB, duplicates, used-up attempts, cap and missing orientation", async () => {
  const cases: [string, Partial<StudioConfig> | null, LedgerTask[], () => Promise<Uint8Array>, RegExp][] = [
    ["points", null, [], () => glb(Primitive.Mode.POINTS), /triangle/],
    ["not glb", null, [], async () => new TextEncoder().encode("PK\u0003\u0004fbx"), /GLB/],
    ["dup", { max_attempts: 2 }, [studioTask({ taskId: TASK, prop: "tvm-x" })], () => glb(), /already/],
    ["attempts", null, [studioTask({ prop: "tvm-x" })], () => glb(), /max_attempts/],
    ["cap", null, [studioTask({ credits: STUDIO_CAP_CREDITS - 10 })], () => glb(), /cap/],
    ["orientation", { orientation: undefined }, [], () => glb(), /orientation/],
  ];
  for (const [name, cfg, tasks, make, re] of cases) {
    const b = base(cfg ?? {}, tasks);
    try {
      const src = join(b, "in.glb");
      writeFileSync(src, await make());
      await assert.rejects(intake(b, CFG.id, { taskId: TASK, glb: src, credits: 70, date: "2026-12-06" }), re, name);
      assert.equal(ledger(b).tasks.length, tasks.length, `${name}: ledger untouched`);
      assert.equal(existsSync(join(b, "raw/props/tvm-x.glb")), false, `${name}: no raw file`);
    } finally {
      rmSync(b, { recursive: true });
    }
  }
});

test("studio credits are a separate balance: not in the API spend", () => {
  const api = studioTask({ channel: undefined, credits: 30, estimate: 30 });
  assert.equal(spentCredits([api, studioTask()]), 30);
  assert.equal(studioSpent([api, studioTask()]), 70);
});

test("budget consumers load studio and API configs alike", () => {
  assert.deepEqual(loadPropSource(root, "bench"), { channel: "api", orientation: { front: "seat side", rawFront: "+x" }, references: [] });
  const b = base();
  try {
    assert.deepEqual(loadPropSource(b, CFG.id), { channel: "studio", orientation: CFG.orientation, references: [] });
  } finally {
    rmSync(b, { recursive: true });
  }
});

test("manifest provenance of a studio prop names the Studio channel", async () => {
  const b = base({}, [studioTask({ prop: "tvm-x", taskId: TASK, configHash: studioHash(CFG) })]);
  try {
    writeFileSync(join(b, "raw/props/tvm-x.glb"), await glb());
    const p = propProvenance(b, "tvm-x");
    assert.equal(p.generator, "tripo3d");
    assert.equal(p.script, "scripts/tripo/studio.ts");
    assert.deepEqual(p.references, ["https://studio.tripo3d.ai"]);
    assert.deepEqual(p.tripo, { taskIds: [TASK], attribution: [], model: "H3.5 Preview", textureModel: "H3.5 Preview", configHash: studioHash(CFG), creditsUsed: 70, channel: "studio", license: "CC BY 4.0" });
    assert.equal(p.modifications, undefined);
  } finally {
    rmSync(b, { recursive: true });
  }
});

test("texture_edits are validated, kept out of the hash and recorded as a manifest modification", async () => {
  const edits = { note: "texture edited: pseudo-text removed", size: [64, 64] as [number, number], fill: [{ name: "a", rect: [1, 1, 2, 2] as [number, number, number, number], axis: "v" as const }] };
  assert.equal(studioHash({ ...CFG, texture_edits: edits }), studioHash(CFG));
  const bad = base({ texture_edits: { ...edits, note: "" } });
  try {
    assert.throws(() => loadStudioConfig(bad, CFG.id), /texture_edits.note/);
  } finally {
    rmSync(bad, { recursive: true });
  }
  const b = base({ texture_edits: edits }, [studioTask({ prop: "tvm-x", taskId: TASK })]);
  try {
    writeFileSync(join(b, "raw/props/tvm-x.glb"), await glb());
    assert.deepEqual(loadPropSource(b, CFG.id).textureEdits, edits);
    assert.deepEqual(propProvenance(b, "tvm-x").modifications, ["texture edited: pseudo-text removed"]);
  } finally {
    rmSync(b, { recursive: true });
  }
});

test("the API runner refuses a studio config without any network call", async () => {
  const b = base();
  try {
    const fail = () => {
      throw new Error("no network");
    };
    const r = await runProp(CFG.id, { base: b, client: { balance: fail, createTask: fail, getTask: fail, upload: fail, download: fail } as never, ledger: { data: { capCredits: 1800, tasks: [] }, save: fail }, now: Date.now, sleep: async () => {}, log: () => {} }, { live: true });
    assert.equal(r.outcome, "refused");
    assert.match(r.reason ?? "", /Studio config/);
  } finally {
    rmSync(b, { recursive: true });
  }
});
