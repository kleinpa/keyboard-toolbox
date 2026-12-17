"""A bundle: several nets joined port to port as one ribbon of lanes, each at its own width.

The nets leave one set of track ends (all heading the same way) and arrive at another set
of ports (pads entered the same way, or pads with no way in of their own). Each lane:

  * runs straight on from its track end until every lane is square across;
  * squeezes onto its place in the bundle, where neighbours sit their half widths plus
    their gap apart (all lanes on one S profile, so gaps change monotonically);
  * follows the bundle's centre line, an arc-straight-arc, offset to its place;
  * spreads out again onto its port's line, on the same kind of S;
  * runs straight into its port.

A bundle whose lanes would cross (their order differs at the two ends) is not laid.
"""

from __future__ import annotations

from collections.abc import Sequence
from math import hypot

from kbtb.mk4_router.autorouter.bus import Keepin, Rules
from kbtb.mk4_router.autorouter.geom import (
    Path,
    Piece,
    Seg,
    arc_through,
    copper_obstacles,
    csc_paths,
    dot,
    left,
    to_routed,
    turn_sweep,
)
from kbtb.mk4_router.autorouter.ir import FaninStyle, Obstacle, Point2D, Port, RoutedSegment, RoutingResult
from kbtb.mk4_router.autorouter.stubs import s_profile


def _at(t: Point2D, station: float, lateral: float) -> Point2D:
    """The point `station` along `t` and `lateral` to its left (from the origin)."""
    n = left(t)
    return (t[0] * station + n[0] * lateral, t[1] * station + n[1] * lateral)


def _same(a: Point2D, b: Point2D) -> bool:
    return dot(a, b) > 0.99996


def _squeeze(
    t: Point2D, s0: float, length: float, lat0: list[float], lat1: list[float], steps: int
) -> list[list[Piece]]:
    """Each lane from `lat0[j]` to `lat1[j]` across, over stations `s0`..`s0 + length`
    along `t` (as pieces without widths). The lanes' centre makes an S; each lane sits square
    off it at an offset moving on the same profile, so the gap between neighbours, measured
    across the lanes, only ever goes from its first value to its last."""
    c0, c1 = sum(lat0) / len(lat0), sum(lat1) / len(lat1)
    f = s_profile(c1 - c0, length)

    def centre(u: float) -> Point2D:
        return _at(t, s0 + u * length, c0 + (c1 - c0) * f(u))

    def across(u: float) -> Point2D:
        du = 1e-5
        a, b = centre(max(0.0, u - du)), centre(min(1.0, u + du))
        m = hypot(b[0] - a[0], b[1] - a[1])
        return left(((b[0] - a[0]) / m, (b[1] - a[1]) / m))

    out = []
    for a, b in zip(lat0, lat1):
        r0, r1 = a - c0, b - c1

        def p(u: float, r0: float = r0, r1: float = r1) -> Point2D:
            q, n = centre(u), across(u)
            r = r0 + (r1 - r0) * f(u)
            return (q[0] + n[0] * r, q[1] + n[1] * r)

        out.append([arc_through(p(i / steps), p((i + 0.5) / steps), p((i + 1) / steps)) for i in range(steps)])
    return out


def route_bundle(
    pairs: Sequence[tuple[Port, Port]],
    obstacles: Sequence[Obstacle],
    keepin: Keepin,
    rules: Rules,
    style: FaninStyle,
) -> RoutingResult | None:
    """Lay `pairs` (each `(a, b)` as `Connect` takes it) as one bundle; None if they do not
    make one (see the module docstring) or no bundle shape is clear."""
    # Orient each pair from its track end (the one with a heading and a width) to its port.
    legs: list[tuple[Port, Port]] = []
    for a, b in pairs:
        if a.heading is None:  # a pad with no way in, joined to b's track end
            a, b = b, a
        if a.heading is None:
            return None
        legs.append((a, b))
    t0 = legs[0][0].heading
    arrive = [b.heading for _, b in legs if b.heading is not None]
    if not arrive or not all(_same(a.heading, t0) for a, _ in legs) or not all(_same(h, arrive[0]) for h in arrive):
        return None
    if len({a.layer for a, _ in legs} | {b.layer for _, b in legs}) != 1:
        return None
    t1 = (-arrive[0][0], -arrive[0][1])  # the way lanes travel into the ports

    # Lane order, side to side, must be the same at both ends.
    order = sorted(range(len(legs)), key=lambda j: dot(legs[j][0].point, left(t0)))
    if order != sorted(range(len(legs)), key=lambda j: dot(legs[j][1].point, left(t1))):
        return None
    legs = [legs[j] for j in order]
    widths = [a.width for a, _ in legs]

    # Places across the bundle, centred.
    places = [0.0]
    for w0, w1 in zip(widths, widths[1:]):
        places.append(places[-1] + (w0 + w1) / 2 + rules.spacing(max(w0, w1)) + 0.01)
    mid = (places[0] + places[-1]) / 2
    places = [p - mid for p in places]

    lat_a = [dot(a.point, left(t0)) for a, _ in legs]
    lat_b = [dot(b.point, left(t1)) for _, b in legs]
    s_a = max(dot(a.point, t0) for a, _ in legs)  # where the lanes are square across
    s_b = min(dot(b.point, t1) for _, b in legs)  # where they must be on their ports' lines
    best_a = sum(x - p for x, p in zip(lat_a, places)) / len(legs)
    best_b = sum(x - p for x, p in zip(lat_b, places)) / len(legs)
    # Where the bundle runs across, at each end: if both ends face the same way, first one
    # line for both (so the bundle runs straight between its squeezes), then each end's own.
    centres = [(best_a, best_b)]
    if _same(t0, t1):
        both = (best_a + best_b) / 2
        centres.insert(0, (both, both))
    min_r = max(abs(p) for p in places) + style.min_lane_radius
    radii = [r for r in style.radii_start if r >= min_r] or [min_r]

    for c_a, c_b in centres:
        move_a = max(abs(c_a + p - x) for x, p in zip(lat_a, places))
        move_b = max(abs(c_b + p - x) for x, p in zip(lat_b, places))
        for ratio in (style.squeeze_ratio, 3.0, 2.5, 2.0):
            len_a = max(1.0, ratio * move_a)
            len_b = max(1.0, ratio * move_b)
            if (s_b - len_b) - (s_a + len_a) < 0 and _same(t0, t1):
                continue  # the squeezes would overlap
            into_a = _squeeze(t0, s_a, len_a, lat_a, [c_a + p for p in places], style.taper_steps)
            out_b = _squeeze(t1, s_b - len_b, len_b, [c_b + p for p in places], lat_b, style.taper_steps)
            start, end = _at(t0, s_a + len_a, c_a), _at(t1, s_b - len_b, c_b)
            if c_a == c_b and _same(t0, t1):
                shapes = [(0.0, Path([Seg(start, end)]))]
            else:
                shapes = []
                for r0 in radii:
                    for r1 in radii:
                        for prims in csc_paths(start, t0, r0, end, t1, r1):
                            path = Path(prims)
                            turn, _ = turn_sweep(path.prims)
                            shapes.append((path.length + style.bend_cost * turn / min(r0, r1), path))
                shapes.sort(key=lambda c: c[0])
            for _, centre in shapes[: style.tries]:
                laid = _lay(legs, widths, places, centre, into_a, out_b, t0, t1, s_a, s_b, obstacles, keepin, rules)
                if laid is not None:
                    return laid
    return None


def _lay(
    legs, widths, places, centre: Path, into_a, out_b, t0, t1, s_a, s_b, obstacles, keepin, rules
) -> RoutingResult | None:
    res = RoutingResult()
    laid: list[Obstacle] = []
    for j, ((a, b), w) in enumerate(zip(legs, widths)):
        prims = []
        sq = _at(t0, s_a, dot(a.point, left(t0)))
        if hypot(sq[0] - a.point[0], sq[1] - a.point[1]) > 1e-6:
            prims.append(Seg(a.point, sq))
        prims += into_a[j]
        prims += centre.offset(places[j]).prims
        prims += out_b[j]
        on_line = _at(t1, s_b, dot(b.point, left(t1)))
        if hypot(on_line[0] - b.point[0], on_line[1] - b.point[1]) > 1e-6:
            prims.append(Seg(on_line, b.point))
        pieces: list[Piece] = [(p, w) for p in prims]
        obs = [o for o in [*obstacles, *laid] if o.layer == a.layer and o.net != a.net]
        if not rules.clear(pieces, keepin, obs):
            return None
        for r in to_routed(pieces, a.net, a.layer):
            (res.segments if isinstance(r, RoutedSegment) else res.arcs).append(r)
        copper = copper_obstacles(pieces, a.net, a.layer)
        laid += copper
        res.copper += copper
    return res
