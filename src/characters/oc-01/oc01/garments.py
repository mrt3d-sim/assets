"""His four garments: how each of them behaves, its shape when he stands, its movement in every clip, and all clips packed into a few shapes."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from multiprocessing import Pool
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.sparse import csr_matrix
from scipy.spatial import cKDTree

from . import clip as clips
from .arms import SLEEVES, bare_arms, thinner
from .cloth import Cloth, Fabric
from .colliders import Body, Hull, Layer, joint
from .idle import POSES, pose, spots
from .nets import Net, Welded, normals, soft_step, turned_normals, unit, weld
from .parts import arm_line, body, part
from .paths import WORK, load, older, save
from .shapes import Shapes, along, evened, packed, packed_and_pushed
from .skeleton import JOINTS, SIDES, skeleton, skinned
from .source import FLOOR, GARMENTS, SCALE
from .tidy import poor_corners
from .turns import between
from .weights import bone, weights, with_trousers

TOPS = GARMENTS[:3]
FOLDER = WORK / "garments"
PICTURES = 60  # a second, in the solver
KEPT = 20
SITTING = ("sit", "sit-down", "stand-up", "squat")
HEAVY = {"phone-call": 4.0, "walk": 3.0, "jog-stop": 2.5, "wave": 2.0, "walk-fast": 2.0, "jog": 2.0, "idle": 2.0, "idle-b": 1.5, "idle-c": 1.5}
"""How much the pictures of a clip count when all are packed; others 1."""


@dataclass(frozen=True)
class Garment:
    fabric: Fabric
    tied: Callable[[np.ndarray], np.ndarray]
    """How firmly a corner is held where the bones carry it, 0 to 1."""
    gravity: float
    """The shape when he stands hangs already; the rest of the weight only shows the cloth where down is."""
    carry: float
    """The share of his movement it goes along with by itself."""
    even: float
    """Metres over which the solved ways are evened."""
    smooth: float
    """The same before packing."""
    shapes: int
    slim: float = 1.0
    """His arms under it, thinner: room for the sleeve."""


def give(p: np.ndarray, reach: float = 0.13) -> np.ndarray:
    """1 where a garment has to give way when the arms come down (armpit, side, underside of the upper sleeve), 0 where it keeps the shape it was modelled in."""
    q = np.column_stack([np.abs(p[:, 0]), p[:, 1]])
    away = np.full(len(p), 9.0)
    for a, b in (((0.21, 1.40), (0.20, 1.16)), ((0.21, 1.38), (0.46, 1.40))):
        a, way = np.array(a), np.array(b) - a
        t = np.clip((q - a) @ way / (way @ way), 0, 1)
        away = np.minimum(away, np.linalg.norm(q - a - t[:, None] * way, axis=1))
    return np.exp(-((away / reach) ** 2))


def held(p: np.ndarray, firm: float, loose: float) -> np.ndarray:
    return loose + (firm - loose) * (1 - give(p))


def collar(p: np.ndarray, reach: float, share: float) -> np.ndarray:
    return soft_step((reach - np.hypot(p[:, 0], p[:, 2] + 0.03)) / 0.03) * soft_step((p[:, 1] - 1.47) / 0.03) * share


def ribs(name: str, p: np.ndarray) -> np.ndarray:
    """Cuffs and hem of a long-sleeved top hold on."""
    own = part(name).p
    cuff, hem = np.abs(own[:, 0]).max() - 0.065, own[:, 1].min() + 0.075
    return np.maximum(soft_step((np.abs(p[:, 0]) - cuff) / 0.03) * 0.6, soft_step((hem - p[:, 1]) / 0.03))


def _hoodie(p: np.ndarray) -> np.ndarray:
    tied = np.maximum(np.maximum(held(p, 0.030, 0.0015), ribs("hoodie", p)), soft_step((p[:, 1] - 1.50) / 0.03) * 0.9)
    # the bag of the hood hangs behind his neck and is hardly tied to anything, so it swings
    bag = soft_step((-0.135 - p[:, 2]) / 0.05) * soft_step((p[:, 1] - 1.42) / 0.03) * (1 - soft_step((p[:, 1] - 1.60) / 0.04))
    return tied * (1 - bag) + 0.0008 * bag


def _jacket(p: np.ndarray) -> np.ndarray:
    lapels = soft_step((0.104 - np.abs(p[:, 0])) / 0.04) * soft_step((p[:, 2] - 0.02) / 0.03) * 0.5
    return np.max([held(p, 0.060, 0.003), ribs("jacket", p), lapels, soft_step((p[:, 1] - 1.50) / 0.03)], 0)


def _trousers(p: np.ndarray) -> np.ndarray:
    return np.maximum(soft_step((p[:, 1] - 0.90) / 0.05), 0.012 + 0.02 * soft_step((p[:, 1] - 0.60) / 0.3))


GARMENT = {
    "tshirt": Garment(Fabric(6e4, 0.006, arm_gap=0.006), lambda p: np.maximum(held(p, 0.006, 0.001), collar(p, 0.118, 1.0)), 4.0, 0.45, 0.006, 0.014, 32),
    "hoodie": Garment(Fabric(6e4, 0.005, arm_gap=0.024), _hoodie, 4.0, 0.55, 0.010, 0.014, 24, slim=0.9),
    "jacket": Garment(Fabric(1.5e5, 0.005, arm_gap=0.024), _jacket, 4.0, 0.65, 0.012, 0.014, 24, slim=0.85),
    "trousers": Garment(Fabric(1e5, 0.007, apart=0.005), _trousers, 9.8, 0.7, 0.013, 0.0145, 24),
}


@dataclass
class Worn:
    """A garment as it is worn in a pose: `net` and `bind` in the T-pose the bones carry it from, `x` where it lies."""

    net: Net
    w: np.ndarray
    """weights of the places"""
    bind: np.ndarray
    x: np.ndarray
    first: np.ndarray
    source: np.ndarray

    def write(self, path: Path) -> None:
        n = self.net
        save(path, p=n.p, n=n.n, uv=n.uv, tri=n.tri, w=self.w, bind=self.bind, x=self.x, first=self.first, source=self.source)

    @classmethod
    def read(cls, path: Path) -> Worn:
        d = load(path)
        return cls(Net(d["p"], d["n"], d["uv"], d["tri"]), d["w"], d["bind"], d["x"], d["first"], d["source"])


def _welded(name: str) -> Welded:
    net = part(name)
    return weld(net.p, net.tri)


def _worn(name: str, bind: np.ndarray, x: np.ndarray, w: np.ndarray) -> Worn:
    net, places = part(name), _welded(name)
    return Worn(Net(bind[places.source], turned_normals(places.p, bind, places, net.n), net.uv, net.tri), w, bind, x, places.first, places.source)


def cloth(name: str) -> Cloth:
    """The garment as the solver sees it, in the shape it was modelled in."""
    g, net, places = GARMENT[name], part(name), _welded(name)
    c = Cloth(places.p, places.tri, weights(name, net.p)[places.first], g.fabric, g.tied(places.p))
    if name in TOPS:
        c.trunk = np.abs(places.p[:, 0]) < 0.262
        c.sleeves = {side: np.flatnonzero(places.p[:, 0] * sign > 0.30) for side, sign in zip(SIDES, (1, -1))} if name == "tshirt" else None
    return c


def fall_of_step27(name: str) -> None:
    """The garment with the fall it has in step 27, bound to the new skeleton, without any solver."""
    c, m = cloth(name), pose("idle").skinning()
    x = _welded(name).mean(spots(name, part(name), POSES[{"hoodie": "idle_hoodie", "jacket": "idle_jacket"}.get(name, "idle")]))
    _worn(name, c.unposed(x, m), x, c.w).write(FOLDER / "step27" / f"{name}.npz")


def lifted(m: np.ndarray, side: str) -> float:
    """How far an upper arm is lifted off the hanging one, in degrees, as the chest sees it."""
    upper = m[bone(f"upperarm{side}")][:3, :3] @ (JOINTS[f"lowerarm{side}"] - JOINTS[f"upperarm{side}"])
    way = m[bone("spine_03")][:3, :3].T @ upper
    return float(np.degrees(np.arccos(np.clip(-way[1] / np.linalg.norm(way), -1, 1))))


def hanging_cloth(name: str) -> Cloth:
    """A top that strives for the shape of step 27 with a hanging arm, for the modelled one with a level arm, and for a mixture in between; each side by its own arm."""
    c = cloth(name)
    if name in TOPS:
        worn, idle = Worn.read(FOLDER / "step27" / f"{name}.npz"), pose("idle").skinning()
        rest = [lifted(idle, side) for side in SIDES]
        left = soft_step((c.shape[c.springs, 0].mean(1) + 0.06) / 0.12)

        def share(m: np.ndarray) -> np.ndarray:
            both = [float(np.clip((lifted(m, side) - r) / (90 - r), 0, 1)) for side, r in zip(SIDES, rest)]
            return left * both[0] + (1 - left) * both[1]

        c.mixed_lengths(worn.x, share)
        c.bind = worn.bind
    return c


def body_under(name: str, seated: bool = False) -> Body:
    """What the garment lies on: skin, neck and hips, or shoes and lower legs."""
    skin = weld(body().p, body().tri)
    p = _slim_arms(skin.p, GARMENT[name].slim)
    w = weights("body", p)
    if name == "trousers":
        layers = [Layer(p, skin.tri, w, p[:, 1] < 0.80)]
        for side, net in zip(SIDES, (part("shoes"), part("shoes").mirrored())):
            shoe = weld(net.p, net.tri)
            layers.append(Layer(shoe.p, shoe.tri, weights(f"shoe{side}", shoe.p)))
        return Body(layers)
    head = weld(part("head").p, part("head").tri)
    layers = [Layer(p, skin.tri, w), Layer(head.p, head.tri, weights("head", head.p), head.p[:, 1] < 1.66)]
    if seated:
        return Body(layers)
    legs, hips = part("trousers").p, (p[:, 1] > 0.68) & (p[:, 1] < 1.32) & (np.abs(p[:, 0]) < 0.24)
    upper = legs[:, 1] > 0.66
    return Body(layers, Hull(np.concatenate([p[hips], legs[upper]]), np.concatenate([w[hips], weights("trousers", legs)[upper]])))


def _slim_arms(p: np.ndarray, slim: float) -> np.ndarray:
    a = np.abs(p[:, 0])
    share = soft_step((a - 0.24) / 0.06) * (1 - soft_step((a - 0.68) / 0.05))
    middle = np.stack(arm_line(a), 1)
    return np.column_stack([p[:, 0], middle + (p[:, 1:] - middle) * (1 - (1 - slim) * share)[:, None]])


def rest(name: str, pictures: int = 50, settling: int = 70) -> None:
    """From how he stands in step 27 into the middle pose of the clip `idle`; that shape is the one the bones carry from now on."""
    middle = clips.read("idle", "clear")
    s = skeleton()
    turns, hip = middle.mean()
    if name == "trousers":
        c = cloth(name)
        _worn(name, c.shape, c.carried(s.skinning(s.world(turns, hip))), c.w).write(FOLDER / "rest" / f"{name}.npz")
        return
    c, under, start = hanging_cloth(name), body_under(name), pose("idle")
    m = before = start.skinning()
    c.put(c.carried(m))
    for i in range(pictures + settling):
        share = float(soft_step(min(1, (i + 1) / pictures)))
        m = s.skinning(s.world(between(start.turns, turns, share), start.hip + (hip - start.hip) * share))
        under.pose(m)
        c.step(under, m, before, damping=0.97 if i < pictures + settling * 0.5 else 0.88, gravity=GARMENT[name].gravity)
        before = m
    arm = c.w[:, [bone(f"{n}arm{side}") for n in ("upper", "lower") for side in SIDES]].sum(1)
    # the hem moves like the trousers under it; the two are compared where the bones have carried neither
    top, height = (1.05, 0.05) if name == "jacket" else (1.06, 0.08)
    w = with_trousers(c.unposed(c.x, m), c.w, top, height, 1 - soft_step((arm - 0.12) / 0.25))
    w /= w.sum(1, keepdims=True)
    _worn(name, c.unposed(c.x, m, w), c.x, w).write(FOLDER / "rest" / f"{name}.npz")


@cache
def worn(name: str) -> Worn:
    return Worn.read(FOLDER / "rest" / f"{name}.npz")


def moving_cloth(name: str) -> Cloth:
    """The garment in the shape and with the weights of `rest`."""
    c = hanging_cloth(name)
    c.bind, c.w = worn(name).bind, worn(name).w.astype(np.float32)
    return c


def moves_file(name: str, clip: str) -> Path:
    return FOLDER / "moves" / f"{name}_{clip}.npz"


def stage_for(name: str) -> str:
    """The trousers are solved first; then the arms are kept off them, and the tops follow those arms."""
    return "recorded" if name == "trousers" else "clear"


class _Trousers:
    """The solved trousers of a clip: what a top lies on while he sits."""

    def __init__(self, clip: str) -> None:
        d = load(moves_file("trousers", clip))
        w = worn("trousers")
        self.tri, self.w, self.times = _welded("trousers").tri, w.w.astype(np.float32), d["times"]
        self.shapes = w.bind + d["ways"].astype(np.float32)

    def at(self, t: float, m: np.ndarray) -> np.ndarray:
        i = int(np.clip(np.searchsorted(self.times, t) - 1, 0, len(self.times) - 2))
        share = float(np.clip((t - self.times[i]) / (self.times[i + 1] - self.times[i]), 0, 1))
        return skinned(self.shapes[i] * (1 - share) + self.shapes[i + 1] * share, self.w, m)[0]


def _floor(clip: clips.Clip) -> Callable[[np.ndarray], Callable[[np.ndarray], np.ndarray]]:
    """How low a corner may go: the floor, a seat, or on stairs the sole of the foot on its side."""
    if "tread" in clip.notes:
        soles = []
        for side, net in zip(SIDES, (part("shoes"), part("shoes").mirrored())):
            low = net.p[:, 1] < FLOOR + 0.06
            soles.append((net.p[low], weights(f"shoe{side}", net.p)[low]))

        def on_stairs(m: np.ndarray) -> Callable[[np.ndarray], np.ndarray]:
            left, right = (skinned(p, w, m)[0][:, 1].min() + 0.004 for p, w in soles)
            return lambda x: np.where(x[:, 1] > 0.62, -9, np.where(x[:, 0] > 0, left, right))

        return on_stairs
    if "seat" in clip.notes:
        seat = clip.notes["seat"] / SCALE + FLOOR + 0.002
        return lambda m: lambda x: np.where((x[:, 2] < -0.20) & (x[:, 2] > -0.64), seat, FLOOR + 0.004)
    return lambda m: lambda x: FLOOR + 0.004


def _pushed(clip: clips.Clip, count: int, dt: float, carry: float) -> Callable[[int], tuple[np.ndarray, Callable | None]]:
    """The air against him and, in a clip that happens once, the push the cloth feels when he speeds up or turns, both seen from him."""
    if clip.loop:
        return lambda i: (-clip.velocity, None)

    def slope(v: np.ndarray) -> np.ndarray:
        return gaussian_filter1d(np.gradient(v, dt, axis=0), 3, axis=0)

    lead = PICTURES
    times = np.arange(-lead, count + lead + 1) * dt
    way = np.stack([np.interp(times, clip.times, clip.way[:, k]) for k in range(3)], 1)
    heading = np.interp(times, clip.times, clip.heading)
    speed = slope(way)
    push, spin = slope(speed), slope(heading)
    faster = slope(spin)

    def at(i: int) -> tuple[np.ndarray, Callable]:
        j = min(max(i, -lead), count) + lead
        c, s = np.cos(-heading[j]), np.sin(-heading[j])
        seen = np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
        straight, a, w = -(seen @ push[j]) * (1 - carry), faster[j], spin[j]
        return -(seen @ speed[j]), lambda x: straight + (1 - carry) * np.column_stack([-a * x[:, 2] + w * w * x[:, 0], 0 * x[:, 0], a * x[:, 0] + w * w * x[:, 2]])

    return at


def solve(name: str, clip_name: str) -> None:
    """The garment over a whole clip: what its places do beyond the bones, KEPT pictures a second."""
    g, clip = GARMENT[name], clips.read(clip_name, stage_for(name))
    c, top = moving_cloth(name), name in TOPS
    seated = top and clip_name in SITTING
    under, legs = body_under(name, seated), _Trousers(clip_name) if seated else None
    count = round(clip.seconds * PICTURES)
    c.dt = clip.seconds / count
    short = clip.loop and clip.seconds < 2.5  # a short loop runs until it repeats itself, a long one is blended over at its end
    lead = max(2, int(np.ceil(3.2 / clip.seconds))) * count if short else PICTURES
    more = (count if short else int(0.6 * PICTURES)) if clip.loop else 0
    floor, pushed = _floor(clip), _pushed(clip, count, c.dt, g.carry)

    def time(i: int) -> float:
        return ((i % count) if clip.loop else min(max(i, 0), count)) / count * clip.seconds

    before = clip.skinning(time(-lead))
    c.put(c.carried(before))
    ways = []
    for i in range(-lead + 1, count + more + 1):
        t = time(i)
        m = clip.skinning(t)
        under.pose(m)
        if legs:
            under.add(legs.at(t, m), legs.tri)
        wind, force = pushed(i)
        damping = 0.97 if i > -lead + PICTURES // 2 or short else 0.90
        c.step(under, m, before, carry=g.carry, damping=damping, gravity=g.gravity, wind=wind if top else None, floor=floor(m) if seated or not top else None, force=force)
        before = m
        if i >= 0:
            ways.append(c.unposed(c.x, m).astype(np.float32))
    ways = np.array(ways)
    out = ways[: count + 1].copy()
    if clip.loop:
        share = (np.arange(more) / more)[:, None, None]
        out[:more] = ways[count : count + more] * (1 - share) + ways[:more] * share
        out[count] = out[0]
    kept = np.linspace(0, count, max(8, int(np.ceil(clip.seconds * KEPT))) + 1)
    i = np.floor(kept).astype(int).clip(0, count - 1)
    share = (kept - i)[:, None, None]
    ways = evened(c.shape, out[i] * (1 - share) + out[i + 1] * share - c.bind, g.even, 48)
    save(moves_file(name, clip_name), ways=ways.astype(np.float16), times=kept / count * clip.seconds)


def out_of_date(name: str, clip: str) -> bool:
    sources = [clips.path(clip, stage_for(name)), FOLDER / "rest" / f"{name}.npz"]
    if name in TOPS and clip in SITTING:
        sources.append(moves_file("trousers", clip))
    return older(moves_file(name, clip), *sources)


def on_its_own_side(clip: clips.Clip, times: np.ndarray, ways: np.ndarray, gap: float = 0.004) -> np.ndarray:
    """The trouser legs know nothing of each other in the solver: every corner of a leg stays on its own side of the middle between the two."""
    w = worn("trousers")
    shape = _welded("trousers").p
    low, left = (1 - soft_step((shape[:, 1] - 0.70) / 0.06))[:, None], shape[:, 0] > 0
    out = ways.copy()

    def from_leg(x: np.ndarray, line: list[np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
        """How far points are from the bones of a leg, and the way out."""
        far, way = np.full(len(x), 9.0), np.zeros_like(x)
        for a, b in zip(line, line[1:]):
            along = b - a
            to = x - a - np.clip((x - a) @ along / (along @ along), 0, 1)[:, None] * along
            length = np.linalg.norm(to, axis=1)
            nearer = length < far
            far, way = np.where(nearer, length, far), np.where(nearer[:, None], to / (length[:, None] + 1e-9), way)
        return far, way

    for i, t in enumerate(times):
        m = clip.skinning(t)
        x, turn = skinned(w.bind + ways[i], w.w.astype(np.float32), m)
        lines = [[joint(n + side, m) for n in ("thigh", "calf", "foot")] for side in SIDES]
        for _ in range(4):
            (to_left, off_left), (to_right, off_right) = (from_leg(x, line) for line in lines)
            over = np.where(left, to_left - to_right, to_right - to_left) + gap
            way = np.where(left[:, None], off_left - off_right, off_right - off_left)
            x = x - np.where((over > 0)[:, None], low * (over / np.maximum((way**2).sum(1), 0.3))[:, None] * way, 0)
        out[i] = (np.linalg.inv(turn[:, :3, :3]) @ (x - turn[:, :3, 3])[:, :, None])[:, :, 0] - w.bind
    return out


def _legs_apart(job: tuple[str, np.ndarray, np.ndarray]) -> np.ndarray:
    """How far the corners of packed trouser legs have to go back to their own side."""
    clip, times, ways = job
    return on_its_own_side(clips.read(clip, "recorded"), times, ways) - ways


@cache
def _arms_in_sleeves() -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    arm = bare_arms()
    net = weld(arm.p, arm.tri)
    near = (np.abs(net.p[:, 0]) > 0.30) & (np.abs(net.p[:, 0]) < 0.70)
    return thinner(net.p, SLEEVES["arms"]), net.tri, weights("body", net.p), near


def _out_of_the_arm(job: tuple[str, np.ndarray, np.ndarray, np.ndarray], gap: float = 0.004) -> np.ndarray:
    """How far the corners of the short sleeves that ended up in the arm have to go, in the space of the shapes."""
    clip_name, times, ways, which = job
    p, tri, w, near = _arms_in_sleeves()
    clip, garment = clips.read(clip_name, "clear"), worn("tshirt")
    out = np.zeros_like(ways)
    for i, t in enumerate(times):
        m = clip.skinning(t)
        arm, _ = skinned(p, w, m)
        n, arm = normals(arm, tri)[near], arm[near]
        x, turn = skinned(garment.bind[which] + ways[i], garment.w[which].astype(np.float32), m)
        away, four = cKDTree(arm).query(x, k=4)
        height = ((x[:, None] - arm[four]) * n[four]).sum(2).mean(1)
        under = (height < gap) & (away[:, 0] < 0.07)
        if under.any():
            way = unit(n[four[under]].mean(1)) * (gap - height[under])[:, None]
            out[i, under] = (np.linalg.inv(turn[under, :3, :3]) @ way[:, :, None])[:, :, 0]
    return out


def pack(name: str) -> None:
    """All clips of a garment as a few shapes and their strengths."""
    g, places, w = GARMENT[name], _welded(name), worn(name)
    names = [n for n in clips.names(stage_for(name)) if moves_file(name, n).exists()]
    times, pictures = {}, []
    for n in names:
        d = load(moves_file(name, n))
        ways = d["ways"].astype(np.float32)
        if name == "trousers":
            ways = on_its_own_side(clips.read(n, "recorded"), d["times"], ways).astype(np.float32)
        times[n] = d["times"]
        pictures.append(evened(places.p, ways, np.sqrt(max(g.smooth**2 - g.even**2, 1e-8))))
    lengths = [len(p) for p in pictures]
    starts = dict(zip(names, np.cumsum([0, *lengths])))
    weight = np.concatenate([np.full(n, HEAVY.get(name_, 1.0) / n) for name_, n in zip(names, lengths)])
    pictures = np.concatenate(pictures)
    pieces = [(n, slice(starts[n] + i, starts[n] + min(i + 40, len(t))), t[i : i + 40]) for n, t in times.items() for i in range(0, len(t), 40)]
    if name in ("tshirt", "trousers"):  # a few shapes cannot follow everything: a sleeve would lie in the arm, one trouser leg in the other
        with Pool(4) as pool:

            def missing(now: np.ndarray) -> np.ndarray:
                out = np.zeros_like(pictures)
                if name == "tshirt":
                    which = np.flatnonzero(np.abs(places.p[:, 0]) > 0.27)
                    found = pool.map(_out_of_the_arm, [(n, t, now[cut][:, which].astype(np.float32), which) for n, cut, t in pieces], chunksize=1)
                else:
                    which = np.arange(len(places.p))
                    found = pool.map(_legs_apart, [(n, t, now[cut].astype(np.float32)) for n, cut, t in pieces], chunksize=1)
                way = np.concatenate(found)
                if np.linalg.norm(way, axis=2).max() > 0.005:  # what is only near is no fault
                    out[:, which] = evened(places.p[which], way * 1.3, 0.012)
                return out

            shapes = packed_and_pushed(pictures, g.shapes, weight, missing)
    else:
        shapes = packed(pictures, g.shapes, weight)
    save(shapes_file(name), ways=shapes.ways, turns=_turned(name, places, w, pictures, shapes, weight), names=np.array(names), **{
        f"{kind}_{n}": v for n, t in times.items() for kind, v in (("times", t), ("strengths", shapes.strengths[starts[n] : starts[n] + len(t)].astype(np.float32)))
    })  # fmt: skip


def _turned(name: str, places: Welded, w: Worn, pictures: np.ndarray, shapes: Shapes, weight: np.ndarray) -> np.ndarray:
    """How the directions of the surface change with the shapes, taken from the cloth round a corner and not from one sliver of a triangle."""
    around = _faces_alike(name, places, w.bind)
    own = part(name).n
    turns = np.empty((len(pictures), *w.net.n.shape), np.float32)
    for i, ways in enumerate(pictures):
        change = turned_normals(places.p, w.bind + ways, places, own) - w.net.n
        turns[i] = (around @ places.mean(change))[places.source]
    return along(shapes, turns, weight)


def _faces_alike(name: str, places: Welded, bind: np.ndarray, reach: float = 0.010) -> csr_matrix:
    """Shares of the places near by that face the same way, without those whose own direction is worthless."""
    poor, laid_back, even = poor_corners(name)
    n = normals(bind, places.tri)
    towards = n.copy()
    towards[laid_back] = unit(even @ n)
    away, near = cKDTree(places.p).query(places.p, k=40, distance_upper_bound=0.028)
    there = np.isfinite(away)
    near = np.where(there, near, 0)
    share = np.where(there, np.exp(-((away / reach) ** 2)), 0) * np.clip((n[near] * towards[:, None]).sum(2) - 0.2, 0, 1) * ~poor[near]
    alone = share.sum(1) < 1e-4
    share[alone] = 0
    share[alone, 0] = 1
    share /= share.sum(1, keepdims=True)
    return csr_matrix((share.ravel(), (np.repeat(np.arange(len(near)), near.shape[1]), near.ravel())), (len(near),) * 2)


def shapes_file(name: str) -> Path:
    return FOLDER / "shapes" / f"{name}.npz"


def strengths(name: str, clip: str) -> tuple[np.ndarray, np.ndarray]:
    """Times and the strength of every shape of a garment (or of the chains) in a clip."""
    with np.load(shapes_file(name)) as d:
        return d[f"times_{clip}"], d[f"strengths_{clip}"]
