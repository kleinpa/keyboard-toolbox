"""Bazel rules for generating PCBs, plates, 3D cases, firmware metadata, and keymap SVGs from a Keyboard spec."""

def _build_keyboard(ctx):
    output_dxf = ctx.actions.declare_file("{}_plate_top.dxf".format(ctx.label.name))
    ctx.actions.run(
        inputs = [ctx.file.src],
        outputs = [output_dxf],
        arguments = [
            "--input={}".format(ctx.file.src.path),
            "--output={}".format(output_dxf.path),
            "--artifact=plate_top_dxf",
        ],
        executable = ctx.executable._to_cad,
        mnemonic = "KbtbPlateTopDxf",
    )

    output_bottom_dxf = ctx.actions.declare_file("{}_plate_bottom.dxf".format(ctx.label.name))
    ctx.actions.run(
        inputs = [ctx.file.src],
        outputs = [output_bottom_dxf],
        arguments = [
            "--input={}".format(ctx.file.src.path),
            "--output={}".format(output_bottom_dxf.path),
            "--artifact=plate_bottom_dxf",
        ],
        executable = ctx.executable._to_cad,
        mnemonic = "KbtbPlateBottomDxf",
    )

    output_plate_top_step = ctx.actions.declare_file("{}_plate_top.step".format(ctx.label.name))
    ctx.actions.run(
        inputs = [ctx.file.src],
        outputs = [output_plate_top_step],
        arguments = [
            "--input={}".format(ctx.file.src.path),
            "--output={}".format(output_plate_top_step.path),
            "--artifact=plate_top_step",
        ],
        executable = ctx.executable._to_cad,
        mnemonic = "KbtbPlateTopStep",
    )

    output_case_step = ctx.actions.declare_file("{}_case.step".format(ctx.label.name))
    ctx.actions.run(
        inputs = [ctx.file.src],
        outputs = [output_case_step],
        arguments = [
            "--input={}".format(ctx.file.src.path),
            "--output={}".format(output_case_step.path),
            "--artifact=case_step",
        ],
        executable = ctx.executable._to_cad,
        mnemonic = "KbtbCaseStep",
    )

    output_case_stl = ctx.actions.declare_file("{}_case.stl".format(ctx.label.name))
    ctx.actions.run(
        inputs = [ctx.file.src],
        outputs = [output_case_stl],
        arguments = [
            "--input={}".format(ctx.file.src.path),
            "--output={}".format(output_case_stl.path),
            "--artifact=case_stl",
        ],
        executable = ctx.executable._to_cad,
        mnemonic = "KbtbCaseStl",
    )

    output_svg = ctx.actions.declare_file("{}.svg".format(ctx.label.name))
    svg_inputs = [ctx.file.src]
    svg_args = [
        "--input={}".format(ctx.file.src.path),
        "--output={}".format(output_svg.path),
        "--format=svg",
    ]
    if ctx.file.keymap:
        svg_inputs.append(ctx.file.keymap)
        svg_args.append("--keymap={}".format(ctx.file.keymap.path))
    ctx.actions.run(
        inputs = svg_inputs,
        outputs = [output_svg],
        arguments = svg_args,
        executable = ctx.executable._to_svg,
        mnemonic = "KbtbKeymapSvg",
    )

    output_kicad_pcb = ctx.actions.declare_file("{}.kicad_pcb".format(ctx.label.name))
    ctx.actions.run(
        inputs = [ctx.file.src],
        outputs = [output_kicad_pcb],
        arguments = [
            "--input={}".format(ctx.file.src.path),
            "--output={}".format(output_kicad_pcb.path),
            "--format=main_pcb",
        ],
        executable = ctx.executable._to_kicad,
        mnemonic = "KbtbMainPcb",
    )

    output_plate_top_kicad = ctx.actions.declare_file("{}_plate_top.kicad_pcb".format(ctx.label.name))
    ctx.actions.run(
        inputs = [ctx.file.src],
        outputs = [output_plate_top_kicad],
        arguments = [
            "--input={}".format(ctx.file.src.path),
            "--output={}".format(output_plate_top_kicad.path),
            "--format=plate_top_pcb",
        ],
        executable = ctx.executable._to_kicad,
        mnemonic = "KbtbPlateTopPcb",
    )

    output_plate_bottom_kicad = ctx.actions.declare_file("{}_plate_bottom.kicad_pcb".format(ctx.label.name))
    ctx.actions.run(
        inputs = [ctx.file.src],
        outputs = [output_plate_bottom_kicad],
        arguments = [
            "--input={}".format(ctx.file.src.path),
            "--output={}".format(output_plate_bottom_kicad.path),
            "--format=plate_bottom_pcb",
        ],
        executable = ctx.executable._to_kicad,
        mnemonic = "KbtbPlateBottomPcb",
    )

    output_qmk_info = ctx.actions.declare_file("{}-info.json".format(ctx.label.name))
    ctx.actions.run(
        inputs = [ctx.file.src],
        outputs = [output_qmk_info],
        arguments = [
            "--input={}".format(ctx.file.src.path),
            "--output={}".format(output_qmk_info.path),
            "--format=qmk",
        ],
        executable = ctx.executable._to_qmk,
        mnemonic = "KbtbQmkInfo",
    )

    output_kle_info = ctx.actions.declare_file("{}-kle.json".format(ctx.label.name))
    ctx.actions.run(
        inputs = [ctx.file.src],
        outputs = [output_kle_info],
        arguments = [
            "--input={}".format(ctx.file.src.path),
            "--output={}".format(output_kle_info.path),
            "--format=kle",
        ],
        executable = ctx.executable._to_kle,
        mnemonic = "KbtbKleJson",
    )

    return [
        DefaultInfo(
            files = depset([
                output_svg,
                output_kicad_pcb,
                output_dxf,
                output_bottom_dxf,
                output_qmk_info,
                output_kle_info,
                output_case_step,
                output_case_stl,
            ]),
        ),
    ]

build_keyboard = rule(
    implementation = _build_keyboard,
    attrs = {
        "src": attr.label(
            allow_single_file = [".json", ".pb"],
            mandatory = True,
        ),
        "keymap": attr.label(
            allow_single_file = [".yaml", ".yml"],
        ),
        "_to_cad": attr.label(
            default = Label("//kbtb/cli:to_cad"),
            executable = True,
            cfg = "exec",
        ),
        "_to_svg": attr.label(
            default = Label("//kbtb/cli:to_svg"),
            executable = True,
            cfg = "exec",
        ),
        "_to_kicad": attr.label(
            default = Label("//kbtb/cli:to_kicad"),
            executable = True,
            cfg = "exec",
        ),
        "_to_qmk": attr.label(
            default = Label("//kbtb/cli:to_qmk"),
            executable = True,
            cfg = "exec",
        ),
        "_to_kle": attr.label(
            default = Label("//kbtb/cli:to_kle"),
            executable = True,
            cfg = "exec",
        ),
    },
    outputs = {
        "svg": "%{name}.svg",
        "plate_bottom": "%{name}_plate_bottom.dxf",
        "plate_top": "%{name}_plate_top.dxf",
        "plate_top_step": "%{name}_plate_top.step",
        "case_step": "%{name}_case.step",
        "case_stl": "%{name}_case.stl",
        "kicad_pcb": "%{name}.kicad_pcb",
        "plate_top_pcb": "%{name}_plate_top.kicad_pcb",
        "plate_bottom_pcb": "%{name}_plate_bottom.kicad_pcb",
        "qmk_header": "%{name}-info.json",
        "kle": "%{name}-kle.json",
    },
)
