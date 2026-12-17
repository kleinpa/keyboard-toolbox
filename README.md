# keyboard-toolbox

Describe a keyboard in a few dozen lines of Python, and build everything needed to make it:
the PCB, plates, case, firmware metadata and layout diagrams. The builds are reproducible,
so a one-key change to a layout is a one-command change to the whole keyboard.

It is the toolbox behind [flitter](https://github.com/kleinpa/flitter).

## Example

A layout script fills in a [`Keyboard`](kbtb/keyboard.proto) and saves it. See
[`build_unisplit42.py`](examples/build_unisplit42.py) for a split board with an RP2040, and
[`build_60ansi.py`](examples/build_60ansi.py) for one that starts from a
[Keyboard Layout Editor](http://www.keyboard-layout-editor.com/) layout. Two macros build it:

```starlark
load("@keyboard_toolbox//kbtb:defs.bzl", "keyboard", "keyboard_layout")

keyboard_layout(name = "layout")  # runs layout.py

keyboard(
    name = "my_keyboard",
    layout = ":layout",
)
```

```sh
bazel build //:my_keyboard
```

| Output | |
| --- | --- |
| `my_keyboard.kicad_pcb` | Two-layer KiCad 10 board: switches, diodes, stabilizers, controller, USB-C, ground pour |
| `my_keyboard_plate_top.dxf`, `_plate_bottom.dxf` | Plates to laser cut, with true arcs |
| `my_keyboard_plate_top.kicad_pcb`, `_plate_bottom.kicad_pcb` | The same plates, to order as bare PCBs |
| `my_keyboard_case.step`, `_case.stl`, `_plate_top.step` | A printable tray case with standoffs and a USB opening |
| `my_keyboard-info.json` | QMK's keyboard definition, with matrix pins and layout |
| `my_keyboard.svg` | Layout diagram, or the keymap given as `keymap` |
| `my_keyboard-kle.json` | The layout for Keyboard Layout Editor |

Switches can be Cherry MX or Kailh Choc v1, and the controller an RP2040, STM32F072,
ATmega32U4 or a Pro Micro module.

## From board to order

Generated boards come with their key matrix and USB traces routed; the rest is finished by
hand in KiCad, or, for a layout that asks for it, by the experimental
[`mk4_router`](kbtb/mk4_router/README.md). Either way,
[rules_kicad](https://github.com/kleinpa/rules_kicad) turns the board into gerbers, a BOM and
a placement file, and checks it with KiCad's DRC. Footprints carry their LCSC part numbers,
so JLCPCB can assemble from those files as they are.

## Layout of the code

| | |
| --- | --- |
| `kbtb/keyboard.proto` | The keyboard spec that everything reads |
| `kbtb/layout.py`, `outline.py`, `kle.py` | Arranging keys and drawing the outline |
| `kbtb/matrix.py` | The key matrix, and which controller pins suit it |
| `kbtb/pcb.py` | The board, from `switches.py`, `controllers.py` and `parts.py` |
| `kbtb/kicad/` | Writing and reading KiCad files |
| `kbtb/blocks/` | Circuits drawn in KiCad and mounted whole, such as the RP2040 |
| `kbtb/plate.py`, `cad.py`, `qmk.py`, `keymap_svg.py` | The other outputs |
| `kbtb/mk4_router/` | Automatic routing |

## Development

Needs [Bazelisk](https://github.com/bazelbuild/bazelisk), KiCad 10, and rules_kicad checked
out beside this repository.

```sh
bazelisk test //...
uvx ruff check . && uvx ruff format --check .
```
