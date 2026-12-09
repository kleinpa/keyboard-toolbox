"""Generate layout/keymap SVG diagrams via keymap-drawer."""

from absl import app, flags

from kbtb.keyboard import load_keyboard
from kbtb.keymap_svg import keyboard_to_keymap_svg

FLAGS = flags.FLAGS
flags.DEFINE_string("input", "", "Input keyboard spec path.")
flags.DEFINE_string("output", "", "Output SVG path.")
flags.DEFINE_string("keymap", "", "Optional keymap-drawer YAML path.")
flags.DEFINE_enum("format", "svg", ["svg"], "Type of output to generate.")


def main(argv):
    del argv
    kb = load_keyboard(FLAGS.input)
    keymap_text = None
    if FLAGS.keymap:
        with open(FLAGS.keymap, "r", encoding="utf-8") as kf:
            keymap_text = kf.read()

    if FLAGS.format == "svg":
        svg_text = keyboard_to_keymap_svg(kb, keymap_yaml_text=keymap_text)
        with open(FLAGS.output, "w", encoding="utf-8") as output:
            output.write(svg_text)
    else:
        raise ValueError("unknown --format value")


if __name__ == "__main__":
    app.run(main)
