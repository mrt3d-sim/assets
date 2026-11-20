export type Vec3 = [number, number, number];

export const AXES = ["X", "Y", "Z"] as const;

export interface UniformFit {
  scale: number;
  ratios: Vec3;
  issues: string[];
}

export function longestAxis(v: readonly number[]): number {
  let best = 0;
  for (let i = 1; i < 3; i++) if ((v[i] as number) > (v[best] as number)) best = i;
  return best;
}

// Tripo3D size check (ADR docs/decisions/0001-scripted-vs-tripo-props.md): one uniform scale maps the
// model's longest side onto the budget's longest side; the other two sides must then match the budget
// within ±tolerance. Never scales per axis, so it fails only on wrong proportions. Assumes the budget's
// longest side is unambiguous (> 1 + size_tolerance times the next; tests/budget.test.ts pins it), so a
// longest-axis mismatch is always a wrong model, never a near-tie.
export function uniformFit(id: string, extent: readonly number[], size: readonly number[], tolerance: number): UniformFit {
  const want = longestAxis(size);
  const have = longestAxis(extent);
  const scale = (size[want] as number) / (extent[have] as number);
  const ratios = [0, 1, 2].map((i) => ((extent[i] as number) * scale) / (size[i] as number)) as Vec3;
  const issues: string[] = [];
  if (have !== want) {
    issues.push(`prop ${id}: longest side runs along ${AXES[have]} (${extent.map((v) => v.toFixed(3)).join(" x ")} m), budget's along ${AXES[want]}`);
  }
  for (let i = 0; i < 3; i++) {
    if (i === want) continue;
    const r = ratios[i] as number;
    if (Math.abs(r - 1) > tolerance) {
      issues.push(`prop ${id}: ${AXES[i]} ${((extent[i] as number) * scale).toFixed(3)} m after uniform scale ${scale.toFixed(4)} is ${r.toFixed(3)} x budget ${size[i]} m (±${Math.round(tolerance * 100)}%)`);
    }
  }
  return { scale, ratios, issues };
}
