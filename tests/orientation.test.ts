import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { Document as GltfDocument, getBounds } from "@gltf-transform/core";
import { parse, stringify } from "yaml";
import { createIO, readGlb } from "../scripts/lib/gltf.ts";
import { optimizeAsset } from "../scripts/optimize.ts";
import { PROP_IDS, configHash, loadPropConfig } from "../scripts/tripo/estimate.ts";
import type { LedgerFile } from "../scripts/tripo/runner.ts";

const root = join(import.meta.dirname, "..");

// Dry-run config hashes before orientation existed (gate B fixes): orientation is post-processing
// only and must not change what is sent to Tripo3D.
const HASHES: Record<string, string> = {
  // Config 2026-11-21 (front-only crop, owner option 2); task 47052ad2 ran it with face_limit 16000 (hash 0f2975b5...),
  // lowered to 10000 so quads x 2 fit the 20,000-triangle nose budget (d3b89510...); max_attempts 2 -> 3 for the
  // decision-54 re-run (max_attempts is part of the hash, the request body is unchanged).
  "ratangga-head-nose": "f3923fd74e5c0cbad59500e52c2a879fb7c76ff66a8c5d9238b8763962493a2e",
  bench: "305a0a787678f33354fd9d82092444db15ee9d7a31e347dcf14ab7e836671846",
};

test("every prop YAML declares its front; bench rawFront +x (rendered), nose -x along Z, others +z pending verification", () => {
  for (const id of PROP_IDS) {
    const o = loadPropConfig(root, id).orientation;
    assert.ok(o.front.length > 0, id);
    if (id === "bench") {
      assert.equal(o.rawFront, "+x");
      assert.equal(o.front, "seat side");
    } else if (id === "ratangga-head-nose") {
      assert.deepEqual([o.rawFront, o.longAxis], ["-z", "z"]);
      continue;
    } else {
      assert.equal(o.rawFront, "+z", id);
      assert.match(o.assumption ?? "", /verify after generation/, id);
    }
    assert.equal(o.longAxis ?? "x", "x", id);
  }
});

test("orientation does not change configHash (ledger and dry-run hashes stay)", () => {
  for (const id of PROP_IDS) assert.equal(configHash(loadPropConfig(root, id)), HASHES[id], id);
  const ledger = JSON.parse(readFileSync(join(root, "raw/props/ledger.json"), "utf8")) as LedgerFile;
  assert.equal(ledger.tasks.find((t) => t.prop === "bench" && t.status === "success")?.configHash, HASHES.bench);
});

test("missing or invalid orientation fails loudly naming the prop", () => {
  const base = mkdtempSync(join(tmpdir(), "orient-"));
  try {
    mkdirSync(join(base, "props"));
    mkdirSync(join(base, "config"));
    writeFileSync(join(base, "config/budget.yaml"), readFileSync(join(root, "config/budget.yaml")));
    const cfg = parse(readFileSync(join(root, "props/bench.yaml"), "utf8")) as Record<string, unknown>;
    const write = (o: unknown): void => writeFileSync(join(base, "props/bench.yaml"), stringify({ ...cfg, orientation: o }));
    for (const [o, msg] of [
      [undefined, /props\/bench\.yaml: orientation/],
      [{ rawFront: "+x" }, /props\/bench\.yaml: orientation\.front/],
      [{ front: "seat side" }, /props\/bench\.yaml: orientation\.rawFront/],
      [{ front: "seat side", rawFront: "+y" }, /orientation\.rawFront/],
      [{ front: "seat side", rawFront: "x" }, /orientation\.rawFront/],
      [{ front: "seat side", rawFront: "+x", longAxis: "y" }, /orientation\.longAxis/],
      [{ front: "seat side", rawFront: "+x", extra: 1 }, /orientation\.extra/],
    ] as const) {
      write(o);
      assert.throws(() => loadPropConfig(base, "bench"), msg, JSON.stringify(o));
    }
  } finally {
    rmSync(base, { recursive: true });
  }
});

const SCALE = 1.8;

// Box along Z (like the raw Tripo bench) centred on the origin, with a backrest at -X on top: the
// seat side faces raw +X.
async function rawBench(path: string, along: "x" | "z"): Promise<void> {
  const doc = new GltfDocument();
  const buffer = doc.createBuffer();
  const pos: number[] = [];
  const idx: number[] = [];
  // Like Tripo3D output: the mesh node carries a uniform scale (raw bench: 1.8023).
  const k = 1 / SCALE;
  const box = (x0: number, x1: number, y0: number, y1: number, z0: number, z1: number): void => {
    const b = pos.length / 3;
    for (const x of [x0, x1]) for (const y of [y0, y1]) for (const z of [z0, z1]) pos.push(x * k, y * k, z * k);
    for (const f of [[0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1], [2, 3, 7, 6], [0, 2, 6, 4], [1, 5, 7, 3]]) {
      const [a, c, d, e] = f as [number, number, number, number];
      idx.push(b + a, b + c, b + d, b + a, b + d, b + e);
    }
  };
  if (along === "z") {
    box(-0.3, 0.3, -0.42, 0, -0.9, 0.9);
    box(-0.3, -0.2, 0, 0.42, -0.9, 0.9);
  } else {
    box(-0.9, 0.9, -0.42, 0, -0.3, 0.3);
  }
  const prim = doc
    .createPrimitive()
    .setAttribute("POSITION", doc.createAccessor().setType("VEC3").setArray(new Float32Array(pos)).setBuffer(buffer))
    .setIndices(doc.createAccessor().setType("SCALAR").setArray(new Uint32Array(idx)).setBuffer(buffer));
  const node = doc.createNode("tripo_node_x").setMesh(doc.createMesh("m").addPrimitive(prim)).setScale([SCALE, SCALE, SCALE]);
  doc.createScene().addChild(node);
  await (await createIO()).write(path, doc);
}

test("orientation: rawFront +x turns to +Z, length along X, base on y = 0, centred X/Z", async () => {
  const dir = mkdtempSync(join(tmpdir(), "orient-opt-"));
  const src = join(dir, "bench.glb");
  await rawBench(src, "z");
  const orientation = loadPropConfig(root, "bench").orientation;
  await optimizeAsset(src, join(dir, "out.glb"), "prop", 0, { orientation });
  const doc = await readGlb(join(dir, "out.glb"));
  const scene = doc.getRoot().listScenes()[0];
  assert.ok(scene);
  const { min, max } = getBounds(scene);
  const near = (a: number, b: number, tol = 1e-3) => Math.abs(a - b) <= tol;
  assert.ok(near(max[0] - min[0], 1.8) && near(max[1] - min[1], 0.84) && near(max[2] - min[2], 0.6), `${min} ${max}`);
  assert.ok(near(min[1], 0), `min y ${min[1]}`);
  assert.ok(near(min[0] + max[0], 0) && near(min[2] + max[2], 0), "centred on X/Z");
  const rootNode = scene.listChildren()[0];
  assert.equal(rootNode?.getName(), "bench");
  assert.deepEqual(rootNode?.getRotation(), [0, 0, 0, 1], "root stays identity");
  assert.deepEqual(rootNode?.getTranslation(), [0, 0, 0], "root stays identity");
  // Backrest (top) is at the back: -Z after rotation, so the seat side faces +Z.
  const backrest = rootNode?.listChildren()[0];
  const top: number[] = [];
  const m = backrest?.getWorldMatrix() as number[];
  const a = backrest?.getMesh()?.listPrimitives()[0]?.getAttribute("POSITION");
  const v = [0, 0, 0];
  for (let i = 0; i < (a?.getCount() ?? 0); i++) {
    a?.getElement(i, v);
    const y = m[1]! * v[0]! + m[5]! * v[1]! + m[9]! * v[2]! + m[13]!;
    const z = m[2]! * v[0]! + m[6]! * v[1]! + m[10]! * v[2]! + m[14]!;
    if (y > 0.8) top.push(z);
  }
  assert.ok(top.length > 0 && top.every((z) => z < 0), `backrest z ${top.join(",")}`);
});

test("orientation: long side ending up along Z fails naming the prop", async () => {
  const dir = mkdtempSync(join(tmpdir(), "orient-bad-"));
  const src = join(dir, "bench.glb");
  await rawBench(src, "x");
  const orientation = loadPropConfig(root, "bench").orientation;
  await assert.rejects(optimizeAsset(src, join(dir, "out.glb"), "prop", 0, { orientation }), /bench: .*longest horizontal side.*Z/);
});

test("uniform fit: Tripo prop scaled once so its longest side equals the budget's; scale returned", async () => {
  const dir = mkdtempSync(join(tmpdir(), "orient-fit-"));
  try {
    const src = join(dir, "bench.glb");
    await rawBench(src, "z");
    const io = await createIO();
    const doc = await io.read(src);
    doc.getRoot().listNodes()[0]?.setScale([SCALE * 1.25, SCALE * 1.25, SCALE * 1.25]);
    await io.write(src, doc);
    const orientation = loadPropConfig(root, "bench").orientation;
    const r = await optimizeAsset(src, join(dir, "out.glb"), "prop", 0, { orientation, fit: true });
    assert.ok(r.scale !== null && Math.abs(r.scale - 0.8) < 1e-6, `scale ${r.scale}`);
    const scene = (await readGlb(join(dir, "out.glb"))).getRoot().listScenes()[0];
    assert.ok(scene);
    const { min, max } = getBounds(scene);
    const near = (a: number, b: number, tol = 1e-3) => Math.abs(a - b) <= tol;
    assert.ok(near(max[0] - min[0], 1.8) && near(max[1] - min[1], 0.84) && near(max[2] - min[2], 0.6), `${min} ${max}`);
    assert.ok(near(min[1], 0) && near(min[0] + max[0], 0) && near(min[2] + max[2], 0), "floor and centre after the scale");
    const plain = await optimizeAsset(src, join(dir, "plain.glb"), "prop", 0, { orientation });
    assert.equal(plain.scale, null, "no fit without fit: true");
  } finally {
    rmSync(dir, { recursive: true });
  }
});
