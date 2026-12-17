"""Placing parts on a board: poses, and the KiCad footprint transform (flip, rotate)."""

from __future__ import annotations

import copy
from math import cos, radians, sin
from typing import Any, NamedTuple

import sexpdata

from kbtb.kicad.sexp import S, det_uuid, flip_layer_name, num, sym_str

Point = tuple[float, float]


def to_board(fx: float, fy: float, angle: float, lx: float, ly: float) -> Point:
    """A point (lx, ly) of a footprint written at (fx, fy, angle) on the board, as KiCad
    places it: local coordinates as the board file stores them (already mirrored for a
    flipped footprint), turned by the file's angle (degrees, counter-clockwise on screen).
    The one footprint transform: placing parts, mounting blocks and reading boards use it."""
    ca, sa = cos(radians(angle)), sin(radians(angle))
    return (fx + ca * lx + sa * ly, fy - sa * lx + ca * ly)


class PcbPosition(NamedTuple):
    x: float
    y: float
    r: float = 0
    flip: bool = False

    def offset(self: PcbPosition, x=0, y=0, r=0, flip=False) -> PcbPosition:
        """This pose moved by (x, y) in its own frame (unmirrored), turned by r, and flipped
        if `flip`."""
        return PcbPosition(
            self.x + cos(radians(self.r)) * x - sin(radians(self.r)) * y,
            self.y + cos(radians(self.r)) * y + sin(radians(self.r)) * x,
            self.r + r,
            self.flip ^ flip,
        )

    def apply_point(self: PcbPosition, lx: float, ly: float) -> tuple[float, float]:
        """A footprint-local point (lx, ly) on the board, as KiCad places it: mirrored in y
        if the footprint is flipped, then turned by r (KiCad writes the angle as -r)."""
        return to_board(self.x, self.y, -self.r, lx, -ly if self.flip else ly)


def _upgrade_and_prepare_footprint(
    raw: list[Any],
    lib_nickname: str,
    fp_name: str,
    reference: str,
    value: str,
    pose: PcbPosition,
    reference_visible: bool,
    value_visible: bool,
    keep_upright: bool,
    clear_top: bool,
    pad_nets: dict[str, str],
    uuid_prefix: str,
    lcsc: str | None = None,
    teardrops: bool = False,
    assembled: bool = True,
) -> list[Any]:
    """Normalize a KiCad 5/6/7/8+ .kicad_mod AST into a placed KiCad 8+ board footprint.

    A footprint that is not `assembled` is marked excluded from the BOM and position files,
    so PCBA outputs leave it off."""
    board_angle = num((-pose.r) % 360.0)
    top_layer = "B.Cu" if pose.flip else "F.Cu"

    out: list[Any] = [
        S("footprint"),
        f"{lib_nickname}:{fp_name}",
        [S("layer"), top_layer],
        [S("uuid"), det_uuid(f"{uuid_prefix}/fp")],
        [S("at"), num(pose.x), num(pose.y), board_angle],
    ]

    has_ref_prop = False
    has_val_prop = False
    has_attr = False
    child_idx = 0

    for item in raw[1:]:
        if not (isinstance(item, list) and item):
            continue
        tag = sym_str(item[0])

        # Strip file-level metadata headers not valid inside board footprints
        if tag in ("version", "generator", "generator_version", "layer", "tedit", "tstamp", "uuid", "at"):
            continue

        node = copy.deepcopy(item)

        if tag == "attr" and not assembled:
            _exclude_from_assembly(node)
            has_attr = True

        if clear_top and _node_is_on_front_silk(node):
            continue

        if tag == "fp_text" and len(node) >= 3:
            kind = sym_str(node[1])
            if kind in ("reference", "value"):
                prop_name = "Reference" if kind == "reference" else "Value"
                prop_val = reference if kind == "reference" else value
                visible = reference_visible if kind == "reference" else value_visible
                node = _fp_text_to_property(
                    node,
                    prop_name=prop_name,
                    prop_val=prop_val,
                    pose=pose,
                    visible=visible,
                    item_uuid=det_uuid(f"{uuid_prefix}/prop/{prop_name}"),
                )
                if kind == "reference":
                    has_ref_prop = True
                else:
                    has_val_prop = True
                out.append(node)
                continue

        if tag == "property" and len(node) >= 3:
            prop_name = sym_str(node[1])
            if prop_name == "Reference":
                has_ref_prop = True
                node[2] = reference
                _update_property_node(
                    node,
                    pose=pose,
                    visible=reference_visible,
                    item_uuid=det_uuid(f"{uuid_prefix}/prop/Reference"),
                )
            elif prop_name == "Value":
                has_val_prop = True
                node[2] = value
                _update_property_node(
                    node,
                    pose=pose,
                    visible=value_visible,
                    item_uuid=det_uuid(f"{uuid_prefix}/prop/Value"),
                )
            else:
                _update_property_node(
                    node,
                    pose=pose,
                    visible=not _has_hide(node),
                    item_uuid=det_uuid(f"{uuid_prefix}/prop/{prop_name}"),
                )
            out.append(node)
            continue

        child_idx += 1
        if pose.flip:
            _flip_child_node_in_place(node)
        _rotate_pad_or_text_angle(node, board_angle)

        if tag == "pad" and len(node) >= 2:
            pad_num = sym_str(node[1])
            _normalize_pad_layers(node)
            # Remove any existing net before setting
            node[:] = [c for c in node if not (isinstance(c, list) and c and sym_str(c[0]) == "net")]
            if pad_num in pad_nets:
                node.append([S("net"), pad_nets[pad_num]])
            if teardrops and len(node) >= 3 and sym_str(node[2]) == "thru_hole":
                node[:] = [c for c in node if not (isinstance(c, list) and c and sym_str(c[0]) == "teardrops")]
                node.append(
                    [
                        S("teardrops"),
                        [S("best_length_ratio"), 0.5],
                        [S("max_length"), 1.2],
                        [S("best_width_ratio"), 0.5],
                        [S("max_width"), 2],
                        [S("curved_edges"), S("yes")],
                        [S("filter_ratio"), 0.9],
                        [S("enabled"), S("yes")],
                        [S("allow_two_segments"), S("yes")],
                    ]
                )
            _ensure_uuid(node, det_uuid(f"{uuid_prefix}/pad/{pad_num}/{child_idx}"))
        elif tag.startswith("fp_"):
            _ensure_uuid(node, det_uuid(f"{uuid_prefix}/{tag}/{child_idx}"))

        out.append(node)

    if not has_ref_prop:
        out.insert(
            5,
            _make_property(
                "Reference",
                reference,
                y_off=-2.0,
                layer="B.SilkS" if pose.flip else "F.SilkS",
                pose=pose,
                visible=reference_visible,
                keep_upright=keep_upright,
                item_uuid=det_uuid(f"{uuid_prefix}/prop/Reference"),
            ),
        )
    if not has_val_prop:
        out.insert(
            6,
            _make_property(
                "Value",
                value,
                y_off=2.0,
                layer="B.Fab" if pose.flip else "F.Fab",
                pose=pose,
                visible=value_visible,
                keep_upright=False,
                item_uuid=det_uuid(f"{uuid_prefix}/prop/Value"),
            ),
        )
    if lcsc:
        out.insert(
            7,
            _make_property(
                "LCSC",
                lcsc,
                y_off=0.0,
                layer="B.Fab" if pose.flip else "F.Fab",
                pose=pose,
                visible=False,
                keep_upright=False,
                item_uuid=det_uuid(f"{uuid_prefix}/prop/LCSC"),
            ),
        )

    if not assembled and not has_attr:
        attr = [S("attr")]
        _exclude_from_assembly(attr)
        last_prop = max(i for i, n in enumerate(out) if isinstance(n, list) and sym_str(n[0]) == "property")
        out.insert(last_prop + 1, attr)

    return out


def _exclude_from_assembly(attr: list[Any]) -> None:
    flags = {sym_str(a) for a in attr[1:]}
    for flag in ("exclude_from_pos_files", "exclude_from_bom"):
        if flag not in flags:
            attr.append(S(flag))


def _node_is_on_front_silk(node: list[Any]) -> bool:
    for child in node[1:]:
        if isinstance(child, list) and len(child) >= 2 and sym_str(child[0]) == "layer":
            if sym_str(child[1]) in ("F.SilkS", "F.Silkscreen"):
                return True
    return False


def _has_hide(node: list[Any]) -> bool:
    for child in node[1:]:
        if isinstance(child, sexpdata.Symbol) and child.value() == "hide":
            return True
        if isinstance(child, list) and child and sym_str(child[0]) == "hide":
            return len(child) < 2 or sym_str(child[1]) != "no"
    return False


def _ensure_uuid(node: list[Any], item_uuid: str) -> None:
    node[:] = [c for c in node if not (isinstance(c, list) and c and sym_str(c[0]) in ("uuid", "tstamp"))]
    node.append([S("uuid"), item_uuid])


def _normalize_pad_layers(pad_node: list[Any]) -> None:
    for child in pad_node[1:]:
        if isinstance(child, list) and child and sym_str(child[0]) == "layers":
            for i in range(1, len(child)):
                child[i] = sym_str(child[i])


def _add_mirror_justify(effects_node: list[Any]) -> None:
    for child in effects_node[1:]:
        if isinstance(child, list) and child and sym_str(child[0]) == "justify":
            existing = {sym_str(x) for x in child[1:]}
            if "mirror" not in existing:
                child.append(S("mirror"))
            return
    effects_node.append([S("justify"), S("mirror")])


def _make_property(
    name: str,
    val: str,
    y_off: float,
    layer: str,
    pose: PcbPosition,
    visible: bool,
    keep_upright: bool,
    item_uuid: str,
) -> list[Any]:
    board_angle = num((-pose.r) % 360.0)
    effects: list[Any] = [S("effects"), [S("font"), [S("size"), 1, 1], [S("thickness"), 0.15]]]
    if pose.flip:
        _add_mirror_justify(effects)
    prop: list[Any] = [
        S("property"),
        name,
        val,
        [S("at"), 0, num(-y_off if pose.flip else y_off), board_angle],
        [S("layer"), layer],
    ]
    if not keep_upright:
        prop.append([S("unlocked"), S("yes")])
    if not visible:
        prop.append([S("hide"), S("yes")])
    prop.append([S("uuid"), item_uuid])
    prop.append(effects)
    return prop


def _fp_text_to_property(
    fp_text: list[Any],
    prop_name: str,
    prop_val: str,
    pose: PcbPosition,
    visible: bool,
    item_uuid: str,
) -> list[Any]:
    at_node = [S("at"), 0, 0, num((-pose.r) % 360.0)]
    layer_node = [S("layer"), "B.SilkS" if pose.flip else "F.SilkS"]
    effects_node = [S("effects"), [S("font"), [S("size"), 1, 1], [S("thickness"), 0.15]]]

    for child in fp_text[3:]:
        if isinstance(child, list) and child:
            ctag = sym_str(child[0])
            if ctag == "at" and len(child) >= 3:
                lx = float(sym_str(child[1]))
                ly = float(sym_str(child[2]))
                lrot = 0.0
                if len(child) >= 4:
                    try:
                        lrot = float(sym_str(child[3]))
                    except ValueError:
                        lrot = 0.0
                if pose.flip:
                    ly = -ly
                    lrot = (-lrot) % 360.0
                total_rot = num((lrot - pose.r) % 360.0)
                at_node = [S("at"), num(lx), num(ly), total_rot]
            elif ctag == "layer" and len(child) >= 2:
                lname = sym_str(child[1])
                if pose.flip:
                    lname = flip_layer_name(lname)
                layer_node = [S("layer"), lname]
            elif ctag == "effects":
                effects_node = copy.deepcopy(child)

    if pose.flip:
        _add_mirror_justify(effects_node)

    prop: list[Any] = [S("property"), prop_name, prop_val, at_node, layer_node]
    if not visible:
        prop.append([S("hide"), S("yes")])
    prop.append([S("uuid"), item_uuid])
    prop.append(effects_node)
    return prop


def _update_property_node(
    prop: list[Any],
    pose: PcbPosition,
    visible: bool,
    item_uuid: str,
) -> None:
    if pose.flip:
        _flip_child_node_in_place(prop)
    _rotate_pad_or_text_angle(prop, num((-pose.r) % 360.0))
    prop[:] = [
        c
        for c in prop
        if not (
            (isinstance(c, sexpdata.Symbol) and c.value() == "hide")
            or (isinstance(c, list) and c and sym_str(c[0]) in ("hide", "uuid", "tstamp"))
        )
    ]
    if not visible:
        prop.append([S("hide"), S("yes")])
    prop.append([S("uuid"), item_uuid])


def _flip_child_node_in_place(node: list[Any]) -> None:
    """Mirror a footprint child item across the X-axis (local Y -> -Y, F.* <-> B.*)."""
    if not (isinstance(node, list) and node):
        return
    tag = sym_str(node[0])

    if tag in ("start", "end", "center", "mid", "xy") and len(node) >= 3:
        node[1] = num(float(sym_str(node[1])))
        node[2] = num(-float(sym_str(node[2])))
        return

    if tag == "at" and len(node) >= 3:
        # Don't negate 3D model (xyz ...)
        if isinstance(node[1], list):
            return
        node[1] = num(float(sym_str(node[1])))
        node[2] = num(-float(sym_str(node[2])))
        if len(node) >= 4:
            try:
                ang = float(sym_str(node[3]))
                node[3] = num((-ang) % 360.0)
            except ValueError:
                pass
        return

    if tag == "angle" and len(node) >= 2:
        node[1] = num(-float(sym_str(node[1])))
        return

    if tag == "layer" and len(node) >= 2:
        node[1] = flip_layer_name(sym_str(node[1]))
        return

    if tag == "layers":
        for i in range(1, len(node)):
            node[i] = flip_layer_name(sym_str(node[i]))
        return

    if tag == "effects":
        _add_mirror_justify(node)
        return

    if tag == "model":
        # Flip 3D model Z offset / X rotation when mounted on B.Cu
        for child in node[1:]:
            if isinstance(child, list) and child and sym_str(child[0]) == "rotate":
                for sub in child[1:]:
                    if isinstance(sub, list) and len(sub) >= 4 and sym_str(sub[0]) == "xyz":
                        rx = float(sym_str(sub[1]))
                        sub[1] = num((rx + 180.0) % 360.0)
        return

    for child in node[1:]:
        if isinstance(child, list):
            _flip_child_node_in_place(child)


def _rotate_pad_or_text_angle(node: list[Any], board_angle: float) -> None:
    """In KiCad .kicad_pcb, pad and text (at x y angle) store absolute orientation (local + footprint)."""
    if not (isinstance(node, list) and node):
        return
    tag = sym_str(node[0])
    if tag not in ("pad", "fp_text", "property"):
        return
    for child in node[1:]:
        if isinstance(child, list) and len(child) >= 3 and sym_str(child[0]) == "at":
            local_rot = 0.0
            unlocked_tail = []
            if len(child) >= 4:
                try:
                    local_rot = float(sym_str(child[3]))
                    unlocked_tail = child[4:]
                except ValueError:
                    unlocked_tail = child[3:]
            total = num((local_rot + float(board_angle)) % 360.0)
            child[:] = [S("at"), child[1], child[2], total, *unlocked_tail]
            return
