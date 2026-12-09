"""Render keyboard layout & keymap SVGs via keymap-drawer."""

from __future__ import annotations

from io import BytesIO, StringIO
import json

import yaml
from keymap_drawer.config import Config, DrawConfig
from keymap_drawer.draw import KeymapDrawer

from kbtb.keyboard_pb2 import Keyboard
from kbtb.qmk import make_qmk_info_dict


def keyboard_to_keymap_svg(kb: Keyboard, keymap_yaml_text: str | None = None) -> str:
    """Render a vector SVG diagram of a Keyboard using keymap-drawer."""
    cfg = Config()
    qmk_info = make_qmk_info_dict(kb)
    layout_macro, layout_body = next(iter(qmk_info["layouts"].items()))
    qmk_keys = layout_body["layout"]

    if keymap_yaml_text:
        km_data = yaml.safe_load(keymap_yaml_text) or {}
        if custom_cfg := km_data.get("draw_config"):
            cfg.draw_config = DrawConfig.model_validate(
                cfg.draw_config.model_dump() | custom_cfg
            )
        layers = km_data.get("layers", {})
        combos = km_data.get("combos", [])
    else:
        sequence = (
            list(kb.qmk.layout_sequence)
            if kb.qmk.layout_sequence
            else list(range(len(qmk_keys)))
        )
        layers = {
            kb.name or "layout": [str(idx) for idx in sequence],
        }
        combos = []

    qmk_bytes = BytesIO(json.dumps(qmk_info).encode("utf-8"))
    out = StringIO()
    drawer = KeymapDrawer(
        config=cfg,
        out=out,
        layers=layers,
        layout={
            "qmk_info_json": qmk_bytes,
            "layout_name": layout_macro,
        },
        combos=combos,
    )
    drawer.print_board()
    return out.getvalue()
