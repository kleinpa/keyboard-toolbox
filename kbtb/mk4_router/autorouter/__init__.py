"""Deterministic constrained 2D PCB autorouter (single layer per net; vias only to stitch a pour).

Describe a board and its passes as a `RoutingProblem` (see `ir`) and `route` it:
  * `Ribbon`: a bus of parallel lanes beneath keys that nets join from their pads;
  * `Trunks`: chains of pads, pad to pad (visibility A* + fillets);
  * `Fanin`: copper already laid carried on into pins as buses (stubs as the fallback);
  * `Connect`: separate pieces of one net (two blocks' ends) joined port to port;
  * `Stitch`: vias tying a two-layer pour together where they fit, placed last.
Passes hand off through `Port`s (where a net's copper ends). Geometry is in `geom`.
"""

from kbtb.mk4_router.autorouter.ir import (
    Chain,
    Connect,
    Fanin,
    FaninStyle,
    NetEnd,
    Obstacle,
    Port,
    Ribbon,
    RoutedArc,
    RoutedPoly,
    RoutedSegment,
    RoutedVia,
    RoutingProblem,
    RoutingResult,
    Stitch,
    StubStyle,
    Trunks,
)
from kbtb.mk4_router.autorouter.run import route
from kbtb.mk4_router.autorouter.verify import VerificationReport, sample_arc, verify_routing

__all__ = [
    "Chain",
    "Connect",
    "Fanin",
    "FaninStyle",
    "NetEnd",
    "Obstacle",
    "Port",
    "Ribbon",
    "RoutedArc",
    "RoutedPoly",
    "RoutedSegment",
    "RoutedVia",
    "RoutingProblem",
    "RoutingResult",
    "Stitch",
    "StubStyle",
    "Trunks",
    "VerificationReport",
    "route",
    "sample_arc",
    "verify_routing",
]
