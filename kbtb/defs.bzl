"""Bazel rules for generating PCBs, plates, 3D cases, firmware metadata, and keymap SVGs from a Keyboard spec."""

load("@keyboard_toolbox_pip//:requirements.bzl", "requirement")
load("@rules_python//python:defs.bzl", "py_binary")

# What `build_keyboard` makes: each output, the tool that writes it and the flags it takes.
_OUTPUTS = {
    "svg": struct(file = "%{name}.svg", tool = "to_svg", args = []),
    "plate_top": struct(file = "%{name}_plate_top.dxf", tool = "to_cad", args = ["--artifact=plate_top_dxf"]),
    "plate_bottom": struct(file = "%{name}_plate_bottom.dxf", tool = "to_cad", args = ["--artifact=plate_bottom_dxf"]),
    "plate_top_step": struct(file = "%{name}_plate_top.step", tool = "to_cad", args = ["--artifact=plate_top_step"]),
    "case_step": struct(file = "%{name}_case.step", tool = "to_cad", args = ["--artifact=case_step"]),
    "case_stl": struct(file = "%{name}_case.stl", tool = "to_cad", args = ["--artifact=case_stl"]),
    "kicad_pcb": struct(file = "%{name}.kicad_pcb", tool = "to_kicad", args = ["--format=main_pcb"]),
    "plate_top_pcb": struct(file = "%{name}_plate_top.kicad_pcb", tool = "to_kicad", args = ["--format=plate_top_pcb"]),
    "plate_bottom_pcb": struct(file = "%{name}_plate_bottom.kicad_pcb", tool = "to_kicad", args = ["--format=plate_bottom_pcb"]),
    "qmk_info": struct(file = "%{name}-info.json", tool = "to_qmk", args = []),
    "kle": struct(file = "%{name}-kle.json", tool = "to_kle", args = []),
}

# Built only when asked for by name.
_ON_REQUEST = ["plate_top_step", "plate_top_pcb", "plate_bottom_pcb"]

def _build_keyboard(ctx):
    for name, output in _OUTPUTS.items():
        file = getattr(ctx.outputs, name)
        inputs = [ctx.file.src]
        args = ctx.actions.args()
        args.add(ctx.file.src, format = "--input=%s")
        args.add(file, format = "--output=%s")
        args.add_all(output.args)
        if name == "svg" and ctx.file.keymap:
            inputs.append(ctx.file.keymap)
            args.add(ctx.file.keymap, format = "--keymap=%s")
        ctx.actions.run(
            inputs = inputs,
            outputs = [file],
            arguments = [args],
            executable = getattr(ctx.executable, "_" + output.tool),
            # Some libraries iterate over sets of strings as they write.
            env = {"PYTHONHASHSEED": "0"},
            mnemonic = "Kbtb" + "".join([word.capitalize() for word in name.split("_")]),
            progress_message = "Generating %{output}",
        )

    return [DefaultInfo(files = depset([
        getattr(ctx.outputs, name)
        for name in _OUTPUTS
        if name not in _ON_REQUEST
    ]))]

build_keyboard = rule(
    implementation = _build_keyboard,
    doc = "A keyboard's PCB, plates, case, firmware metadata and diagrams, from its spec.",
    attrs = {
        "src": attr.label(
            doc = "The keyboard spec (see keyboard.proto).",
            allow_single_file = [".json", ".pb"],
            mandatory = True,
        ),
        "keymap": attr.label(
            doc = "A keymap-drawer YAML to draw in the SVG, instead of just the layout.",
            allow_single_file = [".yaml", ".yml"],
        ),
    } | {
        "_" + tool: attr.label(
            default = Label("//kbtb/cli:" + tool),
            executable = True,
            cfg = "exec",
        )
        for tool in ["to_cad", "to_kicad", "to_kle", "to_qmk", "to_svg"]
    },
    outputs = {name: output.file for name, output in _OUTPUTS.items()},
)

def keyboard_layout(name, srcs = None, deps = [], **kwargs):
    """A layout script: a `py_binary` (`<name>.py` by default) that writes a keyboard spec
    to `--output`, with keyboard_toolbox's library and absl to hand."""
    py_binary(
        name = name,
        srcs = srcs or [name + ".py"],
        deps = [
            # Labels resolved here, in keyboard_toolbox, so callers need neither.
            Label("//kbtb:keyboard_lib"),
            Label(requirement("absl-py")),
        ] + deps,
        **kwargs
    )

def keyboard(name, layout, args = [], toolchains = [], keymap = None, **kwargs):
    """A keyboard from a layout script: its spec, `<name>.spec.json` (`layout` run with
    `args`), and everything `build_keyboard` makes from it, as `name`. `args` may use make
    variables that `toolchains` provide, such as a build setting's."""
    native.genrule(
        name = name + "_spec",
        outs = [name + ".spec.json"],
        cmd = "$(execpath {}) {} --output=\"$@\"".format(layout, " ".join(args)),
        toolchains = toolchains,
        tools = [layout],
        visibility = kwargs.get("visibility"),
    )
    build_keyboard(
        name = name,
        src = ":" + name + "_spec",
        keymap = keymap,
        **kwargs
    )
