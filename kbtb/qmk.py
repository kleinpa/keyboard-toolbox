"""Generate QMK data-driven info.json / keyboard.json files."""

import json
from math import cos, radians, sin

from kbtb.keyboard_pb2 import Keyboard
from kbtb.layout import _unit_xy, generate_placeholders, switch_unit


def _key_to_qmk_physical(key: Keyboard.Key, x_min: float, y_max: float, ku: float | tuple[float, float] = 19.05) -> dict:
    """Convert center-origin math coordinates (+y up, +r CCW) to QMK physical layout coords (+y down, +r CW around rx/ry top-left).

    ku is the key pitch in mm, or an (x, y) pair for non-square units such as Choc spacing.
    """
    ku_x, ku_y = _unit_xy(ku)
    cx = (key.pose.x - x_min) / ku_x
    cy = -(key.pose.y - y_max) / ku_y
    w = key.unit_width if key.unit_width > 0 else 1.0
    h = key.unit_height if key.unit_height > 0 else 1.0
    r_qmk = -key.pose.r

    entry: dict = {}
    if abs(w - 1.0) > 1e-5:
        entry["w"] = round(w, 4)
    if abs(h - 1.0) > 1e-5:
        entry["h"] = round(h, 4)

    if abs(r_qmk) > 1e-5:
        # In QMK / KLE / keymap-drawer, a key with (x, y, w, h, r, rx, ry) is a w*h rect
        # whose unrotated top-left is (x, y) and which is rotated by r (CW degrees) about (rx, ry).
        # Choosing rx = x, ry = y (rotating about the key's own top-left corner):
        # center = (x, y) + R_cw(r_qmk) * (w/2, h/2)
        rad = radians(r_qmk)
        dx = (w / 2.0) * cos(rad) - (h / 2.0) * sin(rad)
        dy = (w / 2.0) * sin(rad) + (h / 2.0) * cos(rad)
        tl_x = round(cx - dx, 4)
        tl_y = round(cy - dy, 4)
        entry["x"] = tl_x
        entry["y"] = tl_y
        entry["r"] = round(r_qmk, 4)
        entry["rx"] = tl_x
        entry["ry"] = tl_y
    else:
        entry["x"] = round(cx - w / 2.0, 4)
        entry["y"] = round(cy - h / 2.0, 4)

    return entry


def make_qmk_info_dict(kb: Keyboard) -> dict:
    data: dict = {}

    if kb.name:
        data["keyboard_name"] = kb.name
    if kb.url:
        data["url"] = kb.url

    data["usb"] = {"pid": "0x23B0", "device_ver": "0x0001"}

    if kb.controller == Keyboard.CONTROLLER_PROMICRO:
        data["processor"] = "atmega32u4"
        data["bootloader"] = "atmel-dfu"
        data["diode_direction"] = "COL2ROW"
        pin_names = [
            "D3",
            "D2",
            "D1",
            "D0",
            "D4",
            "C6",
            "D7",
            "E6",
            "B4",
            "B5",
            "B6",
            "B2",
            "B3",
            "B1",
            "F7",
            "F6",
            "F5",
            "F4",
        ]
    elif kb.controller in (
        Keyboard.CONTROLLER_ATMEGA32U4,
        Keyboard.CONTROLLER_ATMEGA32U4_HUB2,
    ):
        data["processor"] = "atmega32u4"
        data["bootloader"] = "atmel-dfu"
        data["diode_direction"] = "COL2ROW"
        pin_names = [
            "B0",
            "B7",
            "D0",
            "D1",
            "D2",
            "D3",
            "D5",
            "D4",
            "D6",
            "D7",
            "B4",
            "B5",
            "B6",
            "C6",
            "C7",
            "F7",
            "F6",
            "F5",
            "F4",
            "F1",
            "F0",
            "E6",
        ]
    elif kb.controller == Keyboard.CONTROLLER_ATMEGA328:
        data["processor"] = "atmega328p"
        data["bootloader"] = "USBasp"
        data["diode_direction"] = "COL2ROW"
        pin_names = [
            "D0",
            "D1",
            "D4",
            "D6",
            "D7",
            "B0",
            "B1",
            "B2",
            "B3",
            "B4",
            "B5",
            "C0",
            "C1",
            "C2",
            "C3",
            "C4",
            "C5",
        ]
    elif kb.controller == Keyboard.CONTROLLER_STM32F072:
        data["processor"] = "STM32F072"
        data["bootloader"] = "stm32-dfu"
        data["diode_direction"] = "COL2ROW"
        pin_names = [
            "C13",
            "C14",
            "C15",
            "F0",
            "F1",
            "A0",
            "A1",
            "A2",
            "A3",
            "A4",
            "A5",
            "A6",
            "A7",
            "B0",
            "B1",
            "B2",
            "B10",
            "B11",
            "B12",
            "B13",
            "B14",
            "B15",
            "A8",
            "A9",
            "A10",
            "B3",
            "B4",
            "B5",
            "B6",
            "B7",
            "B8",
            "B9",
        ]
    elif kb.controller == Keyboard.CONTROLLER_RP2040:
        data["processor"] = "RP2040"
        data["bootloader"] = "rp2040"
        data["diode_direction"] = "COL2ROW"
        pin_names = [f"GP{i}" for i in range(30)]
    else:
        raise RuntimeError(f"unknown controller: {kb.controller}")

    data["features"] = {
        "backlight": False,
        "command": False,
        "console": False,
        "extrakey": False,
        "midi": False,
        "mousekey": False,
        "nkro": False,
        "rgblight": False,
        "unicode": False,
    }

    rows = list(dict.fromkeys(k.controller_pin_low for k in kb.keys))
    cols = list(dict.fromkeys(k.controller_pin_high for k in kb.keys))

    if set(rows) & set(cols):
        raise RuntimeError(f"pin in both row and column list rows={rows} cols={cols}")
    if not set(rows).issubset(range(len(pin_names))):
        raise RuntimeError(f"rows contains out-of-range pin rows={rows}")
    if not set(cols).issubset(range(len(pin_names))):
        raise RuntimeError(f"cols contains out-of-range pin cols={cols}")
    if len({(k.controller_pin_low, k.controller_pin_high) for k in kb.keys}) != len(kb.keys):
        raise RuntimeError("controller pin index assignments not unique")

    data["matrix_pins"] = {
        "cols": [pin_names[x] for x in cols],
        "rows": [pin_names[x] for x in rows],
    }

    ku = switch_unit(kb.switch)
    x_min, _, _, y_max = generate_placeholders(kb.keys, keyboard_unit=ku).bounds

    def make_layout_entry(key: Keyboard.Key) -> dict:
        entry = _key_to_qmk_physical(key, x_min=x_min, y_max=y_max, ku=ku)
        entry["matrix"] = [
            rows.index(key.controller_pin_low),
            cols.index(key.controller_pin_high),
        ]
        return entry

    layout_suffix = kb.qmk.layout if kb.qmk.layout else "default"
    layout_macro = f"LAYOUT_{layout_suffix}" if kb.qmk.layout else "LAYOUT"
    sequence = list(kb.qmk.layout_sequence) if kb.qmk.layout_sequence else list(range(len(kb.keys)))

    if kb.qmk.layout:
        data["community_layouts"] = [kb.qmk.layout]

    data["layouts"] = {
        layout_macro: {
            "layout": [make_layout_entry(kb.keys[i]) for i in sequence],
        }
    }
    return data


def make_qmk_info_file(kb: Keyboard) -> str:
    return json.dumps(make_qmk_info_dict(kb), indent=2) + "\n"
