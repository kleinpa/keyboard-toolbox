"""Buses: nets running side by side in parallel lanes, each joining by its own on-ramp.

A `Bus` is a centre line plus one signed offset per lane, so every lane is an exact offset
of the centre (parallel straights, concentric arcs) and the lanes keep their pitch through
every bend. Nets arrive at `Port`s (where some copper, or a bare pad, ends) and reach
their lane by a ramp that merges tangentially; the bus then carries them to its far end,
where each lane leaves as a new `Port` for whatever comes next.

What differs between buses is only how the centre line is planned and which ramp suits the
sources, so both are pluggable:
  * ribbons (`ribbon.py`) plan the centre around keys with visibility A* and fillets, and
    join bare pads by biarcs (`biarc_ramp`);
  * controller stubs (`stubs.py`) use a straight centre on a 45-degree heading and join
    already-moving copper by a straight-then-arc swing (`turn_ramp`), tapering as they go.
`lay_bus` does the rest for both: lane order, clearance, copper, and the end terminals.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from math import atan2, cos, pi, sin
from typing import Any

from kbtb.mk4_router.autorouter.geom import (
    Arc,
    Path,
    Piece,
    Prim,
    Seg,
    add,
    ang,
    at_width,
    biarc,
    clear_pieces,
    copper_obstacles,
    dot,
    left,
    length,
    point_at,
    rot,
    tangent_at,
    taper,
    to_routed,
    turn_sweep,
    wrap,
)
from kbtb.mk4_router.autorouter.ir import Obstacle, Point2D, Port, RoutedPoly, RoutedSegment, RoutingResult


@dataclass(frozen=True)
class Bus:
    """Lane `j` carries `nets[j]` on `layers[j]`, `offsets[j]` left of `centre`."""

    nets: tuple[str, ...]
    centre: Path
    offsets: tuple[float, ...]
    layers: tuple[str, ...]
    width: float

    def lane(self, j: int) -> Path:
        return self.centre.offset(self.offsets[j])

    def end(self, j: int) -> Port:
        ln = self.lane(j)
        return Port(self.nets[j], ln.end(), ln.tangent(ln.length), self.layers[j], self.width)


@dataclass
class Ramp:
    """A net's way from its terminal onto its lane, merging at lane station `s_join`."""

    pieces: list[Piece]
    s_join: float
    polys: list[RoutedPoly] = field(default_factory=list)


class Keepin:
    """Where a trace centre line may run: the board outline inset by the edge margin plus
    the trace's half width (cached per half width)."""

    def __init__(self, outline: Any, edge_margin: float):
        self.outline = outline
        self.edge_margin = edge_margin
        self._cache: dict[float, Any] = {}

    def __call__(self, half_w: float) -> Any:
        key = round(half_w, 4)
        if key not in self._cache:
            self._cache[key] = self.outline.buffer(-(self.edge_margin + half_w))
        return self._cache[key]


@dataclass(frozen=True)
class Rules:
    """Clearance rules: class margins for non-copper keepouts, `spacing(width)` between copper."""

    class_margins: dict[str, float]
    spacing: Callable[[float], float]

    def clear(self, pieces: Sequence[Piece], keepin: Keepin, obstacles: Sequence[Obstacle]) -> bool:
        by_w: dict[float, list[Piece]] = {}
        for pc in pieces:
            by_w.setdefault(pc[1], []).append(pc)
        return all(
            clear_pieces(ps, keepin(w / 2), obstacles, self.class_margins, self.spacing) for w, ps in by_w.items()
        )


def foreign(obstacles: Sequence[Obstacle], net: str, layer: str) -> list[Obstacle]:
    return [o for o in obstacles if o.layer == layer and o.net != net]


RampFn = Callable[[int, Path, list[Obstacle]], Ramp | None]
ExitFn = Callable[[int, Port], list[Piece]]


def lay_bus(
    bus: Bus,
    ramp_for: RampFn,
    obstacles: Sequence[Obstacle],
    keepin: Keepin,
    rules: Rules,
    order: Sequence[int] | None = None,
    stop_on_problem: bool = False,
    exit_for: ExitFn | None = None,
) -> RoutingResult:
    """Lay each lane in `order`: its ramp (from `ramp_for(j, lane, foreign obstacles)`,
    which must return a clear ramp or None), the lane from the join to the bus end, and
    then its exit (`exit_for(j, lane end)`: pieces carrying on from there, if any), whose
    end becomes the net's end terminal. Each laid lane is an obstacle for the next."""
    res = RoutingResult()
    laid: list[Obstacle] = []
    for j in order if order is not None else range(len(bus.nets)):
        net, layer = bus.nets[j], bus.layers[j]
        name = net.split("/")[-1]
        obs = foreign([*obstacles, *laid], net, layer)
        lane = bus.lane(j)
        ramp = ramp_for(j, lane, obs)
        if ramp is None:
            res.problems.append(f"{name}: no clear on-ramp")
            if stop_on_problem:
                break
            continue
        lane_pieces = at_width(lane.sub(ramp.s_join, lane.length).prims, bus.width)
        end = bus.end(j)
        exit_pieces = exit_for(j, end) if exit_for else []
        if exit_pieces:
            last, w = exit_pieces[-1]
            end = Port(net, point_at(last, length(last)), tangent_at(last, length(last)), layer, w)
        if not rules.clear(lane_pieces + exit_pieces, keepin, obs):
            res.problems.append(f"{name}: lane not clear")
            if stop_on_problem:
                break
        pieces = ramp.pieces + lane_pieces + exit_pieces
        for p in to_routed(pieces, net, layer):
            (res.segments if isinstance(p, RoutedSegment) else res.arcs).append(p)
        res.polys += ramp.polys
        copper = copper_obstacles(pieces, net, layer)
        laid += copper
        res.copper += copper
        res.ends.append(end)
    return res


# --- ramps -----------------------------------------------------------------------------


def biarc_ramp(
    src: Port,
    lane: Path,
    s_min: float,
    s_max: float,
    width: float,
    is_clear: Callable[[list[Piece]], bool],
    directions: int = 48,
    min_r: float = 1.2,
    turn_cost: float = 3.0,
    step: float = 0.4,
) -> Ramp | None:
    """The cheapest clear biarc (length + `turn_cost` per radian of turning) from `src`
    merging tangentially into `lane` between stations `s_min` and `s_max`. A free source
    (a bare pad) may leave in any of `directions` directions."""
    best: tuple[float, float, list[Prim]] | None = None
    s = max(0.0, s_min)
    while s <= min(s_max, lane.length - 0.5):
        j_pt, j_t = lane.point(s), lane.tangent(s)
        v = (j_pt[0] - src.point[0], j_pt[1] - src.point[1])
        L = (v[0] ** 2 + v[1] ** 2) ** 0.5
        if L > 1.0 and dot(v, j_t) / L >= 0.3:
            if src.heading is not None:
                exits = [src.heading]
            else:
                exits = [(cos(2 * pi * k / directions), sin(2 * pi * k / directions)) for k in range(directions)]
            for t0 in exits:
                if dot(v, t0) / L < 0.3:
                    continue
                prims = biarc(src.point, t0, j_pt, j_t)
                if prims is None:
                    continue
                turn, r_min = turn_sweep(prims)
                if r_min < min_r:
                    continue
                cost = sum(length(p) for p in prims) + turn_cost * turn
                if best is not None and cost >= best[0]:
                    continue
                if not is_clear(taper(Path(prims), src.width, width, 8)):
                    continue
                best = (cost, s, prims)
        s += step
    if best is None:
        return None
    return Ramp(taper(Path(best[2]), src.width, width, 8), best[1])


def turn_shape(src: Port, heading: Point2D, R: float, straight: float) -> tuple[Seg, Arc]:
    """Straight `straight` along the source tangent, then one arc of radius `R` onto `heading`."""
    assert src.heading is not None
    turn = wrap(ang(heading) - ang(src.heading))
    side = 1.0 if turn > 0 else -1.0
    A = add(src.point, src.heading, straight)
    C = add(A, rot(src.heading, 90.0 * side), R)
    return Seg(src.point, A), Arc(C, R, atan2(A[1] - C[1], A[0] - C[0]), turn * pi / 180.0)


def turn_ramp(
    src: Port, heading: Point2D, R: float, straight: float, width: float, taper_steps: int = 8
) -> list[Piece]:
    """`turn_shape` as pieces: the straight tapers from the source width to `width`."""
    seg, arc = turn_shape(src, heading, R, straight)
    return taper(Path([seg]), src.width, width, taper_steps) + [(arc, width)]


def arc_end(arc: Arc) -> Point2D:
    return point_at(arc, length(arc))


def lane_offset(p: Point2D, heading: Point2D) -> float:
    """Signed offset of `p` from the line through the origin along `heading` (left positive)."""
    return dot(p, left(heading))
