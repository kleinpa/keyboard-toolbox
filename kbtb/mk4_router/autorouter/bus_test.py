"""Unit tests for the shared trace geometry and buses (fan-in and stubs as worked examples)."""

import unittest
from math import atan2, degrees, hypot

import shapely.geometry

from kbtb.mk4_router.autorouter.bus import Keepin, Port
from kbtb.mk4_router.autorouter.fanin import route_fanin
from kbtb.mk4_router.autorouter.geom import (
    Arc,
    Path,
    Seg,
    arc_through,
    biarc,
    csc_paths,
    from_routed,
    length,
    point_at,
    tangent_at,
    to_routed,
)
from kbtb.mk4_router.autorouter.stubs import route_stubs


def close(a, b, tol=1e-6):
    return hypot(a[0] - b[0], a[1] - b[1]) < tol


class GeomTest(unittest.TestCase):
    def test_arc_round_trips_through_routed(self):
        arc = Arc((1.0, 2.0), 3.0, 0.3, -1.1)
        ((back, w),) = from_routed(to_routed([(arc, 0.4)], "n", "F.Cu"))
        self.assertEqual(w, 0.4)
        self.assertAlmostEqual(back.r, 3.0)
        self.assertAlmostEqual(back.dth, -1.1)
        self.assertTrue(close(point_at(back, length(back)), point_at(arc, length(arc))))

    def test_offsets_stay_parallel(self):
        path = Path([Seg((0, 0), (5, 0)), Arc((5, 4), 4.0, -1.5707963, 1.5707963)])
        lane = path.offset(0.5)
        for p, q in zip(path.prims, lane.prims):
            for f in (0.0, 0.5, 1.0):
                a, b = point_at(p, f * length(p)), point_at(q, f * length(q))
                self.assertAlmostEqual(hypot(a[0] - b[0], a[1] - b[1]), 0.5)
                self.assertTrue(close(tangent_at(p, f * length(p)), tangent_at(q, f * length(q))))

    def test_biarc_meets_both_tangents(self):
        prims = biarc((0, 0), (1, 0), (10, 4), (0.6, 0.8))
        self.assertIsNotNone(prims)
        first, last = prims[0], prims[-1]
        self.assertTrue(close(tangent_at(first, 0.0), (1, 0)))
        self.assertTrue(close(tangent_at(last, length(last)), (0.6, 0.8)))
        self.assertTrue(close(point_at(last, length(last)), (10, 4)))

    def test_curve_straight_curve_joins_both_ends(self):
        paths = csc_paths((0, 0), (1, 0), 3.0, (10, 5), (0, 1), 2.0)
        self.assertEqual(len(paths), 4)
        for prims in paths:
            p = Path(prims)
            self.assertEqual(len(p.prims), 3)
            self.assertTrue(close(p.end(), (10, 5)))
            self.assertTrue(close(p.tangent(p.length), (0, 1)))
            for a, b in zip(prims, prims[1:]):  # joined, and smoothly
                self.assertTrue(close(point_at(a, length(a)), point_at(b, 0.0)))
                self.assertTrue(close(tangent_at(a, length(a)), tangent_at(b, 0.0)))


class FaninTest(unittest.TestCase):
    keepin = Keepin(shapely.geometry.box(-60, -60, 60, 60), 0.5)
    # Four pins up the left side of a package at x = 0, 0.4 mm apart, left going -x.
    pins = {f"n{i}": Port(f"n{i}", (0.0, 1.2 - 0.4 * i), (-1.0, 0.0), "B.Cu", 0.2) for i in range(4)}

    def by_net(self, res):
        return {e.net: e for e in res.ends}

    def test_ribbon_end_goes_into_its_pins_as_one_bus(self):
        # A ribbon end out to the left, heading +x; n0 on its left (+y), as its pin is.
        starts = [Port(f"n{i}", (-30.0, 20.0 + 0.83 * (3 - i)), (1.0, 0.0), "B.Cu", 0.55) for i in range(4)]
        res, failed = route_fanin(starts, self.pins, [], self.keepin, {})
        self.assertEqual(failed, [])
        self.assertEqual(res.problems, [])
        ends = self.by_net(res)
        for net, pin in self.pins.items():
            self.assertTrue(close(ends[net].point, pin.point), net)
            self.assertTrue(close(ends[net].heading, (1.0, 0.0)), net)  # straight in
            self.assertAlmostEqual(ends[net].width, 0.2)

        # One bus: every lane turns about the same centres as the others.
        def centre(a):
            c = arc_through(a.start, a.mid, a.end).c
            return (round(c[0], 3), round(c[1], 3))

        # (the full-width turn and the last turn into the pins; the S-bends differ by lane)
        for pick in (lambda arcs: [a for a in arcs if a.width == 0.55][0], lambda arcs: arcs[-1]):
            centres = {centre(pick([a for a in res.arcs if a.net == n])) for n in self.pins}
            self.assertEqual(len(centres), 1)

    def test_bare_pad_leaves_whichever_way_is_cheapest(self):
        start = Port("n0", (-20.0, -8.0), None, "B.Cu", 0.55)
        res, failed = route_fanin([start], self.pins, [], self.keepin, {}, prefer={"n0": (0.0, -1.0)})
        self.assertEqual(failed, [])
        self.assertTrue(close(self.by_net(res)["n0"].point, self.pins["n0"].point))
        widths = [s.width for s in res.segments]
        self.assertEqual(widths[0], 0.55)  # full width until just before the pin
        self.assertEqual(widths[-1], 0.2)

    def test_crossing_lanes_go_one_by_one(self):
        # The same ribbon end, but its pins are in the opposite order: not one bus.
        starts = [Port(f"n{i}", (-30.0, 20.0 + 0.83 * i), (1.0, 0.0), "B.Cu", 0.55) for i in range(4)]
        res, _ = route_fanin(starts, self.pins, [], self.keepin, {})
        self.assertEqual(len({e.net for e in res.ends}), len(res.ends))


class FanOutTest(unittest.TestCase):
    def test_a_side_widens_evenly_and_units_stay_parallel(self):
        from kbtb.mk4_router.autorouter.bus import Rules
        from kbtb.mk4_router.autorouter.fanin import fan_out
        from kbtb.mk4_router.autorouter.ir import FaninStyle

        # Eight pins up the left side of a package; the middle four carry on as one bus.
        pins = [Port(f"n{i}", (0.0, 0.4 * i), (-1.0, 0.0), "B.Cu", 0.2) for i in range(8)]
        keepin = Keepin(shapely.geometry.box(-60, -60, 60, 60), 0.5)
        style = FaninStyle()
        rules = Rules({}, lambda w: style.gap if w <= 0.3 else style.gap_wide)
        res, ports = fan_out(pins, [["n2", "n3", "n4", "n5"]], 0.55, 0.83, [], keepin, rules, style)
        self.assertEqual(res.problems, [])
        self.assertEqual(set(ports), {p.net for p in pins})
        self.assertTrue(all(p.width == 0.55 for p in ports.values()))
        # Every lane widens on the same profile.
        widths = {n: [s.width for s in res.segments + res.arcs if s.net == n and s.width > 0.2] for n in ports}
        self.assertEqual(len({tuple(sorted(w)) for w in widths.values()}), 1)
        # The bus's lanes end parallel at full pitch, square across.
        bus = [ports[n] for n in ("n2", "n3", "n4", "n5")]
        h = bus[0].heading
        for a, b in zip(bus, bus[1:]):
            self.assertTrue(close(a.heading, h))
            gap = (b.point[0] - a.point[0]) * -h[1] + (b.point[1] - a.point[1]) * h[0]
            self.assertAlmostEqual(abs(gap), 0.83, places=6)
        # Lone nets fan out: the outermost head further from straight out than the bus.
        self.assertGreater(ports["n0"].heading[0], h[0] + 1e-3)

    def test_aimed_fan_turns_lone_lanes_toward_their_traces(self):
        import dataclasses
        from math import cos, radians

        from kbtb.mk4_router.autorouter.bus import Rules
        from kbtb.mk4_router.autorouter.fanin import fan_out
        from kbtb.mk4_router.autorouter.ir import FaninStyle

        pins = [Port(f"n{i}", (0.0, 0.4 * i), (-1.0, 0.0), "B.Cu", 0.2) for i in range(8)]
        keepin = Keepin(shapely.geometry.box(-60, -60, 60, 60), 0.5)
        style = dataclasses.replace(FaninStyle(), fan_angle=75.0)
        rules = Rules({}, lambda w: style.gap if w <= 0.3 else style.gap_wide)
        # n0 heads off almost square to the side; the rest carry on roughly straight out.
        aims = {p.net: (-40.0, p.point[1]) for p in pins}
        aims["n0"] = (-3.0, -40.0)
        res, ports = fan_out(pins, [["n2", "n3", "n4", "n5"]], 0.55, 0.83, [], keepin, rules, style, aims)
        self.assertEqual(res.problems, [])
        # n0 turns as far as the cap allows, toward its trace; the rest stay near straight
        # out, only drawing apart as a gentle fan does.
        self.assertAlmostEqual(-ports["n0"].heading[0], cos(radians(75.0)), places=3)
        self.assertLess(ports["n0"].heading[1], 0.0)
        for n in ("n2", "n5", "n7"):
            self.assertGreater(-ports[n].heading[0], cos(radians(20.0)), n)
        self.assertGreater(ports["n7"].heading[1], ports["n2"].heading[1])


class SpacingTest(unittest.TestCase):
    def test_gap_ramps_with_width_and_widest_for_inverts_it(self):
        from kbtb.mk4_router.autorouter.ir import FaninStyle

        st = FaninStyle()
        self.assertAlmostEqual(st.gap_at(0.1), 0.2)
        self.assertAlmostEqual(st.gap_at(0.2), 0.2)
        self.assertAlmostEqual(st.gap_at(0.375), 0.24)
        self.assertAlmostEqual(st.gap_at(0.55), 0.28)
        self.assertAlmostEqual(st.gap_at(1.0), 0.28)
        for w in (0.15, 0.2, 0.3, 0.45, 0.55, 0.8):
            self.assertAlmostEqual(st.widest_for(w + st.gap_at(w)), w)


class StubTest(unittest.TestCase):
    def test_ribbon_end_swoops_then_squeezes_into_a_45_degree_bus(self):
        outline = shapely.geometry.box(-50, -50, 50, 50)
        # A ribbon end: side by side at full-width pitch, ending square.
        starts = [Port(f"n{i}", (-30.0, -10.0 + 0.83 * i), (1.0, 0.0), "B.Cu", 0.55) for i in range(4)]
        pins = {t.net: (10.0, 40.0) for t in starts}  # bearings 47-51 degrees
        res = route_stubs(starts, pins, [], Keepin(outline, 0.5), {})
        self.assertEqual(res.problems, [])
        by_net = {e.net: e for e in res.ends}
        self.assertEqual(set(by_net), set(pins))
        ends = [by_net[t.net] for t in starts]
        for e in ends:
            heading = degrees(atan2(e.heading[1], e.heading[0])) / 45.0
            self.assertAlmostEqual(heading, round(heading), places=9)
            self.assertAlmostEqual(e.width, 0.2)
        # One bus: a shared heading, lanes squeezed to pin width + gap, ending square.
        d = ends[0].heading
        self.assertTrue(all(close(e.heading, d) for e in ends))
        offs = sorted(e.point[1] * d[0] - e.point[0] * d[1] for e in ends)
        for a, b in zip(offs, offs[1:]):
            self.assertAlmostEqual(b - a, 0.4, places=6)
        stations = [e.point[0] * d[0] + e.point[1] * d[1] for e in ends]
        self.assertAlmostEqual(max(stations), min(stations))
        # Every stub tapers from the matrix width down to the pin width.
        widths = {s.width for s in res.segments} | {a.width for a in res.arcs}
        self.assertIn(0.2, widths)
        self.assertTrue(any(w > 0.5 for w in widths))


class HeadingTest(unittest.TestCase):
    def heading(self, tangent_deg, bearing_deg):
        from math import cos, radians, sin

        from kbtb.mk4_router.autorouter.stubs import _heading

        t = (cos(radians(tangent_deg)), sin(radians(tangent_deg)))
        pin = (100 * cos(radians(bearing_deg)), 100 * sin(radians(bearing_deg)))
        return _heading(Port("n", (0.0, 0.0), t, "B.Cu", 0.55), pin) % 360

    def test_snaps_to_nearest_45(self):
        self.assertEqual(self.heading(150.0, 128.0), 135.0)

    def test_never_turns_past_the_pin(self):
        # -45 would point above a pin at -27 degrees: stay at 0 and route the rest by hand.
        self.assertEqual(self.heading(29.0, -27.0), 0.0)

    def test_judges_the_bearing_from_where_it_lands(self):
        # Barely past -45 from the start, but the turn carries the stub under it.
        self.assertEqual(self.heading(24.0, -43.0), 315.0)

    def test_nearest_when_no_heading_fits(self):
        # 0 passes the pin slightly, 45 would turn away from it.
        self.assertEqual(self.heading(25.0, 15.0), 0.0)

    def test_turns_past_90_toward_a_pin_behind(self):
        # Row 4 on mk4: 45 up means a 93 degree turn.
        self.assertEqual(self.heading(48.0, -65.0), 315.0)

    def test_turns_at_most_135_degrees(self):
        # -90 would be a 140 degree turn.
        self.assertEqual(self.heading(50.0, -100.0), 315.0)


if __name__ == "__main__":
    unittest.main()
