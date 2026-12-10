"""Unit tests for kbtb.autorouter verifier and v1 Chain + RubberBandRealizer solver."""

import unittest

import shapely.geometry

from kbtb.autorouter import (
    Chain,
    Obstacle,
    RoutedSegment,
    RoutingProblem,
    RoutingResult,
    route_problem,
    verify_routing,
)


class AutorouterTest(unittest.TestCase):

    def _rect_board(self, w: float = 100.0, h: float = 60.0):
        return shapely.geometry.box(0.0, 0.0, w, h)

    def test_verifier_catches_obstacle_edge_spacing_and_disconnect(self):
        board = self._rect_board(60.0, 40.0)
        hole = shapely.geometry.Point(30.0, 20.0).buffer(2.0, quad_segs=8)
        obs = Obstacle("F.Cu", "", hole, "mounting_hole", hole.bounds)
        ch = Chain("n1", [(10.0, 20.0), (50.0, 20.0)], layer="F.Cu", width=0.5, spacing=0.3)
        problem = RoutingProblem(outline=board, obstacles=[obs], chains=[ch])

        # 1. Straight line through the mounting hole must fail verifier
        bad_res = RoutingResult(segments=[RoutedSegment("n1", (10.0, 20.0), (50.0, 20.0), 0.5, "F.Cu")])
        rep = verify_routing(problem, bad_res)
        self.assertFalse(rep.ok)
        self.assertTrue(any("mounting_hole" in v for v in rep.violations))

        # 2. Disconnected chain must fail verifier
        empty_res = RoutingResult()
        rep_disc = verify_routing(problem, empty_res)
        self.assertFalse(rep_disc.ok)
        self.assertTrue(any("disconnected" in v for v in rep_disc.violations))

        # 3. Trace violating board edge margin must fail verifier
        edge_res = RoutingResult(segments=[RoutedSegment("n1", (10.0, 0.3), (50.0, 0.3), 0.5, "F.Cu")])
        rep_edge = verify_routing(problem, edge_res)
        self.assertFalse(rep_edge.ok)
        self.assertTrue(any("edge clearance" in v for v in rep_edge.violations))

    def test_collinear_chain_stays_straight_no_arbitrary_curves(self):
        board = self._rect_board(100.0, 40.0)
        ch = Chain("col0", [(10.0, 20.0), (30.0, 20.0), (50.0, 20.0)], layer="B.Cu", width=0.55)
        problem = RoutingProblem(outline=board, obstacles=[], chains=[ch])
        res = route_problem(problem)
        rep = verify_routing(problem, res)
        self.assertTrue(rep.ok, rep.violations)
        self.assertEqual(rep.routed_hops, 2)
        self.assertEqual(len(res.arcs), 0)
        self.assertEqual(len(res.segments), 2)

    def test_staggered_chain_uses_180_biarcs_and_teardrops(self):
        board = self._rect_board(120.0, 60.0)
        ch = Chain(
            "row0",
            [(15.0, 25.0), (35.0, 20.0), (55.0, 24.0), (75.0, 32.0)],
            layer="F.Cu",
            width=0.55,
            through_pad_180=True,
            teardrops=True,
        )
        problem = RoutingProblem(outline=board, obstacles=[], chains=[ch])
        res = route_problem(problem)
        rep = verify_routing(problem, res)
        self.assertTrue(rep.ok, rep.violations)
        self.assertEqual(rep.routed_hops, 3)
        self.assertGreaterEqual(len(res.arcs), 4)
        self.assertEqual(len(res.polys), 4)  # 1 unioned teardrop per pad

    def test_strict_wrap_margin_and_concentric_multi_chain_wrapping(self):
        board = self._rect_board(100.0, 60.0)
        post = shapely.geometry.Point(50.0, 30.0).buffer(2.5, quad_segs=8)
        obs = Obstacle("F.Cu", "", post, "mounting_hole", post.bounds)
        chains = [
            Chain("bus0", [(20.0, 30.0), (80.0, 30.0)], layer="F.Cu", width=0.5, spacing=0.4, through_pad_180=False),
            Chain("bus1", [(20.0, 32.0), (80.0, 32.0)], layer="F.Cu", width=0.5, spacing=0.4, through_pad_180=False),
        ]
        problem = RoutingProblem(
            outline=board,
            obstacles=[obs],
            chains=chains,
            class_margins={"mounting_hole": 1.2},
        )
        res = route_problem(problem)
        rep = verify_routing(problem, res)
        self.assertTrue(rep.ok, rep.violations)
        self.assertEqual(rep.routed_hops, 2)
        self.assertGreaterEqual(len(res.arcs), 2)


if __name__ == "__main__":
    unittest.main()
