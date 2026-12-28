import { join } from "node:path";
import { Resvg, type ResvgRenderOptions } from "@resvg/resvg-js";
import { loadSourced } from "../lib/sourced.ts";

export type SignKind =
  | "entrance"
  | "exit"
  | "escalator"
  | "stair"
  | "lift"
  | "platform"
  | "station-code"
  | "toilets"
  | "nursing"
  | "prayer"
  | "health"
  | "info";

// Letters, numerals and pictograms, and words on one sign only: badge is one letter A-F, a numeral 1-2, the station code
// "BHI", or empty for a pure pictogram.
export interface Sign {
  id: string;
  kind: SignKind;
  badge: string;
  /** Words between the pictogram and the arrow. */
  text?: string;
  width_m: number;
  height_m: number;
  position: [number, number, number];
  rotation_deg: number;
  /** Directional kinds only: arrow in the sign image. Image right is world (cos r, 0, -sin r) for rotation_deg r. */
  arrow?: "left" | "right" | "ahead";
  /** The same face on the back instead of the plain panel, for a sign that one walks up to from both sides. */
  both_sides?: boolean;
  /** A face of its own on the back. */
  back?: Back;
  source?: string;
  assumption?: string;
}

/** As those see it who come from behind: a pictogram, and an arrow to its left or right with the number of the platform there ("" for none). */
export interface Back {
  kind: Exclude<SignKind, "station-code">;
  left?: string;
  right?: string;
}

export interface Rendered {
  svg: string;
  png: Buffer;
  widthPx: number;
  heightPx: number;
  pxPerMetre: number;
}

const root = join(import.meta.dirname, "..", "..");
// DESIGN Signage: white Archivo semibold, condensed for long names (vendor/fonts, SIL OFL 1.1).
const FONTS = ["Archivo-SemiBold.ttf", "ArchivoCondensed-SemiBold.ttf"].map((f) => join(root, "vendor/fonts", f));
const FAMILY = "Archivo";
const FAMILY_CONDENSED = "Archivo Condensed";
const CONDENSED_FROM_CHARS = 3;

const PANEL = "#111721";
const WHITE = "#FFFFFF";
const RING = "#962523";
// No brand colours on signs (decision 104). Arrows are white; the first-aid square uses a generic safety green (assumption: approximates the ISO 3864-4 safety green, not a brand colour).
const SAFETY_GREEN = "#00843D";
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
    if (DIRECTIONAL.has(s.kind) !== (s.arrow !== undefined) || (s.arrow !== undefined && !(s.arrow in ARROW_DEG))) {
      throw new Error(`${s.id}: arrow (left | right | ahead) is required on directional signs only`);
    }
    if (s.both_sides && (s.arrow === "left" || s.arrow === "right")) throw new Error(`${s.id}: a sign with both_sides cannot point left or right: from behind it would point the other way`);
  }
  return signs;
}

export function renderOptions(widthPx: number): ResvgRenderOptions {
  return {
    font: { fontFiles: FONTS, loadSystemFonts: false, defaultFontFamily: FAMILY },
    fitTo: { mode: "width", value: widthPx },
  };
}

function esc(s: string): string {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

function text(x: number, y: number, size: number, fill: string, body: string, anchor = "start"): string {
  return (
    `<text x="${x}" y="${y}" font-family="${body.length >= CONDENSED_FROM_CHARS ? FAMILY_CONDENSED : FAMILY}" font-weight="600" font-size="${size}" ` +
    `fill="${fill}" text-anchor="${anchor}">${esc(body)}</text>`
  );
}

function roundel(cx: number, cy: number, r: number, code: string): string {
  return (
    `<circle cx="${cx}" cy="${cy}" r="${r}" fill="${WHITE}" stroke="${RING}" stroke-width="${r * 0.2}"/>` +
    text(cx, cy + r * 0.3, r * 0.82, DARK, code, "middle")
  );
}

const ARROW_DEG = { right: 0, left: 180, ahead: -90 } as const;

// Arrow in the a x a box at x (a = h / 2), turned about its centre: right, left, or up (straight ahead).
function arrow(x: number, cy: number, h: number, dir: keyof typeof ARROW_DEG): string {
  const a = h * 0.5;
  return (
    `<path transform="rotate(${ARROW_DEG[dir]} ${x + a / 2} ${cy})" d="M${x} ${cy - a * 0.18}H${x + a * 0.55}V${cy - a * 0.5}L${x + a}  ${cy}L${x + a * 0.55} ${cy + a * 0.5}` +
    `V${cy + a * 0.18}H${x}Z" fill="${WHITE}"/>`
  );
}

// Original pictograms, drawn in a 100 x 100 box, scaled to `s` px at (x, y).
const PICTOGRAMS: Record<Exclude<SignKind, "station-code">, string> = {
  stair: `<path d="M8 88H30V66H52V44H74V22H92V12H66V34H44V56H22V78H8Z"/>`,
  escalator: `<path d="M8 88H24L88 24V10H74L8 76Z"/><circle cx="38" cy="30" r="9"/><path d="M30 44H46V66H30Z"/><path d="M12 92H92V84H12Z"/>`,
  lift: `<path d="M18 6H82V94H18ZM26 14V86H74V14Z"/><path d="M50 22L64 44H36Z"/><path d="M50 78L64 56H36Z"/>`,
  exit: `<path d="M8 8H52V92H8ZM16 16V84H44V16Z"/><path d="M40 44H66V30L92 50L66 70V56H40Z"/>`,
  entrance: `<path d="M8 92V76H28V60H48V44H68V28H92V92Z"/><path d="M22 4L40 26H30V48H14V26H4Z"/>`,
  platform: `<path d="M20 10H80Q88 10 88 18V76H12V18Q12 10 20 10ZM22 20V44H78V20Z"/><circle cx="28" cy="60" r="6"/><circle cx="72" cy="60" r="6"/><path d="M22 80H34L26 94H14ZM66 80H78L86 94H74Z"/>`,
  toilets: `<circle cx="28" cy="16" r="9"/><path d="M18 30H38V62H34V92H22V62H18Z"/><circle cx="72" cy="16" r="9"/><path d="M66 30H78L90 66H80V92H64V66H54Z"/><path d="M48 6H52V94H48Z"/>`,
  nursing: `<path d="M42 6H58V20H42Z"/><path d="M34 24H66V86Q66 94 58 94H42Q34 94 34 86ZM42 40V48H58V40ZM42 56V64H58V56Z"/>`,
  prayer: `<circle cx="38" cy="22" r="9"/><path d="M30 36H48L60 62H76V74H42L36 56V74H24V48Z"/><path d="M12 80H88V88H12Z"/>`,
  health: `<path d="M38 10H62V38H90V62H62V90H38V62H10V38H38Z"/>`,
  info: `<circle cx="50" cy="18" r="11"/><path d="M38 36H60V80H68V92H32V80H40V48H38Z"/>`,
};

function pictogram(kind: Exclude<SignKind, "station-code">, x: number, y: number, s: number): string {
  return `<g transform="translate(${x} ${y}) scale(${s / 100})" fill="${WHITE}">${PICTOGRAMS[kind]}</g>`;
}

function plate(x: number, h: number, badge: string): string {
  const size = h * 0.64;
  return (
    `<rect x="${x}" y="${(h - size) / 2}" width="${size}" height="${size}" rx="${size * 0.12}" fill="${WHITE}"/>` +
    text(x + size / 2, h / 2 + size * 0.34, size * 0.9, DARK, badge, "middle")
  );
}

// One row in the middle of the panel, drawn smaller where the panel is too narrow for it.
function row({ kind, left, right }: Back, w: number, h: number): string {
  const s = h * 0.64;
  const gap = h * 0.18;
  const parts: [width: number, draw: (x: number) => string][] = [[s, (x) => pictogram(kind, x, (h - s) / 2, s)]];
  if (left) parts.unshift([s, (x) => plate(x, h, left)]);
  if (left !== undefined) parts.unshift([h * 0.5, (x) => arrow(x, h / 2, h, "left")]);
  if (right) parts.push([s, (x) => plate(x, h, right)]);
  if (right !== undefined) parts.push([h * 0.5, (x) => arrow(x, h / 2, h, "right")]);
  let x = 0;
  const drawn = parts.map(([width, draw]) => {
    const part = draw(x);
    x += width + gap;
    return part;
  });
  const scale = Math.min(1, (w - h * 0.2) / (x - gap));
  return `<g transform="translate(${(w - (x - gap) * scale) / 2} ${(h * (1 - scale)) / 2}) scale(${scale})">${drawn.join("")}</g>`;
}

const DIRECTIONAL: ReadonlySet<SignKind> = new Set(["entrance", "exit", "escalator", "stair", "lift"]);

function body(sign: Sign, w: number, h: number): string {
  const pad = h * 0.18;
  if (sign.kind === "station-code") {
    const r = Math.min(w, h) * 0.42;
    return roundel(w / 2, h / 2, r, sign.badge);
  }
  if (sign.kind === "health") {
    const s = h - 2 * pad;
    return `<rect x="${(w - s) / 2}" y="${pad}" width="${s}" height="${s}" fill="${SAFETY_GREEN}"/>` + pictogram("health", (w - s * 0.8) / 2, h / 2 - s * 0.4, s * 0.8);
  }
  const pic = h * 0.64;
  if (!DIRECTIONAL.has(sign.kind) && !sign.badge) return pictogram(sign.kind, (w - pic) / 2, (h - pic) / 2, pic);
  const dir = sign.arrow;
  // A left arrow leads the sign, so the pictogram and badge move right by its width plus pad.
  const x0 = dir === "left" ? pad + h * 0.5 : 0;
  let out = pictogram(sign.kind, x0 + pad, (h - pic) / 2, pic);
  if (sign.badge) out += plate(x0 + pad * 2 + pic, h, sign.badge);
  if (sign.text) out += text(x0 + pad * 2 + pic, h / 2 + h * 0.22, h * 0.62, WHITE, sign.text);
  if (dir) out += arrow(dir === "left" ? pad : w - pad - h * 0.5, h / 2, h, dir);
  return out;
}

export function renderSign(sign: Sign): Rendered {
  return render(sign, (w, h) => body(sign, w, h));
}

export function renderBack(sign: Sign, back: Back): Rendered {
  return render(sign, (w, h) => row(back, w, h));
}

function render(sign: Sign, draw: (w: number, h: number) => string): Rendered {
  const ppm = pxPerMetre();
  const widthPx = Math.ceil(Math.ceil(sign.width_m * ppm) / 4) * 4;
  const heightPx = Math.ceil((sign.height_m * widthPx) / sign.width_m);
  const svg =
    `<svg xmlns="http://www.w3.org/2000/svg" width="${widthPx}" height="${heightPx}" viewBox="0 0 ${widthPx} ${heightPx}">` +
    `<rect width="${widthPx}" height="${heightPx}" fill="${PANEL}"/>` +
    draw(widthPx, heightPx) +
    `</svg>`;
  const png = Buffer.from(new Resvg(svg, renderOptions(widthPx)).render().asPng());
  return { svg, png, widthPx, heightPx, pxPerMetre: widthPx / sign.width_m };
}
