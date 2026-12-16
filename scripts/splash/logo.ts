import type { Bezier, Vec } from "./shapes.ts";

// Layout on the 480 artboard (`proposed`, DESIGN "Splash" composition): project mark above, train front on the track.
export const TRACK = { x0: 40, x1: 440, y: 398, width: 4 } as const;
export const TRAIN = { cx: 240, bottom: 392, width: 120, height: 122, topRadius: 30, bottomRadius: 6 } as const;
export const DOT_RADIUS = 5;

// Project mark colours (DESIGN Identity, decision 104): ink + accent per ground; no other colour in the mark or splash.
export type MarkVariant = "light" | "dark";
export const MARK_COLOURS: Record<MarkVariant, { ink: string; accent: string }> = {
  light: { ink: "#161C1B", accent: "#086A71" },
  dark: { ink: "#E5ECE9", accent: "#5BC4C9" },
};
export const MARK_VARIANTS = Object.keys(MARK_COLOURS) as MarkVariant[];
export const MARK = { width: 400, centerX: 240, baseline: 196, accentGap: 16, accentHeight: 8 } as const;

const KAPPA = 0.5523;

export function roundedRect(x: number, y: number, w: number, h: number, rTop: number, rBottom: number = rTop): Bezier {
  const kt = rTop * KAPPA;
  const kb = rBottom * KAPPA;
  const v: Vec[] = [
    [x + rTop, y],
    [x + w - rTop, y],
    [x + w, y + rTop],
    [x + w, y + h - rBottom],
    [x + w - rBottom, y + h],
    [x + rBottom, y + h],
    [x, y + h - rBottom],
    [x, y + rTop],
  ];
  const o: Vec[] = [[0, 0], [kt, 0], [0, 0], [0, kb], [0, 0], [-kb, 0], [0, 0], [0, -kt]];
  const i: Vec[] = [[-kt, 0], [0, 0], [0, -kt], [0, 0], [kb, 0], [0, 0], [0, kb], [0, 0]];
  return { c: true, v, i, o };
}

export function circle(cx: number, cy: number, r: number): Bezier {
  const k = r * KAPPA;
  return {
    c: true,
    v: [[cx, cy - r], [cx + r, cy], [cx, cy + r], [cx - r, cy]],
    i: [[-k, 0], [0, -k], [k, 0], [0, k]],
    o: [[k, 0], [0, k], [-k, 0], [0, -k]],
  };
}

export interface TrainFront {
  body: Bezier[];
  headlights: Bezier[];
}

/** Simplified Ratangga front: rounded body with windscreen and destination-sign cut-outs, two headlights. */
export function trainFront(): TrainFront {
  const { cx, bottom, width, height, topRadius, bottomRadius } = TRAIN;
  const left = cx - width / 2;
  const top = bottom - height;
  const inset = 12;
  const body = roundedRect(left, top, width, height, topRadius, bottomRadius);
  const sign = roundedRect(cx - 30, top + 10, 60, 10, 3);
  const windscreen = roundedRect(left + inset, top + 26, width - 2 * inset, 46, 12, 6);
  const light = (x: number): Bezier => roundedRect(x, bottom - 30, 20, 9, 3);
  return { body: [body, sign, windscreen], headlights: [light(left + inset + 2), light(left + width - inset - 22)] };
}

export function trackLine(): Bezier {
  return { c: false, v: [[TRACK.x0, TRACK.y], [TRACK.x1, TRACK.y]], i: [[0, 0], [0, 0]], o: [[0, 0], [0, 0]] };
}
