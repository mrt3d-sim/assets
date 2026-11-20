import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { join } from "node:path";
import { PNG } from "pngjs";
import { Potrace } from "potrace";

export type Vec = [number, number];
export interface Bezier {
  c: boolean;
  v: Vec[];
  i: Vec[];
  o: Vec[];
}
export interface Shape {
  paths: Bezier[];
  bbox: [number, number, number, number];
}
export interface Traced {
  blue: Shape[];
  green: Shape[];
}
export interface LogoRecord {
  url: string;
  downloadedAt: string;
  sha256: string;
  bytes: number;
}
export interface Placement {
  width: number;
  centerX: number;
  top: number;
}

const root = join(import.meta.dirname, "../..");
export const LOGO_PNG = join(root, "raw/brand/mrt-jakarta-logo.png");
export const LOGO_JSON = join(root, "raw/brand/mrt-jakarta-logo.json");

export const LOGO_BLUE: Vec3 = [0x24, 0x47, 0x8c];
export const LOGO_GREEN: Vec3 = [0x4a, 0xab, 0x48];
type Vec3 = [number, number, number];
const WHITE: Vec3 = [255, 255, 255];

const ALPHA_MIN = 128;
const COLOUR_TOLERANCE = 160;
const POTRACE = { turdSize: 8, alphaMax: 1, optCurve: true, optTolerance: 0.4, threshold: 128, blackOnWhite: true } as const;
const DECIMALS = 100;

export const DEFAULT_PLACEMENT: Placement = { width: 400, centerX: 240, top: 96 };

export function logoRecord(): LogoRecord {
  return JSON.parse(readFileSync(LOGO_JSON, "utf8")) as LogoRecord;
}

export function readVerifiedLogo(): Buffer {
  const png = readFileSync(LOGO_PNG);
  const want = logoRecord();
  const got = createHash("sha256").update(png).digest("hex");
  if (got !== want.sha256 || png.length !== want.bytes) {
    throw new Error(`logo sha256/bytes mismatch: got ${got} ${png.length}, want ${want.sha256} ${want.bytes}`);
  }
  return png;
}

function dist2(a: Vec3, b: Vec3): number {
  return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2;
}

function colourMask(img: PNG, target: Vec3): Buffer {
  const out = new PNG({ width: img.width, height: img.height });
  const palette = [LOGO_BLUE, LOGO_GREEN, WHITE];
  for (let p = 0; p < img.data.length; p += 4) {
    const px: Vec3 = [img.data[p], img.data[p + 1], img.data[p + 2]];
    const opaque = img.data[p + 3] > ALPHA_MIN;
    const nearest = palette.reduce((best, c) => (dist2(px, c) < dist2(px, best) ? c : best));
    const hit = opaque && nearest === target && dist2(px, target) <= COLOUR_TOLERANCE ** 2;
    const v = hit ? 0 : 255;
    out.data[p] = v;
    out.data[p + 1] = v;
    out.data[p + 2] = v;
    out.data[p + 3] = 255;
  }
  return PNG.sync.write(out);
}

function potracePath(mask: Buffer): Promise<string> {
  return new Promise((resolve, reject) => {
    const tracer = new Potrace(POTRACE);
    tracer.loadImage(mask, (err) => {
      if (err) return reject(err);
      const tag = tracer.getPathTag("black");
      const d = /\sd="([^"]*)"/.exec(tag);
      if (!d) return reject(new Error("potrace returned no path"));
      resolve(d[1]);
    });
  });
}

type Segment = { kind: "C"; c1: Vec; c2: Vec; to: Vec } | { kind: "L"; to: Vec };
interface RawSubpath {
  start: Vec;
  segments: Segment[];
}

export function parsePathD(d: string): RawSubpath[] {
  const tokens = d.match(/[MCLZ]|-?\d*\.?\d+(?:e[-+]?\d+)?/gi) ?? [];
  const subpaths: RawSubpath[] = [];
  let cur: RawSubpath | null = null;
  let i = 0;
  const num = (): number => {
    const t = tokens[i++];
    if (t === undefined || /[A-Za-z]/.test(t)) throw new Error(`bad path data near token ${i}`);
    return Number(t);
  };
  const pt = (): Vec => [num(), num()];
  let cmd = "";
  while (i < tokens.length) {
    if (/^[MCLZ]$/i.test(tokens[i])) cmd = tokens[i++];
    if (cmd !== cmd.toUpperCase()) throw new Error(`relative command ${cmd} not supported`);
    if (cmd === "M") {
      cur = { start: pt(), segments: [] };
      subpaths.push(cur);
      cmd = "L";
    } else if (cmd === "C") {
      if (!cur) throw new Error("C before M");
      cur.segments.push({ kind: "C", c1: pt(), c2: pt(), to: pt() });
    } else if (cmd === "L") {
      if (!cur) throw new Error("L before M");
      cur.segments.push({ kind: "L", to: pt() });
    } else if (cmd === "Z") {
      cur = null;
    } else {
      throw new Error(`unsupported command ${cmd}`);
    }
  }
  return subpaths;
}

const round = (n: number): number => Math.round(n * DECIMALS) / DECIMALS || 0;

function toBezier(sp: RawSubpath, map: (p: Vec) => Vec, scale: number): Bezier {
  const same = (a: Vec, b: Vec): boolean => Math.abs(a[0] - b[0]) < 1e-6 && Math.abs(a[1] - b[1]) < 1e-6;
  const segs = sp.segments;
  const closesOnStart = segs.length > 0 && same(segs[segs.length - 1].to, sp.start);
  const n = closesOnStart ? segs.length : segs.length + 1;
  const v: Vec[] = [sp.start, ...segs.slice(0, n - 1).map((s) => s.to)];
  const inT: Vec[] = v.map(() => [0, 0]);
  const outT: Vec[] = v.map(() => [0, 0]);
  segs.forEach((s, k) => {
    if (s.kind !== "C") return;
    const a = k;
    const b = (k + 1) % n;
    outT[a] = [s.c1[0] - v[a][0], s.c1[1] - v[a][1]];
    inT[b] = [s.c2[0] - v[b][0], s.c2[1] - v[b][1]];
  });
  const tan = (t: Vec): Vec => [round(t[0] * scale), round(t[1] * scale)];
  return { c: true, v: v.map(map).map(([x, y]) => [round(x), round(y)]), i: inT.map(tan), o: outT.map(tan) };
}

function polygonArea(v: Vec[]): number {
  let a = 0;
  for (let k = 0; k < v.length; k++) {
    const [x1, y1] = v[k];
    const [x2, y2] = v[(k + 1) % v.length];
    a += x1 * y2 - x2 * y1;
  }
  return Math.abs(a) / 2;
}

function insidePolygon(p: Vec, v: Vec[]): boolean {
  let inside = false;
  for (let a = 0, b = v.length - 1; a < v.length; b = a++) {
    const [xa, ya] = v[a];
    const [xb, yb] = v[b];
    if (ya > p[1] !== yb > p[1] && p[0] < ((xb - xa) * (p[1] - ya)) / (yb - ya) + xa) inside = !inside;
  }
  return inside;
}

function bboxOf(paths: Bezier[]): [number, number, number, number] {
  const xs = paths.flatMap((p) => p.v.map((q) => q[0]));
  const ys = paths.flatMap((p) => p.v.map((q) => q[1]));
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}

export function groupSubpaths(beziers: Bezier[]): Shape[] {
  const areas = beziers.map((b) => polygonArea(b.v));
  const containers = beziers.map((b, k) =>
    beziers.map((_, j) => j).filter((j) => j !== k && areas[j] > areas[k] && insidePolygon(b.v[0], beziers[j].v)),
  );
  const outers = beziers.map((_, k) => k).filter((k) => containers[k].length % 2 === 0);
  const shapes = outers.map((k) => ({ outer: k, holes: [] as number[] }));
  beziers.forEach((_, k) => {
    if (containers[k].length % 2 === 0) return;
    const parent = containers[k].reduce((best, j) => (areas[j] < areas[best] ? j : best));
    const owner = shapes.find((s) => s.outer === parent);
    if (!owner) throw new Error(`hole ${k} has no outer contour`);
    owner.holes.push(k);
  });
  return shapes
    .map((s) => {
      const paths = [s.outer, ...s.holes].map((k) => beziers[k]);
      return { paths, bbox: bboxOf(paths) };
    })
    .sort((a, b) => a.bbox[0] - b.bbox[0] || a.bbox[1] - b.bbox[1]);
}

export async function trace(placement: Placement = DEFAULT_PLACEMENT): Promise<Traced> {
  const img = PNG.sync.read(readVerifiedLogo());
  const [blueD, greenD] = await Promise.all([potracePath(colourMask(img, LOGO_BLUE)), potracePath(colourMask(img, LOGO_GREEN))]);
  const blueRaw = parsePathD(blueD);
  const greenRaw = parsePathD(greenD);
  const all = [...blueRaw, ...greenRaw].flatMap((sp) => [sp.start, ...sp.segments.map((s) => s.to)]);
  const minX = Math.min(...all.map((p) => p[0]));
  const maxX = Math.max(...all.map((p) => p[0]));
  const minY = Math.min(...all.map((p) => p[1]));
  const scale = placement.width / (maxX - minX);
  const left = placement.centerX - placement.width / 2;
  const map = (p: Vec): Vec => [left + (p[0] - minX) * scale, placement.top + (p[1] - minY) * scale];
  return {
    blue: groupSubpaths(blueRaw.map((sp) => toBezier(sp, map, scale))),
    green: groupSubpaths(greenRaw.map((sp) => toBezier(sp, map, scale))),
  };
}

export interface LogoParts {
  monogram: Shape[];
  j: Shape[];
  wordmark: Shape[];
}

export function splitLogo(t: Traced): LogoParts {
  const jRight = Math.max(...t.green.map((s) => s.bbox[2]));
  return {
    monogram: t.blue.filter((s) => s.bbox[2] <= jRight),
    j: t.green,
    wordmark: t.blue.filter((s) => s.bbox[2] > jRight),
  };
}
