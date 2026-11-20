import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { compareManifests } from "../scripts/compare-manifest.ts";
import { type Manifest, readManifest } from "../scripts/manifest.ts";

const root = join(import.meta.dirname, "..");
const blender = process.env.BLENDER ?? "blender";
const hasBlender = spawnSync(blender, ["--version"]).status === 0;

test("two clean builds produce matching manifests", { skip: !hasBlender && "blender not available", timeout: 3_600_000 }, () => {
  const runs = ["a", "b"].map((n) => ({ dist: mkdtempSync(join(tmpdir(), `dist-${n}-`)), work: mkdtempSync(join(tmpdir(), `work-${n}-`)) }));
  try {
    for (const { dist, work } of runs) {
      const r = spawnSync("make", ["all", `DIST=${dist}`, `WORK=${work}`, `BLENDER=${blender}`], { cwd: root, encoding: "utf8" });
      assert.equal(r.status, 0, `${r.stdout}\n${r.stderr}`);
    }
    const [a, b] = runs.map((r) => readManifest(r.dist) as Manifest) as [Manifest, Manifest];
    assert.deepEqual(compareManifests(a, b), []);
  } finally {
    for (const r of runs) for (const d of [r.dist, r.work]) rmSync(d, { recursive: true, force: true });
  }
});
