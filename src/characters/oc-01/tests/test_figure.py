import unittest

import numpy as np
from shapes_for_tests import ball, held_by, sheet

from oc01.arms import SLEEVES, thinner
from oc01.figure import Piece
from oc01.head import MIDDLE, all_round, beyond_hair, cut_and_laid, in_disc, out_of_disc, seen_from_outside, smooth_skin
from oc01.nets import Net, areas, normals
from oc01.parts import arm_line


def flat_net(count: int = 30, height: float = 0.0) -> Net:
    p, tri = sheet(0.4, count, height)
    return Net(p, normals(p, tri), p[:, [0, 2]] / 0.4 + 0.5, tri)


class PieceOfTheFigure(unittest.TestCase):
    def setUp(self):
        self.net = flat_net()
        way = self.net.p * 0.1
        self.piece = Piece("shirt", self.net, held_by("spine_03", len(self.net.p)) * self.net.p[:, :1], "shirt", {"cloth.0": (way, way * 2)}, plate=self.net.p[:, 0] > 0.15)

    def test_everything_of_a_corner_stays_with_it(self):
        out = self.piece.with_triangles(self.net.tri[300:500])
        for values, before in ((out.w.sum(1), out.net.p[:, 0]), (out.shapes["cloth.0"][0], out.net.p * 0.1), (out.shapes["cloth.0"][1], out.net.p * 0.2), (out.plate, out.net.p[:, 0] > 0.15)):
            np.testing.assert_array_equal(values, before)

    def test_the_plate_keeps_some_triangles_of_its_own(self):
        out = self.piece.lighter(300, plate=60)
        own = out.plate[out.net.tri].all(1).sum()
        self.assertLessEqual(len(out.net.tri), 300)
        self.assertGreater(own, 20)
        self.assertIs(self.piece.lighter(10_000), self.piece)


class Sleeves(unittest.TestCase):
    def test_thinner_inside_and_his_own_outside(self):
        sleeve = SLEEVES["arms"]
        x = np.array([0.36, 0.60, -0.36])
        middle = np.stack(arm_line(x), 1)
        p = np.column_stack([x, middle + [0.0, 0.04]])
        far = np.linalg.norm(thinner(p, sleeve)[:, 1:] - middle, axis=1)
        np.testing.assert_allclose(far, [0.04 * sleeve.share, 0.04, 0.04 * sleeve.share], atol=1e-12)


class Head(unittest.TestCase):
    def test_a_place_in_the_disc_stands_for_one_direction(self):
        way = all_round(300, -0.2)
        np.testing.assert_allclose(out_of_disc(in_disc(MIDDLE + way * 0.1)), way, atol=1e-6)

    def test_forehead_is_skin_and_crown_is_hair(self):
        self.assertGreater(beyond_hair(MIDDLE + [[0, -0.02, 0.1]])[0], 0)
        self.assertLess(beyond_hair(MIDDLE + [[0, 0.1, 0]])[0], 0)

    def test_what_lies_inside_is_not_seen(self):
        p, tri = ball(0.1, (0, 0, 0))
        inner, more = ball(0.05, (0, 0, 0), 12, 16)
        seen = seen_from_outside(np.concatenate([p, inner]), np.concatenate([tri, more + len(p)]), flat_net(3, -1.0))
        lit = areas(np.concatenate([p, inner]), np.concatenate([tri, more + len(p)])) > 0
        self.assertGreater(seen[: len(tri)][lit[: len(tri)]].min(), 0.2)
        self.assertEqual(seen[len(tri) :].max(), 0)

    def test_the_smooth_skin_of_a_ball_is_that_ball(self):
        p, tri = ball(0.1, tuple(MIDDLE))
        skin = smooth_skin(p, tri)
        np.testing.assert_allclose(np.linalg.norm(skin.p - MIDDLE, axis=1), 0.1, atol=2e-4)
        self.assertGreater(((skin.p - MIDDLE) * skin.n).sum(1).min(), 0.09)

    def test_pieces_of_a_picture_do_not_lie_on_each_other(self):
        p, tri = ball(1.0, (0, 0, 0), 20, 30)
        tri = tri[areas(p, tri) > 0]
        corner, faces, uv = cut_and_laid(p, tri, 256)
        self.assertEqual(len(faces), len(tri))
        self.assertTrue((corner[faces] == tri).all())
        self.assertTrue(((uv >= 0) & (uv <= 1)).all())
        flat = np.column_stack([uv, np.zeros(len(uv))])
        self.assertLess(areas(flat, faces).sum(), 1)
        self.assertGreater(areas(flat, faces).sum(), 0.4)


if __name__ == "__main__":
    unittest.main()
