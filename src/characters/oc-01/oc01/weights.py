"""Weights: how much every corner goes with every bone. They come from the heat of the bones on his own skin; everything he wears takes them from the skin under it."""

from __future__ import annotations

import subprocess
from functools import cache
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

from .measure import nearest_on
from .nets import areas, soft_step, weld
from .parts import body, part
from .paths import WORK, load, save
from .skeleton import FINGERS, HELPERS, JOINTS, SIDES, skeleton
from .source import FLOOR

HEAT = Path(__file__).parents[1] / "blender" / "heat_weights.py"
TRUNK = ["pelvis", "spine_01", "spine_02", "spine_03", "clavicle_l", "clavicle_r", "upperarm_l", "upperarm_r"]
POINTS_TO = {"pelvis": "spine_01", "spine_01": "spine_02", "spine_02": "spine_03", "spine_03": "neck_01", "neck_01": "head", "head": "head_leaf"}


def bone(name: str) -> int:
    return skeleton().index[name]


def measure_heat() -> None:
    """Has Blender spread the heat of the bones over his body."""
    s, net = skeleton(), body()
    w = weld(net.p, net.tri)
    names = [n for n in s.names if n != "root" and "leaf" not in n and n not in HELPERS]
    children = {n: [c for c in s.names if s.parent[c] == n and c not in HELPERS] for n in names}
    ends = [POINTS_TO.get(n) or (f"middle_01{n[-2:]}" if n.startswith("hand") else children[n][0]) for n in names]
    skin, heat = WORK / "weights" / "skin.npz", WORK / "weights" / "heat.npz"
    save(
        skin, p=w.p, tri=w.tri, bones=np.array(names), start=np.array([JOINTS[n] for n in names]), end=np.array([JOINTS[n] for n in ends]),
        parent=np.array([s.parent[n] if s.parent[n] in names else "" for n in names]),
    )  # fmt: skip
    subprocess.run(["blender", "-b", "--factory-startup", "--python-exit-code", "1", "--python", HEAT, "--", skin, heat], check=True)


@cache
def _skin() -> tuple[cKDTree, np.ndarray]:
    """Points all over his skin with their weights. The right side is the left one mirrored: the heat gave the right index finger nothing at all."""
    s = skeleton()
    d, heat = load(WORK / "weights" / "skin.npz"), load(WORK / "weights" / "heat.npz")
    w = np.zeros((len(d["p"]), len(s.names)), np.float32)
    w[:, [s.index[n] for n in heat["bones"].tolist()]] = heat["w"]
    w /= w.sum(1, keepdims=True)
    rng, size = np.random.default_rng(3), areas(d["p"], d["tri"])
    tri = d["tri"][rng.choice(len(size), 220_000, p=size / size.sum())]
    u = rng.random((len(tri), 2))
    u = np.where(u.sum(1, keepdims=True) > 1, 1 - u, u)
    shares = np.stack([1 - u.sum(1), u[:, 0], u[:, 1]], 1)[:, :, None]
    p, w = (d["p"][tri] * shares).sum(1), (w[tri] * shares).sum(1)
    other = np.array([s.index[n[:-2] + SIDES[n.endswith("_l")]] if n[-2:] in SIDES else s.index[n] for n in s.names])
    left = p[:, 0] > 0
    own = (0.5 + 0.5 * soft_step(p[left, 0] / 0.06))[:, None]
    across = cKDTree(p).query(p[left] * (-1, 1, 1), k=6)[1]
    half = w[left] * own + w[across].mean(1)[:, other] * (1 - own)
    return cKDTree(np.concatenate([p[left], p[left] * (-1, 1, 1)])), np.concatenate([half, half[:, other]])


def from_skin(p: np.ndarray, most: int = 24, soft: float = 0.012) -> np.ndarray:
    tree, w = _skin()
    away, near = tree.query(p, k=most)
    return _mixed(w, near, np.exp(-(((away - away[:, :1]) / soft) ** 2)))


def _mixed(w: np.ndarray, near: np.ndarray, share: np.ndarray) -> np.ndarray:
    share = share / share.sum(1, keepdims=True)
    return (w[near] * share[:, :, None]).sum(1)


def spread(p: np.ndarray, w: np.ndarray, reach: float, rounds: int, side: np.ndarray | None = None) -> np.ndarray:
    """Evened in space, the same for the inner and the outer side of the cloth. `side`: numbers of opposite sign (the two legs) hardly mix."""
    away, near = cKDTree(p).query(p, k=min(40, len(p)), distance_upper_bound=reach)
    there = np.isfinite(away)
    near = np.where(there, near, 0)
    share = np.where(there, np.exp(-((away / (reach * 0.55)) ** 2)), 0)
    if side is not None:
        apart = np.exp(-(((np.abs(side[near]) + np.abs(side[:, None])) / 0.03) ** 2))
        share = share * np.where(np.sign(side[near]) * np.sign(side[:, None]) < 0, apart, 1)
    for _ in range(rounds):
        w = _mixed(w, near, share)
    return w


def only(w: np.ndarray, bones: list[str], rest: str) -> np.ndarray:
    """Weights for some bones only; what the others had goes to `rest`."""
    kept = np.zeros(w.shape[1], bool)
    kept[[bone(n) for n in bones]] = True
    out = np.where(kept, w, 0)
    out[:, bone(rest)] += w[:, ~kept].sum(1)
    return out / np.maximum(out.sum(1, keepdims=True), 1e-9)


def stiff(count: int, **shares: float | np.ndarray) -> np.ndarray:
    """The same bones for all corners."""
    w = np.zeros((count, len(skeleton().names)), np.float32)
    for name, share in shares.items():
        w[:, bone(name)] = share
    return w


def blended(a: np.ndarray, b: np.ndarray, share: np.ndarray) -> np.ndarray:
    return a * (1 - share[:, None]) + b * share[:, None]


def arms(p: np.ndarray, w: np.ndarray, firm: float = 0.0) -> np.ndarray:
    """Shares the weights of the arm out to its helper bones: the twist along each part, and half of the bend at the elbow.

    `firm` widens the zone that turns by half as a whole, so that a bent elbow keeps its thickness.
    """
    w = w.copy()
    a = np.abs(p[:, 0])
    for side in SIDES:
        upper, lower = w[:, bone(f"upperarm{side}")].copy(), w[:, bone(f"lowerarm{side}")].copy()
        both = upper + lower
        shoulder, elbow, wrist = (abs(JOINTS[n + side][0]) for n in ("upperarm", "lowerarm", "hand"))
        below = lower / np.maximum(both, 1e-9)
        half = 2 * np.minimum(below, 1 - below)
        half = half * (1 + firm * (1 - half))
        upper, lower = np.where(below < 0.5, 1 - half, 0) * both, np.where(below < 0.5, 0, 1 - half) * both
        w[:, bone(f"elbow{side}")] = half * both
        t = np.clip((a - shoulder) / (elbow - shoulder), 0, 1)
        w[:, bone(f"upperarm_twist_01{side}")] = upper * np.clip(1 - 2 * t, 0, 1)
        w[:, bone(f"upperarm_twist_02{side}")] = upper * (1 - np.abs(2 * t - 1))
        w[:, bone(f"upperarm{side}")] = upper * np.clip(2 * t - 1, 0, 1)
        t = np.clip((a - elbow) / (wrist - elbow), 0, 1)
        w[:, bone(f"lowerarm{side}")] = lower * np.clip(1 - 2 * t, 0, 1)
        w[:, bone(f"lowerarm_twist_01{side}")] = lower * (1 - np.abs(2 * t - 1))
        w[:, bone(f"lowerarm_twist_02{side}")] = lower * np.clip(2 * t - 1, 0, 1)
    return w


def _of_a_top(p: np.ndarray, w: np.ndarray) -> np.ndarray:
    """A top does not go with the legs, beside the trunk the hanging arm has no say, and on the sleeve the hand counts as forearm."""
    w = w.copy()
    sleeve = np.abs(p[:, 0]) > 0.30
    for side in SIDES:
        for name in ("thigh", "calf"):
            _hand_over(w, name + side, "pelvis")
        lower, upper = bone(f"lowerarm{side}"), bone(f"upperarm{side}")
        hand = [i for n, i in skeleton().index.items() if n.endswith(side) and n.startswith(("hand", *FINGERS))]
        w[:, lower] += w[:, hand].sum(1)
        w[:, hand] = 0
        w[:, upper] += np.where(sleeve, 0, w[:, lower] * 0.5)
        w[:, lower] = np.where(sleeve, w[:, lower], 0)
    return w


def _hand_over(w: np.ndarray, giver: str, taker: str) -> None:
    w[:, bone(taker)] += w[:, bone(giver)]
    w[:, bone(giver)] = 0


def with_trousers(p: np.ndarray, w: np.ndarray, top: float, height: float, share: np.ndarray) -> np.ndarray:
    """The lowest part of a top moves exactly like the trousers under it, so that a step never pushes them through."""
    legs = part("trousers").p
    away, near = cKDTree(legs).query(p, k=12)
    under = _mixed(weights("trousers", legs), near, np.exp(-(((away - away[:, :1]) / 0.02) ** 2)))
    return blended(w, spread(p, under, 0.05, 5), soft_step((top - p[:, 1]) / height) * share)


def _collar(p: np.ndarray, w: np.ndarray, start: float, reach: float, most: float) -> np.ndarray:
    """The collar of the shirt goes partly with the neck."""
    share = soft_step((p[:, 1] - start) / 0.025) * soft_step((reach - np.hypot(p[:, 0], p[:, 2] + 0.035)) / 0.025)
    neck = soft_step((p[:, 1] - start) / 0.09) * most
    return blended(w, stiff(len(p), neck_01=neck, spine_03=1 - neck), share)


def _lapel(p: np.ndarray, w: np.ndarray) -> np.ndarray:
    """The collar of the jacket stands on its shoulders and hardly turns with the head; the roll neck in it is loose.

    The roll neck takes over three quarters of what the neck does, spread over 13 cm, and the knit on the chest stays straight. The two are told apart by the
    distance to the neck; in front, where he wears the jacket open, there is only the roll neck. All of the leather has one set of weights, or its stripes get wavy.
    """
    head = part("head")
    y, out = p[:, 1], np.hypot(p[:, 0], p[:, 2] + 0.035)
    away = np.full(len(p), 9.0)
    k = np.flatnonzero((y > 1.44) & (out < 0.17))
    away[k] = np.linalg.norm(nearest_on(head.p, head.tri, p[k]).place - p[k], axis=1)
    near = soft_step((0.150 - out) / 0.035)

    def with_neck(share: np.ndarray, start: np.ndarray) -> np.ndarray:
        return blended(w, stiff(len(p), neck_01=share, spine_03=1 - share), start * near)

    leather = with_neck(0.25 * soft_step((y - 1.505) / 0.09), soft_step((y - 1.500) / 0.03))
    knit = with_neck(0.75 * soft_step((y - 1.465) / 0.13), soft_step((y - 1.42) / 0.04))
    front = soft_step((55 - np.abs(np.degrees(np.arctan2(p[:, 0], p[:, 2] + 0.035)))) / 20)
    return blended(leather, knit, np.maximum(soft_step((0.022 - away) / 0.010), front))


def _shoe(p: np.ndarray, side: str) -> np.ndarray:
    high, front = p[:, 1] - FLOOR, p[:, 2]
    toes = soft_step((front - 0.055) / 0.07) * soft_step((0.12 - high) / 0.05 + 1)
    shaft = soft_step((high - 0.125) / 0.06) * (1 - toes)
    return stiff(len(p), **{f"ball{side}": toes, f"calf{side}": shaft, f"foot{side}": 1 - toes - shaft})


def weights(name: str, p: np.ndarray) -> np.ndarray:
    """For corners p of a part in the T-pose."""
    if name == "watch":
        return stiff(len(p), lowerarm_twist_01_l=0.35, lowerarm_twist_02_l=0.65)
    if name == "necklace":
        w = stiff(len(p), spine_03=0.9, neck_01=0.1)
    elif name.startswith("shoe"):
        w = _shoe(p, name[-2:])
    else:
        w = from_skin(p)
    if name == "tshirt":
        w = _of_a_top(p, w)
        for side in SIDES:  # his sleeves reach the elbow: the whole sleeve goes with the upper arm
            _hand_over(w, f"lowerarm{side}", f"upperarm{side}")
        w = _collar(p, spread(p, only(w, TRUNK, "spine_03"), 0.045, 6), 1.520, 0.110, 0.45)
    elif name in ("hoodie", "jacket"):
        w = only(_of_a_top(p, w), [*TRUNK, "neck_01", "lowerarm_l", "lowerarm_r"], "spine_03")
        w = spread(p, w, 0.040, 5)
        w = _lapel(p, w) if name == "jacket" else w
    elif name == "trousers":
        for side in SIDES:
            for giver in ("foot", "ball"):
                _hand_over(w, giver + side, f"calf{side}")
        w = only(w, ["pelvis", "spine_01", "thigh_l", "thigh_r", "calf_l", "calf_r"], "pelvis")
        w = spread(p, w, 0.045, 6, side=np.where(p[:, 1] < 0.70, p[:, 0], 0))
    elif name == "head":
        skull = soft_step((p[:, 1] - 1.585) / 0.035)
        w = spread(p, only(w, ["spine_03", "neck_01", "head"], "spine_03"), 0.03, 2)
        w = blended(w, stiff(len(p), head=1), skull)
    return arms(p, w / w.sum(1, keepdims=True), 0.5 if name == "body" else 0.0)
