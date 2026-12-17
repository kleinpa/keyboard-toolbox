"""Generate switch mounting plate 2D Shapely geometries."""

import shapely
import shapely.affinity
import shapely.geometry
import shapely.ops

from kbtb.keyboard_pb2 import Keyboard
from kbtb.layout import shapely_round

DEFAULT_CUTOUT_PADDING = 0.05  # mm, opens each cutout up for the laser or mill

# Standard Cherry MX stabilizer wire half-spacings in mm by key unit width
STABILIZER_OFFSETS_MM = {
    2.0: 11.938,
    2.25: 11.938,
    2.75: 11.938,
    3.0: 19.05,
    4.0: 28.575,
    4.5: 34.671,
    5.5: 42.8625,
    6.0: 47.625,
    6.25: 50.0,
    6.5: 52.3875,
    7.0: 57.15,
    8.0: 66.675,
}


def stabilizer_offset_mm(length: float) -> float | None:
    """How far each stabilizer stem sits from the centre of a key `length` units long (the
    longest standard size it covers), or None for a key too short to have them."""
    eligible = [x for x in STABILIZER_OFFSETS_MM if x <= length + 1e-6]
    if not eligible:
        return None
    return STABILIZER_OFFSETS_MM[max(eligible)]


def cherry_stabilizer(length: float) -> shapely.geometry.Polygon | None:
    """The plate cutout for a Cherry stabilizer, switch cutout aside."""
    s = stabilizer_offset_mm(length)
    if not s:
        return None

    return shapely.geometry.Polygon(
        [
            (s - 3.375, 2.3),
            (s - 3.375, 5.53),
            (s + 3.375, 5.53),
            (s + 3.375, 2.3),
            (s + 4.2, 2.3),
            (s + 4.2, -0.5),
            (s + 3.375, -0.5),
            (s + 3.375, -6.77),
            (s + 1.65, -6.77),
            (s + 1.65, -7.97),
            (s - 1.65, -7.97),
            (s - 1.65, -6.77),
            (s - 3.375, -6.77),
            (s - 3.375, -2.3),
            (-s + 3.375, -2.3),
            (-s + 3.375, -6.77),
            (-s + 1.65, -6.77),
            (-s + 1.65, -7.97),
            (-s - 1.65, -7.97),
            (-s - 1.65, -6.77),
            (-s - 3.375, -6.77),
            (-s - 3.375, -0.5),
            (-s - 4.2, -0.5),
            (-s - 4.2, 2.3),
            (-s - 3.375, 2.3),
            (-s - 3.375, 5.53),
            (-s + 3.375, 5.53),
            (-s + 3.375, 2.3),
        ]
    )


def switch_cutout_size(switch: int) -> float:
    """Square plate cutout edge length in mm for a Keyboard.SwitchCompatibility value."""
    return 13.8 if switch == Keyboard.SWITCH_KAILH_PG1350 else 14.0


def cutout_padding(kb: Keyboard) -> float:
    return kb.case_info.cutout_padding if kb.case_info.cutout_padding > 0 else DEFAULT_CUTOUT_PADDING


def has_plate_stabilizer(key: Keyboard.Key, switch: int) -> bool:
    """Whether the plate is cut for a stabilizer at `key` (there are none for Choc)."""
    return key.HasField("stabilizer") and switch != Keyboard.SWITCH_KAILH_PG1350


def switch_cutout(
    key: Keyboard.Key, switch: int, padding: float = 0.0, corner_radius: float = 0.3, resolution: int = 16
) -> shapely.geometry.Polygon:
    """The plate cutout for `key`'s switch and stabilizer, grown by `padding`."""
    half = switch_cutout_size(switch) / 2
    shape = shapely.geometry.Polygon([(half, half), (half, -half), (-half, -half), (-half, half)])
    if has_plate_stabilizer(key, switch):
        stabilizer = cherry_stabilizer(key.stabilizer.size)
        if stabilizer:
            shape = shape.union(shapely.affinity.rotate(stabilizer, key.stabilizer.r, (0, 0)))

    shape = shapely.affinity.rotate(shape, key.pose.r, (0, 0))
    shape = shapely.affinity.translate(shape, key.pose.x, key.pose.y)
    return shapely_round(shape, corner_radius, corner_radius, resolution=resolution).buffer(
        padding, quad_segs=resolution
    )


def generate_plate(kb: Keyboard, mounting_holes: bool = False, cutouts: bool = True) -> shapely.geometry.Polygon:
    """A plate in `kb`'s outline, with switch `cutouts`, `mounting_holes`, or both."""
    features = []
    if cutouts:
        features += [switch_cutout(key, kb.switch, cutout_padding(kb)) for key in kb.keys]
    if mounting_holes and kb.hole_diameter > 0:
        features += [shapely.geometry.Point(h.x, h.y).buffer(kb.hole_diameter / 2) for h in kb.hole_positions]
    outline = shapely.geometry.Polygon([(p.x, p.y) for p in kb.outline_polygon])
    return outline.difference(shapely.ops.unary_union(features)) if features else outline
