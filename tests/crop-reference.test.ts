import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import sharp from "sharp";
import { stringify } from "yaml";
import { propProvenance } from "../scripts/manifest.ts";
import { cropReference } from "../scripts/tripo/crop-reference.ts";
import { estimateCredits, loadPropConfig } from "../scripts/tripo/estimate.ts";

const root = join(import.meta.dirname, "..");
const ORIGINAL_URL = "https://upload.wikimedia.org/wikipedia/commons/e/eb/Jakarta_MRT_front_of_the_train.jpg";
const sha = (b: Uint8Array): string => createHash("sha256").update(b).digest("hex");

async function sourceJpeg(): Promise<Buffer> {
  return sharp({ create: { width: 64, height: 48, channels: 3, background: { r: 40, g: 90, b: 160 } } })
    .jpeg({ quality: 90 })
    .withExif({ IFD0: { Artist: "exif-marker" } })
    .toBuffer();
}

function base(cfgPatch: Record<string, unknown> = {}): string {
  const b = mkdtempSync(join(tmpdir(), "crop-"));
  mkdirSync(join(b, "props"));
  mkdirSync(join(b, "config"));
  mkdirSync(join(b, "raw/reference"), { recursive: true });
  writeFileSync(join(b, "config/budget.yaml"), readFileSync(join(root, "config/budget.yaml")));
  const cfg = { ...(loadPropConfigRaw()), ...cfgPatch };
  writeFileSync(join(b, "props/ratangga-head.yaml"), stringify(cfg));
  return b;
}

function loadPropConfigRaw(): Record<string, unknown> {
  const c = loadPropConfig(root, "ratangga-head") as unknown as Record<string, unknown>;
  return { ...c, crop: { ...(c.crop as object), left: 8, top: 4, width: 32, height: 24, source_sha256: "", sha256: "" } };
}

test("committed ratangga-head config sends the local cropped file and keeps original attribution", () => {
  const cfg = loadPropConfig(root, "ratangga-head");
  const r = cfg.references[0];
  assert.equal(r?.url, "raw/reference/ratangga-head-front.jpg");
  assert.equal(r?.original_url, ORIGINAL_URL);
  assert.equal(r?.page, "https://commons.wikimedia.org/wiki/File:Jakarta_MRT_front_of_the_train.jpg");
  assert.equal(r?.license, "CC BY 4.0");
  assert.equal(r?.author, "VulcanSphere");
  assert.equal(r?.modification, "cropped");
  assert.match(cfg.crop?.source_sha256 ?? "", /^[0-9a-f]{64}$/);
  assert.match(cfg.crop?.sha256 ?? "", /^[0-9a-f]{64}$/);
});

test("cropReference downloads once, verifies the original, crops deterministically and strips metadata", async () => {
  const src = await sourceJpeg();
  const b = base();
  const fetches: string[] = [];
  const fetchImpl = (async (u: string) => {
    fetches.push(String(u));
    return new Response(new Uint8Array(src), { status: 200 });
  }) as unknown as typeof fetch;
  try {
    const patch = (p: Record<string, unknown>): void => {
      const cfg = loadPropConfigRaw();
      writeFileSync(join(b, "props/ratangga-head.yaml"), stringify({ ...cfg, crop: { ...(cfg.crop as object), ...p } }));
    };
    patch({ source_sha256: sha(src) });
    const first = await cropReference(b, "ratangga-head", { fetch: fetchImpl });
    assert.deepEqual(fetches, [ORIGINAL_URL]);
    assert.equal(first.sourceSha256, sha(src));
    const original = readFileSync(join(b, "raw/reference/ratangga-head-original.jpg"));
    assert.equal(sha(original), sha(src), "original kept untouched");
    const out = readFileSync(join(b, "raw/reference/ratangga-head-front.jpg"));
    assert.equal(sha(out), first.sha256);
    const meta = await sharp(out).metadata();
    assert.deepEqual([meta.width, meta.height], [32, 24]);
    assert.equal(meta.exif, undefined, "metadata stripped");

    const second = await cropReference(b, "ratangga-head", { fetch: fetchImpl });
    assert.equal(fetches.length, 1, "no second download");
    assert.equal(second.sha256, first.sha256, "deterministic");

    patch({ source_sha256: sha(src), sha256: "0".repeat(64) });
    await assert.rejects(cropReference(b, "ratangga-head", { fetch: fetchImpl }), /sha256/);
    patch({ source_sha256: "f".repeat(64) });
    await assert.rejects(cropReference(b, "ratangga-head", { fetch: fetchImpl }), /source_sha256/);
  } finally {
    rmSync(b, { recursive: true });
  }
});

test("crop box outside the original is rejected", async () => {
  const src = await sourceJpeg();
  const b = base();
  try {
    writeFileSync(join(b, "raw/reference/ratangga-head-original.jpg"), src);
    const cfg = loadPropConfigRaw();
    writeFileSync(join(b, "props/ratangga-head.yaml"), stringify({ ...cfg, crop: { ...(cfg.crop as object), left: 40, width: 32, source_sha256: sha(src) } }));
    await assert.rejects(cropReference(b, "ratangga-head", { fetch: (async () => { throw new Error("no network"); }) as typeof fetch }), /outside/);
  } finally {
    rmSync(b, { recursive: true });
  }
});

test("manifest attribution for a cropped reference names the original file and the modification", () => {
  const b = base();
  try {
    mkdirSync(join(b, "raw/props"), { recursive: true });
    writeFileSync(join(b, "raw/props/ratangga-head.glb"), "x");
    const task = { taskId: "h1", prop: "ratangga-head", type: "image_to_model", model: "v3.1-20260211", textureModel: "v3.5-20260815", configHash: "h", status: "success", estimate: 50, credits: 50 };
    writeFileSync(join(b, "raw/props/ledger.json"), JSON.stringify({ capCredits: 1800, tasks: [task] }));
    const p = propProvenance(b, "ratangga-head");
    const page = "https://commons.wikimedia.org/wiki/File:Jakarta_MRT_front_of_the_train.jpg";
    assert.deepEqual(p.references, ["https://developers.tripo3d.ai", page]);
    assert.deepEqual(p.tripo?.attribution, [{ url: ORIGINAL_URL, page, license: "CC BY 4.0", author: "VulcanSphere", modification: "cropped" }]);
  } finally {
    rmSync(b, { recursive: true });
  }
});

test("ratangga-head dry run plans an upload of the cropped file at 50 credits per attempt, no network", () => {
  const env = { ...process.env };
  delete env.TRIPO_API_KEY;
  const r = spawnSync(process.execPath, ["scripts/tripo/runner.ts", "--prop", "ratangga-head"], { cwd: root, env, encoding: "utf8" });
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stdout, /estimate 50 credits\/attempt/);
  assert.match(r.stdout, /"input":"<file_token of raw\/reference\/ratangga-head-front\.jpg>"/);
  assert.equal(estimateCredits(loadPropConfig(root, "ratangga-head")), 50);
});

const NOSE_PAGE = "https://commons.wikimedia.org/wiki/File:Jakarta_MRT_front_of_the_train.jpg";

test("ratangga-head-nose: front-only crop of the ratangga-head original, own budget part, 2 attempts", () => {
  const cfg = loadPropConfig(root, "ratangga-head-nose");
  assert.equal(cfg.type, "image_to_model");
  assert.equal(cfg.max_attempts, 2);
  const r = cfg.references[0];
  assert.equal(r?.url, "raw/reference/ratangga-head-nose-front.jpg");
  assert.equal(r?.original_url, ORIGINAL_URL);
  assert.equal(r?.page, NOSE_PAGE);
  assert.deepEqual([r?.license, r?.author, r?.modification], ["CC BY 4.0", "VulcanSphere", "cropped"]);
  assert.equal(cfg.crop?.original, "raw/reference/ratangga-head-original.jpg");
  assert.equal(cfg.crop?.source_sha256, loadPropConfig(root, "ratangga-head").crop?.source_sha256, "same Wikimedia original");
  assert.deepEqual([cfg.crop?.left, cfg.crop?.top, cfg.crop?.width, cfg.crop?.height], [1660, 640, 1020, 1952]);
  assert.equal(sha(readFileSync(join(root, "raw/reference/ratangga-head-nose-front.jpg"))), cfg.crop?.sha256, "committed crop matches its sha256");
  assert.ok(cfg.face_limit <= 20000);
  assert.deepEqual([cfg.orientation.rawFront, cfg.orientation.longAxis], ["-x", "z"]);
});

test("cropReference reads crop.original when set (shared original, no download)", async () => {
  const src = await sourceJpeg();
  const b = mkdtempSync(join(tmpdir(), "crop-nose-"));
  try {
    mkdirSync(join(b, "props"));
    mkdirSync(join(b, "config"));
    mkdirSync(join(b, "raw/reference"), { recursive: true });
    writeFileSync(join(b, "config/budget.yaml"), readFileSync(join(root, "config/budget.yaml")));
    writeFileSync(join(b, "raw/reference/ratangga-head-original.jpg"), src);
    const cfg = loadPropConfig(root, "ratangga-head-nose") as unknown as Record<string, unknown>;
    const crop = { ...(cfg.crop as object), left: 8, top: 4, width: 16, height: 24, source_sha256: sha(src), sha256: "" };
    writeFileSync(join(b, "props/ratangga-head-nose.yaml"), stringify({ ...cfg, crop }));
    const r = await cropReference(b, "ratangga-head-nose", { fetch: (async () => { throw new Error("no network"); }) as unknown as typeof fetch });
    assert.equal(r.original, join(b, "raw/reference/ratangga-head-original.jpg"));
    const meta = await sharp(readFileSync(join(b, "raw/reference/ratangga-head-nose-front.jpg"))).metadata();
    assert.deepEqual([meta.width, meta.height], [16, 24]);
    writeFileSync(join(b, "props/ratangga-head-nose.yaml"), stringify({ ...cfg, crop: { ...crop, original: "raw/reference/ratangga-head-nose-front.jpg" } }));
    assert.throws(() => loadPropConfig(b, "ratangga-head-nose"), /crop\.original must be a raw\/reference\/<name>-original\.jpg/);
  } finally {
    rmSync(b, { recursive: true });
  }
});

test("ratangga-head-nose dry run plans an upload of the nose crop, no network", () => {
  const env = { ...process.env };
  delete env.TRIPO_API_KEY;
  const r = spawnSync(process.execPath, ["scripts/tripo/runner.ts", "--prop", "ratangga-head-nose"], { cwd: root, env, encoding: "utf8" });
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stdout, /"input":"<file_token of raw\/reference\/ratangga-head-nose-front\.jpg>"/);
  assert.match(r.stdout, /max_attempts 2/);
});

test("crop output url equal to the untouched original is rejected", () => {
  const cfg = loadPropConfigRaw();
  const refs = cfg.references as Record<string, unknown>[];
  const b = base({ references: [{ ...refs[0], url: "raw/reference/ratangga-head-original.jpg" }] });
  try {
    assert.throws(() => loadPropConfig(b, "ratangga-head"), /must not be the untouched original/);
  } finally {
    rmSync(b, { recursive: true });
  }
});
