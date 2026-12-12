"""Generate switch mounting plate 2D Shapely geometries."""

import shapely
import shapely.affinity
import shapely.geometry
import shapely.ops

from kbtb.keyboard_pb2 import Keyboard
from kbtb.layout import shapely_round

cutout_geom_mx = shapely.geometry.polygon.Polygon(
    [
        (7, 7),
        (7, -7),
        (-7, -7),
        (-7, 7),
    ]
)
# Kailh Choc v1 (PG1350) plate cutout: 13.8 mm square
cutout_geom_choc = shapely.geometry.polygon.Polygon(
    [
        (6.9, 6.9),
        (6.9, -6.9),
        (-6.9, -6.9),
        (-6.9, 6.9),
    ]
)
cutout_geom_mx_alps = shapely.geometry.polygon.Polygon(
    [
        (7, -7),
        (7, -6.4),
        (7.8, -6.4),
        (7.8, 6.4),
        (7, 6.4),
        (7, 7),
        (-7, 7),
        (-7, 6.4),
        (-7.8, 6.4),
        (-7.8, -6.4),
        (-7, -6.4),
        (-7, -7),
    ]
)
cutout_geom_mx_wings = shapely.geometry.polygon.Polygon(
    [
        (7, -7),
        (7, -6),
        (7.8, -6),
        (7.8, -2.9),
        (7, -2.9),
        (7, 2.9),
        (7.8, 2.9),
        (7.8, 6),
        (7, 6),
        (7, 7),
        (-7, 7),
        (-7, 6),
        (-7.8, 6),
        (-7.8, 2.9),
        (-7, 2.9),
        (-7, -2.9),
        (-7.8, -2.9),
        (-7.8, -6),
        (-7, -6),
        (-7, -7),
    ]
)
cutout_geom_alps = shapely.geometry.polygon.Polygon(
    [
        (7.8, -6.4),
        (7.8, 6.4),
        (-7.8, 6.4),
        (-7.8, -6.4),
    ]
)

# Standard Cherry MX stabilizer wire half-spacings in mm by key unit width
STABILIZER_OFFSETS_MM = {
    0: None,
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
    eligible = [x for x in STABILIZER_OFFSETS_MM.keys() if x <= length + 1e-6]
    if not eligible:
        return None
    return STABILIZER_OFFSETS_MM[max(eligible)]


def generate_hole_shape(center, diameter):
    return center.buffer(diameter / 2)


def cherry_stabilizer(length):
    s = stabilizer_offset_mm(length)
    if not s:
        return None

    return shapely.geometry.polygon.Polygon(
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


def switch_cutout_size(switch) -> float:
    """Square plate cutout edge length in mm for a Keyboard.SwitchCompatibility value."""
    return 13.8 if switch == Keyboard.SWITCH_KAILH_PG1350 else 14.0


def generate_cherry_cutout(key, corner_radius=0.3, resolution=16, shift=0, switch=None):
    x, y, r = key.pose.x, key.pose.y, key.pose.r
    choc = switch == Keyboard.SWITCH_KAILH_PG1350
    shape = cutout_geom_choc if choc else cutout_geom_mx

    if key.HasField("stabilizer") and not choc:
        stab_geom = cherry_stabilizer(key.stabilizer.size)
        if stab_geom:
            shape = shape.union(
                shapely.affinity.rotate(stab_geom, key.stabilizer.r, (0, 0))
            )

    shape = shapely.affinity.rotate(shape, r, (0, 0))
    shape = shapely.affinity.translate(shape, x, y)

    return shapely_round(
        shape, corner_radius, corner_radius, resolution=resolution
    ).buffer(shift, quad_segs=resolution)


def generate_plate(kb, padding=0, mounting_holes=False, cutouts=True):
    del padding
    features = []

    cutout_padding = (
        kb.case_info.cutout_padding
        if kb.HasField("case_info") and kb.case_info.cutout_padding > 0
        else 0.05
    )

    if cutouts:
        for key in kb.keys:
            features.append(generate_cherry_cutout(key, shift=cutout_padding, switch=kb.switch))

    if mounting_holes and kb.hole_diameter > 0:
        for h in kb.hole_positions:
            center = shapely.geometry.Point(h.x, h.y)
            features.append(generate_hole_shape(center, kb.hole_diameter))

    outline = shapely.geometry.polygon.Polygon((o.x, o.y) for o in kb.outline_polygon)
    if features:
        outline = outline.difference(shapely.ops.unary_union(features))
    return outline
