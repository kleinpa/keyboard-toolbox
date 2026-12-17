"""unisplit42: a 42-key unibody split on Cherry MX switches, with an RP2040."""

from absl import app, flags

from kbtb.keyboard import save_keyboard
from kbtb.keyboard_pb2 import Keyboard
from kbtb.layout import (
    between_pose,
    grid,
    holes_between_keys,
    mirror_keys,
    pose_closest_point,
    project_to_outline,
    rotate_keys,
)
from kbtb.matrix import optimize_matrix_pins
from kbtb.outline import generate_outline_tight

FLAGS = flags.FLAGS
flags.DEFINE_string("output", None, "Output path.")


def main(argv):
    del argv
    kb = Keyboard(
        name="unisplit42",
        info_text="unisplit42\npeterklein.dev",
        controller=Keyboard.CONTROLLER_RP2040,
        switch=Keyboard.SWITCH_CHERRY_MX,
        hole_diameter=2.4,
    )

    pitch = 19.05
    column_offsets = [-1.6, 0.0, 8.0, 3.6, -7.68, -10.08]

    keys = [
        *(grid(x, 3, y_offset=column_offsets[x]) for x in range(6)),
        *(grid(x, 2, y_offset=column_offsets[x]) for x in range(6)),
        *(grid(x, 1, y_offset=column_offsets[x]) for x in range(6)),
        *(
            grid(
                x,
                arc_radius=90,
                x_offset=-0.65 * pitch,
                y_offset=column_offsets[0] + 1,
            )
            for x in range(3)
        ),
    ]

    for key in mirror_keys(rotate_keys(keys, angle=51)):
        kb.keys.append(key)

    for hole in holes_between_keys(
        kb.keys,
        (
            (1, 12),
            (12, 25),
            (5, 16),
            (29, 38),
            (30, 39),
            (6, 19),
            (10, 23),
            (23, 34),
        ),
    ):
        kb.hole_positions.append(hole)

    outline = generate_outline_tight(
        kb,
        outline_concave=80,
        outline_convex=1.5,
    )

    kb.connector_pose.CopyFrom(pose_closest_point(outline, between_pose(kb.keys[5].pose, kb.keys[6].pose)))
    kb.controller_pose.CopyFrom(between_pose(kb.keys[17].pose, kb.keys[18].pose))

    # A 4x12 matrix; optimize_matrix_pins then picks the controller pins behind it.
    for i, key in enumerate(kb.keys):
        key.controller_pin_low = i // 12
        key.controller_pin_high = 4 + (i % 12) + (3 if i // 12 == 3 else 0)

    for x, y in outline.coords:
        kb.outline_polygon.add(x=x, y=y)

    optimize_matrix_pins(kb)

    kb.info_pose.CopyFrom(
        project_to_outline(
            outline,
            between_pose(kb.keys[25].pose, kb.keys[36].pose),
            offset=-4,
        )
    )

    kb.qmk.layout = "split_3x6_3"
    kb.qmk.layout_sequence[:] = list(range(42))

    save_keyboard(kb, FLAGS.output, format="json")


if __name__ == "__main__":
    app.run(main)
