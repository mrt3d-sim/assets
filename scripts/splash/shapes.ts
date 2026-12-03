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

export function bboxOf(paths: Bezier[]): [number, number, number, number] {
  const xs = paths.flatMap((p) => p.v.map((q) => q[0]));
  const ys = paths.flatMap((p) => p.v.map((q) => q[1]));
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}

/** Groups closed contours into filled shapes: a contour inside an odd number of larger ones is a hole of the smallest. */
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
