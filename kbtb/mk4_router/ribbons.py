"""Key-relative geometry of column ribbons (see `Routing.Ribbon`).

A ribbon runs beneath a row of keys, outer to inner, in a channel the board defines in
each key's frame (KiCad orientation: y down, x along the key's row). Anchoring to the keys
only lets the same numbers serve the pin optimiser (before any copper exists) and the PCB
router:
  * the lane nearest the keys runs `lane_y` below the key centres;
  * lanes are `lane_pitch` apart, extra lanes further down;
  * the bundle starts `start_x` behind the first key and ends `end_x` past the innermost
    key centre, square to that key, where each lane hands off toward the controller;
  * the bundle stays out of each key's keepout box.

All coordinates are board coordinates (KiCad, y down); a pose is (x, y, r_degrees).
"""

from __future__ import annotations

from dataclasses import dataclass
from math import cos, radians, sin

from kbtb.board_frame import board_frame
from kbtb.keyboard_pb2 import Keyboard
from kbtb.mk4_router.passes import routing_passes
from kbtb.mk4_router.routing_pb2 import Routing

Pose = tuple[float, float, float]
Point = tuple[float, float]


def key_point(pose: Pose, lx: float, ly: float) -> Point:
    x, y, r = pose
    c, s = cos(radians(r)), sin(radians(r))
    return (x + c * lx - s * ly, y + s * lx + c * ly)


def key_dir(pose: Pose, lx: float, ly: float) -> Point:
    _, _, r = pose
    c, s = cos(radians(r)), sin(radians(r))
    return (c * lx - s * ly, s * lx + c * ly)


@dataclass(frozen=True)
class RibbonFrame:
    start: Point
    start_down: Point
    end: Point
    end_dir: Point
    end_down: Point
    handoffs: list[Point]  # lane j (outer -> inner) end point
    walls: list[list[Point]]  # one quad per key
    lane_pitch: float


def ribbon_frame(poses: list[Pose], ch: Routing.Ribbon) -> RibbonFrame:
    """Anchors of ribbon `ch` for keys `poses`, ordered outer -> inner, one lane per key."""
    if ch.lane_pitch <= 0 or ch.keepout_half_width <= 0:
        raise ValueError(f"ribbon over keys {list(ch.keys)}: the board must set its channel geometry")
    first, last = poses[0], poses[-1]
    # Travel direction along the first key's local x axis.
    dx, dy = last[0] - first[0], last[1] - first[1]
    ax = key_dir(first, 1.0, 0.0)
    sgn = 1.0 if dx * ax[0] + dy * ax[1] >= 0 else -1.0
    n = len(poses)
    hw, top, bottom = ch.keepout_half_width, ch.keepout_top_y, ch.keepout_bottom_y
    return RibbonFrame(
        start=key_point(first, -sgn * ch.start_x, ch.lane_y),
        start_down=key_dir(first, 0.0, 1.0),
        end=key_point(last, sgn * ch.end_x, ch.lane_y),
        end_dir=key_dir(last, sgn, 0.0),
        end_down=key_dir(last, 0.0, 1.0),
        handoffs=[key_point(last, sgn * ch.end_x, ch.lane_y + (n - 1 - j) * ch.lane_pitch) for j in range(n)],
        walls=[
            [key_point(p, -hw, top), key_point(p, hw, top), key_point(p, hw, bottom), key_point(p, -hw, bottom)]
            for p in poses
        ],
        lane_pitch=ch.lane_pitch,
    )


def ribbon_ends(kb: Keyboard) -> dict[int, Point]:
    """Where each column a ribbon carries ends, by `controller_pin_high`: the anchors to
    give `optimize_matrix_pins` so pins and lanes keep one order around the controller."""
    frame = board_frame(kb)
    ends: dict[int, Point] = {}
    for p in routing_passes(kb):
        if p.WhichOneof("kind") != "ribbon":
            continue
        poses = [frame.pose(kb.keys[i].pose) for i in p.ribbon.keys]
        for i, end in zip(p.ribbon.keys, ribbon_frame(poses, p.ribbon).handoffs):
            ends[kb.keys[i].controller_pin_high] = end
    return ends
