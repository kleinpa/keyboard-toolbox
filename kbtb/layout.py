"""Helpers to create and modify key arrangements."""

from math import atan, atan2, cos, degrees, radians, sin

import shapely
import shapely.affinity
import shapely.geometry

from kbtb.keyboard_pb2 import Keyboard, Pose, Position

# Key pitch (x, y) in mm for each switch family: MX/Alps use 19.05 mm units,
# Kailh Choc v1 (PG1350) uses the tighter 18 x 17 mm "Choc spacing".
SWITCH_UNITS = {
    Keyboard.SWITCH_CHERRY_MX: (19.05, 19.05),
    Keyboard.SWITCH_ALPS: (19.05, 19.05),
    Keyboard.SWITCH_KAILH_PG1350: (18.0, 17.0),
}


def switch_unit(switch) -> tuple[float, float]:
    """Return the (x, y) key pitch in mm for a Keyboard.SwitchCompatibility value."""
    return SWITCH_UNITS.get(switch, (19.05, 19.05))


def _unit_xy(keyboard_unit) -> tuple[float, float]:
    if isinstance(keyboard_unit, (tuple, list)):
        return float(keyboard_unit[0]), float(keyboard_unit[1])
    return float(keyboard_unit), float(keyboard_unit)


def pose(x, y, r=0):
    return shapely.geometry.multipoint.MultiPoint(
        [(x, y), (x + cos(radians(r + 90)), y + sin(radians(r + 90)))]
    )


def pose_to_xyr(p):
    g0, g1 = p.geoms[0], p.geoms[1]
    return (
        g0.x,
        g0.y,
        degrees(atan2(g1.y - g0.y, g1.x - g0.x)) - 90,
    )


def make_key(x, y, r=0, w=1, h=1):
    return Keyboard.Key(
        pose={"x": x, "y": y, "r": r},
        unit_width=w,
        unit_height=h,
    )


def rotate_keys(keys, angle):
    for key in keys:
        p = pose(key.pose.x, key.pose.y, key.pose.r)
        p = shapely.affinity.rotate(p, angle / 2, origin=(0, 0))
        x, y, r = pose_to_xyr(p)
        yield make_key(x, y, r, w=key.unit_width or 1, h=key.unit_height or 1)


def between(k1, k2):
    return Position(x=(k1.x + k2.x) / 2, y=(k1.y + k2.y) / 2)


def between_pose(k1, k2):
    return Pose(x=(k1.x + k2.x) / 2, y=(k1.y + k2.y) / 2, r=(k1.r + k2.r) / 2)


def holes_between_keys(keys, hole_map):
    for k1, k2 in hole_map:
        yield between(keys[k1].pose, keys[k2].pose)


def pose_closest_point(outline, point):
    ps = [
        outline.interpolate(x + outline.project(shapely.geometry.Point(point.x, point.y)))
        for x in [-0.1, 0, 0.1]
    ]
    return Pose(
        x=ps[1].x,
        y=ps[1].y,
        r=degrees(atan2(ps[2].y - ps[0].y, ps[2].x - ps[0].x)),
    )


def level_pose_on_outline(outline, x, near):
    """A level pose (r = 0) where the vertical line at `x` meets `outline` nearest `near`
    (a pose), e.g. a connector centred on a symmetric board's edge."""
    hits = outline.intersection(shapely.geometry.LineString([(x, near.y - 50), (x, near.y + 50)]))
    pts = list(getattr(hits, "geoms", [hits]))
    y = min((p.y for p in pts), key=lambda y: abs(y - near.y))
    return Pose(x=x, y=y, r=0.0)


def project_to_outline(outline, point, offset=0, flip=False):
    del flip
    outline = shapely.geometry.Polygon(outline).buffer(offset).exterior
    ps = [
        outline.interpolate(x + outline.project(shapely.geometry.Point(point.x, point.y)))
        for x in [-0.1, 0, 0.1]
    ]
    return Pose(
        x=ps[1].x,
        y=ps[1].y,
        r=180 + degrees(atan2(ps[2].y - ps[0].y, ps[2].x - ps[0].x)),
    )


def group_by_row(keys):
    """Split the keys into monotonically increasing sublists of x-position."""
    row = []
    last_x = None
    for key in keys:
        if last_x is not None and key.pose.x < last_x:
            yield row
            row = []
        last_x = key.pose.x
        row.append(key)
    if row:
        yield row


def generate_placeholders(keys, keyboard_unit=19.05):
    """Key footprints as rectangles; keyboard_unit is a pitch in mm or an (x, y) pitch pair."""
    unit_x, unit_y = _unit_xy(keyboard_unit)

    def placeholder(key):
        width = unit_x * key.unit_width
        height = unit_y * key.unit_height
        p = shapely.geometry.polygon.Polygon(
            [
                (width / 2, height / 2),
                (width / 2, -height / 2),
                (-width / 2, -height / 2),
                (-width / 2, height / 2),
            ]
        )
        x, y, r = key.pose.x, key.pose.y, key.pose.r
        return shapely.affinity.translate(shapely.affinity.rotate(p, r), x, y)

    return shapely.geometry.multipolygon.MultiPolygon([placeholder(key) for key in keys])


def mirror_keys(keys, middle_space=0, only_flip=False, keyboard_unit=19.05):
    keys = list(keys)
    x_min, y_min, _, _ = generate_placeholders(keys, keyboard_unit).bounds

    for row in group_by_row(keys):
        full_row = []
        for key in row:
            p = pose(key.pose.x, key.pose.y, key.pose.r)
            p = shapely.affinity.translate(
                p, xoff=-x_min + middle_space / 2, yoff=-y_min
            )
            p2 = shapely.affinity.scale(p, -1, 1, origin=(0, 0))
            full_row.insert(
                0, make_key(*pose_to_xyr(p2), w=key.unit_width or 1, h=key.unit_height or 1)
            )
            if not only_flip:
                full_row.append(
                    make_key(*pose_to_xyr(p), w=key.unit_width or 1, h=key.unit_height or 1)
                )

        yield from full_row


def grid(
    col,
    row=0,
    arc_radius=0,
    x_offset=0,
    y_offset=0,
    pitch=19.05,
    arc_base_row=0,
    arc_base_col=2,
    pitch_y=None,
):
    """Place a key on a column/row grid; pitch_y defaults to pitch (square units)."""
    if pitch_y is None:
        pitch_y = pitch
    if arc_radius == 0:
        return make_key(col * pitch + x_offset, row * pitch_y + y_offset)

    n = arc_base_col - col
    geom = pose(arc_base_col * pitch + x_offset, row * pitch_y + y_offset)
    about = shapely.affinity.translate(
        geom.geoms[0],
        yoff=-pitch_y / 2 - arc_radius - (row - arc_base_row) * pitch_y,
    )
    geom = shapely.affinity.rotate(
        geom,
        n * 2 * atan(pitch / 2 / arc_radius),
        use_radians=True,
        origin=about,
    )

    x, y, r = pose_to_xyr(geom)
    return make_key(x, y, r)


def shapely_round(shape, radius_convex, radius_concave, resolution=64):
    shape = shape.buffer(radius_concave, quad_segs=resolution)
    shape = shape.buffer(-radius_concave - radius_convex, quad_segs=resolution)
    shape = shape.buffer(radius_convex, quad_segs=resolution)
    return shape
