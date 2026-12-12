"""Pure-Python KiCad 8/9/10 PCB S-expression generator powered by sexpdata."""

from __future__ import annotations

import copy
import os
import uuid
from math import cos, radians, sin
from typing import Any, NamedTuple

import sexpdata
import shapely
import shapely.affinity
import shapely.geometry
from runfiles import Runfiles
from sexpdata import Symbol as S

_RUNFILES = Runfiles.Create()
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

_FOOTPRINT_CACHE: dict[str, list[Any]] = {}
_FOOTPRINT_PADS_CACHE: dict[str, dict[str, tuple[float, float]]] = {}
_BLOCK_CACHE: dict[str, list[Any]] = {}


def _extract_raw_pad_positions(ref: str) -> dict[str, tuple[float, float]]:
    """Return mapping of pad_number -> local (x, y) from raw .kicad_mod AST (first occurrence per pad number)."""
    if ref not in _FOOTPRINT_PADS_CACHE:
        raw = _load_raw_footprint(ref)
        pads: dict[str, tuple[float, float]] = {}
        for item in raw[1:]:
            if isinstance(item, list) and len(item) >= 2 and _sym_str(item[0]) == "pad":
                pnum = _sym_str(item[1])
                if pnum in pads:
                    continue
                for child in item[2:]:
                    if isinstance(child, list) and len(child) >= 3 and _sym_str(child[0]) == "at":
                        pads[pnum] = (float(_sym_str(child[1])), float(_sym_str(child[2])))
                        break
        _FOOTPRINT_PADS_CACHE[ref] = pads
    return _FOOTPRINT_PADS_CACHE[ref]


def det_uuid(key: str) -> str:
    return str(uuid.uuid5(KBTB_UUID_NAMESPACE, key))


def _sym_str(node: Any) -> str:
    if isinstance(node, sexpdata.Symbol):
        return node.value()
    return str(node)


def _num(val: float) -> float | int:
    v = round(float(val), 6)
    if v == 0:
        return 0
    if v.is_integer():
        return int(v)
    return v


def _flip_layer_name(name: str) -> str:
    return _FLIP_LAYER_MAP.get(name, name)


def _resolve_footprint_file(ref: str) -> str:
    """Resolve a '<library_dir>:<footprint_name>' reference across Bazel runfiles."""
    library, name = ref.split(":", 1)
    # Normalize legacy workspace name alias
    if library.startswith("com_github_kleinpa_keyboardtoolbox/"):
        rel_local = library.split("com_github_kleinpa_keyboardtoolbox/", 1)[1]
    else:
        rel_local = None

    candidates = []
    if rel_local:
        candidates.extend(
            [
                f"_main/{rel_local}/{name}.kicad_mod",
                f"keyboard_toolbox/{rel_local}/{name}.kicad_mod",
                f"keyboard_toolbox+/{rel_local}/{name}.kicad_mod",
                f"{rel_local}/{name}.kicad_mod",
            ]
        )
    candidates.extend(
        [
            f"{library}/{name}.kicad_mod",
            f"+repos_bzlmod+{library}/{name}.kicad_mod",
            f"keyboard_toolbox++repos_bzlmod+{library}/{name}.kicad_mod",
            f"_main~repos_bzlmod~{library}/{name}.kicad_mod",
            f"keyboard_toolbox~repos_bzlmod~{library}/{name}.kicad_mod",
        ]
    )

    for cand in candidates:
        if _RUNFILES is not None:
            resolved = _RUNFILES.Rlocation(cand)
            if resolved and os.path.exists(resolved):
                return resolved
        if os.path.exists(cand):
            return cand

    # Fallback: scan RUNFILES_DIR if bzlmod canonical repo prefix differs
    runfiles_dir = os.environ.get("RUNFILES_DIR", "")
    if runfiles_dir and os.path.isdir(runfiles_dir):
        suffix = os.path.join(*library.split("/")[1:], f"{name}.kicad_mod") if "/" in library else f"{name}.kicad_mod"
        repo_base = library.split("/", 1)[0]
        for entry in sorted(os.listdir(runfiles_dir)):
            if repo_base in entry or (rel_local and entry in ("_main", "keyboard_toolbox", "keyboard_toolbox+")):
                probe = (
                    os.path.join(runfiles_dir, entry, rel_local, f"{name}.kicad_mod")
                    if rel_local and repo_base not in entry
                    else os.path.join(runfiles_dir, entry, suffix)
                )
                if os.path.exists(probe):
                    return probe

    raise FileNotFoundError(f"cannot locate footprint '{name}' from library '{library}'")


def _load_raw_footprint(ref: str) -> list[Any]:
    if ref not in _FOOTPRINT_CACHE:
        path = _resolve_footprint_file(ref)
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            _FOOTPRINT_CACHE[ref] = sexpdata.loads(f.read())
    return copy.deepcopy(_FOOTPRINT_CACHE[ref])


def _resolve_block_file(rel_path: str) -> str:
    """Resolve a standalone .kicad_pcb block file across Bazel runfiles."""
    candidates = [
        rel_path,
        f"_main/{rel_path}",
        f"keyboard_toolbox/{rel_path}",
        f"keyboard_toolbox+/{rel_path}",
    ]
    for cand in candidates:
        if _RUNFILES is not None:
            resolved = _RUNFILES.Rlocation(cand)
            if resolved and os.path.exists(resolved):
                return resolved
        if os.path.exists(cand):
            return cand

    runfiles_dir = os.environ.get("RUNFILES_DIR", "")
    if runfiles_dir and os.path.isdir(runfiles_dir):
        for entry in ("_main", "keyboard_toolbox", "keyboard_toolbox+"):
            probe = os.path.join(runfiles_dir, entry, rel_path)
            if os.path.exists(probe):
                return probe

    raise FileNotFoundError(f"cannot locate KiCad block file '{rel_path}'")


def _load_raw_block(rel_path: str) -> list[Any]:
    if rel_path not in _BLOCK_CACHE:
        path = _resolve_block_file(rel_path)
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            _BLOCK_CACHE[rel_path] = sexpdata.loads(f.read())
    return copy.deepcopy(_BLOCK_CACHE[rel_path])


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
) -> list[Any]:
    """Normalize a KiCad 5/6/7/8+ .kicad_mod AST into a placed KiCad 8+ board footprint."""
    board_angle = _num((-pose.r) % 360.0)
    top_layer = "B.Cu" if pose.flip else "F.Cu"

    out: list[Any] = [
        S("footprint"),
        f"{lib_nickname}:{fp_name}",
        [S("layer"), top_layer],
        [S("uuid"), det_uuid(f"{uuid_prefix}/fp")],
        [S("at"), _num(pose.x), _num(pose.y), board_angle],
    ]

    has_ref_prop = False
    has_val_prop = False
    child_idx = 0

    for item in raw[1:]:
        if not (isinstance(item, list) and item):
            continue
        tag = _sym_str(item[0])

        # Strip file-level metadata headers not valid inside board footprints
        if tag in ("version", "generator", "generator_version", "layer", "tedit", "tstamp", "uuid", "at"):
            continue

        node = copy.deepcopy(item)

        if clear_top and _node_is_on_front_silk(node):
            continue

        if tag == "fp_text" and len(node) >= 3:
            kind = _sym_str(node[1])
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
                    keep_upright=keep_upright if kind == "reference" else False,
                    item_uuid=det_uuid(f"{uuid_prefix}/prop/{prop_name}"),
                )
                if kind == "reference":
                    has_ref_prop = True
                else:
                    has_val_prop = True
                out.append(node)
                continue

        if tag == "property" and len(node) >= 3:
            prop_name = _sym_str(node[1])
            if prop_name == "Reference":
                has_ref_prop = True
                node[2] = reference
                _update_property_node(
                    node,
                    pose=pose,
                    visible=reference_visible,
                    keep_upright=keep_upright,
                    item_uuid=det_uuid(f"{uuid_prefix}/prop/Reference"),
                )
            elif prop_name == "Value":
                has_val_prop = True
                node[2] = value
                _update_property_node(
                    node,
                    pose=pose,
                    visible=value_visible,
                    keep_upright=False,
                    item_uuid=det_uuid(f"{uuid_prefix}/prop/Value"),
                )
            else:
                _update_property_node(
                    node,
                    pose=pose,
                    visible=not _has_hide(node),
                    keep_upright=False,
                    item_uuid=det_uuid(f"{uuid_prefix}/prop/{prop_name}"),
                )
            out.append(node)
            continue

        child_idx += 1
        if pose.flip:
            _flip_child_node_in_place(node)
        _rotate_pad_or_text_angle(node, board_angle, pose.flip)

        if tag == "pad" and len(node) >= 2:
            pad_num = _sym_str(node[1])
            _normalize_pad_layers(node)
            # Remove any existing net before setting
            node[:] = [c for c in node if not (isinstance(c, list) and c and _sym_str(c[0]) == "net")]
            if pad_num in pad_nets:
                node.append([S("net"), pad_nets[pad_num]])
            if teardrops and len(node) >= 3 and _sym_str(node[2]) == "thru_hole":
                node[:] = [c for c in node if not (isinstance(c, list) and c and _sym_str(c[0]) == "teardrops")]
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

    return out


def _node_is_on_front_silk(node: list[Any]) -> bool:
    for child in node[1:]:
        if isinstance(child, list) and len(child) >= 2 and _sym_str(child[0]) == "layer":
            if _sym_str(child[1]) in ("F.SilkS", "F.Silkscreen"):
                return True
    return False


def _has_hide(node: list[Any]) -> bool:
    for child in node[1:]:
        if isinstance(child, sexpdata.Symbol) and child.value() == "hide":
            return True
        if isinstance(child, list) and child and _sym_str(child[0]) == "hide":
            return len(child) < 2 or _sym_str(child[1]) != "no"
    return False


def _ensure_uuid(node: list[Any], item_uuid: str) -> None:
    node[:] = [
        c
        for c in node
        if not (isinstance(c, list) and c and _sym_str(c[0]) in ("uuid", "tstamp"))
    ]
    node.append([S("uuid"), item_uuid])


def _normalize_pad_layers(pad_node: list[Any]) -> None:
    for child in pad_node[1:]:
        if isinstance(child, list) and child and _sym_str(child[0]) == "layers":
            for i in range(1, len(child)):
                child[i] = _sym_str(child[i])


def _add_mirror_justify(effects_node: list[Any]) -> None:
    for child in effects_node[1:]:
        if isinstance(child, list) and child and _sym_str(child[0]) == "justify":
            existing = {_sym_str(x) for x in child[1:]}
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
    board_angle = _num((-pose.r) % 360.0)
    effects: list[Any] = [S("effects"), [S("font"), [S("size"), 1, 1], [S("thickness"), 0.15]]]
    if pose.flip:
        _add_mirror_justify(effects)
    prop: list[Any] = [
        S("property"),
        name,
        val,
        [S("at"), 0, _num(-y_off if pose.flip else y_off), board_angle],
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
    keep_upright: bool,
    item_uuid: str,
) -> list[Any]:
    at_node = [S("at"), 0, 0, _num((-pose.r) % 360.0)]
    layer_node = [S("layer"), "B.SilkS" if pose.flip else "F.SilkS"]
    effects_node = [S("effects"), [S("font"), [S("size"), 1, 1], [S("thickness"), 0.15]]]

    for child in fp_text[3:]:
        if isinstance(child, list) and child:
            ctag = _sym_str(child[0])
            if ctag == "at" and len(child) >= 3:
                lx = float(_sym_str(child[1]))
                ly = float(_sym_str(child[2]))
                lrot = 0.0
                if len(child) >= 4:
                    try:
                        lrot = float(_sym_str(child[3]))
                    except ValueError:
                        lrot = 0.0
                if pose.flip:
                    ly = -ly
                    lrot = (-lrot) % 360.0
                total_rot = _num((lrot - pose.r) % 360.0)
                at_node = [S("at"), _num(lx), _num(ly), total_rot]
            elif ctag == "layer" and len(child) >= 2:
                lname = _sym_str(child[1])
                if pose.flip:
                    lname = _flip_layer_name(lname)
                layer_node = [S("layer"), lname]
            elif ctag == "effects":
                effects_node = copy.deepcopy(child)

    if pose.flip:
        _add_mirror_justify(effects_node)

    prop: list[Any] = [S("property"), prop_name, prop_val, at_node, layer_node]
    if not visible:
        prop.append([S("hide"), S("yes")])
    if not keep_upright:
        # KiCad keeps text upright unless unlocked or configured; explicit property works cleanly
        pass
    prop.append([S("uuid"), item_uuid])
    prop.append(effects_node)
    return prop


def _update_property_node(
    prop: list[Any],
    pose: PcbPosition,
    visible: bool,
    keep_upright: bool,
    item_uuid: str,
) -> None:
    del keep_upright
    if pose.flip:
        _flip_child_node_in_place(prop)
    _rotate_pad_or_text_angle(prop, _num((-pose.r) % 360.0), False)
    prop[:] = [
        c
        for c in prop
        if not (
            (isinstance(c, sexpdata.Symbol) and c.value() == "hide")
            or (isinstance(c, list) and c and _sym_str(c[0]) in ("hide", "uuid", "tstamp"))
        )
    ]
    if not visible:
        prop.append([S("hide"), S("yes")])
    prop.append([S("uuid"), item_uuid])


def _flip_child_node_in_place(node: list[Any]) -> None:
    """Mirror a footprint child item across the X-axis (local Y -> -Y, F.* <-> B.*)."""
    if not (isinstance(node, list) and node):
        return
    tag = _sym_str(node[0])

    if tag in ("start", "end", "center", "mid", "xy") and len(node) >= 3:
        node[1] = _num(float(_sym_str(node[1])))
        node[2] = _num(-float(_sym_str(node[2])))
        return

    if tag == "at" and len(node) >= 3:
        # Don't negate 3D model (xyz ...)
        if isinstance(node[1], list):
            return
        node[1] = _num(float(_sym_str(node[1])))
        node[2] = _num(-float(_sym_str(node[2])))
        if len(node) >= 4:
            try:
                ang = float(_sym_str(node[3]))
                node[3] = _num((-ang) % 360.0)
            except ValueError:
                pass
        return

    if tag == "angle" and len(node) >= 2:
        node[1] = _num(-float(_sym_str(node[1])))
        return

    if tag == "layer" and len(node) >= 2:
        node[1] = _flip_layer_name(_sym_str(node[1]))
        return

    if tag == "layers":
        for i in range(1, len(node)):
            node[i] = _flip_layer_name(_sym_str(node[i]))
        return

    if tag == "effects":
        _add_mirror_justify(node)
        return

    if tag == "model":
        # Flip 3D model Z offset / X rotation when mounted on B.Cu
        for child in node[1:]:
            if isinstance(child, list) and child and _sym_str(child[0]) == "rotate":
                for sub in child[1:]:
                    if isinstance(sub, list) and len(sub) >= 4 and _sym_str(sub[0]) == "xyz":
                        rx = float(_sym_str(sub[1]))
                        sub[1] = _num((rx + 180.0) % 360.0)
        return

    for child in node[1:]:
        if isinstance(child, list):
            _flip_child_node_in_place(child)


def _rotate_pad_or_text_angle(node: list[Any], board_angle: float | int, already_flipped: bool) -> None:
    """In KiCad .kicad_pcb, pad and text (at x y angle) store absolute orientation (local + footprint)."""
    del already_flipped
    if not (isinstance(node, list) and node):
        return
    tag = _sym_str(node[0])
    if tag not in ("pad", "fp_text", "property"):
        return
    for child in node[1:]:
        if isinstance(child, list) and len(child) >= 3 and _sym_str(child[0]) == "at":
            local_rot = 0.0
            unlocked_tail = []
            if len(child) >= 4:
                try:
                    local_rot = float(_sym_str(child[3]))
                    unlocked_tail = child[4:]
                except ValueError:
                    unlocked_tail = child[3:]
            total = _num((local_rot + float(board_angle)) % 360.0)
            child[:] = [S("at"), child[1], child[2], total, *unlocked_tail]
            return


class PcbPosition(NamedTuple):
    x: float
    y: float
    r: float = 0
    flip: bool = False

    def offset(self: PcbPosition, x=0, y=0, r=0, flip=False) -> PcbPosition:
        # When already flipped (on B.Cu), local +Y is mirrored in KiCad footprint space,
        # whereas PcbPosition.offset composes in board space unless accounted for.
        return PcbPosition(
            self.x + cos(radians(self.r)) * x - sin(radians(self.r)) * y,
            self.y + cos(radians(self.r)) * y + sin(radians(self.r)) * x,
            self.r + r,
            self.flip ^ flip,
        )

    def apply_point(self: PcbPosition, lx: float, ly: float) -> tuple[float, float]:
        """Transform a footprint/section-local (lx, ly) point to global board (x, y) mm.

        Matches KiCad's footprint transform:
          1. If flip=True (B.Cu), negate local Y (ly -> -ly).
          2. Rotate by board_angle = -self.r (KiCad clockwise degrees in Y-down space,
             where x' = lx*cos(theta) - ly*sin(theta), y' = lx*sin(theta) + ly*cos(theta)
             for CCW math or KiCad's standard footprint transform).
        Wait: let's match KiCad's exact pad world coordinate formula!
        In KiCad (X right, Y down, footprint angle alpha in degrees CCW, i.e. +90 rotates +X to -Y):
          world_x = fp_x + pad_x * cos(alpha) + pad_y * sin(alpha)
          world_y = fp_y - pad_x * sin(alpha) + pad_y * cos(alpha)
        Since board_angle alpha = -self.r:
          cos(alpha) = cos(self.r), sin(alpha) = -sin(self.r)
          world_x = self.x + pad_x * cos(self.r) - pad_y * sin(self.r)
          world_y = self.y + pad_x * sin(self.r) + pad_y * cos(self.r)
        And when flip=True, pad_y was negated first (pad_y = -ly)!
        """
        py = -ly if self.flip else ly
        c = cos(radians(self.r))
        s = sin(radians(self.r))
        return (
            self.x + c * lx - s * py,
            self.y + s * lx + c * py,
        )


class BoardState:
    """Mutable builder state while serializing a Board into a KiCad S-expression."""

    def __init__(self) -> None:
        self.nets: dict[str, None] = {}  # insertion-ordered set of net names
        self.items: list[Any] = []
        self.used_references: set[str] = set()

    def ensure_net(self, name: str) -> str:
        """Register a net and return how it is referenced in the file: by name (KiCad 10+)."""
        if name:
            self.nets.setdefault(name, None)
        return name

    def alloc_reference(self, prefix: str) -> str:
        idx = 1
        while f"{prefix}{idx}" in self.used_references:
            idx += 1
        ref = f"{prefix}{idx}"
        self.used_references.add(ref)
        return ref


class Board(NamedTuple):
    """Represent a two-layer KiCad 8/9/10 PCB generated via sexpdata."""

    outline: Any
    components: list[Any] = []
    holes: list[Any] = []
    fill_name: str | None = "ground"

    def build_sexpr(self) -> list[Any]:
        state = BoardState()

        PcbPolygon(self.outline, layer="Edge.Cuts").build(state, path=("board", "outline"))

        for idx, hole in enumerate(self.holes):
            hole.build(state, path=("board", f"hole-{idx}"))

        signals: dict[str, str] = {}
        if self.fill_name:
            net = state.ensure_net(self.fill_name)
            signals[self.fill_name] = self.fill_name
            poly_geom = shapely.geometry.polygon.Polygon(self.outline)
            pts = [[S("xy"), _num(x), _num(y)] for x, y in list(poly_geom.exterior.coords)[:-1]]
            zone = [
                S("zone"),
                [S("net"), net],
                [S("layers"), "F.Cu", "B.Cu"],
                [S("uuid"), det_uuid("board/zone/ground")],
                [S("hatch"), S("edge"), 0.5],
                [
                    S("connect_pads"),
                    [S("clearance"), 0.25],
                ],
                [S("min_thickness"), 0.25],
                [S("filled_areas_thickness"), S("no")],
                [
                    S("fill"),
                    [S("thermal_gap"), 0.5],
                    [S("thermal_bridge_width"), 0.5],
                ],
                [S("polygon"), [S("pts"), *pts]],
            ]
            state.items.append(zone)

        for idx, component in enumerate(self.components):
            component.build(state, signals, path=("board", f"item-{idx}"))

        header: list[Any] = [
            S("kicad_pcb"),
            [S("version"), 20260206],
            [S("generator"), "keyboard_toolbox"],
            [S("generator_version"), "2.0"],
            [
                S("general"),
                [S("thickness"), 1.6],
                [S("legacy_teardrops"), S("no")],
            ],
            [S("paper"), "A4"],
            [
                S("layers"),
                # KiCad 9+ layer ids
                [0, "F.Cu", S("signal")],
                [2, "B.Cu", S("signal")],
                [9, "F.Adhes", S("user"), "F.Adhesive"],
                [11, "B.Adhes", S("user"), "B.Adhesive"],
                [13, "F.Paste", S("user")],
                [15, "B.Paste", S("user")],
                [5, "F.SilkS", S("user"), "F.Silkscreen"],
                [7, "B.SilkS", S("user"), "B.Silkscreen"],
                [1, "F.Mask", S("user")],
                [3, "B.Mask", S("user")],
                [17, "Dwgs.User", S("user"), "User.Drawings"],
                [19, "Cmts.User", S("user"), "User.Comments"],
                [21, "Eco1.User", S("user"), "User.Eco1"],
                [23, "Eco2.User", S("user"), "User.Eco2"],
                [25, "Edge.Cuts", S("user")],
                [27, "Margin", S("user")],
                [31, "F.CrtYd", S("user"), "F.Courtyard"],
                [29, "B.CrtYd", S("user"), "B.Courtyard"],
                [35, "F.Fab", S("user")],
                [33, "B.Fab", S("user")],
            ],
            [
                S("setup"),
                [S("pad_to_mask_clearance"), 0],
                [S("allow_soldermask_bridges_in_footprints"), S("no")],
            ],
        ]

        return [*header, *state.items]

    def to_text(self) -> str:
        tree = self.build_sexpr()
        lines = ["(kicad_pcb"]
        for node in tree[1:]:
            lines.append("  " + sexpdata.dumps(node))
        lines.append(")")
        return "\n".join(lines) + "\n"

    def to_bytes(self) -> bytes:
        return self.to_text().encode("utf-8")


class PcbPolygon(NamedTuple):
    geom: Any
    layer: str = "Edge.Cuts"

    def build(
        self,
        state: BoardState,
        external_signals: dict[str, str] | None = None,
        path: tuple[str, ...] = (),
    ) -> None:
        del external_signals
        geom = shapely.geometry.polygon.Polygon(self.geom)
        prefix = "/".join(path)

        def emit_ring(coords, ring_name: str) -> None:
            raw = list(coords)
            # Shapely rings repeat the first vertex at the end
            if len(raw) > 1 and raw[0] == raw[-1]:
                raw = raw[:-1]
            # Drop vertices within a micron of the last one kept (an outline built from
            # unions can carry such near-duplicates): written at the file's precision they
            # make zero-length edges, which KiCad rejects as a malformed outline.
            pts: list = []
            for p in raw:
                if not pts or (p[0] - pts[-1][0]) ** 2 + (p[1] - pts[-1][1]) ** 2 >= 1e-6:
                    pts.append(p)
            while len(pts) > 1 and (pts[0][0] - pts[-1][0]) ** 2 + (pts[0][1] - pts[-1][1]) ** 2 < 1e-6:
                pts.pop()
            count = len(pts)
            for i in range(count):
                p1 = pts[i]
                p2 = pts[(i + 1) % count]
                state.items.append(
                    [
                        S("gr_line"),
                        [S("start"), _num(p1[0]), _num(p1[1])],
                        [S("end"), _num(p2[0]), _num(p2[1])],
                        [S("stroke"), [S("width"), 0.1], [S("type"), S("default")]],
                        [S("layer"), self.layer],
                        [S("uuid"), det_uuid(f"{prefix}/{ring_name}/{i}")],
                    ]
                )

        emit_ring(geom.exterior.coords, "ext")
        for idx, interior in enumerate(geom.interiors):
            emit_ring(interior.coords, f"int-{idx}")


class PcbText(NamedTuple):
    pcbpos: PcbPosition
    text: str
    size: float = 1.0
    thickness: float = 1.0
    layer: str = "F.SilkS"

    def build(
        self,
        state: BoardState,
        external_signals: dict[str, str] | None = None,
        path: tuple[str, ...] = (),
    ) -> None:
        del external_signals
        layer = _flip_layer_name(self.layer) if self.pcbpos.flip else self.layer
        angle = _num((-self.pcbpos.r) % 360.0)
        effects: list[Any] = [
            S("effects"),
            [
                S("font"),
                [S("size"), _num(self.size), _num(self.size)],
                [S("thickness"), _num(self.size * self.thickness * 0.15)],
            ],
        ]
        if self.pcbpos.flip:
            effects.append([S("justify"), S("mirror")])

        state.items.append(
            [
                S("gr_text"),
                self.text,
                [S("at"), _num(self.pcbpos.x), _num(self.pcbpos.y), angle],
                [S("layer"), layer],
                [S("uuid"), det_uuid("/".join((*path, "text")))],
                effects,
            ]
        )


class PcbCircle(NamedTuple):
    x: float
    y: float
    diameter: float
    layer: str = "Edge.Cuts"

    def build(
        self,
        state: BoardState,
        external_signals: dict[str, str] | None = None,
        path: tuple[str, ...] = (),
    ) -> None:
        del external_signals
        radius = self.diameter / 2.0
        state.items.append(
            [
                S("gr_circle"),
                [S("center"), _num(self.x), _num(self.y)],
                [S("end"), _num(self.x + radius), _num(self.y)],
                [S("stroke"), [S("width"), 0.1], [S("type"), S("default")]],
                [S("fill"), S("none")],
                [S("layer"), self.layer],
                [S("uuid"), det_uuid("/".join((*path, "circle")))],
            ]
        )


def polygon_to_kicad_file(geom) -> bytes:
    """Build a KiCad PCB file containing an empty FR4 board with the provided shape."""
    return Board(shapely.affinity.scale(geom, yfact=-1, origin=(0, 0)), fill_name=None).to_bytes()


class PcbTrace(NamedTuple):
    """Pre-routed copper trace polyline connecting world-space points on a signal net."""

    signal: str
    points: list[tuple[float, float]]
    width: float = 0.25
    layer: str = "B.Cu"

    def build(
        self,
        state: BoardState,
        external_signals: dict[str, str] | None = None,
        path: tuple[str, ...] = (),
    ) -> None:
        signals = external_signals or {}
        net_name = signals.get(self.signal, self.signal)
        net = state.ensure_net(net_name)
        prefix = "/".join((*path, "trace", self.signal))
        for idx in range(len(self.points) - 1):
            p1 = self.points[idx]
            p2 = self.points[idx + 1]
            if abs(p1[0] - p2[0]) < 1e-6 and abs(p1[1] - p2[1]) < 1e-6:
                continue
            state.items.append(
                [
                    S("segment"),
                    [S("start"), _num(p1[0]), _num(p1[1])],
                    [S("end"), _num(p2[0]), _num(p2[1])],
                    [S("width"), _num(self.width)],
                    [S("layer"), self.layer],
                    [S("net"), net],
                    [S("uuid"), det_uuid(f"{prefix}/{idx}/{_num(p1[0])},{_num(p1[1])}")],
                ]
            )


class PcbArc(NamedTuple):
    """Pre-routed circular copper arc track (start -> mid -> end) on a signal net."""

    signal: str
    start: tuple[float, float]
    mid: tuple[float, float]
    end: tuple[float, float]
    width: float = 0.45
    layer: str = "B.Cu"

    def build(
        self,
        state: BoardState,
        external_signals: dict[str, str] | None = None,
        path: tuple[str, ...] = (),
    ) -> None:
        signals = external_signals or {}
        net_name = signals.get(self.signal, self.signal)
        net = state.ensure_net(net_name)
        x1, y1 = self.start
        xm, ym = self.mid
        x2, y2 = self.end
        if abs(x1 - x2) < 1e-6 and abs(y1 - y2) < 1e-6:
            return
        # Fall back to straight segment if mid is nearly collinear with start->end
        cross = abs((xm - x1) * (y2 - y1) - (ym - y1) * (x2 - x1))
        chord = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
        if chord < 1e-6 or cross / chord < 1e-3:
            PcbTrace(self.signal, [self.start, self.end], self.width, self.layer).build(
                state, external_signals, path
            )
            return
        prefix = "/".join((*path, "arc", self.signal))
        state.items.append(
            [
                S("arc"),
                [S("start"), _num(x1), _num(y1)],
                [S("mid"), _num(xm), _num(ym)],
                [S("end"), _num(x2), _num(y2)],
                [S("width"), _num(self.width)],
                [S("layer"), self.layer],
                [S("net"), net],
                [S("uuid"), det_uuid(f"{prefix}/{_num(x1)},{_num(y1)}/{_num(xm)},{_num(ym)}")],
            ]
        )


class PcbCopperPoly(NamedTuple):
    """Pre-filled copper polygon zone (e.g. vintage teardrops at THT pads)."""

    signal: str
    points: list[tuple[float, float]]
    layer: str = "F.Cu"

    def build(
        self,
        state: BoardState,
        external_signals: dict[str, str] | None = None,
        path: tuple[str, ...] = (),
    ) -> None:
        if len(self.points) < 3:
            return
        signals = external_signals or {}
        net_name = signals.get(self.signal, self.signal)
        net = state.ensure_net(net_name)
        pts = [[S("xy"), _num(x), _num(y)] for x, y in self.points]
        p0 = self.points[0]
        uid = det_uuid("/".join((*path, "teardrop", self.signal, self.layer, f"{_num(p0[0])},{_num(p0[1])}")))
        state.items.append(
            [
                S("zone"),
                [S("net"), net],
                [S("layer"), self.layer],
                [S("uuid"), uid],
                [S("hatch"), S("none"), 0.5],
                [S("priority"), 2],
                [S("connect_pads"), S("yes"), [S("clearance"), 0.2]],
                [S("min_thickness"), 0.1],
                [S("filled_areas_thickness"), S("no")],
                [S("fill"), S("yes"), [S("thermal_gap"), 0.25], [S("thermal_bridge_width"), 0.25]],
                [S("polygon"), [S("pts"), *pts]],
                [S("filled_polygon"), [S("layer"), self.layer], [S("pts"), *pts]],
            ]
        )


class PcbVia(NamedTuple):
    """Pre-routed through-hole copper via (e.g. ground zone tie or layer transition)."""

    signal: str
    point: tuple[float, float]
    size: float = 0.6
    drill: float = 0.3

    def build(
        self,
        state: BoardState,
        external_signals: dict[str, str] | None = None,
        path: tuple[str, ...] = (),
    ) -> None:
        signals = external_signals or {}
        net_name = signals.get(self.signal, self.signal)
        net = state.ensure_net(net_name)
        px, py = self.point
        state.items.append(
            [
                S("via"),
                [S("at"), _num(px), _num(py)],
                [S("size"), _num(self.size)],
                [S("drill"), _num(self.drill)],
                [S("layers"), "F.Cu", "B.Cu"],
                [S("net"), net],
                [S("uuid"), det_uuid("/".join((*path, "via", self.signal, f"{_num(px)},{_num(py)}")))],
            ]
        )


class PcbComponent(NamedTuple):
    ref: str
    reference_prefix: str
    pose: PcbPosition
    value: str = ""
    reference_visible: bool = True
    value_visible: bool = True
    keep_upright: bool = False
    clear_top: bool = False
    pins: list[str] = []
    pad_names: list[str] | None = None
    lcsc: str | None = None
    teardrops: bool = False

    def pad_xy(self, pad_or_pin: int | str) -> tuple[float, float]:
        """Return exact board-space (x, y) mm of a pad by pad number ('1') or unique pin name ('xin')."""
        pads = _extract_raw_pad_positions(self.ref)
        key = str(pad_or_pin)
        if key in pads:
            lx, ly = pads[key]
            return self.pose.apply_point(lx, ly)
        pad_numbers = (
            self.pad_names
            if self.pad_names is not None
            else [str(i) for i in range(1, len(self.pins) + 1)]
        )
        matches = [str(pnum) for pnum, pname in zip(pad_numbers, self.pins) if pname == key]
        if len(matches) == 1 and matches[0] in pads:
            lx, ly = pads[matches[0]]
            return self.pose.apply_point(lx, ly)
        raise KeyError(f"pad or unique pin '{pad_or_pin}' not found on {self.ref}")

    def build(
        self,
        state: BoardState,
        external_signals: dict[str, str] | None = None,
        path: tuple[str, ...] = (),
    ) -> None:
        signals = external_signals or {}
        for name in signals.keys():
            if name not in self.pins:
                raise RuntimeError(f"no pin '{name}' in {path} ({self.reference_prefix})")

        raw = _load_raw_footprint(self.ref)
        library, fp_name = self.ref.split(":", 1)
        lib_nickname = os.path.basename(library).replace(".pretty", "")
        designator = state.alloc_reference(self.reference_prefix)

        pad_nets: dict[str, str] = {}
        pad_numbers = (
            self.pad_names
            if self.pad_names is not None
            else [str(i) for i in range(1, len(self.pins) + 1)]
        )
        for pad_num, pin_name in zip(pad_numbers, self.pins):
            if pin_name in signals:
                net_name = signals[pin_name]
                if net_name:
                    pad_nets[str(pad_num)] = state.ensure_net(net_name)

        uuid_prefix = "/".join((*path, designator))
        fp_sexpr = _upgrade_and_prepare_footprint(
            raw=raw,
            lib_nickname=lib_nickname,
            fp_name=fp_name,
            reference=designator,
            value=self.value or fp_name,
            pose=self.pose,
            reference_visible=self.reference_visible,
            value_visible=self.value_visible,
            keep_upright=self.keep_upright,
            clear_top=self.clear_top,
            pad_nets=pad_nets,
            uuid_prefix=uuid_prefix,
            lcsc=self.lcsc,
            teardrops=self.teardrops,
        )
        state.items.append(fp_sexpr)


class PcbBlock(NamedTuple):
    """Mount a standalone, independently editable `.kicad_pcb` subcircuit block at `pose`.

    The `.kicad_pcb` block is authored around local origin `(0, 0)` with public nets named
    directly (e.g. `ground`, `usb_vbus`, `usb_dp`, `usb_dn`, `matrix-0`..`matrix-29`).
    Board-level `Edge.Cuts` and preview ground pour zones inside the block file are ignored
    when mounting; all footprints, traces, arcs, vias, and local copper zones are rigidly
    transformed to `pose` with fresh unique designators and deterministic UUIDs.
    """

    id: str
    block_path: str
    pose: PcbPosition
    public_signals: set[str] = set()
    authored_flip: bool = True

    def build(
        self,
        state: BoardState,
        external_signals: dict[str, str] | None = None,
        path: tuple[str, ...] = (),
    ) -> None:
        raw = _load_raw_block(self.block_path)
        ext = external_signals or {}
        delta_flip = self.pose.flip ^ self.authored_flip
        c = cos(radians(self.pose.r))
        s = sin(radians(self.pose.r))
        rot_delta = _num((-self.pose.r) % 360.0)

        def xform_xy(x: float, y: float) -> tuple[float | int, float | int]:
            py = -y if delta_flip else y
            return (_num(self.pose.x + c * x - s * py), _num(self.pose.y + s * x + c * py))

        # Parse block net table -> map to parent BoardState net IDs
        block_net_names: dict[int, str] = {0: ""}
        for item in raw[1:]:
            if isinstance(item, list) and len(item) >= 3 and _sym_str(item[0]) == "net":
                block_net_names[int(_sym_str(item[1]))] = str(item[2])

        name_remap: dict[str, str] = {"": ""}

        def remap_name(old_name: str) -> str:
            if old_name not in name_remap:
                if old_name in self.public_signals:
                    target_name = ext.get(old_name, "/".join((*path, self.id, old_name)))
                else:
                    target_name = "/".join((*path, self.id, old_name))
                name_remap[old_name] = state.ensure_net(target_name)
            return name_remap[old_name]

        net_remap: dict[int, str] = {0: ""}
        for old_id, old_name in sorted(block_net_names.items()):
            if old_id == 0 or not old_name:
                continue
            net_remap[old_id] = remap_name(old_name)

        def remap_net(tok: Any) -> str:
            # KiCad <= 9 refers to nets by number (net table at the top); KiCad 10+ by quoted name.
            if isinstance(tok, int):
                return net_remap.get(tok, "")
            return remap_name(str(tok))

        prefix_path = "/".join((*path, self.id))
        item_idx = 0

        for item in raw[1:]:
            if not (isinstance(item, list) and item):
                continue
            tag = _sym_str(item[0])

            if tag == "footprint":
                item_idx += 1
                node = copy.deepcopy(item)
                # Extract alphabetic reference prefix to allocate a fresh unique designator
                old_ref = "U1"
                for ch in node[2:]:
                    if isinstance(ch, list) and len(ch) >= 3 and _sym_str(ch[0]) == "property" and _sym_str(ch[1]) == "Reference":
                        old_ref = str(ch[2])
                        break
                ref_prefix = "".join(ch for ch in old_ref if ch.isalpha()) or "U"
                new_ref = state.alloc_reference(ref_prefix)
                fp_uuid_prefix = f"{prefix_path}/{new_ref}"

                child_idx = 0
                for ch in node[2:]:
                    if not (isinstance(ch, list) and ch):
                        continue
                    ctag = _sym_str(ch[0])
                    if ctag == "layer" and len(ch) >= 2:
                        if delta_flip:
                            ch[1] = _flip_layer_name(_sym_str(ch[1]))
                    elif ctag == "at" and len(ch) >= 3:
                        fx, fy = float(_sym_str(ch[1])), float(_sym_str(ch[2]))
                        frot = float(_sym_str(ch[3])) if len(ch) >= 4 else 0.0
                        if delta_flip:
                            frot = (-frot) % 360.0
                        nx, ny = xform_xy(fx, fy)
                        ch[:] = [S("at"), nx, ny, _num((frot + float(rot_delta)) % 360.0)]
                    elif ctag == "uuid":
                        ch[1] = det_uuid(f"{fp_uuid_prefix}/fp")
                    else:
                        child_idx += 1
                        if delta_flip:
                            _flip_child_node_in_place(ch)
                        if float(rot_delta) != 0.0:
                            _rotate_pad_or_text_angle(ch, rot_delta, False)
                        if ctag == "property" and len(ch) >= 3:
                            pname = _sym_str(ch[1])
                            if pname == "Reference":
                                ch[2] = new_ref
                            _ensure_uuid(ch, det_uuid(f"{fp_uuid_prefix}/prop/{pname}"))
                        elif ctag == "pad" and len(ch) >= 2:
                            pnum = _sym_str(ch[1])
                            new_pad = [ch[0], ch[1]]
                            for sub in ch[2:]:
                                if isinstance(sub, list) and len(sub) >= 2 and _sym_str(sub[0]) == "net":
                                    net = remap_net(sub[1])
                                    if not net:
                                        continue
                                    sub = [S("net"), net]
                                new_pad.append(sub)
                            ch[:] = new_pad
                            _ensure_uuid(ch, det_uuid(f"{fp_uuid_prefix}/pad/{pnum}/{child_idx}"))
                        elif ctag.startswith("fp_"):
                            _ensure_uuid(ch, det_uuid(f"{fp_uuid_prefix}/{ctag}/{child_idx}"))

                _ensure_uuid(node, det_uuid(f"{fp_uuid_prefix}/fp"))
                state.items.append(node)

            elif tag in ("segment", "arc"):
                item_idx += 1
                node = copy.deepcopy(item)
                for ch in node[1:]:
                    if not (isinstance(ch, list) and ch):
                        continue
                    ctag = _sym_str(ch[0])
                    if ctag in ("start", "mid", "end") and len(ch) >= 3:
                        nx, ny = xform_xy(float(_sym_str(ch[1])), float(_sym_str(ch[2])))
                        ch[1], ch[2] = nx, ny
                    elif ctag == "layer" and len(ch) >= 2 and delta_flip:
                        ch[1] = _flip_layer_name(_sym_str(ch[1]))
                    elif ctag == "net" and len(ch) >= 2:
                        ch[:] = [S("net"), remap_net(ch[1])]
                _ensure_uuid(node, det_uuid(f"{prefix_path}/{tag}/{item_idx}"))
                state.items.append(node)

            elif tag == "via":
                item_idx += 1
                node = copy.deepcopy(item)
                for ch in node[1:]:
                    if not (isinstance(ch, list) and ch):
                        continue
                    ctag = _sym_str(ch[0])
                    if ctag == "at" and len(ch) >= 3:
                        nx, ny = xform_xy(float(_sym_str(ch[1])), float(_sym_str(ch[2])))
                        ch[1], ch[2] = nx, ny
                    elif ctag == "net" and len(ch) >= 2:
                        ch[:] = [S("net"), remap_net(ch[1])]
                _ensure_uuid(node, det_uuid(f"{prefix_path}/via/{item_idx}"))
                state.items.append(node)

            elif tag == "zone":
                # Skip the block's preview ground pour zone (priority 0 / dual-layer ground)
                is_preview_pour = False
                for ch in item[1:]:
                    if isinstance(ch, list) and ch and _sym_str(ch[0]) == "layers" and len(ch) >= 3:
                        is_preview_pour = True
                        break
                if is_preview_pour:
                    continue
                item_idx += 1
                node = copy.deepcopy(item)
                # KiCad 10 zones carry only (net "name"); drop the legacy net_name
                node[:] = [ch for ch in node if not (isinstance(ch, list) and ch and _sym_str(ch[0]) == "net_name")]
                for ch in node[1:]:
                    if isinstance(ch, list) and len(ch) >= 2 and _sym_str(ch[0]) == "net":
                        ch[:] = [S("net"), remap_net(ch[1])]
                for ch in node[1:]:
                    if not (isinstance(ch, list) and ch):
                        continue
                    ctag = _sym_str(ch[0])
                    if ctag == "layer" and len(ch) >= 2 and delta_flip:
                        ch[1] = _flip_layer_name(_sym_str(ch[1]))
                    elif ctag in ("polygon", "filled_polygon"):
                        for sub in ch[1:]:
                            if isinstance(sub, list) and sub:
                                if _sym_str(sub[0]) == "layer" and len(sub) >= 2 and delta_flip:
                                    sub[1] = _flip_layer_name(_sym_str(sub[1]))
                                elif _sym_str(sub[0]) == "pts":
                                    for pt in sub[1:]:
                                        if isinstance(pt, list) and len(pt) >= 3 and _sym_str(pt[0]) == "xy":
                                            nx, ny = xform_xy(float(_sym_str(pt[1])), float(_sym_str(pt[2])))
                                            pt[1], pt[2] = nx, ny
                _ensure_uuid(node, det_uuid(f"{prefix_path}/zone/{item_idx}"))
                state.items.append(node)


class PcbSection(NamedTuple):
    """PcbSection represents a hierarchical section/module of a board."""

    id: str
    public_signals: set[str] = set()
    private_signals: set[str] = set()
    components: list[tuple[Any, dict[str, str]]] = []

    def add(self, component: Any, signal_mapping: dict[str, str] | None = None) -> PcbSection:
        if signal_mapping is None and isinstance(component, (PcbTrace, PcbArc, PcbCopperPoly, PcbVia)):
            signal_mapping = {component.signal: component.signal}
        return self._replace(
            components=self.components + [(component, dict(signal_mapping or {}))]
        )

    def trace(
        self,
        signal: str,
        points: list[tuple[float, float]],
        width: float = 0.25,
        layer: str = "B.Cu",
    ) -> PcbSection:
        return self.add(
            PcbTrace(signal=signal, points=points, width=width, layer=layer),
            {signal: signal},
        )

    def arc(
        self,
        signal: str,
        start: tuple[float, float],
        mid: tuple[float, float],
        end: tuple[float, float],
        width: float = 0.45,
        layer: str = "B.Cu",
    ) -> PcbSection:
        return self.add(
            PcbArc(signal=signal, start=start, mid=mid, end=end, width=width, layer=layer),
            {signal: signal},
        )

    def via(
        self,
        signal: str,
        point: tuple[float, float],
        size: float = 0.6,
        drill: float = 0.3,
    ) -> PcbSection:
        return self.add(
            PcbVia(signal=signal, point=point, size=size, drill=drill),
            {signal: signal},
        )

    def build(
        self,
        state: BoardState,
        external_signals: dict[str, str] | None = None,
        path: tuple[str, ...] = (),
    ) -> None:
        ext = external_signals or {}
        local_signals: dict[str, str] = {}
        for name in sorted(self.public_signals):
            if name in ext:
                local_signals[name] = ext[name]
            else:
                full_net = "/".join((*path, self.id, name))
                state.ensure_net(full_net)
                local_signals[name] = full_net
        for name in sorted(self.private_signals):
            full_net = "/".join((*path, self.id, name))
            state.ensure_net(full_net)
            local_signals[name] = full_net

        for component, signal_mapping in self.components:
            mapped = {
                inner_name: local_signals[signal_name]
                for inner_name, signal_name in signal_mapping.items()
            }
            component.build(state, mapped, (*path, self.id))
