"""What cloth lies on, in any pose: nets that follow the bones, one round hull about hips and thighs, forearms as rods."""

from __future__ import annotations

from typing import NamedTuple

import numpy as np
from scipy.ndimage import gaussian_filter, maximum_filter
from scipy.spatial import cKDTree

from .nets import normals, soft_step
from .skeleton import JOINTS, SIDES, skeleton, skinned


def joint(name: str, m: np.ndarray) -> np.ndarray:
    """Where a joint is, for the skinning matrices m."""
    return (m[skeleton().index[name]] @ np.append(JOINTS[name], 1))[:3]


class Layer(NamedTuple):
    """A net the cloth may touch. `touch`: which places count, None = all."""

    p: np.ndarray
    tri: np.ndarray
    w: np.ndarray
    touch: np.ndarray | None = None


class Hull:
    """One smooth round shape about hips and thighs, so that a top slides over them and does not catch in the folds of the trousers. A radius for every centimetre of height and every five degrees."""

    LOW, ROWS, COLUMNS, TOP = 0.60, 66, 72, 1.10

    def __init__(self, p: np.ndarray, w: np.ndarray) -> None:
        self.p, self.w = p, w

    def _polar(self, x: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        dx, dz = x[:, 0] - self.middle[0], x[:, 2] - self.middle[2]
        return dx, dz, np.degrees(np.arctan2(dx, dz)) % 360

    def pose(self, m: np.ndarray) -> None:
        p, _ = skinned(self.p, self.w, m)
        self.middle = joint("pelvis", m) + (0, 0, 0.03)
        dx, dz, angle = self._polar(p)
        row = np.clip(np.round((p[:, 1] - self.LOW) / 0.01).astype(int), 0, self.ROWS - 1)
        radius = np.zeros((self.ROWS, self.COLUMNS))
        np.maximum.at(radius, (row, np.round(angle / 5).astype(int) % self.COLUMNS), np.hypot(dx, dz))
        self.radius = gaussian_filter(maximum_filter(radius, size=(3, 3), mode=("nearest", "wrap")), (1.2, 1.0), mode=("nearest", "wrap"))

    def push(self, x: np.ndarray, gap: float, which: np.ndarray) -> np.ndarray:
        """Corners `which` that are inside go out to the hull; up to the waist, where it ends softly."""
        top = self.TOP + self.middle[1] - JOINTS["pelvis"][1]
        k = which & (x[:, 1] < top) & (x[:, 1] > self.LOW + 0.02)
        dx, dz, angle = self._polar(x[k])
        far = np.hypot(dx, dz) + 1e-9
        height, turn = (x[k, 1] - self.LOW) / 0.01, angle / 5
        row = np.floor(height).astype(int).clip(0, self.ROWS - 2)
        column = np.floor(turn).astype(int) % self.COLUMNS
        up, on = (height - row).clip(0, 1), turn - np.floor(turn)
        beside = (column + 1) % self.COLUMNS
        radius = (self.radius[row, column] * (1 - on) + self.radius[row, beside] * on) * (1 - up)
        radius += (self.radius[row + 1, column] * (1 - on) + self.radius[row + 1, beside] * on) * up
        out = np.maximum(radius + gap - far, 0) * soft_step((top - x[k, 1]) / 0.05)
        x[k, 0] += dx / far * out
        x[k, 2] += dz / far * out
        return x


class Body:
    """All nets the cloth lies on, as one cloud of places with their directions."""

    def __init__(self, layers: list[Layer], hull: Hull | None = None) -> None:
        self.layers, self.hull = layers, hull

    def pose(self, m: np.ndarray) -> None:
        places, ways = [], []
        for layer in self.layers:
            p, _ = skinned(layer.p, layer.w, m)
            touch = slice(None) if layer.touch is None else layer.touch
            places.append(p[touch])
            ways.append(normals(p, layer.tri)[touch])
        self._set(np.concatenate(places), np.concatenate(ways))
        if self.hull:
            self.hull.pose(m)

    def _set(self, p: np.ndarray, n: np.ndarray) -> None:
        self.p, self.n, self.tree = p, n, cKDTree(p)

    def add(self, p: np.ndarray, tri: np.ndarray) -> None:
        """One more net, for this pose only."""
        self._set(np.concatenate([self.p, p]), np.concatenate([self.n, normals(p, tri)]))

    def under(self, x: np.ndarray, gap: float, reach: float = 0.07) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Which corners are less than `gap` over the skin, the nearest place of the skin and the height over it."""
        away, nearest = self.tree.query(x, k=1, workers=2)
        height = ((x - self.p[nearest]) * self.n[nearest]).sum(1)
        return (height < gap) & (away < reach), nearest, height

    def lift(self, x: np.ndarray, gap: float, which: np.ndarray, nearest: np.ndarray) -> np.ndarray:
        """Corners `which` go up to `gap` over the skin."""
        n = self.n[nearest[which]]
        height = ((x[which] - self.p[nearest[which]]) * n).sum(1)
        x[which] += n * np.maximum(gap - height, 0)[:, None]
        return x


class Rod(NamedTuple):
    """A forearm or a hand, thick at the start and at the end; a forearm knows its shoulder."""

    side: str
    start: np.ndarray
    end: np.ndarray
    thick: tuple[float, float]
    shoulder: np.ndarray | None


def forearms(m: np.ndarray) -> list[Rod]:
    out = []
    for side in SIDES:
        shoulder, elbow, wrist, finger = (joint(n + side, m) for n in ("upperarm", "lowerarm", "hand", "middle_03"))
        out += [Rod(side, elbow, wrist, (0.047, 0.031), shoulder), Rod(side, wrist, finger, (0.034, 0.022), None)]
    return out


def _across(v: np.ndarray, along: np.ndarray) -> tuple[np.ndarray, float]:
    """The part of v that stands square to `along`, and its length."""
    v = v - along * (v @ along)
    return v, float(np.linalg.norm(v))


def beside_arms(x: np.ndarray, m: np.ndarray, rods: list[Rod], trunk: np.ndarray, sleeves: dict[str, np.ndarray] | None, gap: float) -> np.ndarray:
    """The cloth of the trunk stays on the trunk's side of a forearm, and the edge of a short sleeve on the shoulder's side of a bent one.

    Pushed out along the skin alone, a corner that was once on the wrong side would stay there.
    """
    hip, neck = joint("pelvis", m), joint("neck_01", m)
    for rod in rods:
        length = np.linalg.norm(rod.end - rod.start)
        along = (rod.end - rod.start) / length
        middle = (rod.start + rod.end) / 2
        spine = hip + (neck - hip) * np.clip((middle - hip)[1] / max((neck - hip)[1], 1e-6), 0, 1)
        inward, far = _across(spine - middle, along)
        if far > 0.04:
            inward = inward / far
            r = x[trunk] - rod.start
            t, u, w = r @ along / length, r @ inward, r @ np.cross(along, inward)
            thick = rod.thick[0] + (rod.thick[1] - rod.thick[0]) * np.clip(t, 0, 1) + gap
            near = (t > -0.05) & (t < 1.05) & (np.abs(w) < thick) & (u > -0.16)
            need = np.maximum(np.sqrt(np.maximum(thick**2 - w**2, 0)) - u, 0) * soft_step((u + 0.16) / 0.05)
            x[trunk] += np.where(near, need, 0)[:, None] * inward
        if rod.shoulder is not None and sleeves:
            upper = (rod.start - rod.shoulder) / np.linalg.norm(rod.start - rod.shoulder)
            bend = np.degrees(np.arccos(np.clip(upper @ along, -1, 1)))
            share = float(soft_step((bend - 55) / 30))
            if share > 0:
                up, size = _across(-upper, along)
                up = up / size
                k = sleeves[rod.side]
                r = x[k] - rod.start
                t, u, w = r @ along, r @ up, r @ np.cross(along, up)
                thick = rod.thick[0] + 0.007
                near = (t > 0) & (t < 0.20) & (np.abs(w) < thick) & (u > -0.15)
                least = share * np.sqrt(np.maximum(thick**2 - w**2, 0)) - (1 - share) * 0.07
                x[k] += (np.where(near, np.maximum(least - u, 0), 0) * soft_step(t / 0.04))[:, None] * up
    return x
