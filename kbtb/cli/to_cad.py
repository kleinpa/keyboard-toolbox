"""Generate 2D plate DXFs and 3D STEP/STL CAD artifacts via build123d."""

import logging

from absl import app, flags, logging as absl_logging

from kbtb.cad import write_cad_artifact
from kbtb.keyboard import load_keyboard

FLAGS = flags.FLAGS
flags.DEFINE_string("input", "", "Input keyboard spec path (.json or .pb).")
flags.DEFINE_string("output", "", "Output CAD file path.")
flags.DEFINE_enum(
    "artifact",
    "plate_top_dxf",
    [
        "plate_top_dxf",
        "plate_bottom_dxf",
        "plate_top_step",
        "plate_bottom_step",
        "case_step",
        "case_stl",
    ],
    "CAD artifact to generate.",
)


def main(argv):
    del argv
    logging.getLogger("build123d").setLevel(logging.WARNING)
    logging.getLogger("ezdxf").setLevel(logging.WARNING)
    absl_logging.set_verbosity(absl_logging.WARNING)
    kb = load_keyboard(FLAGS.input)
    write_cad_artifact(kb, FLAGS.output, FLAGS.artifact)


if __name__ == "__main__":
    app.run(main)
