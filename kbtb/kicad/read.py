"""Reading a board back: footprints' pads where they sit on the board."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, NamedTuple

from kbtb.kicad.place import Point, to_board
from kbtb.kicad.sexp import sym_str


class PlacedPad(NamedTuple):
    """A footprint's pad as the board file places it."""

    number: str
    net: str
    kind: str  # smd, thru_hole, np_thru_hole, connect
    shape: str  # circle, rect, roundrect, oval, ...
    xy: Point  # on the board
    size: Point  # (x, y), at least the drill
    angle: float  # the pad's angle on the board (KiCad's, degrees)
    layers: tuple[str, ...]
    local: Point  # in the footprint, as the file stores it
    part_xy: Point  # the footprint's origin on the board
    part_angle: float  # the footprint's angle on the board


def footprint_pads(fp: list[Any], net_of: Callable[[list[Any]], str]) -> list[PlacedPad]:
    """The pads of footprint node `fp`, with `net_of` reading a pad's (net ...) node."""
    fields = {sym_str(c[0]): c for c in fp[1:] if isinstance(c, list) and c}
    at = fields.get("at", [])
    fx = float(sym_str(at[1])) if len(at) >= 2 else 0.0
    fy = float(sym_str(at[2])) if len(at) >= 3 else 0.0
    try:
        frot = float(sym_str(at[3])) if len(at) >= 4 else 0.0
    except ValueError:
        frot = 0.0

    pads: list[PlacedPad] = []
    for c in fp[1:]:
        if not (isinstance(c, list) and len(c) >= 4 and sym_str(c[0]) == "pad"):
            continue
        lx = ly = sx = sy = drill_d = 0.0
        pad_rot = frot
        layers: tuple[str, ...] = ()
        net = ""
        for sub in c[4:]:
            if not (isinstance(sub, list) and sub):
                continue
            st = sym_str(sub[0])
            if st == "at":
                lx, ly = float(sym_str(sub[1])), float(sym_str(sub[2]))
                if len(sub) >= 4:
                    try:
                        pad_rot = float(sym_str(sub[3]))
                    except ValueError:
                        pass
            elif st == "size":
                sx, sy = float(sym_str(sub[1])), float(sym_str(sub[2]))
            elif st == "layers":
                layers = tuple(sym_str(x) for x in sub[1:])
            elif st == "net" and len(sub) >= 2:
                net = net_of(sub)
            elif st == "drill":
                for tok in sub[1:]:
                    try:
                        drill_d = max(drill_d, float(sym_str(tok)))
                    except ValueError:
                        pass
        pads.append(
            PlacedPad(
                number=sym_str(c[1]),
                net=net,
                kind=sym_str(c[2]),
                shape=sym_str(c[3]),
                xy=to_board(fx, fy, frot, lx, ly),
                size=(max(sx, drill_d), max(sy, drill_d)),
                angle=pad_rot,
                layers=layers,
                local=(lx, ly),
                part_xy=(fx, fy),
                part_angle=frot,
            )
        )
    return pads
