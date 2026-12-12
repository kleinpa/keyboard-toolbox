"""Layout coordinates (y up, degrees counter-clockwise) to board coordinates (KiCad, y down).

The board puts the outline's lower-left corner `MARGIN` mm in from the page origin; every
module that places or plans anything on the board must agree on this, so it lives here.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import atan2, cos, degrees, radians, sin

from kbtb.keyboard_pb2 import Keyboard, Pose

MARGIN = 16.0


@dataclass(frozen=True)
class BoardFrame:
    x_off: float
    y_off: float

    def xy(self, x: float, y: float) -> tuple[float, float]:
        return (x + self.x_off, -y + self.y_off)

    def pose(self, p: Pose) -> tuple[float, float, float]:
        """(x, y, r) on the board; r in degrees, wrapped to (-180, 180]."""
        x, y = self.xy(p.x, p.y)
        return (x, y, degrees(atan2(-sin(radians(p.r)), cos(radians(p.r)))))


def board_frame(kb: Keyboard) -> BoardFrame:
    if not kb.outline_polygon:
        return BoardFrame(0.0, 0.0)
    return BoardFrame(MARGIN - min(p.x for p in kb.outline_polygon), MARGIN - min(-p.y for p in kb.outline_polygon))
