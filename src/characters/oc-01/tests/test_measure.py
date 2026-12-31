import unittest

import numpy as np
import trimesh

from oc01.measure import cast, first_hit, inside, nearest_on

from shapes_for_tests import ball, sheet

RNG = np.random.default_rng(4)


class TestMeasure(unittest.TestCase):
    def test_the_nearest_place_on_a_ball_is_on_the_way_to_its_middle(self):
        p, tri = ball(1, (0, 0, 0))
        x = RNG.normal(size=(200, 3)) * 2
        spot = nearest_on(p, tri, x)
        np.testing.assert_allclose(np.linalg.norm(spot.place - x, axis=1), np.abs(np.linalg.norm(x, axis=1) - 1), atol=0.012)
        np.testing.assert_allclose((p[tri[spot.triangle]] * spot.shares[:, :, None]).sum(1), spot.place, atol=1e-12)

    def test_beside_a_sheet_the_nearest_place_is_on_its_rim(self):
        p, tri = sheet(1, 5, 0)
        spot = nearest_on(p, tri, np.array([[0.9, 0.3, 0.1], [0.9, 0, 0.9]]))
        np.testing.assert_allclose(spot.place, [[0.5, 0, 0.1], [0.5, 0, 0.5]], atol=1e-12)

    def test_what_lies_in_a_ball_and_what_does_not(self):
        p, tri = ball(1, (0, 0, 0))
        x = RNG.normal(size=(300, 3)) * 0.8
        far = np.linalg.norm(x, axis=1)
        clear = np.abs(far - 1) > 0.02
        np.testing.assert_array_equal(inside(trimesh.Trimesh(p, tri, process=False), x)[clear], (far < 1)[clear])

    def test_rays_meet_the_first_thing_on_their_way(self):
        p, tri = sheet(1, 5, 0)
        start = np.array([[0.1, 1, 0.1], [2, 1, 0]])
        down = np.tile([0, -1.0, 0], (2, 1))
        np.testing.assert_allclose(first_hit(trimesh.Trimesh(p, tri, process=False), start, down), [1, np.inf])
        np.testing.assert_allclose(cast(start, down, p[tri], -5, 5), [1, np.inf])
        np.testing.assert_allclose(cast(start, -down, p[tri], -5, 5), [-1, np.inf])


if __name__ == "__main__":
    unittest.main()
