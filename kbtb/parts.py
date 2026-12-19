"""Parts: one footprint each, with its pins named in pad order."""

from kbtb.kicad import PcbComponent, PcbPosition


def resistor_0603(
    val: str,
    pose: PcbPosition,
    lcsc: str | None = None,
    reference_visible: bool = True,
    value_visible: bool = True,
):
    return PcbComponent(
        "com_gitlab_kicad_libraries_kicad_footprints/Resistor_SMD.pretty:R_0603_1608Metric",
        reference_prefix="R",
        pose=pose,
        value=val,
        reference_visible=reference_visible,
        value_visible=value_visible,
        pins=["a", "b"],
        lcsc=lcsc,
    )


def capacitor_0603(
    val: str,
    pose: PcbPosition,
    lcsc: str | None = None,
    reference_visible: bool = True,
    value_visible: bool = True,
):
    return PcbComponent(
        "com_gitlab_kicad_libraries_kicad_footprints/Capacitor_SMD.pretty:C_0603_1608Metric",
        reference_prefix="C",
        pose=pose,
        value=val,
        reference_visible=reference_visible,
        value_visible=value_visible,
        pins=["a", "b"],
        lcsc=lcsc,
    )


def standoff_m2_3_5mm(pose: PcbPosition):
    """A soldered M2 standoff, 3.5 mm tall. Its one pin is the metal body."""
    return PcbComponent(
        "keyboard_toolbox/kbtb/kicad_modules:Standoff_M2_D4.35mm_H3.5mm_SMT",
        "H",
        pose=pose,
        value="M2x3.5mm standoff SMTWE2035MTJ",
        reference_visible=False,
        value_visible=False,
        pins=["body"],
        lcsc="C2928180",
    )


def crystal_3225(value: str, pose: PcbPosition, lcsc: str | None = None):
    return PcbComponent(
        "com_gitlab_kicad_libraries_kicad_footprints/Crystal.pretty:Crystal_SMD_3225-4Pin_3.2x2.5mm",
        "X",
        pose=pose,
        value=value,
        pins=["in", "ground", "out", "ground"],
        lcsc=lcsc,
    )


def tagconnect_2030(pose: PcbPosition):
    return PcbComponent(
        "com_gitlab_kicad_libraries_kicad_footprints/Connector.pretty:Tag-Connect_TC2030-IDC-NL_2x03_P1.27mm_Vertical",
        reference_prefix="J",
        pose=pose,
        reference_visible=False,
        value_visible=False,
        pins=["1", "2", "3", "4", "5", "6"],
    )


def promicro(pose: PcbPosition):
    return PcbComponent(
        "com_github_keebio_keebio_parts:ArduinoProMicro",
        reference_prefix="U",
        pose=pose,
        pins=[
            "d3",
            "d2",
            "ground",
            "ground",
            "d1",
            "d0",
            "d4",
            "c6",
            "d7",
            "e6",
            "b4",
            "b5",
            "b6",
            "b2",
            "b3",
            "b1",
            "f7",
            "f6",
            "f5",
            "f4",
            "vcc",
            "reset",
            "ground",
            "raw",
        ],
        assembled=False,
    )


def usbc_connector(pose: PcbPosition):
    return PcbComponent(
        "com_github_ai03_2725_typec:HRO-TYPE-C-31-M-12",
        "J",
        pose,
        value="HRO-TYPE-C-31-M-12",
        reference_visible=False,
        value_visible=False,
        pins=[
            "ground",
            "vbus",
            "sbu2",
            "cc1",
            "dn",
            "dp",
            "dn",
            "dp",
            "sbu1",
            "cc2",
            "vbus",
            "ground",
            "shield",
        ],
        lcsc="C165948",
    )


def usb_esd_protection(pose: PcbPosition):
    return PcbComponent(
        "com_gitlab_kicad_libraries_kicad_footprints/Package_SON.pretty:USON-10_2.5x1.0mm_P0.5mm",
        "U",
        pose=pose,
        value="TPD4E05U06DQAR",
        reference_visible=False,
        value_visible=False,
        pins=["dp", "dn", "ground", "dp", "dn", "dn", "dp", "ground", "dn", "dp"],
        lcsc="C138714",
    )


def voltage_regulator_sot23(pose: PcbPosition):
    return PcbComponent(
        "com_gitlab_kicad_libraries_kicad_footprints/Package_TO_SOT_SMD.pretty:SOT-23",
        "U",
        pose=pose,
        value="MCP1700T-3302E/TT",
        pins=["ground", "vout", "vin"],
        lcsc="C5446",
    )


def atmega32u(pose: PcbPosition):
    return PcbComponent(
        "com_gitlab_kicad_libraries_kicad_footprints/Package_QFP.pretty:TQFP-44_10x10mm_P0.8mm",
        "U",
        pose=pose,
        value="ATMEGA32U4-AU",
        pins=[
            "pe6",
            "vcc",
            "dn",
            "dp",
            "ground",
            "ucap",
            "vcc",
            "pb0",
            "icsp_sck",
            "icsp_mosi",
            "icsp_miso",
            "pb7",
            "reset",
            "vcc",
            "ground",
            "xtal2",
            "xtal1",
            "pd0",
            "pd1",
            "pd2",
            "pd3",
            "pd5",
            "ground",
            "vcc",
            "pd4",
            "pd6",
            "pd7",
            "pb4",
            "pb5",
            "pb6",
            "pc6",
            "pc7",
            "ground",
            "vcc",
            "ground",
            "pf7",
            "pf6",
            "pf5",
            "pf4",
            "pf1",
            "pf0",
            "pin-42",
            "ground",
            "vcc",
        ],
        lcsc="C44854",
    )


def stm32f072(pose: PcbPosition):
    return PcbComponent(
        "com_gitlab_kicad_libraries_kicad_footprints/Package_QFP.pretty:LQFP-48_7x7mm_P0.5mm",
        "U",
        pose,
        value="STM32F072C8T6",
        pins=[
            "vcc",
            "c13",
            "c14",
            "c15",
            "f0",
            "f1",
            "reset",
            "ground",
            "vcc",
            "a0",
            "a1",
            "a2",
            "a3",
            "a4",
            "a5",
            "a6",
            "a7",
            "b0",
            "b1",
            "b2",
            "b10",
            "b11",
            "ground",
            "vcc",
            "b12",
            "b13",
            "b14",
            "b15",
            "a8",
            "a9",
            "a10",
            "a11",
            "a12",
            "a13",
            "ground",
            "vcc",
            "a14",
            "boot0",
            "b3",
            "b4",
            "b5",
            "b6",
            "b7",
            "ground",
            "b8",
            "b9",
            "ground",
            "vcc",
        ],
        lcsc="C80488",
    )


def sl21a(pose: PcbPosition):
    """A four-port USB 2.0 hub."""
    return PcbComponent(
        "com_gitlab_kicad_libraries_kicad_footprints/Package_SO.pretty:SOP-16_3.9x9.9mm_P1.27mm",
        "U",
        pose=pose,
        value="SL2.1A",
        pins=[
            "dn4",
            "dp4",
            "dn3",
            "dp3",
            "dn2",
            "dp2",
            "dn1",
            "dp1",
            "dn",
            "dp",
            "vdd5",
            "gnd",
            "vdd33",
            "vdd18",
            "xout",
            "xin",
        ],
    )
