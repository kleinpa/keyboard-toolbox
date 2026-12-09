"""Component definitions and hierarchical circuit layouts for keyboard PCBs."""

from math import atan2, cos, degrees, radians, sin

import shapely.geometry

from kbtb.keyboard_pb2 import Keyboard
from kbtb.kicad import (
    Board,
    PcbCircle,
    PcbComponent,
    PcbPosition,
    PcbSection,
    PcbText,
)


def resistor_0603(val: str, pose: PcbPosition, lcsc: str | None = None):
    return PcbComponent(
        "com_gitlab_kicad_libraries_kicad_footprints/Resistor_SMD.pretty:R_0603_1608Metric",
        reference_prefix="R",
        pose=pose,
        value=val,
        pins=["a", "b"],
        lcsc=lcsc,
    )


def capacitor_0603(val: str, pose: PcbPosition, lcsc: str | None = None):
    return PcbComponent(
        "com_gitlab_kicad_libraries_kicad_footprints/Capacitor_SMD.pretty:C_0603_1608Metric",
        reference_prefix="C",
        pose=pose,
        value=val,
        pins=["a", "b"],
        lcsc=lcsc,
    )


def diode_sod323(val: str, pose: PcbPosition, lcsc: str | None = "C2128"):
    return PcbComponent(
        "com_gitlab_kicad_libraries_kicad_footprints/Diode_SMD.pretty:D_SOD-323",
        reference_prefix="D",
        pose=pose,
        value=val,
        keep_upright=True,
        pins=["a", "b"],
        lcsc=lcsc,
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


def tagconnect_2030(id: str, pose: PcbPosition):
    del id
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


def rp2040_qfn56(pose: PcbPosition):
    return PcbComponent(
        "com_github_kleinpa_keyboardtoolbox/kbtb/kicad_modules:QFN-56-1EP_7x7mm_P0.4mm_EP3.2x3.2mm",
        "U",
        pose=pose,
        value="RP2040",
        pins=[
            "iovdd",      # 1
            "gp0",        # 2
            "gp1",        # 3
            "gp2",        # 4
            "gp3",        # 5
            "gp4",        # 6
            "gp5",        # 7
            "gp6",        # 8
            "gp7",        # 9
            "iovdd",      # 10
            "gp8",        # 11
            "gp9",        # 12
            "gp10",       # 13
            "gp11",       # 14
            "gp12",       # 15
            "gp13",       # 16
            "gp14",       # 17
            "gp15",       # 18
            "ground",     # 19 TESTEN -> GND
            "xin",        # 20
            "xout_raw",   # 21
            "iovdd",      # 22
            "dvdd",       # 23
            "swclk",      # 24
            "swdio",      # 25
            "run",        # 26
            "gp16",       # 27
            "gp17",       # 28
            "gp18",       # 29
            "gp19",       # 30
            "gp20",       # 31
            "gp21",       # 32
            "iovdd",      # 33
            "gp22",       # 34
            "gp23",       # 35
            "gp24",       # 36
            "gp25",       # 37
            "gp26",       # 38
            "gp27",       # 39
            "gp28",       # 40
            "gp29",       # 41
            "iovdd",      # 42
            "iovdd",      # 43 ADC_AVDD
            "iovdd",      # 44 VREG_IN
            "dvdd",       # 45 VREG_VOUT (1.1V)
            "usb_dm_mcu", # 46
            "usb_dp_mcu", # 47
            "iovdd",      # 48 USB_VDD
            "iovdd",      # 49
            "dvdd",       # 50
            "qspi_sd3",   # 51
            "qspi_sclk",  # 52
            "qspi_sd0",   # 53
            "qspi_sd2",   # 54
            "qspi_sd1",   # 55
            "qspi_csn",   # 56
            "ground",     # 57 exposed thermal pad
        ],
        lcsc="C2040",
    )


def w25q128_soic8(pose: PcbPosition):
    return PcbComponent(
        "com_gitlab_kicad_libraries_kicad_footprints/Package_SO.pretty:SOIC-8_5.23x5.23mm_P1.27mm",
        "U",
        pose=pose,
        value="W25Q128JVS",
        pins=[
            "csn",     # 1
            "do_io1",  # 2
            "wp_io2",  # 3
            "ground",  # 4
            "di_io0",  # 5
            "clk",     # 6
            "hold_io3",# 7
            "vcc",     # 8
        ],
        lcsc="C97521",
    )


def tactile_switch_tl3342(pose: PcbPosition, value: str = "BOOT"):
    return PcbComponent(
        "com_gitlab_kicad_libraries_kicad_footprints/Button_Switch_SMD.pretty:SW_SPST_TL3342",
        "B",
        pose=pose,
        value=value,
        reference_visible=False,
        value_visible=False,
        pins=["a", "b"],
    )


def mx_switch(pose: PcbPosition):
    return PcbComponent(
        "com_github_kleinpa_keyboardtoolbox/kbtb/kicad_modules:SW_Cherry_MX_PCB",
        "SW",
        pose=pose,
        value_visible=False,
        reference_visible=False,
        pins=["a", "b"],
    )


def mx_stabilizer(size: float, pose: PcbPosition):
    if 2.0 <= size < 3.0:
        mod = "Stab_Cherry_MX_2.00u_PCB"
    elif 3.0 <= size < 6.0:
        mod = "Stab_Cherry_MX_3.00u_PCB"
    elif 6.0 <= size < 7.0:
        mod = "Stab_Cherry_MX_6.25u_PCB"
    elif size >= 7.0:
        mod = "Stab_Cherry_MX_7.00u_PCB"
    else:
        raise RuntimeError(f"unknown mx_stabilizer size: {size}")
    return PcbComponent(
        f"com_github_kleinpa_keyboardtoolbox/kbtb/kicad_modules:{mod}",
        "ST",
        pose=pose,
        value_visible=False,
        reference_visible=False,
    )


def usbc_legacy_hub(id: str, pose: PcbPosition, ds_poses: list[PcbPosition] = []):
    cmp = PcbSection(
        id,
        {"ground", "u_vbus", "mcu_dp", "mcu_dn"},
        {
            "u_dp",
            "u_dn",
            "u_cc1",
            "u_cc2",
            "d1_dp",
            "d1_dn",
            "d2_dp",
            "d2_dn",
            "vdd18_cap",
            "vdd33_cap",
            "d1_cc1",
            "d1_cc2",
            "d2_cc1",
            "d2_cc2",
            "xtal1",
            "xtal2",
        },
    )

    cmp = cmp.add(
        usbc_connector(pose),
        {
            "ground": "ground",
            "vbus": "u_vbus",
            "dp": "u_dp",
            "dn": "u_dn",
            "cc1": "u_cc1",
            "cc2": "u_cc2",
        },
    )

    cmp = cmp.add(
        resistor_0603("5.1 kΩ", pose.offset(-2.3, 10.5, 90), lcsc="C23186"),
        {"a": "ground", "b": "u_cc1"},
    )
    cmp = cmp.add(
        resistor_0603("5.1 kΩ", pose.offset(2.3, 10.5, 90), lcsc="C23186"),
        {"b": "ground", "a": "u_cc2"},
    )
    cmp = cmp.add(
        usb_esd_protection(pose.offset(0, 9.6, 90 + 180)),
        {"ground": "ground", "dp": "u_dp", "dn": "u_dn"},
    )

    if len(ds_poses) >= 1:
        cmp = cmp.add(
            usbc_connector(ds_poses[0]),
            {
                "ground": "ground",
                "vbus": "u_vbus",
                "dp": "d1_dp",
                "dn": "d1_dn",
                "cc1": "d1_cc1",
                "cc2": "d1_cc2",
            },
        )
        cmp = cmp.add(
            resistor_0603("56 kΩ", ds_poses[0].offset(-2.3, 10.5, 90)),
            {"a": "u_vbus", "b": "d1_cc1"},
        )
        cmp = cmp.add(
            resistor_0603("56 kΩ", ds_poses[0].offset(2.3, 10.5, 90)),
            {"b": "u_vbus", "a": "d1_cc2"},
        )
    if len(ds_poses) >= 2:
        cmp = cmp.add(
            usbc_connector(ds_poses[1]),
            {
                "ground": "ground",
                "vbus": "u_vbus",
                "dp": "d2_dp",
                "dn": "d2_dn",
                "cc1": "d2_cc1",
                "cc2": "d2_cc2",
            },
        )
        cmp = cmp.add(
            resistor_0603("56 kΩ", ds_poses[1].offset(-2.3, 10.5, 90)),
            {"a": "ground", "b": "d2_cc1"},
        )
        cmp = cmp.add(
            resistor_0603("56 kΩ", ds_poses[1].offset(2.3, 10.5, 90)),
            {"b": "ground", "a": "d2_cc2"},
        )
    if len(ds_poses) >= 3:
        raise RuntimeError("unsupported number of downstream usb ports")

    def sl21a(p: PcbPosition):
        return PcbComponent(
            "com_gitlab_kicad_libraries_kicad_footprints/Package_SO.pretty:SOP-16_3.9x9.9mm_P1.27mm",
            "U",
            pose=p,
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

    hub_pose = pose.offset(x=10)
    cmp = cmp.add(
        sl21a(hub_pose),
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
    cmp = cmp.add(
        crystal_3225("12 MHz", hub_pose.offset(x=5)),
        {"ground": "ground", "in": "xtal1", "out": "xtal2"},
    )
    cmp = cmp.add(
        capacitor_0603("10 µF", pose.offset(15, 0)),
        {"a": "vdd18_cap", "b": "ground"},
    )
    cmp = cmp.add(
        capacitor_0603("10 µF", pose.offset(18, 0)),
        {"a": "vdd33_cap", "b": "ground"},
    )
    cmp = cmp.add(
        capacitor_0603("10 µF", pose.offset(21, 0)),
        {"a": "u_vbus", "b": "ground"},
    )
    return cmp


def controller_pro_micro(id: str, pose: PcbPosition):
    matrix = [f"matrix-{i}" for i in range(18)]
    cmp = PcbSection(id, {"ground"} | set(matrix))
    mcu_offset = 17.78 - 9.525

    cmp = cmp.add(
        promicro(pose.offset(0, mcu_offset, 90)),
        {
            "ground": "ground",
            "d3": matrix[0],
            "d2": matrix[1],
            "d1": matrix[2],
            "d0": matrix[3],
            "d4": matrix[4],
            "c6": matrix[5],
            "d7": matrix[6],
            "e6": matrix[7],
            "b4": matrix[8],
            "b5": matrix[9],
            "b6": matrix[10],
            "b2": matrix[11],
            "b3": matrix[12],
            "b1": matrix[13],
            "f7": matrix[14],
            "f6": matrix[15],
            "f5": matrix[16],
            "f4": matrix[17],
        },
    )
    return cmp


def usbc_legacy(id: str, pose: PcbPosition):
    cmp = PcbSection(
        id, {"ground", "usb_vbus", "usb_dp", "usb_dn"}, {"cc1", "cc2"}
    )

    cmp = cmp.add(
        usbc_connector(pose),
        {
            "ground": "ground",
            "vbus": "usb_vbus",
            "dp": "usb_dp",
            "dn": "usb_dn",
            "cc1": "cc1",
            "cc2": "cc2",
        },
    )
    cmp = cmp.add(
        resistor_0603("5.1 kΩ", pose.offset(-2.3, 10.5, 90), lcsc="C23186"),
        {"a": "ground", "b": "cc1"},
    )
    cmp = cmp.add(
        resistor_0603("5.1 kΩ", pose.offset(2.3, 10.5, 90), lcsc="C23186"),
        {"b": "ground", "a": "cc2"},
    )
    cmp = cmp.add(
        usb_esd_protection(pose.offset(0, 9.6, 90 + 180)),
        {"ground": "ground", "dp": "usb_dp", "dn": "usb_dn"},
    )
    return cmp


def controller_stm32(id: str, pose: PcbPosition):
    matrix = [f"matrix-{i}" for i in range(36)]
    cmp = PcbSection(
        id,
        {"ground", "usb_vbus", "usb_dp", "usb_dn"} | set(matrix),
        {"swdio", "swdclk", "reset", "mcu_vcc"},
    )

    io_pins = [
        "c13",
        "c14",
        "c15",
        "f0",
        "f1",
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
        "b12",
        "b13",
        "b14",
        "b15",
        "a8",
        "a9",
        "a10",
        "b3",
        "b4",
        "b5",
        "b6",
        "b7",
        "b8",
        "b9",
    ]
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
            **dict(zip(io_pins, matrix)),
        },
    )

    cmp = cmp.add(
        tagconnect_2030("tc", pose.offset(0, 19, -90)),
        {
            "1": "mcu_vcc",
            "2": "swdio",
            "3": "reset",
            "4": "swdclk",
            "5": "ground",
        },
    )

    for dx, dy, rot in [(7, 0, 90), (-7, 0, 90), (0, -7, 0), (0, 7, 0)]:
        cmp = cmp.add(
            capacitor_0603("0.1 µF", pose.offset(dx, dy, rot), lcsc="C14663"),
            {"a": "mcu_vcc", "b": "ground"},
        )

    cmp = cmp.add(
        voltage_regulator_sot23(pose.offset(y=-10)),
        {"ground": "ground", "vin": "usb_vbus", "vout": "mcu_vcc"},
    )
    cmp = cmp.add(
        capacitor_0603("1 µF", pose.offset(-3.5, -10, 90), lcsc="C15849"),
        {"a": "usb_vbus", "b": "ground"},
    )
    cmp = cmp.add(
        capacitor_0603("1 µF", pose.offset(3.5, -10, 90), lcsc="C15849"),
        {"a": "mcu_vcc", "b": "ground"},
    )
    return cmp


def controller_atmega32u4(id: str, pose: PcbPosition):
    matrix = [f"matrix-{i}" for i in range(22)]
    cmp = PcbSection(
        id,
        {"ground", "usb_vbus", "usb_dp", "usb_dn"} | set(matrix),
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
            "pb0": "matrix-0",
            "pb7": "matrix-1",
            "pd0": "matrix-2",
            "pd1": "matrix-3",
            "pd2": "matrix-4",
            "pd3": "matrix-5",
            "pd5": "matrix-6",
            "pd4": "matrix-7",
            "pd6": "matrix-8",
            "pd7": "matrix-9",
            "pb4": "matrix-10",
            "pb5": "matrix-11",
            "pb6": "matrix-12",
            "pc6": "matrix-13",
            "pc7": "matrix-14",
            "pf7": "matrix-15",
            "pf6": "matrix-16",
            "pf5": "matrix-17",
            "pf4": "matrix-18",
            "pf1": "matrix-19",
            "pf0": "matrix-20",
            "pe6": "matrix-21",
        },
    )

    crystal_pose = pose.offset(0, 13, 90)
    cmp = cmp.add(
        crystal_3225("16 MHz", crystal_pose, lcsc="C13738"),
        {"ground": "ground", "in": "xtal1", "out": "xtal2"},
    )
    cmp = cmp.add(
        capacitor_0603("22 pF", crystal_pose.offset(y=-2.45), lcsc="C1653"),
        {"a": "xtal1", "b": "ground"},
    )
    cmp = cmp.add(
        capacitor_0603("22 pF", crystal_pose.offset(0, 2.45), lcsc="C1653"),
        {"a": "xtal2", "b": "ground"},
    )

    cmp = cmp.add(
        tagconnect_2030("tc", pose.offset(0, 19, -90)),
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


def controller_rp2040(id: str, pose: PcbPosition):
    """Minimal RP2040 hardware block following Raspberry Pi's Hardware Design Guide."""
    matrix = [f"matrix-{i}" for i in range(30)]
    cmp = PcbSection(
        id,
        {"ground", "usb_vbus", "usb_dp", "usb_dn"} | set(matrix),
        {
            "iovdd_3v3",
            "dvdd_1v1",
            "xin",
            "xout_raw",
            "xout_xtal",
            "usb_dp_mcu",
            "usb_dm_mcu",
            "qspi_csn",
            "qspi_csn_boot",
            "qspi_sclk",
            "qspi_sd0",
            "qspi_sd1",
            "qspi_sd2",
            "qspi_sd3",
            "run",
            "swclk",
            "swdio",
        },
    )

    gp_mapping = {f"gp{i}": f"matrix-{i}" for i in range(30)}
    cmp = cmp.add(
        rp2040_qfn56(pose),
        {
            "ground": "ground",
            "iovdd": "iovdd_3v3",
            "dvdd": "dvdd_1v1",
            "xin": "xin",
            "xout_raw": "xout_raw",
            "usb_dp_mcu": "usb_dp_mcu",
            "usb_dm_mcu": "usb_dm_mcu",
            "qspi_csn": "qspi_csn",
            "qspi_sclk": "qspi_sclk",
            "qspi_sd0": "qspi_sd0",
            "qspi_sd1": "qspi_sd1",
            "qspi_sd2": "qspi_sd2",
            "qspi_sd3": "qspi_sd3",
            "run": "run",
            "swclk": "swclk",
            "swdio": "swdio",
            **gp_mapping,
        },
    )

    # 27 Ohm USB series termination resistors placed close to USB_DP / USB_DM
    cmp = cmp.add(
        resistor_0603("27 Ω", pose.offset(-1.5, -5.8, 90), lcsc="C25190"),
        {"a": "usb_dm_mcu", "b": "usb_dn"},
    )
    cmp = cmp.add(
        resistor_0603("27 Ω", pose.offset(1.5, -5.8, 90), lcsc="C25190"),
        {"a": "usb_dp_mcu", "b": "usb_dp"},
    )

    # W25Q128 QSPI Flash + decoupling + CS pullup + BOOTSEL button
    flash_pose = pose.offset(0, -12.0, 0)
    cmp = cmp.add(
        w25q128_soic8(flash_pose),
        {
            "csn": "qspi_csn",
            "do_io1": "qspi_sd1",
            "wp_io2": "qspi_sd2",
            "ground": "ground",
            "di_io0": "qspi_sd0",
            "clk": "qspi_sclk",
            "hold_io3": "qspi_sd3",
            "vcc": "iovdd_3v3",
        },
    )
    cmp = cmp.add(
        capacitor_0603("0.1 µF", flash_pose.offset(5.8, 0, 90), lcsc="C14663"),
        {"a": "iovdd_3v3", "b": "ground"},
    )
    cmp = cmp.add(
        resistor_0603("10 kΩ", flash_pose.offset(-5.8, -1.5, 0), lcsc="C25803"),
        {"a": "iovdd_3v3", "b": "qspi_csn"},
    )
    cmp = cmp.add(
        resistor_0603("1 kΩ", flash_pose.offset(-5.8, 1.5, 0), lcsc="C11702"),
        {"a": "qspi_csn", "b": "qspi_csn_boot"},
    )
    cmp = cmp.add(
        tactile_switch_tl3342(flash_pose.offset(0, -6.5, 0), value="BOOTSEL"),
        {"a": "qspi_csn_boot", "b": "ground"},
    )

    # 12 MHz Crystal + 1k damping resistor + 15 pF load capacitors
    xtal_pose = pose.offset(0, 10.5, 0)
    cmp = cmp.add(
        resistor_0603("1 kΩ", pose.offset(2.0, 6.8, 90), lcsc="C11702"),
        {"a": "xout_raw", "b": "xout_xtal"},
    )
    cmp = cmp.add(
        crystal_3225("12 MHz", xtal_pose, lcsc="C9002"),
        {"ground": "ground", "in": "xin", "out": "xout_xtal"},
    )
    cmp = cmp.add(
        capacitor_0603("15 pF", xtal_pose.offset(-3.5, 0, 90), lcsc="C1644"),
        {"a": "xin", "b": "ground"},
    )
    cmp = cmp.add(
        capacitor_0603("15 pF", xtal_pose.offset(3.5, 0, 90), lcsc="C1644"),
        {"a": "xout_xtal", "b": "ground"},
    )

    # 3.3V LDO regulator + 10 uF bulk input/output capacitors + RUN pullup
    ldo_pose = pose.offset(9.5, -5.0, 0)
    cmp = cmp.add(
        voltage_regulator_sot23(ldo_pose),
        {"ground": "ground", "vin": "usb_vbus", "vout": "iovdd_3v3"},
    )
    cmp = cmp.add(
        capacitor_0603("10 µF", ldo_pose.offset(0, -3.2, 0), lcsc="C19702"),
        {"a": "usb_vbus", "b": "ground"},
    )
    cmp = cmp.add(
        capacitor_0603("10 µF", ldo_pose.offset(0, 3.2, 0), lcsc="C19702"),
        {"a": "iovdd_3v3", "b": "ground"},
    )
    cmp = cmp.add(
        resistor_0603("10 kΩ", pose.offset(9.5, 4.5, 0), lcsc="C25803"),
        {"a": "iovdd_3v3", "b": "run"},
    )

    # Core 1.1V DVDD (1 uF + 0.1 uF) and 3.3V IOVDD decoupling around QFN-56 perimeter
    cmp = cmp.add(
        capacitor_0603("1 µF", pose.offset(-6.5, -2.5, 0), lcsc="C15849"),
        {"a": "dvdd_1v1", "b": "ground"},
    )
    cmp = cmp.add(
        capacitor_0603("0.1 µF", pose.offset(-6.5, 0.0, 0), lcsc="C14663"),
        {"a": "dvdd_1v1", "b": "ground"},
    )
    for ox, oy, rot in [
        (-6.5, 2.5, 0),
        (-6.5, 5.0, 0),
        (6.5, 2.5, 0),
        (6.5, 0.0, 0),
    ]:
        cmp = cmp.add(
            capacitor_0603("0.1 µF", pose.offset(ox, oy, rot), lcsc="C14663"),
            {"a": "iovdd_3v3", "b": "ground"},
        )

    return cmp


def mx_switch_set(id: str, pose: PcbPosition, key, i):
    del i
    cmp = PcbSection(id, {"a", "b", "switch-to-diode"})
    cmp = cmp.add(
        mx_switch(pose.offset(r=key.switch_r)),
        {"a": "a", "b": "switch-to-diode"},
    )
    cmp = cmp.add(
        diode_sod323("4148", pose.offset(-5, -5.5, 180, flip=True)),
        {"b": "b", "a": "switch-to-diode"},
    )

    if key.HasField("stabilizer") and key.stabilizer.size >= 2.0:
        cmp = cmp.add(
            mx_stabilizer(key.stabilizer.size, pose.offset(r=-key.stabilizer.r))
        )

    return cmp


def generate_kicad_pcb_file(kb: Keyboard) -> bytes:
    x_scale = 1.0
    x_offset = 16.0 - min(p.x * x_scale for p in kb.outline_polygon)
    y_scale = -1.0
    y_offset = 16.0 - min(p.y * y_scale for p in kb.outline_polygon)

    def scale(pose, flip=False) -> PcbPosition:
        x = x_scale * pose.x + x_offset
        y = y_scale * pose.y + y_offset
        r = degrees(
            atan2(y_scale * sin(radians(pose.r)), x_scale * cos(radians(pose.r)))
        )
        return PcbPosition(x, y, r, flip)

    outline = shapely.geometry.polygon.Polygon(
        [(x_offset + x_scale * o.x, y_offset + y_scale * o.y) for o in kb.outline_polygon]
    )

    matrix = {f"matrix-{k.controller_pin_low}" for k in kb.keys} | {
        f"matrix-{k.controller_pin_high}" for k in kb.keys
    }

    cmp = PcbSection(
        "keyboard",
        {"ground", "usb_vbus", "usb_dp", "usb_dn"} | matrix,
    )

    if kb.controller == Keyboard.CONTROLLER_PROMICRO:
        cmp = cmp.add(
            controller_pro_micro("controller", scale(kb.controller_pose, flip=True)),
            {"ground": "ground", **{s: s for s in matrix}},
        )
    elif kb.controller == Keyboard.CONTROLLER_STM32F072:
        cmp = cmp.add(
            usbc_legacy("usb", scale(kb.connector_pose, flip=True)),
            {
                "ground": "ground",
                "usb_dp": "usb_dp",
                "usb_dn": "usb_dn",
                "usb_vbus": "usb_vbus",
            },
        )
        cmp = cmp.add(
            controller_stm32("controller", scale(kb.controller_pose, flip=True)),
            {
                "ground": "ground",
                "usb_dp": "usb_dp",
                "usb_dn": "usb_dn",
                "usb_vbus": "usb_vbus",
                **{s: s for s in matrix},
            },
        )
    elif kb.controller == Keyboard.CONTROLLER_ATMEGA32U4:
        cmp = cmp.add(
            usbc_legacy("usb", scale(kb.connector_pose, flip=True)),
            {
                "ground": "ground",
                "usb_dp": "usb_dp",
                "usb_dn": "usb_dn",
                "usb_vbus": "usb_vbus",
            },
        )
        cmp = cmp.add(
            controller_atmega32u4("controller", scale(kb.controller_pose, flip=True)),
            {
                "ground": "ground",
                "usb_dp": "usb_dp",
                "usb_dn": "usb_dn",
                "usb_vbus": "usb_vbus",
                **{s: s for s in matrix},
            },
        )
    elif kb.controller == Keyboard.CONTROLLER_ATMEGA32U4_HUB2:
        cmp = cmp.add(
            usbc_legacy_hub(
                "usb",
                scale(kb.connector_pose, flip=True),
                [
                    scale(kb.reference_pose["usb_ds_1"], flip=True),
                    scale(kb.reference_pose["usb_ds_2"], flip=True),
                ],
            ),
            {
                "ground": "ground",
                "mcu_dp": "usb_dp",
                "mcu_dn": "usb_dn",
                "u_vbus": "usb_vbus",
            },
        )
        cmp = cmp.add(
            controller_atmega32u4("controller", scale(kb.controller_pose, flip=True)),
            {
                "ground": "ground",
                "usb_dp": "usb_dp",
                "usb_dn": "usb_dn",
                "usb_vbus": "usb_vbus",
                **{s: s for s in matrix},
            },
        )
    elif kb.controller == Keyboard.CONTROLLER_RP2040:
        cmp = cmp.add(
            usbc_legacy("usb", scale(kb.connector_pose, flip=True)),
            {
                "ground": "ground",
                "usb_dp": "usb_dp",
                "usb_dn": "usb_dn",
                "usb_vbus": "usb_vbus",
            },
        )
        cmp = cmp.add(
            controller_rp2040("controller", scale(kb.controller_pose, flip=True)),
            {
                "ground": "ground",
                "usb_dp": "usb_dp",
                "usb_dn": "usb_dn",
                "usb_vbus": "usb_vbus",
                **{s: s for s in matrix},
            },
        )
    else:
        raise RuntimeError(f"unknown controller: {kb.controller}")

    if kb.switch == Keyboard.SWITCH_CHERRY_MX:
        for i, key in enumerate(kb.keys):
            cmp = cmp.add(
                mx_switch_set(f"switch-{i}", scale(key.pose), key, i),
                {
                    "a": f"matrix-{key.controller_pin_low}",
                    "b": f"matrix-{key.controller_pin_high}",
                },
            )
    else:
        raise RuntimeError(f"unknown switch footprint: {kb.switch}")

    components = [cmp]
    if kb.info_text:
        components.append(PcbText(scale(kb.info_pose, flip=True), kb.info_text, size=1.3))

    holes = [
        PcbCircle(x_scale * h.x + x_offset, y_scale * h.y + y_offset, kb.hole_diameter)
        for h in kb.hole_positions
        if kb.hole_diameter > 0
    ]
    return Board(outline, components, holes).to_bytes()
