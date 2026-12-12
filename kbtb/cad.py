"""Parametric 2D plate DXFs and 3D STEP/STL plates & tray enclosures via build123d."""

from __future__ import annotations

import os
import tempfile
from math import cos, radians, sin

# Avoid ezdxf cache warning inside read-only Bazel sandboxes before importing build123d
if "XDG_CACHE_HOME" not in os.environ:
    os.environ["XDG_CACHE_HOME"] = tempfile.gettempdir()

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
from kbtb.plate import stabilizer_offset_mm, switch_cutout_size


def _outline_points(kb: Keyboard) -> list[tuple[float, float]]:
    poly = shapely.geometry.Polygon([(o.x, o.y) for o in kb.outline_polygon]).simplify(0.01)
    coords = list(poly.exterior.coords)
    if len(coords) > 1 and coords[0] == coords[-1]:
        coords = coords[:-1]
    return [(float(x), float(y)) for x, y in coords]


def _make_outline_sketch(pts: list[tuple[float, float]]) -> Sketch:
    with BuildSketch() as sk:
        with BuildLine():
            Polyline(*pts, close=True)
        make_face()
    return sk.sketch


def _make_offset_outline_sketch(pts: list[tuple[float, float]], distance: float) -> Sketch:
    poly = shapely.geometry.Polygon(pts).buffer(distance, quad_segs=32).simplify(0.02)
    coords = list(poly.exterior.coords)
    if len(coords) > 1 and coords[0] == coords[-1]:
        coords = coords[:-1]
    return _make_outline_sketch([(float(x), float(y)) for x, y in coords])


def _make_key_cutout_sketch(
    key: Keyboard.Key, padding: float, corner_radius: float = 0.3, switch=Keyboard.SWITCH_CHERRY_MX
) -> Sketch:
    size = switch_cutout_size(switch) + 2.0 * padding
    choc = switch == Keyboard.SWITCH_KAILH_PG1350
    stab_s = stabilizer_offset_mm(key.stabilizer.size) if key.HasField("stabilizer") and not choc else None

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
    pts = _outline_points(kb)
    padding = (
        kb.case_info.cutout_padding
        if kb.HasField("case_info") and kb.case_info.cutout_padding > 0
        else 0.05
    )

    with BuildSketch() as plate_sk:
        add(_make_outline_sketch(pts))

        if cutouts:
            for key in kb.keys:
                add(_make_key_cutout_sketch(key, padding=padding, switch=kb.switch), mode=Mode.SUBTRACT)

        if mounting_holes and kb.hole_diameter > 0 and kb.hole_positions:
            with Locations(*[(h.x, h.y) for h in kb.hole_positions]):
                Circle(kb.hole_diameter / 2.0, mode=Mode.SUBTRACT)

    return plate_sk.sketch


def build_plate_part(
    kb: Keyboard,
    cutouts: bool = True,
    mounting_holes: bool = False,
    thickness: float | None = None,
) -> Part:
    if thickness is None:
        if cutouts:
            thickness = (
                kb.case_info.plate_thickness
                if kb.HasField("case_info") and kb.case_info.plate_thickness > 0
                else 1.5
            )
        else:
            thickness = (
                kb.case_info.bottom_thickness
                if kb.HasField("case_info") and kb.case_info.bottom_thickness > 0
                else 2.0
            )

    sk = build_plate_sketch(kb, cutouts=cutouts, mounting_holes=mounting_holes)
    return extrude(sk, amount=thickness)


def build_tray_case_part(kb: Keyboard) -> Part:
    """Build a parametric 3D tray enclosure with standoffs and a USB-C opening."""
    ci = kb.case_info
    bottom_t = ci.bottom_thickness if ci.bottom_thickness > 0 else 2.0
    wall_margin = ci.wall_margin if ci.wall_margin > 0 else 1.2
    wall_t = ci.wall_thickness if ci.wall_thickness > 0 else 3.0
    cavity_h = ci.inner_clearance_height if ci.inner_clearance_height > 0 else 7.5
    standoff_h = 3.5
    standoff_d = ci.standoff_diameter if ci.standoff_diameter > 0 else 5.2
    hole_d = kb.hole_diameter if kb.hole_diameter > 0 else 2.2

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

        if kb.hole_positions:
            for h in kb.hole_positions:
                with Locations((h.x, h.y, bottom_t)):
                    Cylinder(
                        radius=standoff_d / 2.0,
                        height=standoff_h,
                        align=(Align.CENTER, Align.CENTER, Align.MIN),
                    )
                with Locations((h.x, h.y, bottom_t + standoff_h + 0.1)):
                    Cylinder(
                        radius=hole_d / 2.0,
                        height=standoff_h + 0.5,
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
            usb_z = bottom_t + standoff_h + 1.6
            with Locations(Location((cut_x, cut_y, usb_z), (0, 0, usb_pose.r))):
                Box(
                    12.0,
                    wall_t * 4.0 + 10.0,
                    6.5,
                    mode=Mode.SUBTRACT,
                )

    return tray.part


def write_plate_dxf(kb: Keyboard, output_path: str, plate_type: str = "top") -> None:
    if plate_type == "top":
        sk = build_plate_sketch(kb, cutouts=True, mounting_holes=False)
    elif plate_type == "bottom":
        sk = build_plate_sketch(kb, cutouts=False, mounting_holes=True)
    else:
        raise ValueError(f"unknown plate_type: {plate_type}")
    exporter = ExportDXF(unit=Unit.MM)
    exporter.add_shape(sk)
    exporter.write(output_path)


def write_cad_artifact(kb: Keyboard, output_path: str, artifact: str) -> None:
    if artifact == "plate_top_dxf":
        write_plate_dxf(kb, output_path, plate_type="top")
    elif artifact == "plate_bottom_dxf":
        write_plate_dxf(kb, output_path, plate_type="bottom")
    elif artifact == "plate_top_step":
        export_step(build_plate_part(kb, cutouts=True, mounting_holes=False), output_path)
    elif artifact == "plate_bottom_step":
        export_step(build_plate_part(kb, cutouts=False, mounting_holes=True), output_path)
    elif artifact == "case_step":
        case_part = build_tray_case_part(kb)
        plate_part = build_plate_part(kb, cutouts=True, mounting_holes=False).moved(
            Location((0, 0, 2.0 + 3.5 + 1.6 + 3.5))
        )
        export_step(Compound(children=[case_part, plate_part]), output_path)
    elif artifact == "case_stl":
        export_stl(build_tray_case_part(kb), output_path)
    else:
        raise ValueError(f"unknown CAD artifact: {artifact}")
