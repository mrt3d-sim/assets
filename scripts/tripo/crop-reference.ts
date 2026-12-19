// Crops a prop's Wikimedia reference photo by script (props/<id>.yaml `crop`, source pixels).
// Downloads the original once to crop.original (default raw/reference/<id>-original.jpg; kept untouched, sha256 verified),
// writes the reference's local url (fixed JPEG quality, metadata stripped) and checks its sha256.
// The ratangga-head photos are git-ignored: they show the operator's emblem and the build does not read them.
// Usage: node scripts/tripo/crop-reference.ts <prop-id>
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import sharp from "sharp";
import { cropOriginal, loadPropConfig } from "./estimate.ts";
import { atomicWrite } from "./runner.ts";

const USER_AGENT = "mrt3d-asset-pipeline/1.0 (concept demo; scripted reference crop)";
const root = join(import.meta.dirname, "../..");
const sha256 = (b: Uint8Array): string => createHash("sha256").update(b).digest("hex");

export interface CropResult {
  original: string;
  output: string;
  sourceSha256: string;
  sha256: string;
  source: [number, number];
  size: [number, number];
}

async function download(url: string, fetchImpl: typeof fetch): Promise<Buffer> {
  if (!/^https:\/\/upload\.wikimedia\.org\//.test(url)) throw new Error(`refusing to download ${url}: only upload.wikimedia.org`);
  const res = await fetchImpl(url, { headers: { "user-agent": USER_AGENT } });
  if (!res.ok) throw new Error(`download ${url}: HTTP ${res.status}`);
  return Buffer.from(await res.arrayBuffer());
}

export async function cropReference(base: string, id: string, opts: { fetch: typeof fetch } = { fetch: globalThis.fetch }): Promise<CropResult> {
  const cfg = loadPropConfig(base, id);
  const crop = cfg.crop;
  const ref = cfg.references[0];
  if (!crop || !ref?.original_url) throw new Error(`props/${id}.yaml has no crop block with an original_url reference`);
  if (!crop.source_sha256) throw new Error(`props/${id}.yaml: crop.source_sha256 is required (sha256 of the Wikimedia original)`);

  const original = join(base, cropOriginal(cfg));
  mkdirSync(dirname(original), { recursive: true });
  if (!existsSync(original)) {
    const bytes = await download(ref.original_url, opts.fetch);
    if (sha256(bytes) !== crop.source_sha256) throw new Error(`downloaded original sha256 ${sha256(bytes)} != crop.source_sha256 ${crop.source_sha256}`);
    atomicWrite(original, bytes);
  }
  const src = readFileSync(original);
  if (sha256(src) !== crop.source_sha256) throw new Error(`${original} sha256 ${sha256(src)} != crop.source_sha256 ${crop.source_sha256}`);

  const meta = await sharp(src).metadata();
  const [w, h] = [meta.width ?? 0, meta.height ?? 0];
  if (crop.left + crop.width > w || crop.top + crop.height > h) throw new Error(`crop box ${crop.left},${crop.top} ${crop.width}x${crop.height} is outside the ${w}x${h} original`);

  const out = await sharp(src)
    .extract({ left: crop.left, top: crop.top, width: crop.width, height: crop.height })
    .jpeg({ quality: crop.quality, chromaSubsampling: "4:2:0", mozjpeg: false, progressive: false })
    .toBuffer();
  const digest = sha256(out);
  if (crop.sha256 && digest !== crop.sha256) throw new Error(`cropped sha256 ${digest} != crop.sha256 ${crop.sha256} (crop not reproducible here?)`);
  const output = join(base, ref.url);
  atomicWrite(output, out);
  return { original, output, sourceSha256: crop.source_sha256, sha256: digest, source: [w, h], size: [crop.width, crop.height] };
}

if (import.meta.main) {
  const id = process.argv[2];
  if (!id) {
    console.error("usage: node scripts/tripo/crop-reference.ts <prop-id>");
    process.exit(2);
  }
  try {
    const r = await cropReference(root, id);
    console.log(`original ${r.source.join("x")} sha256 ${r.sourceSha256}`);
    console.log(`cropped  ${r.size.join("x")} sha256 ${r.sha256} -> ${r.output}`);
  } catch (err) {
    console.error(err instanceof Error ? err.message : String(err));
    process.exit(1);
  }
}
