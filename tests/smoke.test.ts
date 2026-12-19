import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { join } from "node:path";
import { existsSync, readFileSync } from "node:fs";

const root = join(import.meta.dirname, "..");
const script = readFileSync(join(root, "scripts/fetch-font.sh"), "utf8");

test("node major >= 24", () => {
  assert.ok(Number(process.versions.node.split(".")[0]) >= 24);
});

for (const [name, key] of [["Archivo-SemiBold.ttf", "SEMIBOLD_SHA256"], ["ArchivoCondensed-SemiBold.ttf", "CONDENSED_SHA256"], ["OFL.txt", "OFL_SHA256"]]) {
  test(`vendored ${name} matches sha256 in fetch-font.sh`, () => {
    const expected = new RegExp(`^${key}="([0-9a-f]{64})"$`, "m").exec(script)?.[1];
    assert.ok(expected, `${key} missing in scripts/fetch-font.sh`);
    const path = join(root, "vendor/fonts", name);
    assert.ok(existsSync(path), `${path} missing`);
    assert.equal(createHash("sha256").update(readFileSync(path)).digest("hex"), expected);
  });
}

test("vendored OFL is the Archivo licence", () => {
  assert.match(readFileSync(join(root, "vendor/fonts/OFL.txt"), "utf8"), /The Archivo Project Authors/);
});
