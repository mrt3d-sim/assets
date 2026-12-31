import { type Document, type Node, NodeIO, Primitive } from "@gltf-transform/core";
import { ALL_EXTENSIONS, type InstancedMesh } from "@gltf-transform/extensions";
import { MeshoptDecoder, MeshoptEncoder } from "meshoptimizer";

export async function createIO(): Promise<NodeIO> {
  await Promise.all([MeshoptDecoder.ready, MeshoptEncoder.ready]);
  return new NodeIO()
    .registerExtensions(ALL_EXTENSIONS)
    .registerDependencies({ "meshopt.decoder": MeshoptDecoder, "meshopt.encoder": MeshoptEncoder });
}

export async function readGlb(path: string): Promise<Document> {
  return (await createIO()).read(path);
}

function primitiveTriangles(prim: Primitive): number {
  const count = prim.getIndices()?.getCount() ?? prim.getAttribute("POSITION")?.getCount() ?? 0;
  switch (prim.getMode()) {
    case Primitive.Mode.TRIANGLES:
      return Math.floor(count / 3);
    case Primitive.Mode.TRIANGLE_STRIP:
    case Primitive.Mode.TRIANGLE_FAN:
      return Math.max(0, count - 2);
    default:
      return 0;
  }
}

function instanceCount(inst: InstancedMesh | null): number {
  if (!inst) return 1;
  const attr = inst.listAttributes()[0];
  return attr ? attr.getCount() : 1;
}

export function nodeTriangles(node: Node): number {
  const perMesh = (node.getMesh()?.listPrimitives() ?? []).reduce((sum, p) => sum + primitiveTriangles(p), 0);
  return perMesh * instanceCount(node.getExtension<InstancedMesh>("EXT_mesh_gpu_instancing"));
}

export function countTriangles(doc: Document): number {
  return doc.getRoot().listNodes().reduce((sum, node) => sum + nodeTriangles(node), 0);
}

export function nodeNames(doc: Document): string[] {
  return doc.getRoot().listNodes().map((n) => n.getName());
}
