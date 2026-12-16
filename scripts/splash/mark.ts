import { readFileSync } from "node:fs";
import { join } from "node:path";
import opentype, { type Glyph, type PathCommand } from "opentype.js";
import { groupSubpaths, type Bezier, type Shape, type Vec } from "./shapes.ts";

export const MARK_TEXT = "MRT3D Sim";
// Same pinned Omnibus-Type/Archivo commit as scripts/fetch-font.sh (vendored copy in vendor/fonts, SIL OFL 1.1).
export const FONT_URL =
  "https://raw.githubusercontent.com/Omnibus-Type/Archivo/211127690e8ff106c36c935f7e5e697114cff103/fonts/ttf/Archivo-SemiBold.ttf";
const FONT = join(import.meta.dirname, "../../vendor/fonts/Archivo-SemiBold.ttf");
const DECIMALS = 100;

export interface TextPlacement {
  left: number;
  baseline: number;
  size: number;
}

const round = (n: number): number => Math.round(n * DECIMALS) / DECIMALS || 0;

export function quadToCubic(p0: Vec, q: Vec, p1: Vec): { c1: Vec; c2: Vec } {
  return {
    c1: [p0[0] + (2 / 3) * (q[0] - p0[0]), p0[1] + (2 / 3) * (q[1] - p0[1])],
    c2: [p1[0] + (2 / 3) * (q[0] - p1[0]), p1[1] + (2 / 3) * (q[1] - p1[1])],
  };
}

interface Contour {
  v: Vec[];
  out: Vec[];
  in: Vec[];
}

function contours(commands: PathCommand[]): Contour[] {
  const result: Contour[] = [];
  let cur: Contour | null = null;
  const last = (): Vec => cur!.v[cur!.v.length - 1];
  const push = (to: Vec, c1: Vec, c2: Vec): void => {
    const from = last();
    cur!.out[cur!.out.length - 1] = [c1[0] - from[0], c1[1] - from[1]];
    cur!.v.push(to);
    cur!.in.push([c2[0] - to[0], c2[1] - to[1]]);
    cur!.out.push([0, 0]);
  };
  for (const c of commands) {
    if (c.type === "M") {
      cur = { v: [[c.x, c.y]], out: [[0, 0]], in: [[0, 0]] };
      result.push(cur);
    } else if (c.type === "Z") {
      cur = null;
    } else {
      if (!cur) throw new Error(`${c.type} before M`);
      const to: Vec = [c.x, c.y];
      if (c.type === "L") push(to, last(), to);
      else if (c.type === "Q") {
        const { c1, c2 } = quadToCubic(last(), [c.x1, c.y1], to);
        push(to, c1, c2);
      } else push(to, [c.x1, c.y1], [c.x2, c.y2]);
    }
  }
  return result;
}

function toBezier(k: Contour): Bezier {
  const n = k.v.length;
  const closes = n > 1 && Math.abs(k.v[n - 1][0] - k.v[0][0]) < 1e-6 && Math.abs(k.v[n - 1][1] - k.v[0][1]) < 1e-6;
  const v = closes ? k.v.slice(0, -1) : k.v;
  const inT = closes ? [k.in[n - 1], ...k.in.slice(1, -1)] : k.in;
  const outT = closes ? k.out.slice(0, -1) : k.out;
  const r = (p: Vec): Vec => [round(p[0]), round(p[1])];
  return { c: true, v: v.map(r), i: inT.map(r), o: outT.map(r) };
}

/** Glyph outlines of `text` in Archivo SemiBold as filled shapes (counters kept as holes), sorted by x. */
export function wordmark(text: string, at: TextPlacement): Shape[] {
  const buf = readFileSync(FONT);
  const font = opentype.parse(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength));
  // Glyphs placed from cmap + GPOS kerning, no GSUB: opentype.js 2.0 always runs ccmp and rejects one of Archivo's
  // contextual lookups; "MRT3D Sim" needs no substitution.
  const scale = at.size / font.unitsPerEm;
  const commands: PathCommand[] = [];
  let x = at.left;
  let prev: Glyph | null = null;
  for (const ch of text) {
    const glyph = font.charToGlyph(ch);
    if (prev) x += font.getKerningValue(prev, glyph) * scale;
    commands.push(...glyph.getPath(x, at.baseline, at.size).commands);
    x += (glyph.advanceWidth ?? 0) * scale;
    prev = glyph;
  }
  return groupSubpaths(contours(commands).filter((k) => k.v.length > 2).map(toBezier));
}
