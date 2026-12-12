"""A keyboard's routing passes (`Keyboard.routing`), with the default filled in."""

from __future__ import annotations

from kbtb.keyboard_pb2 import Keyboard

USB_NETS = ("usb_vbus", "usb_dp", "usb_dn")


def routing_passes(kb: Keyboard) -> list[Keyboard.Routing.Pass]:
    """`kb.routing.passes`; left unset, the USB nets joined between blocks, then the trunks."""
    if kb.HasField("routing"):
        return list(kb.routing.passes)
    return [
        Keyboard.Routing.Pass(connect=Keyboard.Routing.Connect(nets=USB_NETS)),
        Keyboard.Routing.Pass(trunks=Keyboard.Routing.Trunks()),
    ]


def ribbons(kb: Keyboard) -> list[Keyboard.Ribbon]:
    """The board's ribbon passes, in order."""
    return [p.ribbon for p in routing_passes(kb) if p.WhichOneof("kind") == "ribbon"]
