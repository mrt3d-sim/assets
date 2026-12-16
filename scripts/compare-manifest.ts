import { readFileSync } from "node:fs";
import type { Manifest } from "./manifest.ts";

const BYTES_TOLERANCE = 0.01;
const SCALE_TOLERANCE = 1e-9;

function bytesClose(a: number, b: number): boolean {
  return Math.abs(a - b) <= Math.max(a, b) * BYTES_TOLERANCE;
}

export function compareManifests(a: Manifest, b: Manifest): string[] {
  const diffs: string[] = [];
  const idsA = a.assets.map((x) => x.id).sort();
  const idsB = b.assets.map((x) => x.id).sort();
  for (const id of idsA) if (!idsB.includes(id)) diffs.push(`asset ${id}: missing in second manifest`);
  for (const id of idsB) if (!idsA.includes(id)) diffs.push(`asset ${id}: missing in first manifest`);
  for (const assetA of a.assets) {
    const assetB = b.assets.find((x) => x.id === assetA.id);
    if (!assetB) continue;
    const [sa, sb] = [assetA.uniformScale, assetB.uniformScale];
    if ((sa === undefined) !== (sb === undefined) || (sa !== undefined && sb !== undefined && Math.abs(sa - sb) > SCALE_TOLERANCE)) {
      diffs.push(`asset ${assetA.id}: uniformScale ${sa} vs ${sb}`);
    }
    const levels = [...new Set([...assetA.lods, ...assetB.lods].map((l) => l.level))].sort((x, y) => x - y);
    for (const level of levels) {
      const lodA = assetA.lods.find((l) => l.level === level);
      const lodB = assetB.lods.find((l) => l.level === level);
      const tag = `asset ${assetA.id} lod${level}`;
      if (!lodA || !lodB) {
        diffs.push(`${tag}: missing in ${lodA ? "second" : "first"} manifest`);
        continue;
      }
      if (lodA.path !== lodB.path) diffs.push(`${tag}: path ${lodA.path} vs ${lodB.path}`);
      if (lodA.triangles !== lodB.triangles) diffs.push(`${tag}: triangles ${lodA.triangles} vs ${lodB.triangles}`);
      if (!bytesClose(lodA.bytes, lodB.bytes)) diffs.push(`${tag}: bytes ${lodA.bytes} vs ${lodB.bytes} (>1%)`);
    }
  }
  if (!bytesClose(a.splash.bytes, b.splash.bytes)) diffs.push(`splash: bytes ${a.splash.bytes} vs ${b.splash.bytes} (>1%)`);
  if (!bytesClose(a.splash.dark.bytes, b.splash.dark.bytes)) diffs.push(`splash dark: bytes ${a.splash.dark.bytes} vs ${b.splash.dark.bytes} (>1%)`);
  return diffs;
}

if (import.meta.main) {
  const [fa, fb] = process.argv.slice(2);
  if (!fa || !fb) {
    console.error("usage: node scripts/compare-manifest.ts <a.json> <b.json>");
    process.exit(2);
  }
  const diffs = compareManifests(JSON.parse(readFileSync(fa, "utf8")) as Manifest, JSON.parse(readFileSync(fb, "utf8")) as Manifest);
  if (diffs.length > 0) {
    for (const d of diffs) console.error(d);
    process.exit(1);
  }
  console.log("OK: manifests match");
}
