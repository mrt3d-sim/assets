"""His bare arms, with nails, creases, veins and pores, and how they go into a sleeve."""

from __future__ import annotations

from functools import cache
from typing import NamedTuple

import numpy as np

from .nets import Net, joined, soft_step
from .parts import arm_line
from .paths import WORK, load


class Sleeve(NamedTuple):
    """Places along the arm, metres from the middle of the body."""

    cut: float
    """nearer than this there is no arm"""
    thin: float
    full: float
    """thinner up to `thin`, his own from `full` on"""
    share: float
    """of its thickness inside the sleeve: it can be seen from below, but never comes through the cloth"""


SLEEVES = {"arms": Sleeve(0.345, 0.40, 0.472, 0.66), "hands": Sleeve(0.56, 0.60, 0.655, 0.66)}
"""For the short sleeves and for the long ones."""


def thinner(p: np.ndarray, sleeve: Sleeve) -> np.ndarray:
    a = np.abs(p[:, 0])
    share = sleeve.share + (1 - sleeve.share) * soft_step((a - sleeve.thin) / (sleeve.full - sleeve.thin))
    middle = np.stack(arm_line(a), 1)
    return np.column_stack([p[:, 0], middle + (p[:, 1:] - middle) * share[:, None]])


@cache
def bare_arms() -> Net:
    """Both arms from the shoulder to the finger tips, in the T-pose; the right one is the mirror image of the left one."""
    d = load(WORK / "arms" / "left.npz")
    left = Net(d["p"], d["n"], d["uv"], d["tri"])
    return joined(left, left.mirrored())
