// node simplify.ts <in> <out>: a net with fewer triangles. oc01/simplify.py writes the one file and reads the other.
// In: u32 corners, triangles, attributes, wanted triangles, 1 if corners may move, 1 if a cut of the picture may be crossed;
//     f32 places, attributes, what an attribute weighs; u32 triangles; u8 locked corners.
// Out: u32 triangles left; u32 triangles; f32 places when corners may move.
import { readFileSync, writeFileSync } from "node:fs";
import { MeshoptSimplifier } from "meshoptimizer";

await MeshoptSimplifier.ready;
const [source, target] = process.argv.slice(2);
if (!source || !target) throw new Error("node simplify.ts <in> <out>");
const bytes = Uint8Array.from(readFileSync(source)).buffer;
const [corners, count, width, wanted, moves, crosses] = new Uint32Array(bytes, 0, 6) as unknown as [number, number, number, number, number, number];
let at = 24;
const floats = (length: number): Float32Array => {
  const out = new Float32Array(bytes, at, length);
  at += out.byteLength;
  return out;
};
const places = floats(corners * 3);
const attributes = floats(corners * width);
const weights = Array.from(floats(width));
const triangles = new Uint32Array(bytes, at, count * 3);
const locked = new Uint8Array(bytes, at + triangles.byteLength, corners);

let left: Uint32Array;
if (moves) {
  const [indices] = MeshoptSimplifier.simplifyWithUpdate(triangles, places, 3, attributes, width, weights, locked, wanted * 3, 1, []);
  left = triangles.slice(0, indices);
} else {
  [left] = MeshoptSimplifier.simplifyWithAttributes(triangles, places, 3, attributes, width, weights, locked, wanted * 3, 1, crosses ? ["Permissive"] : []);
}
writeFileSync(target, Buffer.concat([Uint32Array.of(left.length / 3), left, ...(moves ? [places] : [])].map((a) => new Uint8Array(a.buffer, a.byteOffset, a.byteLength))));
