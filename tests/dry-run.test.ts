import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import { mkdtempSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Document } from "@gltf-transform/core";
import { compare, lightStays, type Plan } from "../scripts/dry-run.ts";

const root = join(import.meta.dirname, "..");
const { NO_BAKE: _, ...unguarded } = process.env;

test("make dry-run: Blender starts with --dry-run and NO_BAKE, and only the folder of the dry run is written", () => {
  const dir = mkdtempSync(join(tmpdir(), "dry-run-"));
  const blender = join(dir, "blender");
  writeFileSync(blender, '#!/bin/sh\necho "NO_BAKE=$NO_BAKE $*"\nexit 3\n', { mode: 0o755 });
  const made = spawnSync("make", ["dry-run", `WORK=${dir}/work`, `DIST=${dir}/dist`, `BLENDER=${blender}`], { cwd: root, env: unguarded, encoding: "utf8" });
  assert.notEqual(made.status, 0, "make went on after Blender had failed");
  assert.match(made.stdout, /^NO_BAKE=1 .*--python-exit-code 1 --python \S*shell\.py -- --dry-run /m);
  assert.deepEqual([readdirSync(dir).sort(), readdirSync(join(dir, "work"))], [["blender", "work"], ["dry"]]);
});

// compat.py outside Blender: bpy is a stand-in that counts the calls.
const GUARD = `
import sys, __future__
from unittest.mock import MagicMock
for name in ("bpy", "bmesh", "numpy"):
    sys.modules[name] = MagicMock()
compat = {}
exec(compile(open("scripts/blender/compat.py").read(), "compat.py", "exec", __future__.annotations.compiler_flag), compat)
try:
    compat["bake_diffuse_light"]([MagicMock()], "uv", 4)
except RuntimeError as err:
    print(sys.modules["bpy"].ops.object.bake.call_count, err)
`;

test("the only call of the bake refuses when NO_BAKE is set", () => {
  const python = (env: NodeJS.ProcessEnv): string => execFileSync("python3", ["-c", GUARD], { cwd: root, env, encoding: "utf8" });
  assert.match(python({ ...unguarded, NO_BAKE: "1" }), /^0 NO_BAKE is set/);
  assert.match(python(unguarded), /^1 bake failed/, "without NO_BAKE the call is reached");
  const scripts = readdirSync(join(root, "scripts/blender")).filter((f) => f.endsWith(".py"));
  const calls = scripts.flatMap((f) => readFileSync(join(root, "scripts/blender", f), "utf8").match(/ops\.object\.bake\b/g) ?? []);
  assert.equal(calls.length, 1, "a second call of the bake would have no guard");
});

type V3 = [number, number, number];

const plan: Plan = {
  box: { width: 20 },
  levels: { concourse_ffl: 8, concourse_height: 4.5, slab: 1 },
  concourse: { public: [{ name: "hall", x0: -69 }] },
  lightmap: { samples: { concourse: 256, platform: 128 } },
};

/** A level rectangle as two triangles. `cut` is the diagonal between them. */
function flat([x0, x1]: [number, number], y: number, [z0, z1]: [number, number], cut: "/" | "\\" = "/"): V3[] {
  const [a, b, c, d]: V3[] = [[x0, y, z0], [x0, y, z1], [x1, y, z1], [x1, y, z0]] as [V3, V3, V3, V3];
  return cut === "/" ? [a!, b!, c!, a!, c!, d!] : [a!, b!, d!, b!, c!, d!];
}

/** A made-up station. Each corner has its own x and z as its place in the lightmap, plus `shift`. */
function station(parts: Record<string, V3[]>, anchors: Record<string, V3> = {}, shift = 0): Document {
  const doc = new Document();
  const buffer = doc.createBuffer();
  const scene = doc.createScene();
  const vec = (type: "VEC2" | "VEC3", a: number[]) => doc.createAccessor().setType(type).setArray(new Float32Array(a)).setBuffer(buffer);
  for (const [name, corners] of Object.entries(parts)) {
    const prim = doc.createPrimitive().setMaterial(doc.createMaterial("mat"))
      .setAttribute("POSITION", vec("VEC3", corners.flat())).setAttribute("TEXCOORD_1", vec("VEC2", corners.flatMap(([x, , z]) => [x + shift, z])))
      .setIndices(doc.createAccessor().setType("SCALAR").setArray(new Uint16Array(corners.map((_, i) => i))).setBuffer(buffer));
    scene.addChild(doc.createNode(name).setMesh(doc.createMesh(name).addPrimitive(prim)));
  }
  for (const [name, at] of Object.entries(anchors)) scene.addChild(doc.createNode(name).setTranslation(at).setExtras({ facilityKind: "lift" }));
  return doc;
}

const FLOOR = "SHELL-concourse-floor";

test("dry run: other triangles for the same surface and rounding are no move", () => {
  const before = station({ [FLOOR]: flat([-90, 40], 8, [-9, 9]) }, { "LFT-9": [0, 8, 22] });
  const after = station({ [FLOOR]: [...flat([-90, -20], 8.003, [-9.004, 9], "\\"), ...flat([-20, 40.004], 8, [-9, 9])] }, { "LFT-9": [0.004, 8, 22] });
  assert.deepEqual(compare(before, after, plan), []);
});

test("dry run: an anchor moves with its parts, and an edge that moves by itself shows in its zone", () => {
  const before = station({ [FLOOR]: flat([-90, 40], 8, [-9, 9]), "SHELL-plinths": flat([-1, 1], 18, [21, 23]) }, { "LFT-9": [0, 8, 22], "ENT-X": [30, 18, 30] });
  const after = station({ [FLOOR]: flat([-90.3, 40], 8, [-9, 9]), "SHELL-plinths": flat([1, 3], 18, [21, 23]) }, { "LFT-9": [2, 8, 22], "ENT-Y": [30, 18, 30] });
  const rows = compare(before, after, plan);
  const edge = rows.pop()!;
  assert.deepEqual(rows, [
    { zone: "street", what: "LFT-9", how: "x 0.00  y 8.00  z 22.00  ->  x 2.00  y 8.00  z 22.00  (2.00 m)" },
    { zone: "street", what: "ENT-X", how: "gone  x 30.00  y 18.00  z 30.00" },
    { zone: "street", what: "ENT-Y", how: "new  x 30.00  y 18.00  z 30.00" },
    { zone: "street", what: "LFT-9", how: "takes along SHELL-plinths" },
  ]);
  assert.deepEqual([edge.zone, edge.what], ["corridor", FLOOR]);
  assert.match(edge.how, /^5\.\d m2 new, 0\.0 m2 gone {2}x -90\.30/, "0.3 m on 18 m is 5.4 m2, a little more in pieces of 0.1 m");
});

test("dry run: the light of a level can stay while its own shapes and their places in the lightmap are the same", () => {
  const parts = { [FLOOR]: flat([-90, 40], 8, [-9, 9]), "SHELL-platform-floor": flat([-70, 70], 0, [-5, 5]) };
  const last = station(parts);
  const stays = (doc: Document) => [lightStays(last, doc, "concourse", plan), lightStays(last, doc, "platform", plan)];
  assert.deepEqual(stays(station(parts)), [true, true]);
  assert.deepEqual(stays(station({ ...parts, "SHELL-street": flat([0, 5], 14, [20, 25]) })), [false, true], "a new piece near the street");
  assert.deepEqual(stays(station({ ...parts, "SHELL-platform-floor": flat([-70, 71], 0, [-5, 5]) })), [true, false], "a longer platform");
  assert.deepEqual(stays(station(parts, {}, 0.1)), [false, false], "another layout of the lightmap");
});
