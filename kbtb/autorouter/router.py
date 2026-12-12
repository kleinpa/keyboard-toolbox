"""Deterministic v1 constrained 2D autorouter: single-layer Chains + RubberBandRealizer.

Design principles:
  - Zero keyboard or KiCad dependencies (operates purely on the IR).
  - Single strict wrap margin per obstacle class (gaps narrower than margin are blocked,
    forcing traces cleanly around obstacle clusters rather than squeezing between pins).
  - Exact 180-degree through-pad G1 biarcs on clear spans (dead-straight on collinear
    runs, zero arbitrary curves), falling back to continuous-space A* visibility graph +
    the largest clear circular fillet at each corner (the same fillets ribbons use).
  - Sequential obstacle registration guarantees crossing-free concentric wrapping.
"""

from __future__ import annotations

import heapq
from math import hypot
from typing import Any

import shapely.geometry
import shapely.ops
import shapely.prepared

from kbtb.autorouter.ir import (
    Chain,
    Obstacle,
    Point2D,
    RoutedArc,
    RoutedPoly,
    RoutedSegment,
    RoutingProblem,
    RoutingResult,
    Port,
)
from kbtb.autorouter.geom import (
    Seg,
    at_width,
    biarc,
    class_margin,
    clear_line,
    fillet_corners,
    from_routed,
    length,
    obs_margin,
    point_at,
    routed_obstacles,
    tangent_at,
    to_routed,
)
from kbtb.autorouter.verify import bboxes_within, sample_arc


def _pt_key(p: Point2D) -> tuple[int, int]:
    return (round(p[0] * 1000), round(p[1] * 1000))


def _polyline_clear(
    pts: list[Point2D],
    board_interior: Any,
    obstacles: list[Obstacle],
    half_width: float,
    class_margins: dict[str, float],
    default_spacing: float,
) -> bool:
    return clear_line(pts, half_width, board_interior, obstacles, class_margin(class_margins, default_spacing), tol=0.0)


def visibility_path(
    p_start: Point2D,
    p_end: Point2D,
    board_interior: Any,
    prep_interior: Any,
    foreign_obs: list[Obstacle],
    half_w: float,
    class_margins: dict[str, float],
    default_spacing: float,
    max_detour_ratio: float = 1.75,
    corridor: float = 5.5,
    vertex_slack: float = 0.12,
) -> list[Point2D] | None:
    """Find shortest obstacle-free any-angle path via local A* tangent visibility graph.

    `corridor` bounds which obstacles contribute graph vertices; `vertex_slack` is how far
    beyond the required clearance the vertices sit (room for later fillets to cut corners).
    """
    direct_dist = hypot(p_end[0] - p_start[0], p_end[1] - p_start[1])
    if direct_dist < 1e-4:
        return None

    for ep in (p_start, p_end):
        pt = shapely.geometry.Point(ep)
        if not prep_interior.contains(pt):
            return None
        for obs in foreign_obs:
            min_d = half_w + obs_margin(obs, class_margins, default_spacing)
            if bboxes_within((ep[0], ep[1], ep[0], ep[1]), obs.bounds, min_d + 0.05):
                if pt.distance(obs.geom) < min_d - 0.02:
                    return None

    if _polyline_clear([p_start, p_end], board_interior, foreign_obs, half_w, class_margins, default_spacing):
        return [p_start, p_end]

    corridor_geom = shapely.geometry.LineString([p_start, p_end]).buffer(corridor, cap_style="round")
    cb = corridor_geom.bounds
    local_obs = [o for o in foreign_obs if bboxes_within(cb, o.bounds, 1.0) and corridor_geom.intersects(o.geom)]
    if not local_obs:
        return None

    blocked_polys = []
    vertex_polys = []
    for obs in local_obs:
        min_d = half_w + obs_margin(obs, class_margins, default_spacing)
        blocked_polys.append(obs.geom.buffer(min_d + 0.02, quad_segs=4))
        vertex_polys.append(obs.geom.buffer(min_d + vertex_slack, quad_segs=4))

    blocked_union = shapely.ops.unary_union(blocked_polys)
    prep_blocked = shapely.prepared.prep(blocked_union)
    merged_verts = shapely.ops.unary_union(vertex_polys)
    polys = list(merged_verts.geoms) if hasattr(merged_verts, "geoms") else [merged_verts]

    nodes: list[Point2D] = [p_start, p_end]
    seen_nodes: set[tuple[int, int]] = {
        (round(p_start[0] * 100), round(p_start[1] * 100)),
        (round(p_end[0] * 100), round(p_end[1] * 100)),
    }
    for poly in polys:
        if not hasattr(poly, "exterior"):
            continue
        for vx, vy in list(poly.exterior.coords)[:-1]:
            key = (round(vx * 100), round(vy * 100))
            if key in seen_nodes:
                continue
            pt = shapely.geometry.Point(vx, vy)
            if prep_interior.contains(pt) and not prep_blocked.intersects(pt):
                seen_nodes.add(key)
                nodes.append((vx, vy))

    max_len = direct_dist * max_detour_ratio
    n_nodes = len(nodes)
    ex, ey = p_end
    heur = [hypot(ex - nx, ey - ny) for nx, ny in nodes]
    g_score = [float("inf")] * n_nodes
    parent = [-1] * n_nodes
    g_score[0] = 0.0
    pq: list[tuple[float, float, int]] = [(heur[0], 0.0, 0)]

    vis_cache: dict[tuple[int, int], bool] = {}

    def is_visible(u: int, v: int) -> bool:
        edge_key = (u, v) if u < v else (v, u)
        if edge_key not in vis_cache:
            line = shapely.geometry.LineString([nodes[u], nodes[v]])
            vis_cache[edge_key] = prep_interior.contains(line) and not prep_blocked.intersects(line)
        return vis_cache[edge_key]

    while pq:
        f_u, d_u, u = heapq.heappop(pq)
        if d_u > g_score[u] + 1e-9 or f_u > max_len:
            continue
        if u == 1:
            break
        ux, uy = nodes[u]
        for v in range(n_nodes):
            if v == u:
                continue
            step = hypot(nodes[v][0] - ux, nodes[v][1] - uy)
            nd = d_u + step
            if nd >= g_score[v] - 1e-9 or nd + heur[v] > max_len:
                continue
            if is_visible(u, v):
                g_score[v] = nd
                parent[v] = u
                heapq.heappush(pq, (nd + heur[v], nd, v))

    if parent[1] == -1:
        return None

    path: list[Point2D] = []
    cur = 1
    while cur != -1:
        path.append(nodes[cur])
        cur = parent[cur]
    path.reverse()

    if not _polyline_clear(path, board_interior, foreign_obs, half_w, class_margins, default_spacing):
        return None
    return path


def _build_biarc(
    p0: Point2D,
    t0: Point2D,
    p1: Point2D,
    t1: Point2D,
    net: str,
    width: float,
    layer: str,
) -> tuple[list[RoutedSegment | RoutedArc], list[Point2D]] | None:
    """`geom.biarc` as routed copper plus its sampled centre line."""
    prims = biarc(p0, t0, p1, t1)
    if prims is None:
        return None
    ends = [p0, *(point_at(p, length(p)) for p in prims[:-1]), p1]
    routed: list[RoutedSegment | RoutedArc] = []
    pts: list[Point2D] = [p0]
    for p, a, b in zip(prims, ends, ends[1:]):
        if isinstance(p, Seg):
            routed.append(RoutedSegment(net, a, b, width, layer))
            pts.append(b)
        else:
            mid = point_at(p, length(p) / 2)
            routed.append(RoutedArc(net, a, mid, b, width, layer))
            pts.extend(sample_arc(a, mid, b, steps=12)[1:])
    return routed, pts


def _fillet_rubber_band(
    net: str,
    path: list[Point2D],
    layer: str,
    width: float,
    board_interior: Any,
    foreign_obs: list[Obstacle],
    class_margins: dict[str, float],
    default_spacing: float,
    min_r: float = 0.3,
    max_r: float = 40.0,
) -> tuple[list[RoutedSegment | RoutedArc], list[Point2D]]:
    """Round each corner of a visibility path with the largest clear fillet (`geom.fillet_corners`);
    straight segments if even the smallest fillets leave the trace unclear."""
    if len(path) <= 2:
        return [RoutedSegment(net, path[0], path[-1], width, layer)], path
    margin = class_margin(class_margins, default_spacing)

    def is_clear(pts: list[Point2D]) -> bool:
        return clear_line(pts, width / 2.0, board_interior, foreign_obs, margin, tol=0.0)

    smooth = fillet_corners(path, min_r=min_r, max_r=max_r, is_clear=is_clear)
    pts = smooth.sample(0.3)
    if is_clear(pts):
        return to_routed(at_width(smooth.prims, width), net, layer), pts
    return [RoutedSegment(net, path[i], path[i + 1], width, layer) for i in range(len(path) - 1)], list(path)


def make_teardrop_poly(
    pad_xy: Point2D,
    exit_dir: Point2D,
    pad_radius: float = 1.1,
    trace_width: float = 0.55,
) -> list[Point2D]:
    """Build a smooth copper teardrop polygon flaring from a round pad into a trace."""
    ux, uy = exit_dir
    ul = hypot(ux, uy)
    if ul < 1e-6:
        return []
    ux, uy = ux / ul, uy / ul
    nx, ny = -uy, ux
    px, py = pad_xy
    r_eff = pad_radius * 0.95
    c65, s65 = 0.4226, 0.9063
    l_mid = pad_radius * 1.38
    w_mid = max(trace_width * 0.62, pad_radius * 0.44)
    l_tip = pad_radius * 1.95
    w_tip = trace_width * 0.46
    return [
        (px, py),
        (px + r_eff * (c65 * ux + s65 * nx), py + r_eff * (c65 * uy + s65 * ny)),
        (px + l_mid * ux + w_mid * nx, py + l_mid * uy + w_mid * ny),
        (px + l_tip * ux + w_tip * nx, py + l_tip * uy + w_tip * ny),
        (px + l_tip * ux - w_tip * nx, py + l_tip * uy - w_tip * ny),
        (px + l_mid * ux - w_mid * nx, py + l_mid * uy - w_mid * ny),
        (px + r_eff * (c65 * ux - s65 * nx), py + r_eff * (c65 * uy - s65 * ny)),
    ]


def _chain_pad_tangents(pads: list[Point2D]) -> dict[int, Point2D]:
    """Compute canonical 180-degree through-pad unit tangents at interior pads of an ordered Chain."""
    tangents: dict[int, Point2D] = {}
    for i in range(1, len(pads) - 1):
        a, p, b = pads[i - 1], pads[i], pads[i + 1]
        v1x, v1y = p[0] - a[0], p[1] - a[1]
        v2x, v2y = b[0] - p[0], b[1] - p[1]
        l1, l2 = hypot(v1x, v1y), hypot(v2x, v2y)
        if l1 < 1e-6 or l2 < 1e-6:
            continue
        u1x, u1y = v1x / l1, v1y / l1
        u2x, u2y = v2x / l2, v2y / l2
        if u1x * u2x + u1y * u2y > 0.1:
            tx, ty = u1x + u2x, u1y + u2y
            tl = hypot(tx, ty)
            if tl > 1e-6:
                tangents[i] = (tx / tl, ty / tl)
    return tangents


def route_trunks(problem: RoutingProblem) -> RoutingResult:
    """Join each of `problem.chains` pad to pad, around `problem.obstacles` (visibility A*,
    then the largest clear fillets)."""
    class_margins = problem.class_margins
    obs_by_layer: dict[str, list[Obstacle]] = {}
    mounting_holes: list[Any] = []
    for obs in problem.obstacles:
        obs_by_layer.setdefault(obs.layer, []).append(obs)
        if obs.obstacle_class == "mounting_hole":
            mounting_holes.append(obs.geom)

    # Deduplicate mounting hole geometries (they appear on both F.Cu and B.Cu)
    hole_union_cache: dict[float, Any] = {}
    interior_cache: dict[float, tuple[Any, Any]] = {}

    def get_board_interior(half_w: float) -> tuple[Any, Any]:
        key = round(half_w, 4)
        if key not in interior_cache:
            edge_inset = problem.edge_margin + half_w
            bi = problem.outline.buffer(-edge_inset)
            if mounting_holes:
                mh_margin = class_margins.get("mounting_hole", 0.60) + half_w
                if mh_margin not in hole_union_cache:
                    hole_union_cache[mh_margin] = shapely.ops.unary_union(
                        [h.buffer(mh_margin, quad_segs=4) for h in mounting_holes]
                    )
                bi = bi.difference(hole_union_cache[mh_margin])
            interior_cache[key] = (bi, shapely.prepared.prep(bi))
        return interior_cache[key]

    segments: list[RoutedSegment] = []
    arcs: list[RoutedArc] = []
    polys: list[RoutedPoly] = []
    unrouted_hops: list[tuple[str, Point2D, Point2D]] = []

    # Build deterministic hop worklist: shortest hops first within each layer
    hop_jobs: list[tuple[str, float, int, int, Chain, dict[int, Point2D]]] = []
    for c_idx, ch in enumerate(problem.chains):
        tmap = _chain_pad_tangents(ch.pads) if ch.through_pad_180 else {}
        for h_idx in range(len(ch.pads) - 1):
            p1, p2 = ch.pads[h_idx], ch.pads[h_idx + 1]
            d = hypot(p2[0] - p1[0], p2[1] - p1[1])
            hop_jobs.append((ch.layer, d, c_idx, h_idx, ch, tmap))
    hop_jobs.sort(key=lambda j: (j[0], round(j[1], 4), j[4].net, j[2], j[3]))

    pad_teardrops: dict[tuple[str, str, tuple[int, int]], list[Any]] = {}

    hop_prims: dict[tuple[int, int], list[RoutedSegment | RoutedArc]] = {}
    for layer, _, c_idx, h_idx, ch, tmap in hop_jobs:
        p1, p2 = ch.pads[h_idx], ch.pads[h_idx + 1]
        half_w = ch.width / 2.0
        board_interior, prep_interior = get_board_interior(half_w)
        if board_interior.is_empty:
            unrouted_hops.append((ch.net, p1, p2))
            continue

        layer_obs = obs_by_layer.setdefault(layer, [])
        foreign_obs = [o for o in layer_obs if o.net != ch.net or o.net == ""]

        prims: list[RoutedSegment | RoutedArc] | None = None
        sampled_pts: list[Point2D] | None = None

        # Step 1: If 180-degree through-pad enabled, try exact G1 circular biarc first
        if ch.through_pad_180:
            vx, vy = p2[0] - p1[0], p2[1] - p1[1]
            L = hypot(vx, vy)
            if L > 1e-4:
                vh = (vx / L, vy / L)
                t1 = tmap.get(h_idx)
                t2 = tmap.get(h_idx + 1)
                if t1 is not None and t2 is None:
                    if t1[0] * vh[0] + t1[1] * vh[1] < 0:
                        t1 = (-t1[0], -t1[1])
                    dot1 = t1[0] * vh[0] + t1[1] * vh[1]
                    t2 = (2.0 * dot1 * vh[0] - t1[0], 2.0 * dot1 * vh[1] - t1[1])
                elif t2 is not None and t1 is None:
                    if t2[0] * vh[0] + t2[1] * vh[1] < 0:
                        t2 = (-t2[0], -t2[1])
                    dot2 = t2[0] * vh[0] + t2[1] * vh[1]
                    t1 = (2.0 * dot2 * vh[0] - t2[0], 2.0 * dot2 * vh[1] - t2[1])
                elif t1 is None and t2 is None:
                    t1 = t2 = vh

                biarc = _build_biarc(p1, t1, p2, t2, ch.net, ch.width, layer)
                if biarc is not None:
                    b_prims, b_pts = biarc
                    if _polyline_clear(b_pts, board_interior, foreign_obs, half_w, class_margins, ch.spacing):
                        prims, sampled_pts = b_prims, b_pts

        # Step 2: Fallback to continuous-space A* visibility graph + RubberBandRealizer fillets
        if prims is None:
            path = visibility_path(
                p1,
                p2,
                board_interior=board_interior,
                prep_interior=prep_interior,
                foreign_obs=foreign_obs,
                half_w=half_w,
                class_margins=class_margins,
                default_spacing=ch.spacing,
            )
            if path is None:
                unrouted_hops.append((ch.net, p1, p2))
                continue
            prims, sampled_pts = _fillet_rubber_band(
                net=ch.net,
                path=path,
                layer=layer,
                width=ch.width,
                board_interior=board_interior,
                foreign_obs=foreign_obs,
                class_margins=class_margins,
                default_spacing=ch.spacing,
            )

        hop_prims[(c_idx, h_idx)] = prims
        for prim in prims:
            if isinstance(prim, RoutedSegment):
                segments.append(prim)
            else:
                arcs.append(prim)

        assert sampled_pts is not None
        if ch.teardrops and len(sampled_pts) >= 2:
            td_interior, _ = get_board_interior(0.0)
            exit_specs = [
                (sampled_pts[0], (sampled_pts[1][0] - sampled_pts[0][0], sampled_pts[1][1] - sampled_pts[0][1])),
                (sampled_pts[-1], (sampled_pts[-2][0] - sampled_pts[-1][0], sampled_pts[-2][1] - sampled_pts[-1][1])),
            ]
            for pad_pt, edir in exit_specs:
                td_pts = make_teardrop_poly(pad_pt, edir, pad_radius=ch.pad_radius, trace_width=ch.width)
                if td_pts:
                    td_poly = shapely.geometry.Polygon(td_pts)
                    if td_interior.contains(td_poly) and all(
                        td_poly.distance(o.geom) >= obs_margin(o, class_margins, ch.spacing)
                        for o in foreign_obs
                        if bboxes_within(td_poly.bounds, o.bounds, obs_margin(o, class_margins, ch.spacing) + 0.05)
                    ):
                        pad_teardrops.setdefault((ch.net, layer, _pt_key(pad_pt)), []).append(td_poly)

        # Register routed copper so subsequent nets wrap concentrically without crossing
        seg_geom = shapely.geometry.LineString(sampled_pts).buffer(half_w, cap_style="round", quad_segs=4)
        layer_obs.append(Obstacle(layer, ch.net, seg_geom, "_routed", seg_geom.bounds))

    # Emit ONE unioned teardrop polygon per THT pad (include pad core disk so opposite-side
    # 180-degree teardrops merge solidly into a single Polygon rather than touching at a point)
    for (net, layer, (kx, ky)), td_list in sorted(pad_teardrops.items()):
        pad_core = shapely.geometry.Point(kx / 1000.0, ky / 1000.0).buffer(0.85, quad_segs=6)
        merged_td = shapely.ops.unary_union([pad_core, *td_list])
        geoms = list(merged_td.geoms) if hasattr(merged_td, "geoms") else [merged_td]
        for g in geoms:
            if hasattr(g, "exterior"):
                coords = list(g.exterior.coords)[:-1]
                if len(coords) >= 3:
                    polys.append(RoutedPoly(net, coords, layer))

    # Each chain's two ends, travelling the way its trace arrives there.
    ends: list[Port] = []
    for c_idx, ch in enumerate(problem.chains):
        last = len(ch.pads) - 2
        if (c_idx, 0) in hop_prims:
            first, _ = from_routed(hop_prims[(c_idx, 0)][:1])[0]
            t = tangent_at(first, 0.0)
            ends.append(Port(ch.net, ch.pads[0], (-t[0], -t[1]), ch.layer, ch.width))
        if (c_idx, last) in hop_prims:
            final, _ = from_routed(hop_prims[(c_idx, last)][-1:])[0]
            ends.append(Port(ch.net, ch.pads[-1], tangent_at(final, length(final)), ch.layer, ch.width))

    return RoutingResult(
        segments=segments,
        arcs=arcs,
        polys=polys,
        copper=routed_obstacles([*segments, *arcs, *polys]),
        ends=ends,
        unrouted_hops=unrouted_hops,
    )
