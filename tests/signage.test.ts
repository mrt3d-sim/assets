import { test } from "node:test";
import { srgbToLinear } from "../scripts/signage/build.ts";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { nodeNames, readGlb, countTriangles } from "../scripts/lib/gltf.ts";
import { loadSourced } from "../scripts/lib/sourced.ts";
import { movedTo } from "../scripts/move.ts";
import { buildSignage } from "../scripts/signage/build.ts";
import { loadSigns, renderOptions, renderSign, type Sign } from "../scripts/signage/render.ts";

const root = join(import.meta.dirname, "..");
const budget = loadSourced(join(root, "config/budget.yaml")).plain as { sign_px_per_m: number };
const signs = loadSigns(join(root, "params/signage.yaml"));

function pngWidth(png: Buffer): number {
  return png.readUInt32BE(16);
}

type Rect = { name?: string; x0: number; x1: number; z0: number; z1: number };
const shell = loadSourced(join(root, "params/shell.yaml")).plain as {
  box: { length: number; width: number; centre_x: number };
  finishes: { wall_thickness: number };
  entrances: { id: string; x: number; z: number; passage: Rect[] }[];
};
// The entrances are traced with east and west exchanged, and A, C and D in other places; signs stand in the delivered frame
// (docs/specification.md "Traced and delivered", "Moved without a bake"). The channel of C is gone: its stair starts in the link.
const northOf = (x: number, z: number): number => movedTo([x, 8, z])![0];
for (const e of shell.entrances) {
  e.x = northOf(e.x, -e.z);
  e.passage = e.passage.filter((r) => r.name !== "C-channel");
  for (const r of e.passage) {
    [r.z0, r.z1] = [-r.z1, -r.z0];
    const z = (r.z0 + r.z1) / 2;
    [r.x0, r.x1] = [northOf(r.x0, z), northOf(r.x1, z)];
  }
}

test("signage params: letters, numerals and pictograms only, unique ids, provenance", () => {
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

// Image right is world (cos r, 0, -sin r) (build.ts: quad local +X = texture u 1, front +Z, rotated by r about +Y).
test("directional arrows: entrance signs point towards their street end, others ahead", () => {
  const directional = new Set(["entrance", "exit", "escalator", "stair", "lift"]);
  for (const s of signs) {
    assert.equal(s.arrow !== undefined, directional.has(s.kind), `${s.id}: arrow only on directional signs`);
    if (s.kind !== "entrance") continue;
    const ent = shell.entrances.find((e) => e.id === `ENT-${s.badge}`)!;
    const dx = ent.x - s.position[0];
    // The mouth: the passage rect under the sign (x range) nearest to it in z (D and E share the D/E connector).
    const [sx, , sz] = s.position;
    const zDist = (r: Rect) => Math.max(r.z0 - sz, sz - r.z1, 0);
    const mouth = shell.entrances.flatMap((e) => e.passage).filter((r) => r.x0 <= sx && sx <= r.x1).sort((a, b) => zDist(a) - zDist(b))[0];
    assert.ok(mouth, `${s.id}: not over a passage`);
    if (mouth.x0 <= ent.x && ent.x <= mouth.x1) {
      assert.equal(s.arrow, "ahead", `${s.id}: street end through the mouth`);
      continue;
    }
    const sign = s.arrow === "right" ? 1 : s.arrow === "left" ? -1 : 0;
    const worldX = sign * Math.cos((s.rotation_deg * Math.PI) / 180);
    assert.equal(Math.sign(worldX), Math.sign(dx), `${s.id}: arrow ${s.arrow} points ${worldX > 0 ? "+X" : "-X"}, ENT x ${ent.x}`);
  }
  assert.equal(signs.find((s) => s.id === "SIGN-entrance-D")?.arrow, "right", "Entrance D runs south (-X); the sign faces -Z");
});

test("render options never use system fonts and embed Archivo semibold + condensed", () => {
  const o = renderOptions(512);
  assert.equal(o.font?.loadSystemFonts, false);
  assert.equal(o.font?.defaultFontFamily, "Archivo");
  assert.deepEqual(o.font?.fontFiles?.map((f) => f.split("/").pop()), ["Archivo-SemiBold.ttf", "ArchivoCondensed-SemiBold.ttf"]);
  assert.deepEqual(o.fitTo, { mode: "width", value: 512 });
});

test("every sign meets px per metre and mod-4 width; its only SVG text is its badge", () => {
  for (const s of signs) {
    const r = renderSign(s);
    assert.equal(r.widthPx % 4, 0);
    assert.equal(pngWidth(r.png), r.widthPx);
    assert.ok(r.widthPx / s.width_m >= budget.sign_px_per_m, `${s.id} px/m`);
    const texts = [...r.svg.matchAll(/<text\b[^>]*>([^<]*)<\/text>/g)].map((m) => m[1]);
    assert.deepEqual(texts, s.badge ? [s.badge] : [], `${s.id}: text elements`);
    for (const t of texts) assert.ok(t!.length === 1 || t === "BHI", `${s.id}: text ${t}`);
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
    assert.equal(back?.getMaterial()?.getName(), "mat.sign-panel", `${s.id}: back is the plain sign-panel backing`);
    assert.deepEqual(back?.getMaterial()?.getBaseColorFactor(), [...srgbToLinear("#111721"), 1]);
    assert.deepEqual(Array.from(back?.getAttribute("NORMAL")?.getElement(0, []) ?? []), [0, 0, -1], `${s.id}: back faces -Z`);
    const mat = front?.getMaterial();
    assert.equal(mat?.getName(), `mat.sign-${s.id}`);
    assert.ok(mat?.getBaseColorTexture()?.getImage());
    assert.equal(mat?.getMetallicFactor(), 0);
    assert.equal(mat?.getRoughnessFactor(), 0.4);
    const ex = node.getExtras() as { pxPerMetre: number; widthM: number; heightM: number; kind: string };
    assert.ok(ex.pxPerMetre >= budget.sign_px_per_m);
    assert.equal(ex.widthM, s.width_m);
    assert.equal(ex.kind, s.kind);
    node.getTranslation().forEach((v, i) => assert.ok(Math.abs(v - (s.position[i] as number)) < 1e-4));
  }
  assert.equal(countTriangles(doc), signs.length * 4);
});
