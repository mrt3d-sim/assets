"""Turns in space, as quaternions (x, y, z, w) and as 3 x 3 matrices. Every function takes one of them or a row of them."""

from __future__ import annotations

import numpy as np
from scipy.ndimage import gaussian_filter1d

NO_TURN = np.array([0.0, 0.0, 0.0, 1.0])


def matrix(q):
    x, y, z, w = np.moveaxis(np.asarray(q, float), -1, 0)
    rows = [
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ]
    return np.stack([np.stack(r, -1) for r in rows], -2)


def quaternion(m):
    m = np.asarray(m, float)
    if m.ndim > 2:
        return np.array([quaternion(x) for x in m])
    trace = np.trace(m)
    if trace > 0:
        s = np.sqrt(trace + 1) * 2
        q = np.array([(m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s, s / 4])
    else:  # the largest of the three axes, so that nothing is divided by almost zero
        i = int(np.argmax(np.diag(m)))
        j, k = (i + 1) % 3, (i + 2) % 3
        s = np.sqrt(1 + m[i, i] - m[j, j] - m[k, k]) * 2
        q = np.zeros(4)
        q[[i, j, k, 3]] = s / 4, (m[j, i] + m[i, j]) / s, (m[k, i] + m[i, k]) / s, (m[k, j] - m[j, k]) / s
    return q / np.linalg.norm(q)


def product(a, b):
    """First b, then a."""
    ax, ay, az, aw = np.moveaxis(a, -1, 0)
    bx, by, bz, bw = np.moveaxis(b, -1, 0)
    return np.stack(
        [
            aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
            aw * bw - ax * bx - ay * by - az * bz,
        ],
        -1,
    )


def inverse(q):
    return q * np.array([-1.0, -1, -1, 1])


def between(a, b, share):
    """The turn that lies `share` of the way from a to b, the short way round."""
    dot = (a * b).sum(-1, keepdims=True)
    b = np.where(dot < 0, -b, b)
    dot = np.abs(dot).clip(0, 1)
    whole = np.arccos(dot)
    sine = np.sin(whole)
    near = sine < 1e-5
    sine = np.where(near, 1, sine)
    out = np.where(near, a * (1 - share) + b * share, (np.sin((1 - share) * whole) * a + np.sin(share * whole) * b) / sine)
    return out / np.linalg.norm(out, axis=-1, keepdims=True)


def degrees(a, b):
    """How far apart two turns are."""
    return np.degrees(2 * np.arccos(np.clip(np.abs((a * b).sum(-1)), 0, 1)))


def same_side(q):
    """q and -q are the same turn: in a row of pictures every one gets the sign that is nearer to the one before."""
    flips = np.cumprod(np.where((q[1:] * q[:-1]).sum(1) < 0, -1.0, 1.0))
    return q * np.concatenate([[1.0], flips])[:, None]


def smoothed(m, sigma):
    """A row of matrices, evened over `sigma` pictures: takes the noise of the markers out of a recording."""
    q = gaussian_filter1d(same_side(quaternion(m)), sigma, axis=0, mode="nearest")
    return matrix(q / np.linalg.norm(q, axis=1, keepdims=True))


def _cross(v):
    return np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])


def about(axis, angle):
    """Matrix that turns by `angle` degrees about an axis."""
    axis = np.asarray(axis, float)
    k = _cross(axis / np.linalg.norm(axis))
    a = np.radians(angle)
    return np.eye(3) + np.sin(a) * k + (1 - np.cos(a)) * k @ k


def shortest(a, b):
    """Matrix that takes the direction a to the direction b without any twist."""
    a, b = a / np.linalg.norm(a), b / np.linalg.norm(b)
    k = _cross(np.cross(a, b))
    return np.eye(3) + k + k @ k / (1 + a @ b)


def heading(angle):
    """Matrices that turn by angles in radians about the upright axis."""
    c, s = np.cos(angle), np.sin(angle)
    o, e = np.zeros_like(c), np.ones_like(c)
    return np.stack([c, o, s, o, e, o, -s, o, c], -1).reshape(np.shape(angle) + (3, 3))
