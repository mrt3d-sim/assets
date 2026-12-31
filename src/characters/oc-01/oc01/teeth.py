"""His upper teeth, which show when he smiles: a light row laid on the teeth of step 27, and behind their edge a dark fold that closes the mouth.

Their colour and relief lie in the lower left corner of the hair's picture (looks.py).
"""

from __future__ import annotations

from functools import cache

import numpy as np
import trimesh

from .measure import first_hit
from .nets import Net, normals
from .source import GROWN, step27, to_work

WIDE, COLUMNS = 68.0, 26  # degrees to each side, and squares from one end to the other
AXIS = np.array([0, 0, 0.046 * GROWN])  # the teeth stand round it like an arch
CORNER = (0.006, 0.862, 0.126, 0.130)
"""Of the hair's picture: left, top, width, height."""
HEIGHTS = np.array([0, 0.14, 0.45, 0.80, 0.90, 1])
"""Of the six rows in that corner: gum, three along the teeth, two of the fold."""


@cache
def model(name: str) -> trimesh.Trimesh:
    d = step27(name)
    return trimesh.Trimesh(to_work(d["P0"]), d["F"], process=False)


@cache
def row() -> Net:
    teeth, gums = model("teeth"), model("gums")
    a = np.radians(np.linspace(-WIDE, WIDE, COLUMNS + 1))
    way = np.column_stack([np.sin(a), 0 * a, np.cos(a)])
    lowest, highest = teeth.vertices[:, 1].min(), teeth.vertices[:, 1].max()

    def reach(net: trimesh.Trimesh, y: np.ndarray | float) -> np.ndarray:
        """How far the net stands from the axis, seen from outside; -inf where there is none."""
        start = AXIS + way * 0.06
        start[:, 1] = y
        return 0.06 - first_hit(net, start, -way)

    heights = np.linspace(lowest + 1e-4, highest - 1e-4, 53)
    far = np.array([reach(teeth, y) for y in heights])
    seen = np.isfinite(far).any(0)
    front = np.interp(a, a[seen], far.max(0)[seen])
    edge = np.interp(a, a[seen], heights[(far > front - 0.0035).argmax(0)][seen])
    top = np.full(len(a), highest - 0.0012)

    def on(net: trimesh.Trimesh, y: np.ndarray) -> np.ndarray:
        r = reach(net, y)
        return np.where(r > front - 0.006, r, front - 0.0008)

    along = [top + (edge + 0.0003 - top) * share for share in (0, 0.5, 1)]
    rows = [(top + 0.0030, on(gums, top + 0.0030)), *((y, on(teeth, y) + 0.0001) for y in along)]
    behind = rows[-1][1]
    rows += [(edge + 0.0001, behind - 0.0045), (edge - 0.0110, behind - 0.0060)]
    p = np.concatenate([AXIS + way * r[:, None] + np.outer(y, (0, 1, 0)) for y, r in rows])
    wide = len(a)
    first = (np.arange(len(rows) - 1)[:, None] * wide + np.arange(COLUMNS)).ravel()
    square = first[:, None] + [0, wide, wide + 1, 1]
    tri = np.stack([square[:, [0, 1, 2]], square[:, [0, 2, 3]]], 1).reshape(-1, 3)
    left, high, width, height = CORNER
    uv = np.column_stack([left + np.tile(np.arange(wide) / COLUMNS, len(rows)) * width, high + np.repeat(HEIGHTS, wide) * height])
    return Net(p, normals(p, tri), uv, tri)
