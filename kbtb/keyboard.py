"""Helpers for serializing and loading keyboard.proto spec-json and binary data."""

import sys
from google.protobuf import json_format, text_format

from kbtb.keyboard_pb2 import Keyboard


def save_keyboard(kb: Keyboard, output_path: str | None = None, format: str = "json") -> None:
    if format == "json":
        payload = json_format.MessageToJson(kb, indent=2) + "\n"
        if output_path:
            with open(output_path, "w", encoding="utf-8") as fp:
                fp.write(payload)
        else:
            sys.stdout.write(payload)
    elif format == "bin":
        if output_path:
            with open(output_path, "wb") as fp:
                fp.write(kb.SerializeToString())
        else:
            raise RuntimeError("will not write binary proto to stdout")
    elif format == "text":
        payload = text_format.MessageToString(kb)
        if output_path:
            with open(output_path, "w", encoding="utf-8") as fp:
                fp.write(payload)
        else:
            sys.stdout.write(payload)
    else:
        raise RuntimeError(f"unknown format: {format}")


def load_keyboard(input_path: str) -> Keyboard:
    with open(input_path, "rb") as fn:
        raw = fn.read()

    kb = Keyboard()
    stripped = raw.lstrip()
    if input_path.endswith(".json") or stripped.startswith(b"{"):
        json_format.Parse(raw.decode("utf-8"), kb)
        return kb

    kb.ParseFromString(raw)
    return kb
