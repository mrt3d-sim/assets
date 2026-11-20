import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { join } from "node:path";
import { existsSync, readFileSync } from "node:fs";

const root = join(import.meta.dirname, "..");
const fontPath = join(root, "vendor/fonts/Barlow-SemiBold.ttf");
const script = readFileSync(join(root, "scripts/fetch-font.sh"), "utf8");

test("node major >= 26", () => {
  assert.ok(Number(process.versions.node.split(".")[0]) >= 26);
});

test("vendored Barlow SemiBold matches sha256 in fetch-font.sh", () => {
  const expected = /^TTF_SHA256="([0-9a-f]{64})"$/m.exec(script)?.[1];
  assert.ok(expected, "TTF_SHA256 missing in scripts/fetch-font.sh");
  assert.ok(existsSync(fontPath), `${fontPath} missing`);
  const actual = createHash("sha256").update(readFileSync(fontPath)).digest("hex");
  assert.equal(actual, expected);
});

test("OFL license vendored", () => {
  assert.ok(existsSync(join(root, "vendor/fonts/OFL.txt")));
});
