"""`route`: run a `RoutingProblem`'s passes in order.

Each pass routes around the board's obstacles and the copper of every pass before it, and
leaves `Port`s where its copper ends; a later pass names those as `NetEnd`s.
"""

from __future__ import annotations

import dataclasses
from math import hypot

from kbtb.mk4_router.autorouter.bundle import route_bundle
from kbtb.mk4_router.autorouter.bus import Keepin, Rules
from kbtb.mk4_router.autorouter.fanin import _buses as fanin_buses
from kbtb.mk4_router.autorouter.fanin import fan_out, route_fanin
from kbtb.mk4_router.autorouter.geom import arrival_heading, unit
from kbtb.mk4_router.autorouter.ir import (
    Connect,
    Fanin,
    NetEnd,
    Obstacle,
    Pass,
    Port,
    Ribbon,
    RoutingProblem,
    RoutingResult,
    Stitch,
    Trunks,
)
from kbtb.mk4_router.autorouter.ribbon import route_ribbon
from kbtb.mk4_router.autorouter.router import route_trunks
from kbtb.mk4_router.autorouter.stitch import route_stitch
from kbtb.mk4_router.autorouter.stubs import route_stubs


def route(problem: RoutingProblem) -> RoutingResult:
    """All of `problem.passes`, in order, as one result."""
    keepin = Keepin(problem.outline, problem.edge_margin)
    obstacles: list[Obstacle] = list(problem.obstacles)
    out = RoutingResult()
    for p in problem.passes:
        part = _run(p, problem, keepin, obstacles, out)
        obstacles += part.copper
        out.merge(part)
    return out


def _run(
    p: Pass, problem: RoutingProblem, keepin: Keepin, obstacles: list[Obstacle], done: RoutingResult
) -> RoutingResult:
    if isinstance(p, Ribbon):
        return route_ribbon(p, keepin, obstacles, problem.class_margins)
    if isinstance(p, Trunks):
        return route_trunks(dataclasses.replace(problem, obstacles=obstacles, passes=[p]))
    if isinstance(p, Fanin):
        return _fanin(p, problem, keepin, obstacles, done)
    if isinstance(p, Connect):
        return _connect(p, problem, keepin, obstacles)
    if isinstance(p, Stitch):
        return route_stitch(p, problem.outline, obstacles, done)
    raise TypeError(f"unknown pass: {p!r}")


def _fanin(
    p: Fanin, problem: RoutingProblem, keepin: Keepin, obstacles: list[Obstacle], done: RoutingResult
) -> RoutingResult:
    pins = {pin.net: pin for pin in p.pins}
    res = RoutingResult()
    starts: list[Port] = []
    prefer: dict[str, tuple[float, float]] = {}  # the way earlier copper arrives at a bare pad
    for st in p.starts:
        if isinstance(st, NetEnd):
            ends = [e for e in done.ends if e.net == st.net]
            if not ends:
                res.problems.append(f"fan-in {st.net.split('/')[-1]}: no copper ends to start from")
                continue
            e = min(ends, key=lambda e: hypot(e.point[0] - st.near[0], e.point[1] - st.near[1]))
            starts.append(dataclasses.replace(e, width=st.width))
            continue
        if st.heading is None:
            pin = pins[st.net].point
            prefer[st.net] = arrival_heading(done.prims, st.net, st.point) or unit(
                (pin[0] - st.point[0], pin[1] - st.point[1])
            )
        starts.append(st)

    # In the pins' order, not a set's: the output must not depend on string hashing.
    targets = {n: pin for n, pin in pins.items() if pin.heading is not None}
    routable = set(targets)
    style = p.style
    avoid = list(obstacles)
    if style.spread and starts:
        # Widen every side of pins into an even full-width bus, then route to its far end.
        width = max(s.width for s in starts)
        rules = Rules(problem.class_margins, style.gap_at)
        units = [[s.net for s in g] for g in fanin_buses(starts, targets, style) if len(g) > 1]
        aims = {s.net: s.point for s in starts}
        out, spread = fan_out(
            list(targets.values()), units, width, width + style.gap_wide, avoid, keepin, rules, style, aims
        )
        res.merge(out)
        avoid += out.copper
        targets.update(spread)
        style = dataclasses.replace(style, width_end=width, gap=style.gap_wide, escape=0.0)
    fanned, failed = route_fanin(
        [s for s in starts if s.net in routable],
        targets,
        avoid,
        keepin,
        problem.class_margins,
        prefer=prefer,
        style=style,
    )
    res.merge(fanned)
    rest = failed + [s for s in starts if s.net not in routable]
    rest = [dataclasses.replace(s, heading=prefer[s.net]) if s.heading is None else s for s in rest]
    if rest:
        res.merge(
            route_stubs(
                rest,
                {n: pin.point for n, pin in targets.items()},
                [*avoid, *fanned.copper],
                keepin,
                problem.class_margins,
                style=p.stubs,
            )
        )
    return res


def _connect(p: Connect, problem: RoutingProblem, keepin: Keepin, obstacles: list[Obstacle]) -> RoutingResult:
    if p.bundle and len(p.pairs) > 1:
        rules = Rules(problem.class_margins, p.style.gap_at)
        laid = route_bundle(p.pairs, obstacles, keepin, rules, p.style)
        if laid is not None:
            return laid
    res = RoutingResult()
    avoid = list(obstacles)
    for a, b in p.pairs:
        prefer = {}
        if a.heading is None:
            prefer[a.net] = unit((b.point[0] - a.point[0], b.point[1] - a.point[1]))
        style = dataclasses.replace(p.style, width_end=a.width)
        laid, _ = route_fanin([a], {a.net: b}, avoid, keepin, problem.class_margins, prefer=prefer, style=style)
        laid.problems = [q.replace("fan-in", "connect", 1) for q in laid.problems]
        res.merge(laid)
        avoid += laid.copper
    return res
