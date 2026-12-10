"""Logical routing-intent IR and geometric output primitives for kbtb.autorouter.

This module has zero dependencies on KiCad S-expressions or keyboard-specific models.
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


@dataclass(frozen=True)
class RoutingProblem:
    """Complete self-contained 2D constrained routing problem."""

    outline: Any  # Shapely Polygon (board boundary)
    obstacles: list[Obstacle]
    chains: list[Chain]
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


@dataclass(frozen=True)
class RoutingResult:
    """Deterministic copper output of the autorouter."""

    segments: list[RoutedSegment] = field(default_factory=list)
    arcs: list[RoutedArc] = field(default_factory=list)
    polys: list[RoutedPoly] = field(default_factory=list)
    unrouted_hops: list[tuple[str, Point2D, Point2D]] = field(default_factory=list)
