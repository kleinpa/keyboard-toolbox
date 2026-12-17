"""Key matrices: which controller pins each key's row and column use."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from math import atan2, hypot, inf, pi
from typing import NamedTuple

from kbtb.board_frame import board_frame
from kbtb.controllers import controller_items
from kbtb.keyboard_pb2 import Keyboard
from kbtb.kicad import BoardState, PcbPosition, PcbSection
from kbtb.kicad.read import PlacedPad, footprint_pads
from kbtb.kicad.sexp import sym_str
from kbtb.layout import group_by_row
from kbtb.switches import switch_profile

Point = tuple[float, float]

# What one radian between a net's direction from the controller and its pin's is worth, in
# mm of distance: enough to keep nets in order around the controller, so they need not cross.
ANGLE_COST = 15.0


def fill_matrix_rows(kb: Keyboard) -> None:
    """Number the matrix as laid out: a row pin per row of keys, then a column pin per place
    in the row, left to right."""
    rows = list(group_by_row(kb.keys))
    for row, keys in enumerate(rows):
        for col, key in enumerate(keys):
            key.controller_pin_low = row
            key.controller_pin_high = len(rows) + col


def controller_matrix_pads(kb: Keyboard) -> dict[int, PlacedPad]:
    """Every matrix pin of `kb.controller`, by GPIO index, as its pad on the board.

    Read from the controller's parts placed as the board places them, so a block edited in
    KiCad (moved, turned, re-pinned) moves its pins here too.
    """
    items = controller_items(kb, board_frame(kb).pose, set())
    section = PcbSection("keyboard", {s for _, mapping in items for s in mapping.values()})
    for item, mapping in items:
        section = section.add(item, mapping)
    state = BoardState()
    section.build(state, {}, ("controller",))

    pads: dict[int, PlacedPad] = {}
    for node in state.items:
        if sym_str(node[0]) != "footprint":
            continue
        for pad in footprint_pads(node, lambda net: str(net[1])):
            name = pad.net.rsplit("/", 1)[-1]
            if not name.startswith("matrix-"):
                continue
            gpio = int(name.removeprefix("matrix-"))
            if gpio in pads:
                raise RuntimeError(f"{Keyboard.Controller.Name(kb.controller)}: more than one pad on {name}")
            pads[gpio] = pad
    return pads


def matrix_net_anchors(
    kb: Keyboard, column_anchors: Mapping[int, Point] | None = None
) -> tuple[dict[int, Point], dict[int, Point]]:
    """Where on the board each row and column net heads for the controller from, as (rows by
    `controller_pin_low`, columns by `controller_pin_high`).

    Rows leave from their innermost key (horizontally closest to the controller), columns
    from the key nearest the controller, unless `column_anchors` places them elsewhere.
    """
    frame = board_frame(kb)
    mcu_x, mcu_y = frame.xy(kb.controller_pose.x, kb.controller_pose.y)
    profile = switch_profile(kb.switch)

    def distance(p: Point) -> float:
        return hypot(p[0] - mcu_x, p[1] - mcu_y)

    rows: dict[int, list[Point]] = {}
    cols: dict[int, list[Point]] = {}
    for key in kb.keys:
        pose = PcbPosition(*frame.pose(key.pose))
        for pads, pin, anchor in (
            (rows, key.controller_pin_low, profile.row_anchor),
            (cols, key.controller_pin_high, profile.col_anchor),
        ):
            at = pose.offset(*anchor)
            pads.setdefault(pin, []).append((at.x, at.y))
    return (
        {pin: min(pads, key=lambda p: (abs(p[0] - mcu_x), distance(p))) for pin, pads in rows.items()},
        {pin: min(pads, key=distance) for pin, pads in cols.items()} | dict(column_anchors or {}),
    )


class _Spoke(NamedTuple):
    """Something around the controller: a net's anchor or a pin's pad, and its direction."""

    id: int
    xy: Point
    angle: float


def _pin_cost(net: _Spoke, pin: _Spoke) -> float:
    turn = abs((net.angle - pin.angle + pi) % (2 * pi) - pi)
    return hypot(net.xy[0] - pin.xy[0], net.xy[1] - pin.xy[1]) + ANGLE_COST * turn


def _match_in_order(nets: Sequence[_Spoke], pins: Sequence[_Spoke]) -> tuple[float, list[int]]:
    """The cheapest way to give each net its own pin with both kept in order, as (cost, the
    index in `pins` of each net's pin)."""
    # cost[i][j]: the first i nets on i of the first j pins; taken[i][j]: whether on pin j - 1.
    cost = [[0.0] * (len(pins) + 1)] + [[inf] * (len(pins) + 1) for _ in nets]
    taken = [[False] * (len(pins) + 1) for _ in range(len(nets) + 1)]
    for i, net in enumerate(nets, 1):
        for j in range(i, len(pins) - (len(nets) - i) + 1):
            skip = cost[i][j - 1]
            take = cost[i - 1][j - 1] + _pin_cost(net, pins[j - 1])
            taken[i][j] = take <= skip
            cost[i][j] = min(take, skip)

    match: list[int] = []
    i, j = len(nets), len(pins)
    while i:
        if taken[i][j]:
            match.append(j - 1)
            i -= 1
        j -= 1
    return cost[-1][-1], match[::-1]


def optimize_matrix_pins(
    kb: Keyboard,
    gpios: Sequence[int] | None = None,
    column_anchors: Mapping[int, Point] | None = None,
) -> dict[str, list[int]]:
    """Reassign the matrix's nets to the controller pins that make the board easiest to route.

    Which keys share a row or a column stays as it is (`fill_matrix_rows` decides, if no
    matrix is set); only the pins behind them change. Nets and pins are matched in the same
    order around the controller, so traces need not cross, at the least total distance and
    turning. `gpios` limits the pins used (default: all the controller's matrix pins), and
    `column_anchors` is as `matrix_net_anchors` takes it. Returns the pins chosen for the
    rows and the columns, each in order of first use.
    """
    if not kb.keys:
        return {"rows": [], "cols": []}
    if len({(k.controller_pin_low, k.controller_pin_high) for k in kb.keys}) != len(kb.keys):
        fill_matrix_rows(kb)

    mcu_x, mcu_y = board_frame(kb).xy(kb.controller_pose.x, kb.controller_pose.y)

    def spoke(id: int, xy: Point) -> _Spoke:
        return _Spoke(id, xy, atan2(xy[1] - mcu_y, xy[0] - mcu_x))

    pins = [spoke(gpio, pad.xy) for gpio, pad in controller_matrix_pads(kb).items() if gpios is None or gpio in gpios]
    pins.sort(key=lambda pin: (pin.angle, pin.id))

    rows = list(dict.fromkeys(k.controller_pin_low for k in kb.keys))
    cols = list(dict.fromkeys(k.controller_pin_high for k in kb.keys))
    if len(rows) + len(cols) > len(pins):
        raise RuntimeError(
            f"matrix needs {len(rows)} row and {len(cols)} column pins, but only {len(pins)} are available"
        )

    row_anchors, col_anchors = matrix_net_anchors(kb, column_anchors)
    nets = [("row", spoke(r, row_anchors[r])) for r in rows] + [("col", spoke(c, col_anchors[c])) for c in cols]
    nets.sort(key=lambda net: (net[1].angle, net[0] == "col", net[1].id))

    # Both orders are cyclic, so try starting from each pin, with the nets starting beside it.
    best_cost, best = inf, {}
    for start in range(len(pins)):
        turned_pins = pins[start:] + pins[:start]
        turned_nets = sorted(nets, key=lambda net: (net[1].angle - turned_pins[0].angle) % (2 * pi))
        cost, match = _match_in_order([net for _, net in turned_nets], turned_pins)
        if cost < best_cost - 1e-9:
            best_cost = cost
            best = {(kind, net.id): turned_pins[j].id for (kind, net), j in zip(turned_nets, match)}

    for key in kb.keys:
        key.controller_pin_low = best["row", key.controller_pin_low]
        key.controller_pin_high = best["col", key.controller_pin_high]
    return {"rows": [best["row", r] for r in rows], "cols": [best["col", c] for c in cols]}
