"""Parametric 2D plate DXFs and 3D STEP/STL plates & tray enclosures via build123d."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Callable
from math import cos, radians, sin

# ezdxf (which build123d imports) warns if it cannot write its cache, as in a Bazel sandbox.
os.environ.setdefault("XDG_CACHE_HOME", tempfile.gettempdir())

import ezdxf
import shapely.geometry
from build123d import (
    Align,
    Box,
    BuildLine,
    BuildPart,
    BuildSketch,
    Circle,
    Compound,
    Cylinder,
    ExportDXF,
    Location,
    Locations,
    Mode,
    Part,
    Polyline,
    Rectangle,
    RectangleRounded,
    Sketch,
    Unit,
    add,
    export_step,
    export_stl,
    extrude,
    make_face,
)

from kbtb.keyboard_pb2 import Keyboard
from kbtb.plate import cutout_padding, has_plate_stabilizer, stabilizer_offset_mm, switch_cutout_size

# Heights in mm, and the defaults for what `Keyboard.case_info` leaves unset.
PLATE_THICKNESS = 1.5
BOTTOM_THICKNESS = 2.0
WALL_MARGIN = 1.2
WALL_THICKNESS = 3.0
CAVITY_HEIGHT = 7.5
STANDOFF_DIAMETER = 5.2
STANDOFF_HEIGHT = 3.5
SOLDERED_STANDOFF_HEIGHT = 4.0
PCB_THICKNESS = 1.6
PCB_TO_PLATE = 3.5

# Written into every file in place of the time, so the same keyboard gives the same bytes.
STEP_TIMESTAMP = "2000-01-01T00:00:00"
ezdxf.options.write_fixed_meta_data_for_testing = True


def _ring_points(poly: shapely.geometry.Polygon) -> list[tuple[float, float]]:
    return [(float(x), float(y)) for x, y in poly.exterior.coords[:-1]]


def _outline_points(kb: Keyboard) -> list[tuple[float, float]]:
    return _ring_points(shapely.geometry.Polygon([(p.x, p.y) for p in kb.outline_polygon]).simplify(0.01))


def _make_outline_sketch(pts: list[tuple[float, float]]) -> Sketch:
    with BuildSketch() as sk:
        with BuildLine():
            Polyline(*pts, close=True)
        make_face()
    return sk.sketch


def _make_offset_outline_sketch(pts: list[tuple[float, float]], distance: float) -> Sketch:
    return _make_outline_sketch(
        _ring_points(shapely.geometry.Polygon(pts).buffer(distance, quad_segs=32).simplify(0.02))
    )


def _make_key_cutout_sketch(key: Keyboard.Key, switch: int, padding: float, corner_radius: float = 0.3) -> Sketch:
    size = switch_cutout_size(switch) + 2.0 * padding
    stab_s = stabilizer_offset_mm(key.stabilizer.size) if has_plate_stabilizer(key, switch) else None

    with BuildSketch() as local_sk:
        RectangleRounded(size, size, radius=corner_radius)
        if stab_s:
            with Locations(Location((0, 0), (0, 0, key.stabilizer.r))):
                pad2 = 2.0 * padding
                for sign in (-1.0, 1.0):
                    cx = sign * stab_s
                    with Locations((cx, -0.62)):
                        RectangleRounded(6.75 + pad2, 12.3 + pad2, radius=corner_radius)
                    with Locations((cx, -7.37)):
                        Rectangle(3.3 + pad2, 1.4 + pad2)
                    with Locations((cx + sign * 3.7875, 0.9)):
                        Rectangle(0.85 + pad2, 2.8 + pad2)
                with Locations((0, -1.4)):
                    Rectangle(2.0 * stab_s, 4.6 + pad2)

    return local_sk.sketch.moved(Location((key.pose.x, key.pose.y, 0), (0, 0, key.pose.r)))


def build_plate_sketch(
    kb: Keyboard,
    cutouts: bool = True,
    mounting_holes: bool = False,
) -> Sketch:
    with BuildSketch() as plate_sk:
        add(_make_outline_sketch(_outline_points(kb)))

        if cutouts:
            for key in kb.keys:
                add(_make_key_cutout_sketch(key, kb.switch, cutout_padding(kb)), mode=Mode.SUBTRACT)

        if mounting_holes and kb.hole_diameter > 0 and kb.hole_positions:
            with Locations(*[(h.x, h.y) for h in kb.hole_positions]):
                Circle(kb.hole_diameter / 2.0, mode=Mode.SUBTRACT)

    return plate_sk.sketch


def build_plate_part(kb: Keyboard, cutouts: bool = True, mounting_holes: bool = False) -> Part:
    """The top plate (with `cutouts`) or the bottom one, at its thickness."""
    if cutouts:
        thickness = kb.case_info.plate_thickness or PLATE_THICKNESS
    else:
        thickness = kb.case_info.bottom_thickness or BOTTOM_THICKNESS
    return extrude(build_plate_sketch(kb, cutouts=cutouts, mounting_holes=mounting_holes), amount=thickness)


def build_tray_case_part(kb: Keyboard) -> Part:
    """Build a parametric 3D tray enclosure with standoffs and a USB-C opening."""
    ci = kb.case_info
    bottom_t = ci.bottom_thickness or BOTTOM_THICKNESS
    wall_margin = ci.wall_margin or WALL_MARGIN
    wall_t = ci.wall_thickness or WALL_THICKNESS
    cavity_h = ci.inner_clearance_height or CAVITY_HEIGHT
    standoff_d = ci.standoff_diameter or STANDOFF_DIAMETER
    hole_d = kb.hole_diameter if kb.hole_diameter > 0 else 2.2

    soldered = kb.mounting_hardware == Keyboard.MOUNTING_SMT_STANDOFF_M2_4MM
    standoff_h = SOLDERED_STANDOFF_HEIGHT if soldered else STANDOFF_HEIGHT

    pts = _outline_points(kb)
    outer_sk = _make_offset_outline_sketch(pts, wall_margin + wall_t)
    inner_sk = _make_offset_outline_sketch(pts, wall_margin)

    total_h = bottom_t + cavity_h

    with BuildPart() as tray:
        add(extrude(outer_sk, amount=total_h))
        add(
            extrude(inner_sk, amount=cavity_h + 0.5).moved(Location((0, 0, bottom_t))),
            mode=Mode.SUBTRACT,
        )

        if soldered:  # the board brings its own standoffs: screw holes through the floor
            for h in kb.hole_positions:
                with Locations((h.x, h.y, bottom_t / 2)):
                    Cylinder(radius=hole_d / 2.0, height=bottom_t + 1, mode=Mode.SUBTRACT)
        else:
            for h in kb.hole_positions:
                with Locations((h.x, h.y, bottom_t)):
                    Cylinder(
                        radius=standoff_d / 2.0,
                        height=STANDOFF_HEIGHT,
                        align=(Align.CENTER, Align.CENTER, Align.MIN),
                    )
                with Locations((h.x, h.y, bottom_t + STANDOFF_HEIGHT + 0.1)):
                    Cylinder(
                        radius=hole_d / 2.0,
                        height=STANDOFF_HEIGHT + 0.5,
                        align=(Align.CENTER, Align.CENTER, Align.MAX),
                        mode=Mode.SUBTRACT,
                    )

        has_conn = kb.HasField("connector_pose") and (
            kb.connector_pose.x != 0 or kb.connector_pose.y != 0 or kb.connector_pose.r != 0
        )
        usb_pose = kb.connector_pose if has_conn else kb.controller_pose
        if usb_pose.x != 0 or usb_pose.y != 0:
            ang_rad = radians(usb_pose.r)
            nx = -sin(ang_rad)
            ny = cos(ang_rad)
            board_poly = shapely.geometry.Polygon(pts)
            probe_plus = shapely.geometry.Point(usb_pose.x + nx * 3.0, usb_pose.y + ny * 3.0)
            if board_poly.contains(probe_plus):
                nx, ny = -nx, -ny
            cut_x = usb_pose.x + nx * (wall_margin + wall_t / 2.0)
            cut_y = usb_pose.y + ny * (wall_margin + wall_t / 2.0)
            usb_z = bottom_t + standoff_h + PCB_THICKNESS
            with Locations(Location((cut_x, cut_y, usb_z), (0, 0, usb_pose.r))):
                Box(
                    12.0,
                    wall_t * 4.0 + 10.0,
                    6.5,
                    mode=Mode.SUBTRACT,
                )

    return tray.part


def write_plate_dxf(kb: Keyboard, output_path: str, cutouts: bool, mounting_holes: bool) -> None:
    exporter = ExportDXF(unit=Unit.MM)
    exporter.add_shape(build_plate_sketch(kb, cutouts=cutouts, mounting_holes=mounting_holes))
    exporter.write(output_path)


def _build_assembly(kb: Keyboard) -> Compound:
    """The case with the top plate where it sits above the PCB."""
    bottom_t = kb.case_info.bottom_thickness or BOTTOM_THICKNESS
    plate_z = bottom_t + STANDOFF_HEIGHT + PCB_THICKNESS + PCB_TO_PLATE
    plate = build_plate_part(kb).moved(Location((0, 0, plate_z)))
    return Compound(children=[build_tray_case_part(kb), plate])


# Everything `write_cad_artifact` can write, by name.
_WRITERS: dict[str, Callable[[Keyboard, str], None]] = {
    "plate_top_dxf": lambda kb, path: write_plate_dxf(kb, path, cutouts=True, mounting_holes=False),
    "plate_bottom_dxf": lambda kb, path: write_plate_dxf(kb, path, cutouts=False, mounting_holes=True),
    "plate_top_step": lambda kb, path: export_step(build_plate_part(kb), path, timestamp=STEP_TIMESTAMP),
    "case_step": lambda kb, path: export_step(_build_assembly(kb), path, timestamp=STEP_TIMESTAMP),
    "case_stl": lambda kb, path: export_stl(build_tray_case_part(kb), path),
}
CAD_ARTIFACTS = tuple(_WRITERS)


def write_cad_artifact(kb: Keyboard, output_path: str, artifact: str) -> None:
    """Write one of `CAD_ARTIFACTS` for `kb`."""
    _WRITERS[artifact](kb, output_path)
