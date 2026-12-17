"""Keyboard-toolbox adapter bridging `Board`/`PcbSection` to `kbtb.mk4_router.autorouter`."""

from __future__ import annotations

import dataclasses
import sys
from collections.abc import Sequence
from math import hypot
from typing import Any

import shapely.affinity
import shapely.geometry
import shapely.ops

from kbtb.board_frame import board_frame
from kbtb.keyboard_pb2 import Keyboard
from kbtb.kicad import Board, PcbArc, PcbCopperPoly, PcbSection, PcbTrace, PcbVia
from kbtb.kicad.place import to_board
from kbtb.kicad.read import PlacedPad, footprint_pads
from kbtb.kicad.sexp import sym_str
from kbtb.matrix import controller_matrix_pads, matrix_net_anchors
from kbtb.mk4_router.autorouter import (
    Chain,
    Connect,
    Fanin,
    FaninStyle,
    NetEnd,
    Obstacle,
    Port,
    Ribbon,
    RoutingProblem,
    Stitch,
    Trunks,
    route,
    sample_arc,
)
from kbtb.mk4_router.autorouter.ir import Pass, Point2D
from kbtb.mk4_router.passes import routing_passes
from kbtb.mk4_router.ribbons import ribbon_ends, ribbon_frame
from kbtb.mk4_router.routing_pb2 import Routing
from kbtb.switches import SwitchCell, footprint_holes_separate

TRACE_WIDTH = 0.55  # mm, matrix and USB traces away from the controller
TRACE_GAP = 0.28
MAX_HOP = 36.0  # mm: key pads further apart than this are left for the fan-in to join

# Clearance (mm) a trace's edge keeps from each kind of obstacle.
CLASS_MARGINS = {
    "mounting_hole": 0.58,
    "switch_body": 0.34,
    "hole": 0.32,
    "pad": 0.28,
    "copper": 0.28,
}
EDGE_MARGIN = 0.56


def _fields(node: list[Any]) -> dict[str, list[Any]]:
    """An S-expression node's child lists by tag (the last of each tag wins)."""
    return {sym_str(c[0]): c for c in node[1:] if isinstance(c, list) and c}


@dataclasses.dataclass
class _Copper:
    """A board's copper items by kind, as `_net_pieces` needs them."""

    tracks: list[tuple[str, str, list[Point2D], float]] = dataclasses.field(
        default_factory=list
    )  # net, layer, points, width
    pads: list[tuple[str, str, Point2D, Any, Point2D]] = dataclasses.field(
        default_factory=list
    )  # net, layer, centre, shape, part centre
    vias: list[tuple[str, Any]] = dataclasses.field(default_factory=list)  # net, shape


def _extract_obstacles(board: Board) -> tuple[Any, list[Obstacle], _Copper]:
    """Extract typed `Obstacle`s from a built `Board` S-expression, and its copper items."""
    tree = board.build_sexpr()
    net_id_to_name: dict[int, str] = {0: ""}
    obstacles: list[Obstacle] = []
    copper = _Copper()

    def net_of(node: list[Any]) -> str:
        # (net "name") in KiCad 10+; (net <id>) / (net <id> "name") in older formats
        if len(node) >= 3:
            return str(node[2])
        tok = node[1]
        return net_id_to_name.get(tok, "") if isinstance(tok, int) else str(tok)

    def add_obs(layer: str, net: str, geom: Any, obs_class: str) -> None:
        if not geom.is_empty:
            obstacles.append(Obstacle(layer, net, geom, obs_class, geom.bounds))

    for item in tree[1:]:
        if isinstance(item, list) and len(item) >= 3 and sym_str(item[0]) == "net":
            net_id_to_name[int(sym_str(item[1]))] = str(item[2])

    for item in tree[1:]:
        if not (isinstance(item, list) and item):
            continue
        tag = sym_str(item[0])

        f = _fields(item)

        def num(key: str, i: int = 1) -> float:
            return float(sym_str(f[key][i])) if key in f else 0.0

        def xy(key: str) -> tuple[float, float]:
            return (num(key, 1), num(key, 2))

        layer = sym_str(f["layer"][1]) if "layer" in f else ""
        net_name = net_of(f["net"]) if "net" in f else ""

        if tag == "gr_circle":
            (cx, cy), (ex, ey) = xy("center"), xy("end")
            r = hypot(ex - cx, ey - cy)
            if layer == "Edge.Cuts" and r > 0:
                hole_geom = shapely.geometry.Point(cx, cy).buffer(r, quad_segs=8)
                add_obs("F.Cu", "", hole_geom, "mounting_hole")
                add_obs("B.Cu", "", hole_geom, "mounting_hole")

        elif tag == "via":
            vgeom = shapely.geometry.Point(*xy("at")).buffer(max(num("size") / 2.0, 0.25), quad_segs=6)
            add_obs("F.Cu", net_name, vgeom, "hole")
            add_obs("B.Cu", net_name, vgeom, "hole")
            copper.vias.append((net_name, vgeom))

        elif tag in ("segment", "arc"):
            (x1, y1), (x2, y2) = xy("start"), xy("end")
            if layer in ("F.Cu", "B.Cu") and (abs(x2 - x1) > 1e-6 or abs(y2 - y1) > 1e-6):
                pts = [(x1, y1), (x2, y2)] if tag == "segment" else sample_arc((x1, y1), xy("mid"), (x2, y2), steps=10)
                geom = shapely.geometry.LineString(pts).buffer(num("width") / 2.0, cap_style="round", quad_segs=4)
                add_obs(layer, net_name, geom, "copper")
                copper.tracks.append((net_name, layer, pts, num("width")))

        elif tag == "footprint":
            fp_npth_geoms: list[Any] = []
            for pad in footprint_pads(item, net_of):
                (wx, wy), (eff_sx, eff_sy) = pad.xy, pad.size
                is_hole = pad.kind in ("thru_hole", "np_thru_hole")
                if eff_sx <= 0 or eff_sy <= 0:
                    continue

                if pad.shape == "circle":
                    pgeom = shapely.geometry.Point(wx, wy).buffer(max(eff_sx, eff_sy) / 2.0, quad_segs=6)
                else:
                    rect = shapely.geometry.box(-eff_sx / 2.0, -eff_sy / 2.0, eff_sx / 2.0, eff_sy / 2.0)
                    rect = shapely.affinity.rotate(rect, -pad.angle, origin=(0.0, 0.0))
                    pgeom = shapely.affinity.translate(rect, xoff=wx, yoff=wy)

                if pad.kind == "np_thru_hole":
                    fp_npth_geoms.append(pgeom)

                has_f = is_hole or "F.Cu" in pad.layers or "*.Cu" in pad.layers
                has_b = is_hole or "B.Cu" in pad.layers or "*.Cu" in pad.layers
                obs_cls = "hole" if is_hole else "pad"
                eff_net = "" if pad.kind == "np_thru_hole" else pad.net
                if has_f:
                    add_obs("F.Cu", eff_net, pgeom, obs_cls)
                if has_b:
                    add_obs("B.Cu", eff_net, pgeom, obs_cls)
                if eff_net and (has_f or has_b):
                    copper.pads.append((eff_net, "B.Cu" if has_b else "F.Cu", (wx, wy), pgeom, pad.part_xy))

            # Merge a switch's 3-hole NPTH mounting bar into a single switch_body keepout,
            # unless its profile leaves room for traces between the holes.
            if len(fp_npth_geoms) == 3 and not footprint_holes_separate(str(item[1])):
                hull = shapely.ops.unary_union(fp_npth_geoms).convex_hull
                b = hull.bounds
                if hypot(b[2] - b[0], b[3] - b[1]) <= 15.0:
                    add_obs("F.Cu", "", hull, "switch_body")
                    add_obs("B.Cu", "", hull, "switch_body")

    return shapely.geometry.polygon.Polygon(board.outline), obstacles, copper


def _net_pieces(cu: _Copper, net: str) -> list[list[Port]]:
    """The separate pieces of `net`'s copper (as placed blocks leave it), each with its
    ports: where a track runs into nothing (heading the way the track runs); for a piece
    with no such end, its pads that no track reaches (heading out of the part, from its
    centre through the pad); for a piece with neither, all its pads (no heading). Pad
    ports have no width of their own (0)."""
    tracks = [(t, shapely.geometry.LineString(t[2]).buffer(t[3] / 2)) for t in cu.tracks if t[0] == net]
    pads = [p for p in cu.pads if p[0] == net]
    shapes = [g for _, g in tracks] + [p[3] for p in pads] + [g for n, g in cu.vias if n == net]
    if not shapes:
        return []
    whole = shapely.ops.unary_union([g.buffer(1e-4) for g in shapes])
    parts = list(getattr(whole, "geoms", [whole]))
    pieces: list[list[Port]] = [[] for _ in parts]

    def piece_of(g: Any) -> int:
        return next(i for i, part in enumerate(parts) if part.intersects(g))

    for i, (t, g) in enumerate(tracks):
        others = [h for j, (_, h) in enumerate(tracks) if j != i] + shapes[len(tracks) :]
        pts = t[2]
        for end, prev in ((pts[-1], pts[-2]), (pts[0], pts[1])):
            q = shapely.geometry.Point(end)
            if any(h.distance(q) < 1e-3 for h in others):
                continue
            d = (end[0] - prev[0], end[1] - prev[1])
            n = hypot(*d)
            heading = (d[0] / n, d[1] / n) if n > 1e-9 else None
            pieces[piece_of(g)].append(Port(net, end, heading, t[1], t[3]))
    for k, piece in enumerate(pieces):
        mine = [p for p in pads if piece_of(p[3]) == k]
        if not piece:
            for p in mine:
                if any(g.intersects(p[3]) for _, g in tracks):
                    continue
                d = (p[2][0] - p[4][0], p[2][1] - p[4][1])
                n = hypot(*d)
                heading = (d[0] / n, d[1] / n) if n > 1e-9 else None
                piece.append(Port(net, p[2], heading, p[1], 0.0))
        if not piece:
            piece += [Port(net, p[2], None, p[1], 0.0) for p in mine]
    return pieces


def _connections(cu: _Copper, nets: Sequence[str]) -> list[tuple[Port, Port]]:
    """For each net whose copper lies in exactly two pieces, the pair of their ports to
    join (the nearest), as `Connect` takes it: from a track's end into a pad with a way
    in; or, into a track's end from a pad that has none (left whichever way suits), at
    the track's width."""
    pairs = []
    for net in nets:
        pieces = _net_pieces(cu, net)
        if len(pieces) != 2 or not all(pieces):
            continue
        a, b = min(
            ((a, b) for a in pieces[0] for b in pieces[1]),
            key=lambda ab: hypot(ab[0].point[0] - ab[1].point[0], ab[0].point[1] - ab[1].point[1]),
        )
        if a.width <= 0:
            a, b = b, a
        if a.width <= 0:
            print(f"WARNING: connect {net.split('/')[-1]}: neither piece ends in a track", file=sys.stderr)
            continue
        if b.heading is None:  # no way into the pad: start there instead
            a, b = dataclasses.replace(b, width=a.width), a
        pairs.append((a, b))
    return pairs


def _decompose_pads_to_chains(
    points: list[tuple[float, float]],
    max_hop_mm: float,
) -> list[list[tuple[float, float]]]:
    """Build deterministic local MST (edges <= max_hop_mm) and decompose into ordered Chains."""
    unique: list[tuple[float, float]] = []
    seen: set[tuple[int, int]] = set()
    for p in sorted(points, key=lambda pt: (round(pt[0], 4), round(pt[1], 4))):
        key = (round(p[0] * 1000), round(p[1] * 1000))
        if key not in seen:
            seen.add(key)
            unique.append(p)

    n = len(unique)
    if n < 2:
        return []

    in_tree = [False] * n
    in_tree[0] = True
    adj: dict[int, list[int]] = {i: [] for i in range(n)}

    for _ in range(n - 1):
        best_d = float("inf")
        best_pair = (-1, -1)
        for u in range(n):
            if not in_tree[u]:
                continue
            ux, uy = unique[u]
            for v in range(n):
                if in_tree[v]:
                    continue
                d = hypot(unique[v][0] - ux, unique[v][1] - uy)
                if d < best_d - 1e-9 or (abs(d - best_d) <= 1e-9 and (u, v) < best_pair):
                    best_d = d
                    best_pair = (u, v)
        u, v = best_pair
        in_tree[v] = True
        if best_d <= max_hop_mm:
            adj[u].append(v)
            adj[v].append(u)

    # Decompose forest into maximal linear chains starting at degree != 2 vertices
    visited_edges: set[tuple[int, int]] = set()
    chains: list[list[tuple[float, float]]] = []

    def walk_from(start: int, nxt: int) -> list[tuple[float, float]]:
        path = [unique[start], unique[nxt]]
        visited_edges.add((min(start, nxt), max(start, nxt)))
        prev, cur = start, nxt
        while len(adj[cur]) == 2:
            cands = [w for w in adj[cur] if w != prev]
            if not cands:
                break
            w = cands[0]
            ek = (min(cur, w), max(cur, w))
            if ek in visited_edges:
                break
            visited_edges.add(ek)
            path.append(unique[w])
            prev, cur = cur, w
        return path

    for u in range(n):
        if len(adj[u]) != 2:
            for v in sorted(adj[u]):
                ek = (min(u, v), max(u, v))
                if ek not in visited_edges:
                    chains.append(walk_from(u, v))
    return chains


def _outward(pad: PlacedPad) -> Point2D | None:
    """The way a trace leaves an SMD pad: straight out of the package, along the pad's
    main axis from the part's centre. None for a through-hole pad (left any way)."""
    if pad.kind != "smd":
        return None
    lx, ly = pad.local
    o = (1.0 if lx > 0 else -1.0, 0.0) if abs(lx) >= abs(ly) else (0.0, 1.0 if ly > 0 else -1.0)
    tip = to_board(*pad.part_xy, pad.part_angle, lx + o[0], ly + o[1])
    return (tip[0] - pad.xy[0], tip[1] - pad.xy[1])


class _PassBuilder:
    """Translates a keyboard's routing passes, in order, into the autorouter's."""

    def __init__(self, kb: Keyboard, board: Board, cells: Sequence[SwitchCell], copper: _Copper) -> None:
        self.kb = kb
        self.board = board
        self.cells = cells
        self.copper = copper
        self.signals: dict[str, str] = {}  # full net name -> local signal, for nets routed
        self.ribbon_nets: set[str] = set()
        # Local signal -> its key pads, by the layer its trunk runs on.
        self.net_pads: dict[str, dict[str, list[Point2D]]] = {"F.Cu": {}, "B.Cu": {}}
        for key, cell in zip(kb.keys, cells):
            for pin, pad in ((key.controller_pin_low, cell.row), (key.controller_pin_high, cell.col)):
                self.net_pads[pad.layer].setdefault(f"matrix-{pin}", []).append(pad.xy)

    def net(self, signal: str) -> str:
        net = self.board.net_of(0, signal)
        self.signals[net] = signal
        return net

    def build(self, p: Routing.Pass) -> Pass:
        kind = p.WhichOneof("kind")
        if kind is None:
            raise ValueError("a routing pass sets no kind")
        return getattr(self, kind)(getattr(p, kind))

    def connect(self, p: Routing.Connect) -> Connect:
        return Connect(_connections(self.copper, [self.net(signal) for signal in p.nets]))

    def ribbon(self, p: Routing.Ribbon) -> Ribbon:
        """Parallel lanes beneath a row of keys, each column joining from its key's pad."""
        layer = "B.Cu"
        to_board_pose = board_frame(self.kb).pose
        frame = ribbon_frame([to_board_pose(self.kb.keys[i].pose) for i in p.keys], p)
        sources = []
        for i in p.keys:
            pad = self.cells[i].col
            if pad.layer != layer and not pad.through_hole:
                raise ValueError(f"ribbon on {layer}: key {i}'s column pad is on {pad.layer} only")
            net = self.net(f"matrix-{self.kb.keys[i].controller_pin_high}")
            self.ribbon_nets.add(net)
            sources.append(Port(net, pad.xy, None, layer, TRACE_WIDTH))
        return Ribbon(
            sources=sources,
            start=frame.start,
            start_down=frame.start_down,
            end=frame.end,
            end_dir=frame.end_dir,
            end_down=frame.end_down,
            walls=[shapely.geometry.Polygon(w) for w in frame.walls],
            layer=layer,
            lane_pitch=frame.lane_pitch,
        )

    def trunks(self, p: Routing.Trunks) -> Trunks:
        del p
        return Trunks(
            [
                Chain(
                    net=self.net(signal),
                    pads=pads,
                    layer=layer,
                    width=TRACE_WIDTH,
                    spacing=TRACE_GAP,
                    through_pad_180=True,
                    teardrops=layer == "F.Cu",  # where trunks meet the switches' through-hole pads
                    pad_radius=1.1,
                )
                for layer, net_pads in self.net_pads.items()
                for signal in sorted(net_pads)
                for pads in _decompose_pads_to_chains(net_pads[signal], max_hop_mm=MAX_HOP)
            ]
        )

    def fanin(self, p: Routing.Fanin) -> Fanin:
        """Each net from where its matrix copper ends (a ribbon's end, or its key pad nearest
        its anchor, left whichever way suits) to its controller pin."""
        rows, cols = matrix_net_anchors(self.kb, ribbon_ends(self.kb))
        anchors = {f"matrix-{n}": (xy, n) for n, xy in {**rows, **cols}.items()}
        controller_pads = controller_matrix_pads(self.kb)
        starts: list[Port | NetEnd] = []
        pins: list[Port] = []
        for signal, (anchor, gpio) in sorted(anchors.items()):
            net = self.net(signal)
            pad = controller_pads[gpio]
            pins.append(Port(net, pad.xy, _outward(pad), "B.Cu", 0.2))
            if net in self.ribbon_nets:
                starts.append(NetEnd(net, anchor, TRACE_WIDTH))
                continue
            candidates = [(xy, layer) for layer, net_pads in self.net_pads.items() for xy in net_pads.get(signal, [])]
            if candidates:
                xy, layer = min(candidates, key=lambda c: hypot(c[0][0] - anchor[0], c[0][1] - anchor[1]))
                starts.append(Port(net, xy, None, layer, TRACE_WIDTH))
        style = FaninStyle()
        if p.HasField("spread"):
            style = dataclasses.replace(style, spread=p.spread)
        if p.fan_angle:
            style = dataclasses.replace(style, fan_angle=p.fan_angle)
        return Fanin(starts, pins, style=style)

    def stitch(self, p: Routing.Stitch) -> Stitch:
        return Stitch(
            net=self.board.fill_name or "ground",
            fence_nets=[self.net(signal) for signal in p.fence_nets],
            edge_pitch=p.edge_pitch if p.HasField("edge_pitch") else 8.0,
            fence_pitch=p.fence_pitch if p.HasField("fence_pitch") else 4.0,
        )


def route_keyboard(
    kb: Keyboard,
    section: PcbSection,
    outline: Any,
    holes: list[Any],
    cells: Sequence[SwitchCell],
) -> PcbSection:
    """`section`, the placed board (its switches' `cells` in `kb.keys` order), with the
    copper `kb.routing` asks for. What cannot be routed is reported and left out."""
    passes = routing_passes(kb)
    if not passes:
        return section

    board = Board(outline, [section], holes)
    outline_poly, obstacles, copper = _extract_obstacles(board)
    builder = _PassBuilder(kb, board, cells, copper)
    class_margins = dict(CLASS_MARGINS)
    if kb.routing.HasField("hole_clearance"):
        class_margins["mounting_hole"] = kb.routing.hole_clearance
    result = route(
        RoutingProblem(
            outline=outline_poly,
            obstacles=obstacles,
            passes=[builder.build(p) for p in passes],
            class_margins=class_margins,
            edge_margin=EDGE_MARGIN,
        )
    )
    for problem in result.problems:
        print(f"WARNING: {problem}", file=sys.stderr)

    def signal(net: str) -> str:
        return builder.signals.get(net, net)

    for seg in result.segments:
        section = section.add(PcbTrace(signal(seg.net), [seg.start, seg.end], width=seg.width, layer=seg.layer))
    for arc in result.arcs:
        section = section.add(PcbArc(signal(arc.net), arc.start, arc.mid, arc.end, width=arc.width, layer=arc.layer))
    for poly in result.polys:
        section = section.add(PcbCopperPoly(signal(poly.net), poly.points, layer=poly.layer))
    for via in result.vias:
        section = section.add(PcbVia(signal(via.net), via.point, size=via.size, drill=via.drill))
    return section
