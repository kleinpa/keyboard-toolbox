"""Switch profiles: everything the rest of the toolbox needs to know about a switch type.

A `SwitchProfile` names the switch footprint and builds one key's matrix cell (switch,
diode, the pre-routed link between them) as a `SwitchCell`, which reports where each matrix
net meets the key and on which layer its matrix trace runs. The pin planner uses the
profile's rough anchors before any footprint exists; the router asks it whether the
footprint's mounting holes leave room for traces between them.

Board-level choices (ribbon channels, which layer carries what across the board) belong to
the board, not here: a board is designed around one switch type.

Cells have two ports: "a" for the row net (`controller_pin_low`) and "b" for the column net
(`controller_pin_high`). Coordinates are KiCad's (y down).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from kbtb.autorouter import make_teardrop_poly
from kbtb.keyboard_pb2 import Keyboard
from kbtb.kicad import PcbComponent, PcbCopperPoly, PcbPosition, PcbSection

Point = tuple[float, float]

MODULES = "com_github_kleinpa_keyboardtoolbox/kbtb/kicad_modules"


@dataclass(frozen=True)
class MatrixPad:
    """Where a matrix net meets a key."""

    xy: Point
    layer: str  # the layer the net's matrix trace is routed on
    through_hole: bool  # reachable from either copper layer


@dataclass(frozen=True)
class SwitchCell:
    section: PcbSection
    row: MatrixPad
    col: MatrixPad


@dataclass(frozen=True)
class SwitchProfile:
    name: str
    footprint: str  # KiCad library id of the switch footprint
    # Key-local (unrotated key frame) rough spots where the row / column net leave a key,
    # for planning controller pins before the board exists.
    row_anchor: Point
    col_anchor: Point
    # Keep the footprint's mounting holes as separate keepouts (room for a trace between
    # them) rather than one hull around the lot.
    separate_holes: bool
    cell: Callable[[str, PcbPosition, Keyboard.Key], SwitchCell]

    def component(self, pose: PcbPosition) -> PcbComponent:
        return PcbComponent(
            self.footprint,
            "SW",
            pose=pose,
            value_visible=False,
            reference_visible=False,
            pins=["a", "b"],
            teardrops=True,
        )


def diode_sod323(val: str, pose: PcbPosition, lcsc: str | None = "C2128"):
    return PcbComponent(
        "com_gitlab_kicad_libraries_kicad_footprints/Diode_SMD.pretty:D_SOD-323",
        reference_prefix="D",
        pose=pose,
        value=val,
        reference_visible=False,  # one per key: the labels only clutter the silkscreen
        keep_upright=True,
        pins=["a", "b"],
        lcsc=lcsc,
    )


def mx_stabilizer(size: float, pose: PcbPosition):
    if 2.0 <= size < 3.0:
        mod = "Stab_Cherry_MX_2.00u_PCB"
    elif 3.0 <= size < 6.0:
        mod = "Stab_Cherry_MX_3.00u_PCB"
    elif 6.0 <= size < 7.0:
        mod = "Stab_Cherry_MX_6.25u_PCB"
    elif size >= 7.0:
        mod = "Stab_Cherry_MX_7.00u_PCB"
    else:
        raise RuntimeError(f"unknown mx_stabilizer size: {size}")
    return PcbComponent(
        f"{MODULES}:{mod}",
        "ST",
        pose=pose,
        value_visible=False,
        reference_visible=False,
    )


# --- Cherry MX -------------------------------------------------------------------------


def _mx_cell(id: str, pose: PcbPosition, key: Keyboard.Key) -> SwitchCell:
    """One Cherry MX switch + its SOD-323 diode, with the pre-routed switch-to-diode trace.

    Row -> switch pin 1 (THT, routed on F.Cu); column -> diode pad 2 (B.Cu)."""
    cmp = PcbSection(id, {"a", "b", "switch-to-diode"})
    sw = CHERRY_MX.component(pose.offset(r=key.switch_r))
    diode = diode_sod323("4148", pose.offset(-5, -5.5, 180, flip=True))

    cmp = cmp.add(sw, {"a": "a", "b": "switch-to-diode"})
    cmp = cmp.add(diode, {"b": "b", "a": "switch-to-diode"})

    # Pre-routed switch-to-diode trace on B.Cu: direct straight line (no arbitrary bow)
    # with a real filled copper teardrop flaring out of the round Cherry MX THT switch pad.
    diode_layer = "B.Cu" if diode.pose.flip else "F.Cu"
    sw_p2 = sw.pad_xy(2)
    d_p1 = diode.pad_xy(1)
    sw_rot = key.switch_r % 360.0
    if 135.0 <= sw_rot <= 225.0:
        wp = pose.offset(0.0, -3.3)
        cmp = cmp.arc("switch-to-diode", sw_p2, (wp.x, wp.y), d_p1, width=0.45, layer=diode_layer)
        exit_dir = (wp.x - sw_p2[0], wp.y - sw_p2[1])
    else:
        cmp = cmp.trace("switch-to-diode", [sw_p2, d_p1], width=0.45, layer=diode_layer)
        exit_dir = (d_p1[0] - sw_p2[0], d_p1[1] - sw_p2[1])
    td_pts = make_teardrop_poly(sw_p2, exit_dir, pad_radius=1.1, trace_width=0.45)
    if td_pts:
        cmp = cmp.add(PcbCopperPoly("switch-to-diode", td_pts, layer=diode_layer), {"switch-to-diode": "switch-to-diode"})

    if key.HasField("stabilizer") and key.stabilizer.size >= 2.0:
        cmp = cmp.add(mx_stabilizer(key.stabilizer.size, pose.offset(r=-key.stabilizer.r)))

    return SwitchCell(
        cmp,
        row=MatrixPad(sw.pad_xy(1), "F.Cu", through_hole=True),
        col=MatrixPad(diode.pad_xy(2), diode_layer, through_hole=False),
    )


CHERRY_MX = SwitchProfile(
    name="Cherry MX",
    footprint=f"{MODULES}:SW_Cherry_MX_PCB",
    row_anchor=(-5.0, -5.5),
    col_anchor=(2.54, -5.08),
    separate_holes=False,
    cell=_mx_cell,
)


# --- Kailh Choc v1 ---------------------------------------------------------------------
#
#   column  -> switch pin 2 (0, -5.9), routed on F.Cu
#   switch pin 1 (5, -3.8) -> diode anode, short straight drop on B.Cu
#   diode cathode -> row, routed on B.Cu (the controller side) along the top of the key
# Current flows column -> switch -> diode -> row (same polarity as the MX cell).
CHOC_DIODE_CENTER = (5.0, -6.45)  # far (row) pad stays >0.56 mm inside a key-hugging outline


def _choc_diode(pose: PcbPosition, sw_pad1: Point) -> PcbComponent:
    """Upright SOD-323 above switch pin 1, anode (pad 2) toward the switch."""
    best = None
    for r in (90, 270):
        d = diode_sod323("4148", pose.offset(*CHOC_DIODE_CENTER, r, flip=True))
        ax, ay = d.pad_xy(2)
        dist = (ax - sw_pad1[0]) ** 2 + (ay - sw_pad1[1]) ** 2
        if best is None or dist < best[0]:
            best = (dist, d)
    assert best is not None
    return best[1]


def _choc_cell(id: str, pose: PcbPosition, key: Keyboard.Key) -> SwitchCell:
    cmp = PcbSection(id, {"a", "b", "switch-to-diode"})
    sw = KAILH_CHOC_V1.component(pose.offset(r=key.switch_r))
    diode = _choc_diode(pose, sw.pad_xy(1))
    cmp = cmp.add(sw, {"a": "switch-to-diode", "b": "b"})
    cmp = cmp.add(diode, {"a": "a", "b": "switch-to-diode"})  # pad 1 cathode -> row, pad 2 anode -> switch
    sw_p1, d_anode = sw.pad_xy(1), diode.pad_xy(2)
    cmp = cmp.trace("switch-to-diode", [sw_p1, d_anode], width=0.45, layer="B.Cu")
    td_pts = make_teardrop_poly(sw_p1, (d_anode[0] - sw_p1[0], d_anode[1] - sw_p1[1]), pad_radius=1.0, trace_width=0.45)
    if td_pts:
        cmp = cmp.add(PcbCopperPoly("switch-to-diode", td_pts, layer="B.Cu"), {"switch-to-diode": "switch-to-diode"})
    return SwitchCell(
        cmp,
        row=MatrixPad(diode.pad_xy(1), "B.Cu", through_hole=False),
        col=MatrixPad(sw.pad_xy(2), "F.Cu", through_hole=True),
    )


KAILH_CHOC_V1 = SwitchProfile(
    name="Kailh Choc v1",
    footprint=f"{MODULES}:SW_Kailh_Choc_V1_PCB",
    row_anchor=(5.0, -7.5),  # the diode cathode above pin 1
    col_anchor=(0.0, -5.9),  # switch pin 2
    separate_holes=True,
    cell=_choc_cell,
)


PROFILES: dict[int, SwitchProfile] = {
    Keyboard.SWITCH_CHERRY_MX: CHERRY_MX,
    Keyboard.SWITCH_KAILH_PG1350: KAILH_CHOC_V1,
}


def switch_profile(switch: int) -> SwitchProfile:
    if switch not in PROFILES:
        raise RuntimeError(f"unsupported switch: {Keyboard.SwitchCompatibility.Name(switch)}")
    return PROFILES[switch]


def footprint_holes_separate(footprint_id: str) -> bool:
    """Whether a placed footprint (by library id, any library prefix) is a switch whose
    mounting holes should stay separate keepouts."""
    return any(p.separate_holes and p.footprint.split(":")[-1] in footprint_id for p in PROFILES.values())
