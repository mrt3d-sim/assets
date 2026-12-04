import { test } from "node:test";
import { srgbToLinear } from "../scripts/signage/build.ts";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { nodeNames, readGlb, countTriangles } from "../scripts/lib/gltf.ts";
import { loadSourced } from "../scripts/lib/sourced.ts";
import { buildSignage } from "../scripts/signage/build.ts";
import { loadSigns, renderOptions, renderSign, type Sign } from "../scripts/signage/render.ts";

const root = join(import.meta.dirname, "..");
const budget = loadSourced(join(root, "config/budget.yaml")).plain as { sign_px_per_m: number };
const signs = loadSigns(join(root, "params/signage.yaml"));

function pngWidth(png: Buffer): number {
  return png.readUInt32BE(16);
}

test("signage params: required signs, unique ids, provenance, mounted at plausible places", () => {
  const raw = loadSourced(join(root, "params/signage.yaml"));
  assert.deepEqual(raw.issues, []);
  const ids = signs.map((s) => s.id);
  assert.equal(new Set(ids).size, ids.length);
  for (const s of signs) {
    assert.match(s.id, /^SIGN-/);
    assert.ok(Boolean(s.source) !== Boolean(s.assumption), `${s.id}: exactly one of source|assumption`);
  }
  const kinds = new Set(signs.map((s) => s.kind));
  for (const k of ["station-name", "exit", "platform", "escalator", "stair"] as const) assert.ok(kinds.has(k), `no ${k} sign`);
  const names = signs.filter((s) => s.kind === "station-name");
  assert.ok(names.some((s) => s.position[2] < 0) && names.some((s) => s.position[2] > 0), "name both sides");
  assert.ok(names.every((s) => s.text_id === "Bundaran HI Bank Jakarta" && s.badge === "BHI"));
  assert.deepEqual(signs.filter((s) => s.kind === "platform").map((s) => s.badge).sort(), ["1", "2"]);
  assert.ok(signs.some((s) => s.text_id === "Keluar" && s.text_en === "Exit"));
});

test("render options never use system fonts and embed Barlow", () => {
  const o = renderOptions(512);
  assert.equal(o.font?.loadSystemFonts, false);
  assert.equal(o.font?.defaultFontFamily, "Barlow");
  assert.ok(o.font?.fontFiles?.some((f) => f.endsWith("Barlow-SemiBold.ttf")));
  assert.deepEqual(o.fitTo, { mode: "width", value: 512 });
});

test("every sign meets px per metre, mod-4 width, and carries its text in the SVG", () => {
  for (const s of signs) {
    const r = renderSign(s);
    assert.equal(r.widthPx % 4, 0);
    assert.equal(pngWidth(r.png), r.widthPx);
    assert.ok(r.widthPx / s.width_m >= budget.sign_px_per_m, `${s.id} px/m`);
    assert.ok(r.svg.includes(s.text_id), `${s.id} text_id`);
    if (s.text_en) assert.ok(r.svg.includes(s.text_en), `${s.id} text_en`);
    if (s.badge) assert.ok(r.svg.includes(`>${s.badge}<`), `${s.id} badge`);
    assert.ok(r.svg.includes("#111721"));
  }
  const name = renderSign(signs.find((s) => s.kind === "station-name") as Sign);
  assert.ok(name.svg.includes("#962523") && name.svg.includes("#FFFFFF"));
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
