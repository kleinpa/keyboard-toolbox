"""Unit and integration tests for keyboard-toolbox artifacts."""

import json
import os
import unittest
import zipfile

import sexpdata

from kbtb.keyboard import load_keyboard
from kbtb.pcb import generate_kicad_pcb_file


class KeyboardToolboxArtifactsTest(unittest.TestCase):

    def _rloc(self, relpath: str) -> str:
        srcdir = os.environ.get("TEST_SRCDIR", "")
        workspace = os.environ.get("TEST_WORKSPACE", "_main")
        candidate = os.path.join(srcdir, workspace, relpath)
        if os.path.exists(candidate):
            return candidate
        return relpath

    def test_spec_json_and_deterministic_pcb(self):
        spec_path = self._rloc("kbtb/tests/all_rp2040.spec.json")
        with open(spec_path, "r", encoding="utf-8") as f:
            raw_json = json.load(f)
        self.assertEqual(raw_json["controller"], "CONTROLLER_RP2040")

        kb = load_keyboard(spec_path)
        pcb_bytes_1 = generate_kicad_pcb_file(kb)
        pcb_bytes_2 = generate_kicad_pcb_file(kb)
        # Byte-for-byte deterministic output across runs
        self.assertEqual(pcb_bytes_1, pcb_bytes_2)

        tree = sexpdata.loads(pcb_bytes_1.decode("utf-8"))
        self.assertEqual(tree[0].value(), "kicad_pcb")
        text = pcb_bytes_1.decode("utf-8")
        self.assertIn('"RP2040"', text)
        self.assertIn('"W25Q128JVS"', text)
        self.assertIn('"LCSC"', text)

    def test_qmk_info_json_and_keymap_drawer_svg(self):
        qmk_path = self._rloc("kbtb/tests/all_rp2040-info.json")
        with open(qmk_path, "r", encoding="utf-8") as f:
            info = json.load(f)
        self.assertEqual(info["processor"], "RP2040")
        self.assertEqual(info["bootloader"], "rp2040")
        self.assertIn("LAYOUT_numpad_5x4", info["layouts"])

        svg_path = self._rloc("kbtb/tests/all_rp2040.svg")
        with open(svg_path, "r", encoding="utf-8") as f:
            svg = f.read()
        self.assertIn("<svg", svg)
        self.assertIn("keymap", svg)

        # Verify rotated split layout SVG also renders cleanly
        split_svg_path = self._rloc("examples/unisplit42.svg")
        with open(split_svg_path, "r", encoding="utf-8") as f:
            split_svg = f.read()
        self.assertIn("<svg", split_svg)
        self.assertIn("rotate(", split_svg)

    def test_build123d_dxf_step_and_stl(self):
        top_dxf = self._rloc("kbtb/tests/all_rp2040_plate_top.dxf")
        bot_dxf = self._rloc("kbtb/tests/all_rp2040_plate_bottom.dxf")
        with open(top_dxf, "r", encoding="utf-8", errors="ignore") as f:
            top_text = f.read()
        with open(bot_dxf, "r", encoding="utf-8", errors="ignore") as f:
            bot_text = f.read()
        # build123d emits true ARC / CIRCLE primitives rather than only polylines
        self.assertIn("ARC", top_text)
        self.assertIn("CIRCLE", bot_text)

        case_step = self._rloc("kbtb/tests/all_rp2040_case.step")
        self.assertGreater(os.path.getsize(case_step), 5000)
        with open(case_step, "r", encoding="utf-8", errors="ignore") as f:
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
