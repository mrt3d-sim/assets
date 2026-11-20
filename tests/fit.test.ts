import assert from "node:assert/strict";
import { test } from "node:test";
import { longestAxis, uniformFit } from "../scripts/lib/fit.ts";

const BENCH = [1.8, 0.85, 0.5];

test("longestAxis picks the first largest extent", () => {
  assert.equal(longestAxis([1.8, 0.85, 0.5]), 0);
  assert.equal(longestAxis([0.61, 0.85, 1.8]), 2);
  assert.equal(longestAxis([1, 3, 1]), 1);
});

test("uniformFit: one scale maps the longest side onto the budget, other sides within ±25%", () => {
  // Raw Tripo bench after orientation (task b3e07384).
  const fit = uniformFit("bench", [1.8022822, 0.85, 0.610166], BENCH, 0.25);
  assert.deepEqual(fit.issues, []);
  assert.ok(Math.abs(fit.scale - 1.8 / 1.8022822) < 1e-12);
  assert.ok(Math.abs(fit.ratios[0] - 1) < 1e-12);
  assert.ok(Math.abs(fit.ratios[2] - (0.610166 * fit.scale) / 0.5) < 1e-12);
});

test("uniformFit: a model at the wrong scale but right proportions passes (scale absorbs it)", () => {
  const fit = uniformFit("bench", [3.6, 1.7, 1.0], BENCH, 0.25);
  assert.deepEqual(fit.issues, []);
  assert.equal(fit.scale, 0.5);
});

test("uniformFit: wrong proportions fail; the scale is never per axis", () => {
  // Tripo sign-frame task b530c350: 0.875 x 1.0 x 0.205 m for a 2.0 x 0.6 x 0.06 m budget.
  const fit = uniformFit("sign-frame", [0.875, 1.0, 0.205], [2.0, 0.6, 0.06], 0.25);
  assert.equal(fit.scale, 2.0);
  assert.equal(fit.issues.length, 3);
  assert.match(fit.issues[0] ?? "", /^prop sign-frame: longest side runs along Y .*budget's along X$/);
  assert.match(fit.issues[1] ?? "", /^prop sign-frame: Y 2\.000 m after uniform scale 2\.0000 is 3\.333 x budget 0\.6 m \(±25%\)$/);
  assert.match(fit.issues[2] ?? "", /^prop sign-frame: Z 0\.410 m .* 6\.833 x budget 0\.06 m/);
  const deep = uniformFit("bench", [1.8, 0.85, 0.7], BENCH, 0.25);
  assert.deepEqual(deep.issues, ["prop bench: Z 0.700 m after uniform scale 1.0000 is 1.400 x budget 0.5 m (±25%)"]);
});
