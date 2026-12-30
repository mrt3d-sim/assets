import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { parse, stringify } from "yaml";
import { propProvenance } from "../scripts/manifest.ts";
import { createClient } from "../scripts/tripo/client.ts";
import { type PropConfig, PROP_IDS, estimateCredits, loadPropConfig } from "../scripts/tripo/estimate.ts";
import { type LedgerFile, type LedgerStatus, fileLedger, runProp, spentCredits } from "../scripts/tripo/runner.ts";
import { FAKE_KEY, MODEL_URL, type MockScript, glbBytes as glb, mockTripo, ok, success, taskReply } from "./fixtures/tripo-mock.ts";

const SCRIPTED = ["sign-frame", "psd-panel", "ticket-gate", "ticket-gate-wide", "escalator", "escalator-concourse", "lift", "lift-street", "platform-bench", "tvm", "ratangga-middle", "ratangga-head", "vehicles"];

const root = join(import.meta.dirname, "..");

const BENCH: PropConfig = {
  id: "bench",
  type: "text_to_model",
  prompt: "A plain stainless-steel platform bench, three seats, no backrest.",
  references: [],
  model: "v3.1-20260211",
  texture_version: "v3.5-20260815",
  texture_quality: "standard",
  geometry_quality: "standard",
  smart_low_poly: true,
  face_limit: 2000,
  pbr: true,
  auto_size: true,
  max_attempts: 3,
  orientation: { front: "seat side", rawFront: "+x" },
};

interface Harness {
  base: string;
  logs: string[];
  sleeps: number[];
  ledgerAtPoll: string[];
  ledgerPath: string;
  mock: ReturnType<typeof mockTripo>;
  run(live?: boolean): ReturnType<typeof runProp>;
  runWith(opts: { live: boolean; regenerate?: boolean }): ReturnType<typeof runProp>;
  ledger(): LedgerFile;
  cleanup(): void;
}

function harness(script: MockScript, opts: { cfg?: Partial<PropConfig>; tasks?: LedgerFile["tasks"]; pollTimeoutMs?: number } = {}): Harness {
  const base = mkdtempSync(join(tmpdir(), "tripo-"));
  mkdirSync(join(base, "props"));
  mkdirSync(join(base, "raw/props"), { recursive: true });
  mkdirSync(join(base, "config"));
  writeFileSync(join(base, "config/budget.yaml"), readFileSync(join(root, "config/budget.yaml")));
  const cfg = { ...BENCH, ...opts.cfg };
  writeFileSync(join(base, `props/${cfg.id}.yaml`), stringify(cfg));
  const ledgerPath = join(base, "raw/props/ledger.json");
  writeFileSync(ledgerPath, JSON.stringify({ capCredits: 1800, tasks: opts.tasks ?? [] }));
  const mock = mockTripo(script);
  const logs: string[] = [];
  const sleeps: number[] = [];
  const ledgerAtPoll: string[] = [];
  let clock = 0;
  const sleep = async (ms: number): Promise<void> => {
    sleeps.push(ms);
    clock += ms;
    ledgerAtPoll.push(readFileSync(ledgerPath, "utf8"));
  };
  const client = createClient({ apiKey: FAKE_KEY, fetch: mock.fetch, sleep });
  const runWith = (o: { live: boolean; regenerate?: boolean }): ReturnType<typeof runProp> =>
    runProp(cfg.id, { base, client, ledger: fileLedger(ledgerPath), now: () => clock, sleep, log: (l) => logs.push(l), pollTimeoutMs: opts.pollTimeoutMs }, o);
  return {
    base,
    logs,
    sleeps,
    ledgerAtPoll,
    ledgerPath,
    mock,
    run: (live = true) => runWith({ live }),
    runWith,
    ledger: () => JSON.parse(readFileSync(ledgerPath, "utf8")) as LedgerFile,
    cleanup: () => rmSync(base, { recursive: true }),
  };
}

function prior(prop: string, status: LedgerStatus, credits: number, estimate = 30): LedgerFile["tasks"][number] {
  return { taskId: `old-${prop}-${status}`, prop, type: "text_to_model", model: "v3.1-20260211", textureModel: "v3.5-20260815", configHash: "x", status, estimate, credits };
}

test("estimateCredits follows the owner credit table", () => {
  assert.equal(estimateCredits(BENCH), 30);
  assert.equal(estimateCredits({ ...BENCH, texture_quality: "detailed" }), 40);
  assert.equal(estimateCredits({ ...BENCH, type: "image_to_model", texture_quality: "detailed" }), 50);
  assert.equal(estimateCredits({ ...BENCH, type: "multiview_to_model" }), 40);
  assert.equal(estimateCredits({ ...BENCH, texture: false, smart_low_poly: false }), 10);
  assert.equal(estimateCredits({ ...BENCH, geometry_quality: "detailed", quad: true }), 55);
});

test("cap refusal: spent 1,780 + estimate 50 makes zero POSTs", async () => {
  const cfg = { type: "image_to_model" as const, texture_quality: "detailed" as const, references: [ref("front")] };
  const h = harness({}, { cfg, tasks: [prior("escalator", "success", 1780)] });
  try {
    assert.equal(estimateCredits(loadPropConfig(h.base, "bench")), 50);
    const r = await h.run();
    assert.equal(r.outcome, "refused");
    assert.match(r.reason ?? "", /cap/);
    assert.equal(h.mock.posts().length, 0);
  } finally {
    h.cleanup();
  }
});

function ref(role: string): PropConfig["references"][number] {
  return {
    url: "https://upload.wikimedia.org/wikipedia/commons/x/xx/Example.jpg",
    page: "https://commons.wikimedia.org/wiki/File:Example.jpg",
    license: "CC BY 4.0",
    author: "Example",
    role: role as "front",
  };
}

test("low balance (balance − frozen < estimate) is refused with zero POSTs", async () => {
  const h = harness({ balance: { balance: 100, frozen: 80 } });
  try {
    const r = await h.run();
    assert.equal(r.outcome, "refused");
    assert.match(r.reason ?? "", /balance/);
    assert.equal(h.mock.posts().length, 0);
  } finally {
    h.cleanup();
  }
});

test("dry run makes zero network calls and prints the plan", async () => {
  const h = harness({});
  try {
    const r = await h.run(false);
    assert.equal(r.outcome, "dry-run");
    assert.equal(h.mock.calls.length, 0);
    assert.ok(h.logs.some((l) => l.includes("text_to_model") && l.includes("30")));
    assert.deepEqual(h.ledger().tasks, []);
  } finally {
    h.cleanup();
  }
});

test("success writes GLB and ledger (taskId, model, configHash, credits); manifest reads it", async () => {
  const h = harness({ task: [taskReply("queued"), taskReply("running"), success(30)] });
  try {
    const r = await h.run();
    assert.equal(r.outcome, "success");
    const glb = readFileSync(join(h.base, "raw/props/bench.glb"));
    assert.equal(glb.subarray(0, 4).toString("latin1"), "glTF");
    const [t] = h.ledger().tasks;
    assert.equal(t?.taskId, "task-1");
    assert.equal(t?.status, "success");
    assert.equal(t?.credits, 30);
    assert.equal(t?.estimate, 30);
    assert.equal(t?.model, "v3.1-20260211");
    assert.equal(t?.textureModel, "v3.5-20260815");
    assert.match(t?.configHash ?? "", /^[0-9a-f]{64}$/);
    assert.ok(h.sleeps.every((s) => s >= 2000), "poll interval >= 2 s");
    const p = propProvenance(h.base, "bench");
    assert.equal(p.generator, "tripo3d");
    assert.deepEqual(p.tripo, { taskIds: ["task-1"], model: "v3.1-20260211", textureModel: "v3.5-20260815", configHash: t?.configHash, creditsUsed: 30, attribution: [] });
    assert.deepEqual(readdirSync(join(h.base, "raw/props")).sort(), ["bench.glb", "ledger.json"]);
  } finally {
    h.cleanup();
  }
});

test("ledger entry is on disk before the first poll", async () => {
  const h = harness({ task: [taskReply("running"), success(30)] });
  try {
    await h.run();
    const first = JSON.parse(h.ledgerAtPoll[0] ?? "{}") as LedgerFile;
    assert.equal(first.tasks[0]?.taskId, "task-1");
    assert.equal(first.tasks[0]?.status, "queued");
  } finally {
    h.cleanup();
  }
});

test("failed task records 0 credits, does not count toward cap, retry re-checks balance", async () => {
  const h = harness({ create: [ok({ task_id: "task-1" }), ok({ task_id: "task-2" })], task: [taskReply("failed"), success(30)] });
  try {
    const r = await h.run();
    assert.equal(r.outcome, "success");
    const tasks = h.ledger().tasks;
    assert.deepEqual(tasks.map((t) => [t.status, t.credits]), [["failed", 0], ["success", 30]]);
    assert.equal(spentCredits(tasks), 30);
    const order = h.mock.calls.map((c) => (c.url.endsWith("/account/balance") ? "B" : c.method === "POST" ? "P" : "")).filter(Boolean);
    assert.deepEqual(order, ["B", "P", "B", "P"]);
    assert.deepEqual(propProvenance(h.base, "bench").tripo?.taskIds, ["task-1", "task-2"]);
    assert.equal(propProvenance(h.base, "bench").tripo?.creditsUsed, 30);
  } finally {
    h.cleanup();
  }
});

test("two consecutive failures stop and ask", async () => {
  const h = harness({ task: [taskReply("failed")] });
  try {
    const r = await h.run();
    assert.equal(r.outcome, "stopped");
    assert.match(r.reason ?? "", /two consecutive failures/);
    assert.equal(h.mock.posts().length, 2);
  } finally {
    h.cleanup();
  }
});

test("banned and expired are terminal failures with 0 credits", async () => {
  for (const status of ["banned", "expired", "cancelled", "unknown"]) {
    const h = harness({ task: [taskReply(status)] }, { cfg: { max_attempts: 1 } });
    try {
      const r = await h.run();
      assert.notEqual(r.outcome, "success");
      const [t] = h.ledger().tasks;
      assert.equal(t?.status, "failed", status);
      assert.equal(t?.apiStatus, status);
      assert.equal(t?.credits, 0);
      assert.equal(spentCredits(h.ledger().tasks), 0);
    } finally {
      h.cleanup();
    }
  }
});

test("unknown create outcome: ledger unknown, no retry, counts at estimate, blocks next run", async () => {
  const h = harness({ create: [{ throws: new TypeError("fetch failed") }] });
  try {
    const r = await h.run();
    assert.equal(r.outcome, "stopped");
    assert.match(r.reason ?? "", /unknown/);
    assert.equal(h.mock.posts().length, 1);
    const [t] = h.ledger().tasks;
    assert.equal(t?.status, "unknown");
    assert.equal(t?.taskId, null);
    assert.equal(spentCredits(h.ledger().tasks), 30);
    const again = await h.run();
    assert.equal(again.outcome, "refused");
    assert.equal(h.mock.posts().length, 1);
  } finally {
    h.cleanup();
  }
});

test("5xx on create is an unknown outcome too", async () => {
  const h = harness({ create: [{ status: 502, body: "bad gateway" }] });
  try {
    const r = await h.run();
    assert.equal(r.outcome, "stopped");
    assert.equal(h.ledger().tasks[0]?.status, "unknown");
    assert.equal(h.mock.posts().length, 1);
  } finally {
    h.cleanup();
  }
});

test("403 code 2010 (insufficient credit) stops without a ledger task", async () => {
  const h = harness({ create: [{ status: 403, body: { code: 2010, message: "insufficient credit" } }] });
  try {
    const r = await h.run();
    assert.equal(r.outcome, "stopped");
    assert.match(r.reason ?? "", /2010/);
    assert.equal(h.mock.posts().length, 1);
    assert.deepEqual(h.ledger().tasks, []);
  } finally {
    h.cleanup();
  }
});

test("429 with Retry-After: 3 waits 3000 ms", async () => {
  const h = harness({ task: [{ status: 429, body: { code: 1007, message: "rate limited" }, headers: { "retry-after": "3" } }, success(30)] });
  try {
    const r = await h.run();
    assert.equal(r.outcome, "success");
    assert.ok(h.sleeps.includes(3000), `sleeps ${h.sleeps.join(",")}`);
  } finally {
    h.cleanup();
  }
});

test("poll timeout leaves the task unresolved, counted at estimate, and stops", async () => {
  const h = harness({ task: [taskReply("running")] }, { pollTimeoutMs: 10_000 });
  try {
    const r = await h.run();
    assert.equal(r.outcome, "stopped");
    assert.match(r.reason ?? "", /timed out/);
    assert.equal(h.mock.posts().length, 1);
    assert.equal(h.ledger().tasks[0]?.status, "unknown");
    assert.equal(h.ledger().tasks[0]?.apiStatus, "running");
    assert.equal(spentCredits(h.ledger().tasks), 30);
  } finally {
    h.cleanup();
  }
});

test("download rejects non-GLB and leaves no file behind", async () => {
  const h = harness({ download: { status: 200, bytes: new TextEncoder().encode("<html>expired</html>") } });
  try {
    const r = await h.run();
    assert.equal(r.outcome, "stopped");
    assert.match(r.reason ?? "", /GLB/);
    assert.deepEqual(readdirSync(join(h.base, "raw/props")), ["ledger.json"]);
    const [t] = h.ledger().tasks;
    assert.equal(t?.status, "success");
    assert.equal(t?.credits, 30);
  } finally {
    h.cleanup();
  }
});

test("Authorization on every API request, never on the model download", async () => {
  const h = harness({ task: [taskReply("running"), success(30)] });
  try {
    await h.run();
    const api = h.mock.calls.filter((c) => c.url !== MODEL_URL);
    assert.ok(api.length >= 4);
    for (const c of api) assert.equal(c.headers.authorization, `Bearer ${FAKE_KEY}`, c.url);
    const dl = h.mock.calls.filter((c) => c.url === MODEL_URL);
    assert.equal(dl.length, 1);
    assert.equal(dl[0]?.headers.authorization, undefined);
  } finally {
    h.cleanup();
  }
});

test("key never appears in logs, thrown messages, ledger or written files", async () => {
  const leaky = new Error(`connect failed; headers {"Authorization":"Bearer ${FAKE_KEY}"}`);
  const scripts: MockScript[] = [
    { task: [taskReply("running"), success(30)] },
    { create: [{ throws: leaky }] },
    { create: [{ status: 400, body: { code: 2002, message: `bad key ${FAKE_KEY}` } }] },
    { task: [{ throws: leaky }] },
    { download: { status: 200, bytes: new TextEncoder().encode(FAKE_KEY) } },
  ];
  for (const script of scripts) {
    const h = harness(script);
    try {
      let thrown = "";
      try {
        const r = await h.run();
        thrown = r.reason ?? "";
      } catch (err) {
        thrown = err instanceof Error ? `${err.message}\n${err.stack}` : String(err);
      }
      assert.ok(!thrown.includes(FAKE_KEY), `thrown: ${thrown}`);
      for (const l of h.logs) assert.ok(!l.includes(FAKE_KEY), `log: ${l}`);
      for (const f of readdirSync(join(h.base, "raw/props"))) {
        assert.ok(!readFileSync(join(h.base, "raw/props", f)).includes(FAKE_KEY), f);
      }
    } finally {
      h.cleanup();
    }
  }
  const client = createClient({ apiKey: FAKE_KEY, fetch: mockTripo({ create: [{ throws: leaky }] }).fetch, sleep: async () => {} });
  await assert.rejects(client.createTask("text_to_model", {}), (err: Error) => !err.message.includes(FAKE_KEY) && !String(err.stack).includes(FAKE_KEY));
});

test("committed prop configs are valid, pinned, and within face budgets", () => {
  assert.deepEqual([...PROP_IDS].sort(), ["bench", "ratangga-head-nose"]);
  for (const id of SCRIPTED) assert.ok(!existsSync(join(root, `props/${id}.yaml`)), `${id} is scripted: no Tripo3D config`);
  for (const id of PROP_IDS) {
    const cfg = loadPropConfig(root, id);
    assert.equal(cfg.model, "v3.1-20260211");
    assert.equal(cfg.texture_version, "v3.5-20260815");
    assert.ok(cfg.max_attempts >= 2 && cfg.max_attempts <= 3, id);
  }
  const ledger = JSON.parse(readFileSync(join(root, "raw/props/ledger.json"), "utf8")) as LedgerFile;
  assert.equal(ledger.capCredits, 1800);
});

test("invalid config is rejected: face_limit over budget, prompt too long, bad license", () => {
  const base = mkdtempSync(join(tmpdir(), "tripo-cfg-"));
  try {
    mkdirSync(join(base, "props"));
    mkdirSync(join(base, "config"));
    writeFileSync(join(base, "config/budget.yaml"), readFileSync(join(root, "config/budget.yaml")));
    const write = (c: object): void => writeFileSync(join(base, "props/bench.yaml"), stringify(c));
    write({ ...BENCH, face_limit: 2001 });
    assert.throws(() => loadPropConfig(base, "bench"), /face_limit/);
    const nose = parse(readFileSync(join(root, "props/ratangga-head-nose.yaml"), "utf8")) as Record<string, unknown>;
    writeFileSync(join(base, "props/ratangga-head-nose.yaml"), stringify({ ...nose, face_limit: 10001 }));
    assert.throws(() => loadPropConfig(base, "ratangga-head-nose"), /face_limit 10001 x 2 triangles per face > triangle budget 20000/);
    writeFileSync(join(base, "props/ratangga-head-nose.yaml"), stringify({ ...nose, face_limit: 10000 }));
    assert.equal(loadPropConfig(base, "ratangga-head-nose").face_limit, 10000, "nose part: faces are quads, 10000 x 2 = the 20000 budget");
    write({ ...BENCH, prompt: "x".repeat(1025) });
    assert.throws(() => loadPropConfig(base, "bench"), /prompt/);
    write({ ...BENCH, type: "image_to_model", prompt: undefined, references: [{ ...ref("front"), license: "All rights reserved" }] });
    assert.throws(() => loadPropConfig(base, "bench"), /license/);
    write({ ...BENCH, model: "v2.5-20250123" });
    assert.throws(() => loadPropConfig(base, "bench"), /model/);
  } finally {
    rmSync(base, { recursive: true });
  }
});

function cli(args: string[]): ReturnType<typeof spawnSync> {
  const env = { ...process.env };
  delete env.TRIPO_API_KEY;
  return spawnSync(process.execPath, ["scripts/tripo/runner.ts", ...args], { cwd: root, env, encoding: "utf8" });
}

test("--estimate total equals the sum of estimateCredits", () => {
  const r = cli(["--estimate"]);
  assert.equal(r.status, 0, String(r.stderr));
  const sum = PROP_IDS.reduce((s, id) => s + estimateCredits(loadPropConfig(root, id)), 0);
  const worst = PROP_IDS.reduce((s, id) => {
    const c = loadPropConfig(root, id);
    return s + estimateCredits(c) * c.max_attempts;
  }, 0);
  const out = String(r.stdout);
  assert.match(out, new RegExp(`expected \\(1 attempt each\\): ${sum}\\b`));
  assert.match(out, new RegExp(`worst case: ${worst}\\b`));
  for (const id of PROP_IDS) assert.ok(out.includes(id), id);
  const ledger = JSON.parse(readFileSync(join(root, "raw/props/ledger.json"), "utf8")) as LedgerFile;
  const spent = spentCredits(ledger.tasks);
  assert.ok(ledger.tasks.some((t) => t.prop === "sign-frame" && t.status === "success"), "spent sign-frame task stays in the ledger");
  assert.match(out, new RegExp(`spent so far .*: ${spent} credits; ${1800 - spent} left under the cap`));
});

test("scripted props: runner refuses without network (dry and live), CLI exits 1", async () => {
  const h = harness({});
  try {
    mkdirSync(join(h.base, "params"));
    copyFileSync(join(root, "params/props.yaml"), join(h.base, "params/props.yaml"));
    copyFileSync(join(root, "params/shell.yaml"), join(h.base, "params/shell.yaml"));
    for (const id of SCRIPTED) {
      for (const live of [false, true]) {
        const r = await runProp(id, { base: h.base, client: createClient({ apiKey: FAKE_KEY, fetch: h.mock.fetch }), ledger: fileLedger(h.ledgerPath), now: () => 0, sleep: async () => {}, log: () => {} }, { live });
        assert.equal(r.outcome, "refused", id);
        assert.match(r.reason ?? "", new RegExp(`${id} is a scripted Blender prop`));
      }
    }
    const none = await runProp("chair", { base: h.base, client: createClient({ apiKey: FAKE_KEY, fetch: h.mock.fetch }), ledger: fileLedger(h.ledgerPath), now: () => 0, sleep: async () => {}, log: () => {} }, { live: true });
    assert.equal(none.outcome, "refused");
    assert.match(none.reason ?? "", /chair has no Tripo3D config props\/chair\.yaml/);
    assert.equal(h.mock.calls.length, 0, "no network call");
  } finally {
    h.cleanup();
  }
  for (const id of SCRIPTED) {
    const r = cli(["--prop", id, "--live"]);
    assert.equal(r.status, 1, id);
    assert.match(String(r.stdout), new RegExp(`refused: ${id} is a scripted Blender prop`));
    assert.doesNotMatch(String(r.stderr), /TRIPO_API_KEY/, "refused before the key is read");
  }
});

test("cap math counts a ledger task whose prop has no YAML (spent sign-frame)", async () => {
  const signFrame = { ...prior("sign-frame", "success", 30), taskId: "b530c350" };
  const filler = { ...prior("escalator", "success", 1750, 1750), taskId: "filler" };
  assert.equal(spentCredits([signFrame, filler]), 1780);
  const h = harness({}, { tasks: [signFrame, filler] });
  try {
    const r = await h.run();
    assert.equal(r.outcome, "refused");
    assert.match(r.reason ?? "", /spend cap: spent 1780 \+ estimate 30 > cap 1800/);
    assert.equal(h.mock.calls.length, 0);
  } finally {
    h.cleanup();
  }
  const ok = harness({ task: [success(30)] }, { tasks: [signFrame] });
  try {
    assert.equal((await ok.run()).outcome, "success", "a spent scripted-prop task does not block other props");
  } finally {
    ok.cleanup();
  }
});

test("--prop dry run needs no key; --live without key exits 1 naming only the variable", () => {
  const glbPath = join(root, "raw/props/bench.glb");
  const before = existsSync(glbPath) ? statSync(glbPath).mtimeMs : null;
  const dry = cli(["--prop", "bench"]);
  assert.equal(dry.status, 0, String(dry.stderr));
  assert.match(String(dry.stdout), /dry run/);
  const live = cli(["--prop", "bench", "--live"]);
  assert.equal(live.status, 1);
  assert.match(String(live.stderr), /TRIPO_API_KEY is not set/);
  assert.equal(cli(["--all"]).status, 2);
  assert.equal(existsSync(glbPath) ? statSync(glbPath).mtimeMs : null, before, "CLI never writes raw/props/bench.glb");
});

const COMMON_KEYS = ["auto_size", "face_limit", "geometry_quality", "model", "pbr", "smart_low_poly", "texture", "texture_quality", "texture_version"];

async function sentBody(cfg: Partial<PropConfig>, files: Record<string, string> = {}): Promise<{ path: string; body: Record<string, unknown> }> {
  const h = harness({}, { cfg });
  try {
    for (const [f, text] of Object.entries(files)) {
      mkdirSync(join(h.base, "raw/reference"), { recursive: true });
      writeFileSync(join(h.base, f), text);
    }
    const r = await h.run();
    assert.equal(r.outcome, "success", r.reason ?? "");
    const post = h.mock.posts().filter((c) => c.url.includes("/generation/"));
    assert.equal(post.length, 1);
    return { path: new URL(post[0]?.url ?? "").pathname, body: JSON.parse(post[0]?.body ?? "{}") as Record<string, unknown> };
  } finally {
    h.cleanup();
  }
}

test("text_to_model body has exactly the v3 keys, no type field", async () => {
  const { path, body } = await sentBody({});
  assert.equal(path, "/v3/generation/text-to-model");
  assert.deepEqual(Object.keys(body).sort(), [...COMMON_KEYS, "prompt"].sort());
  assert.equal(body.model, "v3.1-20260211");
  assert.equal(body.texture_version, "v3.5-20260815");
});

test("image_to_model body sends input as the reference URL", async () => {
  const { path, body } = await sentBody({ type: "image_to_model", prompt: undefined, references: [ref("front")] });
  assert.equal(path, "/v3/generation/image-to-model");
  assert.deepEqual(Object.keys(body).sort(), [...COMMON_KEYS, "input"].sort());
  assert.equal(body.input, ref("front").url);
});

test("image_to_model with an owner photo uploads it and sends the file token as input", async () => {
  const owner = { url: "raw/reference/gate.jpg", license: "CC BY 4.0", role: "front" as const };
  const { body } = await sentBody({ type: "image_to_model", prompt: undefined, references: [owner] }, { "raw/reference/gate.jpg": "jpeg" });
  assert.deepEqual(Object.keys(body).sort(), [...COMMON_KEYS, "input"].sort());
  assert.equal(body.input, "ft-1");
});

test("multiview_to_model body sends inputs as [{front}, {left}, …]", async () => {
  const left = { ...ref("left"), url: "https://upload.wikimedia.org/wikipedia/commons/y/yy/Left.jpg" };
  const { path, body } = await sentBody({ type: "multiview_to_model", prompt: undefined, references: [left, ref("front")] });
  assert.equal(path, "/v3/generation/multiview-to-model");
  assert.deepEqual(Object.keys(body).sort(), [...COMMON_KEYS, "inputs"].sort());
  assert.deepEqual(body.inputs, [{ front: ref("front").url }, { left: left.url }]);
});

test("--live on a generated prop is refused unless regenerate; success without GLB stops", async () => {
  const done = { ...prior("bench", "success", 30), taskId: "done-1" };
  const h = harness({}, { tasks: [done] });
  try {
    writeFileSync(join(h.base, "raw/props/bench.glb"), glb());
    const r = await h.run();
    assert.equal(r.outcome, "refused");
    assert.match(r.reason ?? "", /--regenerate/);
    assert.equal(h.mock.calls.length, 0);
    const again = await h.runWith({ live: true, regenerate: true });
    assert.equal(again.outcome, "success");
    assert.equal(h.mock.posts().length, 1);
  } finally {
    h.cleanup();
  }
  const g = harness({}, { tasks: [{ ...prior("bench", "success", 30), taskId: "done-1" }] });
  try {
    const r = await g.runWith({ live: true, regenerate: true });
    assert.equal(r.outcome, "stopped");
    assert.match(r.reason ?? "", /bench\.glb is missing/);
    assert.equal(g.mock.calls.length, 0);
  } finally {
    g.cleanup();
  }
});

test("success without credits_consumed records the estimate, never 0", async () => {
  const h = harness({ task: [taskReply("success", { output: { model_url: MODEL_URL } })] });
  try {
    const r = await h.run();
    assert.equal(r.outcome, "success");
    assert.equal(h.ledger().tasks[0]?.credits, 30);
    assert.ok(h.logs.some((l) => l.includes("credits_consumed missing")));
  } finally {
    h.cleanup();
  }
});

test("Retry-After is capped at 60 s", async () => {
  const h = harness({ task: [{ status: 429, body: { code: 2000 }, headers: { "retry-after": "3600" } }, success(30)] });
  try {
    await h.run();
    assert.ok(h.sleeps.includes(60_000));
    assert.ok(!h.sleeps.some((s) => s > 60_000));
  } finally {
    h.cleanup();
  }
});

test("create errors outside 400/401/403/404/422 are unknown outcomes", async () => {
  for (const status of [409, 429, 500]) {
    const h = harness({ create: [{ status, body: { code: 1 }, headers: { "retry-after": "1" } }] });
    try {
      const r = await h.run();
      assert.equal(r.outcome, "stopped");
      assert.equal(h.ledger().tasks[0]?.status, "unknown", String(status));
    } finally {
      h.cleanup();
    }
  }
  const h = harness({ create: [{ status: 422, body: { code: 2002, message: "bad face_limit" } }] });
  try {
    assert.equal((await h.run()).outcome, "stopped");
    assert.deepEqual(h.ledger().tasks, []);
  } finally {
    h.cleanup();
  }
});

test("rejected task: counts its credits toward the cap, skips the missing-file stop and the already-generated refusal", async () => {
  const rejected = { ...prior("bench", "rejected", 30), reason: "failed fit check" };
  const h = harness({ task: [success(30)] }, { tasks: [rejected] });
  try {
    assert.equal(spentCredits([rejected]), 30);
    const r = await h.run();
    assert.equal(r.outcome, "success");
    assert.equal(h.mock.posts().length, 1);
    assert.deepEqual(h.ledger().tasks.map((t) => t.status), ["rejected", "success"]);
    assert.equal(spentCredits(h.ledger().tasks), 60);
  } finally {
    h.cleanup();
  }
});

test("rejected tasks count toward max_attempts", async () => {
  const rej = (n: number) => ({ ...prior("bench", "rejected", 30), taskId: `rej-${n}`, reason: "failed fit check" });
  const h = harness({}, { cfg: { max_attempts: 2 }, tasks: [rej(1), rej(2)] });
  try {
    const r = await h.run();
    assert.equal(r.outcome, "refused");
    assert.match(r.reason ?? "", /max_attempts 2/);
    assert.equal(h.mock.posts().length, 0);
  } finally {
    h.cleanup();
  }
});

test("a rejected ledger task without a reason is an error", () => {
  const h = harness({}, { tasks: [prior("bench", "rejected", 30)] });
  try {
    assert.throws(() => fileLedger(h.ledgerPath), /rejected.*reason/);
  } finally {
    h.cleanup();
  }
});

test("manifest: rejected tasks are listed and charged, model and hash come from the last success", async () => {
  const rejected = { ...prior("bench", "rejected", 30), reason: "failed fit check" };
  const h = harness({ task: [success(30)] }, { tasks: [rejected] });
  try {
    await h.run();
    const t = propProvenance(h.base, "bench").tripo;
    assert.deepEqual(t?.taskIds, ["old-bench-rejected", "task-1"]);
    assert.equal(t?.creditsUsed, 60);
    assert.match(t?.configHash ?? "", /^[0-9a-f]{64}$/);
  } finally {
    h.cleanup();
  }
});
