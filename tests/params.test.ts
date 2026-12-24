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
const SITE_URL = "https://bisnis.jakartamrt.co.id/location/details/12";

type Facility = { id: string; kind: string; level: string; x: number; z: number; length: number; width: number; rotation_deg: number; assumption?: string };
type Params = {
  box: { length: number; width: number; centre_x: number };
  levels: { concourse_ffl: number; street_datum: number };
  platform: { length: number; width: number; edge_offset: number };
  facilities: Facility[];
  entrances: { id: string; x: number; z: number; rotation_deg: number; assumption?: string }[];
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

test("box is 400 x 20 centred on x -56.8, depths 8 / 18 m, from the business-site station page", () => {
  assert.deepEqual([params.box.length, params.box.width, params.box.centre_x], [400, 20, -56.8]);
  assert.deepEqual([params.levels.concourse_ffl, params.levels.street_datum], [8, 18]);
  const raw = parse(readFileSync(join(root, "params/shell.yaml"), "utf8")) as Record<string, Record<string, { source?: string }>>;
  for (const [k, v] of [["box", "length"], ["box", "width"], ["levels", "concourse_ffl"], ["levels", "street_datum"]] as const) assert.equal(raw[k]?.[v]?.source, SITE_URL, `${k}.${v}`);
});

test("facility IDs match the PRD set exactly and carry an assumption", () => {
  const ids = params.facilities.map((f) => f.id);
  assert.equal(new Set(ids).size, ids.length);
  // Contract 0.2.0 registry (decision 91): these 18 plus PSD-1 / PSD-2, which shell.py derives = 20.
  const registry = {
    "escalator concourse": ["ESC-C1", "ESC-C2", "ESC-C3", "ESC-C4"],
    "escalator platform": ["ESC-P1", "ESC-P2"],
    "gate concourse": ["GATE-1", "GATE-2"],
    "lift concourse": ["LFT-2", "LFT-3"],
    "lift platform": ["LFT-1"],
    "stair concourse": ["STR-C1", "STR-C2", "STR-C3", "STR-C4"],
    "stair platform": ["STR-P1", "STR-P2", "STR-P3"],
  };
  for (const [key, expected] of Object.entries(registry)) assert.deepEqual(params.facilities.filter((f) => `${f.kind} ${f.level}` === key).map((f) => f.id).sort(), expected, key);
  assert.equal(ids.length, 18);
  for (const f of params.facilities) {
    assert.ok(typeof f.assumption === "string" && f.assumption.length > 0, `${f.id} lacks assumption`);
  }
});

test("street entrances are the anchors ENT-A..F, each with a position, a rotation and an assumption", () => {
  assert.deepEqual(params.entrances.map((e) => e.id), ["ENT-A", "ENT-B", "ENT-C", "ENT-D", "ENT-E", "ENT-F"]);
  for (const e of params.entrances) {
    for (const k of ["x", "z", "rotation_deg"] as const) assert.equal(typeof e[k], "number", `${e.id}.${k}`);
    assert.ok(typeof e.assumption === "string" && e.assumption.length > 0, `${e.id} lacks assumption`);
  }
});

// sourced.ts checks `value` mappings only; list items without a `value` key carry their provenance inline.
test("every layout list item carries exactly one of source | assumption", () => {
  type Item = { source?: string; assumption?: string };
  const raw = shell.plain as Record<string, Item[]> & { concourse: { public: Item[] }; entrances: Record<string, Item[]>[] };
  const lists: [string, Item[]][] = [
    ["concourse.public", raw.concourse.public],
    ...raw.entrances.flatMap((e, i) => Object.entries(e).filter(([, v]) => Array.isArray(v)).map(([k, v]): [string, Item[]] => [`entrances[${i}].${k}`, v])),
    ...(["street_stairs", "ticket_offices", "staff_doors", "amenities", "retail_units", "info_points", "kiosks"] as const).map((k): [string, Item[]] => [k, raw[k]!]),
  ];
  for (const [name, items] of lists) {
    assert.ok(items.length > 0, `${name} is empty`);
    items.forEach((it, i) => {
      const has = (v: unknown) => typeof v === "string" && v.length > 0;
      assert.ok(has(it.source) !== has(it.assumption), `${name}[${i}] needs exactly one of source | assumption`);
    });
  }
});

test("facilities are geometrically sane", () => {
  const [x0, x1] = [params.box.centre_x - params.box.length / 2, params.box.centre_x + params.box.length / 2];
  for (const f of params.facilities) {
    for (const k of ["x", "z", "length", "width", "rotation_deg"] as const) {
      assert.equal(typeof f[k], "number", `${f.id}.${k}`);
    }
    if (f.level === "platform") {
      assert.ok(Math.abs(f.x) <= params.platform.length / 2, `${f.id} x off platform`);
      assert.ok(Math.abs(f.z) <= params.platform.edge_offset, `${f.id} z off platform`);
    } else {
      assert.equal(f.level, "concourse");
      assert.ok(x0 < f.x && f.x < x1, `${f.id} x beyond the box ends`);
    }
    assert.equal(Math.abs(f.rotation_deg) % 90, 0, `${f.id} not along X or Z`);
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
