"""Deterministic v1 constrained 2D autorouter: single-layer Chains + RubberBandRealizer.

Design principles:
  - Zero keyboard or KiCad dependencies (operates purely on `RoutingProblem` IR).
  - Single strict wrap margin per obstacle class (gaps narrower than margin are blocked,
    forcing traces cleanly around obstacle clusters rather than squeezing between pins).
  - Exact 180-degree through-pad G1 biarcs on clear spans (dead-straight on collinear
    runs, zero arbitrary curves), falling back to continuous-space A* visibility graph +
    smooth C1 circular rubber-band fillets around obstacles.
  - Sequential obstacle registration guarantees crossing-free concentric wrapping.
"""

from __future__ import annotations

import heapq
from math import acos, hypot, pi, sin, tan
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
)
from kbtb.autorouter.verify import bboxes_within, sample_arc


def _pt_key(p: Point2D) -> tuple[int, int]:
    return (round(p[0] * 1000), round(p[1] * 1000))


def _obs_margin(obs: Obstacle, class_margins: dict[str, float], default_spacing: float) -> float:
    if obs.obstacle_class == "_routed":
        return default_spacing
    return class_margins.get(obs.obstacle_class, 0.28)


def _polyline_clear(
    pts: list[Point2D],
    board_interior: Any,
    obstacles: list[Obstacle],
    half_width: float,
    class_margins: dict[str, float],
    default_spacing: float,
) -> bool:
    line = shapely.geometry.LineString(pts)
    if not board_interior.contains(line):
        return False
    lb = line.bounds
    for obs in obstacles:
        min_d = half_width + _obs_margin(obs, class_margins, default_spacing)
        if not bboxes_within(lb, obs.bounds, min_d + 0.05):
            continue
        if line.distance(obs.geom) < min_d:
            return False
    return True


def _route_visibility_astar(
    p_start: Point2D,
    p_end: Point2D,
    board_interior: Any,
    prep_interior: Any,
    foreign_obs: list[Obstacle],
    half_w: float,
    class_margins: dict[str, float],
    default_spacing: float,
    max_detour_ratio: float = 1.75,
) -> list[Point2D] | None:
    """Find shortest obstacle-free any-angle path via local A* tangent visibility graph."""
    direct_dist = hypot(p_end[0] - p_start[0], p_end[1] - p_start[1])
    if direct_dist < 1e-4:
        return None

    for ep in (p_start, p_end):
        pt = shapely.geometry.Point(ep)
        if not prep_interior.contains(pt):
            return None
        for obs in foreign_obs:
            min_d = half_w + _obs_margin(obs, class_margins, default_spacing)
            if bboxes_within((ep[0], ep[1], ep[0], ep[1]), obs.bounds, min_d + 0.05):
                if pt.distance(obs.geom) < min_d - 0.02:
                    return None

    if _polyline_clear([p_start, p_end], board_interior, foreign_obs, half_w, class_margins, default_spacing):
        return [p_start, p_end]

    corridor = shapely.geometry.LineString([p_start, p_end]).buffer(5.5, cap_style="round")
    cb = corridor.bounds
    local_obs = [o for o in foreign_obs if bboxes_within(cb, o.bounds, 1.0) and corridor.intersects(o.geom)]
    if not local_obs:
        return None

    blocked_polys = []
    vertex_polys = []
    for obs in local_obs:
        min_d = half_w + _obs_margin(obs, class_margins, default_spacing)
        blocked_polys.append(obs.geom.buffer(min_d + 0.02, quad_segs=4))
        vertex_polys.append(obs.geom.buffer(min_d + 0.12, quad_segs=4))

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


def _arc_from_tangents(
    a: Point2D,
    q: Point2D,
    b: Point2D,
    net: str,
    width: float,
    layer: str,
) -> tuple[RoutedSegment | RoutedArc, list[Point2D]]:
    """Build exact circular arc from `a` to `b` tangent to `a->q` and `q->b` (`|q-a| == |b-q|`)."""
    v1x, v1y = q[0] - a[0], q[1] - a[1]
    v2x, v2y = b[0] - q[0], b[1] - q[1]
    l1, l2 = hypot(v1x, v1y), hypot(v2x, v2y)
    chord = hypot(b[0] - a[0], b[1] - a[1])
    if l1 < 1e-5 or l2 < 1e-5 or chord < 1e-5:
        return RoutedSegment(net, a, b, width, layer), [a, b]
    u1x, u1y = v1x / l1, v1y / l1
    u2x, u2y = v2x / l2, v2y / l2
    dot = max(-1.0, min(1.0, u1x * u2x + u1y * u2y))
    phi = acos(dot)
    if phi < 0.015:
        return RoutedSegment(net, a, b, width, layer), [a, b]
    hx, hy = (a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0
    qx, qy = q[0] - hx, q[1] - hy
    ql = hypot(qx, qy)
    if ql < 1e-6:
        return RoutedSegment(net, a, b, width, layer), [a, b]
    sagitta = (chord / 2.0) * tan(phi / 4.0)
    pm = (hx + sagitta * (qx / ql), hy + sagitta * (qy / ql))
    return RoutedArc(net, a, pm, b, width, layer), sample_arc(a, pm, b, steps=12)


def _build_biarc(
    p0: Point2D,
    t0: Point2D,
    p1: Point2D,
    t1: Point2D,
    net: str,
    width: float,
    layer: str,
) -> tuple[list[RoutedSegment | RoutedArc], list[Point2D]] | None:
    """Build exact G1 equal-chord circular biarc matching `(p0, t0)` and `(p1, t1)`."""
    vx, vy = p1[0] - p0[0], p1[1] - p0[1]
    L = hypot(vx, vy)
    if L < 1e-4:
        return None
    vhx, vhy = vx / L, vy / L
    if t0[0] * vhx + t0[1] * vhy < 0:
        t0 = (-t0[0], -t0[1])
    if t1[0] * vhx + t1[1] * vhy < 0:
        t1 = (-t1[0], -t1[1])
    if t0[0] * vhx + t0[1] * vhy < 0.25 or t1[0] * vhx + t1[1] * vhy < 0.25:
        return None

    if t0[0] * vhx + t0[1] * vhy > 0.999 and t1[0] * vhx + t1[1] * vhy > 0.999:
        return [RoutedSegment(net, p0, p1, width, layer)], [p0, p1]

    t_dot = max(-1.0, min(1.0, t0[0] * t1[0] + t0[1] * t1[1]))
    tsum_x, tsum_y = t0[0] + t1[0], t0[1] + t1[1]
    a_coef = 2.0 * t_dot - 2.0
    b_coef = -2.0 * (vx * tsum_x + vy * tsum_y)
    c_coef = L * L

    if abs(a_coef) < 1e-8:
        if abs(b_coef) < 1e-8:
            return None
        d = -c_coef / b_coef
    else:
        disc = b_coef * b_coef - 4.0 * a_coef * c_coef
        if disc < 0:
            return None
        d = (-b_coef - disc ** 0.5) / (2.0 * a_coef)

    if d <= 1e-4 or d > L * 1.25:
        return None

    q1 = (p0[0] + d * t0[0], p0[1] + d * t0[1])
    q2 = (p1[0] - d * t1[0], p1[1] - d * t1[1])
    joint = ((q1[0] + q2[0]) / 2.0, (q1[1] + q2[1]) / 2.0)

    prim1, pts1 = _arc_from_tangents(p0, q1, joint, net, width, layer)
    prim2, pts2 = _arc_from_tangents(joint, q2, p1, net, width, layer)
    return [prim1, prim2], pts1 + pts2[1:]


def _fillet_rubber_band(
    net: str,
    path: list[Point2D],
    layer: str,
    width: float,
    board_interior: Any,
    foreign_obs: list[Obstacle],
    class_margins: dict[str, float],
    default_spacing: float,
) -> tuple[list[RoutedSegment | RoutedArc], list[Point2D]]:
    """Smooth a multi-segment visibility path with C1 circular tangent fillets."""
    if len(path) <= 2:
        return [RoutedSegment(net, path[0], path[-1], width, layer)], path

    half_w = width / 2.0
    n = len(path)
    for fillet_scale in (1.0, 0.55):
        prims: list[RoutedSegment | RoutedArc] = []
        sampled_all: list[Point2D] = [path[0]]
        cur = path[0]

        for i in range(1, n - 1):
            p_prev, p_curr, p_next = path[i - 1], path[i], path[i + 1]
            v_in_x, v_in_y = p_prev[0] - p_curr[0], p_prev[1] - p_curr[1]
            v_out_x, v_out_y = p_next[0] - p_curr[0], p_next[1] - p_curr[1]
            l_in, l_out = hypot(v_in_x, v_in_y), hypot(v_out_x, v_out_y)
            if l_in < 1e-4 or l_out < 1e-4:
                continue
            ux, uy = v_in_x / l_in, v_in_y / l_in
            vx, vy = v_out_x / l_out, v_out_y / l_out
            dot = max(-1.0, min(1.0, ux * vx + uy * vy))
            theta = acos(dot)
            half_theta = theta / 2.0

            if abs(pi - theta) < 0.08 or half_theta < 0.05:
                if hypot(p_curr[0] - cur[0], p_curr[1] - cur[1]) > 1e-4:
                    prims.append(RoutedSegment(net, cur, p_curr, width, layer))
                    sampled_all.append(p_curr)
                    cur = p_curr
                continue

            max_r = 3.5 * fillet_scale
            t_from_r = max_r / max(tan(half_theta), 1e-4)
            t = min(0.46 * l_in, 0.46 * l_out, t_from_r)
            if t < 0.15:
                if hypot(p_curr[0] - cur[0], p_curr[1] - cur[1]) > 1e-4:
                    prims.append(RoutedSegment(net, cur, p_curr, width, layer))
                    sampled_all.append(p_curr)
                    cur = p_curr
                continue

            t_in = (p_curr[0] + t * ux, p_curr[1] + t * uy)
            t_out = (p_curr[0] + t * vx, p_curr[1] + t * vy)
            bx, by = ux + vx, uy + vy
            bl = hypot(bx, by)
            if bl < 1e-6:
                continue
            bx, by = bx / bl, by / bl
            r_fillet = t * tan(half_theta)
            dist_c = r_fillet / sin(half_theta)
            cx = p_curr[0] + dist_c * bx
            cy = p_curr[1] + dist_c * by
            p_mid = (cx - r_fillet * bx, cy - r_fillet * by)

            if hypot(t_in[0] - cur[0], t_in[1] - cur[1]) > 1e-4:
                prims.append(RoutedSegment(net, cur, t_in, width, layer))
                sampled_all.append(t_in)
            arc_pts = sample_arc(t_in, p_mid, t_out, steps=12)
            prims.append(RoutedArc(net, t_in, p_mid, t_out, width, layer))
            sampled_all.extend(arc_pts[1:])
            cur = t_out

        if hypot(path[-1][0] - cur[0], path[-1][1] - cur[1]) > 1e-4:
            prims.append(RoutedSegment(net, cur, path[-1], width, layer))
            sampled_all.append(path[-1])

        if _polyline_clear(sampled_all, board_interior, foreign_obs, half_w, class_margins, default_spacing):
            return prims, sampled_all

    segs = [RoutedSegment(net, path[i], path[i + 1], width, layer) for i in range(len(path) - 1)]
    return segs, path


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


def route_problem(problem: RoutingProblem) -> RoutingResult:
    """Solve a single-layer Chain-only `RoutingProblem` using visibility graph + RubberBandRealizer."""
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

    for layer, _, _, h_idx, ch, tmap in hop_jobs:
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
            path = _route_visibility_astar(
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
                        td_poly.distance(o.geom) >= _obs_margin(o, class_margins, ch.spacing)
                        for o in foreign_obs
                        if bboxes_within(td_poly.bounds, o.bounds, _obs_margin(o, class_margins, ch.spacing) + 0.05)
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

    return RoutingResult(
        segments=segments,
        arcs=arcs,
        polys=polys,
        unrouted_hops=unrouted_hops,
    )
