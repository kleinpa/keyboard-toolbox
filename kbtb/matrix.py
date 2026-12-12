"""Generate and optimize keyboard matrices and GPIO pin assignments."""

from __future__ import annotations

from math import atan2, cos, hypot, pi, radians, sin
import itertools
from collections.abc import Sequence
import random

from kbtb.board_frame import board_frame
from kbtb.keyboard_pb2 import Keyboard
from kbtb.ribbon_frame import ribbon_frame
from kbtb.routing import ribbons
from kbtb.switches import switch_profile


def group_by_row(keys):
    """Split the keys into monotonically increasing sublists of x-position."""
    row = []
    last_x = None
    for key in keys:
        if last_x is not None and key.pose.x < last_x:
            yield row
            row = []
        last_x = key.pose.x
        row.append(key)
    if row:
        yield row


def fill_matrix_rows(kb: Keyboard) -> None:
    """Populate controller_pin_* fields with a basic left-to-right row/column matrix."""
    rows = list(group_by_row(kb.keys))
    for row, keys in enumerate(rows):
        for col, key in enumerate(keys):
            key.controller_pin_low = row
            key.controller_pin_high = len(rows) + col


def fill_matrix_random(kb: Keyboard, io: int = 18) -> None:
    """Randomly assign keys to positions in the full matrix (worst-case test)."""
    rnd = random.Random(0)
    available = list(itertools.product(range(io // 2), range(io // 2, io)))
    for key in kb.keys:
        low, high = available.pop(rnd.randrange(len(available)))
        key.controller_pin_low = low
        key.controller_pin_high = high


def _qfp_pad_local_xy(pad_num: int, pads_per_side: int, pitch: float, span_half: float) -> tuple[float, float]:
    """Return standard KiCad QFP/QFN pad local (x, y) in mm (1..N counter-clockwise starting top-left going down)."""
    idx = pad_num - 1
    side = idx // pads_per_side
    pos_in_side = idx % pads_per_side
    offset = (pos_in_side - (pads_per_side - 1) / 2.0) * pitch
    if side == 0:  # Left side, top-to-bottom (-Y to +Y)
        return (-span_half, offset)
    if side == 1:  # Bottom side, left-to-right (-X to +X)
        return (offset, span_half)
    if side == 2:  # Right side, bottom-to-top (+Y to -Y)
        return (span_half, -offset)
    # Top side, right-to-left (+X to -X)
    return (-offset, -span_half)


def _promicro_pad_local_xy(pad_num: int) -> tuple[float, float]:
    # ArduinoProMicro.kicad_mod: pads 1..12 at y=+7.62, x=-13.97..+13.97; pads 13..24 at y=-7.62, x=+13.97..-13.97
    if 1 <= pad_num <= 12:
        return (-13.97 + (pad_num - 1) * 2.54, 7.62)
    return (13.97 - (pad_num - 13) * 2.54, -7.62)


def _controller_matrix_pad_world_positions(kb: Keyboard) -> dict[int, tuple[float, float]]:
    return {g: xy for g, (xy, _) in controller_matrix_pads(kb).items()}


def controller_matrix_pads(kb: Keyboard) -> dict[int, tuple[tuple[float, float], tuple[float, float] | None]]:
    """Board-space (x, y) in mm of every matrix-i GPIO pad on kb.controller, with the unit
    direction a trace leaves it in (straight out of the package; None for a module's
    through-hole pads, which may be left any way).

    Uses the board transform `generate_kicad_pcb_file` does (`board_frame`), flipped.
    """
    base_x, base_y, base_r = board_frame(kb).pose(kb.controller_pose)

    def transform_local(lx: float, ly: float, extra_x: float = 0.0, extra_y: float = 0.0, extra_r: float = 0.0) -> tuple[float, float]:
        # Apply PcbPosition.offset(extra_x, extra_y, extra_r) from flipped base
        cr, sr = cos(radians(base_r)), sin(radians(base_r))
        fp_x = base_x + cr * extra_x - sr * extra_y
        fp_y = base_y + sr * extra_x + cr * extra_y
        fp_r = base_r + extra_r
        # Footprint is flipped (B.Cu): local Y negated, then rotated by -fp_r in KiCad Y-down space
        py = -ly
        cf, sf = cos(radians(fp_r)), sin(radians(fp_r))
        return (fp_x + cf * lx - sf * py, fp_y + sf * lx + cf * py)

    pads: dict[int, tuple[tuple[float, float], tuple[float, float] | None]] = {}

    def qfp(lx: float, ly: float, span_half: float, extra_r: float) -> tuple[tuple[float, float], tuple[float, float]]:
        xy = transform_local(lx, ly, extra_r=extra_r)
        ox, oy = (1.0 if lx > 0 else -1.0, 0.0) if abs(abs(lx) - span_half) < 1e-6 else (0.0, 1.0 if ly > 0 else -1.0)
        o = transform_local(lx + ox, ly + oy, extra_r=extra_r)
        return xy, (o[0] - xy[0], o[1] - xy[1])

    if kb.controller == Keyboard.CONTROLLER_RP2040:
        # RP2040 QFN-56: matrix-0..29 -> gp0..gp29
        gp_to_pad = {
            0: 2, 1: 3, 2: 4, 3: 5, 4: 6, 5: 7, 6: 8, 7: 9,
            8: 11, 9: 12, 10: 13, 11: 14, 12: 15, 13: 16, 14: 17, 15: 18,
            16: 27, 17: 28, 18: 29, 19: 30, 20: 31, 21: 32,
            22: 34, 23: 35, 24: 36, 25: 37, 26: 38, 27: 39, 28: 40, 29: 41,
        }
        for m_idx, pad_num in gp_to_pad.items():
            lx, ly = _qfp_pad_local_xy(pad_num, pads_per_side=14, pitch=0.4, span_half=3.4375)
            pads[m_idx] = qfp(lx, ly, 3.4375, 180.0)

    elif kb.controller == Keyboard.CONTROLLER_STM32F072:
        # STM32F072 LQFP-48 rotated by extra_r = 225 deg
        stm_pads = [
            2, 3, 4, 5, 6, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20,
            21, 22, 25, 26, 27, 28, 29, 30, 31, 39, 40, 41, 42, 43, 45, 46,
        ]
        for m_idx, pad_num in enumerate(stm_pads):
            lx, ly = _qfp_pad_local_xy(pad_num, pads_per_side=12, pitch=0.5, span_half=4.1625)
            pads[m_idx] = qfp(lx, ly, 4.1625, 225.0)

    elif kb.controller in (Keyboard.CONTROLLER_ATMEGA32U4, Keyboard.CONTROLLER_ATMEGA32U4_HUB2):
        # ATmega32U4 TQFP-44 rotated by extra_r = 135 deg
        avr_pads = [
            8, 12, 18, 19, 20, 21, 22, 25, 26, 27, 28,
            29, 30, 31, 32, 36, 37, 38, 39, 40, 41, 1,
        ]
        for m_idx, pad_num in enumerate(avr_pads):
            lx, ly = _qfp_pad_local_xy(pad_num, pads_per_side=11, pitch=0.8, span_half=5.7)
            pads[m_idx] = qfp(lx, ly, 5.7, 135.0)

    elif kb.controller == Keyboard.CONTROLLER_PROMICRO:
        mcu_offset = 17.78 - 9.525
        pm_pads = [1, 2, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20]
        for m_idx, pad_num in enumerate(pm_pads):
            lx, ly = _promicro_pad_local_xy(pad_num)
            pads[m_idx] = (transform_local(lx, ly, extra_x=0.0, extra_y=mcu_offset, extra_r=90.0), None)

    else:
        raise RuntimeError(f"unsupported controller for auto pin solver: {kb.controller}")

    return pads


def _unwrap_cyclic_angles(angles: list[float], start_angle: float) -> list[float]:
    return [((a - start_angle) % (2.0 * pi)) for a in angles]


def matrix_net_anchors(kb: Keyboard) -> tuple[dict[int, tuple[float, float]], dict[int, tuple[float, float]]]:
    """Board-space (KiCad, y down) point where each row / column net heads for the controller.

    Rows leave from their innermost key (horizontally closest to the controller), the same
    end ribbons hand off at, so row and ribbon pins keep their order around the controller.
    Columns carried by a ribbon leave at the ribbon's end; other columns at the key pad
    nearest the controller. Returns (rows by `controller_pin_low`, cols by `controller_pin_high`).
    """
    frame = board_frame(kb)
    mcu_x, mcu_y = frame.xy(kb.controller_pose.x, kb.controller_pose.y)
    profile = switch_profile(kb.switch)

    def key_board_xy(k: Keyboard.Key, is_row: bool) -> tuple[float, float]:
        lx, ly = profile.row_anchor if is_row else profile.col_anchor
        x, y, r = frame.pose(k.pose)
        c, s = cos(radians(r)), sin(radians(r))
        return (x + c * lx - s * ly, y + s * lx + c * ly)

    cols: dict[int, tuple[float, float]] = {}
    for rb in ribbons(kb):
        poses = [frame.pose(kb.keys[i].pose) for i in rb.keys]
        for i, handoff in zip(rb.keys, ribbon_frame(poses, rb).handoffs):
            cols[kb.keys[i].controller_pin_high] = handoff

    rows: dict[int, tuple[float, float]] = {}
    for k in kb.keys:
        p = key_board_xy(k, is_row=True)
        r = rows.get(k.controller_pin_low)
        if r is None or (abs(p[0] - mcu_x), hypot(p[0] - mcu_x, p[1] - mcu_y)) < (
            abs(r[0] - mcu_x),
            hypot(r[0] - mcu_x, r[1] - mcu_y),
        ):
            rows[k.controller_pin_low] = p
    nearest: dict[int, tuple[float, float]] = {}
    for k in kb.keys:
        p = key_board_xy(k, is_row=False)
        c = nearest.get(k.controller_pin_high)
        if c is None or hypot(p[0] - mcu_x, p[1] - mcu_y) < hypot(c[0] - mcu_x, c[1] - mcu_y):
            nearest[k.controller_pin_high] = p
    return rows, {**nearest, **cols}


def optimize_matrix_pins(kb: Keyboard, gpios: Sequence[int] | None = None) -> dict[str, list[int]]:
    """Stage 0: Deterministic angular GPIO pin co-optimizer.

    Preserves the logical matrix topology (which keys share a row and which share a column),
    and reassigns `controller_pin_low` (rows) and `controller_pin_high` (columns) to available
    MCU matrix GPIOs in cyclic angular order around `controller_pose`, minimizing ratsnest
    crossings and total Euclidean fanout distance via dynamic programming.

    If `kb.keys` has not yet been assigned a logical matrix (all pins == 0), `fill_matrix_rows`
    is run first to establish logical rows and columns. `gpios` limits which GPIOs may be
    used (all of the controller's matrix GPIOs by default).
    """
    if not kb.keys:
        return {"rows": [], "cols": []}

    if len({(k.controller_pin_low, k.controller_pin_high) for k in kb.keys}) != len(kb.keys):
        fill_matrix_rows(kb)

    mcu_x, mcu_y = board_frame(kb).xy(kb.controller_pose.x, kb.controller_pose.y)

    pad_xy = _controller_matrix_pad_world_positions(kb)
    if gpios is not None:
        pad_xy = {g: xy for g, xy in pad_xy.items() if g in set(gpios)}

    # Group keys by their existing logical row ID and logical col ID
    logical_rows = list(dict.fromkeys(k.controller_pin_low for k in kb.keys))
    logical_cols = list(dict.fromkeys(k.controller_pin_high for k in kb.keys))

    total_nets = len(logical_rows) + len(logical_cols)
    if total_nets > len(pad_xy):
        raise RuntimeError(
            f"matrix requires {total_nets} GPIOs ({len(logical_rows)} rows + "
            f"{len(logical_cols)} cols), but controller only exposes {len(pad_xy)}"
        )

    row_anchor, col_anchor = matrix_net_anchors(kb)
    trunks: list[tuple[str, int, tuple[float, float], float]] = []
    for kind, anchors in (("row", row_anchor), ("col", col_anchor)):
        for net_id in logical_rows if kind == "row" else logical_cols:
            anchor = anchors[net_id]
            trunks.append((kind, net_id, anchor, atan2(anchor[1] - mcu_y, anchor[0] - mcu_x)))

    # Sort MCU pads counter-clockwise (in board Y-down atan2 angle)
    sorted_pads = sorted(
        pad_xy.items(),
        key=lambda kv: (atan2(kv[1][1] - mcu_y, kv[1][0] - mcu_x), kv[0]),
    )
    trunks.sort(key=lambda t: (t[3], 0 if t[0] == "row" else 1, t[1]))

    n_trunks = len(trunks)
    n_pads = len(sorted_pads)

    def pair_cost(trunk_item, pad_item) -> float:
        _, _, (tx, ty), t_ang = trunk_item
        _, (px, py) = pad_item
        p_ang = atan2(py - mcu_y, px - mcu_x)
        # Angular difference wrapped to [-pi, pi]
        d_ang = abs(((t_ang - p_ang + pi) % (2.0 * pi)) - pi)
        euclid = ((tx - px) ** 2 + (ty - py) ** 2) ** 0.5
        return euclid + 15.0 * d_ang

    # Solve cyclic monotonic assignment across all n_pads cyclic rotations via DP in O(n_pads^2 * n_trunks)
    best_total_cost = float("inf")
    best_assignment: dict[tuple[str, int], int] = {}

    for rot_start in range(n_pads):
        rotated_pads = sorted_pads[rot_start:] + sorted_pads[:rot_start]
        # Also align trunks starting from the angle of rotated_pads[0]
        p0_ang = atan2(rotated_pads[0][1][1] - mcu_y, rotated_pads[0][1][0] - mcu_x)
        trunk_order = sorted(
            range(n_trunks),
            key=lambda idx: ((trunks[idx][3] - p0_ang) % (2.0 * pi), idx),
        )
        ordered_trunks = [trunks[idx] for idx in trunk_order]

        # DP: dp[i][j] = min cost matching first i trunks using subset of first j pads (0 <= i <= n_trunks, 0 <= j <= n_pads)
        inf = float("inf")
        dp = [[inf] * (n_pads + 1) for _ in range(n_trunks + 1)]
        parent = [[0] * (n_pads + 1) for _ in range(n_trunks + 1)]
        for j in range(n_pads + 1):
            dp[0][j] = 0.0

        for i in range(1, n_trunks + 1):
            t_item = ordered_trunks[i - 1]
            max_j = n_pads - (n_trunks - i)
            for j in range(i, max_j + 1):
                skip_cost = dp[i][j - 1]
                take_cost = dp[i - 1][j - 1] + pair_cost(t_item, rotated_pads[j - 1])
                if take_cost <= skip_cost:
                    dp[i][j] = take_cost
                    parent[i][j] = 1  # took pad j-1
                else:
                    dp[i][j] = skip_cost
                    parent[i][j] = 0  # skipped pad j-1

        if dp[n_trunks][n_pads] < best_total_cost - 1e-9:
            best_total_cost = dp[n_trunks][n_pads]
            assignment: dict[tuple[str, int], int] = {}
            i, j = n_trunks, n_pads
            while i > 0 and j > 0:
                if parent[i][j] == 1:
                    t_kind, t_id, _, _ = ordered_trunks[i - 1]
                    assignment[(t_kind, t_id)] = rotated_pads[j - 1][0]
                    i -= 1
                    j -= 1
                else:
                    j -= 1
            best_assignment = assignment

    row_map = {r_id: best_assignment[("row", r_id)] for r_id in logical_rows}
    col_map = {c_id: best_assignment[("col", c_id)] for c_id in logical_cols}

    for k in kb.keys:
        k.controller_pin_low = row_map[k.controller_pin_low]
        k.controller_pin_high = col_map[k.controller_pin_high]

    return {
        "rows": [row_map[r] for r in logical_rows],
        "cols": [col_map[c] for c in logical_cols],
    }
