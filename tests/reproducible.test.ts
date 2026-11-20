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

test("two clean builds produce matching manifests", { skip: !hasBlender && "blender not available", timeout: 900_000 }, () => {
  const dirs = [mkdtempSync(join(tmpdir(), "dist-a-")), mkdtempSync(join(tmpdir(), "dist-b-"))];
  try {
    for (const dist of dirs) {
      const r = spawnSync("make", ["all", `DIST=${dist}`, `BLENDER=${blender}`], { cwd: root, encoding: "utf8" });
      assert.equal(r.status, 0, `${r.stdout}\n${r.stderr}`);
    }
    const [a, b] = dirs.map((d) => readManifest(d) as Manifest) as [Manifest, Manifest];
    assert.deepEqual(compareManifests(a, b), []);
  } finally {
    for (const d of dirs) rmSync(d, { recursive: true, force: true });
  }
});
