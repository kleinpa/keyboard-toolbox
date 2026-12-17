"""`RoutingProblem` to and from JSON, so a real board's routing can be replayed without KiCad.

Every IR type is a dataclass or NamedTuple of plain values; Shapely geometry goes as WKT.
"""

from __future__ import annotations

import dataclasses
import json
from typing import Any

import shapely.geometry.base
import shapely.wkt

from kbtb.mk4_router.autorouter import ir

_TYPES = {
    t.__name__: t
    for t in (
        ir.Obstacle,
        ir.Chain,
        ir.Port,
        ir.NetEnd,
        ir.Ribbon,
        ir.Trunks,
        ir.FaninStyle,
        ir.StubStyle,
        ir.Fanin,
        ir.Connect,
        ir.Stitch,
        ir.RoutingProblem,
    )
}


def _enc(v: Any) -> Any:
    if isinstance(v, shapely.geometry.base.BaseGeometry):
        return {"_wkt": v.wkt}
    if dataclasses.is_dataclass(v) and not isinstance(v, type):
        return {"_t": type(v).__name__, **{f.name: _enc(getattr(v, f.name)) for f in dataclasses.fields(v)}}
    if isinstance(v, tuple) and hasattr(v, "_fields"):
        return {"_t": type(v).__name__, **{k: _enc(getattr(v, k)) for k in v._fields}}
    if isinstance(v, (list, tuple)):
        return [_enc(x) for x in v]
    if isinstance(v, dict):
        return {k: _enc(x) for k, x in v.items()}
    return v


def _dec(v: Any) -> Any:
    if isinstance(v, dict):
        if "_wkt" in v:
            return shapely.wkt.loads(v["_wkt"])
        if "_t" in v:
            return _TYPES[v["_t"]](**{k: _dec(x) for k, x in v.items() if k != "_t"})
        return {k: _dec(x) for k, x in v.items()}
    if isinstance(v, list):
        items = [_dec(x) for x in v]
        # Points, headings, radii and bounds are tuples; lists of things stay lists.
        return tuple(items) if items and all(isinstance(x, (int, float)) for x in items) else items
    return v


def dumps(problem: ir.RoutingProblem) -> str:
    return json.dumps(_enc(problem))


def loads(text: str) -> ir.RoutingProblem:
    return _dec(json.loads(text))
