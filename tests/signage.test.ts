import { test } from "node:test";
import { srgbToLinear } from "../scripts/signage/build.ts";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { PNG } from "pngjs";
import { nodeNames, readGlb, countTriangles } from "../scripts/lib/gltf.ts";
import { loadSourced } from "../scripts/lib/sourced.ts";
import { buildSignage } from "../scripts/signage/build.ts";
import { loadSigns, renderBack, renderOptions, renderSign, type Sign } from "../scripts/signage/render.ts";

const root = join(import.meta.dirname, "..");
const budget = loadSourced(join(root, "config/budget.yaml")).plain as { sign_px_per_m: number };
const signs = loadSigns(join(root, "params/signage.yaml"));

function pngWidth(png: Buffer): number {
  return png.readUInt32BE(16);
}

type Rect = { x0: number; x1: number; z0: number; z1: number };
type Climb = { id?: string; kind?: string; x: number; z: number; length: number; rotation_deg: number };
const shell = loadSourced(join(root, "params/shell.yaml")).plain as {
  box: { length: number; width: number; centre_x: number };
  finishes: { wall_thickness: number };
  paid_area: { side_fence_z: number; side_exit: { x0: number; x1: number } };
  facilities: Climb[];
  street_stairs: Climb[];
  entrances: { id: string; passage: Rect[]; wells: Rect[] }[];
};

test("signage params: letters, numerals and pictograms, words over the side exit only, unique ids, provenance", () => {
  const raw = loadSourced(join(root, "params/signage.yaml"));
  assert.deepEqual(raw.issues, []);
  const ids = signs.map((s) => s.id);
  assert.equal(new Set(ids).size, ids.length);
  for (const s of (raw.plain as { signs: Record<string, unknown>[] }).signs) {
    assert.ok(!("text_id" in s) && !("text_en" in s), `${String(s.id)}: has text_id / text_en`);
  }
  for (const s of signs) {
    assert.match(s.id, /^SIGN-/);
    assert.ok(Boolean(s.source) !== Boolean(s.assumption), `${s.id}: exactly one of source|assumption`);
    assert.match(s.badge, /^([A-F1-2]|BHI)?$/, `${s.id}: badge ${s.badge}`);
  }
  const kinds = new Set(signs.map((s) => s.kind));
  for (const k of ["entrance", "exit", "escalator", "stair", "lift", "platform", "station-code", "toilets", "nursing", "prayer", "health", "info"] as const) {
    assert.ok(kinds.has(k), `no ${k} sign`);
  }
  const of = (kind: string) => signs.filter((s) => s.kind === kind);
  assert.deepEqual(of("entrance").map((s) => s.badge).sort(), ["A", "B", "C", "D", "E", "F"]);
  assert.deepEqual(of("platform").map((s) => s.badge).sort(), ["1", "2"]);
  const codes = of("station-code");
  assert.ok(codes.every((s) => s.badge === "BHI" && Math.abs(Math.abs(s.position[2]) - 9.68) < 1e-9), "station code on both track walls");
  assert.ok(codes.some((s) => s.position[2] < 0) && codes.some((s) => s.position[2] > 0), "station code both sides");
  for (const s of signs.filter((x) => !["entrance", "platform", "station-code"].includes(x.kind))) assert.equal(s.badge, "", `${s.id}: pictogram only`);
  assert.deepEqual(signs.filter((s) => s.text).map((s) => [s.id, s.text]), [["SIGN-exit-5", "Keluar / Exit"]]);
});

test("every sign lies inside the box or an entrance passage", () => {
  const hx = shell.box.length / 2 - shell.finishes.wall_thickness;
  const hz = shell.box.width / 2 - shell.finishes.wall_thickness;
  const passages = shell.entrances.flatMap((e) => e.passage);
  for (const s of signs) {
    const [x, , z] = s.position;
    const inBox = Math.abs(x - shell.box.centre_x) <= hx && Math.abs(z) <= hz;
    assert.ok(inBox || passages.some((r) => r.x0 <= x && x <= r.x1 && r.z0 <= z && z <= r.z1), `${s.id} at (${x}, ${z}) outside the box and passages`);
  }
});

// Those that hang: all that are not on a wall.
const hung = signs.filter((s) => !["station-code", "toilets", "nursing", "prayer", "health", "info"].includes(s.kind));

// Image right is world (cos r, 0, -sin r) (build.ts: quad local +X = texture u 1, front +Z, rotated by r about +Y).
const pointsX = (s: Sign): number => Math.sign((s.arrow === "right" ? 1 : s.arrow === "left" ? -1 : 0) * Math.cos((s.rotation_deg * Math.PI) / 180));

test("directional arrows: entrance signs point to the side on which their stair or escalator starts", () => {
  const directional = new Set(["entrance", "exit", "escalator", "stair", "lift"]);
  const climbs = [...shell.facilities.filter((f) => f.kind === "stair" || f.kind === "escalator"), ...shell.street_stairs];
  for (const s of signs) {
    assert.equal(s.arrow !== undefined, directional.has(s.kind), `${s.id}: arrow only on directional signs`);
    if (s.kind !== "entrance") continue;
    const { wells } = shell.entrances.find((e) => e.id === `ENT-${s.badge}`)!;
    const feet = climbs.filter((f) => wells.some((w) => w.x0 < f.x && f.x < w.x1 && w.z0 < f.z && f.z < w.z1)).map((f) => f.x - (Math.cos((f.rotation_deg * Math.PI) / 180) * f.length) / 2);
    assert.ok(feet.length > 0, `${s.id}: no way up`);
    for (const foot of feet) assert.equal(pointsX(s), Math.sign(foot - s.position[0]), `${s.id}: arrow ${s.arrow}, a way up starts at x ${foot}`);
  }
  assert.equal(signs.find((s) => s.id === "SIGN-entrance-D")?.arrow, "right", "Entrance D runs south (-X); the sign faces -Z");
});

test("signs in the hall and at Entrance B point to the lifts, the stair and the escalator to the street", () => {
  for (const [id, to] of [["SIGN-lift-3", "LFT-2"], ["SIGN-lift-4", "LFT-3"], ["SIGN-stair-4", "STR-C2"], ["SIGN-escalator-3", "ESC-C2"]]) {
    const sign = signs.find((s) => s.id === id);
    const way = shell.facilities.find((f) => f.id === to)!;
    assert.ok(sign, id);
    assert.equal(sign.kind, way.kind);
    assert.equal(Math.sign(Math.cos((sign.rotation_deg * Math.PI) / 180)), -Math.sign(sign.position[2]), `${id}: its back to the hall`);
    assert.equal(pointsX(sign), Math.sign(way.x - sign.position[0]), `${id}: arrow ${sign.arrow}, ${to} at x ${way.x}`);
  }
});

test("the way out in the side fence has its sign over the middle, read from the paid area, its words clear of the arrow", () => {
  const sign = signs.find((s) => s.id === "SIGN-exit-5")!, { side_fence_z: fence, side_exit: exit } = shell.paid_area;
  assert.equal(sign.position[0], (exit.x0 + exit.x1) / 2);
  assert.ok(sign.position[2] > fence && sign.rotation_deg === 0 && sign.arrow === "ahead" && !sign.both_sides);
  const { png } = renderSign(sign), { width: w, height: h, data } = PNG.sync.read(png);
  // The arrow stands h * 0.68 from the right edge.
  const column = Math.round(w - h * 0.68) - 8;
  for (let y = 0; y < h; y++) assert.ok(data[(y * w + column) * 4]! < 40, `a letter reaches the arrow at row ${y}`);
});

// One walks up to these from both ends of the platform, and the views "Insiden", "Peron" and "Bangku peron" look at their backs.
test("the numbers and the exit signs over the lanes of the platform have their face on both sides, never one that points left or right", () => {
  assert.deepEqual(signs.filter((s) => s.both_sides).map((s) => s.id).sort(), ["SIGN-exit-1", "SIGN-exit-2", "SIGN-exit-3", "SIGN-exit-4", "SIGN-platform-1", "SIGN-platform-2"]);
  const dir = mkdtempSync(join(tmpdir(), "signage-both-"));
  const turned = readFileSync(join(root, "params/signage.yaml"), "utf8").replace(/(SIGN-exit-1,.*)arrow: ahead/, "$1arrow: left");
  writeFileSync(join(dir, "signage.yaml"), turned);
  assert.throws(() => loadSigns(join(dir, "signage.yaml")), /SIGN-exit-1: a sign with both_sides cannot point left or right/);
});

// World x and z to that side of somebody who reads the back: there the image runs the other way.
const towards = (s: Sign, side: "left" | "right"): [number, number] => {
  const r = (s.rotation_deg * Math.PI) / 180, turn = side === "right" ? 1 : -1;
  return [Math.round(-Math.cos(r)) * turn, Math.round(Math.sin(r)) * turn];
};

test("a hung sign tells those who come from behind something too: at the foot of a stair the platforms, behind a letter the way to the nearest gates, else its own symbol", () => {
  const gates = shell.facilities.filter((f) => f.kind === "gate");
  for (const s of hung) {
    assert.ok(Boolean(s.both_sides) !== Boolean(s.back), `${s.id}: its back is blank, or has two faces`);
    if (!s.back) continue;
    const arrows = (["left", "right"] as const).filter((side) => s.back![side] !== undefined);
    if (s.position[1] === 2.95 && (s.kind === "stair" || s.kind === "escalator")) {
      assert.equal(s.back.kind, "platform", `${s.id}: the train`);
      for (const side of arrows) assert.equal(s.back[side], towards(s, side)[1] < 0 ? "1" : "2", `${s.id}: ${side} of the reader`);
    } else if (s.kind === "entrance") {
      const x = s.position[0], nearest = gates.toSorted((a, b) => Math.abs(a.x - x) - Math.abs(b.x - x))[0]!;
      assert.equal(s.back.kind, "platform", `${s.id}: the train`);
      assert.deepEqual(arrows.map((side) => [towards(s, side)[0], s.back![side]]), [[Math.sign(nearest.x - x), ""]], `${s.id}: ${nearest.id} at x ${nearest.x}`);
    } else assert.deepEqual(s.back, { kind: s.kind }, `${s.id}: its own symbol, no arrow`);
  }
  for (const foot of [["SIGN-escalator-1", "SIGN-stair-1"], ["SIGN-escalator-2", "SIGN-stair-2"], ["SIGN-stair-3"]]) {
    const numbers = signs.filter((s) => foot.includes(s.id)).flatMap((s) => [s.back?.left, s.back?.right].filter(Boolean));
    assert.deepEqual(numbers.sort(), ["1", "2"], `${foot.join(" and ")}: both platforms, each once`);
  }
});

test("what a back shows lies in the middle of its panel, clear of the edges, and its only text is the number of a platform", () => {
  for (const s of hung.filter((x) => x.back)) {
    const back = renderBack(s, s.back!), front = renderSign(s);
    assert.deepEqual([back.widthPx, back.heightPx], [front.widthPx, front.heightPx], s.id);
    assert.deepEqual([...back.svg.matchAll(/<text\b[^>]*>([^<]*)<\/text>/g)].map((m) => m[1]), [s.back!.left, s.back!.right].filter(Boolean), `${s.id}: text`);
    const { width: w, height: h, data } = PNG.sync.read(back.png);
    const bright = Array.from({ length: w }, (_, x) => x).filter((x) => Array.from({ length: h }, (_, y) => data[(y * w + x) * 4]!).some((v) => v > 128));
    const [left, right] = [bright[0]!, w - 1 - bright.at(-1)!];
    assert.ok(Math.min(left, right) > h * 0.09, `${s.id}: ${left} and ${right} px to the edges`);
    assert.ok(Math.abs(left - right) < h * 0.08, `${s.id}: not in the middle, ${left} and ${right} px to the edges`);
    // An arrow that points outwards ends in a tip of a few pixels; a train, a number or a shaft in an upright edge.
    const tip = (x: number) => Array.from({ length: h }, (_, y) => data[(y * w + x) * 4]!).filter((v) => v > 128).length < h * 0.03;
    if (s.back!.kind === "platform") assert.deepEqual([tip(bright[0]!), tip(bright.at(-1)!)], [s.back!.left !== undefined, s.back!.right !== undefined], `${s.id}: arrows drawn`);
  }
});

test("render options never use system fonts and embed Archivo semibold + condensed", () => {
  const o = renderOptions(512);
  assert.equal(o.font?.loadSystemFonts, false);
  assert.equal(o.font?.defaultFontFamily, "Archivo");
  assert.deepEqual(o.font?.fontFiles?.map((f) => f.split("/").pop()), ["Archivo-SemiBold.ttf", "ArchivoCondensed-SemiBold.ttf"]);
  assert.deepEqual(o.fitTo, { mode: "width", value: 512 });
});

test("every sign meets px per metre and mod-4 width; its only SVG text is its badge or its words", () => {
  for (const s of signs) {
    const r = renderSign(s);
    assert.equal(r.widthPx % 4, 0);
    assert.equal(pngWidth(r.png), r.widthPx);
    assert.ok(r.widthPx / s.width_m >= budget.sign_px_per_m, `${s.id} px/m`);
    const texts = [...r.svg.matchAll(/<text\b[^>]*>([^<]*)<\/text>/g)].map((m) => m[1]);
    assert.deepEqual(texts, [s.badge, s.text].filter(Boolean), `${s.id}: text elements`);
    for (const t of texts) assert.ok(t!.length === 1 || t === "BHI" || t === s.text, `${s.id}: text ${t}`);
    assert.ok(r.svg.includes("#111721"));
    for (const hex of ["#4AAB48", "#24478C", "#F5C662"]) assert.ok(!r.svg.toUpperCase().includes(hex), `${s.id}: removed brand colour ${hex}`);
    for (const m of r.svg.matchAll(/<text\b[^>]*font-family="([^"]+)"[^>]*>([^<]*)</g)) {
      assert.equal(m[1], m[2]!.length >= 3 ? "Archivo Condensed" : "Archivo", `${s.id}: ${m[2]} family`);
    }
  }
  const code = renderSign(signs.find((s) => s.kind === "station-code") as Sign);
  assert.ok(code.svg.includes("#962523") && code.svg.includes("#FFFFFF"));
});

test("rendering twice yields byte-identical PNG", () => {
  for (const s of signs) assert.ok(renderSign(s).png.equals(renderSign(s).png), s.id);
});

test("glb has SIGNAGE root and one textured quad node per sign; build is deterministic", async () => {
  const dir = mkdtempSync(join(tmpdir(), "signage-"));
  const a = join(dir, "a.glb");
  const b = join(dir, "b.glb");
  await buildSignage(signs, a, join(dir, "pa"));
  await buildSignage(signs, b, join(dir, "pb"));
  assert.ok(readFileSync(a).equals(readFileSync(b)), "glb differs between runs");

  const doc = await readGlb(a);
  const names = nodeNames(doc);
  assert.ok(names.includes("SIGNAGE"));
  for (const s of signs) {
    assert.equal(names.filter((n) => n === s.id).length, 1, s.id);
    const node = doc.getRoot().listNodes().find((n) => n.getName() === s.id);
    assert.ok(node);
    const [front, back] = node.getMesh()?.listPrimitives() ?? [];
    assert.equal(node.getMesh()?.listPrimitives().length, 2, `${s.id}: front + back`);
    if (s.both_sides || s.back) {
      const image = s.back ? renderBack(s, s.back).png : renderSign(s).png;
      assert.ok(image.equals(back?.getMaterial()?.getBaseColorTexture()?.getImage() ?? Buffer.alloc(0)), `${s.id}: the picture on its back`);
      // x and y of a corner, u and v there. Seen from behind, +X is on the left: there the image starts, with its first row on top.
      const at = (i: number) => [...back!.getAttribute("POSITION")!.getElement(i, []).slice(0, 2).map(Math.sign), ...back!.getAttribute("TEXCOORD_0")!.getElement(i, [])];
      assert.deepEqual([0, 1, 2, 3].map(at), [[-1, -1, 1, 1], [1, -1, 0, 1], [1, 1, 0, 0], [-1, 1, 1, 0]], `${s.id}: readable from behind`);
    } else {
      assert.equal(back?.getMaterial()?.getName(), "mat.sign-panel", `${s.id}: back is the plain sign-panel backing`);
      assert.deepEqual(back?.getMaterial()?.getBaseColorFactor(), [...srgbToLinear("#111721"), 1]);
    }
    assert.deepEqual(Array.from(back?.getAttribute("NORMAL")?.getElement(0, []) ?? []), [0, 0, -1], `${s.id}: back faces -Z`);
    const mat = front?.getMaterial();
    assert.equal(mat?.getName(), `mat.sign-${s.id}`);
    assert.ok(mat?.getBaseColorTexture()?.getImage());
    assert.equal(mat?.getMetallicFactor(), 0);
    for (const m of [mat, back?.getMaterial()]) assert.equal(m?.getRoughnessFactor(), 1, `${s.id}: matt, or it mirrors a lamp`);
    const ex = node.getExtras() as { pxPerMetre: number; widthM: number; heightM: number; kind: string };
    assert.ok(ex.pxPerMetre >= budget.sign_px_per_m);
    assert.equal(ex.widthM, s.width_m);
    assert.equal(ex.kind, s.kind);
    node.getTranslation().forEach((v, i) => assert.ok(Math.abs(v - (s.position[i] as number)) < 1e-4));
  }
  assert.equal(countTriangles(doc), signs.length * 4);
  const pictures = new Set(signs.flatMap((s) => (s.back ? [renderBack(s, s.back).svg] : [])));
  assert.equal(doc.getRoot().listTextures().length, signs.length + pictures.size, "backs that look alike share one picture");
});
