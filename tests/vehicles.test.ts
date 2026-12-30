import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { Accessor, Document, type Node } from "@gltf-transform/core";
import { countTriangles, createIO, readGlb } from "../scripts/lib/gltf.ts";
import { loadSourced } from "../scripts/lib/sourced.ts";
import { optimizeAsset } from "../scripts/optimize.ts";
import { run } from "./run.ts";

const root = join(import.meta.dirname, "..");
const blender = process.env.BLENDER ?? "blender";
const hasBlender = spawnSync(blender, ["--version"], { stdio: "ignore" }).status === 0;
const KINDS = ["van", "hatch", "suv", "sedan", "delivery", "bus", "scooter"];
const RIDERS = ["rider-man", "rider-woman"];
const file = (lod: number) => join(root, `dist/props/vehicles.lod${lod}.glb`);
const budget = loadSourced(join(root, "config/budget.yaml")).plain as { vehicle_triangles: number[]; rider_triangles: number[]; vehicle_bytes: number };
const { plain, issues } = loadSourced(join(root, "params/vehicles.yaml"));
const params = plain as Record<string, { size: [number, number, number]; wheelbase: number; shape: { bars: [number, number, number] } }>;

const PARTS: Record<string, number[]> = { sedan: [0, 1, 2, 3, 4, 5], bus: [0, 1, 2, 3, 4, 5, 6], scooter: [0, 1, 3, 5, 7] };
const DRIVER = 8;
const wheelParts = (kind: string) => (kind === "scooter" ? [1, 3] : [1, 2, 3, 4]);
const [MATT, PAINT, GLASS, METAL, HEAD, TAIL, DISPLAY, INSIDE, JACKET, TROUSERS, SHELL] = [0, 1, 2, 3, 4, 5, 7, 8, 9, 10, 11];

type Extras = { size: number[]; body: number[]; wheels: number[][]; rim: number; pipe: number[]; steer?: { at: number[]; axis: number[] } };
type Point = { p: number[]; n: number[]; rgb: number[]; part: number; finish: number };

// Points in metres of the model's own frame: the optimizer keeps them as whole numbers with a scale and a place on the node.
function points(node: Node): Point[] {
  const prim = node.getMesh()!.listPrimitives()[0]!;
  const [pos, nrm, rgb, part] = ["POSITION", "NORMAL", "COLOR_0", "_PART"].map((name) => prim.getAttribute(name)!) as [Accessor, Accessor, Accessor, Accessor];
  const m = node.getWorldMatrix();
  return Array.from({ length: pos.getCount() }, (_, i) => {
    const q = pos.getElement(i, []);
    const [a, b] = part.getElement(i, [] as number[]);
    return { p: [0, 1, 2].map((r) => m[r]! * q[0]! + m[4 + r]! * q[1]! + m[8 + r]! * q[2]! + m[12 + r]!), n: nrm.getElement(i, []), rgb: rgb.getElement(i, []).slice(0, 3), part: a!, finish: b! };
  });
}

const box = (list: Point[]) => [0, 1, 2].map((i) => [Math.min(...list.map((q) => q.p[i]!)), Math.max(...list.map((q) => q.p[i]!))] as [number, number]);
const cross = (u: number[], v: number[]) => [u[1]! * v[2]! - u[2]! * v[1]!, u[2]! * v[0]! - u[0]! * v[2]!, u[0]! * v[1]! - u[1]! * v[0]!];
const dot = (u: number[], v: number[]) => u.reduce((s, x, k) => s + x * v[k]!, 0);
const near = (a: number, b: number, tolerance: number, what: string) => assert.ok(Math.abs(a - b) <= tolerance, `${what}: ${a} against ${b}`);

const levels = await Promise.all(
  [0, 1, 2].map(async (lod) => {
    const doc = await readGlb(file(lod));
    const nodes = doc.getRoot().listNodes().filter((n) => n.getMesh());
    return { doc, kinds: new Map(nodes.map((n) => [n.getName(), { node: n, points: points(n), extras: n.getExtras() as Extras }])) };
  }),
);

test("vehicles: every measure has a source or is an assumption", () => {
  assert.deepEqual(issues, []);
  assert.deepEqual(Object.keys(params).filter((name) => params[name]!.shape), [...KINDS, ...RIDERS]);
});

test("vehicles: seven kinds and two riders under one node, one primitive each, the same four attributes in every level", () => {
  for (const [lod, { doc }] of levels.entries()) {
    const scene = doc.getRoot().listScenes()[0]!.listChildren();
    assert.deepEqual(scene.map((n) => n.getName()), ["vehicles"], `level ${lod}`);
    assert.deepEqual(scene[0]!.listChildren().map((n) => n.getName()), [...KINDS, ...RIDERS], `level ${lod}`);
    for (const node of scene[0]!.listChildren()) {
      const what = `${node.getName()}, level ${lod}`;
      assert.equal(node.getMesh()!.getName(), node.getName(), what);
      const prims = node.getMesh()!.listPrimitives();
      assert.equal(prims.length, 1, what);
      assert.deepEqual(prims[0]!.listSemantics().sort(), ["COLOR_0", "NORMAL", "POSITION", "_PART"], what);
      const part = prims[0]!.getAttribute("_PART")!;
      assert.deepEqual([part.getType(), part.getComponentType(), part.getNormalized()], ["VEC2", Accessor.ComponentType.UNSIGNED_BYTE, false], what);
    }
  }
});

test("vehicles: triangles and bytes within config/budget.yaml", () => {
  for (const [lod, { doc }] of levels.entries()) {
    for (const node of doc.getRoot().listNodes().filter((n) => n.getMesh())) {
      const most = (RIDERS.includes(node.getName()) ? budget.rider_triangles : budget.vehicle_triangles)[lod]!;
      const n = node.getMesh()!.listPrimitives()[0]!.getIndices()!.getCount() / 3;
      assert.ok(n <= most && n > most / 2, `${node.getName()}, level ${lod}: ${n} triangles, at most ${most}`);
    }
  }
  const bytes = [0, 1, 2].map((lod) => statSync(file(lod)).size);
  assert.ok(bytes[0]! + bytes[1]! + bytes[2]! <= budget.vehicle_bytes, `${bytes.join(" + ")} bytes`);
});

test("vehicles: the places of all kinds lie on one grid of half a millimetre", () => {
  for (const [lod, { kinds }] of levels.entries()) for (const [kind, { node }] of kinds) near(node.getScale()[0]! / 32767, 0.0005, 1e-7, `${kind}, level ${lod}`);
});

test("vehicles: parts and finishes that the viewer moves and paints, paint without a colour of its own", () => {
  for (const [lod, { kinds }] of levels.entries()) {
    for (const kind of KINDS) {
      const { points } = kinds.get(kind)!;
      const what = `${kind}, level ${lod}`;
      const manned = lod < 2 && kind !== "scooter";
      assert.deepEqual([...new Set(points.map((q) => q.part))].sort(), [...(PARTS[kind] ?? [0, 1, 2, 3, 4]), ...(manned ? [DRIVER] : [])], what);
      const finishes = new Set(points.map((q) => q.finish));
      for (const f of [PAINT, HEAD, TAIL, ...(kind === "scooter" ? [] : [GLASS])]) assert.ok(finishes.has(f), `${what}: finish ${f}`);
      assert.ok([...finishes].every((f) => f <= INSIDE), what);
      assert.equal(finishes.has(INSIDE), manned, `${what}: something behind the glass`);
      for (const q of points) {
        assert.equal(q.finish === DISPLAY, kind === "bus" && (q.part === 5 || q.part === 6), `${what}: only the letters are lit`);
        if (q.finish === PAINT) assert.ok(Math.max(...q.rgb) - Math.min(...q.rgb) < 0.01, `${what}: paint ${q.rgb}`);
        if (q.part === DRIVER) assert.equal(q.finish, INSIDE, `${what}: the driver sits behind glass`);
      }
      const plates = points.filter((q) => q.part === 0 && q.finish === MATT && q.rgb[1]! > 0.55).map((q) => q.p);
      const ends = [0, 1].map((end) => plates.filter(([x]) => (end ? x! > 0 : x! < 0)));
      for (const plate of ends) {
        const [wide, high] = [2, 1].map((axis) => Math.max(...plate.map((p) => p[axis]!)) - Math.min(...plate.map((p) => p[axis]!)));
        assert.ok(wide! > 0.2 && wide! < 0.5 && high! < 0.2, `${what}: only the plates are matt and so bright, ${wide} x ${high}`);
      }
    }
  }
});

test("vehicles: how clear a pane is: the windscreen and the windows behind it alike on levels 0 and 1, all closed on level 2", () => {
  for (const [lod, { kinds }] of levels.entries()) {
    for (const kind of KINDS.filter((k) => k !== "scooter")) {
      const clear = new Set(kinds.get(kind)!.points.filter((q) => q.finish === GLASS).map((q) => q.rgb[0]!.toFixed(2)));
      const closed = kind === "bus" || lod === 2 ? ["0.01"] : [];
      assert.deepEqual([...clear].sort(), [...closed, ...(lod < 2 ? ["0.50", "0.95"] : []), ...(lod === 0 ? ["1.00"] : [])], `${kind}, level ${lod}`);
    }
  }
});

test("vehicles: sizes as in params/vehicles.yaml, the same on level 1 to 2 cm and on level 2 to 4 cm, wheels on the road", () => {
  for (const kind of KINDS) {
    const first = levels[0]!.kinds.get(kind)!.extras;
    const [length, width, height] = params[kind]!.size;
    const out = kind === "bus" ? 0.03 : 0; // its bumper stands out on three sides
    near(first.body[0]!, length, 0.05 + out, `${kind}: length`);
    near(first.body[1]!, width, 0.03 + out, `${kind}: width without mirrors`);
    near(first.size[2]!, height, 0.03, `${kind}: height`);
    for (const [lod, { kinds }] of levels.entries()) {
      const what = `${kind}, level ${lod}`;
      const { points, extras } = kinds.get(kind)!;
      assert.deepEqual(extras, first, `${what}: the extras are those of level 0`);
      assert.deepEqual(Object.keys(extras).sort(), ["body", "pipe", "rim", "size", ...(kind === "scooter" ? ["steer"] : []), "wheels"], what);
      const own = box(points.filter((q) => q.part !== 5 && q.part !== 6)).map(([a, b]) => b - a);
      for (const [i, axis] of [0, 2, 1].entries()) near(own[axis]!, extras.size[i]!, [0.002, 0.02, 0.04][lod]!, `${what}: size ${i}`);
      near(box(points)[1]![0], 0, 0.005, `${what}: lowest point`);
      near(extras.wheels[0]![0]! - extras.wheels.at(-1)![0]!, params[kind]!.wheelbase, 1e-6, `${what}: wheelbase`);
      assert.equal(extras.wheels.length, wheelParts(kind).length, what);
      for (const [i, part] of wheelParts(kind).entries()) {
        const [x, y, z, r] = extras.wheels[i] as [number, number, number, number];
        const wheel = points.filter((q) => q.part === part);
        near(y, r, 1e-6, `${what}: wheel ${part} stands on the road`);
        near(Math.max(...wheel.map((q) => Math.hypot(q.p[0]! - x, q.p[1]! - y))), r, 0.005, `${what}: radius of wheel ${part}`);
        const light = wheel.filter((q) => q.finish === METAL || Math.max(...q.rgb) > 0.045).map((q) => Math.hypot(q.p[0]! - x, q.p[1]! - y));
        const over = Math.max(...light) - extras.rim * r;
        assert.ok(over > -0.001 && over < (lod === 2 ? 0.02 : 0.007), `${what}: the tyre of wheel ${part} begins ${over} m beyond \`rim\``);
        const [inner, outer] = box(wheel)[2]!;
        assert.ok(inner < z && z < outer, `${what}: wheel ${part} round its centre`);
        if (kind !== "scooter") assert.equal(Math.sign(z), i % 2 ? 1 : -1, `${what}: left wheels at -z`);
      }
    }
  }
});

test("vehicles: the riders sit in the frame of the scooter, hands on its grips, shoes on its footboard; cloth and helmet without a colour of their own", () => {
  const [x, y, z] = params.scooter!.shape.bars;
  for (const kind of RIDERS) {
    const first = levels[0]!.kinds.get(kind)!.extras;
    for (const [lod, { kinds }] of levels.entries()) {
      const what = `${kind}, level ${lod}`;
      const { points, extras } = kinds.get(kind)!;
      assert.deepEqual(Object.keys(extras), ["size"], what);
      assert.deepEqual(extras, first, `${what}: the extras are those of level 0`);
      assert.deepEqual([...new Set(points.map((q) => q.part))], [0], what);
      assert.deepEqual([...new Set(points.map((q) => q.finish))].sort((a, b) => a - b), [MATT, GLASS, JACKET, TROUSERS, SHELL], what);
      for (const q of points) if (q.finish >= JACKET) assert.ok(Math.max(...q.rgb) - Math.min(...q.rgb) < 0.01, `${what}: cloth ${q.rgb}`);
      const limits = box(points);
      const own = limits.map(([a, b]) => b - a);
      for (const [i, axis] of [0, 2, 1].entries()) near(own[axis]!, extras.size[i]!, lod === 0 ? 0.002 : 0.05, `${what}: size ${i}`);
      near(limits[1]![0], 0.29, 0.02, `${what}: soles`);
      for (const side of [1, -1]) {
        const hand = Math.min(...points.map((q) => Math.hypot(q.p[0]! - x, q.p[1]! - y, q.p[2]! - side * z)));
        assert.ok(hand < 0.05, `${what}: the nearest point is ${hand} m from the grip`);
      }
      const shell = box(points.filter((q) => q.finish === SHELL))[2]!;
      near(shell[1] - shell[0], 0.255, lod === 2 ? 0.03 : 0.02, `${what}: width of the helmet`);
    }
  }
});

test("vehicles: normals lie on the outer side of their triangles", () => {
  for (const [lod, { kinds }] of levels.entries()) {
    for (const [kind, { node, points }] of kinds) {
      const index = node.getMesh()!.listPrimitives()[0]!.getIndices()!.getArray()!;
      let wrong = 0;
      for (let i = 0; i < index.length; i += 3) {
        const [a, b, c] = [points[index[i]!]!, points[index[i + 1]!]!, points[index[i + 2]!]!];
        const [u, v] = [b, c].map((q) => q.p.map((x, k) => x - a.p[k]!)) as [number[], number[]];
        if (dot(cross(u, v), a.n.map((x, k) => x + b.n[k]! + c.n[k]!)) < 0) wrong++;
      }
      assert.ok(wrong <= index.length / 3 / 200, `${kind}, level ${lod}: ${wrong} of ${index.length / 3} triangles`);
    }
  }
});

test("vehicles: the two halves of a car meet without a spike", () => {
  for (const [lod, { kinds }] of levels.entries()) {
    for (const kind of KINDS.slice(0, 5)) {
      const aside = kinds.get(kind)!.points.filter((q) => q.part === 0 && q.p[0]! > 0 && Math.abs(q.p[2]!) < 1e-3 && Math.abs(q.n[2]!) > 0.3);
      assert.deepEqual(aside.map((q) => q.p), [], `${kind}, level ${lod}: points of the middle line that look to the side`);
    }
  }
});

test("vehicles: the paint of a car has no step", () => {
  const { kinds } = levels[0]!;
  for (const kind of KINDS.slice(0, 5)) {
    const { node, points } = kinds.get(kind)!;
    const index = node.getMesh()!.listPrimitives()[0]!.getIndices()!.getArray()!;
    for (let i = 0; i < index.length; i += 3) {
      const [a, b, c] = [points[index[i]!]!, points[index[i + 1]!]!, points[index[i + 2]!]!];
      if (a.part !== 0 || a.finish !== PAINT) continue;
      const flat = cross(b.p.map((x, k) => x - a.p[k]!), c.p.map((x, k) => x - a.p[k]!));
      const mean = a.n.map((x, k) => x + b.n[k]! + c.n[k]!);
      const lean = (Math.acos(Math.min(1, dot(flat, mean) / Math.hypot(...flat) / Math.hypot(...mean))) * 180) / Math.PI;
      assert.ok(Math.hypot(...flat) < 4e-4 || lean < 35, `${kind}: a face at ${a.p} leans ${lean} degrees from its normals`);
    }
  }
});

test("vehicles: a wheel seen from its side shows the front of every face", () => {
  for (const [lod, { kinds }] of levels.entries()) {
    for (const kind of KINDS) {
      const { node, points, extras } = kinds.get(kind)!;
      const index = node.getMesh()!.listPrimitives()[0]!.getIndices()!.getArray()!;
      for (const [i, part] of wheelParts(kind).entries()) {
        const [x, y, z, r] = extras.wheels[i] as [number, number, number, number];
        const side = Math.sign(z) || 1;
        const corners = Array.from({ length: index.length / 3 }, (_, t) => [0, 1, 2].map((k) => points[index[3 * t + k]!]!));
        const faces = corners.filter(([a]) => a!.part === part).map((f) => f.map((q) => q.p)) as [number[], number[], number[]][];
        let backs = 0;
        for (let n = 0; n < 500; n++) {
          const [rho, phi] = [0.97 * r * Math.sqrt((n + 0.5) / 500), n * 2.39996];
          const [px, py] = [x + rho * Math.cos(phi), y + rho * Math.sin(phi)];
          let [nearest, front] = [-Infinity, true];
          for (const [a, b, c] of faces) {
            const [ux, uy, vx, vy, wx, wy] = [b[0]! - a[0]!, b[1]! - a[1]!, c[0]! - a[0]!, c[1]! - a[1]!, px - a[0]!, py - a[1]!];
            const area = ux * vy - uy * vx;
            const [s, t] = [(wx * vy - wy * vx) / area, (ux * wy - uy * wx) / area];
            if (!(s >= 0 && t >= 0 && s + t <= 1)) continue;
            const out = side * (a[2]! + s * (b[2]! - a[2]!) + t * (c[2]! - a[2]!));
            if (out > nearest) [nearest, front] = [out, side * area > 0];
          }
          if (!front) backs++;
        }
        assert.ok(backs <= 5, `${kind}, level ${lod}, wheel ${part}: ${backs} of 500 rays meet the back of a face`);
      }
    }
  }
});

test("optimizeAsset leaves a level of the set as it was modelled: part and finish to the byte, extras, no points of two finishes made one", async () => {
  const dir = mkdtempSync(join(tmpdir(), "vehicles-"));
  try {
    const doc = new Document();
    const buffer = doc.createBuffer();
    const vec3 = (rows: number[][]) => doc.createAccessor().setType("VEC3").setArray(new Float32Array(rows.flat())).setBuffer(buffer);
    // Two triangles that share an edge; its points differ in colour, part and finish only.
    const bytes = [0, 1, 0, 1, 0, 1, 3, 0, 3, 0, 3, 0];
    const prim = doc
      .createPrimitive()
      .setAttribute("POSITION", vec3([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]]))
      .setAttribute("NORMAL", vec3(Array(6).fill([0, 0, 1])))
      .setAttribute("COLOR_0", vec3([...Array(3).fill([1, 1, 1]), ...Array(3).fill([0.02, 0.02, 0.02])]))
      .setAttribute("_PART", doc.createAccessor().setType("VEC2").setArray(new Uint8Array(bytes)).setBuffer(buffer))
      .setIndices(doc.createAccessor().setType("SCALAR").setArray(new Uint16Array([0, 1, 2, 3, 4, 5])).setBuffer(buffer))
      .setMaterial(doc.createMaterial("vehicle"));
    const extras = { size: [1, 0, 1], wheels: [[0.5, 0.25, 0, 0.25]], steer: { at: [0.1, 0.2, 0], axis: [-0.4462, 0.8949, 0] } };
    doc.createScene().addChild(doc.createNode("van").setMesh(doc.createMesh("van").addPrimitive(prim)).setExtras(extras));
    const raw = join(dir, "vehicles.lod1.glb");
    writeFileSync(raw, await (await createIO()).writeBinary(doc));
    await optimizeAsset(raw, join(dir, "out.glb"), "prop", 1, { scripted: true });

    const out = await readGlb(join(dir, "out.glb"));
    assert.equal(countTriangles(out), 2);
    const [set] = out.getRoot().listScenes()[0]!.listChildren();
    assert.equal(set!.getName(), "vehicles");
    const [node] = set!.listChildren();
    assert.deepEqual([node!.getName(), node!.getMesh()!.getName(), node!.getExtras()], ["van", "van", extras]);
    const kept = points(node!);
    assert.equal(kept.length, 6);
    assert.deepEqual(kept.map((q) => `${q.part} ${q.finish}`).sort(), [...Array(3).fill("0 1"), ...Array(3).fill("3 0")]);
    for (const q of kept) near(q.rgb[0]!, q.finish === PAINT ? 1 : 0.02, 0.003, "colour");
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

// Three minutes alone, eight while other sessions build on the same machine.
test("vehicles: the finished files are what the script makes of params/vehicles.yaml", { skip: !hasBlender, timeout: 1_200_000 }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "vehicles-"));
  try {
    await run("make", [`${dir}/vehicles.lod2.glb`, `SCRIPTED_DIR=${dir}`, `BLENDER=${blender}`], root, 1_200_000);
    for (const lod of [0, 1, 2]) {
      await optimizeAsset(join(dir, `vehicles.lod${lod}.glb`), join(dir, "out.glb"), "prop", lod, { scripted: true });
      assert.ok(readFileSync(join(dir, "out.glb")).equals(readFileSync(file(lod))), `level ${lod} is old: make optimize manifest`);
    }
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
