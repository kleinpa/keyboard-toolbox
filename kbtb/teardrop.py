"""Teardrops: copper flaring a trace into the round pad it leaves."""

from math import hypot

Point = tuple[float, float]


def make_teardrop_poly(
    pad_xy: Point,
    exit_dir: Point,
    pad_radius: float = 1.1,
    trace_width: float = 0.55,
) -> list[Point]:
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
