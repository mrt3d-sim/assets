type Ease = { x: number | number[]; y: number | number[] };
interface Keyframe {
  t: number;
  s: unknown;
  h?: number;
  i?: Ease;
  o?: Ease;
}
export interface Prop {
  a: 0 | 1;
  k: unknown;
}

const first = (v: number | number[]): number => (Array.isArray(v) ? v[0] : v);

function cubic(a: number, b: number, t: number): number {
  return 3 * a * (1 - t) ** 2 * t + 3 * b * (1 - t) * t ** 2 + t ** 3;
}

function ease(o: Ease | undefined, i: Ease | undefined, x: number): number {
  if (!o || !i) return x;
  const [x1, y1, x2, y2] = [first(o.x), first(o.y), first(i.x), first(i.y)];
  let lo = 0;
  let hi = 1;
  for (let n = 0; n < 40; n++) {
    const mid = (lo + hi) / 2;
    if (cubic(x1, x2, mid) < x) lo = mid;
    else hi = mid;
  }
  return cubic(y1, y2, (lo + hi) / 2);
}

function lerp(a: unknown, b: unknown, f: number): unknown {
  if (typeof a === "number" && typeof b === "number") return a + (b - a) * f;
  if (Array.isArray(a) && Array.isArray(b)) return a.map((v, k) => lerp(v, b[k], f));
  if (a && b && typeof a === "object" && typeof b === "object") {
    return Object.fromEntries(Object.entries(a).map(([k, v]) => [k, lerp(v, (b as Record<string, unknown>)[k], f)]));
  }
  return a;
}

const unwrap = (s: unknown): unknown => (Array.isArray(s) && s.length === 1 && typeof s[0] === "object" ? s[0] : s);

export function valueAt(prop: Prop, frame: number): unknown {
  if (prop.a === 0) return prop.k;
  const kfs = prop.k as Keyframe[];
  if (frame <= kfs[0].t) return unwrap(kfs[0].s);
  for (let n = 0; n < kfs.length - 1; n++) {
    const a = kfs[n];
    const b = kfs[n + 1];
    if (frame >= b.t) continue;
    if (a.h === 1) return unwrap(a.s);
    return unwrap(lerp(a.s, b.s, ease(a.o, a.i, (frame - a.t) / (b.t - a.t))));
  }
  return unwrap(kfs[kfs.length - 1].s);
}

export function layerPose(layer: Record<string, unknown>, frame: number): Record<string, unknown> {
  const ks = layer.ks as Record<string, Prop>;
  return Object.fromEntries(Object.keys(ks).sort().map((k) => [k, valueAt(ks[k], frame)]));
}
