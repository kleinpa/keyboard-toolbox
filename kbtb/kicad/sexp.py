"""Small helpers for KiCad S-expressions (as sexpdata parses and writes them)."""

from __future__ import annotations

import uuid
from typing import Any

import sexpdata
from sexpdata import Symbol as S

__all__ = ["S", "det_uuid", "flip_layer_name", "num", "sym_str"]

KBTB_UUID_NAMESPACE = uuid.UUID("9e1c4a82-3f41-4c22-8f60-5d9a1b2c3d4e")

_FLIP_LAYER_MAP = {
    "F.Cu": "B.Cu",
    "B.Cu": "F.Cu",
    "F.Adhes": "B.Adhes",
    "B.Adhes": "F.Adhes",
    "F.Paste": "B.Paste",
    "B.Paste": "F.Paste",
    "F.SilkS": "B.SilkS",
    "B.SilkS": "F.SilkS",
    "F.Silkscreen": "B.Silkscreen",
    "B.Silkscreen": "F.Silkscreen",
    "F.Mask": "B.Mask",
    "B.Mask": "F.Mask",
    "F.CrtYd": "B.CrtYd",
    "B.CrtYd": "F.CrtYd",
    "F.Fab": "B.Fab",
    "B.Fab": "F.Fab",
}


def det_uuid(key: str) -> str:
    return str(uuid.uuid5(KBTB_UUID_NAMESPACE, key))


def sym_str(node: Any) -> str:
    if isinstance(node, sexpdata.Symbol):
        return node.value()
    return str(node)


def num(val: float) -> float | int:
    v = round(float(val), 6)
    if v == 0:
        return 0
    if v.is_integer():
        return int(v)
    return v


def flip_layer_name(name: str) -> str:
    return _FLIP_LAYER_MAP.get(name, name)
