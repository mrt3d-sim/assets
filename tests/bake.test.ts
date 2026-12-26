import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, readdirSync, readFileSync } from "node:fs";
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
  const [corridor, ...others] = readdirSync(join(dir, "zones/zones")).sort();
  assert.deepEqual(others, [corridor!.replace("corridor", "hall"), corridor!.replace("corridor", "street").replace(".exr", ".tmp")], "a zone counts when its file is whole");

  const lines = (log: string) => [...log.matchAll(/^shell: concourse: (\w+ (?:started|done|kept))/gm)].map((m) => m[1]);
  assert.deepEqual(lines(await bake("zones", 4, "zones")), ["corridor kept", "hall kept", "street started", "street done"]);
  assert.ok(image("zones").equals(image("whole")), "the zones give another image than the bake in one go");
  // Blender does not pack these files: a black texel is twelve zero bytes.
  const [first, second, third] = ["corridor", "hall", "street"].map((zone) =>
    readFileSync(join(dir, "zones/zones", corridor!.replace("corridor", zone))).filter((byte) => byte === 0).length) as [number, number, number];
  assert.ok(first > second && second > third, `a zone must still be black before its turn: ${first}, ${second}, ${third} zero bytes`);

  const anew = await bake("zones", 5, "zones");
  assert.match(anew, /3 stored zones do not count/);
  assert.deepEqual(lines(anew).filter((line) => !line!.endsWith("started")), ["corridor done", "hall done", "street done"]);
  assert.ok(!image("zones").equals(image("whole")), "other samples, the same image: was anything baked?");

  const keys = /^keys: (.*)$/m.exec(await bake("keys", 4, "keys"))![1]!.split(" ");
  assert.equal(new Set(keys).size, 3, "light of other scripts or of another Blender must not count");
});

test("denoiser: the side of a pillar, three texels wide, comes out even, a rim without a texel centre keeps its light, and so does a wall right below the ceiling; no dark line along a thin wall", { skip: noBlender }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "strip-"));
  const log = await run(blender, ["-b", "--factory-startup", "--python", "tests/toy_bake.py", "--", dir, "1", "strip"], join(import.meta.dirname, ".."), 60_000);
  const [pillar, spread, rim, wall, wallSpread, floor] = /^strip: (.*)$/m.exec(log)![1]!.split(" ").map(Number) as [number, number, number, number, number, number];
  assert.ok(Math.abs(pillar) < 0.05, `the light of the pillar must stay; it changes by ${pillar} of 0.5`);
  assert.ok(spread < 0.18, `stains: the light still spreads by ${spread}; with the margin of the bake it was 0.30`);
  assert.ok(Math.abs(rim) < 0.05, `the light of the rim must stay; it changes by ${rim} of 0.5 (with a black margin by 0.09, and all of it goes when only texel centres count as face)`);
  assert.ok(Math.abs(wall) < 0.02, `the light of the wall right below the ceiling must stay; it changes by ${wall} of 0.5 (by 0.08 when the row in the ceiling counts, half of it black and half with 5 % of the light)`);
  assert.ok(wallSpread < 0.03, `stains: the light right below the ceiling still spreads by ${wallSpread}; when the row in the ceiling counts it is 0.06`);
  assert.ok(floor > 0.08, `a dark line on the floor beside a thin wall: the row that the wall half covers gains ${floor} of the 0.25 that it lacks (nothing when the row under the wall counts)`);
});

test("denoiser: a few texels that happen to be dark together leave no stain", { skip: noBlender }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "dark-"));
  const log = await run(blender, ["-b", "--factory-startup", "--python", "tests/toy_bake.py", "--", dir, "1", "dark"], join(import.meta.dirname, ".."), 60_000);
  const dark = Number(/^dark: (\S+)$/m.exec(log)![1]);
  assert.ok(Math.abs(dark) < 0.007, `stains: the light there lies ${dark} of 0.5 below that of the wall (0.014 when the light of the first pass counts)`);
});

test("denoiser: where a surface goes on in another light sheet, both sides show the same light", { skip: noBlender }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "seams-"));
  const log = await run(blender, ["-b", "--factory-startup", "--python", "tests/toy_bake.py", "--", dir, "1", "seams"], join(import.meta.dirname, ".."), 60_000);
  const [wall, wallOff, column, columnOff] = /^seams: (\S+) (\S+) (\S+) (\S+)$/m.exec(log)!.slice(1).map(Number) as [number, number, number, number];
  assert.ok(wall < 0.01 && column < 0.01, `a line on the wall or the column: the light of 0.5 jumps by ${wall} and ${column} (by 0.30 and 0.25 when each sheet ends alone)`);
  assert.ok(wallOff < 0.05 && columnOff < 0.05, `the light at the seams must stay; it is ${wallOff} and ${columnOff} off`);
});
