import { join } from "node:path";
import { Resvg, type ResvgRenderOptions } from "@resvg/resvg-js";
import { loadSourced } from "../lib/sourced.ts";

export type SignKind = "station-name" | "exit" | "platform" | "escalator" | "stair";

export interface Sign {
  id: string;
  kind: SignKind;
  text_id: string;
  text_en: string;
  badge: string;
  width_m: number;
  height_m: number;
  position: [number, number, number];
  rotation_deg: number;
  source?: string;
  assumption?: string;
}

export interface Rendered {
  svg: string;
  png: Buffer;
  widthPx: number;
  heightPx: number;
  pxPerMetre: number;
}

const root = join(import.meta.dirname, "..", "..");
const FONT = join(root, "vendor/fonts/Barlow-SemiBold.ttf");

const PANEL = "#111721";
const WHITE = "#FFFFFF";
const MUTED = "#A9B4C4";
const RING = "#962523";
const GREEN = "#4AAB48";
const DARK = "#111721";

export function pxPerMetre(): number {
  const b = loadSourced(join(root, "config/budget.yaml")).plain as { sign_px_per_m: number };
  return b.sign_px_per_m;
}

export function loadSigns(path: string): Sign[] {
  const { plain, issues } = loadSourced(path);
  if (issues.length > 0) throw new Error(issues.join("; "));
  const signs = (plain as { signs: Sign[] }).signs;
  for (const s of signs) {
    if (Boolean(s.source) === Boolean(s.assumption)) throw new Error(`${s.id}: need exactly one of source|assumption`);
  }
  return signs;
}

export function renderOptions(widthPx: number): ResvgRenderOptions {
  return {
    font: { fontFiles: [FONT], loadSystemFonts: false, defaultFontFamily: "Barlow" },
    fitTo: { mode: "width", value: widthPx },
  };
}

function esc(s: string): string {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

function text(x: number, y: number, size: number, fill: string, body: string, anchor = "start"): string {
  return (
    `<text x="${x}" y="${y}" font-family="Barlow" font-weight="600" font-size="${size}" ` +
    `fill="${fill}" text-anchor="${anchor}">${esc(body)}</text>`
  );
}

function roundel(cx: number, cy: number, r: number, code: string): string {
  return (
    `<circle cx="${cx}" cy="${cy}" r="${r}" fill="${WHITE}" stroke="${RING}" stroke-width="${r * 0.2}"/>` +
    text(cx, cy + r * 0.3, r * 0.82, DARK, code, "middle")
  );
}

function arrow(x: number, cy: number, h: number): string {
  const a = h * 0.5;
  return (
    `<path d="M${x} ${cy - a * 0.18}H${x + a * 0.55}V${cy - a * 0.5}L${x + a}  ${cy}L${x + a * 0.55} ${cy + a * 0.5}` +
    `V${cy + a * 0.18}H${x}Z" fill="${GREEN}"/>`
  );
}

// Pictograms are drawn in a 100 x 100 box, scaled to `s` px at (x, y).
const STAIR_PATH = "M8 88H30V66H52V44H74V22H92V12H66V34H44V56H22V78H8Z";
const ESCALATOR_PATH = "M8 88H24L88 24V10H74L8 76Z";

function pictogram(kind: SignKind, x: number, y: number, s: number): string {
  const k = s / 100;
  const g = `<g transform="translate(${x} ${y}) scale(${k})" fill="${WHITE}">`;
  if (kind === "stair") return `${g}<path d="${STAIR_PATH}"/></g>`;
  return (
    `${g}<path d="${ESCALATOR_PATH}"/>` +
    `<circle cx="38" cy="30" r="9"/><path d="M30 44H46V66H30Z"/><path d="M12 92H92V84H12Z"/></g>`
  );
}

function body(sign: Sign, w: number, h: number): string {
  const pad = h * 0.18;
  switch (sign.kind) {
    case "station-name": {
      const r = h * 0.36;
      return roundel(pad + r, h / 2, r, sign.badge) + text(pad * 2 + r * 2, h * 0.64, h * 0.4, WHITE, sign.text_id);
    }
    case "platform": {
      const size = h * 0.8;
      return (
        text(pad, h * 0.78, size, WHITE, sign.badge) +
        text(pad * 2 + size * 0.6, h * 0.48, h * 0.34, WHITE, sign.text_id) +
        text(pad * 2 + size * 0.6, h * 0.8, h * 0.26, MUTED, sign.text_en)
      );
    }
    case "exit":
      return (
        text(pad, h * 0.5, h * 0.4, WHITE, sign.text_id) +
        text(pad, h * 0.84, h * 0.3, MUTED, sign.text_en) +
        arrow(w - pad - h * 0.5, h / 2, h)
      );
    case "escalator":
    case "stair": {
      const pic = h * 0.64;
      const tx = pad * 2 + pic;
      return (
        pictogram(sign.kind, pad, (h - pic) / 2, pic) +
        text(tx, h * 0.5, h * 0.36, WHITE, sign.text_id) +
        text(tx, h * 0.84, h * 0.28, MUTED, sign.text_en)
      );
    }
  }
}

export function renderSign(sign: Sign): Rendered {
  const ppm = pxPerMetre();
  const widthPx = Math.ceil(Math.ceil(sign.width_m * ppm) / 4) * 4;
  const heightPx = Math.ceil((sign.height_m * widthPx) / sign.width_m);
  const svg =
    `<svg xmlns="http://www.w3.org/2000/svg" width="${widthPx}" height="${heightPx}" viewBox="0 0 ${widthPx} ${heightPx}">` +
    `<rect width="${widthPx}" height="${heightPx}" fill="${PANEL}"/>` +
    body(sign, widthPx, heightPx) +
    `</svg>`;
  const png = Buffer.from(new Resvg(svg, renderOptions(widthPx)).render().asPng());
  return { svg, png, widthPx, heightPx, pxPerMetre: widthPx / sign.width_m };
}
