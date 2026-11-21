"""ASSET-03 placeholders: scripted stand-in props for Tripo3D props not yet generated, one GLB per prop id.
Scripted props (params/props.yaml, scripts/blender/props.py) have no placeholder.

Usage: blender -b --factory-startup --python scripts/blender/placeholders.py -- <budget.json> <out-dir>

Each prop is built in the glTF frame (X along track/travel, Y up, Z depth) centred on X and Z with its
base on Y=0, sized from budget.json `props.<id>.size`. Root node is an empty named after the prop id.
Front faces +Z as declared by `orientation.front` in props/<id>.yaml (README "Prop placement
convention").
"""

import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compat  # noqa: E402
from common import MATERIALS, MeshData, add_mesh_object, box, link, make_material, run_main  # noqa: E402

Size = tuple[float, float, float]
Part = tuple[str, MeshData, str]  # node name suffix, geometry, material token

BENCH_SEAT_THICKNESS = 0.05
BENCH_LEG = 0.06


def centred(size: Size, y0: float, y1: float, x0: float | None = None, x1: float | None = None) -> MeshData:
    sx, _, sz = size
    return box(-sx / 2 if x0 is None else x0, sx / 2 if x1 is None else x1, y0, y1, -sz / 2, sz / 2)


def bench(size: Size) -> list[Part]:
    sx, sy, sz = size
    out = MeshData()
    out.extend(centred(size, sy - BENCH_SEAT_THICKNESS, sy))
    for x0, x1 in ((-sx / 2 + 0.1, -sx / 2 + 0.1 + BENCH_LEG), (sx / 2 - 0.1 - BENCH_LEG, sx / 2 - 0.1)):
        out.extend(box(x0, x1, 0.0, sy - BENCH_SEAT_THICKNESS, -sz / 2 + 0.05, sz / 2 - 0.05))
    return [("body", out, "mat.stainless")]


BUILDERS: dict[str, Callable[[Size], list[Part]]] = {
    "bench": bench,
}


def build_prop(prop_id: str, size: Size) -> None:
    mats = {token: make_material(token) for token in MATERIALS}
    parts = BUILDERS[prop_id](size)
    root = link(bpy.data.objects.new(prop_id, None))
    for suffix, data, token in parts:
        add_mesh_object(f"{prop_id}-{suffix}", data, [token], mats, root)


def parse_args(argv: list[str]) -> tuple[Path, Path]:
    args = argv[argv.index("--") + 1 :] if "--" in argv else []
    if len(args) != 2:
        raise SystemExit("usage: blender -b --python scripts/blender/placeholders.py -- <budget.json> <out-dir>")
    return Path(args[0]), Path(args[1])


def main() -> None:
    budget_path, out_dir = parse_args(sys.argv)
    props: dict[str, Any] = json.loads(budget_path.read_text(encoding="utf-8"))["props"]
    missing = sorted(set(BUILDERS) - set(props))
    if missing:
        raise RuntimeError(f"budget.json has no props entry for: {', '.join(missing)}")
    out_dir.mkdir(parents=True, exist_ok=True)
    for prop_id in BUILDERS:
        size: Size = tuple(float(v) for v in props[prop_id]["size"])  # type: ignore[assignment]
        compat.reset_scene()
        build_prop(prop_id, size)
        compat.export_glb(str((out_dir / f"{prop_id}.glb").resolve()))
        print(f"placeholders: wrote {prop_id}.glb")
    print(f"placeholders: done (Blender {compat.blender_version()})")


if __name__ == "__main__":
    run_main(main)
