import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync, rmSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import type { Animation, Document } from "@gltf-transform/core";
import { checkCharacter, loadBudget, readCharacter } from "../scripts/budget.ts";
import { characterFile } from "../scripts/lib/character.ts";
import { readGlb } from "../scripts/lib/gltf.ts";
import { type Manifest, buildManifest, validateManifest } from "../scripts/manifest.ts";
import { fixtureDist } from "./fixture.ts";

const root = join(import.meta.dirname, "..");
const budget = loadBudget();

test("every file of the character has a row with its licence and its sources", async () => {
  const dir = await fixtureDist();
  try {
    const m = await buildManifest(dir);
    assert.deepEqual(validateManifest(m), []);
    const rows = m.assets.filter((a) => a.kind === "character");
    assert.deepEqual(rows.map((a) => a.id), ["oc-01", "oc-01-hoodie", "oc-01-jacket", "oc-01-clips"]);
    assert.deepEqual(rows[1]?.lods.map((l) => l.path), ["characters/oc-01-hoodie.glb", "characters/oc-01-hoodie.phone.glb"]);
    assert.deepEqual(rows.map((a) => a.lods.map((l) => l.triangles)), [[2, 2], [1, 1], [1, 1], [0]], "only the finest size of a file counts");
    for (const row of rows) {
      assert.equal(row.provenance.license, "characters/LICENSE");
      assert.ok(row.provenance.credits?.some((c) => c.includes("The data used in this project was obtained from mocap.cs.cmu.edu. The database was created with funding from NSF EIA-0196217.")));
    }
    delete rows[0]!.provenance.license;
    assert.ok(validateManifest(m).length > 0, "a character without its licence is refused");
    rmSync(join(dir, characterFile("oc-01", 1)));
    await assert.rejects(buildManifest(dir), /oc-01\.phone\.glb is missing; run make characters/);
  } finally {
    rmSync(dir, { recursive: true });
  }
});

test("an outfit counts the parts of its own top only, and every limit is kept", async () => {
  const dir = await fixtureDist();
  try {
    const m = await buildManifest(dir);
    const loads = await readCharacter(dir, budget);
    assert.deepEqual(loads.map((l) => [l.level, l.bones, l.outfits.map((o) => `${o.top} ${o.size}: ${o.triangles}`)]), [
      [0, 2, ["tshirt", "hoodie", "jacket"].flatMap((top) => [0, 1, 2].map((size) => `${top} ${size}: 2`))],
      [1, 2, ["tshirt", "hoodie", "jacket"].flatMap((top) => [1, 2].map((size) => `${top} ${size}: 2`))],
    ]);
    assert.deepEqual(checkCharacter(m, loads, budget), []);
    const tight = { ...budget, character_bytes: { ...budget.character_bytes, "oc-01-clips": [10] }, character_triangles: [2, 2, 1], character_bones: 1 };
    const breaches = checkCharacter(m, loads, tight);
    assert.equal(breaches.length, 1 + 2 + 6, breaches.join("\n"));
    assert.match(breaches[0]!, /^character characters\/oc-01-clips\.glb: \d+ bytes > 10$/);
    assert.ok(breaches.includes("character on a phone: 2 bones > 1"));
    assert.ok(breaches.includes("character with jacket on a computer, size 2: 2 triangles > 1"));
  } finally {
    rmSync(dir, { recursive: true });
  }
});

const CLIPS = [
  ...["idle", "idle-b", "idle-c", "wait", "look-around", "watch", "phone", "phone-call", "rail", "controller", "sit", "squat"],
  ...["walk", "walk-fast", "walk-back", "step-left", "step-right", "stairs-up", "stairs-down", "jog"],
  ...["jog-start", "jog-stop", "turn-left", "turn-right", "wave", "card", "sit-down", "stand-up"],
];
const TOP_FILES = ["oc-01", "oc-01-hoodie", "oc-01-jacket"];
const load = (id: string, level = 0): Promise<Document> => readGlb(join(root, "dist", characterFile(id, level)));

test("dist holds the finished files of raw/characters and their licence, and nothing of the owner's computer in them", () => {
  const names = readdirSync(join(root, "raw/characters")).sort();
  assert.deepEqual(readdirSync(join(root, "dist/characters")).sort(), names);
  assert.deepEqual(names, ["LICENSE", ...Object.entries(budget.character_bytes).flatMap(([id, limits]) => [...limits.keys()].map((level) => characterFile(id, level).slice("characters/".length)))].sort());
  for (const name of names) {
    const data = readFileSync(join(root, "dist/characters", name));
    assert.ok(data.equals(readFileSync(join(root, "raw/characters", name))), `${name}: run make characters`);
    if (name.endsWith(".glb")) assert.doesNotMatch(data.toString("utf8", 20, 20 + data.readUInt32LE(12)), /\/Users\/|\\\\|\.blend/);
  }
  assert.equal(readFileSync(join(root, "dist/characters/LICENSE"), "utf8").trim(), "(c) 2026 didapatria. Original character oc-01, parts generated with Tripo3D. Not covered by the licences of this repository; no permission to reuse is given.");
});

test("every file has the same bones, and a net shares the shapes of the net it follows", async () => {
  const bones = (doc: Document): string[] => doc.getRoot().listSkins()[0]!.listJoints().map((j) => j.getName());
  const all = await Promise.all(TOP_FILES.flatMap((id) => [load(id), load(id, 1)]));
  const names = bones(all[0]!);
  const moving = (await load("oc-01-clips")).getRoot().listNodes().map((n) => n.getName());
  assert.deepEqual(names.filter((n) => !moving.includes(n)), []);
  for (const doc of all) {
    for (const skin of doc.getRoot().listSkins()) assert.deepEqual(skin.listJoints().map((j) => j.getName()), names);
    const nets = new Map(doc.getRoot().listNodes().filter((n) => n.getMesh()).map((n) => [n.getName(), n]));
    const shapes = (name: string): string[] => (nets.get(name)?.getMesh()?.getExtras() as { targetNames?: string[] }).targetNames ?? [];
    for (const [name, net] of nets) {
      const { follows } = net.getExtras() as { follows?: string };
      if (follows) assert.deepEqual(shapes(name), shapes(follows).slice(0, shapes(name).length), `${name} follows ${follows}`);
      if (/^(head|hair)(-1)?$/.test(name)) assert.deepEqual(shapes(name), ["collar", "blink", "smile"]);
    }
  }
});

/** Turns and places of the bones at one moment of a clip. */
class Pose {
  readonly at = new Map<string, { place: number[]; turn: number[] }>();
  constructor(doc: Document, clip: Animation, t: number) {
    const tracks = new Map(clip.listChannels().map((c) => [`${c.getTargetNode()!.getName()} ${c.getTargetPath()}`, c.getSampler()!]));
    const value = (key: string, rest: number[]): number[] => {
      const track = tracks.get(key);
      if (!track) return rest;
      const times = track.getInput()!.getArray()!;
      const i = Math.max(0, Math.min(times.length - 2, times.findLastIndex((x) => x <= t)));
      const [a, b] = [i, Math.min(i + 1, times.length - 1)].map((k) => track.getOutput()!.getElement(k, []) as number[]) as [number[], number[]];
      const share = times.length > 1 ? Math.min(1, Math.max(0, (t - times[i]!) / (times[i + 1]! - times[i]!))) : 0;
      const side = a.length === 4 && a.reduce((s, v, k) => s + v * b[k]!, 0) < 0 ? -1 : 1;
      const mix = a.map((v, k) => v * (1 - share) + side * b[k]! * share);
      const size = a.length === 4 ? Math.hypot(...mix) : 1;
      return mix.map((v) => v / size);
    };
    const root = doc.getRoot().listNodes().find((n) => n.getName() === "root")!;
    root.traverse((node) => {
      const parent = this.at.get(node.getParentNode()?.getName() ?? "") ?? { place: [0, 0, 0], turn: [0, 0, 0, 1] };
      const way = turned(parent.turn, value(`${node.getName()} translation`, node.getTranslation()));
      this.at.set(node.getName(), { place: parent.place.map((v, k) => v + way[k]!), turn: product(parent.turn, value(`${node.getName()} rotation`, node.getRotation())) });
    });
  }
  /** Where a point goes that is fixed to a bone. */
  point(bone: string, from: number[]): number[] {
    const { place, turn } = this.at.get(bone)!;
    return turned(turn, from).map((v, k) => v + place[k]!);
  }
  /** The same point as the bone sees it. */
  within(bone: string, point: number[]): number[] {
    const { place, turn } = this.at.get(bone)!;
    return turned([-turn[0]!, -turn[1]!, -turn[2]!, turn[3]!], point.map((v, k) => v - place[k]!));
  }
}
const product = ([a, b, c, d]: number[], [x, y, z, w]: number[]): number[] => [d! * x! + a! * w! + b! * z! - c! * y!, d! * y! - a! * z! + b! * w! + c! * x!, d! * z! + a! * y! - b! * x! + c! * w!, d! * w! - a! * x! - b! * y! - c! * z!];
const turned = (q: number[], v: number[]): number[] => product(product(q, [...v, 0]), [-q[0]!, -q[1]!, -q[2]!, q[3]!]).slice(0, 3);

/** Heel, ball and tip of both soles, fixed to the bones that carry them. */
function soles(doc: Document): [bone: string, point: number[]][] {
  const standing = new Pose(doc, doc.getRoot().listAnimations().find((c) => c.getName() === "idle")!, 0);
  return ["l", "r"].flatMap((side) => {
    const [ankle, ball] = ["foot", "ball"].map((bone) => standing.at.get(`${bone}_${side}`)!.place) as [number[], number[]];
    const length = Math.hypot(ball[0]! - ankle[0]!, ball[2]! - ankle[2]!);
    const on = (from: number[], ahead: number): number[] => [from[0]! + ((ball[0]! - ankle[0]!) / length) * ahead, 0, from[2]! + ((ball[2]! - ankle[2]!) / length) * ahead];
    return (
      [
        ["foot", on(ankle, -0.06)],
        ["ball", on(ball, 0)],
        ["ball", on(ball, 0.07)],
      ] as [string, number[]][]
    ).map(([bone, point]) => [`${bone}_${side}`, standing.within(`${bone}_${side}`, point)] as [string, number[]]);
  });
}
const between = (a: number[], b: number[]): number => Math.hypot(...a.map((v, k) => v - b[k]!));
const angle = (a: number[], b: number[]): number => (Math.acos(Math.min(1, Math.abs(a.reduce((s, v, k) => s + v * b[k]!, 0)))) * 360) / Math.PI;

interface ClipNotes {
  seconds: number;
  speed: number;
  loop: boolean;
  velocity?: number[];
}

test("the clips are all there, a loop ends as it begins, and a foot that stands stays where it is", async () => {
  const doc = await load("oc-01-clips");
  const clips = doc.getRoot().listAnimations();
  assert.deepEqual(clips.map((c) => c.getName()).sort(), [...CLIPS].sort());
  const points = soles(doc);
  for (const clip of clips) {
    const { seconds, speed, loop, velocity = [0, 0, 0] } = clip.getExtras() as unknown as ClipNotes;
    const name = clip.getName();
    assert.equal(speed > 0, /^(walk|step|stairs)|^jog$/.test(name), name);
    if (!loop) continue;
    const [first, last] = [new Pose(doc, clip, 0), new Pose(doc, clip, seconds)];
    for (const [bone, { place, turn }] of first.at) assert.ok(between(place, last.at.get(bone)!.place) < 0.002 && angle(turn, last.at.get(bone)!.turn) < 0.5, `${name}: ${bone} jumps from the last picture to the first`);
    if (name === "jog") continue; // hardly a foot stands
    const step = 1 / 60;
    const count = Math.round(seconds / step);
    const poses = Array.from({ length: count + 1 }, (_, i) => new Pose(doc, clip, i * step));
    for (const side of [0, 1]) {
      const sole = points.slice(side * 3, side * 3 + 3);
      const ways = poses.slice(1).map((next, i) => sole.map(([bone, point]) => next.point(bone, point).map((v, k) => (v - poses[i]!.point(bone, point)[k]!) / step + velocity[k]!)));
      // A foot stands in the longest stretch in which its sole neither rises nor turns; it may go on over the end of the loop.
      let stand: number[] = [];
      let now: number[] = [];
      for (const way of [...ways, ...ways].slice(0, 2 * count - 1)) {
        now = Math.max(...way.map((v) => Math.abs(v[1]!))) < 0.1 ? [...now, Math.hypot(...way[1]!)] : [];
        if (now.length > stand.length && now.length <= count) stand = now;
      }
      stand.sort((x, y) => x - y);
      const slip = stand[Math.floor(stand.length * 0.95)] ?? Infinity;
      assert.ok(slip < 0.05, `${name}: the ${side ? "right" : "left"} foot slips at ${slip.toFixed(3)} m/s where it stands`);
    }
  }
});

test("no hand is ever a fist or shows two fingers", async () => {
  const doc = await load("oc-01-clips");
  const hanging = new Map(doc.getRoot().listNodes().map((n) => [n.getName(), n.getRotation()]));
  for (const clip of doc.getRoot().listAnimations()) {
    for (const side of ["l", "r"]) {
      const bent = ["index", "middle", "ring", "pinky"].map((finger) =>
        ["01", "02", "03"].reduce((sum, part) => {
          const bone = `${finger}_${part}_${side}`;
          const track = clip.listChannels().find((c) => c.getTargetNode()!.getName() === bone)?.getSampler()?.getOutput();
          return sum + (track ? Math.max(...Array.from({ length: track.getCount() }, (_, i) => angle(track.getElement(i, []) as number[], hanging.get(bone)!))) : 0);
        }, 0),
      );
      // Beyond the bend of a hand that hangs, in degrees over the three joints of a finger; a fist takes 150 and more.
      assert.ok(Math.max(...bent) < 60, `${clip.getName()} ${side}: ${bent.map(Math.round).join(" ")}`);
      assert.ok(Math.min(bent[2]!, bent[3]!) - Math.max(bent[0]!, bent[1]!) < 25, `${clip.getName()} ${side}: ${bent.map(Math.round).join(" ")}`);
    }
  }
});
