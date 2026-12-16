import assert from "node:assert/strict";
import { test } from "node:test";
import { compareManifests } from "../scripts/compare-manifest.ts";
import type { Manifest } from "../scripts/manifest.ts";

function base(): Manifest {
  return {
    schemaVersion: 1,
    generatedBy: { blender: "5.3.0", node: "26.13.1", gltfTransform: "4.5.1" },
    payloadBytes: 0,
    assets: [{ id: "bench", kind: "prop", lods: [{ level: 0, path: "props/bench.lod0.glb", bytes: 1000, triangles: 100 }] }],
    splash: { path: "splash-light.lottie", bytes: 5000, dark: { path: "splash-dark.lottie", bytes: 5000 } },
  } as unknown as Manifest;
}
const clone = (m: Manifest): Manifest => structuredClone(m);

test("identical manifests, differing generatedBy, match", () => {
  const b = clone(base());
  b.generatedBy = { blender: "9", node: "9", gltfTransform: "9" };
  assert.deepEqual(compareManifests(base(), b), []);
});

test("bytes within 1 percent match, beyond do not", () => {
  const b = clone(base());
  (b.assets[0] as { lods: { bytes: number }[] }).lods[0]!.bytes = 1010;
  assert.deepEqual(compareManifests(base(), b), []);
  (b.assets[0] as { lods: { bytes: number }[] }).lods[0]!.bytes = 1011;
  assert.equal(compareManifests(base(), b).length, 1);
});

test("triangle, id, path and splash differences are reported", () => {
  const b = clone(base());
  const lod = (b.assets[0] as { lods: { triangles: number; path: string }[] }).lods[0]!;
  lod.triangles = 101;
  lod.path = "props/other.glb";
  b.splash.bytes = 6000;
  b.splash.dark.bytes = 6000;
  assert.equal(compareManifests(base(), b).length, 4);
  b.assets[0]!.id = "chair";
  assert.ok(compareManifests(base(), b).some((d) => d.includes("bench")));
});

test("dropped LOD is reported by level, not index", () => {
  const a = clone(base());
  (a.assets[0] as { lods: unknown[] }).lods.push({ level: 1, path: "props/bench.lod1.glb", bytes: 500, triangles: 50 });
  const diffs = compareManifests(a, base());
  assert.equal(diffs.length, 1);
  assert.match(diffs[0]!, /lod1/);
  assert.equal(compareManifests(base(), a).length, 1);
});

test("uniformScale differences are reported", () => {
  const a = clone(base());
  a.assets[0]!.uniformScale = 0.998734;
  const b = clone(a);
  assert.deepEqual(compareManifests(a, b), []);
  b.assets[0]!.uniformScale = 0.9988;
  assert.deepEqual(compareManifests(a, b), ["asset bench: uniformScale 0.998734 vs 0.9988"]);
  delete b.assets[0]!.uniformScale;
  assert.equal(compareManifests(a, b).length, 1);
});
