"""Keyboard-toolbox adapter bridging `Board`/`PcbSection` to `kbtb.autorouter`."""

from __future__ import annotations

import dataclasses
import sys
from collections.abc import Sequence
from math import cos, hypot, radians, sin
from typing import Any

import shapely.affinity
import shapely.geometry
import shapely.ops

from kbtb.autorouter import (
    Chain,
    Connect,
    Fanin,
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
from kbtb.autorouter.ir import FaninStyle, Point2D
from kbtb.kicad import Board, PcbArc, PcbCopperPoly, PcbSection, PcbTrace, PcbVia, _sym_str
from kbtb.switches import footprint_holes_separate


def _fields(node: list[Any]) -> dict[str, list[Any]]:
    """An S-expression node's child lists by tag (the last of each tag wins)."""
    return {_sym_str(c[0]): c for c in node[1:] if isinstance(c, list) and c}


@dataclasses.dataclass
class _Copper:
    """A board's copper items by kind, as `_net_pieces` needs them."""

    tracks: list[tuple[str, str, list[Point2D], float]] = dataclasses.field(default_factory=list)  # net, layer, points, width
    pads: list[tuple[str, str, Point2D, Any, Point2D]] = dataclasses.field(default_factory=list)  # net, layer, centre, shape, part centre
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
        if isinstance(item, list) and len(item) >= 3 and _sym_str(item[0]) == "net":
            net_id_to_name[int(_sym_str(item[1]))] = str(item[2])

    for item in tree[1:]:
        if not (isinstance(item, list) and item):
            continue
        tag = _sym_str(item[0])

        f = _fields(item)

        def num(key: str, i: int = 1) -> float:
            return float(_sym_str(f[key][i])) if key in f else 0.0

        def xy(key: str) -> tuple[float, float]:
            return (num(key, 1), num(key, 2))

        layer = _sym_str(f["layer"][1]) if "layer" in f else ""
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
            fx, fy = xy("at")
            try:
                frot = num("at", 3) if len(f.get("at", ())) >= 4 else 0.0
            except ValueError:
                frot = 0.0
            ca, sa = cos(radians(frot)), sin(radians(frot))
            fp_npth_geoms: list[Any] = []

            for c in item[1:]:
                if not (isinstance(c, list) and len(c) >= 4 and _sym_str(c[0]) == "pad"):
                    continue
                pad_type = _sym_str(c[2])
                pad_shape = _sym_str(c[3])
                lx = ly = sx = sy = drill_d = 0.0
                pad_rot = frot
                pad_layers: list[str] = []
                pad_net = ""

                for sub in c[4:]:
                    if not (isinstance(sub, list) and sub):
                        continue
                    st = _sym_str(sub[0])
                    if st == "at":
                        lx, ly = float(_sym_str(sub[1])), float(_sym_str(sub[2]))
                        if len(sub) >= 4:
                            try:
                                pad_rot = float(_sym_str(sub[3]))
                            except ValueError:
                                pass
                    elif st == "size":
                        sx, sy = float(_sym_str(sub[1])), float(_sym_str(sub[2]))
                    elif st == "layers":
                        pad_layers = [_sym_str(x) for x in sub[1:]]
                    elif st == "net" and len(sub) >= 2:
                        pad_net = net_of(sub)
                    elif st == "drill":
                        for tok in sub[1:]:
                            try:
                                drill_d = max(drill_d, float(_sym_str(tok)))
                            except ValueError:
                                pass

                wx = fx + ca * lx + sa * ly
                wy = fy - sa * lx + ca * ly
                is_hole = pad_type in ("thru_hole", "np_thru_hole")
                eff_sx, eff_sy = max(sx, drill_d), max(sy, drill_d)
                if eff_sx <= 0 or eff_sy <= 0:
                    continue

                if pad_shape == "circle":
                    pgeom = shapely.geometry.Point(wx, wy).buffer(max(eff_sx, eff_sy) / 2.0, quad_segs=6)
                else:
                    rect = shapely.geometry.box(-eff_sx / 2.0, -eff_sy / 2.0, eff_sx / 2.0, eff_sy / 2.0)
                    rect = shapely.affinity.rotate(rect, -pad_rot, origin=(0.0, 0.0))
                    pgeom = shapely.affinity.translate(rect, xoff=wx, yoff=wy)

                if pad_type == "np_thru_hole":
                    fp_npth_geoms.append(pgeom)

                has_f = is_hole or "F.Cu" in pad_layers or "*.Cu" in pad_layers
                has_b = is_hole or "B.Cu" in pad_layers or "*.Cu" in pad_layers
                obs_cls = "hole" if is_hole else "pad"
                eff_net = "" if pad_type == "np_thru_hole" else pad_net
                if has_f:
                    add_obs("F.Cu", eff_net, pgeom, obs_cls)
                if has_b:
                    add_obs("B.Cu", eff_net, pgeom, obs_cls)
                if eff_net and (has_f or has_b):
                    copper.pads.append((eff_net, "B.Cu" if has_b else "F.Cu", (wx, wy), pgeom, (fx, fy)))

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


@dataclasses.dataclass(frozen=True)
class ConnectNets:
    """Join each of `nets` (local signals) where the placed blocks leave it in two pieces,
    one piece's port to the other's (see `_net_pieces`)."""

    nets: tuple[str, ...]


@dataclasses.dataclass(frozen=True)
class MatrixTrunks:
    """Join each matrix net's key pads, pad to pad."""


@dataclasses.dataclass(frozen=True)
class ControllerFanin:
    """Carry each matrix net on into its controller pin. `stubs`: local signal -> (where
    its matrix copper heads for the controller, (its pin, the way out of that pin or None)).
    A net a ribbon carries starts from the ribbon's end; any other from its pad nearest
    that point (left whichever way suits)."""

    stubs: dict[str, tuple[Point2D, tuple[Point2D, Point2D | None]]]
    style: FaninStyle = FaninStyle()


@dataclasses.dataclass(frozen=True)
class StitchVias:
    """Ground vias where they fit (see `Stitch`): into each walled-off pocket of the pour,
    and fences along the board edge and beside the copper laid for `fence_nets` (local
    signals). A pitch of 0 leaves that fence out."""

    fence_nets: tuple[str, ...] = ()
    edge_pitch: float = 8.0
    fence_pitch: float = 4.0


BoardPass = ConnectNets | Ribbon | MatrixTrunks | ControllerFanin | StitchVias


def route_board(
    root_section: PcbSection,
    outline: Any,
    holes: list[Any],
    fcu_net_pads: dict[str, list[tuple[float, float]]],
    bcu_net_pads: dict[str, list[tuple[float, float]]],
    passes: Sequence[BoardPass],
    max_hop_mm: float = 36.0,
    trace_width: float = 0.55,
    style: str = "vintage",
) -> PcbSection:
    """Route `passes` in order (each around the copper of those before) and attach the
    copper. A `Ribbon`'s nets are local signals; it carries columns beneath keys."""
    board = Board(outline, [root_section], holes)
    outline_poly, obstacles, copper = _extract_obstacles(board)
    class_margins = {
        "mounting_hole": 0.58,
        "switch_body": 0.34,
        "hole": 0.32,
        "pad": 0.28,
        "copper": 0.28,
    }
    edge_margin = 0.56

    full_to_local: dict[str, str] = {}

    def full_net(signal_name: str) -> str:
        net = f"board/item-0/{root_section.id}/{signal_name}"
        full_to_local[net] = signal_name
        return net

    is_vintage = style == "vintage"

    def trunks() -> Trunks:
        chains: list[Chain] = []
        for layer, net_pads, teardrops in [
            ("F.Cu", fcu_net_pads, is_vintage),
            ("B.Cu", bcu_net_pads, False),
        ]:
            for signal_name in sorted(net_pads.keys()):
                for pad_seq in _decompose_pads_to_chains(net_pads[signal_name], max_hop_mm=max_hop_mm):
                    chains.append(
                        Chain(
                            net=full_net(signal_name),
                            pads=pad_seq,
                            layer=layer,
                            width=trace_width,
                            spacing=0.28,
                            through_pad_180=is_vintage,
                            teardrops=teardrops,
                            pad_radius=1.1,
                        )
                    )
        return Trunks(chains)

    def fanin(p: ControllerFanin, ribbon_nets: set[str]) -> Fanin:
        # From wherever each net's matrix copper ends: a ribbon end, or the net's pad
        # nearest its anchor (a bare pad, left the way that suits).
        starts: list[Port | NetEnd] = []
        pins: list[Port] = []
        for sig, (anchor, (pin, out)) in sorted(p.stubs.items()):
            net = full_net(sig)
            pins.append(Port(net, pin, out, "B.Cu", 0.2))
            if net in ribbon_nets:
                starts.append(NetEnd(net, anchor, trace_width))
                continue
            cands = [(q, "F.Cu") for q in fcu_net_pads.get(sig, [])] + [(q, "B.Cu") for q in bcu_net_pads.get(sig, [])]
            if cands:
                pt, layer = min(cands, key=lambda c: hypot(c[0][0] - anchor[0], c[0][1] - anchor[1]))
                starts.append(Port(net, pt, None, layer, trace_width))
        return Fanin(starts, pins, style=p.style)

    ir_passes: list = []
    for p in passes:
        if isinstance(p, ConnectNets):
            pairs = _connections(copper, [full_net(sig) for sig in p.nets])
            if pairs:
                ir_passes.append(Connect(pairs))
        elif isinstance(p, Ribbon):
            ir_passes.append(dataclasses.replace(p, sources=[dataclasses.replace(t, net=full_net(t.net)) for t in p.sources]))
        elif isinstance(p, MatrixTrunks):
            ir_passes.append(trunks())
        elif isinstance(p, ControllerFanin):
            ribbon_nets = {t.net for rb in ir_passes if isinstance(rb, Ribbon) for t in rb.sources}
            ir_passes.append(fanin(p, ribbon_nets))
        elif isinstance(p, StitchVias):
            ir_passes.append(
                Stitch(
                    net=board.fill_name or "ground",
                    fence_nets=[full_net(sig) for sig in p.fence_nets],
                    edge_pitch=p.edge_pitch,
                    fence_pitch=p.fence_pitch,
                )
            )
        else:
            raise TypeError(f"unknown pass: {p!r}")

    result = route(
        RoutingProblem(
            outline=outline_poly,
            obstacles=obstacles,
            passes=ir_passes,
            class_margins=class_margins,
            edge_margin=edge_margin,
        )
    )
    for problem_text in result.problems:
        print(f"WARNING: {problem_text}", file=sys.stderr)

    routed_section = root_section
    for seg in result.segments:
        sig = full_to_local[seg.net]
        routed_section = routed_section.add(
            PcbTrace(sig, [seg.start, seg.end], width=seg.width, layer=seg.layer),
            {sig: sig},
        )
    for arc in result.arcs:
        sig = full_to_local[arc.net]
        routed_section = routed_section.add(
            PcbArc(sig, arc.start, arc.mid, arc.end, width=arc.width, layer=arc.layer),
            {sig: sig},
        )
    for poly in result.polys:
        sig = full_to_local[poly.net]
        routed_section = routed_section.add(
            PcbCopperPoly(sig, poly.points, layer=poly.layer),
            {sig: sig},
        )
    for via in result.vias:
        sig = full_to_local.get(via.net, via.net)
        routed_section = routed_section.add(PcbVia(sig, via.point, size=via.size, drill=via.drill), {sig: sig})
    return routed_section
