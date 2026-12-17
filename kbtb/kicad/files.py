"""Finding and loading KiCad footprint and block files from Bazel runfiles.

A footprint is named `<library>:<name>` and a block by its path, both runfiles paths that
start with the apparent name of the repository holding them, as keyboard_toolbox's
MODULE.bazel names it: `com_gitlab_kicad_libraries_kicad_footprints/Resistor_SMD.pretty`,
`keyboard_toolbox/kbtb/blocks/rp2040.kicad_pcb`. The runfiles repository mapping turns
those into files whether keyboard_toolbox is the main module or a dependency; the target
that loads them must have them in its `data`.
"""

from __future__ import annotations

import copy
import functools
import os
from typing import Any

import sexpdata
from runfiles import Runfiles

from kbtb.kicad.sexp import sym_str


@functools.cache
def _runfiles() -> Runfiles:
    r = Runfiles.Create()
    if r is None:
        raise RuntimeError("no Bazel runfiles found: run under Bazel, or set RUNFILES_DIR")
    return r


def runfile(path: str) -> str:
    """The file at runfiles `path` (apparent repository name first)."""
    r = _runfiles()
    # Map names as this file's repository (keyboard_toolbox) sees them.
    found = r.Rlocation(path, r.CurrentRepository())
    if not found or not os.path.exists(found):
        raise FileNotFoundError(f"no runfile {path!r}: is its target in the binary's data?")
    return found


@functools.cache
def _parse(path: str) -> list[Any]:
    with open(path, encoding="utf-8", errors="replace") as f:
        return sexpdata.loads(f.read())


def _footprint_path(ref: str) -> str:
    library, name = ref.split(":", 1)
    return runfile(f"{library}/{name}.kicad_mod")


def load_footprint(ref: str) -> list[Any]:
    """A fresh copy of footprint `ref`'s S-expression (`<library>:<name>`)."""
    return copy.deepcopy(_parse(_footprint_path(ref)))


def load_block(path: str) -> list[Any]:
    """A fresh copy of the block board at runfiles `path`."""
    return copy.deepcopy(_parse(runfile(path)))


@functools.cache
def footprint_pad_positions(ref: str) -> dict[str, tuple[float, float]]:
    """Footprint `ref`'s pads, by number, at their local (x, y) (the first pad of each number)."""
    pads: dict[str, tuple[float, float]] = {}
    for item in _parse(_footprint_path(ref))[1:]:
        if isinstance(item, list) and len(item) >= 2 and sym_str(item[0]) == "pad":
            pnum = sym_str(item[1])
            if pnum in pads:
                continue
            for child in item[2:]:
                if isinstance(child, list) and len(child) >= 3 and sym_str(child[0]) == "at":
                    pads[pnum] = (float(sym_str(child[1])), float(sym_str(child[2])))
                    break
    return pads
