"""A made-up station for tests/bake.test.ts: a floor through corridor and hall, a wall on it, the floor of a passage and a lamp.
The code of the station bakes its lightmap of 64 px, in about a second.

Usage: blender -b --factory-startup --python tests/toy_bake.py -- <out dir> <samples> zones|whole|stop
`whole` bakes all faces in one call, `stop` ends the process in the third and last zone.
"""

import os
import sys
from pathlib import Path
from typing import Any

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts/blender"))
import bake  # noqa: E402
import compat  # noqa: E402
from common import add_mesh_object, box, link, make_material, run_main  # noqa: E402

TOKEN = "mat.wall-white"


def params(samples: int) -> dict[str, Any]:
    return {
        "concourse": {"public": [{"name": "hall", "x0": 0.0}]},
        "lighting": {"world": {"colour": "#F4F6F8", "strength": 0.05}},
        "lightmap": {
            "size": 64, "samples": {"concourse": samples}, "seed": 1, "bounces": 2, "margin_px": 2, "denoise": True, "exposure": 1.5,
            "island_cuts_x": {"concourse": [0.0]}, "hidden_face_eps": 0.01, "uv_angle_limit_deg": 66,
        },
    }


def stop_in_third_zone() -> None:
    """As when the power goes: no exception, nothing is tidied up."""
    calls = iter([compat.bake_diffuse_light, compat.bake_diffuse_light])
    compat.bake_diffuse_light = lambda *args: next(calls, lambda *_: os._exit(9))(*args)


def main() -> None:
    out_dir, samples, mode = sys.argv[sys.argv.index("--") + 1 :]
    p = params(int(samples))
    compat.reset_scene()
    mats = {TOKEN: make_material(TOKEN)}
    boxes = {
        "SHELL-concourse-floor": box(-3, 3, -0.1, 0, -1, 1),
        "SHELL-concourse-walls": box(-2, 2, 0, 1, -0.1, 0.1),
        "SHELL-passage-floor": box(-2, 1, -0.1, 0, 1.5, 3),
    }
    levels = {"concourse": [add_mesh_object(name, data, [TOKEN], mats) for name, data in boxes.items()]}
    lamp = link(bpy.data.objects.new("lamp", bpy.data.lights.new("lamp", "POINT")))
    lamp.location, lamp.data.energy = (0.7, -0.8, 2.0), 100.0
    bake.layout_lightmaps(p, levels)
    if mode == "whole":
        bake.zone_of = lambda *_: "whole"
    if mode == "stop":
        stop_in_third_zone()
    # Every test runs with NO_BAKE, and the guard in compat.py knows no exception. Light may be rendered here because this process has
    # no station: it knows only the boxes above and reads neither shell.py nor params/.
    os.environ.pop("NO_BAKE", None)
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    bake.bake_lightmaps(p, levels, Path(out_dir))


if __name__ == "__main__":
    run_main(main)
