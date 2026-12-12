"""The autorouter's IR: a routing problem as plain data, and the copper that solves it.

A `RoutingProblem` is a board (outline, obstacles, clearance margins) and an ordered list
of passes, each one kind of routing:
  * `Ribbon`: a bus beneath a row of keys that nets join one by one from their pads;
  * `Trunks`: chains of pads joined pad to pad;
  * `Fanin`: copper already laid (or bare pads) carried on into pins, as buses;
  * `Connect`: separate pieces of one net (two blocks' ends) joined port to port;
  * `Stitch`: vias tying a two-layer pour together, where they fit.
`route` (in `run`) runs them in order; each routes around the copper of those before and
leaves `Port`s where its copper ends, which later passes can start from (`NetEnd`).

No KiCad or keyboard concepts here: the adapter translates in and out.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, NamedTuple


Point2D = tuple[float, float]


class Obstacle(NamedTuple):
    """A physical copper or drill keepout on a single layer."""

    layer: str
    net: str
    geom: Any  # Shapely geometry in board mm
    obstacle_class: str  # e.g. "mounting_hole", "switch_body", "hole", "pad", "copper"
    bounds: tuple[float, float, float, float]


class Chain(NamedTuple):
    """Single-layer ordered sequence of pads to connect consecutively (v1: no vias)."""

    net: str
    pads: list[Point2D]
    layer: str
    width: float = 0.55
    spacing: float = 0.28
    through_pad_180: bool = True
    teardrops: bool = False
    pad_radius: float = 1.1


class RoutedSegment(NamedTuple):
    net: str
    start: Point2D
    end: Point2D
    width: float
    layer: str


class RoutedArc(NamedTuple):
    net: str
    start: Point2D
    mid: Point2D
    end: Point2D
    width: float
    layer: str


class RoutedPoly(NamedTuple):
    net: str
    points: list[Point2D]
    layer: str


class RoutedVia(NamedTuple):
    net: str
    point: Point2D
    size: float
    drill: float


@dataclass(frozen=True)
class Port:
    """Where copper for `net` attaches: the end of copper already laid (travelling on along
    `heading`), a pin (left along `heading`, straight out of its part), or a bare pad (no
    heading: it may be left any way)."""

    net: str
    point: Point2D
    heading: Point2D | None  # unit direction a trace leaves in
    layer: str
    width: float


@dataclass(frozen=True)
class NetEnd:
    """Wherever earlier passes left `net`'s copper: its end nearest `near`, at `width`."""

    net: str
    near: Point2D
    width: float


# --- passes ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Ribbon:
    """Lane `j` carries `sources[j].net`, joining from that (pad) terminal; the bundle runs
    from `start` to `end` (both on its wall-side lane). With `hug`, the lanes present ride
    the wall side and step away from it one pitch as each later net joins, so the bundle
    is only as wide as its nets so far; otherwise every lane keeps its place throughout."""

    sources: list[Port]
    start: Point2D
    start_down: Point2D  # unit vector away from the walls at the start
    end: Point2D
    end_dir: Point2D  # unit travel direction at the end
    end_down: Point2D  # unit vector away from the walls at the end
    walls: list[Any] = field(default_factory=list)
    layer: str = "B.Cu"
    width: float = 0.55
    spacing: float = 0.28
    lane_pitch: float = 0.83
    pad_radius: float = 1.0
    hug: bool = True  # lanes ride the wall side, stepping out as each later net joins


@dataclass(frozen=True)
class Trunks:
    """Chains of pads, each joined pad to pad."""

    chains: list[Chain]


class _Spacing:
    """Copper gap as a continuous function of trace width: `gap` up to `gap_ramp[0]` wide,
    rising linearly to `gap_wide` at `gap_ramp[1]` and beyond."""

    gap: float
    gap_wide: float
    gap_ramp: tuple[float, float]

    def gap_at(self, w: float) -> float:
        lo, hi = self.gap_ramp
        t = min(1.0, max(0.0, (w - lo) / (hi - lo)))
        return self.gap + (self.gap_wide - self.gap) * t

    def widest_for(self, sep: float) -> float:
        """The widest trace whose centre may be `sep` from a like neighbour's: `w + gap_at(w) <= sep`."""
        lo, hi = self.gap_ramp
        if sep <= lo + self.gap:
            return sep - self.gap
        if sep >= hi + self.gap_wide:
            return sep - self.gap_wide
        s = (self.gap_wide - self.gap) / (hi - lo)
        return (sep - self.gap + s * lo) / (1 + s)


@dataclass(frozen=True)
class FaninStyle(_Spacing):
    width_end: float = 0.2  # pin width
    gap: float = 0.2  # between pin-width traces
    gap_wide: float = 0.28  # between wider traces
    gap_ramp: tuple[float, float] = (0.2, 0.55)  # widths over which the gap goes from one to the other
    taper_steps: int = 16
    squeeze_ratio: float = 4.0  # squeeze length per mm of a lane's sideways move
    taper_len: float = 6.0  # over which traces narrow to pin width (buses: at least, squeezing in)
    taper_from: float = 11.0  # mm from the controller's centre where the narrowing starts
    escape: float = 1.0  # straight out of the pin, from its centre, before the last turn
    radii_start: tuple[float, ...] = (24.0, 16.0, 11.0, 8.0, 5.5, 4.0, 3.0, 2.0, 1.4, 1.0)
    radii_pins: tuple[float, ...] = (16.0, 11.0, 8.0, 5.5, 4.0, 3.0, 2.0, 1.4)
    bend_cost: float = 10.0  # mm of length worth one radian of turning at 1 mm radius
    max_turn: float = 200.0  # degrees, per arc
    min_lane_radius: float = 0.8
    tries: int = 5000  # cheapest shapes laid per bus before giving up
    directions: int = 24  # ways a bare pad may be left
    kink_cost: float = 20.0  # mm per radian a bare pad's trace turns from the way its trunk arrives
    spread: bool = True  # widen each side of pins as one bus first, then route at full width
    fan_angle: float = 30.0  # degrees the outermost unit's ray turns from straight out (aimed: at most)
    fan_aim: bool = True  # turn each unit's ray toward where its trace comes from, not by its place in the side

    @property
    def pitch(self) -> float:
        return self.width_end + self.gap


@dataclass(frozen=True)
class StubStyle(_Spacing):
    width_end: float = 0.2  # pin width the stubs taper to
    gap: float = 0.2  # between pin-width traces
    gap_wide: float = 0.28  # between wider traces (and lanes through the turn)
    gap_ramp: tuple[float, float] = (0.2, 0.55)  # widths over which the gap goes from one to the other
    taper_steps: int = 12  # width steps through the squeeze
    squeeze_ratio: float = 4.0  # squeeze length per mm of a lane's sideways move
    squeeze_min: float = 2.0  # also the taper length of a lone stub
    tail: float = 1.5  # past the squeeze, where the bus ends square
    radii: tuple[float, ...] = (10.0, 7.0, 5.0, 3.5, 2.5)  # centre line
    min_lane_radius: float = 1.0
    short_of: float = 2.0  # pins must lie at least this far ahead of where stubs end

    @property
    def pitch(self) -> float:
        return self.width_end + self.gap


@dataclass(frozen=True)
class Fanin:
    """Each start carried on into its net's pin (`pins`, by net) as buses; a start that
    cannot be, or whose pin has no heading, is extended toward it as a stub instead."""

    starts: list[Port | NetEnd]
    pins: list[Port]
    style: FaninStyle = FaninStyle()
    stubs: StubStyle = StubStyle()


@dataclass(frozen=True)
class Connect:
    """Join copper the board leaves in separate pieces, such as two blocks' ends of one
    net: each pair `(a, b)` as one smooth trace at `a`'s width, leaving `a` along its
    heading and arriving at `b` against `b`'s (a bare `a` is left toward `b`). Pairs that
    leave and arrive alike go together as one ribbon of lanes, each at its own width."""

    pairs: list[tuple[Port, Port]]
    style: FaninStyle = FaninStyle(spread=False, escape=0.0)
    bundle: bool = True  # lay the pairs as one ribbon where they can be (see `bundle`)


@dataclass(frozen=True)
class Stitch:
    """Vias of `net`, the net a pour on both copper layers fills, placed last, wherever they
    fit. One goes into each pocket of pour that other copper walls off from `net` (which
    the fill would otherwise drop, leaving a void); then, every `edge_pitch` or so, a fence
    just inside the board edge, and every `fence_pitch` or so, one either side of the copper
    earlier passes laid for `fence_nets`. A fence via that has no room near its spot is
    left out. The pour is estimated as the fill will lay it: the board less `edge_clearance`,
    less other nets' copper and drills by `clearance`, less necks under `min_thickness`."""

    net: str
    fence_nets: list[str] = field(default_factory=list)
    edge_pitch: float = 8.0  # 0: no edge fence
    fence_pitch: float = 4.0  # 0: no fence beside `fence_nets`
    via_size: float = 0.6
    via_drill: float = 0.3
    clearance: float = 0.25
    edge_clearance: float = 0.5
    min_thickness: float = 0.25
    min_pocket: float = 4.0  # mm²: smaller pockets are left to vanish
    layers: tuple[str, str] = ("F.Cu", "B.Cu")


Pass = Ribbon | Trunks | Fanin | Connect | Stitch


@dataclass(frozen=True)
class RoutingProblem:
    """A board and the passes that route it, in order."""

    outline: Any  # Shapely Polygon (board boundary)
    obstacles: list[Obstacle]
    passes: list[Pass] = field(default_factory=list)
    class_margins: dict[str, float] = field(
        default_factory=lambda: {
            "mounting_hole": 0.60,
            "switch_body": 0.45,
            "hole": 0.32,
            "pad": 0.28,
            "copper": 0.28,
        }
    )
    edge_margin: float = 0.56

    @property
    def chains(self) -> list[Chain]:
        return [ch for p in self.passes if isinstance(p, Trunks) for ch in p.chains]


# --- results ---------------------------------------------------------------------------


@dataclass
class RoutingResult:
    """Copper laid by a pass (or a whole problem): primitives, keepouts for later passes, the
    `Port`s where each net's new copper ends, and what could not be routed."""

    segments: list[RoutedSegment] = field(default_factory=list)
    arcs: list[RoutedArc] = field(default_factory=list)
    polys: list[RoutedPoly] = field(default_factory=list)
    vias: list[RoutedVia] = field(default_factory=list)
    copper: list[Obstacle] = field(default_factory=list)
    ends: list[Port] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    unrouted_hops: list[tuple[str, Point2D, Point2D]] = field(default_factory=list)

    def merge(self, other: RoutingResult) -> None:
        self.segments += other.segments
        self.arcs += other.arcs
        self.polys += other.polys
        self.vias += other.vias
        self.copper += other.copper
        self.ends += other.ends
        self.problems += other.problems
        self.unrouted_hops += other.unrouted_hops

    @property
    def prims(self) -> list[RoutedSegment | RoutedArc | RoutedPoly]:
        return [*self.segments, *self.arcs, *self.polys]
