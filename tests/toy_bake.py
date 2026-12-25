"""A made-up station for tests/bake.test.ts: a floor through corridor and hall, a wall on it, the floor of a passage and a lamp.
The code of the station bakes its lightmap of 64 px, in about a second.

Usage: blender -b --factory-startup --python tests/toy_bake.py -- <out dir> <samples> zones|whole|stop|keys|strip
`whole` bakes all faces in one call, `stop` ends the process while it stores the third and last zone, `keys` bakes nothing: it prints
the key of the stored zones as it is, with another script and with another Blender. `strip` bakes nothing either: it denoises made-up light.
"""

import os
import sys
from pathlib import Path
from typing import Any

import bpy
import numpy as np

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
            "size": 64, "samples": {"concourse": samples}, "seed": 1, "bounces": 2, "margin_px": 2, "denoise": 1, "exposure": 1.5,
            "island_cuts_x": {"concourse": [0.0]}, "hidden_face_eps": 0.01, "uv_angle_limit_deg": 66,
        },
    }


def stop_at_third_file() -> None:
    """As when the power goes: half a file, no exception, nothing is tidied up."""
    save, stored = compat.save_exr, []

    def save_or_stop(image: bpy.types.Image, path: str) -> None:
        if len(stored) == 2:
            Path(path).write_text("half a file")
            os._exit(9)
        stored.append(path)
        save(image, path)

    compat.save_exr = save_or_stop


def print_keys(p: dict[str, Any]) -> None:
    keys = [bake.bake_key(p)]
    scripts, bake.SCRIPTS = bake.SCRIPTS, bake.SCRIPTS + " "
    keys.append(bake.bake_key(p))
    bake.SCRIPTS, compat.blender_version = scripts, lambda: "another Blender"
    print("keys:", *keys, bake.bake_key(p), flush=True)


def print_strip(out_dir: Path) -> None:
    """Three faces in noise around 0.5, as the bake leaves them, each with the noise of its edge in streaks round it: the side of a pillar, 3 texels
    wide, a rim between two rows of texel centres, and a wall whose last row lies in the ceiling, where no light falls. Prints how much the denoiser
    changes the mean of the pillar and its spread, the mean of the rim, and the mean of the row below the ceiling and its spread."""
    size, margin, across = 64, 4, slice(8, 56)
    mesh = bpy.data.meshes.new("strip")
    mesh.from_pydata([(x, y, 0) for lo, hi in ((30, 33), (10.55, 11), (42, 52)) for x, y in ((8, lo), (56, lo), (56, hi), (8, hi))], [], [(0, 1, 2, 3), (4, 5, 6, 7), (8, 9, 10, 11)])
    for loop, corner in zip(mesh.loops, mesh.uv_layers.new(name=bake.LIGHTMAP_UV).data):
        corner.uv = mesh.vertices[loop.vertex_index].co.xy / size
    noise, light = np.random.default_rng(1), np.zeros((size, size, 4), np.float32)
    for lo, hi, even in ((30, 33, 1), (10, 11, 1), (42, 52, 20)):
        light[lo:hi, across] = noise.gamma(even, 0.5 / even, (hi - lo, 48, 1))
        light[lo - margin : lo, across], light[hi : hi + margin, across] = light[lo, across], light[hi - 1, across]
    light[51 : 52 + margin, across] = 0
    image = bpy.data.images.new("strip", size, size, alpha=False, float_buffer=True)
    image.colorspace_settings.name = "Non-Color"
    image.pixels.foreach_set(light.ravel())
    bake.denoise(image, bake.face_texels([link(bpy.data.objects.new("strip", mesh))], size), {"margin_px": margin, "seed": 1, "denoise": 8}, out_dir / "strip.exr")
    out = np.array(image.pixels[:], np.float32).reshape(light.shape)
    changes = [out[rows, across, 0].mean() - light[rows, across, 0].mean() for rows in (slice(30, 33), 10, 50)]
    print(f"strip: {changes[0]:.3f} {out[30:33, across, 0].std():.3f} {changes[1]:.3f} {changes[2]:.3f} {out[50, across, 0].std():.3f}", flush=True)


def main() -> None:
    out_dir, samples, mode = sys.argv[sys.argv.index("--") + 1 :]
    p = params(int(samples))
    if mode == "keys":
        return print_keys(p)
    if mode == "strip":
        return print_strip(Path(out_dir))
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
        stop_at_third_file()
    # Every test runs with NO_BAKE, and the guard in compat.py knows no exception. Light may be rendered here because this process has
    # no station: it knows only the boxes above and reads neither shell.py nor params/.
    os.environ.pop("NO_BAKE", None)
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    bake.bake_lightmaps(p, levels, Path(out_dir))


if __name__ == "__main__":
    run_main(main)
