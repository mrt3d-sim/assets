import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { createHash } from "node:crypto";
import { DotLottie } from "@dotlottie/dotlottie-js";
import { unzipSync, zipSync } from "fflate";
import { DOT_RADIUS, MARK, MARK_COLOURS, MARK_VARIANTS, TRACK, circle, roundedRect, trackLine, trainFront, type MarkVariant } from "./logo.ts";
import { FONT_URL, MARK_TEXT, wordmark } from "./mark.ts";
import type { Bezier, Shape } from "./shapes.ts";

export interface Lottie {
  v: string;
  nm: string;
  fr: number;
  ip: number;
  op: number;
  w: number;
  h: number;
  ddd: 0;
  assets?: { id: string; nm?: string; layers?: Record<string, unknown>[]; [k: string]: unknown }[];
  layers: Record<string, unknown>[];
  markers: { cm: string; tm: number; dr: number }[];
}

const SIZE = 480;
const FR = 30;
const OP = 135;
interface Colours {
  ink: string;
  accent: string;
}

// Timeline in frames (DESIGN "Splash" segments and composition).
const T = {
  mrt3d: [0, 24],
  accent: [24, 36],
  track: [36, 60],
  train: [36, 60],
  trainVisible: 42,
  sim: [60, 72],
  loop: [72, 120],
  dotFadeIn: 78,
  dotFadeOut: 110,
  dotEnd: 116,
  dotReset: 118,
  outro: [120, 135],
} as const;
const TRAIN_ENTRY_OFFSET = -320;
const REVEAL_PAD = 2;
// fflate writes DOS local time; a local-time Date keeps the zip bytes identical in every time zone.
const ZIP_MTIME = new Date(2026, 10, 20, 12, 0, 0);

type Json = Record<string, unknown>;
const EASE_OUT = { o: { x: [0.33], y: [0] }, i: { x: [0.2], y: [1] } };
const LINEAR = { o: { x: [0], y: [0] }, i: { x: [1], y: [1] } };

const stat = (k: unknown): Json => ({ a: 0, k });
const anim = (keys: [number, number[]][], easing: Json = EASE_OUT): Json => ({
  a: 1,
  k: keys.map(([t, s], n) => (n < keys.length - 1 ? { t, s, ...easing } : { t, s })),
});

function rgba(hex: string): number[] {
  return [1, 3, 5].map((k) => Math.round((parseInt(hex.slice(k, k + 2), 16) / 255) * 10000) / 10000).concat(1);
}

function transform(extra: Json = {}): Json {
  return { o: stat(100), r: stat(0), p: stat([0, 0, 0]), a: stat([0, 0, 0]), s: stat([100, 100, 100]), ...extra };
}

const groupTransform = (): Json => ({ ty: "tr", p: stat([0, 0]), a: stat([0, 0]), s: stat([100, 100]), r: stat(0), o: stat(100) });
const path = (b: Bezier): Json => ({ ty: "sh", ks: stat({ i: b.i, o: b.o, v: b.v, c: b.c }) });
const fill = (hex: string): Json => ({ ty: "fl", c: stat(rgba(hex)), o: stat(100), r: 2 });

function group(nm: string, paths: Bezier[], hex: string): Json {
  return { ty: "gr", nm, it: [...paths.map(path), fill(hex), groupTransform()] };
}

function shapeLayer(ind: number, nm: string, shapes: Json[], ks: Json = transform(), extra: Json = {}): Json {
  return { ddd: 0, ind, ty: 4, nm, sr: 1, ks, ao: 0, shapes, ip: 0, op: OP, st: 0, bm: 0, ...extra };
}

function bboxOf(shapes: Shape[]): [number, number, number, number] {
  return [
    Math.min(...shapes.map((s) => s.bbox[0])) - REVEAL_PAD,
    Math.min(...shapes.map((s) => s.bbox[1])) - REVEAL_PAD,
    Math.max(...shapes.map((s) => s.bbox[2])) + REVEAL_PAD,
    Math.max(...shapes.map((s) => s.bbox[3])) + REVEAL_PAD,
  ];
}

function rectPath(x0: number, y0: number, x1: number, y1: number): Json {
  const z = [0, 0];
  return { i: [z, z, z, z], o: [z, z, z, z], v: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], c: true };
}

/** Rectangle mask that grows left to right over the layer's shapes. */
function revealMask(shapes: Shape[], [t0, t1]: readonly [number, number]): Json {
  const [x0, y0, x1, y1] = bboxOf(shapes);
  return {
    inv: false,
    mode: "a",
    nm: "reveal",
    o: stat(100),
    x: stat(0),
    pt: {
      a: 1,
      k: [
        { t: t0, s: [rectPath(x0, y0, x0, y1)], o: { x: 0.33, y: 0 }, i: { x: 0.2, y: 1 } },
        { t: t1, s: [rectPath(x0, y0, x1, y1)] },
      ],
    },
  };
}

function revealLayer(ind: number, nm: string, shapes: Shape[], hex: string, window: readonly [number, number]): Json {
  return shapeLayer(
    ind,
    nm,
    shapes.map((s, k) => group(`${nm}-${k}`, s.paths, hex)),
    transform(),
    { hasMask: true, masksProperties: [revealMask(shapes, window)] },
  );
}

// DESIGN Splash composition: accent track line and bar; ink wordmark and train body; the loop dot is ink so it reads on the track.
function trackLayer(ind: number, c: Colours): Json {
  const stroke = { ty: "st", c: stat(rgba(c.accent)), o: stat(100), w: stat(TRACK.width), lc: 2, lj: 2, ml: 4 };
  const trim = { ty: "tm", s: stat(0), e: anim([[T.track[0], [0]], [T.track[1], [100]]]), o: stat(0), m: 1 };
  return shapeLayer(ind, "track", [{ ty: "gr", nm: "track-line", it: [path(trackLine()), trim, stroke, groupTransform()] }]);
}

function trainLayer(ind: number, c: Colours): Json {
  const train = trainFront();
  const p = anim([[T.train[0], [TRAIN_ENTRY_OFFSET, 0, 0]], [T.train[1], [0, 0, 0]]]);
  const o = anim([[T.train[0], [0]], [T.trainVisible, [100]]], LINEAR);
  return shapeLayer(ind, "train", [group("headlights", train.headlights, c.accent), group("body", train.body, c.ink)], transform({ o, p }));
}

function dotLayer(ind: number, c: Colours): Json {
  const start = [TRACK.x0, TRACK.y, 0];
  const end = [TRACK.x1, TRACK.y, 0];
  const [l0, l1] = T.loop;
  const o = anim(
    [[l0, [0]], [T.dotFadeIn, [100]], [T.dotFadeOut, [100]], [T.dotEnd, [0]]],
    LINEAR,
  );
  const p = {
    a: 1,
    k: [
      { t: l0, s: start, ...LINEAR },
      { t: T.dotEnd, s: end, h: 1 },
      { t: T.dotReset, s: start },
    ],
  };
  if (T.dotReset >= l1) throw new Error("dot must reset before the loop ends");
  return shapeLayer(ind, "dot", [group("dot", [circle(0, 0, DOT_RADIUS)], c.ink)], transform({ o, p }));
}

function fadeLayer(ind: number, nm: string, shapes: Shape[], hex: string, [t0, t1]: readonly [number, number]): Json {
  const o = anim([[t0, [0]], [t1, [100]]]);
  return shapeLayer(ind, nm, shapes.map((s, k) => group(`${nm}-${k}`, s.paths, hex)), transform({ o }));
}

export interface SplashMark {
  mrt3d: Shape[];
  sim: Shape[];
  accent: Shape[];
}

/** "MRT3D Sim" centred on the artboard above the train, with an accent bar under it (`proposed`). */
export function splashMark(): SplashMark {
  const probe = wordmark(MARK_TEXT, { left: 0, baseline: 0, size: 100 });
  const [x0, , x1] = boundsOf(probe);
  const size = Math.round((MARK.width / (x1 - x0)) * 100 * 100) / 100;
  const left = MARK.centerX - (MARK.width / 2) - (x0 * size) / 100;
  const shapes = wordmark(MARK_TEXT, { left, baseline: MARK.baseline, size });
  const split = wordmark("MRT3D", { left: 0, baseline: 0, size: 100 }).length;
  const [ax0, , ax1] = boundsOf(shapes);
  const bar = roundedRect(ax0, MARK.baseline + MARK.accentGap, ax1 - ax0, MARK.accentHeight, MARK.accentHeight / 2);
  return { mrt3d: shapes.slice(0, split), sim: shapes.slice(split), accent: [{ paths: [bar], bbox: [ax0, MARK.baseline + MARK.accentGap, ax1, MARK.baseline + MARK.accentGap + MARK.accentHeight] }] };
}

function boundsOf(shapes: Shape[]): [number, number, number, number] {
  return [
    Math.min(...shapes.map((s) => s.bbox[0])),
    Math.min(...shapes.map((s) => s.bbox[1])),
    Math.max(...shapes.map((s) => s.bbox[2])),
    Math.max(...shapes.map((s) => s.bbox[3])),
  ];
}

/** Splash for a light or dark ground (DESIGN Splash colours); both variants share geometry and timing. */
export function buildSplash(variant: MarkVariant): Lottie {
  const c = MARK_COLOURS[variant];
  if (!c) throw new Error(`unknown splash variant ${String(variant)}`);
  const mark = splashMark();
  const layers = [
    dotLayer(1, c),
    fadeLayer(2, "mark-sim", mark.sim, c.ink, T.sim),
    revealLayer(3, "mark-accent", mark.accent, c.accent, T.accent),
    revealLayer(4, "mark-mrt3d", mark.mrt3d, c.ink, T.mrt3d),
    trainLayer(5, c),
    trackLayer(6, c),
  ];
  const mid = SIZE / 2;
  const outro = transform({
    p: stat([mid, mid, 0]),
    a: stat([mid, mid, 0]),
    o: anim([[T.outro[0], [100]], [T.outro[1], [0]]]),
    s: anim([[T.outro[0], [100, 100, 100]], [T.outro[1], [98, 98, 100]]]),
  });
  return {
    v: "5.7.0",
    nm: "splash",
    fr: FR,
    ip: 0,
    op: OP,
    w: SIZE,
    h: SIZE,
    ddd: 0,
    assets: [{ id: "main", nm: "main", layers }],
    layers: [{ ddd: 0, ind: 1, ty: 0, nm: "splash", refId: "main", sr: 1, ks: outro, ao: 0, w: SIZE, h: SIZE, ip: 0, op: OP, st: 0, bm: 0 }],
    markers: [
      { cm: "intro", tm: 0, dr: 72 },
      { cm: "loop", tm: 72, dr: 48 },
      { cm: "outro", tm: 120, dr: 15 },
    ],
  };
}

/** Packs with dotlottie-js (v2 manifest: no autoplay/loop fields; players default to off), then re-zips its entries in a fixed order with a fixed mtime so builds are byte-identical. */
export async function packageSplash(lottie: Lottie): Promise<Uint8Array> {
  const dl = new DotLottie();
  dl.addAnimation({ id: "splash", data: lottie as never });
  await dl.build();
  const entries = unzipSync(new Uint8Array(await dl.toArrayBuffer()));
  const rank = (n: string): string => (n === "manifest.json" ? "" : n);
  const names = Object.keys(entries).sort((a, b) => (rank(a) < rank(b) ? -1 : rank(a) > rank(b) ? 1 : 0));
  return zipSync(Object.fromEntries(names.map((n) => [n, [entries[n], { mtime: ZIP_MTIME, level: 9 }]])));
}

/** Geometry fingerprint of the mark (wordmark, accent, train front): changes whenever the drawn mark changes. */
export function markSha256(): string {
  return createHash("sha256").update(JSON.stringify({ mark: splashMark(), train: trainFront() })).digest("hex");
}

export function splashProvenance(): Json {
  return {
    generator: "splash-script",
    references: [FONT_URL],
    logo: { mark: "original project mark", script: "scripts/splash/mark.ts", sha256: markSha256() },
  };
}

export const splashFile = (variant: MarkVariant): string => `splash-${variant}.lottie`;

if (import.meta.main) {
  const [dir] = process.argv.slice(2);
  if (!dir) {
    console.error("usage: build.ts <out-dir>");
    process.exit(2);
  }
  mkdirSync(dir, { recursive: true });
  for (const variant of MARK_VARIANTS) {
    const out = join(dir, splashFile(variant));
    const bytes = await packageSplash(buildSplash(variant));
    writeFileSync(out, bytes);
    console.log(`OK: ${out} ${bytes.byteLength} bytes`);
  }
}
