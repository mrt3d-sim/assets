import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { PNG } from "pngjs";
import { AVATAR_COLOURS, AVATAR_PX, LOGO_HEIGHT_PX, avatarProvenance, avatarSvg, brandProvenance, markSvg, renderMarkPng } from "../scripts/splash/brand.ts";
import { FONT_URL } from "../scripts/splash/mark.ts";
import { MARK_COLOURS, MARK_VARIANTS } from "../scripts/splash/logo.ts";

const root = join(import.meta.dirname, "..");
const dir = join(root, "dist/brand");

for (const variant of MARK_VARIANTS) {
  const { ink, accent } = MARK_COLOURS[variant];
  const svg = markSvg(variant);
  const png = renderMarkPng(svg, LOGO_HEIGHT_PX);

  test(`${variant} mark SVG is outlines only, in ink ${ink} and accent ${accent}`, () => {
    assert.ok(!svg.includes("<text") && !svg.includes("<image"), "no text or image elements");
    const fills = [...svg.matchAll(/fill="(#[0-9A-Fa-f]{6})"/g)].map((m) => m[1]!.toUpperCase());
    assert.deepEqual([...new Set(fills)].sort(), [ink, accent].sort());
  });

  test(`${variant} mark PNG is 144 px high, wide enough for a 20 px header`, () => {
    const img = PNG.sync.read(png);
    assert.equal(img.height, LOGO_HEIGHT_PX);
    const aspect = img.width / img.height;
    assert.ok(aspect >= 3 && aspect <= 6, `aspect ${aspect}`);
    const [r, g, b] = [1, 3, 5].map((k) => parseInt(ink.slice(k, k + 2), 16));
    let inked = 0;
    for (let p = 0; p < img.data.length; p += 4) {
      if (img.data[p] === r && img.data[p + 1] === g && img.data[p + 2] === b && img.data[p + 3] === 255) inked++;
    }
    assert.ok(inked > 1000, `opaque ink pixels: ${inked}`);
  });

  test(`${variant} mark renders byte-identically`, () => {
    assert.deepEqual(renderMarkPng(markSvg(variant), LOGO_HEIGHT_PX), png);
  });

  test(`committed dist/brand/logo-${variant} files match a fresh build and the provenance record`, () => {
    assert.ok(existsSync(join(dir, `logo-${variant}.png`)), "run make logo");
    assert.deepEqual(readFileSync(join(dir, `logo-${variant}.png`)), png);
    assert.equal(readFileSync(join(dir, `logo-${variant}.svg`), "utf8"), svg);
    const prov = JSON.parse(readFileSync(join(dir, `logo-${variant}.provenance.json`), "utf8")) as Record<string, unknown>;
    assert.deepEqual(prov, brandProvenance(variant, png));
    assert.equal(prov.font, FONT_URL);
    assert.match(FONT_URL, /Omnibus-Type\/Archivo\/[0-9a-f]{40}\//);
    assert.equal(prov.sha256, createHash("sha256").update(png).digest("hex"));
  });
}

test("avatar: 500 x 500, opaque, ground on every edge, committed file and provenance match a fresh build", () => {
  const png = renderMarkPng(avatarSvg(), AVATAR_PX);
  const img = PNG.sync.read(png);
  assert.deepEqual([img.width, img.height], [AVATAR_PX, AVATAR_PX]);
  const hex = (x: number, y: number): string => `#${img.data.subarray((y * AVATAR_PX + x) * 4, (y * AVATAR_PX + x) * 4 + 4).toString("hex").toUpperCase()}`;
  const margin = 80;
  for (let y = 0; y < AVATAR_PX; y++) {
    for (let x = 0; x < AVATAR_PX; x++) {
      if (Math.min(x, y, AVATAR_PX - 1 - x, AVATAR_PX - 1 - y) < margin) assert.equal(hex(x, y), `${AVATAR_COLOURS.ground}FF`, `${x},${y}`);
    }
  }
  assert.equal(hex(250, 320), `${AVATAR_COLOURS.ink}FF`, "train body");
  assert.deepEqual(readFileSync(join(dir, `avatar-${AVATAR_PX}.png`)), png, "run make logo");
  assert.deepEqual(JSON.parse(readFileSync(join(dir, `avatar-${AVATAR_PX}.provenance.json`), "utf8")), avatarProvenance(png));
});

test("old reversed sign-band mark is gone", () => {
  assert.ok(!existsSync(join(dir, "logo-white.png")) && !existsSync(join(dir, "logo-white.svg")));
});
