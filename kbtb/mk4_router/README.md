# mk4_router

An experimental, deterministic router for keyboard PCBs, grown around one board:
[flitter](https://github.com/kleinpa/flitter) mk4. It routes that board end to end with no
hand edits, and gives every other generated board its matrix and USB traces. Expect tuned
constants and special cases here that the rest of the toolbox does not have.

## How it is called

| From | Uses |
| --- | --- |
| `kbtb/pcb.py` | `board.route_keyboard(...)`: the placed board in, the same board with copper out |
| `Keyboard.routing` | `routing.proto`: the ordered list of passes a layout asks for |
| A layout script that uses ribbons | `ribbons.ribbon_ends(kb)`, as `optimize_matrix_pins`'s `column_anchors` |

Those are the only ways in. Leave `routing` unset for the default passes (USB, then the
matrix); set it with no passes to route a board by hand in KiCad.

## Passes

They run in order, each around the copper of those before it.

| Pass | Lays |
| --- | --- |
| `connect` | Nets that span two blocks, such as USB data from connector to controller |
| `ribbon` | Parallel column traces beneath a row of keys, each joining at its key |
| `trunks` | Each matrix net from key to key |
| `fanin` | Each matrix net on into its controller pin |
| `stitch` | Ground vias: into cut-off pockets of the pour, along the edge, beside chosen nets |

A trace that cannot be laid is reported as a warning and left out, so run DRC on the result.

## Files

- `routing.proto`, `passes.py`: the passes, and the defaults.
- `ribbons.py`: a ribbon's channel, worked out from the keys above it.
- `board.py`: the adapter, from a placed keyboard to a routing problem and back to copper.
- `autorouter/`: the geometry. It knows nothing of keyboards or KiCad; start at `ir.py`.
- `docs/state_of_autorouting_2026.md`: the survey that led to writing this.
