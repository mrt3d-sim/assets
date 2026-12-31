"""Chain and pendant swing a little: two weights that hang from the collar, one under the other, and do not go through the shirt.

They get two bones of their own (`chain` on the chest, `pendant` on the chain); this module makes the turns of those bones for a clip.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import NamedTuple

import numpy as np

from .clip import Clip
from .nets import soft_step
from .skeleton import skeleton
from .turns import heading, quaternion, shortest

BONES = ("chain", "pendant")
MASS = np.array([1.0, 0.45])
WIDEST = (0.022, 0.018)  # metres: the most a link and the pendant go sideways, however he runs


class Chest:
    """The shirt over the breastbone as one smooth surface, a polynomial of the fourth degree: nothing jolts what slides over it."""

    POWERS = tuple((i, j) for i in range(5) for j in range(5 - i))
    SIZE = 0.1

    def __init__(self, p: np.ndarray) -> None:
        self.middle = p[:, :2].mean(0)
        self.factors = np.linalg.lstsq(self._row(self._at(p)), p[:, 2], rcond=None)[0]

    def _at(self, p: np.ndarray) -> np.ndarray:
        return (p[:, :2] - self.middle) / self.SIZE

    def _row(self, u: np.ndarray) -> np.ndarray:
        u = np.clip(u, -1.5, 1.5)
        return np.stack([u[:, 0] ** i * u[:, 1] ** j for i, j in self.POWERS], 1)

    def over(self, p: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """How far points are over the shirt, and the way out of it."""
        u, d = self._at(p), 1e-3
        z = self._row(u) @ self.factors
        slope = [(self._row(u + step) @ self.factors - z) / (d * self.SIZE) for step in ((d, 0), (0, d))]
        n = np.stack([-slope[0], -slope[1], np.ones(len(p))], 1)
        n /= np.linalg.norm(n, axis=1, keepdims=True)
        return (p[:, 2] - z) * n[:, 2], n


class Hanging(NamedTuple):
    """In the T-pose: where the chain hangs from, its lowest link, the middle of the pendant, and the shirt under them."""

    collar: np.ndarray
    link: np.ndarray
    pendant: np.ndarray
    chest: Chest


class Swing(NamedTuple):
    times: np.ndarray
    chain: np.ndarray
    """turn of the bone `chain` seen from the chest, for every time"""
    pendant: np.ndarray
    places: np.ndarray
    """link and pendant, seen from the chest"""


def _put(m: np.ndarray, p: np.ndarray) -> np.ndarray:
    return p @ m[:3, :3].T + m[:3, 3]


def chest_path(clip: Clip) -> Callable[[float], np.ndarray]:
    """Where the chest is at a time, with his way through the world; steady walking is not felt and stays out."""
    s = skeleton()
    chest = s.index["spine_03"]
    count = max(8, round(clip.seconds * 120))
    path = np.zeros((count + 1, 4, 4))
    for i, t in enumerate(np.linspace(0, clip.seconds, count + 1)):
        turn = heading(np.interp(t, clip.times, clip.heading))
        m = clip.skinning(t)[chest]
        path[i, 3, 3] = 1
        path[i, :3, :3] = turn @ m[:3, :3]
        path[i, :3, 3] = turn @ m[:3, 3] + [np.interp(t, clip.times, clip.way[:, k]) for k in range(3)] - (clip.velocity * t if clip.loop else 0)

    def at(t: float) -> np.ndarray:
        share = t / clip.seconds
        u = (share % 1 if clip.loop else min(max(share, 0), 1)) * count
        i = min(int(u), count - 1)
        return path[i] + (path[i + 1] - path[i]) * (u - i)

    return at


def _fallen(chest_at: Callable[[float], np.ndarray], hanging: Hanging, start: float, count: int, dt: float, air: float, rub: float, grip: float) -> np.ndarray:
    """The two weights seen from the chest, for every step from the time `start` on."""
    chest = hanging.chest
    rest = np.stack([hanging.link, hanging.pendant])
    upper, lower = np.linalg.norm(hanging.link - hanging.collar), np.linalg.norm(hanging.pendant - hanging.link)
    least = chest.over(rest)[0]
    x, v, seen, out = _put(chest_at(start), rest), np.zeros((2, 3)), None, []
    for step in range(count):
        m = chest_at(start + step * dt)
        turn = m[:3, :3]
        riding = np.zeros((2, 3)) if seen is None else (_put(m, seen) - x) / dt
        y = x + (v - (0, 9.8 * dt, 0)) * dt
        collar = _put(m, hanging.collar)
        hit = np.zeros(2, bool)
        for _ in range(4):
            d = y[0] - collar
            y[0] = collar + d * upper / np.linalg.norm(d)
            d = y[1] - y[0]
            length = np.linalg.norm(d)
            d = d * (length - lower) / length / MASS.sum()
            y += np.stack([d * MASS[1], -d * MASS[0]])
            height, n = chest.over((y - m[:3, 3]) @ turn)
            deep = np.maximum(least - height, 0)
            hit |= deep > 0
            n = n @ turn.T
            y += n * deep[:, None]
            slip = y - x - riding * dt
            slip -= n * (slip * n).sum(1, keepdims=True)
            y -= slip * np.minimum(1, grip * deep / (np.linalg.norm(slip, axis=1) + 1e-12))[:, None]  # metal grips cotton
        own = (y - x) / dt - riding
        bounce = np.maximum((own * n).sum(1), 0) * hit  # what lands on the shirt stays there
        v = riding + (own - n * bounce[:, None]) * np.exp(-np.where(hit, rub, air) * dt)[:, None]
        x = y
        seen = (x - m[:3, 3]) @ turn
        out.append(seen)
    return np.array(out)


def swing(clip: Clip, hanging: Hanging, *, rate: int = 30, steps: int = 240, air: float = 6.0, rub: float = 14.0, grip: float = 0.4) -> Swing:
    """`rate`: pictures a second that are kept, `steps`: steps a second that are reckoned; `air` and `rub`: how soon a swing dies down, hanging and lying on the shirt."""
    seconds, dt = clip.seconds, 1 / steps
    before = max(3.0, np.ceil(3 / seconds) * seconds) if clip.loop else 1.5
    after = (0.4 * seconds if seconds < 2.5 else 0.5) if clip.loop else 0.0
    # a loop starts whole rounds earlier, so that it has swung in when it counts
    start = -before + (np.ceil(before / seconds) * seconds if clip.loop else 0)
    count = round((before + seconds + after) * steps) + 1
    fallen = _fallen(chest_path(clip), hanging, start, count, dt, air, rub, grip)
    reckoned = np.arange(count) * dt - before

    def seen(t: np.ndarray) -> np.ndarray:
        return np.stack([np.interp(t, reckoned, fallen[:, i, k]) for i in range(2) for k in range(3)], 1).reshape(-1, 2, 3)

    times = np.linspace(0, seconds, round(seconds * rate) + 1)
    places = seen(times)
    if clip.loop:  # the first pictures go over from what comes after the end
        share = np.where(times < after, soft_step(times / after), 1)[:, None, None]
        places = places * share + seen(np.minimum(times + seconds, reckoned[-1])) * (1 - share)
        places[-1] = places[0]
    return _as_turns(times, places, hanging)


def _as_turns(times: np.ndarray, places: np.ndarray, hanging: Hanging) -> Swing:
    rest = np.stack([hanging.link - hanging.collar, hanging.pendant - hanging.link])
    ways = np.stack([places[:, 0] - hanging.collar, places[:, 1] - places[:, 0]], 1)
    for i, widest in enumerate(WIDEST):
        ways[:, i, 0] = rest[i, 0] + widest * np.tanh((ways[:, i, 0] - rest[i, 0]) / widest)
    axes = skeleton().axes["spine_03"]
    chain, pendant = [], []
    for a, b in ways:
        first = shortest(rest[0], a)
        second = shortest(rest[1], first.T @ b)
        chain.append(_forward(quaternion(axes.T @ first @ axes)))
        pendant.append(_forward(quaternion(axes.T @ second @ axes)))
    link = hanging.collar + ways[:, 0]
    return Swing(times, np.array(chain), np.array(pendant), np.stack([link, link + ways[:, 1]], 1))


def _forward(q: np.ndarray) -> np.ndarray:
    return q if q[3] >= 0 else -q


def chain_weights(p: np.ndarray, w: np.ndarray, kind: np.ndarray, hanging: Hanging) -> np.ndarray:
    """Weights for the bones of the skeleton and for the two of this module, which come last.

    kind: 0 big chain, 1 thin chain, 2 pendant, -1 what does not swing. Links near the collar stay, the lowest go all the way with the chain.
    """
    top, low = hanging.collar[1], hanging.link[1]
    share = np.where((kind == 0) | (kind == 1), soft_step((top - p[:, 1]) / (top - low - 0.02)), 0.0) * (p[:, 2] > 0)
    out = np.column_stack([w * (1 - share[:, None]), share, np.zeros(len(p))])
    out[kind == 2] = 0
    out[kind == 2, -1] = 1
    return out
