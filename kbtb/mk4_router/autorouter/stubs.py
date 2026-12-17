"""Controller approach stubs: matrix lines extended toward, not into, the controller.

Each net's matrix copper ends at a `Port` out in the key field (a ribbon lane end, a
row's innermost pad). Its stub carries on from there at full width and turns in one wide
arc onto the 45-degree heading nearest the bearing to its controller pin, as seen from
where it lands, without turning past it (nor more than 135 degrees in all). Only then does
it narrow to pin width; a short tail later it stops. The rest is hand routing.

Stubs already running side by side at full-width pitch (a ribbon's ends) turn together as
one `Bus`, concentric through the turn; every other stub swoops alone. After the turn
the lanes S-bend in to pin pitch, each narrowing as fast as the gap to its neighbour
closes, and the bus ends square. Buses that
cannot be laid split up.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from math import atan2, radians

from kbtb.mk4_router.autorouter.bus import (
    Bus,
    Keepin,
    Port,
    Ramp,
    RoutingResult,
    Rules,
    arc_end,
    lane_offset,
    lay_bus,
    turn_shape,
)
from kbtb.mk4_router.autorouter.geom import Arc, Path, Piece, Seg, add, ang, at_width, biarc, dot, left, rot, sub, wrap
from kbtb.mk4_router.autorouter.ir import Obstacle, Point2D, StubStyle


def _heading(st: Port, pin: Point2D, straight: float = 2.5, radius: float = 5.0) -> float:
    """The 45-degree heading (turning at most 135 degrees) closest to the pin bearing as seen
    from where the stub would land on it (after `straight` and an arc of `radius`), among
    those that do not turn past that bearing. If none qualifies, because the turn needed
    is smaller than any 45-degree step, the nearest heading."""
    assert st.heading is not None
    tangent = ang(st.heading)
    fits, nearest = [], []
    for k in range(8):
        h = k * 45.0
        turn = wrap(h - tangent)
        if abs(turn) > 135.0 + 1e-9:
            continue
        if abs(turn) < 1e-9:
            land = add(st.point, st.heading, straight)
        else:
            land = arc_end(turn_shape(st, rot((1.0, 0.0), h), radius, straight)[1])
        bearing = ang((pin[0] - land[0], pin[1] - land[1]))
        need = wrap(bearing - tangent)
        miss = abs(wrap(bearing - h))
        nearest.append((miss, h))
        # Between where the line is going and the pin: turning toward it, not past it.
        if turn * need >= 0 and abs(turn) <= abs(need) + 1e-6:
            fits.append((miss, h))
    return min(fits or nearest)[1]


def _same_dir(a: Point2D | None, b: Point2D | None) -> bool:
    return a is not None and b is not None and dot(a, b) > 0.99996  # within half a degree


def _groups(starts: Sequence[Port], pins: dict[str, Point2D], style: StubStyle) -> list[tuple[int, list[Port]]]:
    """Buses: runs of stubs on one heading that already travel side by side, same direction
    and evenly spaced at full-width pitch (a ribbon's ends). Every other stub is its own."""
    by_heading: dict[int, list[Port]] = {}
    for st in starts:
        by_heading.setdefault(round(_heading(st, pins[st.net])) % 360, []).append(st)
    groups: list[tuple[int, list[Port]]] = []
    for hd, sts in by_heading.items():
        while sts:
            first = sts[0]
            assert first.heading is not None
            pitch = first.width + style.gap_wide
            run = sorted(
                (st for st in sts if _same_dir(st.heading, first.heading) and st.layer == first.layer),
                key=lambda st: lane_offset(st.point, first.heading),  # type: ignore[arg-type]
            )
            i = run.index(first)
            lo = hi = i

            def spaced(a: Port, b: Port) -> bool:
                gap = lane_offset(b.point, first.heading) - lane_offset(a.point, first.heading)  # type: ignore[arg-type]
                along = dot(b.point, first.heading) - dot(a.point, first.heading)  # type: ignore[arg-type]
                return abs(gap - pitch) < 1e-3 and abs(along) < 1e-3

            while lo > 0 and spaced(run[lo - 1], run[lo]):
                lo -= 1
            while hi < len(run) - 1 and spaced(run[hi], run[hi + 1]):
                hi += 1
            groups.append((hd, run[lo : hi + 1]))
            sts = [st for st in sts if st not in run[lo : hi + 1]]
    return sorted(groups, key=lambda kv: (-len(kv[1]), kv[0]))


def _lay_group(
    group: list[Port],
    d: Point2D,
    R: float,
    obstacles: Sequence[Obstacle],
    keepin: Keepin,
    rules: Rules,
    style: StubStyle,
) -> RoutingResult | None:
    """One bus at centre radius `R`: the stubs carry on side by side as they are, turn
    together on concentric arcs onto heading `d`, then S-bend in to pin pitch, narrowing
    on the way, and end square. None if the turn is too tight for the inner lane."""
    t0 = group[0].heading
    assert t0 is not None
    width = max(st.width for st in group)
    n = len(group)
    sts = sorted(group, key=lambda st: lane_offset(st.point, t0))
    lanes = [lane_offset(st.point, t0) for st in sts]
    c = sum(lanes) / n  # centre line offset
    rel = [o - c for o in lanes]
    s0 = dot(sts[0].point, t0)  # they all start square
    A = add((s0 * t0[0], s0 * t0[1]), left(t0), c)
    turn = wrap(ang(d) - ang(t0))
    prims: list = [Seg(add(A, t0, -1.0), A)]
    if abs(turn) > 0.5:
        side = 1.0 if turn > 0 else -1.0
        if R - max(side * r for r in rel) < style.min_lane_radius:
            return None
        C = add(A, left(t0), side * R)
        prims.append(Arc(C, R, atan2(A[1] - C[1], A[0] - C[0]), radians(turn)))
    bus = Bus(
        nets=tuple(st.net for st in sts),
        centre=Path(prims),
        offsets=tuple(rel),
        layers=tuple(st.layer for st in sts),
        width=width,
    )

    def ramp_for(j: int, lane: Path, obs: list[Obstacle]) -> Ramp | None:
        return Ramp([], 1.0)  # each stub starts on its lane, 1 mm along it

    # After the turn: S-bend in to pin pitch, narrowing as the lanes close up, then the tail.
    shifts = [(j - (n - 1) / 2) * style.pitch - rel[j] for j in range(n)]
    squeeze = max(style.squeeze_min, style.squeeze_ratio * max(abs(x) for x in shifts))
    allowed = squeeze_widths(rel, shifts, squeeze, width, style)

    def exit_for(j: int, end: Port) -> list[Piece]:
        e2 = add(add(end.point, d, squeeze), left(d), shifts[j])
        bend = Path((biarc(end.point, d, e2, d) if abs(shifts[j]) > 1e-6 else None) or [Seg(end.point, e2)])
        out: list[Piece] = []
        L, w = bend.length, width
        for i in range(style.taper_steps):
            a, b = L * i / style.taper_steps, L * (i + 1) / style.taper_steps
            ua, ub = (dot(sub(bend.point(x), end.point), d) / squeeze for x in (a, b))
            w = min(w, allowed(ua, ub))
            out += at_width(bend.sub(a, b).prims, w)
        return out + at_width([Seg(e2, add(e2, d, style.tail))], style.width_end)

    return lay_bus(bus, ramp_for, obstacles, keepin, rules, stop_on_problem=True, exit_for=exit_for)


def s_profile(shift: float, length: float) -> Callable[[float], float]:
    """How far across (0..1) an S of `shift` sideways over `length` is at fraction `u` along:
    the equal-chord biarc's two arcs, which every lane of a squeeze follows, scaled."""
    if abs(shift) < 1e-9:
        return lambda u: 2 * u * u if u < 0.5 else 1 - 2 * (1 - u) ** 2
    s = abs(shift)
    r = (length * length + s * s) / (4 * s)

    def f(u: float) -> float:
        x = min(max(u, 0.0), 1.0) * length
        if x <= length / 2:
            return (r - (r * r - x * x) ** 0.5) / s
        return 1 - (r - (r * r - (length - x) ** 2) ** 0.5) / s

    return f


def squeeze_widths(
    rel: list[float], shifts: list[float], squeeze: float, width: float, style: StubStyle
) -> Callable[[float, float], float]:
    """The widest trace that keeps its gap to the next lane over a stretch of the squeeze,
    given as fractions `(ua, ub)` of its length. All lanes bend alike (the widest bend sets
    the slant), so neighbours close from their starting pitch to pin pitch together."""
    if len(rel) < 2:  # a lone stub just narrows along it
        return lambda ua, ub: width + (style.width_end - width) * min(1.0, ub)
    sep0 = min(b - a for a, b in zip(rel, rel[1:]))
    shift = max(shifts, key=abs)
    f = s_profile(shift, squeeze)
    table = []
    for i in range(65):
        u, du = i / 64, 1e-4
        slope = shift * (f(min(1.0, u + du)) - f(max(0.0, u - du))) / (2 * du * squeeze)
        perp = (sep0 + (style.pitch - sep0) * f(u)) / (1 + slope * slope) ** 0.5 - 0.005
        table.append((u, style.widest_for(perp)))

    def allowed(ua: float, ub: float) -> float:
        near = [w for u, w in table if ua - 0.02 <= u <= ub + 0.02]
        return max(style.width_end, min([width, *near]))

    return allowed


def _aim_miss(group: list[Port], laid: RoutingResult, d: Point2D, pins: dict[str, Point2D], style: StubStyle) -> float:
    """How far off the heading (degrees) the worst stub's pin lies, seen from where it ends;
    a pin less than `short_of` ahead counts as missed entirely."""
    worst = 0.0
    for st in group:
        end, pin = next(e.point for e in laid.ends if e.net == st.net), pins[st.net]
        v = (pin[0] - end[0], pin[1] - end[1])
        if dot(d, v) < style.short_of:
            return 180.0
        worst = max(worst, abs(wrap(ang(v) - ang(d))))
    return worst


def route_stubs(
    starts: Sequence[Port],
    pins: dict[str, Point2D],
    obstacles: Sequence[Obstacle],
    keepin: Keepin,
    class_margins: dict[str, float],
    style: StubStyle = StubStyle(),
) -> RoutingResult:
    """Extend each start toward `pins[start.net]` (see the module docstring)."""
    res = RoutingResult()
    rules = Rules(class_margins, style.gap_at)
    done: list[Obstacle] = []
    retried: set[str] = set()
    queue = _groups(starts, pins, style)
    while queue:
        hd, group = queue.pop(0)
        d = rot((1.0, 0.0), hd)
        reasons: list[str] = []
        chosen = None
        tried: list[tuple[float, float, RoutingResult]] = []
        # The widest turn after which every pin still lies ahead within 45 degrees of the
        # heading; failing that, the one that misses least.
        for R in style.radii:
            laid = _lay_group(group, d, R, [*obstacles, *done], keepin, rules, style)
            if laid is None:
                continue
            if laid.problems:
                reasons.append(f"R{R}: {laid.problems[0]}")
                continue
            miss = _aim_miss(group, laid, d, pins, style)
            if miss <= 45.0:
                chosen = laid
                break
            tried.append((miss, -R, laid))
        if chosen is None and tried:
            chosen = min(tried, key=lambda t: t[:2])[2]
        if chosen is None:
            if len(group) > 1:
                # Split off the stub whose natural lane is furthest from the others.
                nats = sorted(lane_offset(st.point, d) for st in group)
                med = nats[len(nats) // 2]
                odd = max(group, key=lambda st: abs(lane_offset(st.point, d) - med))
                queue.insert(0, (hd, [st for st in group if st is not odd]))
                queue.insert(1, (hd, [odd]))
                continue
            st = group[0]
            assert st.heading is not None
            alt = hd - 45 if wrap(hd - ang(st.heading)) > 0 else hd + 45
            if st.net not in retried and abs(wrap(alt - ang(st.heading))) <= 135.0:
                retried.add(st.net)  # one more go on the neighbouring heading
                queue.append((alt % 360, group))
                continue
            res.problems.append(f"stub {st.net.split('/')[-1]} ({hd} deg): {'; '.join(reasons[-3:])}")
            continue
        done += chosen.copper
        res.merge(chosen)
    return res
