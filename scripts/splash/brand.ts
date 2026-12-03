import { createHash } from "node:crypto";
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { Resvg } from "@resvg/resvg-js";
import { roundedRect, trainFront } from "./logo.ts";
import { FONT_URL, MARK_TEXT, wordmark } from "./mark.ts";
import type { Bezier, Vec } from "./shapes.ts";

// Reversed mark for the dark sign bands (DESIGN `--color-sign`): train icon left, "MRT3D Sim" right, green accent bar.
// Layout in mark units (`proposed`); rendered at 144 px high, displayed at 20–24 px.
export const LOGO_HEIGHT_PX = 144;
const LAYOUT = { gap: 24, textSize: 100, baseline: 92, accentGap: 14, accentHeight: 8 } as const;
const ON_SIGN = "#FFFFFF";
const GREEN = "#4AAB48";

const fmt = (n: number): string => String(Math.round(n * 100) / 100);
const pt = ([x, y]: Vec): string => `${fmt(x)} ${fmt(y)}`;

function pathD(b: Bezier, dx: number, dy: number): string {
  const at = (p: Vec): Vec => [p[0] + dx, p[1] + dy];
  const n = b.v.length;
  const seg = (k: number): string => {
    const j = (k + 1) % n;
    const c1: Vec = [b.v[k][0] + b.o[k][0], b.v[k][1] + b.o[k][1]];
    const c2: Vec = [b.v[j][0] + b.i[j][0], b.v[j][1] + b.i[j][1]];
    return `C${pt(at(c1))} ${pt(at(c2))} ${pt(at(b.v[j]))}`;
  };
  const segs = Array.from({ length: b.c ? n : n - 1 }, (_, k) => seg(k));
  return `M${pt(at(b.v[0]))}${segs.join("")}${b.c ? "Z" : ""}`;
}

function bounds(paths: Bezier[]): [number, number, number, number] {
  const xs = paths.flatMap((p) => p.v.map((v) => v[0]));
  const ys = paths.flatMap((p) => p.v.map((v) => v[1]));
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}

/** SVG of the mark; "white" is the reversed version for dark backgrounds. Train cut-outs and counters are holes (evenodd). */
export function markSvg(variant: "white"): string {
  if (variant !== "white") throw new Error(`unknown mark variant ${String(variant)}`);
  const train = trainFront();
  const icon = [...train.body, ...train.headlights];
  const [ix0, iy0, ix1, iy1] = bounds(icon);
  const textLeft = ix1 - ix0 + LAYOUT.gap;
  const glyphs = wordmark(MARK_TEXT, { left: textLeft, baseline: LAYOUT.baseline, size: LAYOUT.textSize });
  const [tx0, , tx1] = bounds(glyphs.flatMap((s) => s.paths));
  const barY = LAYOUT.baseline + LAYOUT.accentGap;
  const bar = roundedRect(tx0, barY, tx1 - tx0, LAYOUT.accentHeight, LAYOUT.accentHeight / 2);
  const width = Math.ceil(tx1);
  const height = Math.ceil(iy1 - iy0);
  const iconD = icon.map((b) => pathD(b, -ix0, -iy0)).join("");
  const textD = glyphs.flatMap((s) => s.paths).map((b) => pathD(b, 0, 0)).join("");
  return [
    `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">`,
    `<path fill="${ON_SIGN}" fill-rule="evenodd" d="${iconD}"/>`,
    `<path fill="${ON_SIGN}" fill-rule="evenodd" d="${textD}"/>`,
    `<path fill="${GREEN}" d="${pathD(bar, 0, 0)}"/>`,
    `</svg>`,
    "",
  ].join("\n");
}

export function renderMarkPng(svg: string, heightPx: number): Buffer {
  return Buffer.from(new Resvg(svg, { fitTo: { mode: "height", value: heightPx }, font: { loadSystemFonts: false } }).render().asPng());
}

export function writeBrand(dir: string): void {
  const svg = markSvg("white");
  const png = renderMarkPng(svg, LOGO_HEIGHT_PX);
  mkdirSync(dir, { recursive: true });
  writeFileSync(join(dir, "logo-white.svg"), svg);
  writeFileSync(join(dir, "logo-white.png"), png);
  const provenance = {
    name: "MRT3D Sim project mark",
    note: "original project mark",
    generator: "scripts/splash/brand.ts",
    font: FONT_URL,
    sha256: createHash("sha256").update(png).digest("hex"),
  };
  writeFileSync(join(dir, "logo-white.provenance.json"), `${JSON.stringify(provenance, null, 2)}\n`);
}

if (import.meta.main) {
  const [dir] = process.argv.slice(2);
  if (!dir) {
    console.error("usage: brand.ts <out-dir>");
    process.exit(2);
  }
  writeBrand(dir);
  console.log(`OK: ${dir}/logo-white.{svg,png,provenance.json}`);
}
