"""A made-up station for tests/bake.test.ts: a floor through corridor and hall, a wall on it, the floor of a passage and a lamp.
The code of the station bakes its lightmap of 64 px, in about a second.

Usage: blender -b --factory-startup --python tests/toy_bake.py -- <out dir> <samples> zones|whole|stop|keys|strip|dark|seams
`whole` bakes all faces in one call, `stop` ends the process while it stores the third and last zone, `keys` bakes nothing: it prints
the key of the stored zones as it is, with another script and with another Blender. `strip`, `dark` and `seams` bake nothing either: they denoise made-up light.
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
    """Four faces in noise around 0.5, as the bake leaves them, each with the noise of its edge in streaks round it: the side of a pillar, 3 texels
    wide, a rim between two rows of texel centres, a wall whose last row lies in the ceiling: in one half no light falls on it, in the other a strip is
    free and has 5 %, and a floor with light on both sides of a thin wall, which covers one row but for 15 % and half of the next. Prints how much the
    denoiser changes the mean of the pillar and its spread, the mean of the rim, the mean of the row below the ceiling and its spread, and the mean of the
    row that the thin wall half covers."""
    size, margin, across = 84, 4, slice(8, 56)
    mesh = bpy.data.meshes.new("strip")
    mesh.from_pydata([(x, y, 0) for lo, hi in ((30, 33), (10.55, 11), (42, 52), (64, 75)) for x, y in ((8, lo), (56, lo), (56, hi), (8, hi))], [], [tuple(range(i, i + 4)) for i in range(0, 16, 4)])
    for loop, corner in zip(mesh.loops, mesh.uv_layers.new(name=bake.LIGHTMAP_UV).data):
        corner.uv = mesh.vertices[loop.vertex_index].co.xy / size
    noise, light = np.random.default_rng(1), np.zeros((size, size, 4), np.float32)
    for lo, hi, even in ((30, 33, 1), (10, 11, 1), (42, 52, 20), (64, 75, 20)):
        light[lo:hi, across] = noise.gamma(even, 0.5 / even, (hi - lo, 48, 1))
        light[lo - margin : lo, across], light[hi : hi + margin, across] = light[lo, across], light[hi - 1, across]
    light[51 : 52 + margin, across] = 0
    light[51, 32:56] = 0.05 * light[50, 32:56]
    light[69, across] *= 0.15
    light[68, across] *= 0.5
    mats = {TOKEN: make_material(TOKEN)}
    add_mesh_object("ceiling", box(7, 57, -1, 1, -53, -51.05), [TOKEN], mats)
    add_mesh_object("thin wall", box(7, 57, 0, 1, -69.9, -68.52), [TOKEN], mats)
    image = bpy.data.images.new("strip", size, size, alpha=False, float_buffer=True)
    image.colorspace_settings.name = "Non-Color"
    image.pixels.foreach_set(light.ravel())
    bake.denoise(image, [link(bpy.data.objects.new("strip", mesh))], {"size": size, "margin_px": margin, "seed": 1, "denoise": 8}, out_dir / "strip.exr")
    out = np.array(image.pixels[:], np.float32).reshape(light.shape)
    changes = [out[rows, across, 0].mean() - light[rows, across, 0].mean() for rows in (slice(30, 33), 10, 50, 68)]
    print(f"strip: {changes[0]:.3f} {out[30:33, across, 0].std():.3f} {changes[1]:.3f} {changes[2]:.3f} {out[50, across, 0].std():.3f} {changes[3]:.3f}", flush=True)


def print_dark(out_dir: Path) -> None:
    """A wall in noise around 0.5 on which sixteen spots of 2 x 2 texels happen to have half the light. Prints how far the light there lies below that of the wall."""
    size, face = 128, slice(8, 120)
    mesh = bpy.data.meshes.new("dark")
    mesh.from_pydata([(x, y, 0) for x, y in ((8, 8), (120, 8), (120, 120), (8, 120))], [], [(0, 1, 2, 3)])
    for loop, corner in zip(mesh.loops, mesh.uv_layers.new(name=bake.LIGHTMAP_UV).data):
        corner.uv = mesh.vertices[loop.vertex_index].co.xy / size
    light, dark = np.zeros((size, size, 4), np.float32), np.zeros((size, size), bool)
    light[face, face] = np.random.default_rng(1).gamma(20, 0.5 / 20, (112, 112, 1))
    for y in range(22, 120, 28):
        for x in range(22, 120, 28):
            dark[y : y + 2, x : x + 2] = True
    light[dark] *= 0.5
    image = bpy.data.images.new("dark", size, size, alpha=False, float_buffer=True)
    image.colorspace_settings.name = "Non-Color"
    image.pixels.foreach_set(light.ravel())
    bake.denoise(image, [link(bpy.data.objects.new("dark", mesh))], {"size": size, "margin_px": 4, "seed": 1, "denoise": 8}, out_dir / "dark.exr")
    out = np.array(image.pixels[:], np.float32).reshape(light.shape)[..., 0]
    print(f"dark: {out[face, face].mean() - out[dark].mean():.4f}", flush=True)


def print_seams(out_dir: Path) -> None:
    """A wall that is cut in two, and a round column. The light changes fastest where one light sheet ends and the surface goes on in another, turned one,
    or at the other end of the same; there it is 0.5. Prints for both how far the light of the two sides lies apart there, and how far from 0.5."""
    size, high, around, sides = 128, 16, 30.5, 12
    turn, r = np.linspace(-np.pi, np.pi, sides + 1), around / 2 / np.pi
    ring = [(100 + r * np.cos(a), r * np.sin(a)) for a in turn]
    faces = [([(x0, 0, 0), (x1, 0, 0), (x1, 0, high), (x0, 0, high)], uv) for x0, x1, uv in (
        (0, 12, [(8.3, 8.2), (20.3, 8.2), (20.3, 24.2), (8.3, 24.2)]), (12, 24, [(56.4, 8.6), (56.4, 20.6), (40.4, 20.6), (40.4, 8.6)]))]
    for (a, b), t0, t1 in zip(zip(ring, ring[1:]), turn, turn[1:]):
        u0, u1 = (70.7 + (t + np.pi) * r for t in (t0, t1))
        faces.append(([(*a, 0), (*b, 0), (*b, high), (*a, high)], [(u0, 60.4), (u1, 60.4), (u1, 76.4), (u0, 76.4)]))
    mesh = bpy.data.meshes.new("seams")
    mesh.from_pydata([v for corners, _ in faces for v in corners], [], [tuple(range(4 * i, 4 * i + 4)) for i in range(len(faces))])
    for loop, uv in zip(mesh.uv_layers.new(name=bake.LIGHTMAP_UV).data, [uv for _, uvs in faces for uv in uvs]):
        loop.uv = np.array(uv) / size
    obj = link(bpy.data.objects.new("seams", mesh))
    y, x = np.mgrid[:size, :size] + 0.5
    wall = np.where(x < 30, x - 8.3, y - 8.6 + 12)
    even = np.where(y > 40, 0.5 + 0.35 * np.sin((x - 70.7) / r - np.pi), 0.5 + 0.35 * np.tanh((wall - 12) / 4))
    light = np.zeros((size, size, 4), np.float32)
    light[..., :3] = (even * np.random.default_rng(1).gamma(20, 1 / 20, even.shape) * bake.face_texels([obj], size)[0])[..., None]
    image = bpy.data.images.new("seams", size, size, alpha=False, float_buffer=True)
    image.colorspace_settings.name = "Non-Color"
    image.pixels.foreach_set(light.ravel())
    bake.denoise(image, [obj], {"size": size, "margin_px": 4, "seed": 1, "denoise": 8}, out_dir / "seams.exr")
    out = np.array(image.pixels[:], np.float32).reshape(light.shape)[..., 0]
    up = np.arange(1, high)
    both = [np.array([bake.between(out, np.stack(np.broadcast_arrays(*side), 1)) for side in sides]) for sides in (
        ((8.2 + up, 20.3), (8.6, 56.4 - up)), ((60.4 + up, 70.7), (60.4 + up, 70.7 + around)))]
    print("seams:", *(f"{x:.3f}" for light in both for x in (np.abs(light[0] - light[1]).mean(), np.abs(light.mean(1) - 0.5).max())), flush=True)


def main() -> None:
    out_dir, samples, mode = sys.argv[sys.argv.index("--") + 1 :]
    p = params(int(samples))
    if mode == "keys":
        return print_keys(p)
    if mode == "strip":
        return print_strip(Path(out_dir))
    if mode == "dark":
        return print_dark(Path(out_dir))
    if mode == "seams":
        return print_seams(Path(out_dir))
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
