"""`Stitch`: vias tying a two-layer pour together, placed where they fit.

The pour is estimated as the fill will lay it (see `Stitch`), each layer's in separate
pieces where copper walls it off. A piece is grounded if it touches the pour net's own
copper; a via (or a through-hole pad of the net) grounds whatever pieces it lands in on
both layers. Vias go, in this order:
  * fences: every so often along the board edge, and either side of some nets' copper,
    each slid along its line to the nearest spot with room, or left out;
  * rescues: one into each pocket still not grounded, where it also lands in grounded
    pour on the other layer, as far from the pocket's walls as it can be.
"""

from __future__ import annotations

from typing import Any

import shapely.geometry
import shapely.ops
import shapely.prepared
from shapely.geometry import Point

from kbtb.mk4_router.autorouter.ir import Obstacle, RoutedVia, RoutingResult, Stitch


def _parts(g: Any) -> list[Any]:
    if g.is_empty:
        return []
    return [p for p in getattr(g, "geoms", [g]) if not p.is_empty]


def _rings(g: Any) -> list[Any]:
    """The outer boundaries of `g`'s polygons, as lines."""
    return [shapely.geometry.LineString(p.exterior.coords) for p in _parts(g) if p.geom_type == "Polygon"]


class _Pour:
    """The estimated pour, its pieces, which of them are grounded, and where a via fits."""

    def __init__(self, st: Stitch, outline: Any, obstacles: list[Obstacle]):
        self.st = st
        r = st.via_size / 2
        self.pieces: list[tuple[str, Any]] = []  # (layer, polygon)
        self.fits: dict[str, Any] = {}  # layer -> where a via's centre may go
        own_by_layer: dict[str, list[Any]] = {}
        for L in st.layers:
            foreign = [
                o.geom.buffer(st.clearance)
                for o in obstacles
                if o.layer == L and o.net != st.net and o.obstacle_class != "switch_body"
            ]
            pour = outline.buffer(-st.edge_clearance).difference(shapely.ops.unary_union(foreign))
            h = st.min_thickness / 2
            pour = pour.buffer(-h).buffer(h)
            self.pieces += [(L, p) for p in _parts(pour)]
            # a via keeps the pour's clearance from other nets, and a pad's from its own
            # net's pads and drills, so it sits clear of their thermal reliefs too
            own = [
                o.geom.buffer(r + 0.5)
                for o in obstacles
                if o.layer == L and o.net == st.net and o.obstacle_class in ("pad", "hole")
            ]
            self.fits[L] = pour.buffer(-r).difference(shapely.ops.unary_union(own))
            own_by_layer[L] = [o.geom for o in obstacles if o.layer == L and o.net == st.net]
        self._prep = [shapely.prepared.prep(p) for _, p in self.pieces]
        self._fit_prep = {L: shapely.prepared.prep(g) for L, g in self.fits.items()}
        self.root = list(range(len(self.pieces)))
        self.grounded: set[int] = set()
        for i, (L, p) in enumerate(self.pieces):
            if any(self._prep[i].intersects(g) for g in own_by_layer[L]):
                self.grounded.add(i)
        # the net's own through-hole pads and vias tie the layers' pieces together
        for o in obstacles:
            if o.net == st.net and o.obstacle_class == "hole" and o.layer == st.layers[0]:
                self._tie([i for i, (L, _) in enumerate(self.pieces) if self._prep[i].intersects(o.geom)])
        self.vias: list[Point] = []

    def _find(self, i: int) -> int:
        while self.root[i] != i:
            self.root[i] = self.root[self.root[i]]
            i = self.root[i]
        return i

    def _tie(self, ids: list[int]) -> None:
        if not ids:
            return
        roots = {self._find(i) for i in ids}
        top = min(roots)
        g = any(r in self.grounded for r in roots)
        for r in roots:
            self.root[r] = top
        if g:
            self.grounded.add(top)

    def is_grounded(self, i: int) -> bool:
        return self._find(i) in self.grounded

    def piece_at(self, layer: str, q: Point) -> int | None:
        for i, (L, _) in enumerate(self.pieces):
            if L == layer and self._prep[i].contains(q):
                return i
        return None

    def fits_at(self, q: Point) -> bool:
        """A via fits at `q` on every layer, clear of the vias placed so far, and lands in
        grounded pour on at least one layer."""
        if not all(self._fit_prep[L].contains(q) for L in self.st.layers):
            return False
        if any(v.distance(q) < self.st.via_size + 0.6 for v in self.vias):
            return False
        ids = [self.piece_at(L, q) for L in self.st.layers]
        return any(i is not None and self.is_grounded(i) for i in ids)

    def place(self, q: Point) -> None:
        self.vias.append(q)
        self._tie([i for i in (self.piece_at(L, q) for L in self.st.layers) if i is not None])


def _fence(pour: _Pour, line: Any, pitch: float, avoid: list[Point] = [], reach: float = 0.0) -> None:
    """Vias about every `pitch` along `line`, each slid up to a third of `pitch` either way
    to the nearest spot with room (and not within `reach` of any of `avoid`), or left out."""
    n = max(1, round(line.length / pitch))
    step = line.length / n
    slide = [0.0] + [s * k * 0.2 for k in range(1, int(pitch / 3 / 0.2) + 1) for s in (1, -1)]
    mine: list[Point] = []
    for k in range(n):
        for d in slide:
            q = line.interpolate(((k + 0.5) * step + d) % line.length)
            if any(p.distance(q) < reach for p in avoid) or any(v.distance(q) < pitch / 2 for v in mine):
                continue
            if pour.fits_at(q):
                pour.place(q)
                mine.append(q)
                break


def _free_ends(res: RoutingResult, nets: list[str]) -> list[Point]:
    """Where `nets`' copper in `res` runs into something else (a pad, a block's copper)."""
    seen: dict[tuple[float, float], int] = {}
    for p in [*res.segments, *res.arcs]:
        if p.net in nets:
            for e in (p.start, p.end):
                k = (round(e[0], 3), round(e[1], 3))
                seen[k] = seen.get(k, 0) + 1
    return [Point(k) for k, c in seen.items() if c == 1]


def route_stitch(st: Stitch, outline: Any, obstacles: list[Obstacle], done: RoutingResult) -> RoutingResult:
    pour = _Pour(st, outline, obstacles)
    r = st.via_size / 2
    res = RoutingResult()

    if st.fence_pitch > 0 and st.fence_nets:
        laid = [o.geom for o in done.copper if o.net in st.fence_nets]
        if laid:
            # beside the copper, not round its ends: those run into the blocks it joins
            off = st.clearance + r + 0.1
            ends = _free_ends(done, st.fence_nets)
            for ring in _rings(shapely.ops.unary_union(laid).buffer(off)):
                _fence(pour, ring, st.fence_pitch, ends, off + 2.0)
    if st.edge_pitch > 0:
        for ring in _rings(outline.buffer(-(st.edge_clearance + r + 0.3))):
            _fence(pour, ring, st.edge_pitch)

    order = sorted(range(len(pour.pieces)), key=lambda i: -pour.pieces[i][1].area)
    for i in order:
        L, piece = pour.pieces[i]
        if piece.area < st.min_pocket or pour.is_grounded(i):
            continue
        room = piece.intersection(pour.fits[L])
        for M in st.layers:
            if M != L:
                ground_M = shapely.ops.unary_union(
                    [p for j, (K, p) in enumerate(pour.pieces) if K == M and pour.is_grounded(j)]
                )
                room = room.intersection(pour.fits[M]).intersection(ground_M)
        room = room.difference(shapely.ops.unary_union([v.buffer(2.0) for v in pour.vias]))
        polys = [p for p in _parts(room) if p.geom_type == "Polygon"]
        if not polys:
            c = piece.representative_point()
            res.problems.append(
                f"stitch: a {piece.area:.0f} mm² pocket of {L} pour near ({c.x:.1f}, {c.y:.1f}) has no room for a via"
            )
            continue
        best = max(polys, key=lambda p: p.area)
        pour.place(shapely.ops.polylabel(best, tolerance=0.05))

    for q in pour.vias:
        res.vias.append(RoutedVia(st.net, (round(q.x, 4), round(q.y, 4)), st.via_size, st.via_drill))
        disc = q.buffer(r, quad_segs=6)
        for L in st.layers:
            res.copper.append(Obstacle(L, st.net, disc, "hole", disc.bounds))
    return res
