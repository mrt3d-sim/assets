import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { parse } from "yaml";
import { readFileSync } from "node:fs";
import { Ajv } from "ajv";
import { loadSourced } from "../scripts/lib/sourced.ts";

const root = join(import.meta.dirname, "..");
const STATION_URL = "https://www.jakartamrt.co.id/layanan-pelanggan/stasiun/bundaran-hi-bank-jakarta";

type Facility = { id: string; kind: string; level: string; x: number; z: number; length: number; width: number; rotation_deg: number; assumption?: string };
type Params = {
  box: { length: number; width: number };
  platform: { length: number; width: number; edge_offset: number };
  concourse: { length: number };
  facilities: Facility[];
  entrances: { id: string; escalators: string[]; assumption?: string }[];
};

function fixture(yaml: string): { plain: unknown; issues: string[] } {
  const dir = mkdtempSync(join(tmpdir(), "params-"));
  const p = join(dir, "f.yaml");
  writeFileSync(p, yaml);
  return loadSourced(p);
}

const shell = loadSourced(join(root, "params/shell.yaml"));
const params = shell.plain as Params;

test("params/shell.yaml has no provenance issues", () => {
  assert.deepEqual(shell.issues, []);
});

test("box is 300 x 33.8 with the official station source", () => {
  assert.equal(params.box.length, 300);
  assert.equal(params.box.width, 33.8);
  const raw = parse(readFileSync(join(root, "params/shell.yaml"), "utf8")) as { box: Record<string, { source?: string }> };
  assert.equal(raw.box.length?.source, STATION_URL);
  assert.equal(raw.box.width?.source, STATION_URL);
});

test("facility IDs match the PRD set exactly and carry an assumption", () => {
  const ids = params.facilities.map((f) => f.id);
  assert.equal(new Set(ids).size, ids.length);
  const count = (re: RegExp) => ids.filter((i) => re.test(i)).length;
  assert.equal(count(/^ESC-C[1-4]$/), 4);
  assert.equal(count(/^ESC-P[1-4]$/), 4);
  assert.equal(count(/^STR-C[1-2]$/), 2);
  assert.equal(count(/^STR-P[1-5]$/), 5);
  assert.equal(count(/^LFT-1$/), 1);
  assert.ok(count(/^GATE-\d+$/) >= 1);
  assert.equal(ids.length, 4 + 4 + 2 + 5 + 1 + count(/^GATE-\d+$/));
  for (const f of params.facilities) {
    assert.ok(typeof f.assumption === "string" && f.assumption.length > 0, `${f.id} lacks assumption`);
  }
});

test("street entrances ENT-n each cover one ESC-C pair and carry an assumption", () => {
  const ids = new Set(params.facilities.map((f) => f.id));
  for (const e of params.entrances) {
    assert.match(e.id, /^ENT-\d+$/);
    assert.equal(e.escalators.length, 2, e.id);
    for (const id of e.escalators) assert.ok(ids.has(id) && /^ESC-C/.test(id), `${e.id}: ${id}`);
    assert.ok(typeof e.assumption === "string" && e.assumption.length > 0, `${e.id} lacks assumption`);
  }
});

test("facilities are geometrically sane", () => {
  const halfBox = params.box.width / 2;
  for (const f of params.facilities) {
    for (const k of ["x", "z", "length", "width", "rotation_deg"] as const) {
      assert.equal(typeof f[k], "number", `${f.id}.${k}`);
    }
    if (f.level === "platform") {
      assert.ok(Math.abs(f.x) <= params.platform.length / 2, `${f.id} x off platform`);
      assert.ok(Math.abs(f.z) <= params.platform.edge_offset, `${f.id} z off platform`);
    } else {
      assert.equal(f.level, "concourse");
      assert.ok(Math.abs(f.x) <= params.concourse.length / 2, `${f.id} x off concourse`);
      assert.ok(Math.abs(f.z) <= halfBox, `${f.id} z outside box`);
    }
    if (f.kind === "escalator" || f.kind === "stair") assert.equal(f.rotation_deg % 180, 0, `${f.id} not along X`);
  }
  assert.ok(params.platform.length <= params.box.length);
});

test("missing provenance reports key path", () => {
  const r = fixture("a:\n  b:\n    value: 3\n    unit: m\n");
  assert.deepEqual(r.issues, ["a.b: missing source or assumption"]);
});

test("both source and assumption reported", () => {
  const r = fixture("a:\n  b:\n    value: 3\n    unit: m\n    source: https://example.org/x\n    assumption: why\n");
  assert.deepEqual(r.issues, ["a.b: both source and assumption"]);
});

test("non-positive dimension reported, coordinates allowed", () => {
  const r = fixture(
    "a:\n  zero:\n    value: 0\n    unit: m\n    assumption: x\n  neg:\n    value: -2\n    unit: m\n    assumption: x\n  coord:\n    value: -2\n    unit: m-coord\n    assumption: x\n",
  );
  assert.deepEqual(r.issues, ["a.zero: must be > 0", "a.neg: must be > 0"]);
});

test("array items use numeric indices and plain unwraps values", () => {
  const r = fixture("l:\n  - n:\n      value: 1\n      unit: m\n  - n:\n      value: 2\n      assumption: ok\n");
  assert.deepEqual(r.issues, ["l.0.n: missing source or assumption"]);
  assert.deepEqual(r.plain, { l: [{ n: 1 }, { n: 2 }] });
});

test("non-https source rejected", () => {
  const r = fixture("a:\n  value: 1\n  source: http://example.org\n");
  assert.deepEqual(r.issues, ["a: source must be an https URL"]);
});

test("JSON schema agrees on sourced-value shape", () => {
  const schema = JSON.parse(readFileSync(join(root, "schema/params.schema.json"), "utf8")) as object;
  const validate = new Ajv({ strict: true, strictRequired: false }).compile(schema);
  assert.ok(validate({ value: 1, source: "https://example.org/a", unit: "m" }));
  assert.ok(validate({ value: 1, assumption: "reason" }));
  assert.ok(!validate({ value: 1 }));
  assert.ok(!validate({ value: 1, source: "https://example.org/a", assumption: "r" }));
  assert.ok(!validate({ value: 1, assumption: "" }));
});
