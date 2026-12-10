"""Objective Shapely geometric verifier for kbtb.autorouter outputs.

Checks every routed segment, arc, and teardrop polygon against:
  1. Board Edge.Cuts clearance margin (including Edge.Cuts mounting holes)
  2. Strict per-class obstacle wrap margins
  3. Cross-net trace-to-trace and teardrop-to-trace spacing
  4. Chain hop connectivity
"""

from __future__ import annotations

from dataclasses import dataclass, field
from math import atan2, cos, hypot, pi, sin
from typing import Any

import shapely.geometry

from kbtb.autorouter.ir import (
    Point2D,
    RoutedArc,
    RoutedPoly,
    RoutedSegment,
    RoutingProblem,
    RoutingResult,
)


def sample_arc(
    p1: Point2D,
    pm: Point2D,
    p2: Point2D,
    steps: int = 16,
) -> list[Point2D]:
    """Sample a circular arc defined by (start, mid, end) into `steps + 1` points."""
    x1, y1 = p1
    xm, ym = pm
    x2, y2 = p2
    d = 2.0 * (x1 * (ym - y2) + xm * (y2 - y1) + x2 * (y1 - ym))
    if abs(d) < 1e-9:
        return [p1, p2]
    cx = (
        (x1 * x1 + y1 * y1) * (ym - y2)
        + (xm * xm + ym * ym) * (y2 - y1)
        + (x2 * x2 + y2 * y2) * (y1 - ym)
    ) / d
    cy = (
        (x1 * x1 + y1 * y1) * (x2 - xm)
        + (xm * xm + ym * ym) * (x1 - x2)
        + (x2 * x2 + y2 * y2) * (xm - x1)
    ) / d
    r = hypot(x1 - cx, y1 - cy)
    if r > 1e5 or r < 1e-6:
        return [p1, p2]

    a1 = atan2(y1 - cy, x1 - cx)
    am = atan2(ym - cy, xm - cx)
    a2 = atan2(y2 - cy, x2 - cx)

    ccw_m = (am - a1) % (2.0 * pi)
    ccw_2 = (a2 - a1) % (2.0 * pi)
    sweep = ccw_2 if ccw_m <= ccw_2 + 1e-9 else (ccw_2 - 2.0 * pi)

    pts = [p1]
    for i in range(1, steps):
        ang = a1 + sweep * (i / steps)
        pts.append((cx + r * cos(ang), cy + r * sin(ang)))
    pts.append(p2)
    return pts


def bboxes_within(
    b1: tuple[float, float, float, float],
    b2: tuple[float, float, float, float],
    pad: float,
) -> bool:
    return not (
        b1[2] + pad < b2[0]
        or b2[2] + pad < b1[0]
        or b1[3] + pad < b2[1]
        or b2[3] + pad < b1[1]
    )


@dataclass(frozen=True)
class VerificationReport:
    ok: bool
    violations: list[str] = field(default_factory=list)
    routed_hops: int = 0
    total_hops: int = 0


def verify_routing(
    problem: RoutingProblem,
    result: RoutingResult,
    tol: float = 0.015,
) -> VerificationReport:
    """Independently verify all geometric clearances and connectivity of `result`."""
    violations: list[str] = []
    outline = problem.outline
    edge_margin = problem.edge_margin

    # Group pre-existing obstacles by layer
    obs_by_layer: dict[str, list[Any]] = {}
    for obs in problem.obstacles:
        obs_by_layer.setdefault(obs.layer, []).append(obs)

    # Track per-net spacing rules from chains
    net_spacing: dict[str, float] = {}
    for ch in problem.chains:
        net_spacing[ch.net] = max(net_spacing.get(ch.net, 0.0), ch.spacing)

    # Build exact buffered copper geometries for all routed items
    routed_items: list[tuple[str, str, str, Any, float, tuple[float, float, float, float]]] = []
    # (kind, net, layer, centerline_or_poly_geom, half_width, bounds)

    for idx, seg in enumerate(result.segments):
        line = shapely.geometry.LineString([seg.start, seg.end])
        routed_items.append((f"seg[{idx}]", seg.net, seg.layer, line, seg.width / 2.0, line.bounds))

    for idx, arc in enumerate(result.arcs):
        pts = sample_arc(arc.start, arc.mid, arc.end, steps=16)
        line = shapely.geometry.LineString(pts)
        routed_items.append((f"arc[{idx}]", arc.net, arc.layer, line, arc.width / 2.0, line.bounds))

    for idx, poly in enumerate(result.polys):
        if len(poly.points) < 3:
            violations.append(f"poly[{idx}] ({poly.net}) has fewer than 3 points")
            continue
        pgeom = shapely.geometry.Polygon(poly.points)
        routed_items.append((f"poly[{idx}]", poly.net, poly.layer, pgeom, 0.0, pgeom.bounds))

    # 1. Check board edge clearance and foreign obstacle wrap margins
    for kind, net, layer, geom, half_w, bounds in routed_items:
        # Edge clearance: centerline must stay inside outline by edge_margin + half_w
        if not outline.contains(geom):
            violations.append(f"{kind} ({net} on {layer}) extends outside board outline")
        else:
            d_edge = geom.distance(outline.exterior) - half_w
            if d_edge < edge_margin - tol:
                violations.append(
                    f"{kind} ({net} on {layer}) edge clearance {d_edge:.3f}mm < {edge_margin:.3f}mm"
                )

        for obs in obs_by_layer.get(layer, ()):
            if obs.net == net and obs.net != "":
                continue
            req = problem.class_margins.get(obs.obstacle_class, 0.28)
            min_d = half_w + req
            if not bboxes_within(bounds, obs.bounds, min_d + 0.05):
                continue
            actual_d = geom.distance(obs.geom)
            if actual_d < min_d - tol:
                violations.append(
                    f"{kind} ({net} on {layer}) violates {obs.obstacle_class} margin: "
                    f"gap={actual_d - half_w:.3f}mm < {req:.3f}mm (obs net='{obs.net}')"
                )

    # 2. Check cross-net routed copper-to-copper spacing on each layer
    n_items = len(routed_items)
    for i in range(n_items):
        k1, n1, l1, g1, hw1, b1 = routed_items[i]
        for j in range(i + 1, n_items):
            k2, n2, l2, g2, hw2, b2 = routed_items[j]
            if l1 != l2 or n1 == n2:
                continue
            req_spacing = max(net_spacing.get(n1, 0.25), net_spacing.get(n2, 0.25))
            min_d = hw1 + hw2 + req_spacing
            if not bboxes_within(b1, b2, min_d + 0.05):
                continue
            actual_d = g1.distance(g2)
            if actual_d < min_d - tol:
                violations.append(
                    f"{k1} ({n1}) vs {k2} ({n2}) on {l1}: "
                    f"copper gap={actual_d - hw1 - hw2:.3f}mm < {req_spacing:.3f}mm"
                )

    # 3. Check chain hop connectivity (every non-unrouted hop has a connected path of primitives)
    unrouted_set = {
        (net, (round(p1[0] * 100), round(p1[1] * 100)), (round(p2[0] * 100), round(p2[1] * 100)))
        for net, p1, p2 in result.unrouted_hops
    }
    total_hops = sum(max(0, len(ch.pads) - 1) for ch in problem.chains)
    routed_hops = total_hops - len(result.unrouted_hops)

    # Build endpoint adjacency per (net, layer)
    adj: dict[tuple[str, str], dict[tuple[int, int], set[tuple[int, int]]]] = {}

    def pt_k(p: Point2D) -> tuple[int, int]:
        return (round(p[0] * 100), round(p[1] * 100))

    for seg in result.segments:
        a, b = pt_k(seg.start), pt_k(seg.end)
        g = adj.setdefault((seg.net, seg.layer), {})
        g.setdefault(a, set()).add(b)
        g.setdefault(b, set()).add(a)
    for arc in result.arcs:
        a, b = pt_k(arc.start), pt_k(arc.end)
        g = adj.setdefault((arc.net, arc.layer), {})
        g.setdefault(a, set()).add(b)
        g.setdefault(b, set()).add(a)

    for ch in problem.chains:
        g = adj.get((ch.net, ch.layer), {})
        for idx in range(len(ch.pads) - 1):
            p1, p2 = ch.pads[idx], ch.pads[idx + 1]
            k1, k2 = pt_k(p1), pt_k(p2)
            if (ch.net, k1, k2) in unrouted_set or (ch.net, k2, k1) in unrouted_set:
                continue
            # BFS connectivity check
            visited = {k1}
            queue = [k1]
            found = k1 == k2
            while queue and not found:
                cur = queue.pop()
                for nxt in g.get(cur, ()):
                    if nxt == k2:
                        found = True
                        break
                    if nxt not in visited:
                        visited.add(nxt)
                        queue.append(nxt)
            if not found:
                violations.append(
                    f"chain {ch.net} hop {idx} ({p1} -> {p2}) on {ch.layer} is disconnected"
                )

    return VerificationReport(
        ok=len(violations) == 0,
        violations=violations,
        routed_hops=routed_hops,
        total_hops=total_hops,
    )
