"""Reading and writing keyboard specs: keyboard.proto as JSON, binary or text."""

import sys

from google.protobuf import json_format, text_format

from kbtb.keyboard_pb2 import Keyboard


def save_keyboard(kb: Keyboard, output_path: str | None = None, format: str = "json") -> None:
    """Write `kb` to `output_path`, or to stdout (text formats only)."""
    if format == "json":
        payload = (json_format.MessageToJson(kb, indent=2) + "\n").encode()
    elif format == "text":
        payload = text_format.MessageToString(kb).encode()
    elif format == "bin":
        if not output_path:
            raise ValueError("will not write binary proto to stdout")
        payload = kb.SerializeToString()
    else:
        raise ValueError(f"unknown format: {format}")

    if output_path:
        with open(output_path, "wb") as f:
            f.write(payload)
    else:
        sys.stdout.write(payload.decode())


def load_keyboard(input_path: str) -> Keyboard:
    """Read a JSON or binary spec."""
    with open(input_path, "rb") as f:
        raw = f.read()
    if input_path.endswith(".json") or raw.lstrip().startswith(b"{"):
        return json_format.Parse(raw, Keyboard())
    return Keyboard.FromString(raw)
