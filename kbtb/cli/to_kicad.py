"""Generate a keyboard's PCB, or its plates as bare PCBs."""

from absl import app, flags

from kbtb.keyboard import load_keyboard
from kbtb.kicad import polygon_to_kicad_file
from kbtb.pcb import generate_kicad_pcb_file
from kbtb.plate import generate_plate

FORMATS = {
    "main_pcb": generate_kicad_pcb_file,
    "plate_top_pcb": lambda kb: polygon_to_kicad_file(generate_plate(kb, mounting_holes=False, cutouts=True)),
    "plate_bottom_pcb": lambda kb: polygon_to_kicad_file(generate_plate(kb, mounting_holes=True, cutouts=False)),
}

FLAGS = flags.FLAGS
flags.DEFINE_string("input", None, "Input keyboard spec path.", required=True)
flags.DEFINE_string("output", None, "Output .kicad_pcb path.", required=True)
flags.DEFINE_enum("format", "main_pcb", list(FORMATS), "Type of board to generate.")


def main(argv):
    del argv
    board = FORMATS[FLAGS.format](load_keyboard(FLAGS.input))
    with open(FLAGS.output, "wb") as output:
        output.write(board)


if __name__ == "__main__":
    app.run(main)
