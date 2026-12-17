"""Exact 2D trace geometry shared by the routing passes.

Paths are chains of straight segments (`Seg`) and circular arcs (`Arc`, centre form), so
offsets are exact (parallel straights, concentric arcs) and nothing is approximated until
copper is emitted or clearance is checked. A `Piece` is one primitive at one trace width;
tapers are runs of pieces whose widths step down.

Clearance has one rule everywhere: copper-to-copper gaps (pads, copper, routed traces) are
the trace's own spacing, everything else (holes, switch bodies, ...) its class margin.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from math import acos, asin, atan2, cos, degrees, hypot, pi, radians, sin, tan
from typing import Any, NamedTuple

import shapely.geometry

from kbtb.mk4_router.autorouter.ir import Obstacle, Point2D, RoutedArc, RoutedPoly, RoutedSegment
from kbtb.mk4_router.autorouter.verify import bboxes_within, sample_arc

# --- vectors ---------------------------------------------------------------------------


def add(a: Point2D, b: Point2D, s: float = 1.0) -> Point2D:
    return (a[0] + s * b[0], a[1] + s * b[1])


def sub(a: Point2D, b: Point2D) -> Point2D:
    return (a[0] - b[0], a[1] - b[1])


def dot(a: Point2D, b: Point2D) -> float:
    return a[0] * b[0] + a[1] * b[1]


def cross(a: Point2D, b: Point2D) -> float:
    return a[0] * b[1] - a[1] * b[0]


def unit(v: Point2D) -> Point2D:
    n = hypot(v[0], v[1])
    return (v[0] / n, v[1] / n)


def rot(v: Point2D, deg: float) -> Point2D:
    c, s = cos(radians(deg)), sin(radians(deg))
    return (v[0] * c - v[1] * s, v[0] * s + v[1] * c)


def ang(v: Point2D) -> float:
    """Direction of `v` in degrees."""
    return degrees(atan2(v[1], v[0]))


def wrap(deg: float) -> float:
    """`deg` folded into [-180, 180)."""
    return (deg + 180.0) % 360.0 - 180.0


def left(v: Point2D) -> Point2D:
    """Left normal of `v` (positive offsets go this way)."""
    return (-v[1], v[0])


# --- primitives ------------------------------------------------------------------------


class Seg(NamedTuple):
    a: Point2D
    b: Point2D


class Arc(NamedTuple):
    c: Point2D
    r: float
    th0: float
    dth: float  # signed sweep (radians); positive turns left in a y-up frame


Prim = Seg | Arc
Piece = tuple[Prim, float]  # a primitive at a trace width


def length(p: Prim) -> float:
    if isinstance(p, Seg):
        return hypot(p.b[0] - p.a[0], p.b[1] - p.a[1])
    return abs(p.dth) * p.r


def point_at(p: Prim, s: float) -> Point2D:
    if isinstance(p, Seg):
        L = length(p) or 1.0
        f = s / L
        return (p.a[0] + f * (p.b[0] - p.a[0]), p.a[1] + f * (p.b[1] - p.a[1]))
    th = p.th0 + (s / p.r) * (1 if p.dth > 0 else -1)
    return (p.c[0] + p.r * cos(th), p.c[1] + p.r * sin(th))


def tangent_at(p: Prim, s: float) -> Point2D:
    if isinstance(p, Seg):
        L = length(p) or 1.0
        return ((p.b[0] - p.a[0]) / L, (p.b[1] - p.a[1]) / L)
    th = p.th0 + (s / p.r) * (1 if p.dth > 0 else -1)
    sg = 1 if p.dth > 0 else -1
    return (-sin(th) * sg, cos(th) * sg)


def offset_prim(p: Prim, d: float) -> Prim:
    """Offset by `d` along the left normal of the travel direction."""
    if isinstance(p, Seg):
        n = left(tangent_at(p, 0.0))
        return Seg(add(p.a, n, d), add(p.b, n, d))
    # Left turns have their centre on the left: a left offset shrinks the radius.
    return Arc(p.c, p.r - d if p.dth > 0 else p.r + d, p.th0, p.dth)


def sub_prim(p: Prim, s0: float, s1: float) -> Prim:
    if isinstance(p, Seg):
        return Seg(point_at(p, s0), point_at(p, s1))
    sg = 1 if p.dth > 0 else -1
    return Arc(p.c, p.r, p.th0 + sg * s0 / p.r, sg * (s1 - s0) / p.r)


def sample_prim(p: Prim, step: float) -> list[Point2D]:
    return Path([p]).sample(step)


class Path:
    """A chain of primitives, addressed by arc length (station) from its start."""

    def __init__(self, prims: Sequence[Prim]):
        self.prims = [p for p in prims if length(p) > 1e-6]
        self.starts: list[float] = []
        acc = 0.0
        for p in self.prims:
            self.starts.append(acc)
            acc += length(p)
        self.length = acc

    def _locate(self, s: float) -> tuple[int, float]:
        s = min(max(s, 0.0), self.length)
        for i in range(len(self.prims) - 1, -1, -1):
            if s >= self.starts[i] - 1e-9:
                return i, s - self.starts[i]
        return 0, 0.0

    def point(self, s: float) -> Point2D:
        i, ls = self._locate(s)
        return point_at(self.prims[i], ls)

    def tangent(self, s: float) -> Point2D:
        i, ls = self._locate(s)
        return tangent_at(self.prims[i], ls)

    def end(self) -> Point2D:
        return self.point(self.length)

    def offset(self, d: float) -> Path:
        return Path([offset_prim(p, d) for p in self.prims])

    def sub(self, s0: float, s1: float) -> Path:
        out: list[Prim] = []
        for p, ps in zip(self.prims, self.starts):
            a, b = max(s0, ps), min(s1, ps + length(p))
            if b - a > 1e-6:
                out.append(sub_prim(p, a - ps, b - ps))
        return Path(out)

    def sample(self, step: float = 0.4) -> list[Point2D]:
        pts: list[Point2D] = []
        for p in self.prims:
            L = length(p)
            n = 1 if isinstance(p, Seg) else max(2, int(L / step) + 1)
            for k in range(n):
                pts.append(point_at(p, L * k / n))
        if self.prims:
            last = self.prims[-1]
            pts.append(point_at(last, length(last)))
        return pts

    def project(self, q: Point2D) -> float:
        """Station of the point on the path nearest `q` (to 0.25 mm)."""
        best = (float("inf"), 0.0)
        s = 0.0
        while s <= self.length:
            pt = self.point(s)
            d = hypot(pt[0] - q[0], pt[1] - q[1])
            if d < best[0]:
                best = (d, s)
            s += 0.25
        return best[1]


def at_width(prims: Sequence[Prim], width: float) -> list[Piece]:
    return [(p, width) for p in prims]


def taper(path: Path, w0: float, w1: float, steps: int) -> list[Piece]:
    """`path` in `steps` pieces whose widths step linearly from `w0` to `w1`."""
    if abs(w0 - w1) < 1e-9:
        return at_width(path.prims, w0)
    out: list[Piece] = []
    L = path.length
    for i in range(steps):
        w = w0 + (w1 - w0) * (i + 0.5) / steps
        out.extend(at_width(path.sub(L * i / steps, L * (i + 1) / steps).prims, w))
    return out


# --- conversion to and from routed copper ----------------------------------------------


def arc_through(a: Point2D, mid: Point2D, b: Point2D) -> Prim:
    """The primitive through three points (a straight if they are collinear)."""
    (x1, y1), (x2, y2), (x3, y3) = a, mid, b
    d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    if abs(d) < 1e-9:
        return Seg(a, b)
    ux = ((x1**2 + y1**2) * (y2 - y3) + (x2**2 + y2**2) * (y3 - y1) + (x3**2 + y3**2) * (y1 - y2)) / d
    uy = ((x1**2 + y1**2) * (x3 - x2) + (x2**2 + y2**2) * (x1 - x3) + (x3**2 + y3**2) * (x2 - x1)) / d
    c = (ux, uy)
    r = hypot(x1 - ux, y1 - uy)
    th0, thm, th1 = (atan2(p[1] - uy, p[0] - ux) for p in (a, mid, b))
    sweep = (th1 - th0) % (2 * pi)
    if (thm - th0) % (2 * pi) > sweep:  # mid not on the ccw arc: go clockwise
        sweep -= 2 * pi
    return Arc(c, r, th0, sweep)


def from_routed(prims: Sequence[RoutedSegment | RoutedArc]) -> list[Piece]:
    return [
        (Seg(p.start, p.end) if isinstance(p, RoutedSegment) else arc_through(p.start, p.mid, p.end), p.width)
        for p in prims
    ]


def to_routed(pieces: Sequence[Piece], net: str, layer: str) -> list[RoutedSegment | RoutedArc]:
    out: list[RoutedSegment | RoutedArc] = []
    for p, w in pieces:
        L = length(p)
        if L < 1e-4:
            continue
        if isinstance(p, Seg):
            out.append(RoutedSegment(net, p.a, p.b, w, layer))
        else:
            out.append(RoutedArc(net, point_at(p, 0.0), point_at(p, L / 2), point_at(p, L), w, layer))
    return out


def routed_points(p: RoutedSegment | RoutedArc, arc_steps: int = 12) -> list[Point2D]:
    return [p.start, p.end] if isinstance(p, RoutedSegment) else sample_arc(p.start, p.mid, p.end, steps=arc_steps)


def fine_step(p: Prim, step: float, sag: float = 0.001) -> float:
    """`step`, shortened on an arc so a chord strays at most `sag` from it (lanes at exactly
    their minimum gap must not fail on sampling error)."""
    return step if isinstance(p, Seg) else min(step, (8.0 * p.r * sag) ** 0.5)


def copper_obstacles(pieces: Sequence[Piece], net: str, layer: str, step: float = 0.25) -> list[Obstacle]:
    """Keepouts for laid pieces, one per piece."""
    out = []
    for p, w in pieces:
        pts = sample_prim(p, fine_step(p, step))
        if len(pts) < 2:
            continue
        g = shapely.geometry.LineString(pts).buffer(w / 2, quad_segs=6)
        out.append(Obstacle(layer, net, g, "copper", g.bounds))
    return out


def arrival_heading(
    prims: Sequence[RoutedSegment | RoutedArc | RoutedPoly], net: str, point: Point2D
) -> Point2D | None:
    """The way `net`'s routed copper is travelling as it arrives at `point` (one of its ends)."""
    for p in prims:
        if p.net != net or not isinstance(p, (RoutedSegment, RoutedArc)):
            continue
        pts = routed_points(p, arc_steps=48)
        for seq in (pts, pts[::-1]):
            if hypot(seq[-1][0] - point[0], seq[-1][1] - point[1]) < 0.02:
                vx, vy = seq[-1][0] - seq[-2][0], seq[-1][1] - seq[-2][1]
                n = hypot(vx, vy)
                if n > 1e-9:
                    return (vx / n, vy / n)
    return None


def routed_obstacles(prims: Sequence[RoutedSegment | RoutedArc | RoutedPoly]) -> list[Obstacle]:
    """Keepouts for routed copper, so a later pass can route around it."""
    out = []
    for p in prims:
        if isinstance(p, RoutedPoly):
            g = shapely.geometry.Polygon(p.points)
        else:
            g = shapely.geometry.LineString(routed_points(p)).buffer(p.width / 2, quad_segs=4)
        out.append(Obstacle(p.layer, p.net, g, "copper", g.bounds))
    return out


# --- clearance -------------------------------------------------------------------------

COPPER_CLASSES = ("pad", "copper", "_routed")


def obs_margin(obs: Obstacle, class_margins: dict[str, float], default_spacing: float) -> float:
    """Clearance to `obs` by class (routed traces keep the trace's own spacing)."""
    if obs.obstacle_class == "_routed":
        return default_spacing
    return class_margins.get(obs.obstacle_class, 0.28)


def clear_line(
    pts: Sequence[Point2D],
    half_w: float,
    interior: Any,
    obstacles: Sequence[Obstacle],
    margin: Callable[[Obstacle], float],
    tol: float = 1e-3,
) -> bool:
    """Whether a trace of half-width `half_w` along `pts` stays inside `interior` and at
    least `margin(obs)` (less `tol`) from every obstacle."""
    if len(pts) < 2:
        return True
    line = shapely.geometry.LineString(pts)
    if not interior.contains(line):
        return False
    lb = line.bounds
    for obs in obstacles:
        min_d = half_w + margin(obs)
        if bboxes_within(lb, obs.bounds, min_d + 0.05) and line.distance(obs.geom) < min_d - tol:
            return False
    return True


def class_margin(class_margins: dict[str, float], spacing: float) -> Callable[[Obstacle], float]:
    return lambda obs: obs_margin(obs, class_margins, spacing)


def clear_pieces(
    pieces: Sequence[Piece],
    interior: Any,
    obstacles: Sequence[Obstacle],
    class_margins: dict[str, float],
    spacing: Callable[[float], float],
    step: float = 0.25,
) -> bool:
    """`clear_line` for each piece; `spacing(width)` is its copper-to-copper gap."""
    for p, w in pieces:
        sp = spacing(w)

        def margin(obs: Obstacle, sp: float = sp) -> float:
            return sp if obs.obstacle_class in COPPER_CLASSES else obs_margin(obs, class_margins, sp)

        if not clear_line(sample_prim(p, fine_step(p, step)), w / 2, interior, obstacles, margin):
            return False
    return True


# --- construction ----------------------------------------------------------------------


def arc_from_tangents(a: Point2D, q: Point2D, b: Point2D) -> Prim:
    """Circular arc from `a` to `b` tangent to `a->q` and `q->b` (`|q-a| == |b-q|`)."""
    v1, v2 = sub(q, a), sub(b, q)
    l1, l2 = hypot(*v1), hypot(*v2)
    chord = hypot(b[0] - a[0], b[1] - a[1])
    if l1 < 1e-5 or l2 < 1e-5 or chord < 1e-5:
        return Seg(a, b)
    u1, u2 = (v1[0] / l1, v1[1] / l1), (v2[0] / l2, v2[1] / l2)
    phi = acos(max(-1.0, min(1.0, dot(u1, u2))))
    h = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
    if phi < 0.015 or hypot(q[0] - h[0], q[1] - h[1]) < 1e-6:
        return Seg(a, b)
    sg = 1.0 if cross(u1, u2) > 0 else -1.0
    r = chord / (2.0 * sin(phi / 2.0))
    c = add(a, left(u1), sg * r)
    return Arc(c, r, atan2(a[1] - c[1], a[0] - c[0]), sg * phi)


def biarc(p0: Point2D, t0: Point2D, p1: Point2D, t1: Point2D) -> list[Prim] | None:
    """Exact G1 equal-chord circular biarc from `(p0, t0)` to `(p1, t1)`.

    Tangents pointing backward along `p0 -> p1` are flipped; None if either still leans
    too far off the chord to join smoothly."""
    vx, vy = p1[0] - p0[0], p1[1] - p0[1]
    L = hypot(vx, vy)
    if L < 1e-4:
        return None
    vh = (vx / L, vy / L)
    if dot(t0, vh) < 0:
        t0 = (-t0[0], -t0[1])
    if dot(t1, vh) < 0:
        t1 = (-t1[0], -t1[1])
    if dot(t0, vh) < 0.25 or dot(t1, vh) < 0.25:
        return None
    if dot(t0, vh) > 0.999 and dot(t1, vh) > 0.999:
        return [Seg(p0, p1)]

    t_dot = max(-1.0, min(1.0, dot(t0, t1)))
    a_coef = 2.0 * t_dot - 2.0
    b_coef = -2.0 * (vx * (t0[0] + t1[0]) + vy * (t0[1] + t1[1]))
    c_coef = L * L
    if abs(a_coef) < 1e-8:
        if abs(b_coef) < 1e-8:
            return None
        d = -c_coef / b_coef
    else:
        disc = b_coef * b_coef - 4.0 * a_coef * c_coef
        if disc < 0:
            return None
        d = (-b_coef - disc**0.5) / (2.0 * a_coef)
    if d <= 1e-4 or d > L * 1.25:
        return None

    q1 = add(p0, t0, d)
    q2 = add(p1, t1, -d)
    joint = ((q1[0] + q2[0]) / 2.0, (q1[1] + q2[1]) / 2.0)
    return [arc_from_tangents(p0, q1, joint), arc_from_tangents(joint, q2, p1)]


def fillet_corners(
    verts: Sequence[Point2D],
    min_r: float,
    max_r: float,
    is_clear: Callable[[list[Point2D]], bool],
) -> Path:
    """Round every corner of the polyline `verts` with the largest arc (down to `min_r`)
    whose samples pass `is_clear`."""
    n = len(verts)
    seg_len = [hypot(verts[i + 1][0] - verts[i][0], verts[i + 1][1] - verts[i][1]) for i in range(n - 1)]
    dirs = [
        ((verts[i + 1][0] - verts[i][0]) / seg_len[i], (verts[i + 1][1] - verts[i][1]) / seg_len[i])
        for i in range(n - 1)
    ]
    corners: dict[int, tuple[Point2D, Point2D, Arc]] = {}
    for i in range(1, n - 1):
        u, v = dirs[i - 1], dirs[i]
        cr = cross(u, v)
        theta = atan2(abs(cr), max(-1.0, min(1.0, dot(u, v))))
        if theta < 1e-3:
            continue
        # Each corner may use half of a shared segment, all of a segment it owns alone.
        t_lim = min(seg_len[i - 1] * (1.0 if i == 1 else 0.5), seg_len[i] * (1.0 if i == n - 2 else 0.5))
        r = min(max_r, t_lim / tan(theta / 2))
        sg = 1 if cr > 0 else -1
        while True:
            t = r * tan(theta / 2)
            p_in = add(verts[i], u, -t)
            p_out = add(verts[i], v, t)
            c = add(p_in, left(u), sg * r)  # toward the centre
            arc = Arc(c, r, atan2(p_in[1] - c[1], p_in[0] - c[0]), sg * theta)
            corners[i] = (p_in, p_out, arc)
            if is_clear(Path([arc]).sample(0.3)) or r <= min_r:
                break
            r = max(min_r, r * 0.8)

    prims: list[Prim] = []
    cur = verts[0]
    for i in range(1, n):
        if i in corners:
            p_in, p_out, arc = corners[i]
            prims += [Seg(cur, p_in), arc]
            cur = p_out
        else:
            prims.append(Seg(cur, verts[i]))
            cur = verts[i]
    return Path(prims)


def turn_sweep(prims: Sequence[Prim]) -> tuple[float, float]:
    """(total absolute turn in radians, tightest radius) of a chain of primitives."""
    turn, r_min = 0.0, float("inf")
    for p in prims:
        if isinstance(p, Arc):
            turn += abs(p.dth)
            r_min = min(r_min, p.r)
    return turn, r_min


def csc_paths(p0: Point2D, t0: Point2D, r0: float, p1: Point2D, t1: Point2D, r1: float) -> list[list[Prim]]:
    """Curve-straight-curve paths from `p0` heading `t0` to `p1` arriving along `t1`: an arc
    of radius `r0`, a straight at whatever angle joins them, an arc of radius `r1`. One per
    combination of turn directions that can be joined (up to four)."""
    out: list[list[Prim]] = []
    for s0 in (1.0, -1.0):
        c0 = add(p0, left(t0), s0 * r0)
        for s1 in (1.0, -1.0):
            c1 = add(p1, left(t1), s1 * r1)
            D = sub(c1, c0)
            d = hypot(D[0], D[1])
            k = s1 * r1 - s0 * r0  # the straight's offset between the two centres
            if d < 1e-9 or abs(k) > d:
                continue
            th = atan2(D[1], D[0]) - asin(k / d)
            h = (cos(th), sin(th))
            q0, q1 = add(c0, left(h), -s0 * r0), add(c1, left(h), -s1 * r1)
            out.append([_arc_between(c0, r0, s0, p0, q0), Seg(q0, q1), _arc_between(c1, r1, s1, q1, p1)])
    return out


def _arc_between(c: Point2D, r: float, s: float, a: Point2D, b: Point2D) -> Arc:
    """The arc about `c` from `a` to `b`, turning left (`s` = 1) or right (-1)."""
    th0, th1 = atan2(a[1] - c[1], a[0] - c[0]), atan2(b[1] - c[1], b[0] - c[0])
    sweep = (s * (th1 - th0)) % (2 * pi)
    if sweep > 2 * pi - 1e-9:
        sweep = 0.0
    return Arc(c, r, th0, s * sweep)
