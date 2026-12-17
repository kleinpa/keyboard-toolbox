"""Ribbons: a bus planned around a row of keys, joined by nets one by one from their pads.

The bundle is planned as one fat trace: a visibility A* path (kept clear of `walls`,
typically the keys the ribbon runs beneath), smoothed with the largest clear fillets. That
centre line and evenly spaced lane offsets make the `Bus`.

Lane 0 sits farthest from the walls and joins first; each later net joins on the wall side
of the bundle, so its biarc on-ramp never crosses a lane that already exists.
"""

from __future__ import annotations

from math import hypot

import shapely.geometry
import shapely.prepared

from kbtb.mk4_router.autorouter.bus import Bus, Keepin, Port, Ramp, RoutingResult, Rules, biarc_ramp, lay_bus
from kbtb.mk4_router.autorouter.geom import (
    Path,
    Piece,
    Prim,
    arc_through,
    at_width,
    class_margin,
    clear_line,
    copper_obstacles,
    fillet_corners,
    left,
    length,
    point_at,
    sample_prim,
    tangent_at,
    to_routed,
)
from kbtb.mk4_router.autorouter.ir import Obstacle, Point2D, Ribbon, RoutedPoly, RoutedSegment
from kbtb.mk4_router.autorouter.router import visibility_path
from kbtb.mk4_router.autorouter.stubs import s_profile
from kbtb.teardrop import make_teardrop_poly


def route_ribbon(
    rb: Ribbon,
    keepin: Keepin,
    obstacles: list[Obstacle],
    class_margins: dict[str, float],
) -> RoutingResult:
    """Plan and lay one ribbon. Obstacles on other layers are ignored."""
    n = len(rb.sources)
    layer_obs = [o for o in obstacles if o.layer == rb.layer]
    wall_obs = [Obstacle(rb.layer, "", w, "hole", w.bounds) for w in rb.walls]
    span = (n - 1) * rb.lane_pitch
    bus_hw = span / 2 + rb.width / 2
    bus_int = keepin(bus_hw)
    bus_obs = layer_obs + wall_obs

    p_start = (rb.start[0] + rb.start_down[0] * span / 2, rb.start[1] + rb.start_down[1] * span / 2)
    p_end = (rb.end[0] + rb.end_down[0] * span / 2, rb.end[1] + rb.end_down[1] * span / 2)
    p_pre = (p_end[0] - rb.end_dir[0] * 3.0, p_end[1] - rb.end_dir[1] * 3.0)

    path = None
    for slack in (0.8, 0.5, 0.25, 0.12):
        path = visibility_path(
            p_start,
            p_pre,
            board_interior=bus_int,
            prep_interior=shapely.prepared.prep(bus_int),
            foreign_obs=bus_obs,
            half_w=bus_hw,
            class_margins=class_margins,
            default_spacing=rb.spacing,
            max_detour_ratio=1.6,
            corridor=14.0,
            vertex_slack=slack,
        )
        if path is not None:
            break
    if path is None:
        return RoutingResult(problems=[f"ribbon {[t.net for t in rb.sources]}: no clear path for the bundle"])

    bus_margin = class_margin(class_margins, rb.spacing)
    centre = fillet_corners(
        [*path, p_end],
        min_r=span / 2 + 0.8,
        max_r=40.0,
        is_clear=lambda pts: clear_line(pts, bus_hw, bus_int, bus_obs, bus_margin),
    )

    # Lane j sits (n-1-j) pitches from the wall side.
    side = 1.0 if left(rb.end_dir)[0] * rb.end_down[0] + left(rb.end_dir)[1] * rb.end_down[1] > 0 else -1.0
    bus = Bus(
        nets=tuple(t.net for t in rb.sources),
        centre=centre,
        offsets=tuple(side * ((n - 1) / 2 - j) * rb.lane_pitch for j in range(n)),
        layers=(rb.layer,) * n,
        width=rb.width,
    )
    rules = Rules(class_margins, lambda w: rb.spacing)
    min_join = [0.0] * n

    def ramp_for(j: int, lane: Path, obs: list[Obstacle]) -> Ramp | None:
        src = rb.sources[j]
        s_pad = lane.project(src.point)
        ramp = biarc_ramp(
            src,
            lane,
            max(min_join[j], s_pad - 2.0),
            s_pad + 14.0,
            rb.width,
            lambda pieces: rules.clear(pieces, keepin, obs),
        )
        if ramp is None:
            return None
        # Later lanes must join past where this ramp crosses their track.
        pts = [q for p, _ in ramp.pieces for q in sample_prim(p, 0.3)]
        zone = shapely.geometry.LineString(pts).buffer(rb.width + rb.spacing + 0.05)
        for k in range(j + 1, n):
            other = bus.lane(k)
            s = min_join[k]
            while s < other.length:
                if zone.contains(shapely.geometry.Point(other.point(s))):
                    min_join[k] = s + 0.3
                s += 0.25
        td = make_teardrop_poly(src.point, tangent_at(ramp.pieces[0][0], 0.0), rb.pad_radius, rb.width)
        if td:
            ramp.polys.append(RoutedPoly(src.net, td, rb.layer))
        return ramp

    if rb.hug and n > 1:
        hugged = _lay_hugging(rb, centre, side, layer_obs, keepin, rules)
        if hugged is not None:
            return hugged
    res = lay_bus(bus, ramp_for, layer_obs, keepin, rules)
    res.problems = [f"ribbon lane {p}" for p in res.problems]
    return res


class _Steps:
    """Lane geometry of a hugging ribbon. The lanes present sit `pitch` apart, square off
    one reference curve: the centre line offset to the wall-side slot `W`, plus `pitch` more
    (away from the walls) for each later net that has joined. Each such step is a long, low
    S across the whole stretch from `after` past the join before to `lead` short of its own,
    so the ribbon widens gradually rather than jogging."""

    def __init__(self, centre: Path, side: float, W: float, pitch: float, after: float, lead: float):
        self.centre, self.side, self.W, self.pitch = centre, side, W, pitch
        self.after, self.lead = after, lead

    def spans(self, joins: list[float]) -> list[tuple[float, float]]:
        """Where each step (for joins after the first) happens."""
        return [(a + self.after, b - self.lead) for a, b in zip(joins, joins[1:])]

    def _shift(self, s: float, joins: list[float]) -> float:
        d = 0.0
        for a, b in self.spans(joins):
            d += self.pitch * (0.0 if s <= a else 1.0 if s >= b else s_profile(self.pitch, b - a)((s - a) / (b - a)))
        return d

    def _ref(self, s: float, joins: list[float]) -> Point2D:
        p, n = self.centre.point(s), left(self.centre.tangent(s))
        o = self.W + self.side * self._shift(s, joins)
        return (p[0] + n[0] * o, p[1] + n[1] * o)

    def point(self, j: int, s: float, joins: list[float]) -> Point2D:
        """Lane `j` at station `s` (of the centre line)."""
        du = 1e-4
        a, b = self._ref(max(0.0, s - du), joins), self._ref(min(self.centre.length, s + du), joins)
        m = hypot(b[0] - a[0], b[1] - a[1])
        n = left(((b[0] - a[0]) / m, (b[1] - a[1]) / m))
        q, o = self._ref(s, joins), -self.side * j * self.pitch
        return (q[0] + n[0] * o, q[1] + n[1] * o)

    def lane(self, j: int, joins: list[float], s0: float, s1: float) -> list[Prim]:
        """Lane `j` from station `s0` to `s1`: offsets of the centre line where no step is
        under way, fitted arcs through each step."""
        cuts = sorted({s0, s1, *(x for ab in self.spans(joins) for x in ab if s0 < x < s1)})
        out: list[Prim] = []
        for a, b in zip(cuts, cuts[1:]):
            mid = (a + b) / 2
            stepping = any(x <= mid <= y for x, y in self.spans(joins))
            if not stepping:
                o = self.W + self.side * (self._shift(mid, joins) - j * self.pitch)
                out += self.centre.sub(a, b).offset(o).prims
                continue
            k = max(12, int((b - a) / 0.75))
            for i in range(k):
                u0, u1 = a + (b - a) * i / k, a + (b - a) * (i + 1) / k
                out.append(
                    arc_through(self.point(j, u0, joins), self.point(j, (u0 + u1) / 2, joins), self.point(j, u1, joins))
                )
        return out


def _lay_hugging(
    rb: Ribbon, centre: Path, side: float, obstacles: list[Obstacle], keepin: Keepin, rules: Rules
) -> RoutingResult | None:
    """Lay `rb` hugging the walls (see `_Steps`); None if any net cannot join that way."""
    n = len(rb.sources)
    pitch = rb.lane_pitch
    min_step = max(3.0, 4 * pitch)  # the shortest a step may be
    steps = _Steps(centre, side, -side * (n - 1) / 2 * pitch, pitch, after=1.0, lead=1.5)
    top = centre.offset(steps.W)
    joins: list[float] = []
    ramps: list[Ramp] = []
    ramp_copper: list[Obstacle] = []

    def on_centre(s_top: float) -> float:
        """A station along `top` as the same place's station along `centre` (an offset
        arc is shorter or longer than its original by the ratio of their radii)."""
        i, ls = top._locate(s_top)
        return centre.starts[i] + ls * length(centre.prims[i]) / length(top.prims[i])

    def station(q: Point2D) -> float:
        s = top.project(q)
        lo, hi = max(0.0, s - 0.3), min(top.length, s + 0.3)
        best = min(
            (
                hypot(top.point(lo + (hi - lo) * i / 60)[0] - q[0], top.point(lo + (hi - lo) * i / 60)[1] - q[1]),
                lo + (hi - lo) * i / 60,
            )
            for i in range(61)
        )
        return best[1]

    for k, src in enumerate(rb.sources):
        foreign = [o for o in obstacles if o.net != src.net] + [o for o in ramp_copper if o.net != src.net]
        cache: dict[float, list[Obstacle]] = {}

        def lanes_before(s: float) -> list[Obstacle]:
            key = round(s, 2)
            if key not in cache:
                js = [*joins, s]
                cache[key] = [
                    o
                    for j in range(k)
                    for o in copper_obstacles(
                        at_width(steps.lane(j, js, joins[j], min(centre.length, s + 1.0)), rb.width),
                        rb.sources[j].net,
                        rb.layer,
                    )
                ]
            return cache[key]

        def is_clear(pieces: list[Piece]) -> bool:
            if not rules.clear(pieces, keepin, foreign):
                return False
            last = pieces[-1][0]
            return k == 0 or rules.clear(pieces, keepin, lanes_before(on_centre(station(point_at(last, length(last))))))

        s_pad = top.project(src.point)
        s_min = top.project(centre.point(joins[-1])) + steps.after + min_step + steps.lead if joins else 0.0
        ramp = biarc_ramp(src, top, max(s_min, s_pad - 2.0), s_pad + 14.0, rb.width, is_clear)
        if ramp is None:
            return None
        joins.append(on_centre(ramp.s_join))
        td = make_teardrop_poly(src.point, tangent_at(ramp.pieces[0][0], 0.0), rb.pad_radius, rb.width)
        if td:
            ramp.polys.append(RoutedPoly(src.net, td, rb.layer))
        ramps.append(ramp)
        ramp_copper += copper_obstacles(ramp.pieces, src.net, rb.layer)

    res = RoutingResult()
    laid: list[Obstacle] = []
    for j, (src, ramp) in enumerate(zip(rb.sources, ramps)):
        lane = at_width(steps.lane(j, joins, joins[j], centre.length), rb.width)
        obs = [o for o in [*obstacles, *laid] if o.net != src.net]
        if not rules.clear(lane, keepin, obs):
            return None
        pieces = ramp.pieces + lane
        for p in to_routed(pieces, src.net, rb.layer):
            (res.segments if isinstance(p, RoutedSegment) else res.arcs).append(p)
        res.polys += ramp.polys
        copper = copper_obstacles(pieces, src.net, rb.layer)
        laid += copper
        res.copper += copper
        end = lane[-1][0]
        res.ends.append(Port(src.net, point_at(end, length(end)), tangent_at(end, length(end)), rb.layer, rb.width))
    return res
