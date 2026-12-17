"""Generate Keyboard Layout Editor JSON from a keyboard spec."""

from absl import app, flags

from kbtb.keyboard import load_keyboard
from kbtb.kle import keyboard_to_kle_file

FLAGS = flags.FLAGS
flags.DEFINE_string("input", None, "Input keyboard spec path.", required=True)
flags.DEFINE_string("output", None, "Output JSON path.", required=True)


def main(argv):
    del argv
    with open(FLAGS.output, "w", encoding="utf-8") as output:
        output.write(keyboard_to_kle_file(load_keyboard(FLAGS.input)))


if __name__ == "__main__":
    app.run(main)
