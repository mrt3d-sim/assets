"""His skeleton: names, parents and axes of the bones from Mesh2Motion (CC0, library_bones.json), joints at his own places, helper bones for the arms.

glTF axes in metres: y up, he looks to +z, his left is +x. The sole of his bare foot is at y = SOLE.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import NamedTuple

import numpy as np

from .turns import NO_TURN, about, between, inverse, matrix, product, quaternion, shortest

SOLE = 0.04
FINGERS = ("index", "middle", "ring", "pinky", "thumb")
SIDES = ("_l", "_r")

# measured on his body in the T-pose, his bare foot at y = 0; the right side is the mirror image
LEFT = {
    "pelvis": (0, 0.925, -0.045), "spine_01": (0, 1.020, -0.030), "spine_02": (0, 1.145, -0.022), "spine_03": (0, 1.285, -0.030),
    "neck_01": (0, 1.478, -0.058), "head": (0, 1.590, -0.015), "head_leaf": (0, 1.70, -0.010),
    "clavicle_l": (0.020, 1.432, 0.040), "upperarm_l": (0.192, 1.452, -0.058), "lowerarm_l": (0.467, 1.437, -0.040), "hand_l": (0.708, 1.435, 0.004),
    "index_01_l": (0.812, 1.428, 0.0605), "index_02_l": (0.848, 1.4275, 0.069), "index_03_l": (0.871, 1.4265, 0.0745), "index_04_leaf_l": (0.895, 1.4255, 0.0795),
    "middle_01_l": (0.815, 1.429, 0.0365), "middle_02_l": (0.856, 1.4285, 0.0445), "middle_03_l": (0.883, 1.4275, 0.0495), "middle_04_leaf_l": (0.911, 1.426, 0.055),
    "ring_01_l": (0.812, 1.429, 0.0125), "ring_02_l": (0.849, 1.430, 0.0177), "ring_03_l": (0.875, 1.429, 0.0215), "ring_04_leaf_l": (0.903, 1.427, 0.0255),
    "pinky_01_l": (0.806, 1.4285, -0.0095), "pinky_02_l": (0.836, 1.428, -0.0055), "pinky_03_l": (0.857, 1.4275, -0.0037), "pinky_04_leaf_l": (0.880, 1.4265, -0.0005),
    "thumb_01_l": (0.735, 1.419, 0.040), "thumb_02_l": (0.772, 1.413, 0.072), "thumb_03_l": (0.798, 1.411, 0.0925), "thumb_04_leaf_l": (0.820, 1.411, 0.108),
    "thigh_l": (0.094, 0.930, -0.015), "calf_l": (0.117, 0.500, -0.038), "foot_l": (0.137, 0.108, -0.040), "ball_l": (0.153, 0.035, 0.088), "ball_leaf_l": (0.166, 0.015, 0.160),
}  # fmt: skip

# the bone a bone points to: its axes are turned with it from the library's pose to his
NEXT = {
    "upperarm": "lowerarm", "lowerarm": "hand", "hand": "middle_01", "thigh": "calf", "calf": "foot",
    **{f"{f}_01": f"{f}_02" for f in FINGERS}, **{f"{f}_02": f"{f}_03" for f in FINGERS}, **{f"{f}_03": f"{f}_04_leaf" for f in FINGERS},
}  # fmt: skip
ARMS_LOWER = -2.0  # degrees: the axes at rest point a little lower, so an arm hangs a little further from the body in every clip
LEGS_IN = 0.45  # his T-pose stands with wide legs; this share of it stays


class Helper(NamedTuple):
    """A bone without a movement of its own. `twist`: takes that share of the turn of the next bone about its length; otherwise it bends by half."""

    parent: str
    start: str
    end: str
    along: float


HELPERS = {
    f"{name}{side}": Helper(f"{parent}{side}", f"{parent}{side}", f"{end}{side}", along)
    for side in SIDES
    for name, parent, end, along in (
        ("upperarm_twist_01", "upperarm", "lowerarm", 0.0),
        ("upperarm_twist_02", "upperarm", "lowerarm", 0.5),
        ("elbow", "upperarm", "lowerarm", 1.0),
        ("lowerarm_twist_01", "lowerarm", "hand", 0.5),
        ("lowerarm_twist_02", "lowerarm", "hand", 1.0),
    )
}


def _joints() -> dict[str, np.ndarray]:
    out = {"root": np.zeros(3)}
    for name, place in LEFT.items():
        at = np.array(place, float) + (0, SOLE, 0)
        out[name] = at
        if name.endswith("_l"):
            out[f"{name[:-2]}_r"] = at * (-1, 1, 1)
    for name, h in HELPERS.items():
        out[name] = out[h.start] * (1 - h.along) + out[h.end] * h.along
    return out


JOINTS = _joints()


class Skeleton:
    """`axes`: the turn of every bone at rest in the world; `turns` and `places`: the same seen from its parent."""

    def __init__(self) -> None:
        library = json.loads((Path(__file__).parent / "library_bones.json").read_text())
        at = {b["name"]: np.array(b["place"]) for b in library}
        self.names: list[str] = []
        self.parent: dict[str, str | None] = {}
        self.axes: dict[str, np.ndarray] = {}
        for bone in library:
            name = bone["name"]
            base, side = (name[:-2], name[-2:]) if name[-2:] in SIDES else (name, "")
            axes = matrix(bone["turn"])
            if base in NEXT:
                end = NEXT[base] + side
                his = JOINTS[end] - JOINTS[name]
                if base in ("thigh", "calf"):
                    his = his * (LEGS_IN, 1, 1)
                turn = shortest(at[end] - at[name], his)
                if base == "upperarm":
                    turn = about((0, 0, 1), -ARMS_LOWER if side == "_l" else ARMS_LOWER) @ turn
                axes = turn @ axes
            self._add(name, bone["parent"], axes)
            for helper, h in HELPERS.items():
                if h.parent == name:
                    self._add(helper, name, axes.copy())
        self.index = {n: i for i, n in enumerate(self.names)}
        self.turns = np.array([quaternion(self._parent_axes(n).T @ self.axes[n]) for n in self.names])
        self.places = np.array([self._parent_axes(n).T @ (JOINTS[n] - self._parent_place(n)) for n in self.names])
        rest = np.zeros((len(self.names), 4, 4))
        rest[:, 3, 3] = 1
        rest[:, :3, :3] = [self.axes[n] for n in self.names]
        rest[:, :3, 3] = [JOINTS[n] for n in self.names]
        self.unbind = np.linalg.inv(rest)

    def _add(self, name: str, parent: str | None, axes: np.ndarray) -> None:
        self.names.append(name)
        self.parent[name] = parent
        self.axes[name] = axes

    def _parent_axes(self, name: str) -> np.ndarray:
        parent = self.parent[name]
        return self.axes[parent] if parent else np.eye(3)

    def _parent_place(self, name: str) -> np.ndarray:
        parent = self.parent[name]
        return JOINTS[parent] if parent else np.zeros(3)

    def with_helpers(self, turns: np.ndarray) -> np.ndarray:
        """The turns of the helper bones, out of those of the arms. For one picture (bones, 4) or a row of them."""
        turns = turns.copy()
        still = np.broadcast_to(NO_TURN, turns[..., 0, :].shape)
        for side in SIDES:
            upper, lower, hand = (self.index[b + side] for b in ("upperarm", "lowerarm", "hand"))
            roll = _about_axis(product(np.broadcast_to(inverse(self.turns[upper]), still.shape), turns[..., upper, :]), self._along("upperarm" + side, "lowerarm" + side))
            turns[..., self.index["upperarm_twist_01" + side], :] = inverse(roll)
            turns[..., self.index["upperarm_twist_02" + side], :] = between(still, inverse(roll), 0.5)
            bend = product(turns[..., lower, :], np.broadcast_to(inverse(self.turns[lower]), still.shape))
            turns[..., self.index["elbow" + side], :] = between(still, bend, 0.5)
            roll = _about_axis(product(turns[..., hand, :], np.broadcast_to(inverse(self.turns[hand]), still.shape)), self._along("lowerarm" + side, "hand" + side))
            turns[..., self.index["lowerarm_twist_01" + side], :] = between(still, roll, 0.5)
            turns[..., self.index["lowerarm_twist_02" + side], :] = roll
        return turns

    def _along(self, bone: str, end: str) -> np.ndarray:
        """The direction from one joint to the next, seen from the bone."""
        d = self.axes[bone].T @ (JOINTS[end] - JOINTS[bone])
        return d / np.linalg.norm(d)

    def world(self, turns: np.ndarray, hip: np.ndarray | None = None) -> np.ndarray:
        """Where every bone is, as 4 x 4 matrices. `hip`: the place of the pelvis seen from the root."""
        out = np.zeros(turns.shape[:-1] + (4, 4))
        out[..., 3, 3] = 1
        out[..., :3, :3] = matrix(turns)
        out[..., :3, 3] = self.places
        if hip is not None:
            out[..., self.index["pelvis"], :3, 3] = hip
        for i, name in enumerate(self.names):
            parent = self.parent[name]
            if parent:
                out[..., i, :, :] = out[..., self.index[parent], :, :] @ out[..., i, :, :]
        return out

    def skinning(self, world: np.ndarray) -> np.ndarray:
        """The matrices that take a corner from the T-pose to where the bones are."""
        return world @ self.unbind


def _about_axis(q: np.ndarray, axis: np.ndarray) -> np.ndarray:
    """The part of a turn that goes about an axis."""
    v = (q[..., :3] * axis).sum(-1, keepdims=True) * axis
    out = np.concatenate([v, q[..., 3:]], -1)
    size = np.linalg.norm(out, axis=-1, keepdims=True)
    out = np.where(size > 1e-6, out / np.maximum(size, 1e-9), NO_TURN)
    return np.where(out[..., 3:] < 0, -out, out)


@cache
def skeleton() -> Skeleton:
    return Skeleton()


def skinned(p: np.ndarray, w: np.ndarray, skinning: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Corners p with the weights w for every bone, moved with the bones; also the matrix of every corner."""
    m = np.tensordot(w, skinning, axes=(1, 0))
    return (m[:, :3, :3] @ p[:, :, None])[:, :, 0] + m[:, :3, 3], m
