"""Generate a layout or keymap diagram from a keyboard spec, via keymap-drawer."""

from absl import app, flags

from kbtb.keyboard import load_keyboard
from kbtb.keymap_svg import keyboard_to_keymap_svg

FLAGS = flags.FLAGS
flags.DEFINE_string("input", None, "Input keyboard spec path.", required=True)
flags.DEFINE_string("output", None, "Output SVG path.", required=True)
flags.DEFINE_string("keymap", None, "Optional keymap-drawer YAML path.")


def main(argv):
    del argv
    keymap = None
    if FLAGS.keymap:
        with open(FLAGS.keymap, encoding="utf-8") as f:
            keymap = f.read()
    with open(FLAGS.output, "w", encoding="utf-8") as output:
        output.write(keyboard_to_keymap_svg(load_keyboard(FLAGS.input), keymap_yaml_text=keymap))


if __name__ == "__main__":
    app.run(main)
