import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { compareManifests } from "../scripts/compare-manifest.ts";
import { type Manifest, readManifest } from "../scripts/manifest.ts";
import { run } from "./run.ts";

const root = join(import.meta.dirname, "..");
const blender = process.env.BLENDER ?? "blender";
const hasBlender = spawnSync(blender, ["--version"]).status === 0;

const BUILD_TIMEOUT_MS = 5_400_000; // shell bake ~45 min since the owner review 2026-12-15 (256 spp concourse, denser lightmap atlas)

test("two clean builds produce matching manifests", { skip: !hasBlender && "blender not available", timeout: 2 * BUILD_TIMEOUT_MS + 60_000 }, async () => {
  const runs = ["a", "b"].map((n) => ({ dist: mkdtempSync(join(tmpdir(), `dist-${n}-`)), work: mkdtempSync(join(tmpdir(), `work-${n}-`)) }));
  try {
    for (const { dist, work } of runs) {
      await run("make", ["all", `DIST=${dist}`, `WORK=${work}`, `BLENDER=${blender}`], root, BUILD_TIMEOUT_MS);
    }
    const [a, b] = runs.map((r) => readManifest(r.dist) as Manifest) as [Manifest, Manifest];
    assert.deepEqual(compareManifests(a, b), []);
  } finally {
    for (const r of runs) for (const d of [r.dist, r.work]) rmSync(d, { recursive: true, force: true });
  }
});
