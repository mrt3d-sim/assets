import unittest

import numpy as np

from oc01.shapes import along, evened, packed, packed_and_pushed

RNG = np.random.default_rng(5)


def waves(pictures: int = 40, corners: int = 120, shapes: int = 3) -> np.ndarray:
    ways = RNG.normal(size=(shapes, corners, 3)) * 0.01
    t = np.linspace(0, 2 * np.pi, pictures)
    return np.tensordot(np.stack([np.sin(t * (k + 1)) for k in range(shapes)], 1), ways, axes=(1, 0))


class TestShapes(unittest.TestCase):
    def test_as_many_shapes_as_there_are_ways_give_every_picture_back(self):
        x = waves()
        s = packed(x, 8)
        self.assertEqual(len(s.ways), 3)
        self.assertLess(s.off(x).max(), 1e-6)
        self.assertLessEqual(np.abs(s.strengths).max(), 1 + 1e-9)

    def test_fewer_shapes_keep_the_heavy_pictures(self):
        x = np.concatenate([waves(shapes=1), waves(shapes=1)])
        weight = np.repeat([1.0, 100.0], 40)
        off = packed(x, 1, weight).off(x).mean(1)
        self.assertLess(off[40:].mean(), off[:40].mean() / 5)

    def test_cloth_that_lies_in_something_is_packed_again_until_it_is_out(self):
        x = np.zeros((20, 30, 3))
        x[:, :, 1] = -0.01 * np.linspace(0, 1, 20)[:, None]

        def missing(y: np.ndarray) -> np.ndarray:
            more = np.zeros_like(y)
            more[:, :, 1] = np.maximum(-0.004 - y[:, :, 1], 0) * (y[:, :, 1] < -0.0045)
            return more

        self.assertLess(packed(x, 2).pictures()[:, :, 1].min(), -0.009)
        out = packed_and_pushed(x, 2, np.ones(20), missing, 30).pictures()
        self.assertGreater(out[:, :, 1].min(), -0.006)

    def test_directions_go_with_the_same_strengths(self):
        x = waves()
        s = packed(x, 3)
        turns = np.tensordot(s.strengths, RNG.normal(size=(3, 120, 3)), axes=(1, 0))
        np.testing.assert_allclose(np.tensordot(s.strengths, along(s, turns, np.ones(40)), axes=(1, 0)), turns, atol=1e-5)

    def test_evening_takes_the_single_corner_back_and_leaves_the_whole(self):
        side = np.linspace(0, 0.1, 21)
        p = np.stack(np.meshgrid(side, side, [0.0]), -1).reshape(-1, 3)
        whole = np.full((1, len(p), 3), 0.01)
        np.testing.assert_allclose(evened(p, whole, 0.01), whole, rtol=1e-5)
        spike = np.zeros((1, len(p), 3))
        spike[0, 220, 1] = 0.01
        self.assertLess(evened(p, spike, 0.01).max(), 0.001)


if __name__ == "__main__":
    unittest.main()
