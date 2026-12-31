import unittest

import numpy as np

from oc01 import clip, turns
from oc01.skeleton import JOINTS, skeleton
from oc01.swing import WIDEST, Chest, Hanging, chain_weights, swing

CHEST = JOINTS["spine_03"] + (0, 0.05, 0.12)


def hanging() -> Hanging:
    """A chain on a chest that is a little round."""
    side = np.linspace(-0.08, 0.08, 15)
    x, y = (v.ravel() for v in np.meshgrid(side, side * 1.5))
    chest = Chest(np.column_stack([CHEST[0] + x, CHEST[1] + y, CHEST[2] - 2 * x**2 - y**2]))

    def on(x: float, y: float) -> np.ndarray:
        return np.array([CHEST[0] + x, CHEST[1] + y, CHEST[2] - 2 * x**2 - y**2 + 0.006])

    return Hanging(on(0, 0.08), on(0, -0.02), on(0, -0.05), chest)


def moved(sideways: float, times: int, seconds: float = 1.0, loop: bool = True) -> clip.Clip:
    """He stands, and the whole of him goes to and fro."""
    t = np.linspace(0, seconds, 61)
    s = skeleton()
    hip = np.tile(JOINTS["pelvis"], (61, 1))
    hip[:, 0] += sideways * np.sin(2 * np.pi * times * t / seconds)
    return clip.Clip("moved", t, np.repeat(s.turns[None], 61, 0), hip, np.zeros(3), loop, np.zeros((61, 3)), np.zeros(61))


class TestSwing(unittest.TestCase):
    def test_on_a_chest_that_stands_still_nothing_swings(self):
        h = hanging()
        out = swing(moved(0, 1), h)
        self.assertLess(np.ptp(out.places, axis=0).max(), 5e-4)
        self.assertLess(np.linalg.norm(out.places[0] - [h.link, h.pendant], axis=1).max(), 0.004)

    def test_a_shaken_chain_swings_but_not_too_far(self):
        out = swing(moved(0.05, 2), hanging())
        side = np.abs(out.places[:, :, 0])
        self.assertGreater(side[:, 1].max(), 0.004)
        self.assertLess(side[:, 0].max(), WIDEST[0] + 1e-6)
        self.assertLess(side[:, 1].max(), sum(WIDEST) + 1e-6)

    def test_it_does_not_go_through_the_shirt(self):
        h = hanging()
        out = swing(moved(0.05, 2), h)
        for places in out.places:
            self.assertGreater(h.chest.over(places)[0].min(), 0.003)

    def test_a_loop_closes(self):
        out = swing(moved(0.05, 2), hanging())
        self.assertLess(turns.degrees(out.chain[0], out.chain[-1]), 1e-3)
        steps = np.linalg.norm(np.diff(np.concatenate([out.places[:-1], out.places[:2]]), axis=0), axis=2)
        self.assertLess(steps[-1].max(), steps[:-1].max() * 1.5)

    def test_every_corner_has_weights_that_make_one(self):
        h = hanging()
        s = skeleton()
        p = np.stack([h.collar + (0, 0.03, 0), h.link, h.pendant, h.link])
        w = np.zeros((4, len(s.names)))
        w[:, s.index["spine_03"]] = 1
        out = chain_weights(p, w, np.array([1, 1, 2, -1]), h)
        np.testing.assert_allclose(out.sum(1), 1)
        np.testing.assert_allclose(out[:, -2:], [[0, 0], [1, 0], [0, 1], [0, 0]], atol=1e-9)


class TestChest(unittest.TestCase):
    def test_height_and_way_over_a_plane(self):
        rng = np.random.default_rng(3)
        xy = rng.uniform(-0.1, 0.1, (200, 2))
        chest = Chest(np.column_stack([xy, 0.5 * xy[:, 0]]))
        n = np.array([-0.5, 0, 1]) / np.hypot(0.5, 1)
        height, way = chest.over(np.array([[0.02, 0.03, 0.01]]) + 0.005 * n)
        self.assertAlmostEqual(height[0], 0.005, places=6)
        np.testing.assert_allclose(way[0], n, atol=1e-6)


if __name__ == "__main__":
    unittest.main()
