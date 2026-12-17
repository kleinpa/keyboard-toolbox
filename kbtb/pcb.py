"""A keyboard's PCB: its controller, switches and routing, as a KiCad board."""

import shapely.geometry

from kbtb.board_frame import board_frame
from kbtb.controllers import controller_items
from kbtb.keyboard_pb2 import Keyboard
from kbtb.kicad import Board, PcbCircle, PcbPosition, PcbSection, PcbText
from kbtb.mk4_router.board import route_keyboard
from kbtb.switches import switch_profile


def generate_kicad_pcb_file(kb: Keyboard) -> bytes:
    """The board `kb` describes, as a `.kicad_pcb` file."""
    frame = board_frame(kb)
    outline = shapely.geometry.Polygon([frame.xy(p.x, p.y) for p in kb.outline_polygon])
    holes = [PcbCircle(*frame.xy(h.x, h.y), kb.hole_diameter) for h in kb.hole_positions if kb.hole_diameter > 0]

    matrix = {f"matrix-{pin}" for k in kb.keys for pin in (k.controller_pin_low, k.controller_pin_high)}
    section = PcbSection("keyboard", {"ground", "usb_vbus", "usb_dp", "usb_dn"} | matrix)
    for item, mapping in controller_items(kb, frame.pose, matrix):
        section = section.add(item, mapping)

    profile = switch_profile(kb.switch)
    cells = [profile.cell(f"switch-{i}", PcbPosition(*frame.pose(key.pose)), key) for i, key in enumerate(kb.keys)]
    for key, cell in zip(kb.keys, cells):
        section = section.add(
            cell.section,
            {"a": f"matrix-{key.controller_pin_low}", "b": f"matrix-{key.controller_pin_high}"},
        )

    components = [route_keyboard(kb, section, outline, holes, cells)]
    if kb.info_text:
        components.append(PcbText(PcbPosition(*frame.pose(kb.info_pose), flip=True), kb.info_text, size=1.3))

    return Board(outline, components, holes).to_bytes()
