"""Writing a board: the `Board` and the items placed on it, as a KiCad 10 S-expression."""

from __future__ import annotations

import os
from typing import Any, NamedTuple

import sexpdata
import shapely
import shapely.affinity
import shapely.geometry

from kbtb.kicad import files
from kbtb.kicad.place import (
    PcbPosition,
    _ensure_uuid,
    _flip_child_node_in_place,
    _rotate_pad_or_text_angle,
    _upgrade_and_prepare_footprint,
)
from kbtb.kicad.sexp import S, det_uuid, flip_layer_name, num, sym_str


def _tag(node: Any) -> str:
    """The tag a list node starts with, or "" for anything else."""
    return sym_str(node[0]) if isinstance(node, list) and node else ""


def item_path(index: int) -> tuple[str, ...]:
    """The path a board's top-level item (`Board.components[index]`) is built at."""
    return ("board", f"item-{index}")


def section_net(path: tuple[str, ...], section_id: str, signal: str) -> str:
    """The net a section's own signal is written as, for a section built at `path`."""
    return "/".join((*path, section_id, signal))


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
    """A two-layer KiCad 10 board."""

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
            pts = [[S("xy"), num(x), num(y)] for x, y in list(poly_geom.exterior.coords)[:-1]]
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
            component.build(state, signals, path=item_path(idx))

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

    def net_of(self, index: int, signal: str) -> str:
        """The net top-level section `components[index]`'s own `signal` is written as."""
        return section_net(item_path(index), self.components[index].id, signal)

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
                        [S("start"), num(p1[0]), num(p1[1])],
                        [S("end"), num(p2[0]), num(p2[1])],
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
        layer = flip_layer_name(self.layer) if self.pcbpos.flip else self.layer
        angle = num((-self.pcbpos.r) % 360.0)
        effects: list[Any] = [
            S("effects"),
            [
                S("font"),
                [S("size"), num(self.size), num(self.size)],
                [S("thickness"), num(self.size * self.thickness * 0.15)],
            ],
        ]
        if self.pcbpos.flip:
            effects.append([S("justify"), S("mirror")])

        state.items.append(
            [
                S("gr_text"),
                self.text,
                [S("at"), num(self.pcbpos.x), num(self.pcbpos.y), angle],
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
                [S("center"), num(self.x), num(self.y)],
                [S("end"), num(self.x + radius), num(self.y)],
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
    """A copper track through board points, in straight segments."""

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
                    [S("start"), num(p1[0]), num(p1[1])],
                    [S("end"), num(p2[0]), num(p2[1])],
                    [S("width"), num(self.width)],
                    [S("layer"), self.layer],
                    [S("net"), net],
                    [S("uuid"), det_uuid(f"{prefix}/{idx}/{num(p1[0])},{num(p1[1])}")],
                ]
            )


class PcbArc(NamedTuple):
    """A copper track along a circular arc."""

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
            PcbTrace(self.signal, [self.start, self.end], self.width, self.layer).build(state, external_signals, path)
            return
        prefix = "/".join((*path, "arc", self.signal))
        state.items.append(
            [
                S("arc"),
                [S("start"), num(x1), num(y1)],
                [S("mid"), num(xm), num(ym)],
                [S("end"), num(x2), num(y2)],
                [S("width"), num(self.width)],
                [S("layer"), self.layer],
                [S("net"), net],
                [S("uuid"), det_uuid(f"{prefix}/{num(x1)},{num(y1)}/{num(xm)},{num(ym)}")],
            ]
        )


class PcbCopperPoly(NamedTuple):
    """A filled copper polygon, such as a teardrop."""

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
        pts = [[S("xy"), num(x), num(y)] for x, y in self.points]
        p0 = self.points[0]
        uid = det_uuid("/".join((*path, "teardrop", self.signal, self.layer, f"{num(p0[0])},{num(p0[1])}")))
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
    """A through-hole via."""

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
                [S("at"), num(px), num(py)],
                [S("size"), num(self.size)],
                [S("drill"), num(self.drill)],
                [S("layers"), "F.Cu", "B.Cu"],
                [S("net"), net],
                [S("uuid"), det_uuid("/".join((*path, "via", self.signal, f"{num(px)},{num(py)}")))],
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
    # False for hand-fitted parts (switches, stabilizers, modules): PCBA outputs leave it off.
    assembled: bool = True

    def pad_xy(self, pad_or_pin: int | str) -> tuple[float, float]:
        """Return exact board-space (x, y) mm of a pad by pad number ('1') or unique pin name ('xin')."""
        pads = files.footprint_pad_positions(self.ref)
        key = str(pad_or_pin)
        if key in pads:
            lx, ly = pads[key]
            return self.pose.apply_point(lx, ly)
        pad_numbers = self.pad_names if self.pad_names is not None else [str(i) for i in range(1, len(self.pins) + 1)]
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

        raw = files.load_footprint(self.ref)
        library, fp_name = self.ref.split(":", 1)
        lib_nickname = os.path.basename(library).replace(".pretty", "")
        designator = state.alloc_reference(self.reference_prefix)

        pad_nets: dict[str, str] = {}
        pad_numbers = self.pad_names if self.pad_names is not None else [str(i) for i in range(1, len(self.pins) + 1)]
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
            assembled=self.assembled,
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
        _BlockMount(self, state, external_signals or {}, path).mount()


class _BlockMount:
    """One mounting of a `PcbBlock`: rewrites the block's items for where it sits."""

    def __init__(
        self, block: PcbBlock, state: BoardState, external_signals: dict[str, str], path: tuple[str, ...]
    ) -> None:
        self.block = block
        self.state = state
        self.external_signals = external_signals
        self.path = path
        self.prefix = "/".join((*path, block.id))
        self.items = files.load_block(block.block_path)[1:]
        # KiCad 9 and older number their nets, in a table at the top of the file.
        self.net_names = {int(sym_str(n[1])): str(n[2]) for n in self.items if _tag(n) == "net" and len(n) >= 3}
        self.flip = block.pose.flip ^ block.authored_flip
        self.pose = block.pose._replace(flip=self.flip)
        self.angle = num((-block.pose.r) % 360.0)

    def mount(self) -> None:
        index = 0
        for item in self.items:
            tag = _tag(item)
            if tag not in ("footprint", "segment", "arc", "via", "zone"):
                continue
            # A zone on more than one layer is the block's preview of the board's own pour.
            if tag == "zone" and any(_tag(c) == "layers" and len(c) >= 3 for c in item):
                continue
            index += 1
            if tag == "footprint":
                self._footprint(item)
            else:
                item[:] = [c for c in item if _tag(c) != "net_name"]  # gone from KiCad 10 zones
                self._move(item)
                _ensure_uuid(item, det_uuid(f"{self.prefix}/{tag}/{index}"))
            self.state.items.append(item)

    def _net(self, token: Any) -> str:
        """The board's net for a block's, named by `token` (or numbered, before KiCad 10)."""
        name = self.net_names.get(token, "") if isinstance(token, int) else str(token)
        if not name:
            return ""
        full = section_net(self.path, self.block.id, name)
        if name in self.block.public_signals:
            full = self.external_signals.get(name, full)
        return self.state.ensure_net(full)

    def _place(self, node: list[Any]) -> None:
        """Move a node's (x, y) from the block to the board."""
        x, y = self.pose.apply_point(float(sym_str(node[1])), float(sym_str(node[2])))
        node[1], node[2] = num(x), num(y)

    def _move(self, node: list[Any]) -> None:
        """Move a copper item, and everything in it, from the block to the board."""
        for child in node[1:]:
            tag = _tag(child)
            if tag in ("start", "mid", "end", "at", "xy"):
                self._place(child)
            elif tag == "layer" and self.flip:
                child[1] = flip_layer_name(sym_str(child[1]))
            elif tag == "net":
                child[:] = [S("net"), self._net(child[1])]
            elif tag in ("polygon", "filled_polygon", "pts"):
                self._move(child)

    def _footprint(self, node: list[Any]) -> None:
        """Move a footprint to the board, with a new designator. What is inside one is
        written in its own frame, all but angles and (flipped) sides."""
        authored = next((str(c[2]) for c in node if _tag(c) == "property" and sym_str(c[1]) == "Reference"), "U1")
        reference = self.state.alloc_reference("".join(ch for ch in authored if ch.isalpha()) or "U")
        prefix = f"{self.prefix}/{reference}"

        child_index = 0
        for child in node[2:]:
            tag = _tag(child)
            if tag == "layer":
                if self.flip:
                    child[1] = flip_layer_name(sym_str(child[1]))
            elif tag == "at":
                angle = float(sym_str(child[3])) if len(child) >= 4 else 0.0
                self._place(child)
                child[3:] = [num(((-angle if self.flip else angle) % 360.0 + self.angle) % 360.0)]
            elif tag and tag != "uuid":
                child_index += 1
                if self.flip:
                    _flip_child_node_in_place(child)
                if self.angle:
                    _rotate_pad_or_text_angle(child, self.angle)
                if tag == "property":
                    name = sym_str(child[1])
                    if name == "Reference":
                        child[2] = reference
                    _ensure_uuid(child, det_uuid(f"{prefix}/prop/{name}"))
                elif tag == "pad":
                    for sub in child:
                        if _tag(sub) == "net":
                            sub[:] = [S("net"), self._net(sub[1])]
                    child[:] = [sub for sub in child if not (_tag(sub) == "net" and not sub[1])]
                    _ensure_uuid(child, det_uuid(f"{prefix}/pad/{sym_str(child[1])}/{child_index}"))
                elif tag.startswith("fp_"):
                    _ensure_uuid(child, det_uuid(f"{prefix}/{tag}/{child_index}"))
        _ensure_uuid(node, det_uuid(f"{prefix}/fp"))


class PcbSection(NamedTuple):
    """A group of items with signals of their own: a module of the board. `public_signals` can
    be joined to the parent's when it is added there; `private_signals` stay inside."""

    id: str
    public_signals: set[str] = set()
    private_signals: set[str] = set()
    components: list[tuple[Any, dict[str, str]]] = []

    def add(self, component: Any, signal_mapping: dict[str, str] | None = None) -> PcbSection:
        if signal_mapping is None and isinstance(component, (PcbTrace, PcbArc, PcbCopperPoly, PcbVia)):
            signal_mapping = {component.signal: component.signal}
        return self._replace(components=self.components + [(component, dict(signal_mapping or {}))])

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
                full_net = section_net(path, self.id, name)
                state.ensure_net(full_net)
                local_signals[name] = full_net
        for name in sorted(self.private_signals):
            full_net = section_net(path, self.id, name)
            state.ensure_net(full_net)
            local_signals[name] = full_net

        for component, signal_mapping in self.components:
            mapped = {inner_name: local_signals[signal_name] for inner_name, signal_name in signal_mapping.items()}
            component.build(state, mapped, (*path, self.id))
