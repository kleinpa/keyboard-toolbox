"""KiCad boards, written and read as S-expressions (KiCad 10).

* `sexp`: small S-expression helpers;
* `files`: footprint and block files, found in Bazel runfiles;
* `place`: poses and the footprint transform (flip, rotate);
* `emit`: the `Board` and the items placed on it, written out;
* `read`: a written board read back (its pads where they sit).
"""

from kbtb.kicad.emit import (
    Board,
    BoardState,
    PcbArc,
    PcbBlock,
    PcbCircle,
    PcbComponent,
    PcbCopperPoly,
    PcbPolygon,
    PcbSection,
    PcbText,
    PcbTrace,
    PcbVia,
    polygon_to_kicad_file,
)
from kbtb.kicad.place import PcbPosition
from kbtb.kicad.sexp import det_uuid

__all__ = [
    "Board",
    "BoardState",
    "PcbArc",
    "PcbBlock",
    "PcbCircle",
    "PcbComponent",
    "PcbCopperPoly",
    "PcbPolygon",
    "PcbPosition",
    "PcbSection",
    "PcbText",
    "PcbTrace",
    "PcbVia",
    "det_uuid",
    "polygon_to_kicad_file",
]
