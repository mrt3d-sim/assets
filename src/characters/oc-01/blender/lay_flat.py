"""Lays every piece of a net's picture flat, in two ways; oc01/layout.py keeps the better one of each piece.

blender -b --factory-startup --python lay_flat.py -- <in.npz> <out.npz>
in: p, tri (corners cut along the seams already); out: one array of places for each way, a row for each corner of each triangle.
"""

import sys

import bpy
import numpy as np

WAYS = {"stretch": {"method": "MINIMUM_STRETCH", "iterations": 80, "no_flip": True}, "angle": {"method": "ANGLE_BASED"}}


def flat(p: np.ndarray, tri: np.ndarray, **way) -> np.ndarray:
    mesh = bpy.data.meshes.new("net")
    mesh.from_pydata((p * 10).tolist(), [], tri.tolist())
    thing = bpy.data.objects.new("net", mesh)
    bpy.context.scene.collection.objects.link(thing)
    assert len(mesh.polygons) == len(tri), "triangles went missing"
    mesh.uv_layers.new(name="UVMap")
    bpy.context.view_layer.objects.active = thing
    thing.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.context.scene.tool_settings.use_uv_select_sync = True
    bpy.ops.uv.unwrap(correct_aspect=False, fill_holes=True, margin=0, **way)
    bpy.ops.object.mode_set(mode="OBJECT")
    uv = np.empty(len(tri) * 6, np.float32)
    mesh.uv_layers["UVMap"].data.foreach_get("uv", uv)
    bpy.data.objects.remove(thing)
    return uv.reshape(-1, 2)


source, target = sys.argv[sys.argv.index("--") + 1 :]
net = np.load(source)
np.savez(target, **{name: flat(net["p"], net["tri"], **way) for name, way in WAYS.items()})
print("LAID FLAT")
