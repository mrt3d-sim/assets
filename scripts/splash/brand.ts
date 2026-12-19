import { createHash } from "node:crypto";
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { Resvg } from "@resvg/resvg-js";
import { MARK_COLOURS, MARK_VARIANTS, roundedRect, trainFront, type MarkVariant } from "./logo.ts";
import { FONT_URL, MARK_TEXT, wordmark } from "./mark.ts";
import type { Bezier, Vec } from "./shapes.ts";

// Header mark (DESIGN Identity): train icon left, "MRT3D Sim" right in ink, accent bar under the wordmark.
// "light" is for light grounds, "dark" for dark grounds. Layout in mark units (`proposed`); rendered 144 px high, shown ≥ 20 px.
export const LOGO_HEIGHT_PX = 144;
const LAYOUT = { gap: 24, textSize: 100, baseline: 92, accentGap: 14, accentHeight: 8 } as const;

// Organisation avatar: the mark's train front and accent bar, without the wordmark (unreadable at 40 px), in --on-accent
// on a solid --accent ground (platform design/tokens.css, light). Wide margins (`proposed`): GitHub rounds the corners.
export const AVATAR_PX = 500;
export const AVATAR_COLOURS = { ground: MARK_COLOURS.light.accent, ink: "#FFFFFF" } as const;
const AVATAR = { side: 220, barGap: 14, barHeight: 10 } as const;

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

/** Train front outlines shifted to the origin, with their size. */
function trainIcon(dx = 0, dy = 0): { d: string; width: number; height: number } {
  const train = trainFront();
  const icon = [...train.body, ...train.headlights];
  const [x0, y0, x1, y1] = bounds(icon);
  return { d: icon.map((b) => pathD(b, dx - x0, dy - y0)).join(""), width: x1 - x0, height: y1 - y0 };
}

/** SVG of the mark in the variant's ink + accent. Train cut-outs and counters are holes (evenodd). */
export function markSvg(variant: MarkVariant): string {
  const colours = MARK_COLOURS[variant];
  if (!colours) throw new Error(`unknown mark variant ${String(variant)}`);
  const icon = trainIcon();
  const textLeft = icon.width + LAYOUT.gap;
  const glyphs = wordmark(MARK_TEXT, { left: textLeft, baseline: LAYOUT.baseline, size: LAYOUT.textSize });
  const [tx0, , tx1] = bounds(glyphs.flatMap((s) => s.paths));
  const barY = LAYOUT.baseline + LAYOUT.accentGap;
  const bar = roundedRect(tx0, barY, tx1 - tx0, LAYOUT.accentHeight, LAYOUT.accentHeight / 2);
  const width = Math.ceil(tx1);
  const height = Math.ceil(icon.height);
  const textD = glyphs.flatMap((s) => s.paths).map((b) => pathD(b, 0, 0)).join("");
  return [
    `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">`,
    `<path fill="${colours.ink}" fill-rule="evenodd" d="${icon.d}"/>`,
    `<path fill="${colours.ink}" fill-rule="evenodd" d="${textD}"/>`,
    `<path fill="${colours.accent}" d="${pathD(bar, 0, 0)}"/>`,
    `</svg>`,
    "",
  ].join("\n");
}

export function avatarSvg(): string {
  const { side, barGap, barHeight } = AVATAR;
  const { width, height } = trainIcon();
  const left = (side - width) / 2;
  const top = (side - height - barGap - barHeight) / 2;
  const bar = roundedRect(left, top + height + barGap, width, barHeight, barHeight / 2);
  return [
    `<svg xmlns="http://www.w3.org/2000/svg" width="${side}" height="${side}" viewBox="0 0 ${side} ${side}">`,
    `<rect width="${side}" height="${side}" fill="${AVATAR_COLOURS.ground}"/>`,
    `<path fill="${AVATAR_COLOURS.ink}" fill-rule="evenodd" d="${trainIcon(left, top).d}"/>`,
    `<path fill="${AVATAR_COLOURS.ink}" d="${pathD(bar, 0, 0)}"/>`,
    `</svg>`,
    "",
  ].join("\n");
}

export function renderMarkPng(svg: string, heightPx: number): Buffer {
  return Buffer.from(new Resvg(svg, { fitTo: { mode: "height", value: heightPx }, font: { loadSystemFonts: false } }).render().asPng());
}

export function writeBrand(dir: string): void {
  mkdirSync(dir, { recursive: true });
  for (const variant of MARK_VARIANTS) {
    const svg = markSvg(variant);
    const png = renderMarkPng(svg, LOGO_HEIGHT_PX);
    writeFileSync(join(dir, `logo-${variant}.svg`), svg);
    writeFileSync(join(dir, `logo-${variant}.png`), png);
    writeFileSync(join(dir, `logo-${variant}.provenance.json`), `${JSON.stringify(brandProvenance(variant, png), null, 2)}\n`);
  }
  const avatar = renderMarkPng(avatarSvg(), AVATAR_PX);
  writeFileSync(join(dir, `avatar-${AVATAR_PX}.png`), avatar);
  writeFileSync(join(dir, `avatar-${AVATAR_PX}.provenance.json`), `${JSON.stringify(avatarProvenance(avatar), null, 2)}\n`);
}

export function avatarProvenance(png: Buffer): Record<string, unknown> {
  return {
    name: "MRT3D Sim project mark",
    note: "original project mark, train front and accent bar without the wordmark",
    variant: "avatar",
    ground: "solid, for light and dark pages",
    colours: AVATAR_COLOURS,
    generator: "scripts/splash/brand.ts",
    sha256: createHash("sha256").update(png).digest("hex"),
  };
}

export function brandProvenance(variant: MarkVariant, png: Buffer): Record<string, unknown> {
  return {
    name: "MRT3D Sim project mark",
    note: "original project mark",
    variant,
    ground: variant === "light" ? "light grounds" : "dark grounds",
    colours: MARK_COLOURS[variant],
    generator: "scripts/splash/brand.ts",
    font: FONT_URL,
    fontLicence: "SIL Open Font License 1.1 (vendor/fonts/OFL.txt)",
    sha256: createHash("sha256").update(png).digest("hex"),
  };
}

if (import.meta.main) {
  const [dir] = process.argv.slice(2);
  if (!dir) {
    console.error("usage: brand.ts <out-dir>");
    process.exit(2);
  }
  writeBrand(dir);
  console.log(`OK: ${dir}/logo-{${MARK_VARIANTS.join(",")}}.{svg,png,provenance.json}, ${dir}/avatar-${AVATAR_PX}.{png,provenance.json}`);
}
