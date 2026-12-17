"""End-to-end tests: the boards, plates, cases and metadata generated for real specs."""

import json
import os
import unittest
import zipfile

import sexpdata
import shapely.geometry

from kbtb.keyboard import load_keyboard
from kbtb.kicad.read import footprint_pads
from kbtb.kicad.sexp import sym_str
from kbtb.matrix import controller_matrix_pads, optimize_matrix_pins
from kbtb.pcb import generate_kicad_pcb_file


class KeyboardToolboxArtifactsTest(unittest.TestCase):
    def test_outline_near_duplicate_vertices_make_no_zero_length_edges(self):
        from kbtb.kicad import Board

        # A vertex repeated a hair off (as unions can leave) would be written as a
        # zero-length edge at the file's precision, which KiCad rejects.
        outline = [(0, 0), (40, 0), (40, 30), (40 + 1e-7, 30 + 1e-7), (0, 30)]
        text = Board(outline, [], [], fill_name=None).to_bytes().decode("utf-8")
        edges = [it for it in sexpdata.loads(text)[1:] if isinstance(it, list) and it and str(it[0]) == "gr_line"]
        ends = [tuple(tuple(f[1:3]) for f in e if isinstance(f, list) and str(f[0]) in ("start", "end")) for e in edges]
        self.assertEqual(len(ends), 4)
        self.assertTrue(all(a != b for a, b in ends))

    def test_bare_boards_are_poured_on_both_sides(self):
        from kbtb.kicad import polygon_to_kicad_file

        tree = sexpdata.loads(polygon_to_kicad_file(shapely.geometry.box(0, 0, 40, 30)).decode("utf-8"))
        zones = [it for it in tree[1:] if isinstance(it, list) and it and str(it[0]) == "zone"]
        self.assertEqual(len(zones), 1)
        self.assertIn(["F.Cu", "B.Cu"], [f[1:] for f in zones[0][1:] if str(f[0]) == "layers"])

    def _rloc(self, relpath: str) -> str:
        srcdir = os.environ.get("TEST_SRCDIR", "")
        workspace = os.environ.get("TEST_WORKSPACE", "_main")
        candidate = os.path.join(srcdir, workspace, relpath)
        if os.path.exists(candidate):
            return candidate
        return relpath

    def test_pcb_is_deterministic_and_routed(self):
        spec_path = self._rloc("kbtb/tests/all_rp2040.spec.json")
        with open(spec_path, encoding="utf-8") as f:
            raw_json = json.load(f)
        self.assertEqual(raw_json["controller"], "CONTROLLER_RP2040")

        kb = load_keyboard(spec_path)
        pcb_bytes_1 = generate_kicad_pcb_file(kb)
        pcb_bytes_2 = generate_kicad_pcb_file(kb)
        self.assertEqual(pcb_bytes_1, pcb_bytes_2)

        tree = sexpdata.loads(pcb_bytes_1.decode("utf-8"))
        self.assertEqual(tree[0].value(), "kicad_pcb")
        text = pcb_bytes_1.decode("utf-8")
        self.assertIn('"RP2040"', text)
        self.assertIn('"W25Q16JVUXIQ"', text)
        self.assertIn('"LCSC"', text)

        tracks = [n for n in tree[1:] if isinstance(n, list) and n and str(n[0]) in ("segment", "arc")]
        zones = [n for n in tree[1:] if isinstance(n, list) and n and str(n[0]) == "zone"]
        vias = [n for n in tree[1:] if isinstance(n, list) and n and str(n[0]) == "via"]
        fcu_tracks = [
            s
            for s in tracks
            if any(isinstance(c, list) and len(c) >= 2 and str(c[0]) == "layer" and str(c[1]) == "F.Cu" for c in s[1:])
        ]
        bcu_tracks = [
            s
            for s in tracks
            if any(isinstance(c, list) and len(c) >= 2 and str(c[0]) == "layer" and str(c[1]) == "B.Cu" for c in s[1:])
        ]
        self.assertGreaterEqual(len(tracks), 90)
        self.assertGreaterEqual(len(zones), 20)  # the ground pour, and teardrops
        self.assertGreaterEqual(len(fcu_tracks), 8)
        self.assertGreaterEqual(len(bcu_tracks), 80)
        self.assertGreaterEqual(len(vias), 12)  # RP2040 block: 4 EP + 2 DVDD hop + ground stitching

    def test_controller_pins_are_the_boards_own_pads(self):
        # The pin planner reads controller pins from the placed parts, so each must be a
        # pad on its net in the board generated from the same spec.
        for variant in ("atmega32u4_mx", "stm32f072_mx", "promicro_mx", "rp2040"):
            kb = load_keyboard(self._rloc(f"kbtb/tests/all_{variant}.spec.json"))
            board = sexpdata.loads(generate_kicad_pcb_file(kb).decode("utf-8"))
            pads: dict[str, list[tuple[float, float]]] = {}
            for node in board[1:]:
                if isinstance(node, list) and node and sym_str(node[0]) == "footprint":
                    for pad in footprint_pads(node, lambda net: str(net[1])):
                        pads.setdefault(pad.net.rsplit("/", 1)[-1], []).append(pad.xy)
            pins = {gpio: pad.xy for gpio, pad in controller_matrix_pads(kb).items()}
            self.assertGreaterEqual(len(pins), 18, variant)
            for gpio, (x, y) in pins.items():
                near = min(((px - x) ** 2 + (py - y) ** 2) ** 0.5 for px, py in pads[f"matrix-{gpio}"])
                self.assertLess(near, 1e-5, f"{variant}: matrix-{gpio}")

    def test_every_part_has_an_lcsc_number_or_is_left_off_the_bom(self):
        # PCBA outputs come straight from the footprints: each part JLC fits needs its
        # LCSC number, and each it doesn't (switches, stabilizers, modules, jumpers,
        # Tag-Connect pads) must be excluded from the BOM and position files.
        for variant in ("atmega32u4_mx", "stm32f072_mx", "promicro_mx", "rp2040"):
            kb = load_keyboard(self._rloc(f"kbtb/tests/all_{variant}.spec.json"))
            board = sexpdata.loads(generate_kicad_pcb_file(kb).decode("utf-8"))
            assembled, fitted_by_hand = set(), set()
            for node in board[1:]:
                if not (isinstance(node, list) and node and sym_str(node[0]) == "footprint"):
                    continue
                props = {sym_str(c[1]): c[2] for c in node if isinstance(c, list) and c and sym_str(c[0]) == "property"}
                attrs = {
                    sym_str(a) for c in node if isinstance(c, list) and c and sym_str(c[0]) == "attr" for a in c[1:]
                }
                kind = props["Reference"].rstrip("0123456789")
                # KiCad 5 footprints (the Tag-Connect pads) say "virtual" for both.
                if {"exclude_from_bom", "exclude_from_pos_files"} <= attrs or "virtual" in attrs:
                    fitted_by_hand.add(kind)
                else:
                    self.assertIn("LCSC", props, f"{variant}: {props['Reference']} ({props['Value']})")
                    assembled.add(kind)
            self.assertIn("SW", fitted_by_hand, variant)
            self.assertIn("D", assembled, variant)

    def test_optimized_pins_are_stable_and_nearer_than_naive_ones(self):
        split_spec = self._rloc("examples/unisplit42.spec.json")
        kb = load_keyboard(split_spec)
        pins_1 = optimize_matrix_pins(kb)
        pins_2 = optimize_matrix_pins(kb)
        self.assertEqual(pins_1, pins_2)
        self.assertEqual(len(pins_1["rows"]), 4)
        self.assertEqual(len(pins_1["cols"]), 12)
        self.assertEqual(len(set(pins_1["rows"]) & set(pins_1["cols"])), 0)

        pad_xy = {gpio: pad.xy for gpio, pad in controller_matrix_pads(kb).items()}
        x_off = 16.0 - min(p.x for p in kb.outline_polygon)
        y_off = 16.0 - min(-p.y for p in kb.outline_polygon)

        def total_fanout_dist(row_pins, col_pins):
            logical_rows = list(dict.fromkeys(k.controller_pin_low for k in kb.keys))
            logical_cols = list(dict.fromkeys(k.controller_pin_high for k in kb.keys))
            total = 0.0
            for r_old, r_new in zip(logical_rows, row_pins):
                px, py = pad_xy[r_new]
                d = min(
                    ((k.pose.x + x_off - px) ** 2 + (-k.pose.y + y_off - py) ** 2) ** 0.5
                    for k in kb.keys
                    if k.controller_pin_low == r_old
                )
                total += d
            for c_old, c_new in zip(logical_cols, col_pins):
                px, py = pad_xy[c_new]
                d = min(
                    ((k.pose.x + x_off - px) ** 2 + (-k.pose.y + y_off - py) ** 2) ** 0.5
                    for k in kb.keys
                    if k.controller_pin_high == c_old
                )
                total += d
            return total

        opt_dist = total_fanout_dist(pins_1["rows"], pins_1["cols"])
        naive_dist = total_fanout_dist([0, 1, 2, 3], list(range(4, 16)))
        self.assertLess(opt_dist, naive_dist)

    def test_qmk_info_json_and_keymap_drawer_svg(self):
        qmk_path = self._rloc("kbtb/tests/all_rp2040-info.json")
        with open(qmk_path, encoding="utf-8") as f:
            info = json.load(f)
        self.assertEqual(info["processor"], "RP2040")
        self.assertEqual(info["bootloader"], "rp2040")
        self.assertIn("LAYOUT_numpad_5x4", info["layouts"])

        svg_path = self._rloc("kbtb/tests/all_rp2040.svg")
        with open(svg_path, encoding="utf-8") as f:
            svg = f.read()
        self.assertIn("<svg", svg)
        self.assertIn("keymap", svg)
        self.assertIn('class="outline"', svg)  # the board, drawn behind the keys

        split_svg_path = self._rloc("examples/unisplit42.svg")
        with open(split_svg_path, encoding="utf-8") as f:
            split_svg = f.read()
        self.assertIn("<svg", split_svg)
        self.assertIn("rotate(", split_svg)

    def test_build123d_dxf_step_and_stl(self):
        top_dxf = self._rloc("kbtb/tests/all_rp2040_plate_top.dxf")
        bot_dxf = self._rloc("kbtb/tests/all_rp2040_plate_bottom.dxf")
        with open(top_dxf, encoding="utf-8", errors="ignore") as f:
            top_text = f.read()
        with open(bot_dxf, encoding="utf-8", errors="ignore") as f:
            bot_text = f.read()
        self.assertIn("ARC", top_text)
        self.assertIn("CIRCLE", bot_text)

        case_step = self._rloc("kbtb/tests/all_rp2040_case.step")
        self.assertGreater(os.path.getsize(case_step), 5000)
        with open(case_step, encoding="utf-8", errors="ignore") as f:
            self.assertIn("ISO-10303-21", f.read(128))

        case_stl = self._rloc("kbtb/tests/all_rp2040_case.stl")
        self.assertGreater(os.path.getsize(case_stl), 1000)

    def test_kicad_cli_gerbers_on_generated_pcbs(self):
        for variant in ("atmega32u4_mx", "stm32f072_mx", "promicro_mx", "rp2040"):
            zip_path = self._rloc(f"kbtb/tests/all_{variant}_gerbers.zip")
            self.assertTrue(os.path.exists(zip_path), zip_path)
            with zipfile.ZipFile(zip_path, "r") as zf:
                exts = {os.path.splitext(n)[1].lower() for n in zf.namelist()}
                self.assertIn(".gtl", exts)
                self.assertIn(".gbl", exts)
                self.assertIn(".gko", exts)
                self.assertIn(".drl", exts)


if __name__ == "__main__":
    unittest.main()
