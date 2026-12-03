import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { PNG } from "pngjs";
import { LOGO_HEIGHT_PX, markSvg, renderMarkPng } from "../scripts/splash/brand.ts";
import { FONT_URL } from "../scripts/splash/mark.ts";

const root = join(import.meta.dirname, "..");
const svg = markSvg("white");
const png = renderMarkPng(svg, LOGO_HEIGHT_PX);

test("reversed mark SVG is outlines only, in white and brand green", () => {
  assert.ok(!svg.includes("<text") && !svg.includes("<image"), "no text or image elements");
  const fills = [...svg.matchAll(/fill="(#[0-9A-Fa-f]{6})"/g)].map((m) => m[1].toUpperCase());
  assert.ok(fills.length > 0);
  assert.deepEqual([...new Set(fills)].sort(), ["#4AAB48", "#FFFFFF"]);
});

test("reversed mark PNG is 144 px high, wide enough for a 20 px sign band", () => {
  const img = PNG.sync.read(png);
  assert.equal(LOGO_HEIGHT_PX, 144);
  assert.equal(img.height, 144);
  const aspect = img.width / img.height;
  assert.ok(aspect >= 3 && aspect <= 5.5, `aspect ${aspect}`);
  let white = 0;
  for (let p = 0; p < img.data.length; p += 4) {
    if (img.data[p] === 255 && img.data[p + 1] === 255 && img.data[p + 2] === 255 && img.data[p + 3] === 255) white++;
  }
  assert.ok(white > 1000, `opaque white pixels: ${white}`);
});

test("reversed mark renders byte-identically", () => {
  assert.deepEqual(renderMarkPng(markSvg("white"), LOGO_HEIGHT_PX), png);
});

test("committed dist/brand files match a fresh build and the provenance record", () => {
  const dir = join(root, "dist/brand");
  assert.ok(existsSync(join(dir, "logo-white.png")), "run make logo");
  assert.deepEqual(readFileSync(join(dir, "logo-white.png")), png);
  assert.equal(readFileSync(join(dir, "logo-white.svg"), "utf8"), svg);
  const prov = JSON.parse(readFileSync(join(dir, "logo-white.provenance.json"), "utf8")) as Record<string, string>;
  assert.deepEqual(prov, {
    name: "MRT3D Sim project mark",
    note: "original project mark",
    generator: "scripts/splash/brand.ts",
    font: FONT_URL,
    sha256: createHash("sha256").update(png).digest("hex"),
  });
});
