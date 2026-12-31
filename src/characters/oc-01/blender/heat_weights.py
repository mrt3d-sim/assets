"""Blender's bone heat on his own body.

blender -b --factory-startup --python heat_weights.py -- <skin.npz> <heat.npz>
in: p, tri (one closed net, glTF axes), bones, parent, start, end; out: bones, w (corners x bones).
"""

import sys

import bpy
import numpy as np

source, target = sys.argv[sys.argv.index("--") + 1 :]
d = np.load(source)
names = d["bones"].tolist()


def blender(v: np.ndarray) -> tuple[float, float, float]:
    return float(v[0]), -float(v[2]), float(v[1])


bpy.ops.wm.read_factory_settings(use_empty=True)
mesh = bpy.data.meshes.new("body")
mesh.from_pydata([blender(p) for p in d["p"]], [], d["tri"].tolist())
body = bpy.data.objects.new("body", mesh)
rig = bpy.data.objects.new("rig", bpy.data.armatures.new("rig"))
for thing in (body, rig):
    bpy.context.scene.collection.objects.link(thing)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")
bones = rig.data.edit_bones
for name, start, end in zip(names, d["start"], d["end"]):
    bone = bones.new(name)
    bone.head, bone.tail = blender(start), blender(end)
for name, parent in zip(names, d["parent"].tolist()):
    if parent in names:
        bones[name].parent = bones[parent]
bpy.ops.object.mode_set(mode="OBJECT")
bpy.ops.object.select_all(action="DESELECT")
body.select_set(True)
rig.select_set(True)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.parent_set(type="ARMATURE_AUTO")

w = np.zeros((len(mesh.vertices), len(names)), np.float32)
column = {g.index: names.index(g.name) for g in body.vertex_groups}
for corner in mesh.vertices:
    for g in corner.groups:
        w[corner.index, column[g.group]] = g.weight
np.savez(target, w=w, bones=np.array(names))
print("HEAT DONE, corners without weight:", int((w.sum(1) < 1e-4).sum()))
