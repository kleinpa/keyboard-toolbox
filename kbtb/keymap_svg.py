"""Render keyboard layout & keymap SVGs via keymap-drawer."""

from __future__ import annotations

import json
import re
from io import BytesIO, StringIO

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
            cfg.draw_config = DrawConfig.model_validate(cfg.draw_config.model_dump() | custom_cfg)
        layers = km_data.get("layers", {})
        combos = km_data.get("combos", [])
    else:
        sequence = list(kb.qmk.layout_sequence) if kb.qmk.layout_sequence else list(range(len(qmk_keys)))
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
    svg = _draw_outline(out.getvalue(), kb)
    if not keymap_yaml_text:
        # One unnamed layer: no header for it, and no room left for one.
        svg = _crop(_LABEL.sub("", svg, count=1))
    return svg


# Each layer's keys sit in a group offset by the layer's own, then by its header.
_LAYER = re.compile(
    r'<g transform="translate\((-?[\d.]+), (-?[\d.]+)\)" class="layer-[^"]*">\n'
    r"(?:(?!<g ).*\n)*?"
    r'<g transform="translate\((-?[\d.]+), (-?[\d.]+)\)">\n'
)
_KEY = re.compile(r'<g transform="translate\((-?[\d.]+), (-?[\d.]+)\)[^"]*" class="key keypos-(\d+)"')
_SIZE = re.compile(r'<svg width="(\d+)" height="(\d+)" viewBox="(-?\d+) (-?\d+) \d+ \d+"')
_LABEL = re.compile(r'<text [^>]*class="label"[^>]*>[^<]*</text>\n')
_OUTLINE = re.compile(r'<path d="M([^"]*) Z"[^>]*class="outline"')
_MARGIN = 8  # px around what is drawn


def _set_canvas(svg: str, lo_x: float, lo_y: float, hi_x: float, hi_y: float) -> str:
    w, h = round(hi_x - lo_x), round(hi_y - lo_y)
    return _SIZE.sub(f'<svg width="{w}" height="{h}" viewBox="{round(lo_x)} {round(lo_y)} {w} {h}"', svg, count=1)


def _crop(svg: str) -> str:
    """`svg`, one layer of it, cut down to its keys and outline."""
    layer = _LAYER.search(svg)
    if not layer:
        return svg
    dx, dy = float(layer[1]) + float(layer[3]), float(layer[2]) + float(layer[4])
    reach = 26 * 2**0.5  # half a key's diagonal, however it is turned
    xs, ys = [], []
    for x, y, _ in _KEY.findall(svg, layer.end()):
        xs += [float(x) - reach, float(x) + reach]
        ys += [float(y) - reach, float(y) + reach]
    if outline := _OUTLINE.search(svg):
        for point in outline[1].split(" L"):
            x, y = point.split(",")
            xs.append(float(x))
            ys.append(float(y))
    return _set_canvas(
        svg, min(xs) + dx - _MARGIN, min(ys) + dy - _MARGIN, max(xs) + dx + _MARGIN, max(ys) + dy + _MARGIN
    )


def _fit(mm: list[float], px: list[float]) -> tuple[float, float]:
    """The least-squares (scale, offset) taking `mm` to `px`."""
    n = len(mm)
    m_mean, p_mean = sum(mm) / n, sum(px) / n
    var = sum((m - m_mean) ** 2 for m in mm)
    scale = sum((m - m_mean) * (p - p_mean) for m, p in zip(mm, px)) / var if var else 1.0
    return scale, p_mean - scale * m_mean


def _draw_outline(svg: str, kb: Keyboard) -> str:
    """`svg` with the board's outline drawn behind each layer's keys, placed by where
    keymap-drawer drew the keys (each axis scaled on its own, as key units are)."""
    if not kb.outline_polygon:
        return svg
    sequence = list(kb.qmk.layout_sequence) or list(range(len(kb.keys)))
    layers = list(_LAYER.finditer(svg))
    if not layers:
        return svg
    first_keys = _KEY.findall(svg, layers[0].end())[: len(sequence)]
    poses = [kb.keys[sequence[int(pos)]].pose for _, _, pos in first_keys]
    sx, ox = _fit([p.x for p in poses], [float(x) for x, _, _ in first_keys])
    sy, oy = _fit([p.y for p in poses], [float(y) for _, y, _ in first_keys])
    points = [(sx * p.x + ox, sy * p.y + oy) for p in kb.outline_polygon]
    path = (
        '<path d="M' + " L".join(f"{x:.1f},{y:.1f}" for x, y in points) + ' Z" '
        # keymap-drawer's stylesheet sets every path's fill, so only a style overrides it.
        'style="fill: #eaeef2; stroke: #d0d7de; stroke-width: 1" class="outline"/>\n'
    )

    # Grow the canvas to hold each outline, which can reach past the keys.
    lo_x = lo_y = 0.0
    hi_x, hi_y = (float(v) for v in _SIZE.search(svg).groups()[:2])
    for layer in layers:
        dx, dy = float(layer[1]) + float(layer[3]), float(layer[2]) + float(layer[4])
        lo_x = min(lo_x, *(x + dx - _MARGIN for x, _ in points))
        hi_x = max(hi_x, *(x + dx + _MARGIN for x, _ in points))
        lo_y = min(lo_y, *(y + dy - _MARGIN for _, y in points))
        hi_y = max(hi_y, *(y + dy + _MARGIN for _, y in points))
    for layer in reversed(layers):
        svg = svg[: layer.end()] + path + svg[layer.end() :]
    return _set_canvas(svg, lo_x, lo_y, hi_x, hi_y)
