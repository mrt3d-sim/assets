import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { strFromU8, unzipSync } from "fflate";
import { FONT_URL } from "../scripts/splash/mark.ts";
import { buildSplash, packageSplash, splashFile, splashProvenance, type Lottie } from "../scripts/splash/build.ts";
import { MARK_COLOURS, MARK_VARIANTS } from "../scripts/splash/logo.ts";
import { layerPose } from "../scripts/splash/sample.ts";

const root = join(import.meta.dirname, "..");

const lottie: Lottie = buildSplash("light");
const packed = await packageSplash(lottie);
const dark: Lottie = buildSplash("dark");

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

function layerNames(): string[] {
  return (lottie.assets ?? []).flatMap((a) => ((a.layers ?? []) as { nm: string }[]).map((l) => l.nm));
}

test("splash shapes come from the original project mark", () => {
  const names = layerNames();
  for (const nm of ["mark-mrt3d", "mark-accent", "mark-sim", "train", "track", "dot"]) assert.ok(names.includes(nm), `layer ${nm}`);
  assert.ok(names.every((nm) => !nm.startsWith("logo")), `old logo layer in ${names.join(", ")}`);
});

test("mark shapes sit inside the 480 artboard", () => {
  const layers = (lottie.assets ?? []).flatMap((a) => (a.layers ?? []) as { nm: string }[]).filter((l) => l.nm.startsWith("mark-"));
  assert.equal(layers.length, 3);
  walk(layers, (o) => {
    if (o.ty !== "sh") return;
    const k = (o.ks as { k: { v: number[][] } }).k;
    for (const [x, y] of k.v) assert.ok(x >= 0 && x <= 480 && y >= 0 && y <= 480, `vertex ${x},${y} outside`);
  });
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

function colours(l: Lottie): number[][] {
  const out: number[][] = [];
  walk(l, (o) => {
    const c = o.c;
    if (!c || typeof c !== "object" || Array.isArray(c) || !("k" in c)) return;
    const prop = c as { a?: unknown; k: unknown };
    assert.equal(prop.a, 0, `animated colour on ${String(o.ty)}`);
    assert.ok(
      Array.isArray(prop.k) && (prop.k.length === 3 || prop.k.length === 4) && prop.k.every((v) => typeof v === "number"),
      `colour-shaped value expected, got ${JSON.stringify(prop.k)}`,
    );
    out.push(prop.k as number[]);
  });
  return out;
}

for (const variant of MARK_VARIANTS) {
  test(`lottie ${variant}: every colour is static and the variant's ink or accent, both used`, () => {
    const { ink, accent } = MARK_COLOURS[variant];
    const found = colours(buildSplash(variant));
    const match = (hex: string) => (k: number[]) => hexToRgb(hex).every((v, j) => Math.abs(v - k[j]!) <= 1 / 255);
    assert.ok(found.every((k) => match(ink)(k) || match(accent)(k)), `${variant}: colour outside ${ink}, ${accent}`);
    assert.ok(found.some(match(ink)) && found.some(match(accent)), `${variant}: both colours used`);
  });
}

test("design colour sets and no removed brand-sampled colour (decision 104)", () => {
  assert.deepEqual(MARK_COLOURS, { light: { ink: "#161C1B", accent: "#086A71" }, dark: { ink: "#E5ECE9", accent: "#5BC4C9" } });
  for (const l of [lottie, dark]) {
    for (const hex of ["#24478C", "#4AAB48", "#F5C662"]) {
      assert.ok(colours(l).every((k) => !hexToRgb(hex).every((v, j) => Math.abs(v - k[j]!) <= 1 / 255)), hex);
    }
  }
});

test("light and dark differ only in colour", () => {
  const strip = (l: Lottie) => JSON.stringify(l, (k, v: unknown) => (k === "c" ? null : v));
  assert.equal(strip(dark), strip(lottie));
  assert.notDeepEqual(dark, lottie);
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
  assert.deepEqual(Buffer.from(await packageSplash(buildSplash("light"))), Buffer.from(packed));
});

test("loop is seamless: dot layer pose at frame 120 equals frame 72", () => {
  const dot = lottie.assets?.flatMap((a) => (a.layers ?? []) as Record<string, unknown>[]).find((l) => l.nm === "dot");
  assert.ok(dot, "dot layer");
  assert.deepEqual(layerPose(dot, 120), layerPose(dot, 72));
  assert.notDeepEqual(layerPose(dot, 96), layerPose(dot, 72), "dot moves during the loop");
});

test("provenance names the generator, the font and the original mark", () => {
  const p = splashProvenance() as { generator: string; references: string[]; logo: { mark: string; script: string; sha256: string } };
  assert.equal(p.generator, "splash-script");
  assert.deepEqual(p.references, [FONT_URL]);
  assert.equal(p.logo.mark, "original project mark");
  assert.equal(p.logo.script, "scripts/splash/mark.ts");
  assert.match(p.logo.sha256, /^[0-9a-f]{64}$/);
  assert.deepEqual(splashProvenance(), p, "deterministic");
});

test("committed dist/splash-{light,dark}.lottie match a fresh build", async () => {
  for (const variant of MARK_VARIANTS) {
    const dist = join(root, "dist", splashFile(variant));
    assert.ok(existsSync(dist), "run make splash");
    assert.deepEqual(readFileSync(dist), Buffer.from(await packageSplash(buildSplash(variant))), variant);
  }
  assert.ok(!existsSync(join(root, "dist/splash.lottie")), "old single-variant splash removed");
});
