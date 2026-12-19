"""Tests for controllers, the matrix pins chosen on them, and mounting hardware."""

import unittest

from kbtb.controllers import MATRIX_PINS
from kbtb.keyboard_pb2 import Keyboard
from kbtb.kle import kle_to_keyboard
from kbtb.matrix import controller_matrix_pads, matrix_net_anchors, optimize_matrix_pins
from kbtb.pcb import generate_kicad_pcb_file
from kbtb.qmk import make_qmk_info_dict


def _numpad(controller: int) -> Keyboard:
    kb = kle_to_keyboard([["", "", "", ""]] * 4, controller=controller)
    kb.controller_pose.CopyFrom(kb.keys[5].pose)
    kb.connector_pose.CopyFrom(kb.keys[1].pose)
    return kb


class ControllersTest(unittest.TestCase):
    def test_every_controller_has_a_pad_and_a_firmware_name_for_each_pin(self):
        for controller, pins in MATRIX_PINS.items():
            with self.subTest(Keyboard.Controller.Name(controller)):
                kb = _numpad(controller)
                self.assertEqual(set(controller_matrix_pads(kb)), set(range(len(pins))))
                info = make_qmk_info_dict(kb)
                self.assertEqual(info["matrix_pins"]["rows"], list(pins[:4]))

    def test_hub_offers_power_on_both_downstream_connectors(self):
        kb = _numpad(Keyboard.CONTROLLER_ATMEGA32U4_HUB2)
        kb.reference_pose["usb_ds_1"].x = 60
        kb.reference_pose["usb_ds_2"].x = 90
        kb.routing.SetInParent()
        resistors = [
            line
            for line in generate_kicad_pcb_file(kb).decode().splitlines()
            if "footprint" in line and "56 kΩ" in line
        ]
        self.assertEqual(len(resistors), 4)
        self.assertTrue(all('"usb_vbus"' in line or "/usb_vbus" in line for line in resistors))

    def test_unknown_controller_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "CONTROLLER_UNKNOWN"):
            generate_kicad_pcb_file(_numpad(Keyboard.CONTROLLER_UNKNOWN))


class MountingTest(unittest.TestCase):
    def test_standoffs_are_assembled_parts_in_place_of_holes(self):
        kb = _numpad(Keyboard.CONTROLLER_PROMICRO)
        kb.routing.SetInParent()
        kb.hole_diameter = 2.4
        kb.hole_positions.add(x=0, y=40)
        self.assertEqual(generate_kicad_pcb_file(kb).decode().count("(gr_circle"), 1)

        kb.mounting_hardware = Keyboard.MOUNTING_SMT_STANDOFF_M2_3_5MM
        board = generate_kicad_pcb_file(kb).decode()
        self.assertEqual(board.count("(gr_circle"), 0)
        (standoff,) = [line for line in board.splitlines() if "Standoff_M2" in line]
        self.assertIn('"B.Paste"', standoff)
        self.assertIn('(net "ground")', standoff)
        self.assertNotIn("exclude_from_bom", standoff)


class MatrixPinsTest(unittest.TestCase):
    def test_keys_keep_their_rows_and_columns(self):
        kb = _numpad(Keyboard.CONTROLLER_RP2040)
        pins = optimize_matrix_pins(kb)
        self.assertEqual([key.controller_pin_low for key in kb.keys], [r for r in pins["rows"] for _ in range(4)])
        self.assertEqual([key.controller_pin_high for key in kb.keys], pins["cols"] * 4)
        self.assertEqual(len({*pins["rows"], *pins["cols"]}), 8)

    def test_gpios_limits_the_pins_used(self):
        kb = _numpad(Keyboard.CONTROLLER_RP2040)
        pins = optimize_matrix_pins(kb, gpios=range(10, 20))
        self.assertLessEqual({*pins["rows"], *pins["cols"]}, set(range(10, 20)))
        with self.assertRaisesRegex(RuntimeError, "only 3 are available"):
            optimize_matrix_pins(kb, gpios=range(3))

    def test_column_anchors_replace_the_nearest_key(self):
        kb = _numpad(Keyboard.CONTROLLER_RP2040)
        _, cols = matrix_net_anchors(kb)
        _, moved = matrix_net_anchors(kb, {4: (1.0, 2.0)})
        self.assertEqual(moved, {**cols, 4: (1.0, 2.0)})


if __name__ == "__main__":
    unittest.main()
