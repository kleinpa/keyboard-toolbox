# keyboard-toolbox

Code-first parametric mechanical keyboard generator built on **Bazel 8 (`bzlmod`)**, **Protobuf `spec-json`**, **`sexpdata`** (pure-Python KiCad 8/9/10 `.kicad_pcb` generation), **`build123d`** (exact-arc 2D `.dxf` plates and 3D `.step` / `.stl` enclosures), **`keymap-drawer`** (`.svg` layout/keymap diagrams), and **`rules_kicad`** (`kicad-cli` fabrication exports).

## Generated Outputs (`build_keyboard`)

Given a `.spec.json` file emitted by a Python layout script, `build_keyboard(name = "my_kb", src = ":my_kb_spec")` produces:

* `my_kb.kicad_pcb` — Unrouted 2-layer KiCad 8/9/10 PCB with deterministic UUIDv5s, Edge.Cuts, mounting holes, ground zone, switch/diode/stabilizer matrix, and onboard MCU/USB circuitry (`PROMICRO`, `ATMEGA32U4`, `STM32F072`, `RP2040`, or `ATMEGA32U4_HUB2`).
* `my_kb_plate_top.dxf` & `my_kb_plate_bottom.dxf` — True-arc 2D DXF switch and bottom plates via `build123d`.
* `my_kb_plate_top.kicad_pcb` & `my_kb_plate_bottom.kicad_pcb` — FR4 PCB switch and bottom plates.
* `my_kb_plate_top.step`, `my_kb_case.step`, & `my_kb_case.stl` — Parametric 3D CAD plate and tray enclosure models with standoffs and USB cutout via `build123d`.
* `my_kb-info.json` — QMK data-driven `info.json` metadata with physical key positions and rotation centers.
* `my_kb-kle.json` — Keyboard Layout Editor JSON.
* `my_kb.svg` — Vector layout / keymap diagram rendered by `keymap-drawer`.

## Routing Workflow

Board-level trace routing is performed manually in KiCad on the generated `.kicad_pcb`, then fed into `@rules_kicad//tools:defs.bzl` (`kicad_gerbers`, `kicad_bom`, `kicad_drc_test`, `kicad_step`, `kicad_render`) for reproducible fabrication packages.

See [`docs/state_of_autorouting_2026.md`](docs/state_of_autorouting_2026.md) for an analysis of the 2026 deterministic PCB autorouting landscape for parametric ergonomic keyboards.
