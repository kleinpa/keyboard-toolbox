"""Controllers: the microcontroller and USB circuitry a board's `controller` names.

Some are mounted from editable KiCad blocks (`kbtb/blocks`), the rest built here from parts.
Either way their matrix pins are nets named `matrix-<n>`, for the n-th of the controller's
`MATRIX_PINS`, and `controller_items` places them where the board puts them.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from kbtb.keyboard_pb2 import Keyboard, Pose
from kbtb.kicad import PcbBlock, PcbPosition, PcbSection
from kbtb.parts import (
    atmega32u,
    capacitor_0603,
    crystal_3225,
    promicro,
    resistor_0603,
    sl21a,
    stm32f072,
    tagconnect_2030,
    usb_esd_protection,
    usbc_connector,
    voltage_regulator_sot23,
)

_ATMEGA32U4_PINS = tuple("B0 B7 D0 D1 D2 D3 D5 D4 D6 D7 B4 B5 B6 C6 C7 F7 F6 F5 F4 F1 F0 E6".split())

# Each controller's matrix pins, as its firmware names them: `controller_pin_*` index these.
MATRIX_PINS: dict[int, tuple[str, ...]] = {
    Keyboard.CONTROLLER_PROMICRO: tuple("D3 D2 D1 D0 D4 C6 D7 E6 B4 B5 B6 B2 B3 B1 F7 F6 F5 F4".split()),
    Keyboard.CONTROLLER_STM32F072: tuple(
        "C13 C14 C15 F0 F1 A0 A1 A2 A3 A4 A5 A6 A7 B0 B1 B2 B10 B11 B12 B13 B14 B15 A8 A9 A10 B3 B4 B5 B6 B7 B8 B9".split()
    ),
    Keyboard.CONTROLLER_ATMEGA32U4: _ATMEGA32U4_PINS,
    Keyboard.CONTROLLER_ATMEGA32U4_HUB2: _ATMEGA32U4_PINS,
    Keyboard.CONTROLLER_RP2040: tuple(f"GP{i}" for i in range(30)),
}

USB_AND_GROUND = ("ground", "usb_vbus", "usb_dp", "usb_dn")


def _matrix_nets(controller: int) -> list[str]:
    return [f"matrix-{i}" for i in range(len(MATRIX_PINS[controller]))]


def usbc_hub(id: str, pose: PcbPosition, downstream: list[PcbPosition]) -> PcbSection:
    """A USB-C connector feeding an SL2.1A hub: the controller on its first port, and up to
    two more USB-C connectors, at `downstream`, on the next."""
    if len(downstream) > 2:
        raise ValueError("the hub has room for two downstream connectors")
    ports = [f"d{i}" for i in range(1, 3)]
    cmp = PcbSection(
        id,
        {"ground", "u_vbus", "mcu_dp", "mcu_dn"},
        {f"{port}_{signal}" for port in ("u", *ports) for signal in ("dp", "dn", "cc1", "cc2")}
        | {"vdd18_cap", "vdd33_cap", "xtal1", "xtal2"},
    )

    def connector(at: PcbPosition, port: str, cc_to: str, cc_resistor: str, lcsc: str | None) -> None:
        """A connector on `port`, each CC pin through its own resistor to `cc_to`."""
        nonlocal cmp
        cmp = cmp.add(
            usbc_connector(at),
            {"ground": "ground", "vbus": "u_vbus", **{s: f"{port}_{s}" for s in ("dp", "dn", "cc1", "cc2")}},
        )
        for x, pin, other, cc in ((-2.3, "b", "a", "cc1"), (2.3, "a", "b", "cc2")):
            cmp = cmp.add(
                resistor_0603(cc_resistor, at.offset(x, 10.5, 90), lcsc=lcsc), {pin: f"{port}_{cc}", other: cc_to}
            )

    # Pulled down, a connector asks its host for power; pulled up, it offers power to a device.
    connector(pose, "u", "ground", "5.1 kΩ", "C23186")
    cmp = cmp.add(usb_esd_protection(pose.offset(0, 9.6, 270)), {"ground": "ground", "dp": "u_dp", "dn": "u_dn"})
    for at, port in zip(downstream, ports):
        connector(at, port, "u_vbus", "56 kΩ", None)

    hub = pose.offset(x=10)
    cmp = cmp.add(
        sl21a(hub),
        {
            "gnd": "ground",
            "vdd5": "u_vbus",
            "dp": "u_dp",
            "dn": "u_dn",
            "dp1": "mcu_dp",
            "dn1": "mcu_dn",
            "dp2": "d1_dp",
            "dn2": "d1_dn",
            "dp3": "d2_dp",
            "dn3": "d2_dn",
            "vdd18": "vdd18_cap",
            "vdd33": "vdd33_cap",
            "xout": "xtal1",
            "xin": "xtal2",
        },
    )
    cmp = cmp.add(crystal_3225("12 MHz", hub.offset(x=5)), {"ground": "ground", "in": "xtal1", "out": "xtal2"})
    for x, rail in ((15, "vdd18_cap"), (18, "vdd33_cap"), (21, "u_vbus")):
        cmp = cmp.add(capacitor_0603("10 µF", pose.offset(x)), {"a": rail, "b": "ground"})
    return cmp


def controller_pro_micro(id: str, pose: PcbPosition) -> PcbSection:
    """A Pro Micro module on its two rows of pins."""
    matrix = _matrix_nets(Keyboard.CONTROLLER_PROMICRO)
    pins = [pin.lower() for pin in MATRIX_PINS[Keyboard.CONTROLLER_PROMICRO]]
    return PcbSection(id, {"ground", *matrix}).add(
        promicro(pose.offset(0, 17.78 - 9.525, 90)),
        {"ground": "ground", **dict(zip(pins, matrix))},
    )


def usbc_legacy(id: str, pose: PcbPosition) -> PcbBlock:
    """The `usbc_legacy` block: a USB-C connector with ESD protection."""
    return PcbBlock(
        id=id,
        block_path="keyboard_toolbox/kbtb/blocks/usbc_legacy.kicad_pcb",
        pose=pose,
        public_signals=set(USB_AND_GROUND),
    )


def controller_stm32(id: str, pose: PcbPosition) -> PcbSection:
    """An STM32F072 with its LDO and a Tag-Connect header for SWD."""
    matrix = _matrix_nets(Keyboard.CONTROLLER_STM32F072)
    pins = [pin.lower() for pin in MATRIX_PINS[Keyboard.CONTROLLER_STM32F072]]
    cmp = PcbSection(
        id,
        {*USB_AND_GROUND, *matrix},
        {"swdio", "swdclk", "reset", "mcu_vcc"},
    )

    cmp = cmp.add(
        stm32f072(pose.offset(r=180 + 45)),
        {
            "ground": "ground",
            "reset": "reset",
            "vcc": "mcu_vcc",
            "a11": "usb_dn",
            "a12": "usb_dp",
            "a13": "swdio",
            "a14": "swdclk",
            **dict(zip(pins, matrix)),
        },
    )

    cmp = cmp.add(
        tagconnect_2030(pose.offset(0, 19, -90)),
        {
            "1": "mcu_vcc",
            "2": "swdio",
            "3": "reset",
            "4": "swdclk",
            "5": "ground",
        },
    )

    copper = "B.Cu" if pose.flip else "F.Cu"
    for dx, dy, rot in [(7, 0, 90), (-7, 0, 90), (0, -7, 0), (0, 7, 0)]:
        cap = capacitor_0603("0.1 µF", pose.offset(dx, dy, rot), lcsc="C14663")
        cmp = cmp.add(cap, {"a": "mcu_vcc", "b": "ground"})
        gvia = cap.pose.apply_point(1.9, 0)
        cmp = cmp.trace("ground", [cap.pad_xy("b"), gvia], width=0.25, layer=copper).via("ground", gvia)

    ldo_pose = pose.offset(y=-10)
    ldo = voltage_regulator_sot23(ldo_pose)._replace(reference_visible=False, value_visible=False)
    c_in = capacitor_0603("1 µF", pose.offset(3.2, -10.0, 0), lcsc="C15849")
    c_out = capacitor_0603("1 µF", pose.offset(-3.2, -10.95, 180), lcsc="C15849")
    cmp = cmp.add(ldo, {"ground": "ground", "vin": "usb_vbus", "vout": "mcu_vcc"})
    cmp = cmp.add(c_in, {"a": "usb_vbus", "b": "ground"})
    cmp = cmp.add(c_out, {"a": "mcu_vcc", "b": "ground"})
    cmp = cmp.trace("usb_vbus", [ldo.pad_xy("vin"), c_in.pad_xy("a")], width=0.3, layer=copper)
    cmp = cmp.trace("mcu_vcc", [ldo.pad_xy("vout"), c_out.pad_xy("a")], width=0.3, layer=copper)
    for cap in (c_in, c_out):
        gvia = cap.pose.apply_point(1.9, 0)
        cmp = cmp.trace("ground", [cap.pad_xy("b"), gvia], width=0.25, layer=copper).via("ground", gvia)
    ldo_gvia = tuple(pose.offset(-2.4, -9.05)[:2])
    cmp = cmp.trace("ground", [ldo.pad_xy("ground"), ldo_gvia], width=0.25, layer=copper).via("ground", ldo_gvia)
    return cmp


def controller_atmega32u4(id: str, pose: PcbPosition) -> PcbSection:
    """An ATMEGA32U4 with its crystal and a Tag-Connect header for ICSP."""
    matrix = _matrix_nets(Keyboard.CONTROLLER_ATMEGA32U4)
    pins = [f"p{pin.lower()}" for pin in MATRIX_PINS[Keyboard.CONTROLLER_ATMEGA32U4]]
    cmp = PcbSection(
        id,
        {*USB_AND_GROUND, *matrix},
        {
            "reset",
            "icsp_sck",
            "icsp_mosi",
            "icsp_miso",
            "ucap",
            "xtal1",
            "xtal2",
        },
    )

    cmp = cmp.add(
        capacitor_0603("10 µF", pose.offset(11 - (2.12 * 4.5), -(2.12 * 4.5), 45), lcsc="C19702"),
        {"a": "ground", "b": "usb_vbus"},
    )

    cmp = cmp.add(
        atmega32u(pose.offset(r=45 + 90)),
        {
            "ground": "ground",
            "reset": "reset",
            "vcc": "usb_vbus",
            "dn": "usb_dn",
            "dp": "usb_dp",
            "icsp_sck": "icsp_sck",
            "icsp_mosi": "icsp_mosi",
            "icsp_miso": "icsp_miso",
            "ucap": "ucap",
            "xtal1": "xtal1",
            "xtal2": "xtal2",
            **dict(zip(pins, matrix)),
        },
    )

    crystal_pose = pose.offset(0, 13, 90)
    copper = "B.Cu" if pose.flip else "F.Cu"
    xtal_avr = crystal_3225("16 MHz", crystal_pose, lcsc="C13738")
    c_xt1 = capacitor_0603("22 pF", crystal_pose.offset(y=-2.45), lcsc="C1653")
    c_xt2 = capacitor_0603("22 pF", crystal_pose.offset(0, 2.45, 180), lcsc="C1653")
    cmp = cmp.add(xtal_avr, {"ground": "ground", "in": "xtal1", "out": "xtal2"})
    cmp = cmp.add(c_xt1, {"a": "xtal1", "b": "ground"})
    cmp = cmp.add(c_xt2, {"a": "xtal2", "b": "ground"})
    cmp = cmp.trace("xtal1", [xtal_avr.pad_xy("in"), c_xt1.pad_xy("a")], width=0.25, layer=copper)
    cmp = cmp.trace("xtal2", [xtal_avr.pad_xy("out"), c_xt2.pad_xy("a")], width=0.25, layer=copper)
    for gcap in (c_xt1, c_xt2):
        gv = gcap.pose.apply_point(1.9, 0)
        cmp = cmp.trace("ground", [gcap.pad_xy("b"), gv], width=0.25, layer=copper).via("ground", gv)

    cmp = cmp.add(
        tagconnect_2030(pose.offset(0, 19, -90)),
        {
            "1": "icsp_miso",
            "2": "usb_vbus",
            "3": "icsp_sck",
            "4": "icsp_mosi",
            "5": "reset",
            "6": "ground",
        },
    )
    cmp = cmp.add(
        capacitor_0603("1 µF", pose.offset(11 - (2.12 * 2.5), -(2.12 * 2.5), 45), lcsc="C15849"),
        {"a": "ground", "b": "ucap"},
    )
    cmp = cmp.add(
        resistor_0603("10 kΩ", pose.offset(11 - (2.12 * 1), (2.12 * 1), -45), lcsc="C25803"),
        {"a": "usb_vbus", "b": "reset"},
    )

    for ox, oy, rot in [
        (11 - (2.12 * 2), (2.12 * 2), -45),
        (-11 + (2.12 * 4), (2.12 * 4), 45),
        (-11 + (2.12 * 4), -(2.12 * 4), -45),
        (-11 + (2.12 * 1), -(2.12 * 1), -45),
    ]:
        cmp = cmp.add(
            capacitor_0603("0.1 µF", pose.offset(ox, oy, rot), lcsc="C14663"),
            {"a": "usb_vbus", "b": "ground"},
        )

    return cmp


def controller_rp2040(id: str, pose: PcbPosition) -> PcbBlock:
    """The `rp2040` block: an RP2040 with its flash, crystal and LDO."""
    return PcbBlock(
        id=id,
        block_path="keyboard_toolbox/kbtb/blocks/rp2040.kicad_pcb",
        pose=pose,
        public_signals={*USB_AND_GROUND, *_matrix_nets(Keyboard.CONTROLLER_RP2040)},
    )


_CONTROLLERS: dict[int, Callable[[str, PcbPosition], PcbSection | PcbBlock]] = {
    Keyboard.CONTROLLER_PROMICRO: controller_pro_micro,
    Keyboard.CONTROLLER_STM32F072: controller_stm32,
    Keyboard.CONTROLLER_ATMEGA32U4: controller_atmega32u4,
    Keyboard.CONTROLLER_ATMEGA32U4_HUB2: controller_atmega32u4,
    Keyboard.CONTROLLER_RP2040: controller_rp2040,
}


def controller_items(
    kb: Keyboard,
    pose: Callable[[Pose], tuple[float, float, float]],
    matrix: set[str],
) -> list[tuple[Any, dict[str, str]]]:
    """The sections and blocks for `kb.controller`, each with its signal mapping, to add to
    the board's top-level section. `pose` takes a layout pose to the board's (x, y, r);
    `matrix` is the matrix nets the board uses."""
    if kb.controller not in _CONTROLLERS:
        raise ValueError(f"unsupported controller: {Keyboard.Controller.Name(kb.controller)}")

    def underside(p: Pose) -> PcbPosition:
        return PcbPosition(*pose(p), flip=True)

    controller = _CONTROLLERS[kb.controller]("controller", underside(kb.controller_pose))
    pins = {net: net for net in matrix}
    if kb.controller == Keyboard.CONTROLLER_PROMICRO:  # has a USB connector of its own
        return [(controller, {"ground": "ground", **pins})]

    usb = {net: net for net in USB_AND_GROUND}
    if kb.controller == Keyboard.CONTROLLER_ATMEGA32U4_HUB2:
        downstream = [underside(kb.reference_pose[name]) for name in ("usb_ds_1", "usb_ds_2")]
        connector = (
            usbc_hub("usb", underside(kb.connector_pose), downstream),
            {"ground": "ground", "u_vbus": "usb_vbus", "mcu_dp": "usb_dp", "mcu_dn": "usb_dn"},
        )
    else:
        connector = (usbc_legacy("usb", underside(kb.connector_pose)), usb)
    return [connector, (controller, {**usb, **pins})]
