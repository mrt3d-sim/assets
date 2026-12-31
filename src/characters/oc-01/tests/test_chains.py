import unittest

import numpy as np
from scipy.sparse import identity
from shapes_for_tests import at_rest, held_by, sheet

from oc01.chain_moves import MOST, OUT, _Laying, _thinned, lifted
from oc01.chains import BIG, goes_with, pill
from oc01.nets import edges, face_ways
from oc01.turns import about


class Plate(unittest.TestCase):
    def test_a_pill_of_50_by_15_mm_that_looks_outwards(self):
        p, tri = pill()
        np.testing.assert_allclose(np.ptp(p, axis=0)[:2], (0.0498, 0.0150), atol=1e-6)
        self.assertTrue((edges(tri).faces <= 2).all())
        self.assertGreater(face_ways(p, tri)[:, 2].sum(), 0)


class GoesWith(unittest.TestCase):
    def setUp(self):
        self.cloth, _ = sheet(0.4, 40, 0.0)
        self.p = np.random.default_rng(1).uniform(-0.05, 0.05, (30, 3)) * (1, 0.1, 1)

    def test_a_cloth_that_shifts_takes_everything_along(self):
        ways = np.tile([0.01, 0.02, -0.03], (1, len(self.cloth), 1))
        np.testing.assert_allclose(goes_with(self.p, self.cloth, ways, [])[0], np.tile([0.01, 0.02, -0.03], (30, 1)), atol=1e-9)

    def test_a_stiff_piece_only_shifts_and_turns(self):
        ways = (self.cloth @ about((0, 1, 0), 0.5).T - self.cloth + 0.002 * np.sin(self.cloth[:, :1] * 90))[None]
        piece = np.arange(10)
        way = goes_with(self.p, self.cloth, ways, [piece])[0]
        before = np.linalg.norm(self.p[piece][:, None] - self.p[piece][None], axis=2)
        after = np.linalg.norm((self.p + way)[piece][:, None] - (self.p + way)[piece][None], axis=2)
        np.testing.assert_allclose(after, before, atol=1e-5)


class Lifted(unittest.TestCase):
    def test_links_in_the_cloth_come_out_and_the_others_stay(self):
        cloth, tri = sheet(0.4, 30, 0.0)
        x = np.linspace(-0.1, 0.1, 12)
        height = np.where(np.abs(x) < 0.03, -0.004, 0.02)
        p = np.column_stack([x, height, np.zeros(12)])
        kind = np.full(12, BIG)
        one = identity(12, format="csr")
        laying = _Laying(p, held_by("spine_03", 12), kind, one, one, one, None, np.zeros((12, 3)), np.zeros((0, 12, 3)), np.arange(len(cloth)), cloth, held_by("spine_03", len(cloth)), tri, tri[:0])
        way, _ = lifted(laying, at_rest(), cloth, np.zeros_like(p))
        self.assertGreater((p + way)[height < 0, 1].min(), OUT[BIG] - 3e-4)
        np.testing.assert_allclose(way[height > 0], 0, atol=1e-12)
        self.assertLessEqual(np.linalg.norm(way, axis=1).max(), MOST)

    def test_points_along_a_chain_keep_their_distance(self):
        p = np.column_stack([np.linspace(0, 0.1, 200), np.zeros((200, 2))])
        kept = p[_thinned(p, 0.005)]
        self.assertGreater(np.diff(kept[:, 0]).min(), 0.005)


if __name__ == "__main__":
    unittest.main()
