import { test } from "node:test";
import assert from "node:assert/strict";
import { MARK_TEXT, quadToCubic, wordmark } from "../scripts/splash/mark.ts";

const PLACE = { left: 40, baseline: 200, size: 96 };

test("quadToCubic raises a quadratic segment to the equivalent cubic", () => {
  assert.deepEqual(quadToCubic([0, 0], [3, 3], [6, 0]), { c1: [2, 2], c2: [4, 2] });
});

test("wordmark: one closed shape per glyph part of MRT3D Sim", () => {
  assert.equal(MARK_TEXT, "MRT3D Sim");
  const shapes = wordmark(MARK_TEXT, PLACE);
  assert.equal(shapes.length, 9, "M, R, T, 3, D, S, i stem, i dot, m");
  for (const s of shapes) {
    for (const p of s.paths) {
      assert.equal(p.c, true);
      assert.equal(p.v.length, p.i.length);
      assert.equal(p.v.length, p.o.length);
    }
  }
  const xs = shapes.map((s) => s.bbox[0]);
  assert.deepEqual(xs, [...xs].sort((a, b) => a - b), "sorted by bbox x");
});

test("wordmark: counters of R and D stay holes in their glyph shape", () => {
  const shapes = wordmark(MARK_TEXT, PLACE);
  assert.ok(shapes[1].paths.length >= 2, "R has a counter");
  assert.ok(shapes[4].paths.length >= 2, "D has a counter");
});

test("wordmark sits on the baseline at the given left edge", () => {
  const shapes = wordmark(MARK_TEXT, PLACE);
  const bottom = Math.max(...shapes.map((s) => s.bbox[3]));
  assert.ok(Math.abs(bottom - PLACE.baseline) <= 2, `bottom ${bottom}`);
  assert.ok(shapes[0].bbox[0] >= PLACE.left && shapes[0].bbox[0] <= PLACE.left + 10);
});

test("wordmark is deterministic", () => {
  assert.deepEqual(wordmark(MARK_TEXT, PLACE), wordmark(MARK_TEXT, PLACE));
});
