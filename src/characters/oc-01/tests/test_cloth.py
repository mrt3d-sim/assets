import unittest

import numpy as np

from oc01.cloth import Cloth, Fabric
from oc01.colliders import Body, Hull, Layer, beside_arms, forearms
from oc01.skeleton import JOINTS

from shapes_for_tests import at_rest, ball, held_by, sheet

STILL = at_rest()


def dropped(fabric: Fabric, pictures: int = 90, floor: float | None = None, tied=None) -> tuple[Cloth, Body]:
    """A cloth of 60 cm over a ball of 30 cm."""
    b, faces = ball(0.15, (0, 1, 0))
    body = Body([Layer(b, faces, held_by("pelvis", len(b)))])
    body.pose(STILL)
    p, tri = sheet(0.6, 31, 1.17)
    cloth = Cloth(p, tri, held_by("pelvis", len(p)), fabric, None if tied is None else tied(p))
    for _ in range(pictures):
        cloth.step(body, STILL, STILL, floor=None if floor is None else lambda x: floor)
    return cloth, body


class TestCloth(unittest.TestCase):
    def test_it_hangs_over_the_ball_and_not_in_it(self):
        cloth, _ = dropped(Fabric())
        self.assertGreater(np.linalg.norm(cloth.x - (0, 1, 0), axis=1).min(), 0.15)
        self.assertLess(cloth.x[:, 1].min(), 1.0)
        self.assertGreater(cloth.x[:, 1].max(), 1.15)

    def test_its_threads_hardly_get_longer(self):
        cloth, _ = dropped(Fabric())
        middle, longest = cloth.stretch()
        self.assertLess(abs(middle - 1), 0.02)
        self.assertLess(longest, 1.15)

    def test_the_floor_holds_it(self):
        cloth, _ = dropped(Fabric(), floor=0.95)
        self.assertGreaterEqual(cloth.x[:, 1].min(), 0.95)

    def test_a_firm_collar_stays_where_the_bones_carry_it(self):
        cloth, _ = dropped(Fabric(), tied=lambda p: (np.abs(p[:, 0]) > 0.29) * 1.0)
        held = np.abs(cloth.shape[:, 0]) > 0.29
        self.assertLess(np.linalg.norm(cloth.x - cloth.shape, axis=1)[held].max(), 0.005)

    def test_it_goes_along_with_the_bones(self):
        cloth, body = dropped(Fabric(), 30)
        away = STILL.copy()
        away[:, 0, 3] = 0.4
        before = cloth.x.copy()
        body.pose(away)
        cloth.step(body, away, STILL, carry=1.0)
        self.assertAlmostEqual(np.median(cloth.x[:, 0] - before[:, 0]), 0.4, places=2)
        np.testing.assert_allclose(cloth.unposed(cloth.x, away)[:, 0], cloth.x[:, 0] - 0.4, atol=1e-9)


class TestColliders(unittest.TestCase):
    def test_a_forearm_keeps_the_cloth_of_the_trunk_on_the_trunks_side(self):
        rod = forearms(STILL)[0]
        through = (rod.start + rod.end)[None] / 2 + np.array([[0.0, 0, 0], [0, 0, 0.01]])
        out = beside_arms(through.copy(), STILL, [rod], np.array([0, 1]), None, 0.01)
        along = (rod.end - rod.start) / np.linalg.norm(rod.end - rod.start)
        off = out - rod.start - ((out - rod.start) @ along)[:, None] * along
        self.assertGreater(np.linalg.norm(off, axis=1).min(), 0.045)
        self.assertLess(out[:, 1].max(), through[:, 1].min())

    def test_the_hull_pushes_out_of_the_thighs_and_no_further(self):
        x, y, z = JOINTS["pelvis"] + (0, -0.1, 0.03)
        thighs = np.concatenate([ball(0.08, (side, y, z))[0] for side in (-0.1, 0.1)])
        hull = Hull(thighs, held_by("pelvis", len(thighs)))
        hull.pose(STILL)
        places = np.array([[x + 0.1, y, z], [x + 0.1, y, z], [x + 0.3, y, z]])
        out = hull.push(places.copy(), 0.005, np.array([True, False, True]))
        self.assertAlmostEqual(out[0, 0], 0.185, places=2)
        np.testing.assert_allclose(out[1:], places[1:])


if __name__ == "__main__":
    unittest.main()
