"""ASSET-03 placeholders: scripted stand-in props, one GLB per prop id.

Usage: blender -b --factory-startup --python scripts/blender/placeholders.py -- <budget.json> <out-dir>

Each prop is built in the glTF frame (X along track/travel, Y up, Z depth) centred on X and Z with its
base on Y=0, sized from budget.json `props.<id>.size`. Root node is an empty named after the prop id.
Front faces +Z as declared by `orientation.front` in props/<id>.yaml (README "Prop placement
convention"); the shapes are symmetric in Z except as noted there (escalator rises toward +X, the
ratangga-head nose points to +X).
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

GLASS_THICKNESS = 0.02
FRAME_BAR = 0.08
CAR_BODY_MIN_Y = 0.0
CAR_NOSE_SCALE = 0.85
ESCALATOR_TRUSS = 0.8
GATE_FLAP = 0.02
BENCH_SEAT_THICKNESS = 0.05
BENCH_LEG = 0.06
SIGN_BAR = 0.04


def centred(size: Size, y0: float, y1: float, x0: float | None = None, x1: float | None = None) -> MeshData:
    sx, _, sz = size
    return box(-sx / 2 if x0 is None else x0, sx / 2 if x1 is None else x1, y0, y1, -sz / 2, sz / 2)


def frustum(x0: float, x1: float, back: tuple[float, float, float, float], front: tuple[float, float, float, float]) -> MeshData:
    """Hexahedron between a back rect at x0 and a front rect at x1; rects are (y0, y1, z0, z1)."""
    (by0, by1, bz0, bz1), (fy0, fy1, fz0, fz1) = back, front
    verts = [
        (x0, by0, bz0), (x0, by0, bz1), (x0, by1, bz1), (x0, by1, bz0),
        (x1, fy0, fz0), (x1, fy0, fz1), (x1, fy1, fz1), (x1, fy1, fz0),
    ]  # fmt: skip
    faces = [(0, 1, 2, 3), (7, 6, 5, 4), (0, 3, 7, 4), (1, 5, 6, 2), (0, 4, 5, 1), (3, 2, 6, 7)]
    return MeshData(verts, faces, [0] * len(faces))


def ratangga_middle(size: Size) -> list[Part]:
    return [("body", centred(size, CAR_BODY_MIN_Y, size[1]), "mat.train-body")]


def ratangga_head(size: Size) -> list[Part]:
    sx, sy, sz = size
    nose = sz * CAR_NOSE_SCALE / 2
    body = frustum(-sx / 2, sx / 2, (CAR_BODY_MIN_Y, sy, -sz / 2, sz / 2), (CAR_BODY_MIN_Y, sy * CAR_NOSE_SCALE, -nose, nose))
    return [("body", body, "mat.train-body")]


def escalator(size: Size) -> list[Part]:
    sx, sy, sz = size
    rise = sy - ESCALATOR_TRUSS
    hz = sz / 2
    profile = [(-sx / 2, 0.0), (sx / 2, rise), (sx / 2, sy), (-sx / 2, ESCALATOR_TRUSS)]
    verts = [(x, y, z) for z in (-hz, hz) for x, y in profile]
    faces = [(0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)]
    return [("body", MeshData(verts, faces, [0] * len(faces)), "mat.stainless")]


def ticket_gate(size: Size) -> list[Part]:
    sx, sy, sz = size
    body_top = sy - 0.1
    flap = box(-sx / 4, sx / 4, body_top, sy, -GATE_FLAP / 2, GATE_FLAP / 2)
    return [("body", centred(size, 0.0, body_top), "mat.stainless"), ("flap", flap, "mat.stainless")]


def psd_panel(size: Size) -> list[Part]:
    sx, sy, sz = size
    bar, hx, hz = FRAME_BAR, sx / 2, sz / 2
    frame = MeshData()
    for x0, x1, y0, y1 in (
        (-hx, -hx + bar, 0.0, sy),
        (hx - bar, hx, 0.0, sy),
        (-hx + bar, hx - bar, 0.0, bar),
        (-hx + bar, hx - bar, sy - bar, sy),
    ):
        frame.extend(box(x0, x1, y0, y1, -hz, hz))
    glass = box(-hx + bar, hx - bar, bar, sy - bar, -GLASS_THICKNESS / 2, GLASS_THICKNESS / 2)
    return [("frame", frame, "mat.stainless"), ("glass", glass, "mat.psd-glass")]


def bench(size: Size) -> list[Part]:
    sx, sy, sz = size
    out = MeshData()
    out.extend(centred(size, sy - BENCH_SEAT_THICKNESS, sy))
    for x0, x1 in ((-sx / 2 + 0.1, -sx / 2 + 0.1 + BENCH_LEG), (sx / 2 - 0.1 - BENCH_LEG, sx / 2 - 0.1)):
        out.extend(box(x0, x1, 0.0, sy - BENCH_SEAT_THICKNESS, -sz / 2 + 0.05, sz / 2 - 0.05))
    return [("body", out, "mat.stainless")]


def sign_frame(size: Size) -> list[Part]:
    sx, sy, sz = size
    hx, hz, bar = sx / 2, sz / 2, SIGN_BAR
    out = MeshData()
    for x0, x1, y0, y1 in (
        (-hx, hx, 0.0, bar),
        (-hx, hx, sy - bar, sy),
        (-hx, -hx + bar, bar, sy - bar),
        (hx - bar, hx, bar, sy - bar),
    ):
        out.extend(box(x0, x1, y0, y1, -hz, hz))
    return [("frame", out, "mat.stainless")]


BUILDERS: dict[str, Callable[[Size], list[Part]]] = {
    "ratangga-head": ratangga_head,
    "ratangga-middle": ratangga_middle,
    "escalator": escalator,
    "ticket-gate": ticket_gate,
    "psd-panel": psd_panel,
    "bench": bench,
    "sign-frame": sign_frame,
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
