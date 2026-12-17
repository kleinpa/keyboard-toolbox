"""Unit tests for kbtb.mk4_router.autorouter: the verifier, the trunk pass (chains, pad to pad), and
the connect pass (port to port)."""

import unittest

import shapely.geometry

from kbtb.mk4_router.autorouter import (
    Chain,
    Obstacle,
    RoutedSegment,
    RoutingProblem,
    RoutingResult,
    Trunks,
    ir_json,
    route,
    verify_routing,
)
from kbtb.mk4_router.autorouter.ir import Connect, Fanin, FaninStyle, NetEnd, Port


class AutorouterTest(unittest.TestCase):
    def _rect_board(self, w: float = 100.0, h: float = 60.0):
        return shapely.geometry.box(0.0, 0.0, w, h)

    def test_verifier_catches_obstacle_edge_spacing_and_disconnect(self):
        board = self._rect_board(60.0, 40.0)
        hole = shapely.geometry.Point(30.0, 20.0).buffer(2.0, quad_segs=8)
        obs = Obstacle("F.Cu", "", hole, "mounting_hole", hole.bounds)
        ch = Chain("n1", [(10.0, 20.0), (50.0, 20.0)], layer="F.Cu", width=0.5, spacing=0.3)
        problem = RoutingProblem(outline=board, obstacles=[obs], passes=[Trunks([ch])])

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
        problem = RoutingProblem(outline=board, obstacles=[], passes=[Trunks([ch])])
        res = route(problem)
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
        problem = RoutingProblem(outline=board, obstacles=[], passes=[Trunks([ch])])
        res = route(problem)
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
            passes=[Trunks(chains)],
            class_margins={"mounting_hole": 1.2},
        )
        res = route(problem)
        rep = verify_routing(problem, res)
        self.assertTrue(rep.ok, rep.violations)
        self.assertEqual(rep.routed_hops, 2)
        self.assertGreaterEqual(len(res.arcs), 2)


class ConnectTest(unittest.TestCase):
    def _join(self, a: Port, b: Port) -> RoutingResult:
        board = shapely.geometry.box(-20.0, -20.0, 20.0, 30.0)
        res = route(RoutingProblem(outline=board, obstacles=[], passes=[Connect([(a, b)])]))
        self.assertEqual(res.problems, [])
        return res

    def _ends(self, res: RoutingResult) -> set[tuple[float, float]]:
        pts = [p for s in res.segments + res.arcs for p in (s.start, s.end)]
        return {
            (round(x, 6), round(y, 6))
            for x, y in pts
            if sum(1 for q in pts if abs(q[0] - x) + abs(q[1] - y) < 1e-6) == 1
        }

    def test_a_track_end_runs_smoothly_into_a_pad_at_its_own_width(self):
        # A block's stub heading down; the other block's pad, entered from above.
        res = self._join(
            Port("v", (0.0, 0.0), (0.0, 1.0), "B.Cu", 0.25), Port("v", (-3.0, 12.0), (0.0, -1.0), "B.Cu", 0.0)
        )
        self.assertEqual(self._ends(res), {(0.0, 0.0), (-3.0, 12.0)})
        self.assertEqual({s.width for s in res.segments + res.arcs}, {0.25})

    def test_a_pad_with_no_way_in_is_left_toward_the_track_end(self):
        res = self._join(Port("v", (-3.0, 12.0), None, "B.Cu", 0.25), Port("v", (0.0, 0.0), (0.0, 1.0), "B.Cu", 0.25))
        self.assertEqual(self._ends(res), {(0.0, 0.0), (-3.0, 12.0)})


class BundleTest(unittest.TestCase):
    def test_mixed_widths_run_side_by_side_a_gap_apart(self):
        # Three stubs heading down (a wide supply and two signals), three pads further down
        # and spread wider apart, entered from above.
        stubs = [
            Port("v", (-3.0, 0.0), (0.0, 1.0), "B.Cu", 0.25),
            Port("m", (0.0, 2.0), (0.0, 1.0), "B.Cu", 0.2),
            Port("p", (0.5, 2.0), (0.0, 1.0), "B.Cu", 0.2),
        ]
        pads = [
            Port("v", (-5.0, 20.0), (0.0, -1.0), "B.Cu", 0.0),
            Port("m", (-2.0, 21.0), (0.0, -1.0), "B.Cu", 0.0),
            Port("p", (-0.5, 21.0), (0.0, -1.0), "B.Cu", 0.0),
        ]
        board = shapely.geometry.box(-20.0, -20.0, 20.0, 30.0)
        res = route(RoutingProblem(outline=board, obstacles=[], passes=[Connect(list(zip(stubs, pads)))]))
        self.assertEqual(res.problems, [])
        self.assertEqual({(s.net, s.width) for s in res.segments + res.arcs}, {("v", 0.25), ("m", 0.2), ("p", 0.2)})
        # The run between the squeezes: one straight per net, parallel, neighbours a gap apart.
        runs = {
            s.net: s for s in res.segments if abs(s.start[0] - s.end[0]) < 1e-6 and abs(s.end[1] - s.start[1]) > 1.0
        }
        xs = sorted((runs[n].start[0], n) for n in "vmp")
        self.assertEqual([n for _, n in xs], ["v", "m", "p"])
        self.assertAlmostEqual(xs[1][0] - xs[0][0], 0.225 + FaninStyle().gap_at(0.25) + 0.01, places=6)
        self.assertAlmostEqual(xs[2][0] - xs[1][0], 0.2 + 0.2 + 0.01, places=6)


class StitchTest(unittest.TestCase):
    def test_rescues_walled_off_pocket_and_fences_edge(self):
        from kbtb.mk4_router.autorouter import Obstacle, RoutingProblem, Stitch, route

        outline = shapely.geometry.box(0, 0, 40, 40)
        # a loop of another net's trace on B.Cu walls off a pocket of the back pour
        loop = shapely.geometry.LinearRing([(10, 10), (25, 10), (25, 25), (10, 25)]).buffer(0.3)
        pad = shapely.geometry.Point(35, 35).buffer(0.8)  # a ground through-hole pad
        obstacles = [
            Obstacle("B.Cu", "sig", loop, "copper", loop.bounds),
            Obstacle("F.Cu", "gnd", pad, "hole", pad.bounds),
            Obstacle("B.Cu", "gnd", pad, "hole", pad.bounds),
        ]
        res = route(RoutingProblem(outline=outline, obstacles=obstacles, passes=[Stitch("gnd")]))
        self.assertEqual(res.problems, [])
        pts = [shapely.geometry.Point(v.point) for v in res.vias]
        inside = shapely.geometry.Polygon(loop.interiors[0])
        self.assertEqual(sum(inside.contains(q) for q in pts), 1)
        self.assertGreater(len(pts), 10)  # the edge fence, 8 mm apart round 160 mm
        for q in pts:
            self.assertGreater(q.distance(loop), 0.3 + 0.25 - 1e-6)
            self.assertGreater(q.distance(outline.exterior), 0.3 + 0.5 - 1e-6)
            self.assertGreater(q.distance(pad), 0.3 + 0.5 - 1e-6)


class IrJsonTest(unittest.TestCase):
    def test_problem_round_trips_and_routes_the_same(self):
        board = shapely.geometry.box(0.0, 0.0, 60.0, 40.0)
        hole = shapely.geometry.Point(30.0, 20.0).buffer(2.0, quad_segs=8)
        chain = Chain("n1", [(10.0, 20.0), (50.0, 20.0)], layer="F.Cu", width=0.5)
        problem = RoutingProblem(
            outline=board,
            obstacles=[Obstacle("F.Cu", "", hole, "mounting_hole", hole.bounds)],
            passes=[
                Trunks([chain]),
                Fanin([NetEnd("n1", (50.0, 20.0), 0.5)], [Port("n1", (55.0, 35.0), (0.0, -1.0), "F.Cu", 0.2)]),
            ],
        )
        back = ir_json.loads(ir_json.dumps(problem))
        self.assertEqual(back.passes, problem.passes)
        self.assertTrue(back.outline.equals(problem.outline))
        a, b = route(problem), route(back)
        self.assertEqual((a.segments, a.arcs, a.polys), (b.segments, b.arcs, b.polys))


if __name__ == "__main__":
    unittest.main()
