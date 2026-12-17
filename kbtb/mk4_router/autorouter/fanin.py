"""Controller fan-in: matrix lines routed all the way into their controller pins.

A controller's pins along one side of its package are the far end of a bus: lanes at pin
pitch, all leaving the package square. Each net's matrix copper ends at a `Port` out in
the key field (a ribbon lane end, a row's innermost pad), so every connection is bus end to
bus end: a ribbon's lanes to a run of neighbouring pins, a lone row to one pin.

Each bus goes in one smooth move: from its start it turns on one arc, runs straight at
whatever angle lines it up, and turns on a second arc into the pins, then straight in.
Straight after the first turn the lanes S-bend in from their starting pitch to the pins'
spacing, narrowing to pin width as their gaps close. Radii are searched for the cheapest
clear shape (length plus a charge for tight bending), so the swoops stay as wide as the
board allows. Buses that cannot be laid split up; nets that still fail are returned.
"""

from __future__ import annotations

from collections.abc import Sequence
from math import acos, atan2, cos, degrees, pi, radians, sin, tan

from kbtb.mk4_router.autorouter.bus import Bus, Keepin, Port, Ramp, RoutingResult, Rules, lane_offset, lay_bus
from kbtb.mk4_router.autorouter.geom import (
    Path,
    Piece,
    Seg,
    add,
    arc_through,
    at_width,
    copper_obstacles,
    csc_paths,
    dot,
    left,
    length,
    offset_prim,
    sub,
    taper,
    to_routed,
)
from kbtb.mk4_router.autorouter.ir import FaninStyle, Obstacle, Point2D, RoutedSegment
from kbtb.mk4_router.autorouter.stubs import s_profile, squeeze_widths


def _same_dir(a: Point2D | None, b: Point2D | None) -> bool:
    return a is not None and b is not None and dot(a, b) > 0.99996


def _buses(starts: Sequence[Port], pins: dict[str, Port], style: FaninStyle) -> list[list[Port]]:
    """Ribbon ends (side by side at full-width pitch, same direction, square) whose pins are
    neighbours on one side, in the same order; every other start on its own."""
    left_over = list(starts)
    out: list[list[Port]] = []
    while left_over:
        first = left_over[0]
        t0 = first.heading
        run = [first]
        if t0 is not None:
            pitch = first.width + style.gap_wide
            mates = sorted(
                (st for st in left_over if _same_dir(st.heading, t0) and st.layer == first.layer),
                key=lambda st: lane_offset(st.point, t0),
            )
            i = mates.index(first)
            lo = hi = i

            def spaced(a: Port, b: Port) -> bool:
                gap = lane_offset(b.point, t0) - lane_offset(a.point, t0)
                along = dot(b.point, t0) - dot(a.point, t0)
                return (
                    abs(gap - pitch) < 1e-3
                    and abs(along) < 1e-3
                    and _same_dir(pins[a.net].heading, pins[b.net].heading)
                )

            while lo > 0 and spaced(mates[lo - 1], mates[lo]):
                lo -= 1
            while hi < len(mates) - 1 and spaced(mates[hi], mates[hi + 1]):
                hi += 1
            run = mates[lo : hi + 1]
        out.append(run)
        left_over = [st for st in left_over if st not in run]
    return sorted(
        out,
        key=lambda g: (-len(g), min(dot(sub(pins[s.net].point, s.point), sub(pins[s.net].point, s.point)) for s in g)),
    )


def _lane_order(group: list[Port]) -> list[Port]:
    t0 = group[0].heading
    return group if t0 is None else sorted(group, key=lambda st: lane_offset(st.point, t0))


def _in_order(group: list[Port], pins: dict[str, Port]) -> bool:
    """Lanes keep their side-to-side order from start to pins (no crossing)."""
    t0 = group[0].heading
    if t0 is None:
        return True
    t1 = tuple(-v for v in pins[group[0].net].heading)
    by_start = sorted(group, key=lambda st: lane_offset(st.point, t0))
    by_pin = sorted(group, key=lambda st: lane_offset(pins[st.net].point, t1))  # type: ignore[arg-type]
    return by_start == by_pin


def _candidates(group: list[Port], pins: dict[str, Port], prefer: dict[str, Point2D], style: FaninStyle):
    """Bus shapes for `group`, cheapest first: (cost, (start centre, start heading, arc,
    straight, arc)). A bare pad (no heading) may be left in any of `style.directions`."""
    sts = group
    out_dir = pins[sts[0].net].heading
    t1 = (-out_dir[0], -out_dir[1])
    ends = [add(pins[st.net].point, out_dir, style.escape) for st in sts]
    P = (sum(e[0] for e in ends) / len(ends), sum(e[1] for e in ends) / len(ends))
    o = [dot(sub(e, P), left(t1)) for e in ends]  # lane offsets arriving at the pins

    pref = prefer.get(sts[0].net) if sts[0].heading is None else None
    if sts[0].heading is not None:
        heads = [sts[0].heading]
    else:  # straight on first (no kink), then every other way
        heads = [pref] if pref is not None else []
        heads += [
            (cos(2 * pi * k / style.directions), sin(2 * pi * k / style.directions)) for k in range(style.directions)
        ]
    t_ref = heads[0]
    rel_abs = [lane_offset(st.point, t_ref) for st in sts]
    c0 = sum(rel_abs) / len(sts)
    rel = [x - c0 for x in rel_abs]
    shifts = [o[j] - rel[j] for j in range(len(sts))]
    squeeze = max(style.taper_len, style.squeeze_ratio * max(abs(x) for x in shifts))

    cands = []
    for t0 in heads:
        kink = acos(max(-1.0, min(1.0, dot(t0, pref)))) if pref is not None else 0.0
        s0 = dot(sts[0].point, t0)
        A = add((s0 * t0[0], s0 * t0[1]), left(t0), sum(lane_offset(st.point, t0) for st in sts) / len(sts))
        for r0 in style.radii_start:
            for r1 in style.radii_pins:
                for prims in csc_paths(A, t0, r0, P, t1, r1):
                    a0, straight, a1 = prims
                    if length(straight) < squeeze:
                        continue
                    if max(abs(degrees(a.dth)) for a in (a0, a1)) > style.max_turn:
                        continue
                    sg0, sg1 = (1.0 if a.dth >= 0 else -1.0 for a in (a0, a1))
                    if abs(a0.dth) > 1e-6 and r0 - max(sg0 * r for r in rel) < style.min_lane_radius:
                        continue
                    if abs(a1.dth) > 1e-6 and r1 - max(sg1 * x for x in o) < style.min_lane_radius:
                        continue
                    L = sum(length(p) for p in prims)
                    cost = L + style.bend_cost * (abs(a0.dth) / r0 + abs(a1.dth) / r1) + style.kink_cost * kink
                    cands.append((cost, (A, t0, *prims)))
    cands.sort(key=lambda c: c[0])
    return rel, o, shifts, squeeze, cands


def _ring_entry(path: Path, centre: Point2D, radius: float, step: float = 0.1) -> float | None:
    """Station at which `path` first comes within `radius` of `centre`."""
    s = 0.0
    while s <= path.length:
        p = path.point(s)
        if (p[0] - centre[0]) ** 2 + (p[1] - centre[1]) ** 2 <= radius * radius:
            return s
        s += step
    return None


def _lay(group, pins, shape, rel, o, shifts, squeeze, centre, obstacles, keepin, rules, style) -> RoutingResult:
    A, t0, a0, straight, a1 = shape
    sts = group
    width = max(st.width for st in sts)
    h = sub(straight.b, straight.a)
    hl = (h[0] ** 2 + h[1] ** 2) ** 0.5
    h = (h[0] / hl, h[1] / hl)
    bus = Bus(
        nets=tuple(st.net for st in sts),
        centre=Path([Seg(add(A, t0, -1.0), A), a0]),
        offsets=tuple(rel),
        layers=tuple(st.layer for st in sts),
        width=width,
    )
    allowed = squeeze_widths(rel, shifts, squeeze, width, style)

    def ramp_for(j: int, lane: Path, obs: list[Obstacle]) -> Ramp | None:
        return Ramp([], 1.0)  # each net starts on its lane, 1 mm along it

    # Every trace narrows where it crosses the ring `taper_from` around the controller (a
    # bus squeezes in there too, so it must still be on its straight), or as near as fits.
    L_str = length(straight)
    profile = s_profile(max(shifts, key=abs), squeeze)
    if len(sts) > 1:
        s_in = _ring_entry(Path([straight]), centre, style.taper_from)
        s_sq = min(max(0.0, L_str - squeeze if s_in is None else s_in), L_str - squeeze)

    def exit_for(j: int, end: Port) -> list[Piece]:
        last = offset_prim(a1, o[j])
        into_pin = [last]
        if style.escape > 1e-9:
            into_pin.append(Seg(Path([last]).end(), pins[sts[j].net].point))
        if len(sts) == 1:
            full = Path([Seg(end.point, straight.b), *into_pin])
            L = full.length
            s_in = _ring_entry(full, centre, style.taper_from)
            sa = max(0.0, min(L - style.escape - style.taper_len, L if s_in is None else s_in))
            sb = min(L, sa + style.taper_len)
            return [
                *at_width(full.sub(0.0, sa).prims, width),
                *taper(full.sub(sa, sb), width, style.width_end, style.taper_steps),
                *at_width(full.sub(sb, L).prims, style.width_end),
            ]
        # On along the straight to the ring, S-bend in to the pins' spacing, narrowing as the
        # lanes close up ...
        # Every lane follows the same S, scaled by its own shift, so neighbours only ever
        # close in towards their final spacing (separate biarcs would overshoot it slightly).
        e1 = add(end.point, h, s_sq)
        e2 = add(add(e1, h, squeeze), left(h), shifts[j])

        def at(u: float) -> Point2D:
            return add(add(e1, h, u * squeeze), left(h), shifts[j] * profile(u))

        out: list[Piece] = at_width([Seg(end.point, e1)], width) if s_sq > 1e-6 else []
        w, n = width, style.taper_steps
        for i in range(n):
            ua, ub = i / n, (i + 1) / n
            w = min(w, allowed(ua, ub))
            out.append((arc_through(at(ua), at((ua + ub) / 2), at(ub)), w))
        # ... then on along the straight, round the last turn and straight into the pin.
        return out + at_width([Seg(e2, offset_prim(straight, o[j]).b), *into_pin], style.width_end)

    return lay_bus(bus, ramp_for, obstacles, keepin, rules, stop_on_problem=True, exit_for=exit_for)


def route_fanin(
    starts: Sequence[Port],
    pins: dict[str, Port],
    obstacles: Sequence[Obstacle],
    keepin: Keepin,
    class_margins: dict[str, float],
    prefer: dict[str, Point2D] | None = None,
    style: FaninStyle = FaninStyle(),
) -> tuple[RoutingResult, list[Port]]:
    """Route each start into `pins[start.net]` (see the module docstring). A bare pad
    (no heading) is left whichever way is cheapest, turning from `prefer[net]` (the way
    its trunk arrives) at a cost. Returns what was laid and the starts that failed."""
    res = RoutingResult()
    failed: list[Port] = []
    rules = Rules(class_margins, style.gap_at)
    done: list[Obstacle] = []
    xs, ys = [p.point[0] for p in pins.values()], [p.point[1] for p in pins.values()]
    centre = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)  # of the controller, near enough
    queue = _buses(starts, pins, style)
    while queue:
        group = queue.pop(0)
        laid = None
        reasons: list[str] = []
        if _in_order(group, pins):
            group = _lane_order(group)
            rel, o, shifts, squeeze, cands = _candidates(group, pins, prefer or {}, style)
            for _, shape in cands[: style.tries]:
                attempt = _lay(
                    group, pins, shape, rel, o, shifts, squeeze, centre, [*obstacles, *done], keepin, rules, style
                )
                if not attempt.problems:
                    laid = attempt
                    break
                reasons.append(attempt.problems[0])
        if laid is None:
            if len(group) > 1:
                queue[0:0] = [[st] for st in group]
                continue
            failed.append(group[0])
            res.problems.append(f"fan-in {group[0].net.split('/')[-1]}: {'; '.join(reasons[-2:]) or 'no shape'}")
            continue
        done += laid.copper
        res.merge(laid)
    return res, failed


def fan_out(
    pins: Sequence[Port],
    units: Sequence[Sequence[str]],
    width: float,
    pitch: float,
    obstacles: Sequence[Obstacle],
    keepin: Keepin,
    rules: Rules,
    style: FaninStyle,
    aims: dict[str, Point2D] | None = None,
) -> tuple[RoutingResult, dict[str, Port]]:
    """Out of each side of a package as a fan: every pin's trace leaves straight out
    (`style.escape`), then all of a side's lanes widen together, from pin width and spacing
    to `width` at `pitch`, over the same stretch of trace (`style.taper_len`), each on the
    same profile. The lanes of a unit (`units`: nets that go on together as one bus, such
    as a ribbon's) stay parallel; units bend apart onto rays, each aimed (with
    `style.fan_aim`) toward where its nets' traces come from (`aims`, by net), up to
    `style.fan_angle`, never turning less than a unit beside it on the inside, and
    drawing apart from it at least as a gentle fan would (`_MIN_FAN`); a bus goes
    straight out, since tilting it crowds its neighbours with its edge lanes; without aims, from a point behind the pins, the outermost at
    `style.fan_angle`. A fan that is not clear is tried turning half as far, then not at all. Returns the copper and, by net, the
    full-width port each lane ends at. A side that cannot be fanned is laid as parallel
    lanes, and failing that left alone (no ports)."""
    res = RoutingResult()
    spread: dict[str, Port] = {}
    unit_of = {net: i for i, u in enumerate(units) for net in u}
    sides: dict[tuple[float, float, float], list[Port]] = {}
    for pin in pins:
        assert pin.heading is not None
        h = pin.heading
        sides.setdefault((round(h[0], 4), round(h[1], 4), round(dot(pin.point, h), 2)), []).append(pin)
    for side in sides.values():
        h = side[0].heading
        assert h is not None
        side.sort(key=lambda p: dot(p.point, left(h)))
        # Consecutive pins of one unit go together; every other pin is a unit of its own.
        groups: list[list[Port]] = []
        for pin in side:
            u = unit_of.get(pin.net)
            if groups and u is not None and unit_of.get(groups[-1][-1].net) == u:
                groups[-1].append(pin)
            else:
                groups.append([pin])
        for ts in _fan_spreads(groups, h, pitch, style, aims or {}):
            part, ports = _lay_fan(groups, h, ts, width, pitch, obstacles, keepin, rules, style)
            if not part.problems:
                res.merge(part)
                spread.update(ports)
                break
        else:
            res.problems.append(f"fan-out: side of {side[0].net.split('/')[-1]} not clear")
    return res, spread


def _fan_spreads(groups, h, pitch, style, aims: dict[str, Point2D]) -> list[list[float]]:
    """Fans to try, each as every unit's ray (tan of its angle from straight out, positive
    toward `left(h)`): as `fan_out` aims them, then turning half as far, then not at all."""
    n = sum(len(g) for g in groups)
    edge = max((n - 1) / 2 * pitch, 1e-9)
    k = tan(radians(style.fan_angle)) / edge
    cFs, first = [], 0
    for g in groups:
        cFs.append(sum((j - (n - 1) / 2) * pitch for j in range(first, first + len(g))) / len(g))
        first += len(g)
    ts = [k * cF for cF in cFs]  # by place: the outermost at fan_angle
    if style.fan_aim and aims:
        P = _side_centre(groups)
        cap = radians(style.fan_angle)
        for i, g in enumerate(groups):
            if len(g) > 1:  # a bus goes straight out: tilted, its edge lanes crowd its neighbours
                ts[i] = 0.0
                continue
            pts = [aims[p.net] for p in g if p.net in aims]
            if pts:
                v = sub((sum(x for x, _ in pts) / len(pts), sum(y for _, y in pts) / len(pts)), P)
                ts[i] = tan(max(-cap, min(cap, atan2(dot(v, left(h)), dot(v, h)))))
        # Neighbours must still draw apart, if only as a gentle fan does: lanes left
        # parallel at their minimum gap fail by the hair the arcs are fitted to.
        base = [tan(radians(_MIN_FAN)) / edge * cF for cF in cFs]
        ts = [t + b for t, b in zip(_rising([t - b for t, b in zip(ts, base)]), base)]
    if not any(abs(t) > 1e-9 for t in ts):
        return [ts]
    return [ts, [t / 2 for t in ts], [0.0] * len(ts)]


_MIN_FAN = 20.0  # degrees: an aimed fan spreads its neighbours at least as fast as this one (less fails)


def _rising(xs: list[float]) -> list[float]:
    """The nearest non-decreasing sequence (pooling adjacent violators): units further
    toward `left(h)` never turn less that way, so neighbours only draw apart."""
    blocks: list[list[float]] = []  # [sum, count]
    for x in xs:
        blocks.append([x, 1])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] > blocks[-1][0] / blocks[-1][1]:
            s, c = blocks.pop()
            blocks[-1][0] += s
            blocks[-1][1] += c
    return [s / c for s, c in blocks for _ in range(c)]


def _side_centre(groups) -> Point2D:
    pts = [p.point for g in groups for p in g]
    return (sum(x for x, _ in pts) / len(pts), sum(y for _, y in pts) / len(pts))


def _lay_fan(groups, h, ts, width, pitch, obstacles, keepin, rules, style) -> tuple[RoutingResult, dict[str, Port]]:
    """Lay one side's fan, unit `i` onto ray `ts[i]` (see `_fan_spreads`). With `u`
    running 0..1 over the band: a unit's centre moves across by its spread shift on the
    side's one S-profile, plus `t * L * u^2 / 2` (curving smoothly onto its ray); its lanes sit perpendicular
    to that centre at offsets moving on the same profile. So within a unit lanes keep
    exactly the squeeze's spacing, and units only draw apart."""
    P = _side_centre(groups)
    L = style.taper_len
    steps = style.taper_steps
    pins = [p for g in groups for p in g]
    total = len(pins)
    o_pin_all = [dot(sub(p.point, P), left(h)) for p in pins]
    o_side = [(j - (total - 1) / 2) * pitch for j in range(total)]
    shifts_all = [o_side[j] - o_pin_all[j] for j in range(total)]
    f = s_profile(max(shifts_all, key=abs), L)
    allowed = squeeze_widths(o_side, [-x for x in shifts_all], L, width, style)
    ws = [allowed(1 - (i + 1) / steps, 1 - i / steps) for i in range(steps)]
    for i in range(steps - 1, 0, -1):
        ws[i - 1] = min(ws[i - 1], ws[i])  # never narrower further out
    ws = [max(style.width_end, w) for w in ws]
    base = dot(sub(pins[0].point, P), h) + style.escape  # the band starts here, along h

    res = RoutingResult()
    ports: dict[str, Port] = {}
    laid: list[Obstacle] = []
    first = 0
    for g, t in zip(groups, ts):
        n = len(g)
        o_pin, o_full = o_pin_all[first : first + n], o_side[first : first + n]
        first += n
        c, cF = sum(o_pin) / n, sum(o_full) / n

        def centre(u: float, c: float = c, cF: float = cF, t: float = t) -> Point2D:
            return add(add(P, h, base + u * L), left(h), c + (cF - c) * f(u) + t * L * u * u / 2)

        def heading(u: float, centre=centre) -> Point2D:
            du = 1e-5
            a, b = centre(max(0.0, u - du)), centre(min(1.0, u + du))
            v = sub(b, a)
            m = (v[0] ** 2 + v[1] ** 2) ** 0.5
            return (v[0] / m, v[1] / m)

        for j, pin in enumerate(g):
            r0, r1 = o_pin[j] - c, o_full[j] - cF

            def at(u: float, r0: float = r0, r1: float = r1, centre=centre, heading=heading) -> Point2D:
                return add(centre(u), left(heading(u)), r0 + (r1 - r0) * f(u))

            pieces: list[Piece] = at_width([Seg(pin.point, at(0.0))], style.width_end)
            for i in range(steps):
                # Lanes leave the pins at exactly their minimum gap, which then grows only
                # quadratically: fit the first steps finely so no fitted arc cuts inside it.
                parts = 8 if i < 2 else 1
                for q in range(parts):
                    ua, ub = (i + q / parts) / steps, (i + (q + 1) / parts) / steps
                    pieces.append((arc_through(at(ua), at((ua + ub) / 2), at(ub)), ws[i]))
            obs = [o for o in [*obstacles, *laid] if o.layer == pin.layer and o.net != pin.net]
            if not rules.clear(pieces, keepin, obs):
                res.problems.append(f"fan-out {pin.net.split('/')[-1]}: not clear")
                return res, {}
            for r in to_routed(pieces, pin.net, pin.layer):
                (res.segments if isinstance(r, RoutedSegment) else res.arcs).append(r)
            copper = copper_obstacles(pieces, pin.net, pin.layer)
            laid += copper
            res.copper += copper
            ports[pin.net] = Port(pin.net, at(1.0), heading(1.0), pin.layer, width)
    return res, ports
