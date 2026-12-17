"""Generate QMK data-driven info.json / keyboard.json files."""

import json
from math import cos, radians, sin

from kbtb.controllers import MATRIX_PINS
from kbtb.keyboard_pb2 import Keyboard
from kbtb.layout import generate_placeholders, switch_unit

# Each controller's (processor, bootloader), as QMK names them.
PROCESSORS = {
    Keyboard.CONTROLLER_PROMICRO: ("atmega32u4", "atmel-dfu"),
    Keyboard.CONTROLLER_ATMEGA32U4: ("atmega32u4", "atmel-dfu"),
    Keyboard.CONTROLLER_ATMEGA32U4_HUB2: ("atmega32u4", "atmel-dfu"),
    Keyboard.CONTROLLER_STM32F072: ("STM32F072", "stm32-dfu"),
    Keyboard.CONTROLLER_RP2040: ("RP2040", "rp2040"),
}


def _key_to_qmk_physical(key: Keyboard.Key, x_min: float, y_max: float, pitch: tuple[float, float]) -> dict:
    """A key as a QMK layout entry: in key units of `pitch` mm, y down from the layout's top,
    placed by its unrotated top-left corner and turned clockwise about (rx, ry)."""
    ku_x, ku_y = pitch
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
        # Turn the key about its own top-left corner (rx = x, ry = y), which then lies this
        # far from its centre.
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
    """QMK's `info.json` for `kb`: its controller, matrix pins and physical layout."""
    data: dict = {}

    if kb.name:
        data["keyboard_name"] = kb.name
    if kb.url:
        data["url"] = kb.url

    data["usb"] = {"pid": "0x23B0", "device_ver": "0x0001"}

    if kb.controller not in PROCESSORS:
        raise ValueError(f"unsupported controller: {Keyboard.Controller.Name(kb.controller)}")
    data["processor"], data["bootloader"] = PROCESSORS[kb.controller]
    data["diode_direction"] = "COL2ROW"
    pin_names = MATRIX_PINS[kb.controller]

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

    pitch = switch_unit(kb.switch)
    x_min, _, _, y_max = generate_placeholders(kb.keys, pitch).bounds

    def make_layout_entry(key: Keyboard.Key) -> dict:
        entry = _key_to_qmk_physical(key, x_min=x_min, y_max=y_max, pitch=pitch)
        entry["matrix"] = [
            rows.index(key.controller_pin_low),
            cols.index(key.controller_pin_high),
        ]
        return entry

    layout_macro = f"LAYOUT_{kb.qmk.layout}" if kb.qmk.layout else "LAYOUT"
    sequence = kb.qmk.layout_sequence or range(len(kb.keys))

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
