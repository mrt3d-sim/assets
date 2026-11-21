import assert from "node:assert/strict";
import { test } from "node:test";
import { Document, getBounds, type Node } from "@gltf-transform/core";
import sharp from "sharp";
import { type Repaint, type V3, composeHead, fitNose, jointSection, repaintTexels, worldVertices } from "../scripts/compose.ts";
import { countTriangles, createIO } from "../scripts/lib/gltf.ts";
import { prismNode, ring } from "./ratangga-fixture.ts";

const CAR: V3 = [20, 3.7, 3.0];
const NOSE: V3 = [1.5, 3.7, 3.0];

// Closed box mesh [x0, x1] x [y0, y1] x [z0, z1] (12 triangles) under `parent`, optionally with a texture.
function boxNode(doc: Document, name: string, [x0, x1]: number[], [y0, y1]: number[], [z0, z1]: number[], tex?: Uint8Array): Node {
  const p: number[] = [];
  for (const x of [x0, x1]) for (const y of [y0, y1]) for (const z of [z0, z1]) p.push(x!, y!, z!);
  const idx = [0, 1, 3, 0, 3, 2, 4, 6, 7, 4, 7, 5, 0, 4, 5, 0, 5, 1, 2, 3, 7, 2, 7, 6, 0, 2, 6, 0, 6, 4, 1, 5, 7, 1, 7, 3];
  const buffer = doc.getRoot().listBuffers()[0] ?? doc.createBuffer();
  const prim = doc
    .createPrimitive()
    .setAttribute("POSITION", doc.createAccessor().setType("VEC3").setArray(new Float32Array(p)).setBuffer(buffer))
    .setIndices(doc.createAccessor().setType("SCALAR").setArray(new Uint16Array(idx)).setBuffer(buffer));
  const mat = doc.createMaterial(`${name}-mat`);
  if (tex) mat.setBaseColorTexture(doc.createTexture(`${name}-tex`).setMimeType("image/png").setImage(tex));
  prim.setMaterial(mat);
  return doc.createNode(name).setMesh(doc.createMesh(name).addPrimitive(prim));
}

function partDoc(rootName: string, children: (doc: Document) => Node[]): Document {
  const doc = new Document();
  doc.createBuffer();
  const root = doc.createNode(rootName);
  for (const c of children(doc)) root.addChild(c);
  doc.createScene().addChild(root);
  return doc;
}

const bodyLength = CAR[0] - NOSE[0];
// Head car body part as scripts/blender/props.py builds it: x from -10 to 8.5, base y = 0, centred on Z.
function body(): Document {
  return partDoc("ratangga-head-body", (d) => [boxNode(d, "ratangga-head-body-shell", [-10, -10 + bodyLength], [0, 3.7], [-1.5, 1.5])]);
}

// Scripted nose part in its module frame: joint at -0.75, tip at +0.75.
function scriptedNose(): Document {
  return partDoc("ratangga-head-nose", (d) => [boxNode(d, "ratangga-head-nose-shell", [-0.75, 0.75], [0, 3.7], [-1.5, 1.5])]);
}

// A raw "Tripo3D" nose, `k` times the module size, off-centre: tip along raw +Z, right-hand side raw -X
// (rawFront -x), so raw X is the width and raw Z the length. aspect = [width, height, length] factors.
function tripoNose(k: number, aspect: V3 = [1, 1, 1], tex?: Uint8Array): Document {
  const [w, h, l] = [3.0 * k * aspect[0], 3.7 * k * aspect[1], 1.5 * k * aspect[2]];
  return partDoc("tripo_node_x", (d) => [boxNode(d, "tripo_mesh", [-w / 2 + 0.3, w / 2 + 0.3], [-0.2, -0.2 + h], [5, 5 + l], tex)]);
}

const opts = { id: "ratangga-head", carSize: CAR, noseSize: NOSE, noseFaces: 20000, jointSlabRatio: 0.05, tolerance: 0.05, lengthTolerance: 0.005, roofProbes: [3.2, 3.45, 3.6] };

function ringBody(): Document {
  return partDoc("ratangga-head-body", (d) => [prismNode(d, "ratangga-head-body-shell", ring(), -10, -10 + bodyLength)]);
}

function ringNose(profile: [number, number][]): Document {
  return partDoc("ratangga-head-nose", (d) => [prismNode(d, "ratangga-head-nose-shell", profile, -0.75, 0.75)]);
}

test("jointSection: width, height and centre of the vertex slab at one end", () => {
  const verts: V3[] = [
    [0, 0, -1],
    [0, 2, 1],
    [0.05, 3, 2],
    [5, 9, 9],
  ];
  assert.deepEqual(jointSection(verts, "min", 0.1), { xEnd: 0, width: 3, height: 3, yMin: 0, yMax: 3, zCentre: 0.5 });
  assert.deepEqual(jointSection(verts, "max", 0.1), { xEnd: 5, width: 0, height: 0, yMin: 9, yMax: 9, zCentre: 9 });
});

test("fitNose: scripted nose fits at scale 1 with zero residual; least-squares uniform scale on width/height", () => {
  const b = worldVertices(body());
  const fit = fitNose(b, worldVertices(scriptedNose()), opts);
  assert.equal(fit.scale, 1);
  assert.deepEqual(fit.residualMm, { width: 0, height: 0, crown: 0, roof: 0 });
  assert.deepEqual(fit.translation.map((v) => +v.toFixed(9)), [9.25, 0, 0]);
  assert.equal(+fit.length.toFixed(9), 20);
  assert.deepEqual(fit.issues, []);

  // Twice the size, oriented: scale 0.5.
  const big = fitNose(b, worldVertices(tripoNose(2), "-x"), opts);
  assert.ok(Math.abs(big.scale - 0.5) < 1e-6, String(big.scale));
  assert.deepEqual(big.issues, []);

  // 10% too wide: least squares splits the mismatch between width and height.
  const wide = fitNose(b, worldVertices(tripoNose(1, [1.1, 1, 1]), "-x"), opts);
  const [w, h] = [3.3, 3.7];
  assert.ok(Math.abs(wide.scale - (w * 3 + h * 3.7) / (w * w + h * h)) < 1e-6, "float32 positions");
  assert.ok(wide.residualMm.width > 50 && wide.residualMm.height < 0, JSON.stringify(wide.residualMm));
  assert.equal(wide.residualMm.crown, wide.residualMm.height, "base on the floor: the crown step equals the height step");
  assert.match(wide.issues.join("\n"), /nose width residual \+\d+\.\d mm exceeds ±50 mm/);
});

test("fitNose: a nose of the wrong length fails the composed 20 m length (±scale_tolerance)", () => {
  const long = fitNose(worldVertices(body()), worldVertices(tripoNose(1, [1, 1, 1.2]), "-x"), opts);
  assert.deepEqual(long.residualMm, { width: 0, height: 0, crown: 0, roof: 0 });
  assert.match(long.issues.join("\n"), /composed length 20\.300 m differs from 20 m by more than ±0\.5%/);
});

test("fitNose roof curve (review I-1): half-width at eave, mid-roof and near the crown; flat and narrow roofs fail", () => {
  const body = worldVertices(ringBody());
  const same = fitNose(body, worldVertices(ringNose(ring())), opts);
  assert.deepEqual(same.residualMm, { width: 0, height: 0, crown: 0, roof: 0 });
  assert.deepEqual(same.issues, []);
  assert.deepEqual(same.roofProbesMm.map((p) => p.mm), [0, 0, 0]);

  const flat = fitNose(body, worldVertices(ringNose([[1.5, 0], [1.5, 3.7], [-1.5, 3.7], [-1.5, 0]])), opts);
  assert.deepEqual([flat.residualMm.width, flat.residualMm.height, flat.residualMm.crown], [0, 0, 0], "a flat-roof box has the same bounding box");
  assert.ok(flat.residualMm.roof > 500, `flat roof is wider near the crown: ${flat.residualMm.roof} mm`);
  assert.match(flat.issues.join("\n"), /nose roof residual \+\d+\.\d mm exceeds ±50 mm/);

  const narrow = fitNose(body, worldVertices(ringNose(ring(0.7))), opts);
  assert.deepEqual([narrow.residualMm.width, narrow.residualMm.height], [0, 0]);
  assert.ok(narrow.residualMm.roof < -50, `narrow roof shoulder: ${narrow.residualMm.roof} mm`);
  assert.match(narrow.issues.join("\n"), /nose roof residual -\d+\.\d mm/);

  const lowEave = fitNose(body, worldVertices(ringNose(ring(1, 2.9))), opts);
  assert.ok(lowEave.residualMm.roof < -50, `roof curve starting 0.3 m lower: ${lowEave.residualMm.roof} mm`);
});

test("repaintTexels: blue to the livery stripe / navy, neutrals to the body colour, dark, bright and other hues kept", () => {
  const rp: Repaint = {
    dark_max: 0.12,
    bright_min: 0.85,
    neutral_saturation_max: 0.18,
    blue_hue_min: 190,
    blue_hue_max: 260,
    navy_lightness_max: 0.35,
    stripe: [0x15, 0x4d, 0x95],
    navy: [0x28, 0x2c, 0x61],
    body: [0xc4, 0xc8, 0xce],
  };
  const px = [
    [10, 10, 12], // dark: kept
    [250, 250, 250], // bright: kept
    [120, 120, 124], // neutral -> body
    [60, 120, 200], // stripe blue
    [30, 35, 90], // navy
    [220, 40, 40], // red display: kept
  ];
  const data = new Uint8Array(px.flatMap((p) => [...p, 255]));
  const stats = repaintTexels(data, rp);
  const out = [...Array(px.length).keys()].map((i) => [...data.subarray(i * 4, i * 4 + 3)]);
  assert.deepEqual(out[0], px[0]);
  assert.deepEqual(out[1], px[1]);
  assert.deepEqual(out[2], [0xc4, 0xc8, 0xce], "the only neutral texel is the mean, so it becomes the body colour");
  assert.deepEqual(out[3], [0x15, 0x4d, 0x95]);
  assert.deepEqual(out[4], [0x28, 0x2c, 0x61]);
  assert.deepEqual(out[5], px[5]);
  assert.deepEqual(stats, { kept: 3, neutral: 1, stripe: 1, navy: 1 });
  assert.equal(data[3], 255, "alpha untouched");
});

test("composeHead: one root, body and nose sub-nodes, nose fitted, repainted, extras recorded; deterministic", async () => {
  const tex = await sharp({ create: { width: 4, height: 4, channels: 4, background: { r: 60, g: 120, b: 200, alpha: 1 } } }).png().toBuffer();
  const make = async () =>
    composeHead({ ...opts, body: body(), nose: tripoNose(2, [1, 1, 1], new Uint8Array(tex)), source: "tripo", rawFront: "-x", repaint: { dark_max: 0.12, bright_min: 0.85, neutral_saturation_max: 0.18, blue_hue_min: 190, blue_hue_max: 260, navy_lightness_max: 0.35, stripe: [1, 2, 3], navy: [4, 5, 6], body: [7, 8, 9] } });
  const { doc, fit } = await make();
  const scene = doc.getRoot().getDefaultScene() ?? doc.getRoot().listScenes()[0];
  assert.equal(doc.getRoot().listScenes().length, 1);
  assert.deepEqual(scene?.listChildren().map((n) => n.getName()), ["ratangga-head"]);
  const root = scene!.listChildren()[0]!;
  assert.deepEqual(root.listChildren().map((n) => n.getName()), ["ratangga-head-body", "ratangga-head-nose"]);
  const { min, max } = getBounds(scene!);
  assert.deepEqual([...min, ...max].map((v) => +v.toFixed(6)), [-10, 0, -1.5, 10, 3.7, 1.5]);
  const nose = root.listChildren()[1]!;
  assert.deepEqual(nose.getExtras(), { noseSource: "tripo", uniformScale: +fit.scale.toFixed(6), residualMm: { width: 0, height: 0, crown: 0, roof: 0 } });
  const { data } = await sharp(doc.getRoot().listTextures()[0]!.getImage()!).raw().toBuffer({ resolveWithObject: true });
  assert.deepEqual([...data.subarray(0, 3)], [1, 2, 3], "nose texture repainted to the stripe colour");
  assert.equal(countTriangles(doc), 24);
  const io = await createIO();
  const again = await make();
  assert.ok(Buffer.from(await io.writeBinary(doc)).equals(Buffer.from(await io.writeBinary(again.doc))), "byte-identical");
});

test("composeHead: a Tripo3D nose of 2 x face_limit triangles fits a budget of 2 x face_limit", async () => {
  const faceLimit = 6;
  const nose = tripoNose(1);
  assert.equal(countTriangles(nose), 2 * faceLimit);
  const composed = await composeHead({ ...opts, noseFaces: 2 * faceLimit, body: body(), nose, source: "tripo", rawFront: "-x" });
  assert.equal(countTriangles(composed.doc) - countTriangles(body()), 2 * faceLimit);
  await assert.rejects(composeHead({ ...opts, noseFaces: faceLimit, body: body(), nose: tripoNose(1), source: "tripo", rawFront: "-x" }), /nose has 12 triangles > its triangle budget 6/);
});

test("composeHead fails loudly: residual over tolerance, nose over its face budget", async () => {
  await assert.rejects(composeHead({ ...opts, body: body(), nose: tripoNose(1, [1.2, 1, 1]), source: "tripo", rawFront: "-x" }), /ratangga-head: nose does not fit the body.*width residual/s);
  await assert.rejects(composeHead({ ...opts, noseFaces: 10, body: body(), nose: scriptedNose(), source: "scripted", rawFront: null }), /nose has 12 triangles > its triangle budget 10/);
});
