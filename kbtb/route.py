"""Keyboard-toolbox adapter bridging `Board`/`PcbSection` to `kbtb.autorouter`."""

from __future__ import annotations

from math import cos, hypot, radians, sin
from typing import Any

import shapely.affinity
import shapely.geometry
import shapely.ops

from kbtb.autorouter import (
    Chain,
    Obstacle,
    RoutingProblem,
    route_problem,
    sample_arc,
)
from kbtb.kicad import Board, PcbArc, PcbCopperPoly, PcbSection, PcbTrace, _sym_str


def _extract_obstacles(board: Board) -> tuple[Any, list[Obstacle]]:
    """Extract typed `Obstacle`s from a built `Board` S-expression."""
    tree = board.build_sexpr()
    net_id_to_name: dict[int, str] = {0: ""}
    obstacles: list[Obstacle] = []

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

        if tag == "gr_circle":
            layer = ""
            cx = cy = ex = ey = 0.0
            for c in item[1:]:
                if isinstance(c, list) and c:
                    ct = _sym_str(c[0])
                    if ct == "layer":
                        layer = _sym_str(c[1])
                    elif ct == "center":
                        cx, cy = float(_sym_str(c[1])), float(_sym_str(c[2]))
                    elif ct == "end":
                        ex, ey = float(_sym_str(c[1])), float(_sym_str(c[2]))
            if layer == "Edge.Cuts":
                r = hypot(ex - cx, ey - cy)
                if r > 0:
                    hole_geom = shapely.geometry.Point(cx, cy).buffer(r, quad_segs=8)
                    add_obs("F.Cu", "", hole_geom, "mounting_hole")
                    add_obs("B.Cu", "", hole_geom, "mounting_hole")

        elif tag == "via":
            vx = vy = size = 0.0
            net_name = ""
            for c in item[1:]:
                if isinstance(c, list) and c:
                    ct = _sym_str(c[0])
                    if ct == "at":
                        vx, vy = float(_sym_str(c[1])), float(_sym_str(c[2]))
                    elif ct == "size":
                        size = float(_sym_str(c[1]))
                    elif ct == "net":
                        net_name = net_of(c)
            vgeom = shapely.geometry.Point(vx, vy).buffer(max(size / 2.0, 0.25), quad_segs=6)
            add_obs("F.Cu", net_name, vgeom, "hole")
            add_obs("B.Cu", net_name, vgeom, "hole")

        elif tag == "segment":
            x1 = y1 = x2 = y2 = width = 0.0
            layer = net_name = ""
            for c in item[1:]:
                if isinstance(c, list) and c:
                    ct = _sym_str(c[0])
                    if ct == "start":
                        x1, y1 = float(_sym_str(c[1])), float(_sym_str(c[2]))
                    elif ct == "end":
                        x2, y2 = float(_sym_str(c[1])), float(_sym_str(c[2]))
                    elif ct == "width":
                        width = float(_sym_str(c[1]))
                    elif ct == "layer":
                        layer = _sym_str(c[1])
                    elif ct == "net":
                        net_name = net_of(c)
            if layer in ("F.Cu", "B.Cu") and (abs(x2 - x1) > 1e-6 or abs(y2 - y1) > 1e-6):
                sgeom = shapely.geometry.LineString([(x1, y1), (x2, y2)]).buffer(
                    width / 2.0, cap_style="round", quad_segs=4
                )
                add_obs(layer, net_name, sgeom, "copper")

        elif tag == "arc":
            x1 = y1 = xm = ym = x2 = y2 = width = 0.0
            layer = net_name = ""
            for c in item[1:]:
                if isinstance(c, list) and c:
                    ct = _sym_str(c[0])
                    if ct == "start":
                        x1, y1 = float(_sym_str(c[1])), float(_sym_str(c[2]))
                    elif ct == "mid":
                        xm, ym = float(_sym_str(c[1])), float(_sym_str(c[2]))
                    elif ct == "end":
                        x2, y2 = float(_sym_str(c[1])), float(_sym_str(c[2]))
                    elif ct == "width":
                        width = float(_sym_str(c[1]))
                    elif ct == "layer":
                        layer = _sym_str(c[1])
                    elif ct == "net":
                        net_name = net_of(c)
            if layer in ("F.Cu", "B.Cu") and (abs(x2 - x1) > 1e-6 or abs(y2 - y1) > 1e-6):
                apts = sample_arc((x1, y1), (xm, ym), (x2, y2), steps=10)
                ageom = shapely.geometry.LineString(apts).buffer(
                    width / 2.0, cap_style="round", quad_segs=4
                )
                add_obs(layer, net_name, ageom, "copper")

        elif tag == "footprint":
            fx = fy = frot = 0.0
            for c in item[1:]:
                if isinstance(c, list) and c and _sym_str(c[0]) == "at":
                    fx, fy = float(_sym_str(c[1])), float(_sym_str(c[2]))
                    if len(c) >= 4:
                        try:
                            frot = float(_sym_str(c[3]))
                        except ValueError:
                            frot = 0.0
                    break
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

            # Merge Cherry MX 3-pin NPTH mounting bar into a single switch_body keepout.
            # Kailh Choc keeps its holes separate: there is room for a trace between the
            # centre hole and the side pegs, which keeps column traces straight.
            if len(fp_npth_geoms) == 3 and "Kailh_Choc" not in str(item[1]):
                hull = shapely.ops.unary_union(fp_npth_geoms).convex_hull
                b = hull.bounds
                if hypot(b[2] - b[0], b[3] - b[1]) <= 15.0:
                    add_obs("F.Cu", "", hull, "switch_body")
                    add_obs("B.Cu", "", hull, "switch_body")

    return shapely.geometry.polygon.Polygon(board.outline), obstacles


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


def route_matrix_trunks(
    root_section: PcbSection,
    outline: Any,
    holes: list[Any],
    fcu_net_pads: dict[str, list[tuple[float, float]]],
    bcu_net_pads: dict[str, list[tuple[float, float]]],
    max_hop_mm: float = 36.0,
    trace_width: float = 0.55,
    style: str = "vintage",
) -> PcbSection:
    """Translate keyboard matrix pads into `RoutingProblem`, invoke `kbtb.autorouter`, and attach copper."""
    board = Board(outline, [root_section], holes)
    outline_poly, obstacles = _extract_obstacles(board)

    is_vintage = style == "vintage"
    chains: list[Chain] = []
    full_to_local: dict[str, str] = {}

    for layer, net_pads, teardrops in [
        ("F.Cu", fcu_net_pads, is_vintage),
        ("B.Cu", bcu_net_pads, False),
    ]:
        for signal_name in sorted(net_pads.keys()):
            full_net = f"board/item-0/{root_section.id}/{signal_name}"
            full_to_local[full_net] = signal_name
            for pad_seq in _decompose_pads_to_chains(net_pads[signal_name], max_hop_mm=max_hop_mm):
                chains.append(
                    Chain(
                        net=full_net,
                        pads=pad_seq,
                        layer=layer,
                        width=trace_width,
                        spacing=0.28,
                        through_pad_180=is_vintage,
                        teardrops=teardrops,
                        pad_radius=1.1,
                    )
                )

    problem = RoutingProblem(
        outline=outline_poly,
        obstacles=obstacles,
        chains=chains,
        class_margins={
            "mounting_hole": 0.58,
            "switch_body": 0.34,
            "hole": 0.32,
            "pad": 0.28,
            "copper": 0.28,
        },
        edge_margin=0.56,
    )
    result = route_problem(problem)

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
    return routed_section
