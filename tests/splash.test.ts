import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { strFromU8, unzipSync } from "fflate";
import { LOGO_JSON, LOGO_PNG, splitLogo, trace, type Traced } from "../scripts/splash/trace.ts";
import { buildSplash, packageSplash, splashProvenance, type Lottie } from "../scripts/splash/build.ts";
import { layerPose } from "../scripts/splash/sample.ts";

const root = join(import.meta.dirname, "..");
const LOGO_URL = "https://www.jakartamrt.co.id/assets/logo-Dyhr3-Ve.png";
const ALLOWED = ["#24478C", "#4AAB48", "#F5C662"];

const traced: Traced = await trace();
const lottie: Lottie = buildSplash(traced);
const packed = await packageSplash(lottie);

function walk(node: unknown, visit: (o: Record<string, unknown>) => void): void {
  if (Array.isArray(node)) node.forEach((n) => walk(n, visit));
  else if (node && typeof node === "object") {
    visit(node as Record<string, unknown>);
    Object.values(node).forEach((n) => walk(n, visit));
  }
}

function hexToRgb(hex: string): number[] {
  return [1, 3, 5].map((k) => parseInt(hex.slice(k, k + 2), 16) / 255);
}

test("logo PNG matches its recorded sha256, bytes and public URL", () => {
  const rec = JSON.parse(readFileSync(LOGO_JSON, "utf8")) as { url: string; downloadedAt: string; sha256: string; bytes: number };
  const png = readFileSync(LOGO_PNG);
  assert.equal(rec.url, LOGO_URL);
  assert.equal(rec.downloadedAt, "2026-11-20");
  assert.equal(createHash("sha256").update(png).digest("hex"), rec.sha256);
  assert.equal(png.length, rec.bytes);
});

test("trace: >= 2 blue and >= 1 green closed shapes inside the 480 artboard", () => {
  const parts = splitLogo(traced);
  assert.ok(traced.blue.length >= 2, `blue shapes: ${traced.blue.length}`);
  assert.ok(parts.monogram.length >= 1, `monogram shapes: ${parts.monogram.length}`);
  assert.ok(parts.j.length >= 1, `green shapes: ${parts.j.length}`);
  assert.ok(parts.wordmark.length >= 10, `wordmark shapes: ${parts.wordmark.length}`);
  assert.deepEqual(
    { monogram: parts.monogram.length, j: parts.j.length, wordmark: parts.wordmark.length },
    { monogram: 1, j: 1, wordmark: 11 },
    "official logo: joined monogram, one J, 10 letters + j dot",
  );
  for (const s of [...traced.blue, ...traced.green]) {
    for (const p of s.paths) {
      assert.equal(p.c, true);
      assert.equal(p.v.length, p.i.length);
      assert.equal(p.v.length, p.o.length);
      for (const [x, y] of p.v) assert.ok(x >= 0 && x <= 480 && y >= 0 && y <= 480, `vertex ${x},${y} outside`);
    }
  }
  const xs = traced.blue.map((s) => s.bbox[0]);
  assert.deepEqual(xs, [...xs].sort((a, b) => a - b), "blue shapes sorted by bbox x");
});

test("trace: letters with counters keep their holes in the same shape", () => {
  const withHoles = splitLogo(traced).wordmark.filter((s) => s.paths.length > 1);
  assert.ok(withHoles.length >= 3, `wordmark shapes with holes: ${withHoles.length} (expect the three "a")`);
});

test("trace is deterministic", async () => {
  assert.deepEqual(await trace(), traced);
});

test("lottie: artboard, frame rate, range and markers", () => {
  assert.equal(lottie.w, 480);
  assert.equal(lottie.h, 480);
  assert.equal(lottie.fr, 30);
  assert.equal(lottie.ip, 0);
  assert.equal(lottie.op, 135);
  assert.deepEqual(lottie.markers, [
    { cm: "intro", tm: 0, dr: 72 },
    { cm: "loop", tm: 72, dr: 48 },
    { cm: "outro", tm: 120, dr: 15 },
  ]);
});

test("lottie: no gradients, solid layers or effects", () => {
  walk(lottie, (o) => {
    assert.ok(o.ty !== "gf" && o.ty !== "gs", `gradient ${String(o.ty)} present`);
    assert.ok(!("sc" in o), "solid layer colour present");
    assert.ok(o.ty !== 1, "solid layer present");
    assert.ok(!("ef" in o), "effects present");
  });
});

test("lottie: every colour property is static and a brand colour", () => {
  const allowed = ALLOWED.map(hexToRgb);
  let count = 0;
  walk(lottie, (o) => {
    const c = o.c;
    if (!c || typeof c !== "object" || Array.isArray(c) || !("k" in c)) return;
    const prop = c as { a?: unknown; k: unknown };
    assert.equal(prop.a, 0, `animated colour on ${String(o.ty)}`);
    assert.ok(
      Array.isArray(prop.k) && (prop.k.length === 3 || prop.k.length === 4) && prop.k.every((v) => typeof v === "number"),
      `colour-shaped value expected, got ${JSON.stringify(prop.k)}`,
    );
    const k = prop.k as number[];
    count++;
    assert.ok(
      allowed.some((rgb) => rgb.every((v, j) => Math.abs(v - k[j]) <= 1 / 255)),
      `colour ${JSON.stringify(k)} not in ${ALLOWED.join(", ")}`,
    );
  });
  assert.ok(count > 0);
});

test("lottie: no images, no text layers, no disclaimer text", () => {
  const assets = (lottie.assets ?? []) as Record<string, unknown>[];
  assert.ok(assets.every((a) => !("p" in a) && !("u" in a)), "image asset present");
  walk(lottie, (o) => assert.notEqual(o.ty, 5, "text layer present"));
  walk(lottie, (o) => assert.notEqual(o.ty, 2, "image layer present"));
  const text = JSON.stringify(lottie);
  assert.ok(!text.includes("Concept/demo") && !text.includes("Konsep/demo"));
});

test("dotLottie: manifest lists animation splash with the built JSON", () => {
  const files = unzipSync(packed);
  const manifest = JSON.parse(strFromU8(files["manifest.json"])) as { animations: { id: string }[] };
  assert.deepEqual(manifest.animations.map((a) => a.id), ["splash"]);
  const anim = Object.keys(files).find((k) => /(^|\/)splash\.json$/.test(k));
  assert.ok(anim, `no splash.json in ${Object.keys(files).join(", ")}`);
  assert.deepEqual(JSON.parse(strFromU8(files[anim])), lottie);
  for (const [name, bytes] of Object.entries(files)) {
    const text = strFromU8(bytes);
    assert.ok(!text.includes("Concept/demo") && !text.includes("Konsep/demo"), `disclaimer text in ${name}`);
  }
});

test("dotLottie: within the 300,000 byte hard limit", () => {
  assert.ok(packed.byteLength <= 300_000, `${packed.byteLength} bytes`);
});

test("splash meets 60 KB target", () => {
  assert.ok(packed.byteLength <= 60 * 1024, `${packed.byteLength} bytes`);
});

test("dotLottie packaging is byte-identical across builds", async () => {
  await new Promise((r) => setTimeout(r, 1100));
  assert.deepEqual(Buffer.from(await packageSplash(buildSplash(await trace()))), Buffer.from(packed));
});

test("loop is seamless: dot layer pose at frame 120 equals frame 72", () => {
  const dot = lottie.assets?.flatMap((a) => (a.layers ?? []) as Record<string, unknown>[]).find((l) => l.nm === "dot");
  assert.ok(dot, "dot layer");
  assert.deepEqual(layerPose(dot, 120), layerPose(dot, 72));
  assert.notDeepEqual(layerPose(dot, 96), layerPose(dot, 72), "dot moves during the loop");
});

test("provenance names the generator and the logo record", () => {
  const rec = JSON.parse(readFileSync(LOGO_JSON, "utf8")) as { sha256: string };
  assert.deepEqual(splashProvenance(), {
    generator: "splash-script",
    references: [LOGO_URL],
    logo: { url: LOGO_URL, downloadedAt: "2026-11-20", sha256: rec.sha256 },
  });
});

test("committed dist/splash.lottie matches a fresh build", () => {
  const dist = join(root, "dist/splash.lottie");
  assert.ok(existsSync(dist), "run make splash");
  assert.deepEqual(readFileSync(dist), Buffer.from(packed));
});
