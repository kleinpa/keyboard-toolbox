"""Decoupled, deterministic constrained 2D PCB autorouter (v1: single-layer Chains, no vias)."""

from kbtb.autorouter.ir import (
    Chain,
    Obstacle,
    RoutedArc,
    RoutedPoly,
    RoutedSegment,
    RoutingProblem,
    RoutingResult,
)
from kbtb.autorouter.router import make_teardrop_poly, route_problem
from kbtb.autorouter.verify import VerificationReport, sample_arc, verify_routing

__all__ = [
    "Chain",
    "Obstacle",
    "RoutedArc",
    "RoutedPoly",
    "RoutedSegment",
    "RoutingProblem",
    "RoutingResult",
    "VerificationReport",
    "make_teardrop_poly",
    "route_problem",
    "sample_arc",
    "verify_routing",
]
