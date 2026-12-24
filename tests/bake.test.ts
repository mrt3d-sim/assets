import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { run } from "./run.ts";

const blender = process.env.BLENDER ?? "blender";
const noBlender = spawnSync(blender, ["--version"], { stdio: "ignore" }).status !== 0 && "no Blender";

// Renders light, but only of the three boxes in tests/toy_bake.py: 64 px, a few samples.
test("bake in zones: the image of a bake in one go, also after a stop, and a new start with other parameters", { skip: noBlender }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "bake-"));
  const bake = (out: string, samples: number, mode: string) =>
    run(blender, ["-b", "--factory-startup", "--python", "tests/toy_bake.py", "--", join(dir, out), `${samples}`, mode], join(import.meta.dirname, ".."), 60_000);
  const image = (out: string) => readFileSync(join(dir, out, "lightmap-concourse.png"));

  await bake("whole", 4, "whole");
  await assert.rejects(bake("zones", 4, "stop"), /hall done in .*\n.*street started/);
  const [corridor, hall, ...others] = readdirSync(join(dir, "zones/zones")).sort();
  assert.deepEqual([hall, others], [corridor!.replace("corridor", "hall"), []], "only the finished zones are stored");
  writeFileSync(join(dir, "zones/zones", corridor!.replace("corridor", "street").replace(".exr", ".tmp")), "half a file");

  const lines = (log: string) => [...log.matchAll(/^shell: concourse: (\w+ (?:started|done|kept))/gm)].map((m) => m[1]);
  assert.deepEqual(lines(await bake("zones", 4, "zones")), ["corridor kept", "hall kept", "street started", "street done"]);
  assert.ok(image("zones").equals(image("whole")), "the zones give another image than the bake in one go");
  // Blender does not pack these files: a black texel is twelve zero bytes.
  const [first, second, third] = ["corridor", "hall", "street"].map((zone) =>
    readFileSync(join(dir, "zones/zones", corridor!.replace("corridor", zone))).filter((byte) => byte === 0).length) as [number, number, number];
  assert.ok(first > second && second > third, `a zone must still be black before its turn: ${first}, ${second}, ${third} zero bytes`);

  assert.deepEqual(lines(await bake("zones", 5, "zones")).filter((line) => !line!.endsWith("started")), ["corridor done", "hall done", "street done"]);
  assert.ok(!image("zones").equals(image("whole")), "other samples, the same image: was anything baked?");
});
